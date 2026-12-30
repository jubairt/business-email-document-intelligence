import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import answer
import gemini_vision


class _FakeResp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


def _valid_qa_payload():
    return {
        "confidence_status": "SUPPORTED",
        "response_format": "paragraph",
        "answer_heading": "",
        "answer_claims": [
            {"statement": "Revenue was $100m in 2025.", "evidence_ids": ["E1"]}
        ],
        "requested_calculations": [],
        "superseded_instructions": [],
        "conflicting_information": [],
        "missing_or_unverified": [],
    }


def _sample_chunk():
    return {
        "chunk_id": "chk_k4_1",
        "document_id": "doc_k4",
        "original_filename": "Sample.pdf",
        "document_type": "pdf",
        "page_numbers": [1],
        "section_title": "Summary",
        "content_type": "text",
        "chunk_type": "text_section",
        "content": "Revenue was $100m in 2025.",
        "quality_status": {"extraction_status": "COMPLETE"},
        "source_references": {"page_numbers": [1]},
        "rrf_score": 0.9,
    }


class TestGeminiFourKeyCredentials(unittest.TestCase):
    def setUp(self):
        self.creds = {
            "KEY_1": "AIzaFAKE_KEY_ONE_000000000001",
            "KEY_2": "AIzaFAKE_KEY_TWO_000000000002",
            "KEY_3": "AIzaFAKE_KEY_THREE_0000000003",
            "KEY_4": "AIzaFAKE_KEY_FOUR_00000000004",
        }
        self.inv = {v: k for k, v in self.creds.items()}

    def test_01_model_and_four_keys_loaded_in_exact_order(self):
        self.assertEqual(gemini_vision.MODEL_NAME, "gemini-3.5-flash-lite")
        self.assertEqual(
            gemini_vision.CREDENTIAL_ENV_VARS,
            [
                ("KEY_1", "GEMINI_API_KEY_1"),
                ("KEY_2", "GEMINI_API_KEY_2"),
                ("KEY_3", "GEMINI_API_KEY_3"),
                ("KEY_4", "GEMINI_API_KEY_4"),
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text(
                "\n".join(f"{ev}={self.creds[lbl]}" for lbl, ev in gemini_vision.CREDENTIAL_ENV_VARS),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                loaded = gemini_vision.load_api_credentials(env_path=env_file)
                self.assertEqual(list(loaded.keys()), ["KEY_1", "KEY_2", "KEY_3", "KEY_4"])

    def test_02_key_1_succeeds_remaining_not_called(self):
        called = []

        def fake_gen(api_key, _p, model_name):
            self.assertEqual(model_name, "gemini-3.5-flash-lite")
            called.append(self.inv[api_key])
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                model_name="gemini-3.5-flash-lite",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1"])

    def test_03_key_1_429_attempts_key_2(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl == "KEY_1":
                raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_2"])

    def test_04_keys_1_and_2_429_attempts_key_3(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl in ("KEY_1", "KEY_2"):
                raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_2", "KEY_3"])

    def test_05_first_three_fail_attempts_key_4(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl != "KEY_4":
                raise RuntimeError(f"429 RESOURCE_EXHAUSTED quota exceeded ({api_key})")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_2", "KEY_3", "KEY_4"])
        for secret in self.creds.values():
            self.assertNotIn(secret, json.dumps(res, default=str))

    def test_06_all_four_fail_returns_safe_failure_no_infinite_loop(self):
        called = []

        def fake_gen(api_key, _p, _m):
            called.append(self.inv[api_key])
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(res["generation_metadata"]["error_category"], "QUOTA_EXHAUSTED")
        self.assertEqual(called, ["KEY_1", "KEY_2", "KEY_3", "KEY_4"])

    def test_07_404_model_unavailable_tries_next_key(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl == "KEY_1":
                raise RuntimeError("404 NOT_FOUND: models/gemini-2.5-flash is no longer available to new users")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_2"])
        cat, retryable, _ = gemini_vision.classify_api_error(
            RuntimeError("404 NOT_FOUND: models/gemini-2.5-flash unavailable")
        )
        self.assertEqual(cat, "MODEL_UNAVAILABLE")
        self.assertFalse(retryable)

    def test_08_401_invalid_credentials_tries_next_key_and_redacts_secret(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl == "KEY_1":
                raise RuntimeError(f"401 INVALID_API_KEY unauthorized: {api_key}")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_2"])
        self.assertNotIn(self.creds["KEY_1"], json.dumps(res, default=str))

    def test_09_503_bounded_retry_then_fallback_to_next_key(self):
        called = []

        def fake_gen(api_key, _p, _m):
            lbl = self.inv[api_key]
            called.append(lbl)
            if lbl == "KEY_1":
                raise RuntimeError("503 SERVICE_UNAVAILABLE temporary overload")
            return _FakeResp(_valid_qa_payload())

        with patch("answer.gemini_vision.load_api_credentials", return_value=self.creds):
            res = answer.answer_question(
                "What was revenue in 2025?",
                max_attempts=2,
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=fake_gen,
                sleep_fn=lambda _s: None,
            )
        self.assertEqual(res["confidence_status"], "SUPPORTED")
        self.assertEqual(called, ["KEY_1", "KEY_1", "KEY_2"])

    def test_10_missing_credentials_skipped_and_validation_still_enforced(self):
        only_four = {"KEY_4": self.creds["KEY_4"]}
        bad_payload = _valid_qa_payload()
        bad_payload["answer_claims"] = [
            {"statement": "Revenue was $999m in 2025.", "evidence_ids": ["E1"]}
        ]
        with patch("answer.gemini_vision.load_api_credentials", return_value=only_four):
            res = answer.answer_question(
                "What was revenue in 2025?",
                retrieved_chunks_override=[_sample_chunk()],
                enable_query_expansion=False,
                enable_context_expansion=False,
                generate_fn=lambda _k, _p, _m: _FakeResp(bad_payload),
            )
        self.assertEqual(res["confidence_status"], "NOT_SUPPORTED")
        self.assertEqual(res["generation_metadata"]["validation_diagnostics"]["rejected_claims_count"], 1)


if __name__ == "__main__":
    unittest.main()
