"""Application configuration loaded safely from environment variables."""

import os
from pathlib import Path
import re
from urllib.parse import urlparse

from dotenv import dotenv_values


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = PROJECT_DIR / ".env"

# Default local vector index and embedding configuration (Stage 12)
VECTOR_INDEX_DIR = PROJECT_DIR / "data" / "vector_index"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384


def load_env_settings(env_path=None):
    """Load configuration from .env and process environment without exposing secrets."""
    target_env = Path(env_path) if env_path else DEFAULT_ENV_PATH
    file_vals = dotenv_values(target_env) if target_env.exists() else {}

    def _get(name, default=""):
        val = file_vals.get(name)
        if val is None or str(val).strip() == "":
            val = os.environ.get(name, default)
        return str(val).strip()

    raw_data_dir = _get("DATA_DIR", "./data")
    data_path = Path(raw_data_dir)
    if not data_path.is_absolute():
        data_path = (PROJECT_DIR / data_path).resolve()

    raw_ref_dir = _get("REFERENCE_DOCS_DIR", "../reference_docs")
    ref_path = Path(raw_ref_dir)
    if not ref_path.is_absolute():
        ref_path = (PROJECT_DIR / ref_path).resolve()

    raw_vector_dir = _get("VECTOR_INDEX_DIR", "")
    if raw_vector_dir:
        vector_index_path = Path(raw_vector_dir)
        if not vector_index_path.is_absolute():
            vector_index_path = (PROJECT_DIR / vector_index_path).resolve()
    else:
        vector_index_path = data_path / "vector_index"

    embedding_model = _get("EMBEDDING_MODEL", EMBEDDING_MODEL)
    raw_dim = _get("EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))
    try:
        embedding_dimension = int(raw_dim)
    except ValueError:
        embedding_dimension = EMBEDDING_DIMENSION

    enable_runtime_vision = _get("ENABLE_RUNTIME_VISION", "false").lower() in ("1", "true", "yes", "on")
    try:
        max_vision_calls_per_doc = max(0, int(_get("MAX_VISION_CALLS_PER_DOC", "5")))
    except ValueError:
        max_vision_calls_per_doc = 5
    try:
        visual_min_drawing_count = max(1, int(_get("VISUAL_MIN_DRAWING_COUNT", "25")))
    except ValueError:
        visual_min_drawing_count = 25
    try:
        visual_min_image_cov = float(_get("VISUAL_MIN_IMAGE_COV", "0.10"))
    except ValueError:
        visual_min_image_cov = 0.10
    try:
        visual_min_drawing_cov = float(_get("VISUAL_MIN_DRAWING_COV", "0.15"))
    except ValueError:
        visual_min_drawing_cov = 0.15

    database_url = _get("DATABASE_URL", "")
    return {
        "project_dir": PROJECT_DIR,
        "env_path": target_env,
        "env_exists": target_env.exists(),
        "data_dir": data_path,
        "canonical_dir": data_path / "canonical_dataset",
        "chunks_dir": data_path / "chunks",
        "vector_index_dir": vector_index_path,
        "embedding_model": embedding_model,
        "embedding_dimension": embedding_dimension,
        "enable_runtime_vision": enable_runtime_vision,
        "max_vision_calls_per_doc": max_vision_calls_per_doc,
        "visual_min_drawing_count": visual_min_drawing_count,
        "visual_min_image_cov": visual_min_image_cov,
        "visual_min_drawing_cov": visual_min_drawing_cov,
        "reference_docs_dir": ref_path,
        "defender_path": _get("DEFENDER_PATH", ""),
        "database_url": database_url,
    }


def sanitize_connection_error(message, database_url=""):
    """Redact any password or credential token from logs and error messages."""
    text = str(message or "")
    if database_url:
        try:
            parsed = urlparse(database_url)
            if parsed.password:
                text = text.replace(parsed.password, "[REDACTED]")
        except ValueError:
            pass
    text = re.sub(r"://([^:@/]+):([^@/]+)@", r"://\1:[REDACTED]@", text)
    return text


def get_database_config(env_path=None):
    """Return PostgreSQL connection settings and non-secret validation diagnostics."""
    settings = load_env_settings(env_path=env_path)
    db_url = settings["database_url"]
    if not db_url:
        return {
            "configured": False,
            "database_url": "",
            "masked_url": "",
            "host": None,
            "port": None,
            "dbname": None,
            "user": None,
            "has_placeholder_password": False,
            "error": "DATABASE_URL is missing or empty in .env.",
        }

    parsed = urlparse(db_url)
    pwd = parsed.password or ""
    placeholder_tokens = {"change_me", "your_password", "your_password_here", "password", "xxx"}
    is_placeholder = (pwd.lower() in placeholder_tokens) or (len(pwd) == 0)
    masked_url = f"{parsed.scheme}://{parsed.username or ''}:***@{parsed.hostname or ''}:{parsed.port or 5432}/{parsed.path.lstrip('/')}"
    return {
        "configured": True,
        "database_url": db_url,
        "masked_url": masked_url,
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 5432,
        "dbname": parsed.path.lstrip("/") or "document_intelligence",
        "user": parsed.username or "postgres",
        "has_placeholder_password": is_placeholder,
        "error": (
            "DATABASE_URL still uses a placeholder or empty password. Replace CHANGE_ME in .env with your PostgreSQL password."
            if is_placeholder
            else None
        ),
    }
