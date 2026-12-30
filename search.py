"""Local CPU embeddings, FAISS vector indexing, PostgreSQL full-text search, and hybrid RRF retrieval."""

import calendar
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

import faiss
from google import genai
from google.genai import types
import numpy as np
import psutil

import config
import database
import gemini_vision


logger = logging.getLogger(__name__)


INDEXING_STRATEGY_VERSION = "stage12_v2"
INDEX_FORMAT_VERSION = "faiss_idmap2_flatip_v1"
MAX_WINDOW_WORDPIECES = 240
DEFAULT_BATCH_SIZE = 32
DEFAULT_RRF_K = 60
DEFAULT_ORIGINAL_FAISS_CANDIDATES = 10
DEFAULT_ORIGINAL_FTS_CANDIDATES = 10
DEFAULT_EXPANDED_FAISS_CANDIDATES = 5
DEFAULT_EXPANDED_FTS_CANDIDATES = 5
DEFAULT_CANDIDATE_MULTIPLIER = 5
DEFAULT_MIN_CANDIDATES = 25
MAX_EXPANDED_QUERIES = 3
MAX_EXPANDED_QUERY_CHARS = 200
MAX_EXPANDED_QUERY_WORDS = 30
MAX_ORIGINAL_QUERY_FOR_EXPANSION = 1000
DEFAULT_MAX_CONTEXT_CHUNKS_TOTAL = 10
DEFAULT_MAX_TABLE_CONTEXT_CHUNKS = 3
DEFAULT_MAX_VISUAL_CONTEXT_CHUNKS = 3
DEFAULT_MAX_EMAIL_CONTEXT_CHUNKS = 3
DEFAULT_MAX_EMAIL_THREAD_DOCS = 2
MAX_METADATA_BOOST = 0.006
MAX_METADATA_BOOST_RATIO = 0.20
MIN_FAISS_RELEVANCE_FOR_BOOST = 0.30
DEFAULT_FTS_RRF_WEIGHT = 1.3
DEFAULT_FAISS_RRF_WEIGHT = 1.0
MAX_EXACT_MATCH_BOOST = 0.012
_EXACT_MATCH_ACRONYM_STOPWORDS = frozenset({
    "HM", "UK", "GB", "US", "THE", "AND", "FOR", "WHO", "HOW", "WHY", "WHAT",
})

_MONTH_MAP = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_SENDER_STOPWORDS = {
    "the", "a", "an", "my", "our", "your", "their", "this", "that", "any", "all",
    "email", "emails", "mail", "mails", "document", "documents", "doc", "docs",
    "file", "files", "report", "reports", "pdf", "pdfs", "eml", "sender", "suppliers",
    "last", "latest", "recent", "first", "oldest", "original", "revised", "only",
}

FAISS_INDEX_FILENAME = "chunks.faiss"
MAPPING_FILENAME = "faiss_mapping.json"
MANIFEST_FILENAME = "index_manifest.json"
PREVIOUS_BACKUP_DIRNAME = "_previous_valid"
ROW_VECTOR_INDEX_DIRNAME = "vector_index_rows"
ROW_INDEX_STRATEGY_VERSION = "table_row_v1"
DEFAULT_ROW_SEARCH_TOP_K = 8
MAX_ROW_PARENT_BOOST_BOTH = 0.028
MAX_ROW_PARENT_BOOST_SINGLE = 0.018

_MODEL_CACHE = {}
_TOKENIZER_CACHE = None
_INDEX_CACHE = {}
_INDEX_CACHE_LOCK = threading.RLock()
_INDEX_CACHE_STATS = {"hits": 0, "misses": 0, "reloads": 0}
_LAST_HYBRID_TRACE = None


def _get_model(model_name=None):
    """Load and cache the SentenceTransformer model on CPU from local cache when present."""
    settings = config.load_env_settings()
    name = model_name or settings["embedding_model"]
    if name in _MODEL_CACHE:
        return _MODEL_CACHE[name]

    from sentence_transformers import SentenceTransformer

    try:
        model = SentenceTransformer(name, device="cpu", local_files_only=True)
    except Exception:
        model = SentenceTransformer(name, device="cpu")
    _MODEL_CACHE[name] = model
    return model


def _get_tokenizer(model_name=None):
    """Return the exact HuggingFace tokenizer used by the embedding model."""
    global _TOKENIZER_CACHE
    settings = config.load_env_settings()
    name = model_name or settings["embedding_model"]
    if name in _MODEL_CACHE:
        return _MODEL_CACHE[name].tokenizer

    if _TOKENIZER_CACHE is not None:
        return _TOKENIZER_CACHE

    # Fast load from local transformers/tokenizers without importing model weights when counting only
    from transformers import AutoTokenizer

    try:
        tok = AutoTokenizer.from_pretrained(name, local_files_only=True)
    except Exception:
        tok = AutoTokenizer.from_pretrained(name)
    _TOKENIZER_CACHE = tok
    return tok


def count_wordpieces(text, tokenizer=None):
    """Count exact WordPiece tokens without adding [CLS]/[SEP] special tokens."""
    if not text:
        return 0
    tok = tokenizer or _get_tokenizer()
    return len(tok.encode(str(text), add_special_tokens=False, truncation=False))


def _atomic_write_json(target_path, payload):
    """Write JSON atomically via temp file + parse check + os.replace."""
    out = Path(target_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        with open(tmp, "r", encoding="utf-8") as f:
            json.load(f)
        os.replace(tmp, out)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _split_sentences(text):
    """Split text into clean sentences while avoiding trivial decimal breaks."""
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'‘“£$€¥])", cleaned)
    return [p.strip() for p in parts if p.strip()]


def _split_text_to_budget(text, prefix, tokenizer, max_wordpieces=MAX_WINDOW_WORDPIECES, overlap_words=16):
    """Split a single oversized line or paragraph into <= max_wordpieces pieces with overlap."""
    prefix = (prefix or "").strip()
    prefix_prefix = f"{prefix}\n" if prefix else ""

    def _fits(body):
        full = f"{prefix_prefix}{body}".strip() if prefix else body.strip()
        return count_wordpieces(full, tokenizer) <= max_wordpieces

    if _fits(text):
        return [text.strip()]

    # Stage 1: split along structured field separators (' ; ' or ' | ') or sentences
    if " ; " in text or " | " in text:
        raw_units = [u.strip() for u in re.split(r"\s+[;|]\s+", text) if u.strip()]
    else:
        raw_units = _split_sentences(text)

    if len(raw_units) <= 1:
        raw_units = text.split()
        joiner = " "
    else:
        joiner = " ; " if " ; " in text else " "

    pieces = []
    cur = []
    for unit in raw_units:
        cand = joiner.join(cur + [unit]).strip()
        if _fits(cand):
            cur.append(unit)
            continue

        if cur:
            pieces.append(joiner.join(cur).strip())
            # Keep last unit as contextual overlap if it leaves room
            cur = [cur[-1]] if (overlap_words > 0 and _fits(joiner.join([cur[-1], unit]))) else []

        if _fits(joiner.join(cur + [unit])):
            cur.append(unit)
            continue

        # Single unit itself still exceeds budget -> split at word boundaries
        words = unit.split()
        wbuf = []
        for w in words:
            wcand = " ".join(wbuf + [w]).strip()
            if _fits(wcand):
                wbuf.append(w)
                continue
            if wbuf:
                pieces.append(" ".join(wbuf).strip())
                tail = wbuf[-min(len(wbuf), overlap_words):] if overlap_words > 0 else []
                while tail and not _fits(" ".join(tail + [w])):
                    tail = tail[1:]
                wbuf = tail + [w] if _fits(" ".join(tail + [w])) else [w]
            else:
                # Single ultra-long unspaced token -> split by character slices safely
                step = max(16, len(w) // 2)
                idx = 0
                while idx < len(w):
                    end = len(w)
                    while end > idx + 1 and not _fits(w[idx:end]):
                        end = idx + max(1, (end - idx) // 2)
                    pieces.append(w[idx:end])
                    idx = end
        if wbuf:
            pieces.append(" ".join(wbuf).strip())
        cur = []

    if cur:
        pieces.append(joiner.join(cur).strip())

    return [p for p in pieces if p]


def _pack_items_with_prefix(prefix, items, tokenizer, max_wordpieces=MAX_WINDOW_WORDPIECES, overlap_items=1):
    """Pack sequential items into overlapping windows, each strictly <= max_wordpieces."""
    prefix = (prefix or "").strip()
    windows = []
    expanded_items = []

    for item in items:
        item_clean = str(item or "").strip()
        if not item_clean:
            continue
        cand_single = f"{prefix}\n{item_clean}".strip() if prefix else item_clean
        if count_wordpieces(cand_single, tokenizer) <= max_wordpieces:
            expanded_items.append(item_clean)
        else:
            expanded_items.extend(_split_text_to_budget(item_clean, prefix, tokenizer, max_wordpieces=max_wordpieces))

    if not expanded_items:
        return [prefix] if prefix else []

    idx = 0
    n = len(expanded_items)
    while idx < n:
        end = idx
        while end < n:
            body = "\n".join(expanded_items[idx : end + 1])
            full = f"{prefix}\n{body}".strip() if prefix else body
            if count_wordpieces(full, tokenizer) <= max_wordpieces:
                end += 1
            else:
                break

        if end == idx:
            # Should not happen because items were pre-split, guard against edge join tokens
            sub = _split_text_to_budget(expanded_items[idx], prefix, tokenizer, max_wordpieces=max_wordpieces)
            for s in sub:
                windows.append(f"{prefix}\n{s}".strip() if prefix else s)
            idx += 1
            continue

        body = "\n".join(expanded_items[idx:end])
        windows.append(f"{prefix}\n{body}".strip() if prefix else body)
        if end >= n:
            break
        # Slide forward with bounded item overlap while guaranteeing forward progress
        next_idx = max(idx + 1, end - overlap_items)
        idx = next_idx

    return windows


def build_chunk_windows(chunk, tokenizer=None, max_wordpieces=MAX_WINDOW_WORDPIECES):
    """Build one or more <= max_wordpieces embedding windows for any chunk without silent truncation."""
    tok = tokenizer or _get_tokenizer()
    cid = str(chunk["chunk_id"])
    ctype = str(chunk.get("content_type") or "text").lower()
    content = str(chunk.get("content") or "").strip()

    if not content:
        return []

    total_wps = count_wordpieces(content, tok)
    if total_wps <= max_wordpieces:
        return [{
            "window_number": 1,
            "total_windows": 1,
            "window_id": f"{cid}__w001of001",
            "text": content,
            "wordpiece_count": total_wps,
        }]

    lines = [ln.rstrip() for ln in content.splitlines() if ln.strip()]

    if ctype == "table":
        meta_lines = []
        cols_line = None
        body_items = []
        for ln in lines:
            if ln.startswith(("Table Title:", "Row Group:", "Units:")):
                meta_lines.append(ln)
            elif ln.startswith("Columns:"):
                cols_line = ln
            elif ln == "Rows:":
                continue
            elif ln.startswith("Footnotes:"):
                fn_body = ln[len("Footnotes:"):].strip()
                for part in [p.strip() for p in re.split(r"\s*\|\s*", fn_body) if p.strip()]:
                    body_items.append(f"Footnote: {part}")
            else:
                body_items.append(ln)

        # Keep table title/units + columns in every window when reasonably compact; otherwise emit full columns first
        prefix_parts = list(meta_lines)
        if cols_line:
            cand_prefix = "\n".join(prefix_parts + [cols_line])
            if count_wordpieces(cand_prefix, tok) <= 105:
                prefix_parts.append(cols_line)
            else:
                body_items.insert(0, cols_line)

        prefix = "\n".join(prefix_parts).strip()
        if count_wordpieces(prefix, tok) > 105 and meta_lines:
            # Ultra-long title -> trim repeated prefix cleanly and keep full title as first body item
            body_items.insert(0, prefix)
            prefix = meta_lines[0][:180]
            if count_wordpieces(prefix, tok) > 80:
                prefix = ""

        raw_windows = _pack_items_with_prefix(prefix, body_items, tok, max_wordpieces=max_wordpieces, overlap_items=1)

    elif ctype == "visual":
        short_meta = []
        extra_meta = []
        body_items = []
        for ln in lines:
            if ln.startswith(("Visual Title:", "Visual Type:", "Units:")):
                short_meta.append(ln)
            elif ln.startswith(("Legend:", "Y-Axis Ticks:", "X-Axis Labels:")):
                extra_meta.append(ln)
            elif ln in ("Visual Elements:", "Relationships:"):
                continue
            else:
                body_items.append(ln)

        prefix_parts = list(short_meta)
        kept_in_body = []
        for em in extra_meta:
            cand = "\n".join(prefix_parts + [em])
            if count_wordpieces(cand, tok) <= 100:
                prefix_parts.append(em)
            else:
                kept_in_body.append(em)

        body_items = kept_in_body + body_items
        prefix = "\n".join(prefix_parts).strip()
        if count_wordpieces(prefix, tok) > 100 and prefix:
            body_items.insert(0, prefix)
            prefix = ""

        raw_windows = _pack_items_with_prefix(prefix, body_items, tok, max_wordpieces=max_wordpieces, overlap_items=1)

        # Generic source-linked focused retrieval windows for individual visual data elements
        # (reduces embedding dilution inside large multi-element visual chunks without altering DB records).
        seen_focused = set(raw_windows)
        focused_prefix = "\n".join(short_meta).strip()
        for ln in body_items:
            m_el = re.match(r"^\s*-\s*\[(el_[A-Za-z0-9_]+):(data_value|bubble_node)\]\s*([^|]+)", ln)
            if not m_el:
                continue
            el_id, el_kind, raw_label = m_el.group(1), m_el.group(2), m_el.group(3).strip()
            clean_label = re.sub(r"\s*\(value=[^)]+\)\s*", " ", raw_label).strip()
            focused_text = f"{focused_prefix}\n{clean_label} ({el_kind}: {el_id})".strip() if focused_prefix else f"{clean_label} ({el_kind}: {el_id})"
            if focused_text not in seen_focused and count_wordpieces(focused_text, tok) <= max_wordpieces:
                seen_focused.add(focused_text)
                raw_windows.append(focused_text)

    else:
        # Generic fallback for any future long prose or unknown chunk
        prefix = ""
        body_lines = list(lines)
        if body_lines and body_lines[0].startswith("Section:"):
            sec_cand = body_lines[0]
            if count_wordpieces(sec_cand, tok) <= 80:
                prefix = sec_cand
                body_lines = body_lines[1:]
        body_items = []
        for bl in body_lines:
            body_items.extend(_split_sentences(bl) or [bl])
        raw_windows = _pack_items_with_prefix(prefix, body_items, tok, max_wordpieces=max_wordpieces, overlap_items=1)

    total_win = len(raw_windows)
    results = []
    for w_num, w_text in enumerate(raw_windows, 1):
        wps = count_wordpieces(w_text, tok)
        results.append({
            "window_number": w_num,
            "total_windows": total_win,
            "window_id": f"{cid}__w{w_num:03d}of{total_win:03d}",
            "text": w_text,
            "wordpiece_count": wps,
        })
    return results


def compute_strategy_signature(model_name, dimension, max_wordpieces=MAX_WINDOW_WORDPIECES):
    """Build an invariant signature so incompatible embedding models/strategies force clean rebuild."""
    return f"{INDEXING_STRATEGY_VERSION}|{model_name}|{int(dimension)}|{int(max_wordpieces)}"


def compute_chunk_content_hash(content, strategy_signature):
    """Compute SHA-256 content hash bound to indexing strategy and model."""
    raw = f"{strategy_signature}|{content}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def make_vector_id(chunk_id, window_number, content_sha256, used_ids):
    """Generate a deterministic positive int64 FAISS vector ID and resolve collisions cleanly."""
    raw = f"{INDEX_FORMAT_VERSION}|{chunk_id}|{int(window_number)}|{content_sha256}".encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    vid = int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF
    if vid == 0:
        vid = 1

    collisions = 0
    while vid in used_ids:
        collisions += 1
        vid = (vid + 1) & 0x7FFFFFFFFFFFFFFF
        if vid == 0:
            vid = 1
    used_ids.add(vid)
    return vid, collisions


def embed_texts_cpu(texts, model=None, batch_size=DEFAULT_BATCH_SIZE, expected_dim=384):
    """Encode texts on CPU into finite, L2-normalized float32 vectors."""
    if not texts:
        return np.zeros((0, expected_dim), dtype=np.float32)

    mdl = model or _get_model()
    vecs = mdl.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    arr = np.asarray(vecs, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[1] != expected_dim:
        raise ValueError(f"Expected embeddings shape (N, {expected_dim}), got {arr.shape}")
    if not np.isfinite(arr).all():
        raise ValueError("Generated embeddings contain NaN or Inf values.")

    # Defensive re-normalization check so cosine/inner-product assumptions strictly hold
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    arr = (arr / norms).astype(np.float32)
    return arr


def _create_empty_index(dimension=384):
    """Create an empty IndexIDMap2(IndexFlatIP) FAISS vector index."""
    return faiss.IndexIDMap2(faiss.IndexFlatIP(int(dimension)))


def verify_index_directory(target_dir, expected_dim=384):
    """Verify that chunks.faiss, faiss_mapping.json, and index_manifest.json are complete and consistent."""
    tdir = Path(target_dir)
    idx_path = tdir / FAISS_INDEX_FILENAME
    map_path = tdir / MAPPING_FILENAME
    man_path = tdir / MANIFEST_FILENAME

    for p in (idx_path, map_path, man_path):
        if not p.is_file() or p.stat().st_size == 0:
            return False, f"Missing or empty required index file: {p.name}", None

    try:
        mapping = json.loads(map_path.read_text(encoding="utf-8"))
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
        index = faiss.read_index(str(idx_path))
    except Exception as exc:
        return False, f"Failed loading index artifacts: {type(exc).__name__}: {exc}", None

    if int(index.d) != int(expected_dim):
        return False, f"Dimension mismatch: expected {expected_dim}, got {index.d}", None

    vec_map = mapping.get("vectors")
    chunk_map = mapping.get("chunks")
    if not isinstance(vec_map, dict) or not isinstance(chunk_map, dict):
        return False, "Invalid mapping JSON structure.", None

    if int(index.ntotal) != len(vec_map):
        return False, f"Vector count mismatch: FAISS ntotal={index.ntotal} vs mapping={len(vec_map)}", None

    if int(manifest.get("total_indexed_vectors", -1)) != int(index.ntotal):
        return False, "Manifest vector count does not match FAISS ntotal.", None

    if int(manifest.get("total_indexed_chunks", -1)) != len(chunk_map):
        return False, "Manifest chunk count does not match mapping chunks.", None

    seen_vids = set()
    for vid_str, vmeta in vec_map.items():
        try:
            vid_int = int(vid_str)
        except ValueError:
            return False, f"Non-integer vector ID in mapping: {vid_str}", None
        if vid_int <= 0 or vid_int in seen_vids:
            return False, f"Invalid or duplicate vector ID: {vid_int}", None
        seen_vids.add(vid_int)
        if vmeta.get("chunk_id") not in chunk_map:
            return False, f"Vector {vid_str} references missing chunk_id {vmeta.get('chunk_id')}", None

    # Verify all mapped chunk vector IDs appear in vec_map and check sample reconstruct()
    total_refs = 0
    for cid, cmeta in chunk_map.items():
        vids = cmeta.get("vector_ids") or []
        if not vids:
            return False, f"Chunk {cid} has empty vector_ids list.", None
        for v in vids:
            total_refs += 1
            if str(v) not in vec_map:
                return False, f"Chunk {cid} points to missing vector {v}.", None

    if total_refs != len(vec_map):
        return False, f"Chunk-to-vector reference count ({total_refs}) != vector map size ({len(vec_map)}).", None

    # Reconstruct up to 3 vectors to confirm binary index readability & unit norm
    sample_keys = list(vec_map.keys())[:3]
    for vid_str in sample_keys:
        try:
            vec = index.reconstruct(int(vid_str))
        except Exception as exc:
            return False, f"FAISS reconstruct({vid_str}) failed: {exc}", None
        if not np.isfinite(vec).all() or abs(float(np.linalg.norm(vec)) - 1.0) > 1e-3:
            return False, f"Corrupted or non-normalized vector reconstructed for ID {vid_str}.", None

    return True, "OK", {"index": index, "mapping": mapping, "manifest": manifest}


def _publish_index_atomic(live_dir, index, mapping, manifest, expected_dim=384):
    """Write index artifacts to a temporary staging directory, validate them, retain previous backup, and publish."""
    live = Path(live_dir)
    live.mkdir(parents=True, exist_ok=True)
    staging = live / f"_staging_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    backup = live / PREVIOUS_BACKUP_DIRNAME

    try:
        staging.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(staging / FAISS_INDEX_FILENAME))
        _atomic_write_json(staging / MAPPING_FILENAME, mapping)
        _atomic_write_json(staging / MANIFEST_FILENAME, manifest)

        ok, reason, _ = verify_index_directory(staging, expected_dim=expected_dim)
        if not ok:
            raise RuntimeError(f"Pre-publish index validation failed: {reason}")

        # Retain previous known-good version before swapping in the new version
        live_files = [FAISS_INDEX_FILENAME, MAPPING_FILENAME, MANIFEST_FILENAME]
        if all((live / fname).is_file() for fname in live_files):
            backup_tmp = live / f"_backup_tmp_{uuid.uuid4().hex[:8]}"
            backup_tmp.mkdir(parents=True, exist_ok=True)
            for fname in live_files:
                shutil.copy2(live / fname, backup_tmp / fname)
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            os.replace(backup_tmp, backup)

        for fname in live_files:
            os.replace(staging / fname, live / fname)
        invalidate_index_cache(live)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


FAISS_INDEX_LOCK_FILENAME = ".faiss_index_write.lock"
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS = {}
_THREAD_LOCK_COUNTS = threading.local()


def _get_process_thread_lock(lock_path):
    key = str(Path(lock_path).resolve())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def cross_process_file_lock(lock_path, timeout_seconds=30.0, poll_interval=0.02):
    """Reentrant OS-backed cross-process lock (Windows msvcrt / POSIX fcntl) + thread lock.

    Same thread re-acquiring the same resolved lock path increments a depth counter
    instead of deadlocking. Separate threads and separate OS processes strictly serialize.
    The OS kernel automatically releases the lock if the holding process terminates.
    """
    lp = Path(lock_path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    key = str(lp.resolve())
    held = getattr(_THREAD_LOCK_COUNTS, "held", None)
    if held is None:
        held = {}
        _THREAD_LOCK_COUNTS.held = held
    if held.get(key, 0) > 0:
        held[key] += 1
        try:
            yield lp
        finally:
            held[key] -= 1
            if held[key] <= 0:
                held.pop(key, None)
        return

    tlock = _get_process_thread_lock(lp)
    deadline = time.monotonic() + max(0.05, float(timeout_seconds))
    remaining = max(0.01, deadline - time.monotonic())
    if not tlock.acquire(timeout=remaining):
        raise TimeoutError(f"Timed out waiting for in-process lock '{lp}'.")
    fh = None
    locked = False
    try:
        fh = open(lp, "a+b")
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\0")
            fh.flush()
        fh.seek(0)
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for cross-process lock '{lp}'.")
                    time.sleep(poll_interval)
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for cross-process lock '{lp}'.")
                    time.sleep(poll_interval)
        held[key] = 1
        yield lp
    finally:
        held.pop(key, None)
        if fh is not None:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt

                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                fh.close()
            except OSError:
                pass
        tlock.release()


def recover_index_from_backup_if_incomplete(target_dir, expected_dim=None):
    """Detect a torn live index directory and restore atomically from valid backup if present."""
    live = Path(target_dir)
    ok, reason, _ = verify_index_directory(live, expected_dim=expected_dim)
    if ok:
        return {"recovered": False, "status": "HEALTHY", "reason": None}
    backup = None
    for cand_name in (PREVIOUS_BACKUP_DIRNAME, "backup"):
        cand = live / cand_name
        if cand.is_dir():
            backup = cand
            break
    if backup is None:
        return {
            "recovered": False,
            "status": "NO_VALID_BACKUP",
            "reason": f"Live invalid ({reason}); no backup directory found.",
        }
    b_ok, b_reason, _ = verify_index_directory(backup, expected_dim=expected_dim)
    if not b_ok:
        return {
            "recovered": False,
            "status": "NO_VALID_BACKUP",
            "reason": f"Live invalid ({reason}); backup invalid ({b_reason}).",
        }
    live_files = [FAISS_INDEX_FILENAME, MAPPING_FILENAME, MANIFEST_FILENAME]
    with cross_process_file_lock(live / FAISS_INDEX_LOCK_FILENAME):
        staging = live / f"_recover_tmp_{uuid.uuid4().hex[:8]}"
        staging.mkdir(parents=True, exist_ok=True)
        try:
            for fname in live_files:
                shutil.copy2(backup / fname, staging / fname)
            s_ok, s_reason, _ = verify_index_directory(staging, expected_dim=expected_dim)
            if not s_ok:
                return {"recovered": False, "status": "RECOVERY_FAILED", "reason": s_reason}
            for fname in live_files:
                os.replace(staging / fname, live / fname)
            invalidate_index_cache(live)
            return {"recovered": True, "status": "RECOVERED_FROM_BACKUP", "reason": reason}
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)


def invalidate_index_cache(target_dir=None):
    """Clear cached FAISS index and mapping for one directory or all directories safely."""
    with _INDEX_CACHE_LOCK:
        if target_dir is None:
            _INDEX_CACHE.clear()
        else:
            _INDEX_CACHE.pop(str(Path(target_dir).resolve()), None)


def get_index_cache_stats():
    """Return in-memory index cache hit, miss, and reload counters."""
    with _INDEX_CACHE_LOCK:
        return {
            **_INDEX_CACHE_STATS,
            "cached_dirs": list(_INDEX_CACHE.keys()),
        }


def _read_index_version_signature(live_dir):
    """Build a lightweight version signature from published FAISS index files and manifest metadata."""
    tdir = Path(live_dir)
    idx_path = tdir / FAISS_INDEX_FILENAME
    map_path = tdir / MAPPING_FILENAME
    man_path = tdir / MANIFEST_FILENAME
    if not (idx_path.is_file() and map_path.is_file() and man_path.is_file()):
        return None

    idx_st = idx_path.stat()
    map_st = map_path.stat()
    man_st = man_path.stat()
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    return (
        idx_st.st_mtime_ns,
        idx_st.st_size,
        map_st.st_mtime_ns,
        map_st.st_size,
        man_st.st_mtime_ns,
        man_st.st_size,
        manifest.get("build_timestamp"),
        manifest.get("total_indexed_vectors"),
        manifest.get("total_indexed_chunks"),
    )


def _load_existing_live_index(live_dir, expected_dim=384):
    """Load and validate an existing live FAISS index directory if present."""
    tdir = Path(live_dir)
    if not tdir.exists():
        return False, "Vector index directory does not exist.", None
    return verify_index_directory(tdir, expected_dim=expected_dim)


def _get_cached_live_index(live_dir, expected_dim=384):
    """Thread-safe cache for verified FAISS index and mapping, reloading automatically if published files change."""
    tdir = Path(live_dir).resolve()
    key = str(tdir)
    with _INDEX_CACHE_LOCK:
        try:
            sig = _read_index_version_signature(tdir)
        except Exception:
            sig = None

        cached = _INDEX_CACHE.get(key)
        if cached is not None and sig is not None and cached["signature"] == sig:
            _INDEX_CACHE_STATS["hits"] += 1
            return True, "OK (cached)", cached["payload"]

        ok, reason, payload = _load_existing_live_index(tdir, expected_dim=expected_dim)
        if not ok:
            _INDEX_CACHE.pop(key, None)
            _INDEX_CACHE_STATS["misses"] += 1
            return False, reason, None

        _INDEX_CACHE_STATS["misses"] += 1
        if cached is not None:
            _INDEX_CACHE_STATS["reloads"] += 1

        new_sig = _read_index_version_signature(tdir)
        _INDEX_CACHE[key] = {
            "signature": new_sig,
            "payload": payload,
        }
        return True, reason, payload


def sync_faiss_index(
    env_path=None,
    vector_index_dir=None,
    force_rebuild=False,
    document_id=None,
    chunks_override=None,
    batch_size=DEFAULT_BATCH_SIZE,
    lock_timeout_seconds=30.0,
):
    """Synchronize FAISS vector index against authoritative PostgreSQL chunks under cross-process lock."""
    settings = config.load_env_settings(env_path=env_path)
    target_dir = Path(vector_index_dir) if vector_index_dir else Path(settings["vector_index_dir"])
    with cross_process_file_lock(target_dir / FAISS_INDEX_LOCK_FILENAME, timeout_seconds=lock_timeout_seconds):
        return _sync_faiss_index_locked(
            env_path=env_path,
            vector_index_dir=target_dir,
            force_rebuild=force_rebuild,
            document_id=document_id,
            chunks_override=chunks_override,
            batch_size=batch_size,
        )


def _sync_faiss_index_locked(
    env_path=None,
    vector_index_dir=None,
    force_rebuild=False,
    document_id=None,
    chunks_override=None,
    batch_size=DEFAULT_BATCH_SIZE,
):
    """Internal locked implementation of sync_faiss_index()."""
    t0 = time.perf_counter()
    proc = psutil.Process()
    settings = config.load_env_settings(env_path=env_path)

    model_name = settings["embedding_model"]
    dim = int(settings["embedding_dimension"])
    target_dir = Path(vector_index_dir) if vector_index_dir else Path(settings["vector_index_dir"])
    strategy_sig = compute_strategy_signature(model_name, dim, MAX_WINDOW_WORDPIECES)

    # 1. Load authoritative chunks from PostgreSQL (or isolated test chunks when validating)
    if chunks_override is not None:
        pg_chunks = sorted(
            [dict(c) for c in chunks_override if c.get("content") and str(c.get("content")).strip()],
            key=lambda x: (str(x.get("document_id")), str(x.get("chunk_id"))),
        )
    else:
        pg_chunks = database.fetch_chunks_for_indexing(document_id=document_id, env_path=env_path)

    pg_by_id = {str(c["chunk_id"]): c for c in pg_chunks}
    pg_hashes = {
        cid: compute_chunk_content_hash(ch["content"], strategy_sig)
        for cid, ch in pg_by_id.items()
    }

    # 2. Check existing index health & strategy compatibility
    valid_existing, load_reason, loaded = (False, "Forced rebuild requested.", None)
    if not force_rebuild:
        valid_existing, load_reason, loaded = _load_existing_live_index(target_dir, expected_dim=dim)
        if valid_existing:
            prev_sig = loaded["manifest"].get("strategy_signature")
            if prev_sig != strategy_sig:
                valid_existing = False
                load_reason = f"Strategy mismatch ({prev_sig} != {strategy_sig}); full rebuild required."

    if valid_existing and loaded is not None:
        index = loaded["index"]
        mapping = loaded["mapping"]
        prev_chunks_map = mapping["chunks"]
        prev_vectors_map = mapping["vectors"]
        rebuilt = False
    else:
        index = _create_empty_index(dim)
        prev_chunks_map = {}
        prev_vectors_map = {}
        rebuilt = True

    # 3. Compute exact diff (deleted, modified, added, unchanged)
    existing_ids = set(prev_chunks_map.keys())
    target_ids = set(pg_by_id.keys())

    deleted_cids = sorted(existing_ids - target_ids)
    added_cids = sorted(target_ids - existing_ids)
    modified_cids = sorted(
        cid for cid in (existing_ids & target_ids)
        if prev_chunks_map[cid].get("content_sha256") != pg_hashes[cid]
    )
    unchanged_cids = sorted(
        cid for cid in (existing_ids & target_ids)
        if prev_chunks_map[cid].get("content_sha256") == pg_hashes[cid]
    )

    if not rebuilt and not deleted_cids and not added_cids and not modified_cids:
        return {
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "vector_index_dir": str(target_dir),
            "rebuilt": False,
            "rebuild_reason": None,
            "postgres_chunks_count": len(pg_chunks),
            "added_chunks": 0,
            "modified_chunks": 0,
            "deleted_chunks": 0,
            "unchanged_chunks": len(unchanged_cids),
            "embeddings_generated": 0,
            "multi_window_chunks_count": sum(1 for c in prev_chunks_map.values() if c.get("total_windows", 1) > 1),
            "total_indexed_chunks": len(prev_chunks_map),
            "total_indexed_vectors": int(index.ntotal),
            "id_collisions_resolved": 0,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        }

    # 4. Remove stale vectors for deleted and modified chunks
    ids_to_remove = []
    for cid in deleted_cids + modified_cids:
        old_vids = prev_chunks_map[cid].get("vector_ids") or []
        ids_to_remove.extend(int(v) for v in old_vids)
        for v in old_vids:
            prev_vectors_map.pop(str(v), None)
        prev_chunks_map.pop(cid, None)

    if not rebuilt and ids_to_remove:
        rm_arr = np.array(sorted(set(ids_to_remove)), dtype=np.int64)
        index.remove_ids(rm_arr)

    # 5. Prepare windows only for added and modified chunks
    to_embed_cids = sorted(added_cids + modified_cids)
    used_vector_ids = {int(k) for k in prev_vectors_map.keys()}

    window_texts = []
    window_records = []
    chunk_new_meta = {}
    collision_count = 0

    if to_embed_cids:
        tok = _get_tokenizer(model_name)
        now_iso = datetime.now(timezone.utc).isoformat()
        for cid in to_embed_cids:
            ch = pg_by_id[cid]
            ch_hash = pg_hashes[cid]
            windows = build_chunk_windows(ch, tokenizer=tok, max_wordpieces=MAX_WINDOW_WORDPIECES)
            chunk_vids = []
            for win in windows:
                vid, col = make_vector_id(cid, win["window_number"], ch_hash, used_vector_ids)
                collision_count += col
                chunk_vids.append(vid)
                window_texts.append(win["text"])
                window_records.append((vid, cid, ch, ch_hash, win))

            chunk_new_meta[cid] = {
                "chunk_id": cid,
                "document_id": str(ch["document_id"]),
                "content_type": str(ch.get("content_type") or ""),
                "chunk_type": str(ch.get("chunk_type") or ""),
                "page_numbers": list(ch.get("page_numbers") or []),
                "chunking_version": str(ch.get("chunking_version") or ""),
                "content_sha256": ch_hash,
                "total_windows": len(windows),
                "vector_ids": chunk_vids,
                "indexed_at": now_iso,
            }

        model = _get_model(model_name)
        new_vecs = embed_texts_cpu(window_texts, model=model, batch_size=batch_size, expected_dim=dim)
        new_vids_arr = np.array([rec[0] for rec in window_records], dtype=np.int64)
        index.add_with_ids(new_vecs, new_vids_arr)

        for vid, cid, ch, _ch_hash, win in window_records:
            prev_vectors_map[str(vid)] = {
                "vector_id": vid,
                "chunk_id": cid,
                "document_id": str(ch["document_id"]),
                "window_id": win["window_id"],
                "window_number": win["window_number"],
                "total_windows": win["total_windows"],
                "wordpiece_count": win["wordpiece_count"],
            }
        prev_chunks_map.update(chunk_new_meta)

    # 6. Build deterministic manifest and atomically validate + publish
    built_at = datetime.now(timezone.utc).isoformat()
    multi_win_count = sum(1 for c in prev_chunks_map.values() if int(c.get("total_windows", 1)) > 1)
    doc_ids = sorted({c["document_id"] for c in prev_chunks_map.values()})

    mapping_out = {
        "index_version": INDEX_FORMAT_VERSION,
        "strategy_signature": strategy_sig,
        "updated_at": built_at,
        "chunks": {k: prev_chunks_map[k] for k in sorted(prev_chunks_map.keys())},
        "vectors": {k: prev_vectors_map[k] for k in sorted(prev_vectors_map.keys(), key=lambda s: int(s))},
    }
    manifest_out = {
        "index_version": INDEX_FORMAT_VERSION,
        "strategy_signature": strategy_sig,
        "chunking_window_strategy_version": INDEXING_STRATEGY_VERSION,
        "embedding_model": model_name,
        "embedding_dimension": dim,
        "max_window_wordpieces": MAX_WINDOW_WORDPIECES,
        "distance_metric": "cosine_similarity_via_l2_normalized_inner_product",
        "faiss_index_type": "IndexIDMap2(IndexFlatIP)",
        "document_ids": doc_ids,
        "total_indexed_chunks": len(prev_chunks_map),
        "total_indexed_vectors": int(index.ntotal),
        "multi_window_chunks": multi_win_count,
        "build_timestamp": built_at,
        "last_sync_mode": "full_rebuild" if rebuilt else "incremental",
    }

    _publish_index_atomic(target_dir, index, mapping_out, manifest_out, expected_dim=dim)

    return {
        "completed_at": built_at,
        "vector_index_dir": str(target_dir),
        "rebuilt": rebuilt,
        "rebuild_reason": load_reason if rebuilt else None,
        "postgres_chunks_count": len(pg_chunks),
        "added_chunks": len(added_cids),
        "modified_chunks": len(modified_cids),
        "deleted_chunks": len(deleted_cids),
        "unchanged_chunks": len(unchanged_cids),
        "embeddings_generated": len(window_records),
        "multi_window_chunks_count": multi_win_count,
        "total_indexed_chunks": len(prev_chunks_map),
        "total_indexed_vectors": int(index.ntotal),
        "id_collisions_resolved": collision_count,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
    }


def rebuild_faiss_index(env_path=None, vector_index_dir=None, chunks_override=None):
    """Rebuild the complete FAISS index cleanly from PostgreSQL."""
    return sync_faiss_index(
        env_path=env_path,
        vector_index_dir=vector_index_dir,
        force_rebuild=True,
        chunks_override=chunks_override,
    )


def search_faiss(
    query_text,
    top_k=5,
    document_id=None,
    content_type=None,
    vector_index_dir=None,
    env_path=None,
    chunks_override=None,
    hydrate=True,
    allowed_document_ids=None,
):
    """Embed query on CPU, search cached FAISS index, group windows by chunk_id, and hydrate from PostgreSQL."""
    if not query_text or not str(query_text).strip():
        return []

    allowed_doc_set = (
        {str(d).strip() for d in allowed_document_ids if str(d or "").strip()}
        if allowed_document_ids is not None
        else None
    )
    if allowed_doc_set is not None and not allowed_doc_set:
        return []

    settings = config.load_env_settings(env_path=env_path)
    target_dir = Path(vector_index_dir) if vector_index_dir else Path(settings["vector_index_dir"])
    dim = int(settings["embedding_dimension"])
    model_name = settings["embedding_model"]

    ok, reason, loaded = _get_cached_live_index(target_dir, expected_dim=dim)
    if not ok:
        raise RuntimeError(f"FAISS vector index is not ready in {target_dir}: {reason}")

    index = loaded["index"]
    mapping = loaded["mapping"]
    if int(index.ntotal) == 0:
        return []

    model = _get_model(model_name)
    q_vec = embed_texts_cpu([str(query_text).strip()], model=model, batch_size=1, expected_dim=dim)

    is_filtered = bool(document_id or allowed_doc_set is not None or content_type)
    raw_k = (
        min(int(index.ntotal), max(int(top_k) * 20, 250))
        if is_filtered
        else min(int(index.ntotal), max(int(top_k) * 6, 30))
    )
    scores, vec_ids = index.search(q_vec, raw_k)

    best_by_chunk = {}
    for score, vid in zip(scores[0], vec_ids[0]):
        if int(vid) <= 0:
            continue
        vmeta = mapping["vectors"].get(str(int(vid)))
        if not vmeta:
            continue
        cid = vmeta["chunk_id"]
        cmeta = mapping["chunks"].get(cid, {})
        cand_doc_id = str(cmeta.get("document_id") or "")
        if document_id and cand_doc_id != str(document_id):
            continue
        if allowed_doc_set is not None and cand_doc_id not in allowed_doc_set:
            continue
        if content_type and cmeta.get("content_type") != str(content_type):
            continue

        sc = float(score)
        prev = best_by_chunk.get(cid)
        if prev is None or sc > prev["score"]:
            best_by_chunk[cid] = {
                "chunk_id": cid,
                "score": sc,
                "matched_vector_id": int(vid),
                "matched_window_id": vmeta["window_id"],
                "matched_window_number": vmeta["window_number"],
                "total_windows": vmeta["total_windows"],
                "document_id": cmeta.get("document_id"),
                "content_type": cmeta.get("content_type"),
                "chunk_type": cmeta.get("chunk_type"),
                "page_numbers": cmeta.get("page_numbers"),
            }

    ranked = sorted(best_by_chunk.values(), key=lambda x: (-x["score"], x["chunk_id"]))[: int(top_k)]
    if not ranked:
        return []
    if not hydrate:
        return [
            {
                **item,
                "score": round(item["score"], 6),
            }
            for item in ranked
        ]

    top_cids = [r["chunk_id"] for r in ranked]
    # Hydrate full original chunk text and metadata from PostgreSQL (never duplicated in FAISS)
    if chunks_override is not None:
        pg_records = {str(c["chunk_id"]): c for c in chunks_override if str(c["chunk_id"]) in set(top_cids)}
    else:
        pg_records = database.fetch_chunks_by_ids(top_cids, env_path=env_path)

    results = []
    for item in ranked:
        cid = item["chunk_id"]
        rec = pg_records.get(cid)
        if not rec:
            continue
        results.append({
            "chunk_id": cid,
            "score": round(item["score"], 6),
            "matched_vector_id": item["matched_vector_id"],
            "matched_window_id": item["matched_window_id"],
            "matched_window_number": item["matched_window_number"],
            "total_windows": item["total_windows"],
            "document_id": rec.get("document_id"),
            "original_filename": rec.get("original_filename"),
            "content_type": rec.get("content_type"),
            "chunk_type": rec.get("chunk_type"),
            "section_title": rec.get("section_title"),
            "page_numbers": rec.get("page_numbers"),
            "source_element_ids": rec.get("source_element_ids"),
            "bounding_boxes": rec.get("bounding_boxes"),
            "relationships": rec.get("relationships"),
            "quality_status": rec.get("quality_status"),
            "source_references": rec.get("source_references"),
            "content": rec.get("content"),
        })
    return results


def search_keyword(
    query_text,
    top_k=5,
    document_id=None,
    content_type=None,
    env_path=None,
    hydrate=True,
    conn=None,
    allowed_document_ids=None,
):
    """Run parameterized PostgreSQL full-text search and optionally hydrate full chunk rows."""
    if not query_text or not str(query_text).strip():
        return []

    fts_hits = database.search_chunks_full_text(
        str(query_text).strip(),
        limit=int(top_k),
        content_type=content_type,
        document_id=document_id,
        allowed_document_ids=allowed_document_ids,
        env_path=env_path,
        conn=conn,
    )
    if not fts_hits:
        return []
    if not hydrate:
        return [
            {
                "chunk_id": h["chunk_id"],
                "score": round(float(h["rank_score"]), 6),
                "document_id": h.get("document_id"),
                "content_type": h.get("content_type"),
                "chunk_type": h.get("chunk_type"),
                "section_title": h.get("section_title"),
                "page_numbers": h.get("page_numbers"),
                "quality_status": h.get("quality_status"),
            }
            for h in fts_hits
        ]

    top_cids = [h["chunk_id"] for h in fts_hits]
    pg_records = database.fetch_chunks_by_ids(top_cids, env_path=env_path, conn=conn)
    results = []
    for h in fts_hits:
        cid = h["chunk_id"]
        rec = pg_records.get(cid)
        if not rec:
            continue
        results.append({
            "chunk_id": cid,
            "score": round(float(h["rank_score"]), 6),
            "document_id": rec.get("document_id"),
            "original_filename": rec.get("original_filename"),
            "content_type": rec.get("content_type"),
            "chunk_type": rec.get("chunk_type"),
            "section_title": rec.get("section_title"),
            "page_numbers": rec.get("page_numbers"),
            "source_element_ids": rec.get("source_element_ids"),
            "bounding_boxes": rec.get("bounding_boxes"),
            "relationships": rec.get("relationships"),
            "quality_status": rec.get("quality_status"),
            "source_references": rec.get("source_references"),
            "content": rec.get("content"),
        })
    return results


def _query_norm_key(text):
    """Normalize query text for deduplicating identical and near-identical queries."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _dedupe_and_filter_expansions(original_query, candidates, max_expansions=MAX_EXPANDED_QUERIES):
    """Enforce safeguards: cap count, remove duplicates/original, reject empty or overly long queries."""
    cap = max(0, min(int(max_expansions), MAX_EXPANDED_QUERIES))
    if cap == 0 or not isinstance(candidates, list):
        return []

    seen_keys = {_query_norm_key(original_query)}
    kept = []
    for raw_item in candidates:
        if not isinstance(raw_item, str):
            continue
        if "\n" in raw_item or "\r" in raw_item:
            continue
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", raw_item).strip().strip('"\'')
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) < 2 or len(cleaned) > MAX_EXPANDED_QUERY_CHARS:
            continue
        if len(cleaned.split()) > MAX_EXPANDED_QUERY_WORDS:
            continue
        key = _query_norm_key(cleaned)
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        kept.append(cleaned)
        if len(kept) >= cap:
            break
    return kept


def build_query_expansion_prompt(query_text, max_expansions=MAX_EXPANDED_QUERIES):
    """Build a lightweight, meaning-preserving Gemini prompt for Stage 15.1 query expansion."""
    cap = max(1, min(int(max_expansions), MAX_EXPANDED_QUERIES))
    return f"""Generate up to {cap} concise alternative search queries for retrieving relevant passages from business emails or financial/corporate documents.

Rules:
1. Preserve the EXACT original meaning and intent of the user question.
2. Standard document titles & abbreviations: when a question refers to generic business or financial reports such as "financial statement", "balance sheet", or "policy manual", emit one concise query using the standard title (e.g. "Statement of Financial Position" for assets/liabilities/equity, "Income Statement" for revenue/expenses, or "Cash Flow Statement" for cash flows), and expand obvious acronyms when clearly unambiguous. Do NOT guess unknown facts.
3. Keep each expanded query concise (3-8 words) targeting ONE source or statement title so keyword search matches accurately; NEVER combine two alternative titles (like "Statement of Financial Position" and "Balance Sheet") into the same query.
4. When a question compares two or more distinct sources, visuals, statements, or items (e.g. "Compare A with B"), make separate queries targeting each item/source individually so both sides are retrieved.
5. Do NOT answer the question.
6. Do NOT invent new facts, figures, dates, company names, entities, or unsupported acronyms.
7. Return ONLY valid JSON matching:
{{"expanded_queries": ["query 1", "query 2", "query 3"]}}

User query: {query_text}"""


def _default_expand_text_fn(api_key, prompt, model_name):
    """Call Gemini generate_content once for lightweight query expansion."""
    client = genai.Client(api_key=api_key)
    return client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
        ),
    )


def expand_query(
    query_text,
    max_expansions=MAX_EXPANDED_QUERIES,
    credential_label="KEY_1",
    model_name=None,
    env_path=None,
    expand_fn=None,
):
    """Generate up to 3 meaning-preserving alternative queries with deterministic fallback."""
    original_q = str(query_text or "").strip()
    target_model = model_name or gemini_vision.MODEL_NAME
    if not original_q:
        return {
            "original_query": "",
            "expanded_queries": [],
            "all_queries": [],
            "expansion_succeeded": False,
            "fallback_used": False,
            "error_category": "INVALID_INPUT",
            "fallback_reason": "Empty query.",
            "credential_label": credential_label,
            "model_name": target_model,
        }

    if len(original_q) > MAX_ORIGINAL_QUERY_FOR_EXPANSION:
        return {
            "original_query": original_q,
            "expanded_queries": [],
            "all_queries": [original_q],
            "expansion_succeeded": False,
            "fallback_used": True,
            "error_category": "QUERY_TOO_LONG",
            "fallback_reason": f"Query length exceeded {MAX_ORIGINAL_QUERY_FOR_EXPANSION} characters; skipped expansion.",
            "credential_label": credential_label,
            "model_name": target_model,
        }

    credentials = gemini_vision.load_api_credentials(env_path=env_path)
    secret_list = list(credentials.values())
    api_key = credentials.get(credential_label)
    if not api_key and expand_fn is None:
        return {
            "original_query": original_q,
            "expanded_queries": [],
            "all_queries": [original_q],
            "expansion_succeeded": False,
            "fallback_used": True,
            "error_category": "INVALID_CREDENTIALS",
            "fallback_reason": f"Credential '{credential_label}' is not configured.",
            "credential_label": credential_label,
            "model_name": target_model,
        }

    prompt = build_query_expansion_prompt(original_q, max_expansions=max_expansions)
    caller = expand_fn if expand_fn is not None else _default_expand_text_fn

    try:
        # Single non-retried call without key rotation; any error falls back cleanly to original_q.
        response = caller(api_key or "mock-key", prompt, target_model)
        raw_text = str(getattr(response, "text", None) or "").strip()
        if raw_text.startswith("```"):
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
            raw_text = re.sub(r"\s*```$", "", raw_text).strip()
        if not raw_text:
            raise ValueError("Empty response from Gemini query expansion.")

        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("expanded_queries"), list):
            raise ValueError("Expected JSON object with 'expanded_queries' list.")

        expanded = _dedupe_and_filter_expansions(
            original_q,
            parsed.get("expanded_queries"),
            max_expansions=max_expansions,
        )
        return {
            "original_query": original_q,
            "expanded_queries": expanded,
            "all_queries": [original_q] + expanded,
            "expansion_succeeded": True,
            "fallback_used": False,
            "error_category": None,
            "fallback_reason": None,
            "credential_label": credential_label,
            "model_name": target_model,
        }
    except Exception as exc:
        if isinstance(exc, (json.JSONDecodeError, ValueError, TypeError)):
            category = "MALFORMED_RESPONSE"
        else:
            category, _retryable, _hint = gemini_vision.classify_api_error(exc)
        safe_reason = gemini_vision.sanitize_text(f"{type(exc).__name__}: {exc}", secret_list)
        logger.warning("Stage 15.1 query expansion fallback (%s): %s", category, safe_reason)
        return {
            "original_query": original_q,
            "expanded_queries": [],
            "all_queries": [original_q],
            "expansion_succeeded": False,
            "fallback_used": True,
            "error_category": category,
            "fallback_reason": safe_reason,
            "credential_label": credential_label,
            "model_name": target_model,
        }


def get_last_hybrid_trace():
    """Return a copy of the latest sanitized Stage 15.1 retrieval debug trace."""
    return dict(_LAST_HYBRID_TRACE) if isinstance(_LAST_HYBRID_TRACE, dict) else None


def _parse_date_bounds(token):
    """Parse a date token into (start_date, end_date, iso_str) or None without guessing ambiguous text."""
    s = str(token or "").strip().strip(".,;?!\"'")
    if not s:
        return None

    # Exclude fiscal year spans like 2024-25 so prose fiscal years are never mistaken for date filters
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return None

    # ISO YYYY-MM-DD or timestamp
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$", s)
    if m_iso:
        try:
            d = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return (d, d, s)
        except ValueError:
            return None

    # RFC 2822 email date (preserves original string)
    try:
        dt = parsedate_to_datetime(s)
        d = dt.astimezone(timezone.utc).date() if dt.tzinfo else dt.date()
        return (d, d, s)
    except (ValueError, TypeError, OverflowError, IndexError):
        pass

    # Explicit DD Month YYYY or Month DD, YYYY
    m_dmy = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", s)
    if m_dmy and m_dmy.group(2).lower() in _MONTH_MAP:
        try:
            d = date(int(m_dmy.group(3)), _MONTH_MAP[m_dmy.group(2).lower()], int(m_dmy.group(1)))
            return (d, d, s)
        except ValueError:
            return None

    m_mdy = re.match(r"^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$", s)
    if m_mdy and m_mdy.group(1).lower() in _MONTH_MAP:
        try:
            d = date(int(m_mdy.group(3)), _MONTH_MAP[m_mdy.group(1).lower()], int(m_mdy.group(2)))
            return (d, d, s)
        except ValueError:
            return None

    # Month YYYY (e.g. "December 2026")
    m_my = re.match(r"^([A-Za-z]+)\s+(\d{4})$", s)
    if m_my and m_my.group(1).lower() in _MONTH_MAP:
        yr = int(m_my.group(2))
        mo = _MONTH_MAP[m_my.group(1).lower()]
        last_d = calendar.monthrange(yr, mo)[1]
        return (date(yr, mo, 1), date(yr, mo, last_d), s)

    # Full 4-digit year (YYYY)
    m_yr = re.fullmatch(r"(19\d{2}|20\d{2})", s)
    if m_yr:
        yr = int(m_yr.group(1))
        return (date(yr, 1, 1), date(yr, 12, 31), s)

    return None


def _extract_source_date_info(rec):
    """Extract normalized UTC timestamp + date strictly from source date metadata (never DB created_at or filename)."""
    srefs = rec.get("source_references") or rec.get("sample_source_refs") or {}
    dmeta = rec.get("document_metadata") or {}
    rels = rec.get("relationships") or {}

    raw_date = None
    for src in (srefs, dmeta, rels):
        if not isinstance(src, dict):
            continue
        for key in ("date", "sent_date", "document_date", "publication_date"):
            val = str(src.get(key) or "").strip()
            if val:
                raw_date = val
                break
        if raw_date:
            break

    if not raw_date:
        return None

    # Full datetime parsing when time/timezone exists
    try:
        dt = parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        return {
            "raw_date": raw_date,
            "date": dt_utc.date(),
            "timestamp": dt_utc.timestamp(),
        }
    except (ValueError, TypeError, OverflowError, IndexError):
        pass

    try:
        iso_norm = raw_date.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        return {
            "raw_date": raw_date,
            "date": dt_utc.date(),
            "timestamp": dt_utc.timestamp(),
        }
    except (ValueError, TypeError, OverflowError):
        pass

    parsed = _parse_date_bounds(raw_date)
    if not parsed:
        return None
    d_start, _d_end, _ = parsed
    dt_utc = datetime(d_start.year, d_start.month, d_start.day, tzinfo=timezone.utc)
    return {
        "raw_date": raw_date,
        "date": d_start,
        "timestamp": dt_utc.timestamp(),
    }


def _extract_sender_string(rec):
    """Return lowercase sender/from metadata string if stored, else empty string."""
    srefs = rec.get("source_references") or rec.get("sample_source_refs") or {}
    dmeta = rec.get("document_metadata") or {}
    parts = []
    for src in (srefs, dmeta):
        if not isinstance(src, dict):
            continue
        for key in ("sender", "from"):
            val = str(src.get(key) or "").strip()
            if val:
                parts.append(val)
    return " ".join(parts).strip()


def _extract_doc_type_norm(rec):
    """Return normalized document type ('pdf', 'eml', 'docx', 'xlsx', 'csv', 'txt', 'md', or raw) from stored metadata."""
    srefs = rec.get("source_references") or rec.get("sample_source_refs") or {}
    dmeta = rec.get("document_metadata") or {}
    raw = str(
        rec.get("document_type")
        or srefs.get("file_format")
        or srefs.get("document_type")
        or ""
    ).strip().lower().lstrip(".")
    if raw in ("eml", "email") or srefs.get("email_subject") or srefs.get("message_id") or dmeta.get("message_id"):
        return "eml"
    if raw in ("pdf", "docx", "xlsx", "csv", "txt", "md"):
        return raw
    fname = str(rec.get("original_filename") or "").lower().strip()
    for ext, fmt in (
        (".pdf", "pdf"),
        (".docx", "docx"),
        (".xlsx", "xlsx"),
        (".csv", "csv"),
        (".txt", "txt"),
        (".md", "md"),
    ):
        if fname.endswith(ext):
            return fmt
    return raw


def parse_metadata_intent(question):
    """Deterministically extract hard metadata filters and soft metadata preferences without an LLM call."""
    q = str(question or "").strip()
    q_low = q.lower()

    intent = {
        "hard_filenames": [],
        "hard_doc_ids": [],
        "hard_message_ids": [],
        "hard_thread_terms": [],
        "hard_sender_terms": [],
        "hard_doc_types": [],
        "hard_date_range": None,  # (start_date_or_None, end_date_or_None)
        "preferred_sender_terms": [],
        "preferred_doc_types": [],
        "preferred_doc_terms": [],
        "date_preference": None,  # "latest" | "oldest" | None
        "page_position_preference": None,  # "last" | None
        "comparison_mode": False,
        "has_hard_filter": False,
        "has_soft_preferences": False,
    }
    if not q:
        return intent

    # 1. Historical / multi-version comparison cues (prevents latest-only penalty on older versions)
    if re.search(
        r"\b(?:compare|comparison|versus|vs\.?|difference between)\b.*\b(?:original|earlier|older|previous|initial|revised|updated|latest|new(?:er)?)\b"
        r"|\boriginal\b.*\bwith\b.*\brevised\b",
        q_low,
    ):
        intent["comparison_mode"] = True

    # 2. Exact filenames with extension
    for m in re.finditer(r"\b([\w\-.]+\.(?:pdf|eml|msg|txt|md|docx|xlsx|csv))\b", q, flags=re.IGNORECASE):
        fname = m.group(1).strip()
        if fname.lower() not in [x.lower() for x in intent["hard_filenames"]]:
            intent["hard_filenames"].append(fname)

    # Explicit "document/file/pdf named <name>"
    m_named = re.search(
        r"\b(?:pdf|file|document|eml|email|report|spreadsheet|workbook|csv|markdown|docx|xlsx)\s+(?:named|called)\s+['\"]?([\w\-. ]+\.(?:pdf|eml|msg|txt|md|docx|xlsx|csv)|[\w\-]{3,})['\"]?",
        q,
        flags=re.IGNORECASE,
    )
    if m_named:
        val = m_named.group(1).strip()
        if val.lower() not in [x.lower() for x in intent["hard_filenames"]]:
            intent["hard_filenames"].append(val)

    # Explicit Message-IDs (<...>) and thread IDs
    for mid in re.findall(r"<[^<>\s]+@[^<>\s]+>", q):
        intent["hard_message_ids"].append(mid.lower())
    m_thread = re.search(r"\bthread(?:\s+id)?[:\s]+['\"]?([A-Za-z0-9_\-<>@.]+)['\"]?", q, flags=re.IGNORECASE)
    if m_thread:
        intent["hard_thread_terms"].append(m_thread.group(1).strip())

    # 3. Document type (hard ONLY on explicit exclusivity, soft otherwise)
    # Distinguish questions about an email address printed inside a document from questions targeting .eml email files
    q_for_eml_type = re.sub(
        r"\b(?:e-?mail\s+address(?:es)?|(?:correspondence|contact|public|enquiry|enquiries|support)\s+e-?mail|e-?mail\s+(?:printed|listed|shown|stated|found|given)\s+(?:on|in))\b",
        " ",
        q_low,
    )
    if re.search(r"\b(?:only(?:\s+search|\s+use|\s+include)?\s+emails?|emails?\s+only|only\s+in\s+emails?)\b", q_for_eml_type):
        intent["hard_doc_types"].append("eml")
    elif re.search(r"\b(?:emails?|e-mail|his\s+last\s+email|her\s+last\s+email|inbox|in\s+the\s+email)\b", q_for_eml_type):
        intent["preferred_doc_types"].append("eml")

    if re.search(r"\b(?:only(?:\s+search|\s+use|\s+include)?\s+pdfs?|pdfs?\s+only|only\s+in\s+pdfs?)\b", q_low):
        intent["hard_doc_types"].append("pdf")
    elif re.search(r"\b(?:pdf\s+(?:report|page|file|document)|the\s+pdf|in\s+pdf|attached\s+(?:pdf|report|document)|supplied\s+attachment)\b", q_low):
        intent["preferred_doc_types"].append("pdf")

    format_cues = [
        ("docx", r"\b(?:only(?:\s+search|\s+use)?\s+(?:docx|word\s+docs?)|docx\s+only)\b", r"\b(?:docx|word\s+document|word\s+doc)\b"),
        ("xlsx", r"\b(?:only(?:\s+search|\s+use)?\s+(?:xlsx|excel|spreadsheets?|workbooks?)|(?:xlsx|excel)\s+only)\b", r"\b(?:xlsx|excel|spreadsheet|workbook|worksheet|sheet\s+tab)\b"),
        ("csv", r"\b(?:only(?:\s+search|\s+use)?\s+csvs?|csv\s+only)\b", r"\b(?:csv(?:\s+file)?)\b"),
        ("txt", r"\b(?:only(?:\s+search|\s+use)?\s+(?:txt|text\s+files?)|txt\s+only)\b", r"\b(?:txt\s+file|plain\s+text\s+file|notes\.txt)\b"),
        ("md", r"\b(?:only(?:\s+search|\s+use)?\s+(?:md|markdown)|markdown\s+only)\b", r"\b(?:markdown(?:\s+file)?|\.md\s+file)\b"),
    ]
    for fmt_name, hard_pat, soft_pat in format_cues:
        if re.search(hard_pat, q_low):
            if fmt_name not in intent["hard_doc_types"]:
                intent["hard_doc_types"].append(fmt_name)
        elif re.search(soft_pat, q_low):
            if fmt_name not in intent["preferred_doc_types"]:
                intent["preferred_doc_types"].append(fmt_name)

    if re.search(r"\b(?:final|last|closing|back)\s+(?:page|sheet|tab)\b", q_low):
        intent["page_position_preference"] = "last"

    # 4. Sender extraction (hard only on explicit exclusivity; soft otherwise)
    def _clean_sender_candidate(raw_cand):
        tok = str(raw_cand or "").strip().strip(".,;?!\"'")
        if not tok:
            return None
        words = tok.split()
        trailing_stops = {
            "about", "regarding", "on", "in", "for", "with", "to", "from",
            "since", "before", "after", "between", "and", "or", "that", "which",
            "whose", "asking", "mentioning", "quoting", "containing",
        }
        while words and words[-1].lower() in (trailing_stops | _SENDER_STOPWORDS):
            words.pop()
        tok = " ".join(words).strip()
        if not tok:
            return None
        tok_low = tok.lower()
        if tok_low in _SENDER_STOPWORDS or tok_low in _MONTH_MAP or re.fullmatch(r"\d{2,4}", tok_low):
            return None
        # Reject month-year strings like "December 2026"
        if _parse_date_bounds(tok) is not None:
            return None
        return tok

    m_hard_sender = re.search(
        r"\b(?:only(?:\s+search|\s+use)?\s+(?:emails?\s+|documents?\s+|messages?\s+)?from|exclusively\s+from|sent\s+only\s+by)\s+([A-Za-z0-9._%+\-@]+(?:\s+[A-Za-z0-9._%+\-@]+)?)",
        q,
        flags=re.IGNORECASE,
    )
    if m_hard_sender:
        cand = _clean_sender_candidate(m_hard_sender.group(1))
        if cand:
            intent["hard_sender_terms"].append(cand)
    else:
        for pat in (
            r"\bemails?\s+from\s+([A-Za-z0-9._%+\-@]+)",
            r"\bwhat\s+did\s+([A-Z][a-zA-Z0-9._%+\-@]{1,30})\s+(?:say|mention|write|send|quote|ask)",
            r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b",
        ):
            for sm in re.finditer(pat, q):
                cand = _clean_sender_candidate(sm.group(1))
                if cand and cand not in intent["preferred_sender_terms"]:
                    intent["preferred_sender_terms"].append(cand)

    # Soft named document cues ("according to the <name>") without creating hard filters
    m_acc = re.search(r"\baccording\s+to\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9\s\-]{2,40}?)(?:,|\.|what|how|when|which|$)", q_low)
    if m_acc:
        phrase = m_acc.group(1).strip()
        if phrase and phrase not in _SENDER_STOPWORDS:
            intent["preferred_doc_terms"].append(phrase)

    # 5. Date constraints & preferences
    date_pat = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|[A-Za-z]+\s+\d{4}|(?:19|20)\d{2})"
    m_between = re.search(rf"\bbetween\s+({date_pat})\s+and\s+({date_pat})\b", q, flags=re.IGNORECASE)
    if m_between:
        b1 = _parse_date_bounds(m_between.group(1))
        b2 = _parse_date_bounds(m_between.group(2))
        if b1 and b2:
            intent["hard_date_range"] = (min(b1[0], b2[0]), max(b1[1], b2[1]))

    if intent["hard_date_range"] is None:
        m_after = re.search(rf"\b(after|since)\s+({date_pat})\b", q, flags=re.IGNORECASE)
        m_before = re.search(rf"\b(before|prior\s+to|until)\s+({date_pat})\b", q, flags=re.IGNORECASE)
        start_d = None
        end_d = None
        if m_after:
            b_after = _parse_date_bounds(m_after.group(2))
            if b_after:
                # "after X" is strictly > X; "since X" is >= X
                start_d = (b_after[1] + timedelta(days=1)) if m_after.group(1).lower() == "after" else b_after[0]
        if m_before:
            b_before = _parse_date_bounds(m_before.group(2))
            if b_before:
                # "before / prior to X" is strictly < X; "until X" is <= X
                end_d = (b_before[0] - timedelta(days=1)) if m_before.group(1).lower() in ("before", "prior to") else b_before[1]
        if start_d or end_d:
            intent["hard_date_range"] = (start_d, end_d)

    if intent["hard_date_range"] is None:
        m_from_date = re.search(
            rf"\b(?:documents?|emails?|files?|records?|messages?|reports?)\s+(?:from|in|dated)\s+({date_pat})\b"
            rf"|\bonly\b.*\b(?:from|in)\s+({date_pat})\b",
            q,
            flags=re.IGNORECASE,
        )
        if m_from_date:
            raw_tok = m_from_date.group(1) or m_from_date.group(2)
            bounds = _parse_date_bounds(raw_tok)
            if bounds:
                intent["hard_date_range"] = (bounds[0], bounds[1])

    if not intent["comparison_mode"]:
        if re.search(r"\b(?:latest|most\s+recent|newest|last\s+email|most\s+up[- ]to[- ]date)\b", q_low):
            intent["date_preference"] = "latest"
        elif re.search(r"\b(?:oldest|earliest|first\s+email|initial\s+email|first\s+quotation)\b", q_low):
            intent["date_preference"] = "oldest"

    intent["has_hard_filter"] = bool(
        intent["hard_filenames"]
        or intent["hard_doc_ids"]
        or intent["hard_message_ids"]
        or intent["hard_thread_terms"]
        or intent["hard_sender_terms"]
        or intent["hard_doc_types"]
        or intent["hard_date_range"] is not None
    )
    intent["has_soft_preferences"] = bool(
        intent["preferred_sender_terms"]
        or intent["preferred_doc_types"]
        or intent["preferred_doc_terms"]
        or intent["date_preference"]
        or intent["page_position_preference"]
        or intent["comparison_mode"]
    )
    return intent


def _build_catalog_from_chunks(chunks):
    """Build a per-document metadata catalog from in-memory chunk records (for tests with chunks_override)."""
    by_doc = {}
    for ch in (chunks or []):
        did = str(ch.get("document_id") or "").strip()
        if not did:
            continue
        entry = by_doc.setdefault(did, {
            "document_id": did,
            "original_filename": ch.get("original_filename") or did,
            "document_type": ch.get("document_type") or "",
            "total_pages": 0,
            "document_metadata": dict(ch.get("document_metadata") or {}),
            "sample_source_refs": dict(ch.get("source_references") or {}),
            "relationships": dict(ch.get("relationships") or {}),
        })
        pg_nums = [int(p) for p in (ch.get("page_numbers") or []) if p is not None]
        if pg_nums:
            entry["total_pages"] = max(int(entry["total_pages"] or 0), max(pg_nums))
        if not entry["sample_source_refs"] and ch.get("source_references"):
            entry["sample_source_refs"] = dict(ch["source_references"])
    return list(by_doc.values())


def _filename_matches_exact(doc_filename, requested_name):
    """Exact case-insensitive basename (or exact stem when requested without extension) avoiding similar-name collisions."""
    fname = Path(str(doc_filename or "")).name.strip().lower()
    req = Path(str(requested_name or "")).name.strip().lower()
    if not fname or not req:
        return False
    if "." in req:
        return fname == req
    return fname == req or Path(fname).stem == req


def resolve_metadata_constraints(intent, doc_catalog, explicit_document_id=None):
    """Resolve explicit hard filters against stored document metadata safely without guessing unresolved targets."""
    trace = {
        "intent": {
            "hard_filenames": list(intent.get("hard_filenames") or []),
            "hard_sender_terms": list(intent.get("hard_sender_terms") or []),
            "hard_doc_types": list(intent.get("hard_doc_types") or []),
            "hard_date_range": (
                [d.isoformat() if d else None for d in intent["hard_date_range"]]
                if intent.get("hard_date_range")
                else None
            ),
            "preferred_sender_terms": list(intent.get("preferred_sender_terms") or []),
            "preferred_doc_types": list(intent.get("preferred_doc_types") or []),
            "preferred_doc_terms": list(intent.get("preferred_doc_terms") or []),
            "date_preference": intent.get("date_preference"),
            "page_position_preference": intent.get("page_position_preference"),
            "comparison_mode": bool(intent.get("comparison_mode")),
        },
        "hard_filter_requested": bool(intent.get("has_hard_filter")),
        "hard_filter_applied": False,
        "resolved_document_ids": None,
        "unresolved_filter_warning": None,
        "soft_preferences_active": bool(intent.get("has_soft_preferences")),
        "metadata_reasons_applied": [],
    }

    if not intent.get("has_hard_filter"):
        return None, trace

    matched_ids = []
    reasons = set()

    for doc in (doc_catalog or []):
        did = str(doc.get("document_id") or "").strip()
        if not did:
            continue
        if explicit_document_id and did != str(explicit_document_id):
            continue

        ok = True
        # Filenames (exact match only; similar names do not match)
        if intent["hard_filenames"]:
            if any(_filename_matches_exact(doc.get("original_filename"), req) for req in intent["hard_filenames"]):
                reasons.add("explicit_document_filter")
            else:
                ok = False

        # Doc IDs
        if ok and intent["hard_doc_ids"]:
            if did in set(intent["hard_doc_ids"]):
                reasons.add("explicit_document_filter")
            else:
                ok = False

        # Document types
        if ok and intent["hard_doc_types"]:
            dtype = _extract_doc_type_norm(doc)
            if dtype in set(intent["hard_doc_types"]):
                reasons.add("document_type_filter")
            else:
                ok = False

        # Sender terms (word-boundary match so "john" never matches "johnson")
        if ok and intent["hard_sender_terms"]:
            sender_str = _extract_sender_string(doc).lower()
            if sender_str and all(
                re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", sender_str)
                for term in intent["hard_sender_terms"]
            ):
                reasons.add("explicit_sender_filter")
            else:
                ok = False

        # Message-IDs or thread constraints
        if ok and (intent["hard_message_ids"] or intent["hard_thread_terms"]):
            msg_ids, ref_ids, tid = _email_thread_info(doc)
            all_ids = msg_ids | ref_ids
            m_ok = True
            if intent["hard_message_ids"] and not (set(intent["hard_message_ids"]) & all_ids):
                m_ok = False
            if intent["hard_thread_terms"]:
                t_ok = any(
                    (tid and term.lower() == tid.lower()) or any(term.lower() in mid for mid in all_ids)
                    for term in intent["hard_thread_terms"]
                )
                if not t_ok:
                    m_ok = False
            if m_ok:
                reasons.add("thread_constraint")
            else:
                ok = False

        # Hard source date range (strictly source date; missing/invalid date never falsely matches)
        if ok and intent["hard_date_range"] is not None:
            d_info = _extract_source_date_info(doc)
            start_d, end_d = intent["hard_date_range"]
            if d_info is None:
                ok = False
            else:
                src_d = d_info["date"]
                if start_d is not None and src_d < start_d:
                    ok = False
                if end_d is not None and src_d > end_d:
                    ok = False
            if ok:
                reasons.add("explicit_date_filter")

        if ok:
            matched_ids.append(did)

    if matched_ids:
        trace["hard_filter_applied"] = True
        trace["resolved_document_ids"] = matched_ids
        trace["metadata_reasons_applied"] = sorted(reasons)
        return matched_ids, trace

    # Unresolved hard filter: NEVER silently apply a wrong/empty filter; continue unfiltered with clear notice
    trace["hard_filter_applied"] = False
    trace["resolved_document_ids"] = None
    trace["unresolved_filter_warning"] = (
        "Requested metadata constraint could not be reliably matched to indexed documents; "
        "continued with unfiltered retrieval."
    )
    return None, trace


def _score_metadata_boost(rec, fused_item, intent, date_bounds):
    """Compute a strictly bounded, relevance-gated metadata boost without overriding genuine relevance."""
    base_rrf = float(fused_item.get("rrf_score") or 0.0)
    faiss_sc = fused_item.get("faiss_score")
    fts_sc = fused_item.get("fts_score")

    # Relevance gate: unrelated chunks with weak semantic match and zero keyword match never get boosted
    if base_rrf <= 0.0:
        return 0.0, [], None
    if (fts_sc is None or float(fts_sc) <= 0.0) and (faiss_sc is not None and float(faiss_sc) < MIN_FAISS_RELEVANCE_FOR_BOOST):
        return 0.0, [], None

    raw_boost = 0.0
    reasons = []

    dtype = _extract_doc_type_norm(rec)
    if intent.get("preferred_doc_types") and dtype in set(intent["preferred_doc_types"]):
        raw_boost += 0.0015
        reasons.append("document_type_preference")

    sender_str = _extract_sender_string(rec).lower()
    if sender_str and intent.get("preferred_sender_terms"):
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", sender_str)
            for term in intent["preferred_sender_terms"]
        ):
            raw_boost += 0.0025
            reasons.append("sender_match")

    if intent.get("preferred_doc_terms"):
        fname_norm = re.sub(r"[^a-z0-9]+", " ", Path(str(rec.get("original_filename") or "")).stem.lower()).strip()
        subj_norm = re.sub(
            r"[^a-z0-9]+",
            " ",
            str((rec.get("source_references") or {}).get("email_subject") or (rec.get("document_metadata") or {}).get("subject") or "").lower(),
        ).strip()
        combined_title = f"{fname_norm} {subj_norm}".strip()
        if any(term in combined_title for term in intent["preferred_doc_terms"]):
            raw_boost += 0.0020
            reasons.append("document_name_preference")

    d_info = _extract_source_date_info(rec)
    src_date_raw = d_info["raw_date"] if d_info else None
    if d_info and intent.get("comparison_mode"):
        raw_boost += 0.0020
        reasons.append("comparison_version_preserved")
    elif d_info and intent.get("date_preference") in ("latest", "oldest") and date_bounds:
        min_ts, max_ts = date_bounds
        if max_ts > min_ts:
            norm = (d_info["timestamp"] - min_ts) / (max_ts - min_ts)
            weight = norm if intent["date_preference"] == "latest" else (1.0 - norm)
            raw_boost += 0.0010 + (0.0035 * weight)
        else:
            raw_boost += 0.0015
        reasons.append("date_preference")

    cap = min(MAX_METADATA_BOOST, MAX_METADATA_BOOST_RATIO * base_rrf)
    return round(min(cap, raw_boost), 8), reasons, src_date_raw


def _has_statement_scope_intent(query_text):
    """Return True when a query asks about an audit opinion scope or a primary statement total."""
    q_low = str(query_text or "").lower()
    if re.search(r"\b(?:auditor(?:'s)?|audit)\s+opinion\b|\bopinion\s+on\s+the\s+financial\s+statements\b", q_low):
        return True
    if re.search(r"\b(?:misstatements?|reporting\s+threshold)\b", q_low):
        return True
    has_total = bool(
        re.search(r"\btotal\s+(?:assets|liabilities|equity|income|expenditure|revenue|net\s+assets)\b", q_low)
    )
    has_stmt = bool(
        re.search(
            r"\b(?:financial[-\s]+statement|statement\s+of\s+financial\s+position|balance\s+sheet|income\s+statement|statement\s+of\s+comprehensive)\b",
            q_low,
        )
    )
    return bool(has_total and has_stmt)


def _score_statement_scope_adjustment(query_text, rec):
    """Generic scope-sensitive ranking adjustment for multi-opinion and primary-statement queries.

    1) Auditor opinion queries: prefer primary group/consolidated audit opinions over
       secondary/trust/separate-account opinions when no secondary scope is requested.
    2) Primary statement total queries (e.g. 'total assets' + 'financial statement'):
       prefer primary financial statements containing the exact requested total line label
       over sub-note breakdown tables that omit that total label.

    Uses generic financial-reporting structure only (no page numbers or document names).
    """
    q_low = str(query_text or "").lower()
    sec_low = str(rec.get("section_title") or "").lower()
    head_low = str(rec.get("content") or "")[:450].lower()
    combined_low = f"{sec_low} {head_low}"

    # --- 1. Auditor opinion scope preference ---
    asks_audit_opinion = bool(
        re.search(r"\b(?:auditor(?:'s)?|audit)\s+opinion\b|\bopinion\s+on\s+the\s+financial\s+statements\b", q_low)
    )
    if asks_audit_opinion:
        wants_trust_or_sub = bool(
            re.search(r"\b(?:trust\s+statement|pension\s+fund|subsidiary\s+accounts?|charity\s+accounts?)\b", q_low)
        )
        if not wants_trust_or_sub:
            is_opinion_chunk = bool(
                re.search(r"\b(?:opinion\s+on\s+financial\s+statements|certificate\s+and\s+report|independent\s+auditor|true\s+and\s+fair\s+view)\b", combined_low)
            )
            if is_opinion_chunk:
                is_secondary_scope = bool(
                    re.search(r"\b(?:trust\s+statement|pension\s+fund\s+statement|separate\s+accounts?)\b", combined_low)
                )
                is_primary_group_scope = bool(
                    re.search(
                        r"\b(?:consolidated\s+statement|group\s+(?:financial\s+statements?|accounts?)|of\s+its\s+(?:\w+\s+){0,2}group|parent\s+and\s+group|main\s+accounts?)\b",
                        combined_low,
                    )
                )
                if is_secondary_scope and not is_primary_group_scope:
                    return -0.0200, "secondary_opinion_scope_demoted"
                if is_primary_group_scope and not is_secondary_scope:
                    return 0.0200, "primary_group_opinion_scope_preferred"

    # --- 1b. Audit misstatement / reporting-threshold section preference ---
    if re.search(r"\b(?:misstatements?|reporting\s+threshold)\b", q_low):
        wants_trust_or_sub = bool(
            re.search(r"\b(?:trust\s+statement|pension\s+fund|subsidiary\s+accounts?|charity\s+accounts?)\b", q_low)
        )
        if not wants_trust_or_sub:
            is_threshold_section = bool(
                re.search(r"\b(?:error\s+reporting\s+threshold|reporting\s+threshold)\b", combined_low)
            )
            has_uncorrected_def = bool(
                re.search(r"\b(?:uncorrected\s+misstatements?|unadjusted\s+audit\s+differences?)\b", combined_low)
            )
            if is_threshold_section and has_uncorrected_def:
                return 0.0180, "audit_misstatement_threshold_preferred"
            asks_responsibilities = bool(re.search(r"\bresponsibilit(?:y|ies)\b", q_low))
            is_generic_responsibilities = bool(
                re.search(r"\bauditor'?s\s+responsibilit(?:y|ies)\s+for\s+the\s+audit\b", sec_low)
            )
            if is_generic_responsibilities and not asks_responsibilities and not is_threshold_section:
                return -0.0150, "generic_auditor_responsibilities_demoted"

    # --- 2. Primary financial-statement total vs sub-note breakdown preference ---
    m_total = re.search(
        r"\b(total\s+(?:assets|liabilities|equity|income|expenditure|revenue|net\s+assets))\b",
        q_low,
    )
    asks_statement = bool(
        re.search(r"\b(?:financial[-\s]+statement|statement\s+of\s+financial\s+position|balance\s+sheet|income\s+statement|statement\s+of\s+comprehensive)\b", q_low)
    )
    if m_total and asks_statement and rec.get("content_type") == "table":
        target_metric = re.sub(r"\s+", " ", m_total.group(1)).strip()
        full_low = f"{sec_low} {str(rec.get('content') or '').lower()}"
        is_primary_stmt = bool(
            re.search(
                r"\b(?:consolidated\s+statement\s+of|statement\s+of\s+financial\s+position|balance\s+sheet|income\s+statement|statement\s+of\s+comprehensive)\b",
                combined_low,
            )
        )
        has_target_metric = target_metric in full_low
        if is_primary_stmt and has_target_metric:
            return 0.0140, "primary_statement_total_match"
        if is_primary_stmt and not has_target_metric:
            return 0.0060, "primary_statement_scope_match"
        if not is_primary_stmt and not has_target_metric:
            return -0.0080, "subitem_table_without_requested_total"

    return 0.0, None


def _extract_generic_exact_signals(query_text):
    """Extract currency/unit amounts, percentages, and uppercase acronyms from any query."""
    q = str(query_text or "")
    money_pct = re.findall(
        r"[£$€]\s?\d[\d,]*(?:\.\d+)?\s?(?:bn|m|k|million|billion)?|\b\d+(?:\.\d+)?%",
        q,
        flags=re.IGNORECASE,
    )
    acronyms = [
        a for a in re.findall(r"\b[A-Z]{2,8}\b", q)
        if a not in _EXACT_MATCH_ACRONYM_STOPWORDS
    ]
    return [t.lower().strip() for t in money_pct], [a.lower() for a in acronyms]


def _score_generic_exact_match(chunk_dict, money_pct, acronyms):
    """Score exact query-signal matches against content, section_title, and structured bounding_boxes."""
    if not chunk_dict or (not money_pct and not acronyms):
        return 0.0
    parts = [
        str(chunk_dict.get("section_title") or ""),
        str(chunk_dict.get("content") or ""),
    ]
    for box in (chunk_dict.get("bounding_boxes") or []):
        if isinstance(box, dict):
            if box.get("label"):
                parts.append(str(box["label"]))
            if box.get("displayed_value"):
                parts.append(str(box["displayed_value"]))
    haystack = " ".join(parts).lower()
    score = 0.0
    for tok in money_pct:
        if tok in haystack:
            score += 1.0
    for acr in acronyms:
        if re.search(rf"\b{re.escape(acr)}\b", haystack):
            score += 0.6
    return score


def reciprocal_rank_fusion(
    semantic_candidates,
    keyword_candidates,
    k=DEFAULT_RRF_K,
    top_k=None,
    extra_query_results=None,
    semantic_weight=DEFAULT_FAISS_RRF_WEIGHT,
    keyword_weight=DEFAULT_FTS_RRF_WEIGHT,
):
    """Fuse semantic and keyword candidate lists using weighted Reciprocal Rank Fusion."""
    k_val = int(k)
    sem_w = float(semantic_weight)
    kw_w = float(keyword_weight)
    fused = {}

    def _get_entry(cid):
        return fused.setdefault(cid, {
            "chunk_id": cid,
            "rrf_score": 0.0,
            "faiss_score": None,
            "fts_score": None,
            "faiss_rank": None,
            "fts_rank": None,
            "matched_vector_id": None,
            "matched_window_id": None,
            "matched_window_number": None,
            "total_windows": None,
            "_matched_original": False,
            "_sources": set(),
        })

    def _add_semantic_list(items, is_original=False):
        for rank, item in enumerate(items or [], 1):
            cid = str(item["chunk_id"])
            entry = _get_entry(cid)
            entry["rrf_score"] += sem_w / (k_val + rank)
            sc = round(float(item["score"]), 6)
            if entry["faiss_score"] is None or sc > entry["faiss_score"]:
                entry["faiss_score"] = sc
                entry["matched_vector_id"] = item.get("matched_vector_id")
                entry["matched_window_id"] = item.get("matched_window_id")
                entry["matched_window_number"] = item.get("matched_window_number")
                entry["total_windows"] = item.get("total_windows")
            if entry["faiss_rank"] is None or rank < entry["faiss_rank"]:
                entry["faiss_rank"] = rank
            if is_original:
                entry["_matched_original"] = True
            entry["_sources"].add("semantic")

    def _add_keyword_list(items, is_original=False):
        for rank, item in enumerate(items or [], 1):
            cid = str(item["chunk_id"])
            entry = _get_entry(cid)
            raw_sc = item.get("rank_score", item.get("score"))
            sc = round(float(raw_sc), 6) if raw_sc is not None else None
            entry["rrf_score"] += kw_w / (k_val + rank)
            if sc is not None and (entry["fts_score"] is None or sc > entry["fts_score"]):
                entry["fts_score"] = sc
            if entry["fts_rank"] is None or rank < entry["fts_rank"]:
                entry["fts_rank"] = rank
            if is_original:
                entry["_matched_original"] = True
            entry["_sources"].add("full_text")

    _add_semantic_list(semantic_candidates, is_original=True)
    _add_keyword_list(keyword_candidates, is_original=True)

    has_extra = bool(extra_query_results)
    for sem_extra, fts_extra in (extra_query_results or []):
        _add_semantic_list(sem_extra, is_original=False)
        _add_keyword_list(fts_extra, is_original=False)

    out = []
    for entry in fused.values():
        sources = entry.pop("_sources")
        matched_orig = entry.pop("_matched_original")
        entry["_sort_orig"] = 1 if (has_extra and matched_orig) else 0
        entry["retrieval_source"] = "both" if len(sources) == 2 else next(iter(sources))
        out.append(entry)

    out.sort(
        key=lambda x: (
            -round(x["rrf_score"], 12),
            -x["_sort_orig"],
            -(x["faiss_score"] if x["faiss_score"] is not None else -1.0),
            -(x["fts_score"] if x["fts_score"] is not None else -1.0),
            x["chunk_id"],
        )
    )
    if top_k is not None:
        out = out[: int(top_k)]
    for row in out:
        row.pop("_sort_orig", None)
        row["rrf_score"] = round(row["rrf_score"], 8)
    return out


def _resolve_retrieval_limits(
    top_k,
    candidate_k=None,
    original_faiss_k=None,
    original_fts_k=None,
    expanded_faiss_k=None,
    expanded_fts_k=None,
):
    """Resolve separate FAISS and PostgreSQL candidate limits for original (10/10) and expanded (5/5) queries."""
    orig_default_faiss = max(DEFAULT_ORIGINAL_FAISS_CANDIDATES, int(top_k))
    orig_default_fts = max(DEFAULT_ORIGINAL_FTS_CANDIDATES, int(top_k))
    orig_faiss = (
        int(original_faiss_k)
        if original_faiss_k is not None
        else (int(candidate_k) if candidate_k is not None else orig_default_faiss)
    )
    orig_fts = (
        int(original_fts_k)
        if original_fts_k is not None
        else (int(candidate_k) if candidate_k is not None else orig_default_fts)
    )
    exp_faiss = int(expanded_faiss_k) if expanded_faiss_k is not None else DEFAULT_EXPANDED_FAISS_CANDIDATES
    exp_fts = int(expanded_fts_k) if expanded_fts_k is not None else DEFAULT_EXPANDED_FTS_CANDIDATES
    return {
        "original_faiss_limit": max(1, orig_faiss),
        "original_postgres_limit": max(1, orig_fts),
        "expanded_faiss_limit": max(1, exp_faiss),
        "expanded_postgres_limit": max(1, exp_fts),
    }


def _default_row_index_dir(settings=None):
    st = settings or config.load_env_settings()
    base = Path(st["vector_index_dir"])
    return base.parent / ROW_VECTOR_INDEX_DIRNAME


def sync_table_row_faiss_index(
    env_path=None,
    vector_index_dir=None,
    force_rebuild=False,
    document_id=None,
    batch_size=DEFAULT_BATCH_SIZE,
):
    """Incrementally synchronize the companion table-row FAISS index against table_row_search."""
    t0 = time.perf_counter()
    proc = psutil.Process()
    settings = config.load_env_settings(env_path=env_path)
    model_name = settings["embedding_model"]
    dim = int(settings["embedding_dimension"])
    target_dir = Path(vector_index_dir) if vector_index_dir else _default_row_index_dir(settings)
    strategy_sig = f"{ROW_INDEX_STRATEGY_VERSION}|{model_name}|{dim}"

    rows = database.fetch_table_rows_for_indexing(document_id=document_id, env_path=env_path)
    row_by_id = {str(r["row_id"]): r for r in rows}
    row_hashes = {
        rid: compute_chunk_content_hash(r["searchable_text"], strategy_sig)
        for rid, r in row_by_id.items()
    }

    valid_existing, load_reason, loaded = (False, "Forced rebuild requested.", None)
    if not force_rebuild:
        valid_existing, load_reason, loaded = _load_existing_live_index(target_dir, expected_dim=dim)
        if valid_existing and loaded["manifest"].get("strategy_signature") != strategy_sig:
            valid_existing = False
            load_reason = "Row index strategy mismatch; rebuilding."

    if valid_existing and loaded is not None:
        index = loaded["index"]
        prev_chunks_map = loaded["mapping"]["chunks"]
        prev_vectors_map = loaded["mapping"]["vectors"]
        rebuilt = False
    else:
        index = _create_empty_index(dim)
        prev_chunks_map = {}
        prev_vectors_map = {}
        rebuilt = True

    existing_ids = set(prev_chunks_map.keys())
    target_ids = set(row_by_id.keys())
    deleted_rids = sorted(existing_ids - target_ids)
    added_rids = sorted(target_ids - existing_ids)
    modified_rids = sorted(
        rid for rid in (existing_ids & target_ids)
        if prev_chunks_map[rid].get("content_sha256") != row_hashes[rid]
    )
    unchanged_rids = sorted(
        rid for rid in (existing_ids & target_ids)
        if prev_chunks_map[rid].get("content_sha256") == row_hashes[rid]
    )

    if not rebuilt and not deleted_rids and not added_rids and not modified_rids:
        return {
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "vector_index_dir": str(target_dir),
            "rebuilt": False,
            "added_rows": 0,
            "modified_rows": 0,
            "deleted_rows": 0,
            "unchanged_rows": len(unchanged_rids),
            "embeddings_generated": 0,
            "total_indexed_rows": len(prev_chunks_map),
            "total_indexed_vectors": int(index.ntotal),
            "id_collisions_resolved": 0,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
            "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        }

    ids_to_remove = []
    for rid in deleted_rids + modified_rids:
        old_vids = prev_chunks_map[rid].get("vector_ids") or []
        ids_to_remove.extend(int(v) for v in old_vids)
        for v in old_vids:
            prev_vectors_map.pop(str(v), None)
        prev_chunks_map.pop(rid, None)
    if not rebuilt and ids_to_remove:
        index.remove_ids(np.array(sorted(set(ids_to_remove)), dtype=np.int64))

    to_embed_rids = sorted(added_rids + modified_rids)
    used_vector_ids = {int(k) for k in prev_vectors_map.keys()}
    collision_count = 0
    if to_embed_rids:
        now_iso = datetime.now(timezone.utc).isoformat()
        texts = []
        vids = []
        for rid in to_embed_rids:
            r = row_by_id[rid]
            rhash = row_hashes[rid]
            vid, col = make_vector_id(rid, 1, rhash, used_vector_ids)
            collision_count += col
            texts.append(r["searchable_text"])
            vids.append(vid)
            prev_chunks_map[rid] = {
                "chunk_id": rid,
                "parent_chunk_id": r["parent_chunk_id"],
                "document_id": r["document_id"],
                "page_numbers": r["page_numbers"],
                "pdf_page_position": r["pdf_page_position"],
                "printed_page_number": r["printed_page_number"],
                "row_label": r["row_label"],
                "content_sha256": rhash,
                "total_windows": 1,
                "vector_ids": [vid],
                "indexed_at": now_iso,
            }
            prev_vectors_map[str(vid)] = {
                "chunk_id": rid,
                "parent_chunk_id": r["parent_chunk_id"],
                "document_id": r["document_id"],
                "window_number": 1,
                "total_windows": 1,
                "window_id": f"{rid}__w001of001",
            }
        vecs = embed_texts_cpu(texts, batch_size=batch_size, expected_dim=dim)
        index.add_with_ids(vecs, np.array(vids, dtype=np.int64))

    mapping = {
        "index_version": INDEX_FORMAT_VERSION,
        "strategy_signature": strategy_sig,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "chunks": prev_chunks_map,
        "vectors": prev_vectors_map,
    }
    manifest = {
        "build_timestamp": mapping["updated_at"],
        "strategy_signature": strategy_sig,
        "embedding_model": model_name,
        "embedding_dimension": dim,
        "total_indexed_chunks": len(prev_chunks_map),
        "total_indexed_vectors": int(index.ntotal),
        "rebuilt": rebuilt,
    }
    _publish_index_atomic(target_dir, index, mapping, manifest, expected_dim=dim)
    return {
        "completed_at": mapping["updated_at"],
        "vector_index_dir": str(target_dir),
        "rebuilt": rebuilt,
        "added_rows": len(added_rids),
        "modified_rows": len(modified_rids),
        "deleted_rows": len(deleted_rids),
        "unchanged_rows": len(unchanged_rids),
        "embeddings_generated": len(to_embed_rids),
        "total_indexed_rows": len(prev_chunks_map),
        "total_indexed_vectors": int(index.ntotal),
        "id_collisions_resolved": collision_count,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "rss_memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
    }


def search_table_rows_faiss(
    query_text,
    top_k=DEFAULT_ROW_SEARCH_TOP_K,
    document_id=None,
    allowed_document_ids=None,
    vector_index_dir=None,
    env_path=None,
):
    """Semantic search over the companion table-row FAISS index."""
    clean_q = str(query_text or "").strip()
    if not clean_q:
        return []
    settings = config.load_env_settings(env_path=env_path)
    dim = int(settings["embedding_dimension"])
    target_dir = Path(vector_index_dir) if vector_index_dir else _default_row_index_dir(settings)
    ok, _reason, loaded = _get_cached_live_index(target_dir, expected_dim=dim)
    if not ok or not loaded:
        return []
    index = loaded["index"]
    vec_map = loaded["mapping"]["vectors"]
    if int(index.ntotal) == 0:
        return []
    q_vec = embed_texts_cpu([clean_q], expected_dim=dim)
    allowed_set = set(str(d) for d in allowed_document_ids) if allowed_document_ids is not None else None
    fetch_k = min(int(index.ntotal), max(int(top_k) * 4, 24))
    scores, vids = index.search(q_vec, fetch_k)
    hits = []
    for sc, vid in zip(scores[0], vids[0]):
        if int(vid) <= 0:
            continue
        meta = vec_map.get(str(int(vid)))
        if not meta:
            continue
        doc_id = str(meta.get("document_id") or "")
        if document_id and doc_id != str(document_id):
            continue
        if allowed_set is not None and doc_id not in allowed_set:
            continue
        hits.append({
            "row_id": meta["chunk_id"],
            "parent_chunk_id": meta.get("parent_chunk_id"),
            "document_id": doc_id,
            "score": round(float(sc), 6),
        })
        if len(hits) >= int(top_k):
            break
    return hits


def parse_table_query_facets(query_text):
    """Extract generic reporting-period, value-kind, and short distinctive code facets from a query."""
    q = str(query_text or "")
    q_low = q.lower()
    years = re.findall(r"\b((?:19|20)\d{2})\b", q)
    rel_period = None
    if re.search(r"\b(?:previous|prior|last|preceding)\s+year\b", q_low):
        rel_period = "previous"
    elif re.search(r"\b(?:current|latest|this)\s+year\b", q_low):
        rel_period = "current"

    val_kind = None
    if re.search(r"\b(?:percentage|percent|proportion|share)\b|%", q_low):
        val_kind = "percentage"
    elif re.search(r"\b(?:amount|value|how much|invested|worth|cost|balance)\b|[£$€¥]", q_low):
        val_kind = "amount"

    short_codes = [
        tok.upper()
        for tok in re.findall(r"\b[A-Z]{2,8}\b", q)
        if tok.upper() not in _EXACT_MATCH_ACRONYM_STOPWORDS
    ]
    return {
        "years": list(dict.fromkeys(years)),
        "relative_period": rel_period,
        "value_kind": val_kind,
        "short_codes": list(dict.fromkeys(short_codes)),
    }


def match_row_columns_for_query(row_values, facets):
    """Return column-value pairs matching query reporting-year and Amount/% facets without altering values."""
    if not isinstance(row_values, dict) or not row_values or not isinstance(facets, dict):
        return []
    years = list(facets.get("years") or [])
    rel_period = facets.get("relative_period")
    val_kind = facets.get("value_kind")

    # Resolve relative period ("current"/"previous") against distinct 4-digit years found in column headers
    if not years and rel_period:
        col_years = sorted(
            {
                int(y)
                for col in row_values.keys()
                for y in re.findall(r"\b((?:19|20)\d{2})\b", str(col))
            }
        )
        if col_years:
            target_y = col_years[-1] if rel_period == "current" else (col_years[-2] if len(col_years) >= 2 else col_years[0])
            years = [str(target_y)]

    # Skip the first label column when matching value columns
    col_items = list(row_values.items())
    matched = []
    for col_name, val in col_items:
        c_str = str(col_name)
        c_low = c_str.lower()
        v_str = str(val or "").strip()
        if years and not any(y in c_str for y in years):
            continue
        is_pct_col = ("%" in c_str) or ("percent" in c_low) or (v_str.endswith("%"))
        if val_kind == "percentage" and not is_pct_col:
            continue
        if val_kind == "amount" and is_pct_col:
            continue
        if years or val_kind:
            matched.append({"column": c_str, "value": v_str, "value_kind": "percentage" if is_pct_col else "amount"})
    return matched


def detect_table_ambiguity(results, max_candidates=4, score_ratio_threshold=0.80, score_delta_threshold=0.008):
    """Detect when multiple distinct table chunks legitimately match a query with close scores.

    Distinguishes genuinely ambiguous multi-table matches from a clear single winner
    (or a unique exact short-code row match). Never hardcodes entity or page names.
    """
    table_hits = [
        r for r in (results or [])
        if r and (r.get("content_type") == "table" or r.get("matched_table_rows"))
    ]
    if len(table_hits) < 2:
        return {
            "is_ambiguous": False,
            "reason": "fewer_than_two_table_candidates",
            "candidate_count": len(table_hits),
            "candidates": [],
            "clarification_prompt": None,
        }

    def _sc(item):
        return float(item.get("effective_score") if item.get("effective_score") is not None else (item.get("rrf_score") or 0.0))

    top_item = table_hits[0]
    top_sc = _sc(top_item)
    if top_sc <= 0.0:
        return {
            "is_ambiguous": False,
            "reason": "no_positive_score",
            "candidate_count": len(table_hits),
            "candidates": [],
            "clarification_prompt": None,
        }

    # Unique exact short-code match on the top hit indicates a clear winner, not ambiguity
    top_exact = any(bool(mr.get("exact_code_match")) for mr in (top_item.get("matched_table_rows") or []))
    other_exact = any(
        any(bool(mr.get("exact_code_match")) for mr in (r.get("matched_table_rows") or []))
        for r in table_hits[1:]
    )
    if top_exact and not other_exact:
        return {
            "is_ambiguous": False,
            "reason": "unique_exact_row_code_match",
            "candidate_count": len(table_hits),
            "candidates": [],
            "clarification_prompt": None,
        }

    close_candidates = []
    for r in table_hits:
        sc = _sc(r)
        if (sc >= top_sc * float(score_ratio_threshold)) or ((top_sc - sc) <= float(score_delta_threshold)):
            sr = r.get("source_references") or {}
            m_rows = r.get("matched_table_rows") or []
            close_candidates.append({
                "chunk_id": r.get("chunk_id"),
                "document_id": r.get("document_id"),
                "original_filename": r.get("original_filename"),
                "section_title": r.get("section_title"),
                "table_title": (m_rows[0].get("table_title") if m_rows else r.get("section_title")),
                "page_numbers": r.get("page_numbers"),
                "pdf_page_position": sr.get("pdf_page_position"),
                "printed_page_number": sr.get("printed_page_number"),
                "score": round(sc, 8),
                "matched_row_labels": [mr.get("row_label") for mr in m_rows if mr.get("row_label")],
                "matched_columns": [
                    f"{mc.get('column')}: {mc.get('value')}"
                    for mr in m_rows
                    for mc in (mr.get("matched_columns") or [])
                ],
            })
        if len(close_candidates) >= int(max_candidates):
            break

    distinct_tables = {
        (str(c.get("document_id") or ""), str(c.get("chunk_id") or ""))
        for c in close_candidates
    }
    distinct_pages = {tuple(c.get("page_numbers") or []) for c in close_candidates}
    is_ambiguous = len(distinct_tables) >= 2 and len(distinct_pages) >= 2

    clarification = None
    if is_ambiguous:
        options = []
        for idx, c in enumerate(close_candidates, 1):
            pg_lbl = (
                f"printed page {c['printed_page_number']} (PDF page {c['pdf_page_position']})"
                if c.get("printed_page_number") is not None and c.get("pdf_page_position") is not None
                else f"PDF page {(c.get('page_numbers') or ['?'])[0]}"
            )
            title = c.get("table_title") or c.get("section_title") or "Untitled table"
            row_part = f" [rows: {', '.join(c['matched_row_labels'][:2])}]" if c.get("matched_row_labels") else ""
            options.append(f"({idx}) {title} — {pg_lbl}{row_part}")
        clarification = (
            "Multiple tables match this query closely. Please specify the section, entity, "
            "or page you mean: " + "; ".join(options) + "."
        )

    return {
        "is_ambiguous": is_ambiguous,
        "reason": "multiple_close_distinct_tables" if is_ambiguous else "single_clear_candidate",
        "candidate_count": len(close_candidates),
        "candidates": close_candidates if is_ambiguous else [],
        "clarification_prompt": clarification,
    }


def search_table_rows_hybrid(
    query_text,
    top_k=DEFAULT_ROW_SEARCH_TOP_K,
    document_id=None,
    allowed_document_ids=None,
    vector_index_dir=None,
    env_path=None,
    conn=None,
    rrf_k=DEFAULT_RRF_K,
):
    """Fuse row-level FAISS semantic search + PostgreSQL FTS over table_row_search."""
    clean_q = str(query_text or "").strip()
    if not clean_q:
        return []
    sem_hits = search_table_rows_faiss(
        clean_q,
        top_k=max(int(top_k), 10),
        document_id=document_id,
        allowed_document_ids=allowed_document_ids,
        vector_index_dir=vector_index_dir,
        env_path=env_path,
    )
    fts_hits = database.search_table_rows_fts(
        clean_q,
        top_k=max(int(top_k), 10),
        document_id=document_id,
        allowed_document_ids=allowed_document_ids,
        env_path=env_path,
        conn=conn,
    )
    if not sem_hits and not fts_hits:
        return []

    fused = {}
    for rank, h in enumerate(sem_hits, 1):
        rid = str(h["row_id"])
        e = fused.setdefault(rid, {"row_id": rid, "rrf_score": 0.0, "faiss_score": None, "fts_score": None, "sources": set()})
        e["rrf_score"] += DEFAULT_FAISS_RRF_WEIGHT / (int(rrf_k) + rank)
        e["faiss_score"] = h["score"]
        e["sources"].add("semantic")
    for rank, h in enumerate(fts_hits, 1):
        rid = str(h["row_id"])
        e = fused.setdefault(rid, {"row_id": rid, "rrf_score": 0.0, "faiss_score": None, "fts_score": None, "sources": set()})
        e["rrf_score"] += DEFAULT_FTS_RRF_WEIGHT / (int(rrf_k) + rank)
        e["fts_score"] = round(float(h["rank_score"]), 6)
        e["sources"].add("full_text")

    ranked = sorted(fused.values(), key=lambda x: (-x["rrf_score"], x["row_id"]))[: int(top_k)]
    row_records = database.fetch_table_rows_by_ids([r["row_id"] for r in ranked], env_path=env_path, conn=conn)
    out = []
    for r in ranked:
        rec = row_records.get(r["row_id"])
        if not rec:
            continue
        out.append({
            **rec,
            "row_rrf_score": round(float(r["rrf_score"]), 8),
            "row_faiss_score": r["faiss_score"],
            "row_fts_score": r["fts_score"],
            "row_retrieval_source": "both" if len(r["sources"]) == 2 else next(iter(r["sources"])),
        })
    return out


def search_hybrid(
    query_text,
    top_k=5,
    candidate_k=None,
    rrf_k=DEFAULT_RRF_K,
    document_id=None,
    content_type=None,
    vector_index_dir=None,
    env_path=None,
    chunks_override=None,
    keyword_override=None,
    use_query_expansion=False,
    max_expansions=MAX_EXPANDED_QUERIES,
    credential_label="KEY_1",
    expansion_model_name=None,
    expand_fn=None,
    trace_out=None,
    original_faiss_k=None,
    original_fts_k=None,
    expanded_faiss_k=None,
    expanded_fts_k=None,
    enable_metadata_retrieval=True,
    enable_table_row_search=True,
):
    """Retrieve FAISS + PostgreSQL candidates (with Stage 15.1 expansion & Stage 15.3 metadata awareness), fuse with RRF, and hydrate."""
    global _LAST_HYBRID_TRACE

    clean_q = str(query_text or "").strip()
    if not clean_q:
        return []

    limits = _resolve_retrieval_limits(
        top_k=top_k,
        candidate_k=candidate_k,
        original_faiss_k=original_faiss_k,
        original_fts_k=original_fts_k,
        expanded_faiss_k=expanded_faiss_k,
        expanded_fts_k=expanded_fts_k,
    )

    if use_query_expansion:
        expansion_meta = expand_query(
            clean_q,
            max_expansions=max_expansions,
            credential_label=credential_label,
            model_name=expansion_model_name,
            env_path=env_path,
            expand_fn=expand_fn,
        )
    else:
        expansion_meta = {
            "original_query": clean_q,
            "expanded_queries": [],
            "all_queries": [clean_q],
            "expansion_succeeded": False,
            "fallback_used": False,
            "error_category": None,
            "fallback_reason": None,
        }

    metadata_intent = parse_metadata_intent(clean_q) if enable_metadata_retrieval else {
        "has_hard_filter": False,
        "has_soft_preferences": False,
    }
    need_catalog = bool(enable_metadata_retrieval) and (
        metadata_intent.get("has_hard_filter") or metadata_intent.get("has_soft_preferences")
    )

    all_queries = expansion_meta["all_queries"] or [clean_q]
    need_pg_conn = (keyword_override is None) or (chunks_override is None)
    pg_conn = database.get_connection(env_path=env_path) if need_pg_conn else None

    try:
        if need_catalog:
            doc_catalog = (
                _build_catalog_from_chunks(chunks_override)
                if chunks_override is not None
                else database.fetch_document_metadata_catalog(env_path=env_path, conn=pg_conn)
            )
            allowed_doc_ids, meta_trace = resolve_metadata_constraints(
                metadata_intent,
                doc_catalog,
                explicit_document_id=document_id,
            )
        else:
            doc_catalog = []
            allowed_doc_ids = None
            meta_trace = {
                "hard_filter_requested": False,
                "hard_filter_applied": False,
                "resolved_document_ids": None,
                "unresolved_filter_warning": None,
                "soft_preferences_active": False,
                "metadata_reasons_applied": [],
            }

        allowed_doc_set = set(allowed_doc_ids) if allowed_doc_ids is not None else None
        per_query_lists = []
        per_query_limits = []
        total_sem_candidates = 0
        total_fts_candidates = 0

        for idx, q_str in enumerate(all_queries):
            is_original = idx == 0
            q_faiss_limit = limits["original_faiss_limit"] if is_original else limits["expanded_faiss_limit"]
            q_fts_limit = limits["original_postgres_limit"] if is_original else limits["expanded_postgres_limit"]

            sem_hits = search_faiss(
                q_str,
                top_k=q_faiss_limit,
                document_id=document_id,
                allowed_document_ids=allowed_doc_ids,
                content_type=content_type,
                vector_index_dir=vector_index_dir,
                env_path=env_path,
                chunks_override=chunks_override,
                hydrate=False,
            )
            if is_original and keyword_override is not None:
                kw_pool = list(keyword_override)
                if allowed_doc_set is not None and chunks_override is not None:
                    cid_to_doc = {str(c["chunk_id"]): str(c.get("document_id") or "") for c in chunks_override}
                    kw_pool = [h for h in kw_pool if cid_to_doc.get(str(h["chunk_id"])) in allowed_doc_set]
                fts_hits = kw_pool[:q_fts_limit]
            elif keyword_override is not None:
                fts_hits = []
            else:
                fts_hits = search_keyword(
                    q_str,
                    top_k=q_fts_limit,
                    document_id=document_id,
                    allowed_document_ids=allowed_doc_ids,
                    content_type=content_type,
                    env_path=env_path,
                    hydrate=False,
                    conn=pg_conn,
                )
            total_sem_candidates += len(sem_hits)
            total_fts_candidates += len(fts_hits)
            per_query_lists.append((sem_hits, fts_hits))
            per_query_limits.append({
                "query_index": idx,
                "query_role": "original" if is_original else "expanded",
                "query": q_str,
                "faiss_limit": q_faiss_limit,
                "postgres_limit": q_fts_limit,
                "faiss_candidates": len(sem_hits),
                "postgres_candidates": len(fts_hits),
                "raw_candidates": len(sem_hits) + len(fts_hits),
            })

        orig_sem, orig_fts = per_query_lists[0]
        extra_pairs = per_query_lists[1:]

        fused_all = reciprocal_rank_fusion(
            orig_sem,
            orig_fts,
            k=rrf_k,
            top_k=None,
            extra_query_results=extra_pairs or None,
        )
        total_unique_fused = len(fused_all)

        # Hydrate candidates for exact-signal, metadata, or statement/opinion scope scoring when applicable
        money_pct_sigs, acronym_sigs = _extract_generic_exact_signals(clean_q)
        has_exact_signals = bool(money_pct_sigs or acronym_sigs)
        has_scope_intent = _has_statement_scope_intent(clean_q)
        hydrate_cap = (
            max(int(top_k) * 3, 25)
            if (meta_trace["soft_preferences_active"] or has_exact_signals or has_scope_intent)
            else int(top_k)
        )
        fused_slice = list(fused_all[:hydrate_cap])
        # Ensure strong original-query candidates cannot be completely evicted by expanded queries before scope scoring
        if has_scope_intent and extra_pairs:
            slice_cids = {str(x["chunk_id"]) for x in fused_slice}
            orig_top_cids = {
                str(r["chunk_id"])
                for r in (list(orig_sem[:10]) + list(orig_fts[:10]))
                if r.get("chunk_id")
            }
            for item in fused_all[hydrate_cap:]:
                cid_i = str(item["chunk_id"])
                if cid_i in orig_top_cids and cid_i not in slice_cids:
                    fused_slice.append(item)
                    slice_cids.add(cid_i)

        if fused_slice:
            top_cids = [item["chunk_id"] for item in fused_slice]
            if chunks_override is not None:
                pg_records = {str(c["chunk_id"]): c for c in chunks_override if str(c["chunk_id"]) in set(top_cids)}
            else:
                pg_records = database.fetch_chunks_by_ids(top_cids, env_path=env_path, conn=pg_conn)
        else:
            pg_records = {}

        # Generic exact-match boost over content, section_title, and structured bounding_boxes
        if has_exact_signals and fused_slice:
            for item in fused_slice:
                ch = pg_records.get(item["chunk_id"])
                if not ch:
                    continue
                em = _score_generic_exact_match(ch, money_pct_sigs, acronym_sigs)
                if em > 0:
                    item["rrf_score"] = round(
                        float(item["rrf_score"]) + min(MAX_EXACT_MATCH_BOOST, 0.005 * em),
                        8,
                    )
            fused_slice.sort(
                key=lambda x: (
                    -round(x["rrf_score"], 12),
                    -(x["faiss_score"] if x["faiss_score"] is not None else -1.0),
                    -(x["fts_score"] if x["fts_score"] is not None else -1.0),
                    x["chunk_id"],
                )
            )

        # Explicit final/last-page metadata lookup for matching multi-page PDF / candidate documents
        final_page_cids = set()
        if metadata_intent.get("page_position_preference") == "last" and doc_catalog:
            pref_types = set(metadata_intent.get("preferred_doc_types") or [])
            candidate_docs = []
            for doc in doc_catalog:
                did = str(doc.get("document_id") or "").strip()
                if not did:
                    continue
                if document_id and did != str(document_id):
                    continue
                if allowed_doc_set is not None and did not in allowed_doc_set:
                    continue
                t_pages = int(doc.get("total_pages") or 0)
                if t_pages < 1:
                    continue
                dtype = _extract_doc_type_norm(doc)
                if pref_types and dtype not in pref_types:
                    continue
                candidate_docs.append((did, t_pages, dtype))

            # Prefer multi-page documents over 1-page wrappers unless no multi-page docs exist
            multi_docs = [d for d in candidate_docs if d[1] > 1]
            target_docs = multi_docs if multi_docs else candidate_docs
            target_pairs = [(did, tp) for did, tp, _ in target_docs]
            if target_pairs:
                if chunks_override is not None:
                    pair_set = set(target_pairs)
                    pos_chunks = [
                        c for c in chunks_override
                        if any((str(c.get("document_id") or "").strip(), int(p)) in pair_set for p in (c.get("page_numbers") or []))
                        and (not content_type or c.get("content_type") == content_type)
                    ]
                else:
                    pos_chunks = database.fetch_chunks_by_document_pages(
                        target_pairs,
                        content_type=content_type,
                        env_path=env_path,
                        conn=pg_conn,
                    )
                existing_fused_cids = {str(x["chunk_id"]) for x in fused_slice}
                for pch in pos_chunks:
                    pcid = str(pch["chunk_id"])
                    final_page_cids.add(pcid)
                    pg_records[pcid] = pch
                    if pcid not in existing_fused_cids:
                        fused_slice.append({
                            "chunk_id": pcid,
                            "faiss_score": None,
                            "fts_score": None,
                            "faiss_rank": None,
                            "fts_rank": None,
                            "rrf_score": 0.0,
                            "retrieval_source": "metadata_page_lookup",
                            "matched_vector_id": None,
                            "matched_window_id": None,
                            "matched_window_number": None,
                            "total_windows": None,
                        })
                        existing_fused_cids.add(pcid)

        # Table-aware row-to-parent hybrid retrieval (keeps original table_full as authoritative chunk)
        matched_rows_by_parent = {}
        row_trace = {"enabled": False, "rows_matched": 0, "parents_boosted": 0}
        if (
            enable_table_row_search
            and chunks_override is None
            and keyword_override is None
            and content_type in (None, "table")
        ):
            try:
                row_hits = search_table_rows_hybrid(
                    clean_q,
                    top_k=DEFAULT_ROW_SEARCH_TOP_K,
                    document_id=document_id,
                    allowed_document_ids=allowed_doc_ids,
                    env_path=env_path,
                    conn=pg_conn,
                    rrf_k=rrf_k,
                )
                row_trace["enabled"] = True
                row_trace["rows_matched"] = len(row_hits)
                query_facets = parse_table_query_facets(clean_q)
                short_code_set = set(query_facets["short_codes"])
                row_trace["query_facets"] = query_facets
                if row_hits:
                    existing_map = {str(x["chunk_id"]): x for x in fused_slice}
                    missing_parent_cids = []
                    exact_label_parents = set()
                    for rh in row_hits:
                        pcid = str(rh["parent_chunk_id"])
                        r_lbl_up = str(rh.get("row_label") or "").strip().upper()
                        is_exact_code_hit = bool(short_code_set and r_lbl_up in short_code_set)
                        if is_exact_code_hit:
                            exact_label_parents.add(pcid)
                        matched_cols = match_row_columns_for_query(rh.get("row_values"), query_facets)
                        matched_rows_by_parent.setdefault(pcid, []).append({
                            "row_id": rh["row_id"],
                            "row_order": rh["row_order"],
                            "row_label": rh["row_label"],
                            "row_values": rh["row_values"],
                            "matched_columns": matched_cols,
                            "exact_code_match": is_exact_code_hit,
                            "pdf_page_position": rh["pdf_page_position"],
                            "printed_page_number": rh["printed_page_number"],
                            "table_title": rh["table_title"],
                            "units": rh["units"],
                            "row_rrf_score": rh["row_rrf_score"],
                            "row_faiss_score": rh["row_faiss_score"],
                            "row_fts_score": rh["row_fts_score"],
                            "row_retrieval_source": rh["row_retrieval_source"],
                        })
                        if pcid not in existing_map:
                            missing_parent_cids.append(pcid)

                    if missing_parent_cids:
                        extra_parents = database.fetch_chunks_by_ids(
                            sorted(set(missing_parent_cids)),
                            env_path=env_path,
                            conn=pg_conn,
                        )
                        for pcid, prec in extra_parents.items():
                            pg_records[pcid] = prec
                            entry = {
                                "chunk_id": pcid,
                                "rrf_score": 0.0,
                                "faiss_score": None,
                                "fts_score": None,
                                "faiss_rank": None,
                                "fts_rank": None,
                                "matched_vector_id": None,
                                "matched_window_id": None,
                                "matched_window_number": None,
                                "total_windows": None,
                                "retrieval_source": "table_row_parent",
                            }
                            fused_slice.append(entry)
                            existing_map[pcid] = entry

                    boosted_cnt = 0
                    for pcid, rlist in matched_rows_by_parent.items():
                        entry = existing_map.get(pcid)
                        if not entry:
                            continue
                        best_r = max(rlist, key=lambda x: x["row_rrf_score"])
                        is_both = best_r["row_retrieval_source"] == "both"
                        r_boost = (
                            min(MAX_ROW_PARENT_BOOST_BOTH, float(best_r["row_rrf_score"]) * 0.90)
                            if is_both
                            else min(MAX_ROW_PARENT_BOOST_SINGLE, float(best_r["row_rrf_score"]) * 0.65)
                        )
                        if pcid in exact_label_parents:
                            r_boost += 0.014
                        entry["rrf_score"] = round(float(entry["rrf_score"]) + r_boost, 8)
                        if entry["retrieval_source"] not in ("both", "table_row_parent"):
                            entry["retrieval_source"] = f"{entry['retrieval_source']}+table_row"
                        boosted_cnt += 1
                    row_trace["parents_boosted"] = boosted_cnt
                    fused_slice.sort(
                        key=lambda x: (
                            -round(x["rrf_score"], 12),
                            -(x["faiss_score"] if x["faiss_score"] is not None else -1.0),
                            -(x["fts_score"] if x["fts_score"] is not None else -1.0),
                            x["chunk_id"],
                        )
                    )
            except Exception as exc:
                logger.warning("Table-row hybrid search skipped: %s", exc)
                row_trace["error"] = str(exc)

        # Compute valid source-date bounds across candidate pool for normalized recency/oldest boost
        date_bounds = None
        if meta_trace["soft_preferences_active"] and pg_records:
            ts_vals = [
                d["timestamp"]
                for rec in pg_records.values()
                for d in [_extract_source_date_info(rec)]
                if d is not None
            ]
            if ts_vals:
                date_bounds = (min(ts_vals), max(ts_vals))

        # Preserve original-query match set for exact tie-breaking
        orig_matched_cids = {str(x["chunk_id"]) for x in (orig_sem or [])} | {str(x["chunk_id"]) for x in (orig_fts or [])}

        scored_results = []
        soft_reasons_seen = set(meta_trace.get("metadata_reasons_applied") or [])
        scope_adj_applied = False
        for item in fused_slice:
            cid = item["chunk_id"]
            rec = pg_records.get(cid)
            if not rec:
                continue

            if meta_trace["soft_preferences_active"]:
                boost, reasons, src_date_raw = _score_metadata_boost(rec, item, metadata_intent, date_bounds)
                if cid in final_page_cids:
                    boost = max(boost, 0.04)
                    if "final_page_metadata_match" not in reasons:
                        reasons.append("final_page_metadata_match")
            else:
                d_info = _extract_source_date_info(rec)
                src_date_raw = d_info["raw_date"] if d_info else None
                boost, reasons = 0.0, []

            scope_adj, scope_reason = _score_statement_scope_adjustment(query_text, rec)
            if scope_reason:
                reasons = list(reasons) + [scope_reason]
                boost = round(boost + scope_adj, 8)
                scope_adj_applied = True

            combined_reasons = list(dict.fromkeys(list(meta_trace.get("metadata_reasons_applied") or []) + reasons))
            for r in combined_reasons:
                soft_reasons_seen.add(r)

            effective_score = round(float(item["rrf_score"]) + boost, 8)
            scored_results.append({
                "chunk_id": cid,
                "parent_id": rec.get("parent_id"),
                "document_id": rec.get("document_id"),
                "original_filename": rec.get("original_filename"),
                "document_type": rec.get("document_type"),
                "document_metadata": rec.get("document_metadata"),
                "content": rec.get("content"),
                "wordpiece_count": rec.get("wordpiece_count"),
                "content_type": rec.get("content_type"),
                "chunk_type": rec.get("chunk_type"),
                "section_title": rec.get("section_title"),
                "section_path": rec.get("section_path"),
                "page_numbers": rec.get("page_numbers"),
                "source_element_ids": rec.get("source_element_ids"),
                "source_references": rec.get("source_references"),
                "bounding_boxes": rec.get("bounding_boxes"),
                "relationships": rec.get("relationships"),
                "quality_status": rec.get("quality_status"),
                "extraction_provenance": rec.get("extraction_provenance"),
                "faiss_score": item["faiss_score"],
                "fts_score": item["fts_score"],
                "faiss_rank": item["faiss_rank"],
                "fts_rank": item["fts_rank"],
                "rrf_score": item["rrf_score"],
                "metadata_boost": boost,
                "effective_score": effective_score,
                "metadata_reasons": combined_reasons,
                "source_date": src_date_raw,
                "retrieval_source": item["retrieval_source"],
                "matched_vector_id": item["matched_vector_id"],
                "matched_window_id": item["matched_window_id"],
                "matched_window_number": item["matched_window_number"],
                "total_windows": item["total_windows"],
                "matched_table_rows": matched_rows_by_parent.get(cid, [])[:3],
            })

        if meta_trace["soft_preferences_active"] or scope_adj_applied:
            scored_results.sort(
                key=lambda x: (
                    -round(x["effective_score"], 12),
                    -(1 if x["chunk_id"] in orig_matched_cids else 0),
                    -(x["faiss_score"] if x["faiss_score"] is not None else -1.0),
                    -(x["fts_score"] if x["fts_score"] is not None else -1.0),
                    x["chunk_id"],
                )
            )
        results = scored_results[: int(top_k)]
        meta_trace["metadata_reasons_applied"] = sorted(soft_reasons_seen)
        ambiguity_info = detect_table_ambiguity(results)

        trace = {
            "original_query": clean_q,
            "expanded_queries": list(expansion_meta["expanded_queries"]),
            "queries_executed": list(all_queries),
            "expansion_enabled": bool(use_query_expansion),
            "expansion_succeeded": bool(expansion_meta["expansion_succeeded"]),
            "fallback_used": bool(expansion_meta["fallback_used"]),
            "error_category": expansion_meta.get("error_category"),
            "fallback_reason": expansion_meta.get("fallback_reason"),
            "metadata_retrieval": meta_trace,
            "table_row_search": row_trace,
            "ambiguity": ambiguity_info,
            "candidate_limits_config": dict(limits),
            "per_query_limits": per_query_limits,
            "faiss_candidate_count": total_sem_candidates,
            "postgres_candidate_count": total_fts_candidates,
            "total_raw_candidates": total_sem_candidates + total_fts_candidates,
            "unique_chunks_after_fusion": total_unique_fused,
            "final_evidence_chunk_count": len(results),
            # Preserve existing Stage 15.1 field aliases
            "candidates_retrieved_total": total_sem_candidates + total_fts_candidates,
            "semantic_candidates_count": total_sem_candidates,
            "keyword_candidates_count": total_fts_candidates,
            "unique_chunks_fused": total_unique_fused,
            "returned_chunks_count": len(results),
        }
        _LAST_HYBRID_TRACE = trace
        if isinstance(trace_out, dict):
            trace_out.update(trace)

        logger.info(
            "search_hybrid completed: expansion_enabled=%s succeeded=%s fallback=%s queries=%d orig_limit=%d/%d exp_limit=%d/%d faiss=%d pg=%d raw=%d unique=%d final=%d",
            trace["expansion_enabled"],
            trace["expansion_succeeded"],
            trace["fallback_used"],
            len(all_queries),
            limits["original_faiss_limit"],
            limits["original_postgres_limit"],
            limits["expanded_faiss_limit"],
            limits["expanded_postgres_limit"],
            trace["faiss_candidate_count"],
            trace["postgres_candidate_count"],
            trace["total_raw_candidates"],
            trace["unique_chunks_after_fusion"],
            trace["final_evidence_chunk_count"],
        )
        return results
    finally:
        if pg_conn is not None:
            pg_conn.close()


def _first_page_num(chunk):
    """Return the first integer page number of a chunk for deterministic sorting."""
    pages = chunk.get("page_numbers") or []
    return int(pages[0]) if pages else 0


def _chunk_order_key(chunk):
    """Deterministic within-document ordering key reusing Stage 10 page, parent, and part metadata."""
    rels = chunk.get("relationships") or {}
    part_idx = int(rels.get("part_index") or 0)
    return (
        _first_page_num(chunk),
        str(chunk.get("parent_id") or ""),
        part_idx,
        str(chunk.get("chunk_id") or ""),
    )


def _is_email_chunk(chunk):
    """Detect email chunks using stored document_type or email metadata (never inferred from subject words)."""
    doc_type = str(chunk.get("document_type") or "").lower()
    srefs = chunk.get("source_references") or {}
    dmeta = chunk.get("document_metadata") or {}
    rels = chunk.get("relationships") or {}
    if doc_type in ("eml", "email"):
        return True
    email_keys = ("email_subject", "message_id", "in_reply_to", "references", "thread_id")
    return any(bool(src.get(k)) for src in (srefs, dmeta, rels) for k in email_keys)


def _extract_msg_ids(raw_val):
    """Extract normalized RFC Message-ID tokens (<...>) from string or list header metadata."""
    if not raw_val:
        return set()
    if isinstance(raw_val, (list, tuple, set)):
        items = " ".join(str(x) for x in raw_val if x)
    else:
        items = str(raw_val)
    bracketed = re.findall(r"<[^<>\s]+>", items)
    if bracketed:
        return {b.strip().lower() for b in bracketed}
    tokens = [tok.strip().lower() for tok in re.split(r"[\s,]+", items) if "@" in tok]
    return set(tokens)


def _parse_email_timestamp(chunk):
    """Return a sortable UTC timestamp tuple from stored email date metadata without crashing on edge formats."""
    srefs = chunk.get("source_references") or {}
    dmeta = chunk.get("document_metadata") or {}
    raw_date = str(srefs.get("date") or dmeta.get("date") or "").strip()
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return (0, dt.astimezone(timezone.utc).timestamp(), str(chunk.get("document_id") or ""))
        except Exception:
            return (1, 0.0, raw_date)
    return (2, 0.0, str(chunk.get("document_id") or ""))


def _email_thread_info(chunk):
    """Extract normalized message_id, parent reference IDs, and explicit thread_id from stored metadata."""
    srefs = chunk.get("source_references") or {}
    dmeta = chunk.get("document_metadata") or {}
    rels = chunk.get("relationships") or {}
    msg_ids = (
        _extract_msg_ids(srefs.get("message_id"))
        | _extract_msg_ids(dmeta.get("message_id"))
        | _extract_msg_ids(rels.get("message_id"))
    )
    ref_ids = set()
    for src in (srefs, dmeta, rels):
        ref_ids |= _extract_msg_ids(src.get("in_reply_to"))
        ref_ids |= _extract_msg_ids(src.get("references"))
    thread_id = None
    for src in (srefs, dmeta, rels):
        tid = str(src.get("thread_id") or "").strip()
        if tid:
            thread_id = tid
            break
    return msg_ids, ref_ids, thread_id


def _adjacent_from_sorted(orig_chunk, ordered_group, role, priority, reason_prefix, max_each_side=1):
    """Return at most max_each_side previous and next neighbors relative to orig_chunk inside an ordered group."""
    cid = str(orig_chunk.get("chunk_id") or "")
    pos = next((i for i, item in enumerate(ordered_group) if str(item.get("chunk_id")) == cid), None)
    if pos is None:
        return []
    out = []
    for step in range(1, max_each_side + 1):
        if pos - step >= 0:
            out.append((ordered_group[pos - step], role, priority, f"{reason_prefix}_prev"))
        if pos + step < len(ordered_group):
            out.append((ordered_group[pos + step], role, priority, f"{reason_prefix}_next"))
    return out


def _select_page_explanatory_text(orig, same_doc_pool, max_items=2, require_overlap=True):
    """Select bounded same-document, same-page explanatory text chunks relevant to a visual or table chunk."""
    orig_cid = str(orig.get("chunk_id") or "")
    orig_pages = set(orig.get("page_numbers") or [])
    if not orig_pages or max_items <= 0:
        return []

    stop = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "been", "into", "over", "under", "total", "year", "years",
        "figure", "table", "chart", "visual", "page", "section", "rows", "columns",
        "values", "title", "units", "percent", "million", "billion", "thousands",
    }
    orig_text = f"{orig.get('section_title') or ''} {orig.get('content') or ''}".lower()
    orig_tokens = {tok for tok in re.findall(r"[a-z0-9]{3,}", orig_text) if tok not in stop}

    scored = []
    fallback = []
    for cand in same_doc_pool:
        cand_cid = str(cand.get("chunk_id") or "")
        if not cand_cid or cand_cid == orig_cid:
            continue
        if cand.get("content_type") != "text":
            continue
        cand_pages = set(cand.get("page_numbers") or [])
        if not (orig_pages & cand_pages):
            continue
        cand_text = f"{cand.get('section_title') or ''} {cand.get('content') or ''}".lower()
        cand_tokens = {tok for tok in re.findall(r"[a-z0-9]{3,}", cand_text) if tok not in stop}
        overlap = len(orig_tokens & cand_tokens)
        note_cue = 1 if any(k in cand_text for k in ("note", "footnote", "source:", "variance", "outturn", "estimate", "restated", "increased", "decreased", "fell")) else 0
        if overlap > 0:
            scored.append((-(overlap * 2 + note_cue), _chunk_order_key(cand), cand))
        elif not require_overlap:
            fallback.append((-(note_cue), _chunk_order_key(cand), cand))

    scored.sort(key=lambda x: (x[0], x[1]))
    chosen = [item[2] for item in scored[:max_items]]
    if (not chosen) and (not require_overlap) and fallback:
        fallback.sort(key=lambda x: (x[0], x[1]))
        chosen = [item[2] for item in fallback[:max_items]]
    return chosen


def _select_text_context(orig, same_doc_pool):
    """Select parent section and bounded adjacent text context within the same document and section."""
    cid = str(orig.get("chunk_id") or "")
    pid = str(orig.get("parent_id") or "").strip()
    orig_sec = str(orig.get("section_title") or "").strip().lower()
    orig_pg = _first_page_num(orig)
    orig_pages = set(orig.get("page_numbers") or [])
    selected = []

    # 1. Explicit standalone parent row (if stored as a chunk_id)
    has_standalone_parent = False
    if pid:
        for cand in same_doc_pool:
            if str(cand.get("chunk_id")) == pid and str(cand.get("chunk_id")) != cid:
                selected.append((cand, "parent_section", 3, "standalone_parent_section"))
                has_standalone_parent = True
                break

    # 2. Siblings sharing exact parent_id within the same document
    same_parent = [
        cand for cand in same_doc_pool
        if cand.get("content_type") == "text" and pid and str(cand.get("parent_id") or "").strip() == pid
    ]
    if cid not in {str(x.get("chunk_id")) for x in same_parent}:
        same_parent.append(orig)
    same_parent.sort(key=_chunk_order_key)
    same_page_siblings = [
        x for x in same_parent
        if not orig_pages or (set(x.get("page_numbers") or []) & orig_pages)
    ]
    same_parent_radius = 2 if (len(same_page_siblings) >= 3) else 1
    # Elevate exact same-parent + same-section + same-page siblings (priority 2) so split opinion/clause sections stay intact
    is_same_section_multi_chunk = bool(orig_sec) and any(
        str(x.get("chunk_id") or "") != cid
        and str(x.get("section_title") or "").strip().lower() == orig_sec
        and (not orig_pages or bool(set(x.get("page_numbers") or []) & orig_pages))
        for x in same_parent
    )
    sib_priority = 2 if is_same_section_multi_chunk else 4
    selected.extend(_adjacent_from_sorted(orig, same_parent, "adjacent_context", sib_priority, "same_parent_text", max_each_side=same_parent_radius))

    # 3. Same-section adjacent fallback only if same_parent didn't provide neighbors and section_title exists
    if not has_standalone_parent and len(same_parent) <= 1 and orig_sec:
        same_sec = [
            cand for cand in same_doc_pool
            if cand.get("content_type") == "text"
            and str(cand.get("section_title") or "").strip().lower() == orig_sec
            and abs(_first_page_num(cand) - orig_pg) <= 1
        ]
        if cid not in {str(x.get("chunk_id")) for x in same_sec}:
            same_sec.append(orig)
        same_sec.sort(key=_chunk_order_key)
        selected.extend(_adjacent_from_sorted(orig, same_sec, "adjacent_context", 4, "same_section_adjacent_text", max_each_side=1))

    # 4. Same-page co-located visual chunk ONLY when text explicitly cites a numbered figure/chart/diagram on that page
    orig_txt = str(orig.get("content") or "")
    fig_refs = re.findall(r"\b(?:figure|fig\.?|chart|diagram)\s+\d+\b", orig_txt, flags=re.IGNORECASE)
    if fig_refs and orig_pages:
        for cand in same_doc_pool:
            if cand.get("content_type") != "visual":
                continue
            cand_pages = set(cand.get("page_numbers") or [])
            if not (orig_pages & cand_pages):
                continue
            cand_blob = f"{cand.get('section_title') or ''} {cand.get('content') or ''}".lower()
            if any(re.sub(r"\s+", " ", fr.replace(".", "").lower()) in cand_blob for fr in fig_refs):
                selected.append((cand, "visual_context", 3, "text_referenced_same_page_visual"))
                break

    # 5. Same-page, same-section co-located table group (including sibling row-group parts sharing parent_id)
    if orig_sec and orig_pages:
        matched_table_parents = set()
        for cand in same_doc_pool:
            if cand.get("content_type") != "table":
                continue
            cand_pages = set(cand.get("page_numbers") or [])
            if not (orig_pages & cand_pages):
                continue
            cand_sec = str(cand.get("section_title") or "").strip().lower()
            if cand_sec and cand_sec == orig_sec:
                selected.append((cand, "table_context", 2, "same_section_same_page_table"))
                cpid = str(cand.get("parent_id") or "").strip()
                if cpid:
                    matched_table_parents.add(cpid)
        if matched_table_parents:
            for cand in same_doc_pool:
                if cand.get("content_type") != "table":
                    continue
                cpid = str(cand.get("parent_id") or "").strip()
                if cpid in matched_table_parents:
                    selected.append((cand, "table_context", 2, "same_section_table_sibling"))

    return selected


def _select_table_context(orig, same_doc_pool, max_items=DEFAULT_MAX_TABLE_CONTEXT_CHUNKS):
    """Select table parent/header part, footnotes, and bounded neighbors strictly from the exact same table."""
    cid = str(orig.get("chunk_id") or "")
    pid = str(orig.get("parent_id") or "").strip()
    orig_rels = orig.get("relationships") or {}
    orig_tbl_idx = orig_rels.get("table_index")

    same_table = []
    standalone_parent = None
    for cand in same_doc_pool:
        if cand.get("content_type") != "table":
            continue
        cand_cid = str(cand.get("chunk_id") or "")
        cand_pid = str(cand.get("parent_id") or "").strip()
        cand_tbl_idx = (cand.get("relationships") or {}).get("table_index")
        if orig_tbl_idx is not None and cand_tbl_idx is not None and cand_tbl_idx != orig_tbl_idx:
            continue
        if pid and cand_cid == pid and cand_cid != cid:
            standalone_parent = cand
        elif pid and cand_pid == pid:
            same_table.append(cand)

    selected = []
    if standalone_parent is not None:
        selected.append((standalone_parent, "table_context", 2, "table_parent_headers_units"))

    if cid not in {str(x.get("chunk_id")) for x in same_table}:
        same_table.append(orig)
    same_table.sort(key=_chunk_order_key)

    orig_txt = str(orig.get("content") or "")
    has_embedded_hdrs = ("Units:" in orig_txt and "Columns:" in orig_txt)
    orig_has_footnotes = bool(orig_rels.get("footnotes")) or ("footnotes:" in orig_txt.lower())
    for cand in same_table:
        cand_cid = str(cand.get("chunk_id") or "")
        if cand_cid == cid:
            continue
        crels = cand.get("relationships") or {}
        if int(crels.get("part_index") or 0) == 1 and not has_embedded_hdrs:
            selected.append((cand, "table_context", 2, "same_table_part1_headers_units"))
        elif (not orig_has_footnotes) and (bool(crels.get("footnotes")) or "footnotes:" in str(cand.get("content") or "").lower()):
            selected.append((cand, "table_context", 2, "same_table_footnotes"))

    orig_ctbl_gid = str(orig_rels.get("continued_table_group_id") or "").strip()
    if orig_ctbl_gid:
        for cand in same_doc_pool:
            if cand.get("content_type") != "table":
                continue
            cand_cid = str(cand.get("chunk_id") or "")
            if not cand_cid or cand_cid == cid:
                continue
            cand_rels = cand.get("relationships") or {}
            if str(cand_rels.get("continued_table_group_id") or "").strip() == orig_ctbl_gid:
                if (cand_rels.get("table_index") != orig_tbl_idx) or (cand.get("page_numbers") != orig.get("page_numbers")):
                    selected.append((cand, "table_context", 3, "cross_page_table_continuation"))

    adj_tables = _adjacent_from_sorted(orig, same_table, "adjacent_context", 3, "same_table_row_group", max_each_side=1)
    if has_embedded_hdrs:
        # When headers/units are already embedded, forward continuations stay priority 3 while earlier parts drop to 4
        adj_tables = [
            (cand, role, (4 if rsn.endswith("_prev") else 3), rsn)
            for cand, role, _, rsn in adj_tables
        ]
    selected.extend(adj_tables)

    for exp_txt in _select_page_explanatory_text(orig, same_doc_pool, max_items=1, require_overlap=True):
        selected.append((exp_txt, "table_context", 3, "same_page_table_explanatory_text"))

    selected.sort(key=lambda item: item[2])
    return selected[:max_items]


def _select_visual_context(orig, same_doc_pool, max_items=DEFAULT_MAX_VISUAL_CONTEXT_CHUNKS):
    """Select related elements/axes/legend strictly from the same visual structure plus co-located explanatory text."""
    cid = str(orig.get("chunk_id") or "")
    pid = str(orig.get("parent_id") or "").strip()

    same_visual = []
    standalone_parent = None
    for cand in same_doc_pool:
        cand_cid = str(cand.get("chunk_id") or "")
        cand_pid = str(cand.get("parent_id") or "").strip()
        if pid and cand_cid == pid and cand_cid != cid:
            standalone_parent = cand
        elif pid and cand_pid == pid and cand.get("content_type") == "visual":
            same_visual.append(cand)

    selected = []
    if standalone_parent is not None:
        selected.append((standalone_parent, "visual_context", 2, "visual_parent_summary"))

    if cid not in {str(x.get("chunk_id")) for x in same_visual}:
        same_visual.append(orig)
    same_visual.sort(key=_chunk_order_key)

    for cand in same_visual:
        cand_cid = str(cand.get("chunk_id") or "")
        if cand_cid == cid:
            continue
        crels = cand.get("relationships") or {}
        if int(crels.get("part_index") or 0) == 1:
            selected.append((cand, "visual_context", 2, "same_visual_axes_and_legend"))

    selected.extend(_adjacent_from_sorted(orig, same_visual, "visual_context", 3, "same_visual_sibling", max_each_side=1))
    # Add bounded same-page explanatory narrative text (catches chart/infographic vs narrative prose discrepancies)
    for exp_txt in _select_page_explanatory_text(orig, same_doc_pool, max_items=2, require_overlap=False):
        selected.append((exp_txt, "visual_context", 3, "same_page_visual_explanatory_text"))

    return selected[:max_items]


def _select_email_context(orig, same_doc_pool, email_thread_pool):
    """Select same-email headers/body/attachments and explicitly header-linked thread emails."""
    cid = str(orig.get("chunk_id") or "")
    pid = str(orig.get("parent_id") or "").strip()
    orig_doc_id = str(orig.get("document_id") or "")
    selected = []

    same_email = [cand for cand in same_doc_pool if str(cand.get("document_id") or "") == orig_doc_id]
    if pid:
        for cand in same_email:
            if str(cand.get("chunk_id") or "") == pid and str(cand.get("chunk_id") or "") != cid:
                selected.append((cand, "email_context", 3, "same_email_parent"))
                break

    if cid not in {str(x.get("chunk_id")) for x in same_email}:
        same_email.append(orig)
    same_email.sort(key=_chunk_order_key)

    same_email_extras = []
    if same_email and str(same_email[0].get("chunk_id") or "") != cid:
        same_email_extras.append((same_email[0], "email_context", 2, "same_email_header_intro"))
    same_email_extras.extend(_adjacent_from_sorted(orig, same_email, "email_context", 4, "same_email_body", max_each_side=1))

    # Include explicit attachment-reference chunk in the same email if present
    for cand in same_email:
        if str(cand.get("chunk_id") or "") == cid:
            continue
        ctype = str(cand.get("chunk_type") or "").lower()
        crels = cand.get("relationships") or {}
        if "attachment" in ctype or crels.get("attachment_filename") or crels.get("attachments"):
            same_email_extras.append((cand, "email_context", 3, "same_email_attachment_ref"))
            break

    selected.extend(same_email_extras[:DEFAULT_MAX_EMAIL_CONTEXT_CHUNKS])

    # Thread linking strictly via Message-ID / In-Reply-To / References / thread_id (NEVER subject matching)
    my_msg_ids, my_ref_ids, my_thread_id = _email_thread_info(orig)
    if (my_msg_ids or my_ref_ids or my_thread_id) and email_thread_pool:
        linked_by_doc = {}
        for cand in email_thread_pool:
            cand_doc = str(cand.get("document_id") or "")
            if not cand_doc or cand_doc == orig_doc_id or not _is_email_chunk(cand):
                continue
            c_msg_ids, c_ref_ids, c_thread_id = _email_thread_info(cand)
            is_linked = (
                bool(my_msg_ids & c_ref_ids)
                or bool(c_msg_ids & my_ref_ids)
                or (bool(my_thread_id) and my_thread_id == c_thread_id)
            )
            if is_linked:
                linked_by_doc.setdefault(cand_doc, []).append(cand)

        chronological_docs = sorted(
            linked_by_doc.items(),
            key=lambda kv: _parse_email_timestamp(kv[1][0]),
        )
        for _doc_id, doc_chunks in chronological_docs[:DEFAULT_MAX_EMAIL_THREAD_DOCS]:
            doc_chunks.sort(key=_chunk_order_key)
            selected.append((doc_chunks[0], "email_thread_context", 3, "explicit_email_thread_metadata"))

    return selected


def expand_retrieved_context(
    retrieved_chunks,
    env_path=None,
    context_chunks_override=None,
    context_lookup_fn=None,
    max_context_chunks=DEFAULT_MAX_CONTEXT_CHUNKS_TOTAL,
):
    """Expand hybrid-retrieved chunks using stored PostgreSQL parent-child, section, table, visual, and email links."""
    originals = [dict(ch) for ch in (retrieved_chunks or []) if ch and str(ch.get("chunk_id") or "").strip()]
    if not originals:
        return {
            "original_chunks": [],
            "context_chunks": [],
            "all_evidence_chunks": [],
            "expansion_summary": {
                "context_expansion_enabled": True,
                "original_chunks_count": 0,
                "context_chunks_added_count": 0,
                "total_evidence_chunks_count": 0,
                "deduplicated_skips": 0,
                "by_context_role": {},
                "context_lookup_queries_executed": 0,
            },
        }

    for rank_idx, ch in enumerate(originals, 1):
        ch["is_context_expansion"] = False
        ch["context_role"] = "original_match"
        ch["context_priority"] = 1
        ch["original_rank"] = rank_idx
        ch.setdefault("expanded_from_chunk_ids", [])

    orig_cids = {str(ch["chunk_id"]) for ch in originals}
    db_queries_executed = 0

    # Collect lookup keys cleanly from the retrieved chunks
    parent_ids = {str(ch.get("parent_id") or "").strip() for ch in originals if str(ch.get("parent_id") or "").strip()}
    doc_section_pairs = {
        (str(ch.get("document_id") or "").strip(), str(ch.get("section_title") or "").strip())
        for ch in originals
        if ch.get("content_type") == "text"
        and str(ch.get("document_id") or "").strip()
        and str(ch.get("section_title") or "").strip()
    }
    email_doc_ids = {
        str(ch.get("document_id") or "").strip()
        for ch in originals
        if _is_email_chunk(ch) and str(ch.get("document_id") or "").strip()
    }
    visual_table_doc_pages = {}
    for ch in originals:
        doc_k = str(ch.get("document_id") or "").strip()
        if not doc_k:
            continue
        is_vis_or_tbl = (
            ch.get("content_type") in ("visual", "table")
            or ch.get("chunk_type") in ("chart_group", "diagram_group", "infographic_group", "visual_subgroup", "table_full", "table_row_group")
            or bool(re.search(r"\b(?:figure|fig\.?|chart|diagram)\s+\d+\b", str(ch.get("content") or ""), flags=re.IGNORECASE))
        )
        if is_vis_or_tbl:
            for pg_val in (ch.get("page_numbers") or []):
                try:
                    visual_table_doc_pages.setdefault(doc_k, set()).add(int(pg_val))
                except (TypeError, ValueError):
                    pass
    has_thread_metadata = any(any(_email_thread_info(ch)) for ch in originals if _is_email_chunk(ch))
    continued_table_groups = sorted(
        {
            (
                str(ch.get("document_id") or "").strip(),
                str((ch.get("relationships") or {}).get("continued_table_group_id") or "").strip(),
            )
            for ch in originals
            if str(ch.get("document_id") or "").strip()
            and str((ch.get("relationships") or {}).get("continued_table_group_id") or "").strip()
        }
    )

    if context_chunks_override is not None:
        pool_chunks = [dict(c) for c in context_chunks_override]
        email_thread_pool = [c for c in pool_chunks if _is_email_chunk(c)]
    elif context_lookup_fn is not None:
        pool_chunks = list(
            context_lookup_fn(
                originals=originals,
                parent_ids=sorted(parent_ids),
                doc_section_pairs=sorted(doc_section_pairs),
                email_doc_ids=sorted(email_doc_ids),
            )
            or []
        )
        db_queries_executed = 1
        email_thread_pool = [c for c in pool_chunks if _is_email_chunk(c)]
    else:
        pg_conn = database.get_connection(env_path=env_path)
        try:
            pool_chunks = database.fetch_related_chunks_batch(
                parent_ids=parent_ids,
                chunk_ids=parent_ids,
                doc_section_pairs=doc_section_pairs,
                email_doc_ids=email_doc_ids,
                env_path=env_path,
                conn=pg_conn,
            )
            db_queries_executed += 1
            if visual_table_doc_pages:
                seen_pool_cids = {str(c.get("chunk_id") or "") for c in pool_chunks}
                page_clauses = []
                page_params = []
                for doc_k, pg_set in sorted(visual_table_doc_pages.items()):
                    if pg_set:
                        page_clauses.append("(c.document_id = %s AND c.page_numbers && %s::int[] AND c.content_type IN ('text', 'visual'))")
                        page_params.extend([doc_k, sorted(pg_set)])
                if page_clauses:
                    with pg_conn.cursor() as cur:
                        sql_pg = (
                            database._CHUNK_WITH_DOC_SELECT
                            + f"\nWHERE ({' OR '.join(page_clauses)})\n"
                            + "ORDER BY c.document_id ASC, c.page_numbers ASC, c.parent_id ASC, c.chunk_id ASC\nLIMIT 30;"
                        )
                        cur.execute(sql_pg, page_params)
                        pg_rows = cur.fetchall()
                        pg_cols = [d[0] for d in cur.description]
                        for extra_ch in database._rows_to_chunk_dicts(pg_rows, pg_cols):
                            ecid = str(extra_ch.get("chunk_id") or "")
                            if ecid and ecid not in seen_pool_cids:
                                seen_pool_cids.add(ecid)
                                pool_chunks.append(extra_ch)
                    db_queries_executed += 1
            if continued_table_groups:
                seen_pool_cids = {str(c.get("chunk_id") or "") for c in pool_chunks}
                ctbl_clauses = []
                ctbl_params = []
                for doc_k, ctbl_gid in continued_table_groups:
                    ctbl_clauses.append("(c.document_id = %s AND c.relationships->>'continued_table_group_id' = %s)")
                    ctbl_params.extend([doc_k, ctbl_gid])
                with pg_conn.cursor() as cur:
                    sql_ctbl = (
                        database._CHUNK_WITH_DOC_SELECT
                        + f"\nWHERE ({' OR '.join(ctbl_clauses)})\n"
                        + "ORDER BY c.document_id ASC, c.page_numbers ASC, c.parent_id ASC, c.chunk_id ASC\nLIMIT 50;"
                    )
                    cur.execute(sql_ctbl, ctbl_params)
                    ctbl_rows = cur.fetchall()
                    ctbl_cols = [d[0] for d in cur.description]
                    for extra_ch in database._rows_to_chunk_dicts(ctbl_rows, ctbl_cols):
                        ecid = str(extra_ch.get("chunk_id") or "")
                        if ecid and ecid not in seen_pool_cids:
                            seen_pool_cids.add(ecid)
                            pool_chunks.append(extra_ch)
                db_queries_executed += 1
            if has_thread_metadata:
                email_thread_pool = database.fetch_email_thread_chunks(
                    exclude_document_ids=email_doc_ids,
                    env_path=env_path,
                    conn=pg_conn,
                )
                db_queries_executed += 1
            else:
                email_thread_pool = []
        finally:
            pg_conn.close()

    by_doc = {}
    for cand in pool_chunks:
        doc_key = str(cand.get("document_id") or "").strip()
        if doc_key:
            by_doc.setdefault(doc_key, []).append(cand)

    # Select candidate context chunks per original hit while maintaining strict document & table boundaries
    selected_by_cid = {}
    dedupe_skips = 0

    for rank_idx, orig in enumerate(originals, 1):
        orig_cid = str(orig["chunk_id"])
        orig_doc = str(orig.get("document_id") or "").strip()
        same_doc_pool = by_doc.get(orig_doc, [])

        if _is_email_chunk(orig):
            candidates = _select_email_context(orig, same_doc_pool, email_thread_pool)
        elif orig.get("content_type") == "table" or orig.get("chunk_type") in ("table_full", "table_row_group"):
            candidates = _select_table_context(orig, same_doc_pool)
        elif orig.get("content_type") == "visual" or orig.get("chunk_type") in ("chart_group", "diagram_group", "infographic_group", "visual_subgroup"):
            candidates = _select_visual_context(orig, same_doc_pool)
        else:
            candidates = _select_text_context(orig, same_doc_pool)

        for cand, role, priority, reason in candidates:
            cand_cid = str(cand.get("chunk_id") or "").strip()
            if not cand_cid:
                continue
            if cand_cid in orig_cids:
                dedupe_skips += 1
                continue
            existing = selected_by_cid.get(cand_cid)
            if existing is None:
                enriched = dict(cand)
                enriched["is_context_expansion"] = True
                enriched["context_role"] = role
                enriched["context_priority"] = int(priority)
                enriched["origin_rank"] = rank_idx
                enriched["expanded_from_chunk_ids"] = [orig_cid]
                enriched["relationship_reason"] = reason
                enriched["retrieval_source"] = cand.get("retrieval_source") or "context_expansion"
                selected_by_cid[cand_cid] = enriched
            else:
                dedupe_skips += 1
                if orig_cid not in existing["expanded_from_chunk_ids"]:
                    existing["expanded_from_chunk_ids"].append(orig_cid)
                if int(priority) < int(existing["context_priority"]):
                    existing["context_priority"] = int(priority)
                    existing["context_role"] = role
                    existing["relationship_reason"] = reason

    ordered_contexts = sorted(
        selected_by_cid.values(),
        key=lambda c: (
            0 if c.get("context_role") == "email_context" else 1,
            int(c.get("origin_rank") or 99),
            int(c.get("context_priority") or 9),
            _first_page_num(c),
            int((c.get("relationships") or {}).get("part_index") or 0),
            str(c.get("chunk_id") or ""),
        ),
    )[: max(0, int(max_context_chunks))]

    role_counts = {}
    for ctx in ordered_contexts:
        rl = ctx["context_role"]
        role_counts[rl] = role_counts.get(rl, 0) + 1

    return {
        "original_chunks": originals,
        "context_chunks": ordered_contexts,
        "all_evidence_chunks": originals + ordered_contexts,
        "expansion_summary": {
            "context_expansion_enabled": True,
            "original_chunks_count": len(originals),
            "context_chunks_added_count": len(ordered_contexts),
            "total_evidence_chunks_count": len(originals) + len(ordered_contexts),
            "deduplicated_skips": dedupe_skips,
            "by_context_role": role_counts,
            "context_lookup_queries_executed": db_queries_executed,
        },
    }


def _calculate_sha256(file_path):
    """Calculate SHA-256 hex digest of a file in 64 KB chunks."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            b = f.read(65536)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="FAISS Vector Indexing and Hybrid Retrieval")
    parser.add_argument("--sync", action="store_true", help="Synchronize FAISS index with PostgreSQL")
    parser.add_argument("--rebuild", action="store_true", help="Force full FAISS index rebuild from PostgreSQL")
    parser.add_argument("--query", type=str, default="", help="Run semantic FAISS query hydrated from PostgreSQL")
    parser.add_argument("--hybrid-query", type=str, default="", help="Run hybrid RRF query (FAISS + PostgreSQL FTS)")
    parser.add_argument("--expand", action="store_true", help="Enable Stage 15.1 query expansion for --hybrid-query")
    parser.add_argument("--top-k", type=int, default=5, help="Number of chunk results to return")
    parser.add_argument("--validate", action="store_true", help="Run Stage 12.3 validation suite")
    args = parser.parse_args()

    if args.rebuild:
        print(json.dumps(rebuild_faiss_index(), indent=2))
    elif args.sync:
        print(json.dumps(sync_faiss_index(), indent=2))
    elif args.hybrid_query:
        print(
            json.dumps(
                search_hybrid(args.hybrid_query, top_k=args.top_k, use_query_expansion=args.expand),
                indent=2,
                ensure_ascii=False,
            )
        )
    elif args.query:
        print(json.dumps(search_faiss(args.query, top_k=args.top_k), indent=2, ensure_ascii=False))
    else:
        from tests.stage_validators import run_stage12_3_validation

        report = run_stage12_3_validation()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        raise SystemExit(0 if report["overall_pass"] else 1)
