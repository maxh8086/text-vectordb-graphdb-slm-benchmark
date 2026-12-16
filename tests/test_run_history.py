import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_run_history import build_run_history


def _report(run_id, saved_at, model, row_score, amount_score, embedding="embed-v1"):
    return {
        "schema_version": 1,
        "run_id": run_id,
        "saved_at_utc": saved_at,
        "notebook_version": "v5-local",
        "configuration": {"model": model, "embedding_model": embedding},
        "methods": {
            method: {
                "evaluation": {
                    "summary": {
                        "rows": 149,
                        "benchmark_complete": True,
                        "row_accuracy_pct": row_score,
                        "event_accuracy_pct": 90.0,
                        "real_order_retention_pct": 98.0,
                        "new_order_value_accuracy_pct": amount_score,
                        "new_order_months_accuracy_pct": 80.0,
                    }
                }
            }
            for method in ("plain_text", "vector", "graph")
        },
    }


class RunHistoryTests(unittest.TestCase):
    def test_builds_model_grouped_history_and_same_model_deltas(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            results = root / "results"
            results.mkdir()
            reports = (
                _report("gemma-old", "2026-12-14T08:00:00Z", "Gemma", 40.0, 50.0),
                _report("qwen", "2026-12-14T08:30:00Z", "Qwen", 45.0, 55.0),
                _report("gemma-new", "2026-12-14T09:00:00Z", "Gemma", 52.0, 64.0, "embed-v2"),
            )
            for report in reports:
                (results / f"benchmark_{report['run_id']}.json").write_text(
                    json.dumps(report), encoding="utf-8"
                )

            output, count, warnings = build_run_history(results, root / "history.html")
            html = output.read_text(encoding="utf-8")

            self.assertEqual(count, 3)
            self.assertEqual(warnings, [])
            self.assertIn("Gemma", html)
            self.assertIn("Qwen", html)
            self.assertIn("gemma-old", html)
            self.assertIn("gemma-new", html)
            self.assertIn("+12.0 pp", html)
            self.assertIn("+14.0 pp", html)
            self.assertIn("embed-v1 → embed-v2", html)
            self.assertIn("Latest run per model", html)
            self.assertNotIn("{latest_headers}", html)
            self.assertNotIn("{delta_headers}", html)

    def test_empty_history_has_clear_message(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output, count, warnings = build_run_history(root / "missing", root / "history.html")
            html = output.read_text(encoding="utf-8")
            self.assertEqual(count, 0)
            self.assertFalse(warnings)
            self.assertIn("No benchmark JSON reports found", html)


if __name__ == "__main__":
    unittest.main()
