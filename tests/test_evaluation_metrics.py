import unittest

from graphdb_pipeline.evaluation import _optional_number, evaluate_order_predictions


class EvaluationMetricsTests(unittest.TestCase):
    def test_gold_numbers_use_integers_for_whole_amounts_and_floats_for_decimals(self):
        whole = _optional_number("871000000", "value_inr", "one")
        decimal = _optional_number("7.49", "value_inr", "two")

        self.assertEqual(whole, 871000000)
        self.assertIsInstance(whole, int)
        self.assertEqual(decimal, 7.49)
        self.assertIsInstance(decimal, float)

    def test_quality_and_performance_facts_are_aggregated_without_blending_them(self):
        gold_rows = [
            {
                "split": "testd", "split_code": "d", "seq_id": "1", "symbol": "ONE",
                "event": "new_order", "value_inr": 100.0, "execution_months": 12.0,
            },
            {
                "split": "testd", "split_code": "d", "seq_id": "2", "symbol": "TWO",
                "event": "other", "value_inr": None, "execution_months": None,
            },
        ]
        manifest = [
            {"seq_id": "1", "symbol": "ONE", "split": "testd"},
            {"seq_id": "2", "symbol": "TWO", "split": "testd"},
        ]
        predictions = [
            {
                "seq_id": "1", "symbol": "ONE", "status": "needs_review", "event": "new_order",
                "retention_event": "new_order", "value_inr": 100.0, "execution_months": 12.0,
                "citations": [{"valid": True, "field": "event"}],
                "telemetry": {
                    "latency_seconds": 2.0, "prompt_eval_count": 100, "eval_count": 20,
                    "model_prompt_eval_seconds": 0.5, "model_eval_seconds": 0.2,
                    "model_call_attempts": 3, "successful_model_call_count": 2,
                    "model_response_count": 3, "invalid_structured_response_count": 1,
                    "ensemble_passes": 2, "react_planner_attempted": 1,
                    "react_searches": 1, "adjudication_calls": 1,
                    "citation_field_coverage_pct": 100.0, "uncited_claim_count": 0,
                },
            },
            {
                "seq_id": "2", "symbol": "TWO", "status": "ok", "event": "new_order",
                "retention_event": "new_order", "value_inr": None, "execution_months": None,
                "citations": [{"valid": False, "field": "event"}],
                "telemetry": {
                    "latency_seconds": 1.0, "prompt_eval_count": 20, "eval_count": 10,
                    "model_prompt_eval_seconds": 0.5, "model_eval_seconds": 0.1,
                    "model_call_attempts": 2, "successful_model_call_count": 1,
                    "model_response_count": 1,
                    "citation_field_coverage_pct": 0.0, "uncited_claim_count": 1,
                },
            },
        ]

        result = evaluate_order_predictions(gold_rows, predictions, manifest)
        summary = result["summary"]

        self.assertEqual(result["rows"][0]["predicted_event"], "new_order")
        self.assertTrue(result["rows"][0]["row_correct"])
        self.assertEqual(result["rows"][0]["status"], "needs_review")
        self.assertEqual(summary["needs_review_count"], 1)
        self.assertAlmostEqual(summary["event_precision_pct"], 50.0)
        self.assertAlmostEqual(summary["event_recall_pct"], 100.0)
        self.assertAlmostEqual(summary["event_f1_pct"], 100 / 1.5)
        self.assertEqual(summary["attempted_model_call_count"], 5)
        self.assertEqual(summary["successful_model_call_count"], 3)
        self.assertEqual(summary["model_response_count"], 4)
        self.assertEqual(summary["invalid_structured_response_count"], 1)
        self.assertAlmostEqual(summary["prompt_tokens_per_second"], 120.0)
        self.assertAlmostEqual(summary["generated_tokens_per_second"], 100.0)
        self.assertEqual(summary["react_search_count"], 1)
        self.assertAlmostEqual(summary["citation_field_coverage_pct"], 50.0)
        self.assertEqual(summary["uncited_claim_count"], 1)


if __name__ == "__main__":
    unittest.main()
