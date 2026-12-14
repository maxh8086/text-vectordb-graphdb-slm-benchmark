import unittest

from graphdb_pipeline.rendering import (
    _render_order_evaluation,
    _render_order_predictions,
    _render_vector_prediction_traces,
)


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
            "use_case_rows": 1,
            "use_case_row_accuracy_pct": 100.0,
            "incoming_award_precision_pct": 100.0,
            "incoming_award_recall_pct": 100.0,
            "incoming_award_f1_pct": 100.0,
            "source_amount_accuracy_pct": 100.0,
            "direction_accuracy_pct": 100.0,
            "stage_accuracy_pct": 100.0,
            "binding_status_accuracy_pct": 100.0,
            "conditions_match_pct": 100.0,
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
        self.assertIn("Incoming-award recall", html)
        self.assertIn("Source amount accuracy", html)
        self.assertIn("Binding-status accuracy", html)


class OrderPredictionRenderingTests(unittest.TestCase):
    def test_trace_moves_qualifier_to_final_pipe_and_explains_review_reason(self):
        html = _render_order_predictions([{
            "symbol": "DBL",
            "seq_id": "106635943",
            "status": "needs_review",
            "event": "new_order",
            "order_amount": 268,
            "currency_code": "INR",
            "amount_unit": "crore",
            "amount_qualifier": "exact",
            "execution_months": 24,
            "contract_period": "25 years",
            "capacity": "62 MW (AC)",
            "order_quantity": "2 units",
            "decision_note": "Received a letter of award.",
            "uncited_claims": ["event"],
            "citations": [],
            "telemetry": {"initial_evidence_chars": 800, "react_evidence_chars": 1250, "react_evidence_nodes": 2},
        }])

        self.assertIn(
            "new_order | reported amount 268 INR crore | 24 months | contract period: 25 years | capacity: 62 MW (AC) | order quantity: 2 units | (exact)",
            html,
        )
        self.assertIn("Review reason: missing a valid event-field citation.", html)
        self.assertIn("800 chars", html)
        self.assertIn("2 passages, 1,250 chars", html)

    def test_trace_formats_one_decimal_amount_with_two_places(self):
        html = _render_order_predictions([{
            "symbol": "SAATVIKGL",
            "seq_id": "106544741",
            "status": "ok",
            "event": "new_order",
            "order_amount": 87.1,
            "currency_code": "INR",
            "amount_unit": "crore",
            "amount_qualifier": "exact",
            "execution_months": None,
            "citations": [],
            "telemetry": {},
        }])

        self.assertIn("reported amount 87.1 INR crore", html)
        self.assertIn("contract period: not stated", html)

    def test_vector_trace_shows_contract_period_after_execution_months(self):
        html = _render_vector_prediction_traces([{
            "symbol": "CEIGALL",
            "seq_id": "106567172",
            "status": "ok",
            "event": "new_order",
            "order_amount": 1369,
            "amount_unit": "crore",
            "amount_qualifier": "approximate",
            "execution_months": 18,
            "contract_period": "25 years",
            "capacity": "337 MW",
            "order_quantity": "2 PPAs",
            "citations": [],
            "telemetry": {"react_evidence_chars": 512, "react_evidence_nodes": 1},
        }])

        self.assertIn(
            "18 months | contract period: 25 years | capacity: 337 MW | order quantity: 2 PPAs",
            html,
        )
        self.assertIn("1 passage, 512 chars", html)


if __name__ == "__main__":
    unittest.main()
