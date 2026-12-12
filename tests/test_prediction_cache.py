"""Tests for persistent prediction cache behavior."""

import json
import tempfile
import unittest
from pathlib import Path

from prediction_cache import PredictionCache, build_cache_config


class PredictionCacheTests(unittest.TestCase):
    """Exercise cache identity, persistence, and cleanup behavior."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = build_cache_config(
            "vector", version="1", model="test-model", num_ctx=2048,
            parser_version="p1",
        )
        self.document = {"seq_id": "doc-1", "sha256": "ABCDEF0123456789fedc"}
        self.prediction = {"seq_id": "doc-1", "status": "ok", "text": "₹ 725 crore"}
        self.cache = PredictionCache(self.root, self.config)

    def tearDown(self):
        self.temp.cleanup()

    def test_put_get_round_trip_marks_cache_hit_without_persisting_marker(self):
        prediction = {**self.prediction, "cache_hit": False}
        self.assertTrue(self.cache.put(self.document, prediction))
        result = self.cache.get(self.document)
        self.assertEqual(result, {**self.prediction, "cache_hit": True})
        stored = json.loads(self.cache.path_for(self.document).read_text(encoding="utf-8"))
        self.assertNotIn("cache_hit", stored)

    def test_transient_statuses_are_not_stored(self):
        for status in ("model_error", "retrieval_error"):
            prediction = {"status": status}
            self.assertFalse(self.cache.put(self.document, prediction))
            self.assertFalse(self.cache.path_for(self.document).exists())

    def test_disabled_cache_never_reads_or_writes_and_creates_no_directory(self):
        cache = PredictionCache(self.root / "disabled", self.config, enabled=False)
        self.assertIsNone(cache.get(self.document))
        self.assertFalse(cache.put(self.document, self.prediction))
        self.assertFalse(cache.directory.exists())

    def test_different_config_has_different_directory_and_misses(self):
        self.cache.put(self.document, self.prediction)
        other_config = {**self.config, "version": "2"}
        other = PredictionCache(self.root, other_config)
        self.assertNotEqual(self.cache.directory, other.directory)
        self.assertIsNone(other.get(self.document))

    def test_different_sha256_misses(self):
        self.cache.put(self.document, self.prediction)
        other_document = {**self.document, "sha256": "0011223344556677"}
        self.assertIsNone(self.cache.get(other_document))

    def test_corrupt_json_returns_none(self):
        path = self.cache.path_for(self.document)
        path.write_text("{broken", encoding="utf-8")
        self.assertIsNone(self.cache.get(self.document))

    def test_seed_matches_seq_id_and_skips_unmatched(self):
        documents = [self.document, {"seq_id": "doc-2", "sha256": "1234567890abcdef"}]
        predictions = [
            {"seq_id": "doc-2", "status": "ok"},
            {"seq_id": "missing", "status": "ok"},
        ]
        self.assertEqual(self.cache.seed(documents, predictions), 1)
        self.assertIsNone(self.cache.get(self.document))
        self.assertEqual(self.cache.get(documents[1])["seq_id"], "doc-2")

    def test_clear_removes_predictions_but_keeps_config(self):
        self.cache.put(self.document, self.prediction)
        self.assertTrue((self.cache.directory / "config.json").exists())
        self.assertEqual(self.cache.clear(), 1)
        self.assertTrue((self.cache.directory / "config.json").exists())
        self.assertIsNone(self.cache.get(self.document))

    def test_non_ascii_text_round_trips(self):
        self.cache.put(self.document, self.prediction)
        self.assertEqual(self.cache.get(self.document)["text"], "₹ 725 crore")


if __name__ == "__main__":
    unittest.main()
