import json
import tempfile
import unittest
from pathlib import Path

from graphdb_pipeline.run_metrics import SystemResourceMonitor
from graphdb_pipeline.run_metrics import write_benchmark_report


class RunMetricsTests(unittest.TestCase):
    def test_monitor_reports_samples_and_unavailable_metrics_explicitly(self):
        with SystemResourceMonitor(sample_interval_seconds=0.01) as monitor:
            pass

        result = monitor.snapshot()
        self.assertGreaterEqual(result["sample_count"], 2)
        self.assertIn("process_peak_rss_mib", result)
        self.assertIn("ollama_process_peak_rss_mib", result)
        self.assertIn("ollama_process_metrics_available", result)
        self.assertIn("ollama_process_names", result)
        self.assertIn("gpus", result)
        self.assertIn("errors_or_unavailable_metrics", result)
        self.assertIsNotNone(result["started_at_utc"])
        self.assertIsNotNone(result["finished_at_utc"])

    def test_benchmark_report_is_written_as_json(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = write_benchmark_report(
                Path(temporary_directory),
                "run-123",
                {"schema_version": 1, "metric": 2},
            )

            self.assertEqual(path.name, "benchmark_run-123.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {
                "schema_version": 1,
                "metric": 2,
            })

    def test_rejects_unsafe_run_id(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(ValueError, "run_id"):
                write_benchmark_report(Path(temporary_directory), "../latest", {})


if __name__ == "__main__":
    unittest.main()
