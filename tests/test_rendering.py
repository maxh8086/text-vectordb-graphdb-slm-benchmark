import unittest

from graphdb_pipeline.rendering import _render_order_evaluation


class OrderEvaluationRenderingTests(unittest.TestCase):
    def test_empty_splits_render_unavailable_percentages(self):
        summary = {
            "row_target_met": False,
            "retention_target_met": False,
            "quote_validity_pct": None,
            "mean_latency_seconds": None,
            "rows": 0,
            "row_accuracy_pct": None,
            "new_order_rows": 0,
            "real_order_retention_pct": None,
            "benchmark_complete": False,
            "missing_manifest_predictions": [],
            "manifest_predictions": 0,
            "manifest_rows": 0,
            "prediction_status_counts": {},
            "event_accuracy_pct": None,
            "new_order_value_accuracy_pct": None,
            "new_order_months_accuracy_pct": None,
            "valid_citations": 0,
            "total_citations": 0,
        }
        empty_split = {
            "rows": 0,
            "event_accuracy_pct": None,
            "row_accuracy_pct": None,
            "real_order_retention_pct": None,
        }

        html = _render_order_evaluation({
            "summary": summary,
            "by_split": {"d": empty_split, "e": empty_split, "f": empty_split},
            "rows": [],
        })

        self.assertIn("<td>not available</td>", html)
        self.assertIn("Real-order retention", html)


if __name__ == "__main__":
    unittest.main()
