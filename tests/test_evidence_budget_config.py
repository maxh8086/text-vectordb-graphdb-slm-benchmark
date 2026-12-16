"""Evidence budget and pinned vector query must come from graphdb_pipeline.config."""

import importlib
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from graphdb_pipeline import config

REPO_ROOT = Path(__file__).resolve().parents[1] / "graphdb_pipeline"


class EvidenceBudgetConfigTests(unittest.TestCase):
    """Check the default budget and that call sites no longer hardcode 18000."""

    def test_default_budget_is_18000(self):
        env = {k: v for k, v in os.environ.items() if k != "V5_MAX_EVIDENCE_CHARS_PER_CALL"}
        with mock.patch.dict(os.environ, env, clear=True):
            reloaded = importlib.reload(config)
            try:
                self.assertEqual(reloaded.MAX_EVIDENCE_CHARS_PER_CALL, 18000)
            finally:
                importlib.reload(config)

    def test_graph_store_has_no_hardcoded_budget(self):
        source = (REPO_ROOT / "graph_store.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b18000\b", source))
        self.assertIn("config.MAX_EVIDENCE_CHARS_PER_CALL", source)

    def test_vector_store_has_no_hardcoded_budget(self):
        source = (REPO_ROOT / "vector_store.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b18000\b", source))
        self.assertIn("config.MAX_EVIDENCE_CHARS_PER_CALL", source)

    def test_classification_has_no_hardcoded_budget(self):
        source = (REPO_ROOT / "classification.py").read_text(encoding="utf-8")
        self.assertNotIn("len(text) > 18000", source)
        self.assertIn("config.MAX_EVIDENCE_CHARS_PER_CALL", source)

    def test_vector_query_is_pinned_non_empty_string(self):
        self.assertIsInstance(config.VECTOR_QUERY, str)
        self.assertTrue(config.VECTOR_QUERY.strip())


if __name__ == "__main__":
    unittest.main()
