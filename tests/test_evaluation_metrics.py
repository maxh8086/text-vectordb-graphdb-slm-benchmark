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


KEY_HEADER = "split,seq_id,symbol,event,execution_months,contract_value,currency"


def _order_gold(contract_value, currency, execution_months=None):
    return {
        "split": "testd", "split_code": "d", "seq_id": "1", "symbol": "ONE", "event": "new_order",
        "execution_months": execution_months,
        "contract_value": contract_value, "currency": currency,
    }


def _order_prediction(order_amount, amount_unit, currency_code, value_inr=None, execution_months=None):
    return {
        "seq_id": "1", "symbol": "ONE", "status": "ok", "event": "new_order",
        "order_amount": order_amount, "amount_unit": amount_unit, "currency_code": currency_code,
        "value_inr": value_inr, "execution_months": execution_months,
    }


def _score_one(gold, prediction):
    result = evaluate_order_predictions(
        [gold], [prediction], [{"seq_id": "1", "symbol": "ONE", "split": "testd"}],
    )
    return result["rows"][0]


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
        whole = _optional_number("871000000", "contract_value", "one")
        decimal = _optional_number("7.49", "contract_value", "two")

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
            "contract_value": 13_690_000_000, "currency": "INR",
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
        self.assertTrue(row["value_correct"])
        self.assertEqual(result["summary"]["source_amount_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["binding_status_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["conditions_match_pct"], 100.0)
        self.assertEqual(result["summary"]["use_case_row_accuracy_pct"], 100.0)
        self.assertEqual(result["summary"]["answer_correctness_pct"], 100.0)

    def test_gold_loader_accepts_complete_use_case_labels_and_rejects_partial_schema(self):
        manifest = [{"seq_id": "1", "symbol": "ONE", "split": "testd"}]
        header = (
            KEY_HEADER + ",use_case_role,use_case_stage,"
            "use_case_binding_status,use_case_conditions,source_amount,source_currency,source_scale,source_qualifier\n"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "evaluation_key.csv"
            path.write_text(
                header + "testd,1,ONE,new_order,18,13690000000,INR,receives_work,loa_received,confirmed,"
                "subject to statutory approval,1369,INR,crore,approximate\n",
                encoding="utf-8",
            )
            loaded = load_order_gold_key(path, manifest, only_loaded=True)
            self.assertEqual(loaded[0]["source_amount"], 1369)
            self.assertEqual(loaded[0]["use_case_role"], "receives_work")
            self.assertEqual(loaded[0]["contract_value"], 13690000000)
            self.assertEqual(loaded[0]["currency"], "INR")
            path.write_text(
                KEY_HEADER + ",use_case_role\n"
                "testd,1,ONE,new_order,18,13690000000,INR,receives_work\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Use-case gold schema must include all"):
                load_order_gold_key(path, manifest, only_loaded=True)

    def test_gold_loader_requires_contract_value_and_currency_columns(self):
        manifest = [{"seq_id": "1", "symbol": "ONE", "split": "testd"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "evaluation_key.csv"
            path.write_text(
                "split,seq_id,symbol,event,execution_months,contract_value\n"
                "testd,1,ONE,new_order,18,5000000\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "must include columns"):
                load_order_gold_key(path, manifest, only_loaded=True)

    def test_gold_loader_does_not_return_value_inr(self):
        manifest = [{"seq_id": "1", "symbol": "ONE", "split": "testd"}]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "evaluation_key.csv"
            path.write_text(KEY_HEADER + "\ntestd,1,ONE,new_order,18,5000000,INR\n", encoding="utf-8")
            loaded = load_order_gold_key(path, manifest, only_loaded=True)
        self.assertNotIn("value_inr", loaded[0])
        self.assertEqual(loaded[0]["contract_value"], 5000000)
        self.assertEqual(loaded[0]["currency"], "INR")

    def test_order_value_is_native_amount_within_half_percent_and_same_currency(self):
        cases = [
            # gold contract_value, gold currency, predicted amount, unit, currency_code, expected
            (18_000_000_000, "INR", 1800, "crore", "INR", True),
            (18_072_000_000, "INR", 1800, "crore", "INR", True),
            (18_108_000_000, "INR", 1800, "crore", "INR", False),
            (5_000_000, "INR", 50, "lakh", "INR", True),
            (5_000_000, "INR", 5, "lakh", "INR", False),
            (5_000_000, "INR", 5_000_000, "unit", "USD", False),
            (5_000_000, "INR", 5_000_000, None, "INR", False),
            (5_000_000, "INR", None, None, None, False),
            (None, None, None, None, None, True),
            (None, None, 1000, "crore", "INR", False),
            (100, "USD", 100, "unit", "USD", True),
        ]
        for gold_cv, gold_cur, amount, unit, code, expected in cases:
            with self.subTest(gold=gold_cv, currency=gold_cur, amount=amount, unit=unit, code=code):
                row = _score_one(_order_gold(gold_cv, gold_cur), _order_prediction(amount, unit, code))
                self.assertIs(row["value_correct"], expected)
                self.assertIs(row["row_correct"], expected)

    def test_order_value_ignores_legacy_value_inr_and_fx(self):
        # The predicted value_inr (FX-converted) is never the scoring basis.
        row = _score_one(
            _order_gold(100, "USD"),
            _order_prediction(100, "unit", "USD", value_inr=8300),
        )
        self.assertTrue(row["value_correct"])
        row = _score_one(
            _order_gold(18_000_000_000, "INR"),
            _order_prediction(1800, "crore", "INR", value_inr=None),
        )
        self.assertTrue(row["value_correct"])

    def test_unverified_predicted_amount_counts_as_no_amount(self):
        unverified = _order_prediction(1800, "crore", "INR")
        unverified["amount_check"] = "unverified_monetary_amount"
        unverified["fx_status"] = "no_amount"
        row = _score_one(_order_gold(None, None), unverified)
        self.assertTrue(row["value_correct"])
        self.assertIsNone(row["predicted_contract_value"])
        row = _score_one(_order_gold(18_000_000_000, "INR"), unverified)
        self.assertFalse(row["value_correct"])
        self.assertIsNone(row["predicted_contract_value"])

    def test_verified_amount_without_fx_rate_is_scored_on_native_amount(self):
        prediction = _order_prediction(1800, "crore", "INR", value_inr=None)
        prediction["amount_check"] = "found"
        prediction["fx_status"] = "no_fx_rate"
        row = _score_one(_order_gold(18_000_000_000, "INR"), prediction)
        self.assertTrue(row["value_correct"])
        self.assertEqual(row["predicted_contract_value"], 18_000_000_000)

    def test_score_rows_expose_native_and_legacy_fields(self):
        gold = _order_gold(18_000_000_000, "INR")
        prediction = _order_prediction(1800, "crore", "INR", value_inr=18_000_000_000)
        row = _score_one(gold, prediction)
        self.assertIsNone(row["gold_value_inr"])
        self.assertEqual(row["predicted_value_inr"], 18_000_000_000)
        self.assertEqual(row["gold_contract_value"], 18_000_000_000)
        self.assertEqual(row["gold_currency"], "INR")
        self.assertEqual(row["predicted_contract_value"], 18_000_000_000)
        self.assertEqual(row["predicted_currency"], "INR")

    def test_quality_and_performance_facts_are_aggregated_without_blending_them(self):
        gold_rows = [
            {
                "split": "testd", "split_code": "d", "seq_id": "1", "symbol": "ONE",
                "event": "new_order", "value_inr": None, "execution_months": 12.0,
                "contract_value": 100.0, "currency": "INR",
            },
            {
                "split": "testd", "split_code": "d", "seq_id": "2", "symbol": "TWO",
                "event": "other", "value_inr": None, "execution_months": None,
                "contract_value": None, "currency": None,
            },
        ]
        manifest = [
            {"seq_id": "1", "symbol": "ONE", "split": "testd"},
            {"seq_id": "2", "symbol": "TWO", "split": "testd"},
        ]
        predictions = [
            {
                "seq_id": "1", "symbol": "ONE", "status": "needs_review", "event": "new_order",
                "retention_event": "new_order", "order_amount": 100.0, "amount_unit": "unit",
                "currency_code": "INR", "value_inr": 100.0, "execution_months": 12.0,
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
             "event": "new_order", "value_inr": None, "execution_months": 12,
             "contract_value": 100, "currency": "INR"},
            {"split": "testd", "split_code": "d", "seq_id": "2", "symbol": "TWO",
             "event": "new_order", "value_inr": None, "execution_months": None,
             "contract_value": None, "currency": None},
            {"split": "testd", "split_code": "d", "seq_id": "3", "symbol": "THREE",
             "event": "other", "value_inr": None, "execution_months": None,
             "contract_value": None, "currency": None},
            {"split": "testd", "split_code": "d", "seq_id": "4", "symbol": "FOUR",
             "event": "results_or_order_book", "value_inr": None, "execution_months": None,
             "contract_value": None, "currency": None},
        ]
        manifest = [
            {"seq_id": row["seq_id"], "symbol": row["symbol"], "split": row["split"]}
            for row in gold_rows
        ]
        predictions = [
            {"seq_id": "1", "status": "ok", "event": "new_order", "order_amount": 100,
             "amount_unit": "unit", "currency_code": "INR", "execution_months": 2},
            {"seq_id": "2", "status": "ok", "event": "new_order", "order_amount": None,
             "amount_unit": None, "currency_code": None, "execution_months": 36},
            {"seq_id": "3", "status": "ok", "event": "new_order", "order_amount": None,
             "amount_unit": None, "currency_code": None, "execution_months": None},
            {"seq_id": "4", "status": "model_error", "event": None, "order_amount": None,
             "amount_unit": None, "currency_code": None, "execution_months": None},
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
