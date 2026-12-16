import tempfile
import unittest
from pathlib import Path

from graphdb_pipeline.classification import convert_duration_to_months
from graphdb_pipeline.evaluation import (
    _optional_number,
    _source_amount_matches,
    evaluate_order_predictions,
    load_order_gold_key,
    score_extra_fields,
)


class EvaluationMetricsTests(unittest.TestCase):
    def test_execution_months_keep_fractional_values_without_trailing_zero(self):
        whole = convert_duration_to_months(90, "days")
        self.assertIs(type(whole), int)
        self.assertEqual(whole, 3)
        self.assertEqual(convert_duration_to_months(8, "weeks"), 1.87)
        self.assertEqual(convert_duration_to_months(15, "days"), 0.5)

    def test_extra_field_scoring_handles_missing_predictions_without_type_error(self):
        scores = score_extra_fields(
            [{"seq_id": "1", "currency": None, "unit_price": None}],
            {"1": {"currency": "Rs", "unit_price": "none"}},
        )
        self.assertEqual(scores["currency"]["correct"], 0)
        self.assertEqual(scores["currency"]["labelled"], 1)
        self.assertEqual(scores["unit_price"]["correct"], 1)

    def test_contract_period_scoring_normalizes_format_without_merging_tenures(self):
        for predicted, gold, correct in [
            ("Ten (10) years", "10 years", 1),
            ("03.50 Years", "3.5 years", 1),
            ("15 years", "5 years", 0),
            ("10 years", "03 years warranty followed by 07 years CAMC", 0),
            (None, "none", 1),
        ]:
            with self.subTest(predicted=predicted, gold=gold):
                scores = score_extra_fields(
                    [{"seq_id": "1", "contract_period": predicted}],
                    {"1": {"contract_period": gold}},
                )
                self.assertEqual(scores["contract_period"]["correct"], correct)
    def test_gold_numbers_use_integers_for_whole_amounts_and_floats_for_decimals(self):
        whole = _optional_number("871000000", "value_inr", "one")
        decimal = _optional_number("7.49", "value_inr", "two")

        self.assertEqual(whole, 871000000)
        self.assertIsInstance(whole, int)
        self.assertEqual(decimal, 7.49)
        self.assertIsInstance(decimal, float)

    def test_source_amount_match_preserves_currency_scale_and_qualifier_without_fx(self):
        gold = {
            "source_amount": 1369, "source_currency": "Rs", "source_scale": "crore",
            "source_qualifier": "approximate",
        }
        prediction = {
            "order_amount": 1369.0, "currency_code": "INR", "amount_unit": "crores",
            "amount_qualifier": "approximately",
        }
        self.assertTrue(_source_amount_matches(prediction, gold))
        prediction["currency_code"] = "USD"
        self.assertFalse(_source_amount_matches(prediction, gold))
        prediction["currency_code"] = "INR"
        prediction["order_amount"] = 1370
        self.assertFalse(_source_amount_matches(prediction, gold))
        prediction["order_amount"] = 1369
        prediction["amount_qualifier"] = "exact"
        self.assertFalse(_source_amount_matches(prediction, gold))

    def test_use_case_metrics_score_direction_stage_and_source_amount_without_citation_gate(self):
        gold_rows = [{
            "split": "testd", "split_code": "d", "seq_id": "1", "symbol": "ONE",
            "event": "new_order", "value_inr": None, "execution_months": 18,
            "use_case_role": "receives_work", "use_case_stage": "loa_received",
            "use_case_binding_status": "confirmed", "use_case_conditions": "subject to statutory approval",
            "source_amount": 1369, "source_currency": "INR", "source_scale": "crore",
            "source_qualifier": "approximate",
        }]
        predictions = [{
            "seq_id": "1", "symbol": "ONE", "status": "needs_review", "event": "new_order",
            "role": "receives_work", "stage": "loa_received", "binding_status": "confirmed",
            "stage_conditions": "subject to statutory approval", "order_amount": 1369,
            "currency_code": "INR", "amount_unit": "crore", "amount_qualifier": "approximate",
            "execution_months": 18,
            "citations": [{"field": "order_amount", "valid": False}],
        }]
        result = evaluate_order_predictions(
            gold_rows, predictions, [{"seq_id": "1", "symbol": "ONE", "split": "testd"}],
        )
        row = result["rows"][0]
        self.assertTrue(row["use_case_row_correct"])
        self.assertTrue(row["source_amount_correct"])
        self.assertEqual(result["summary"]["source_amount_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["binding_status_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["conditions_match_pct"], 100.0)
        self.assertEqual(result["summary"]["use_case_row_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["answer_correctness_pct"], 100.0)

    def test_gold_loader_accepts_complete_use_case_labels_and_rejects_partial_schema(self):
        manifest = [{"seq_id": "1", "symbol": "ONE", "split": "testd"}]
        header = (
            "split,seq_id,symbol,event,value_inr,execution_months,use_case_role,use_case_stage,"
            "use_case_binding_status,use_case_conditions,source_amount,source_currency,source_scale,source_qualifier\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "evaluation_key.csv"
            path.write_text(
                header + "testd,1,ONE,new_order,,18,receives_work,loa_received,confirmed,subject to statutory approval,1369,INR,crore,approximate\n",
                encoding="utf-8",
            )
            loaded = load_order_gold_key(path, manifest, only_loaded=True)
            self.assertEqual(loaded[0]["source_amount"], 1369)
            self.assertEqual(loaded[0]["use_case_role"], "receives_work")
            path.write_text(
                "split,seq_id,symbol,event,value_inr,execution_months,use_case_role\n"
                "testd,1,ONE,new_order,,18,receives_work\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Use-case gold schema must include all"):
                load_order_gold_key(path, manifest, only_loaded=True)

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
        self.assertEqual(summary["answer_correctness_pct"], 50.0)
        self.assertEqual(summary["groundedness_proxy_pct"], 50.0)
        self.assertEqual(summary["citation_correctness_pct"], 50.0)
        self.assertIsNone(summary["retrieval_recall_at_k_pct"])
        self.assertIsNone(summary["retrieval_precision_at_k_pct"])
        self.assertIsNone(summary["retrieval_mrr"])
        self.assertEqual(summary["retrieval_metric_status"], "not_measured")
        self.assertIn("Gold relevant-passage annotations", summary["retrieval_metric_note"])

    def test_confusion_matrices_separate_order_identification_value_and_duration_presence(self):
        gold_rows = [
            {"split": "testd", "split_code": "d", "seq_id": "1", "symbol": "ONE",
             "event": "new_order", "value_inr": 100, "execution_months": 12},
            {"split": "testd", "split_code": "d", "seq_id": "2", "symbol": "TWO",
             "event": "new_order", "value_inr": None, "execution_months": None},
            {"split": "testd", "split_code": "d", "seq_id": "3", "symbol": "THREE",
             "event": "other", "value_inr": None, "execution_months": None},
            {"split": "testd", "split_code": "d", "seq_id": "4", "symbol": "FOUR",
             "event": "results_or_order_book", "value_inr": None, "execution_months": None},
        ]
        manifest = [
            {"seq_id": row["seq_id"], "symbol": row["symbol"], "split": row["split"]}
            for row in gold_rows
        ]
        predictions = [
            {"seq_id": "1", "status": "ok", "event": "new_order", "value_inr": 100, "execution_months": 2},
            {"seq_id": "2", "status": "ok", "event": "new_order", "value_inr": None, "execution_months": 36},
            {"seq_id": "3", "status": "ok", "event": "new_order", "value_inr": None, "execution_months": None},
            {"seq_id": "4", "status": "model_error", "event": None, "value_inr": None, "execution_months": None},
        ]

        summary = evaluate_order_predictions(gold_rows, predictions, manifest)["summary"]
        order_matrix = summary["order_identification_confusion_matrix"]["matrix"]
        value_matrix = summary["value_presence_confusion_matrix"]["matrix"]
        duration_matrix = summary["duration_presence_confusion_matrix"]["matrix"]

        self.assertEqual(order_matrix["order"]["order"], 2)
        self.assertEqual(order_matrix["not_order"]["order"], 1)
        self.assertEqual(order_matrix["not_order"]["unclassified"], 1)
        self.assertEqual(value_matrix["present"]["present"], 1)
        self.assertEqual(value_matrix["absent"]["absent"], 1)
        self.assertEqual(duration_matrix["present"]["present"], 1)
        self.assertEqual(duration_matrix["absent"]["present"], 1)
        self.assertEqual(summary["duration_presence_confusion_matrix"]["gold_labels"], ["present", "absent"])


class GoldKeyCompletenessTests(unittest.TestCase):
    CORPORA = Path(__file__).resolve().parents[1] / "data/corpora"

    def _rows(self, name):
        import csv

        with open(self.CORPORA / name, encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_fields_rows_have_no_blank_cells(self):
        for row in self._rows("evaluation_key_fields.csv"):
            for column, value in row.items():
                if column is None:
                    continue
                self.assertTrue(
                    (value or "").strip(),
                    f"seq_id {row.get('seq_id')} has a blank cell in column {column}",
                )

    def test_key_rows_have_event_and_eligibility(self):
        required = ("split", "seq_id", "symbol", "event", "score_eligible")
        for row in self._rows("evaluation_key.csv"):
            for column in required:
                self.assertTrue(
                    (row.get(column) or "").strip(),
                    f"seq_id {row.get('seq_id')} has a blank {column}",
                )

    def test_fields_and_key_cover_same_seq_ids(self):
        fields_ids = {row["seq_id"].strip() for row in self._rows("evaluation_key_fields.csv")}
        key_ids = {
            row["seq_id"].strip()
            for row in self._rows("evaluation_key.csv")
            if row["score_eligible"].strip().lower() == "true"
        }
        self.assertTrue(key_ids <= fields_ids, f"scored key seq_ids missing from fields: {sorted(key_ids - fields_ids)}")


if __name__ == "__main__":
    unittest.main()
