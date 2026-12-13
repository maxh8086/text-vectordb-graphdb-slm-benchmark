import unittest

from graphdb_pipeline.rendering import _render_order_evaluation, _render_order_predictions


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


class OrderPredictionRenderingTests(unittest.TestCase):
    def test_trace_moves_qualifier_to_final_pipe_and_explains_review_reason(self):
        html = _render_order_predictions([{
            "symbol": "DBL",
            "seq_id": "106635943",
            "status": "needs_review",
            "event": "new_order",
            "order_amount": 268,
            "amount_unit": "crore",
            "amount_qualifier": "exact",
            "execution_months": 24,
            "decision_note": "Received a letter of award.",
            "uncited_claims": ["event"],
            "citations": [],
            "telemetry": {},
        }])

        self.assertIn(
            "new_order | reported amount 268.00 crore | 24 months | (exact)",
            html,
        )
        self.assertIn("Review reason: missing a valid event-field citation.", html)

    def test_trace_formats_one_decimal_amount_with_two_places(self):
        html = _render_order_predictions([{
            "symbol": "SAATVIKGL",
            "seq_id": "106544741",
            "status": "ok",
            "event": "new_order",
            "order_amount": 87.1,
            "amount_unit": "crore",
            "amount_qualifier": "exact",
            "execution_months": None,
            "citations": [],
            "telemetry": {},
        }])

        self.assertIn("reported amount 87.10 crore", html)


if __name__ == "__main__":
    unittest.main()
