import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from graphdb_pipeline import classification, config
from graphdb_pipeline.evaluation import evaluate_order_predictions
from graphdb_pipeline.rendering import (
    _render_order_evaluation,
    _render_order_predictions,
    _render_vector_prediction_traces,
)

FX_CSV = "currency,date,inr_per_unit\nUSD,2026-12-01,90.0\n"


@contextmanager
def _fx_table():
    """Point the classification FX loader at a one-row USD table and reset its cache."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "fx_rates_inr.csv"
        path.write_text(FX_CSV, encoding="utf-8")
        with patch.object(config, "FX_RATES_PATH", path), \
                patch.object(classification, "_FX_TABLE", None), \
                patch.object(classification, "_FX_DATES", {}):
            yield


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
        self.assertNotIn("Top 5 real examples", html)

    def test_dashboard_ranks_failure_reasons_and_shows_five_largest_amount_examples(self):
        gold = []
        predictions = []
        manifest = []
        filing_dates = {}
        for index in range(6):
            seq_id = str(index + 1)
            symbol = f"CO{index + 1}"
            gold.append({
                "split": "testd", "split_code": "d", "seq_id": seq_id, "symbol": symbol,
                "event": "new_order", "contract_value": 1_000_000 * (index + 1), "currency": "INR",
                "execution_months": 12,
            })
            predictions.append({
                "seq_id": seq_id, "symbol": symbol, "status": "ok", "event": "new_order",
                "retention_event": "new_order",
                "order_amount": 1 * (index + 1), "currency_code": "INR", "amount_unit": "crore",
                "amount_check": "found", "execution_months": 24 if index < 2 else 12,
                "decision_note": "Incoming order.", "citations": [],
            })
            manifest.append({"seq_id": seq_id, "symbol": symbol, "split": "testd"})
            filing_dates[seq_id] = "2026-12-10"

        result = evaluate_order_predictions(gold, predictions, manifest)
        html = _render_order_evaluation(result, filing_dates=filing_dates)

        self.assertIn("Top common issues", html)
        self.assertIn("Order value (amount or currency): <b>6</b> rows", html)
        self.assertIn("Delivery timeline: <b>2</b> rows", html)
        self.assertIn("Top 5 real examples: largest order amounts with value mismatches", html)
        self.assertIn("Answer correctness", html)
        self.assertIn("Order identification matrix", html)
        self.assertIn("Order-value presence matrix", html)
        self.assertIn("Execution-duration presence matrix", html)
        self.assertIn("Gold \\ Predicted", html)
        self.assertIn("Retrieval Recall@k", html)
        self.assertIn("Retrieval Precision@k", html)
        self.assertIn("Retrieval MRR", html)
        self.assertIn("not measured</b>", html)
        self.assertIn("Groundedness proxy (exact quote/source match)", html)
        self.assertIn("not measured without gold relevant-passage annotations and a common K", html)
        self.assertEqual(html.count("<td>CO"), 5)
        self.assertIn("<td>CO6</td>", html)
        self.assertNotIn("<td>CO1</td>", html)
        self.assertIn("6,000,000 INR", html)
        self.assertIn("60,000,000 INR", html)
        self.assertIn("fx_estimated: false", html)

    def test_dashboard_ranks_gold_by_converted_amount_and_never_by_raw_amount(self):
        gold = [
            {"split": "testd", "split_code": "d", "seq_id": "1", "symbol": "USD1",
             "event": "new_order", "contract_value": 1_000_000, "currency": "USD", "execution_months": 12},
            {"split": "testd", "split_code": "d", "seq_id": "2", "symbol": "INR2",
             "event": "new_order", "contract_value": 5_000_000, "currency": "INR", "execution_months": 12},
            {"split": "testd", "split_code": "d", "seq_id": "3", "symbol": "XYZ3",
             "event": "new_order", "contract_value": 9_000_000_000, "currency": "XYZ", "execution_months": 12},
            {"split": "testd", "split_code": "d", "seq_id": "4", "symbol": "NOAMT4",
             "event": "new_order", "contract_value": None, "currency": None, "execution_months": 12},
        ]
        predictions = [
            {"seq_id": str(index), "symbol": symbol, "status": "ok", "event": "new_order",
             "retention_event": "new_order", "order_amount": 1, "amount_unit": "crore",
             "currency_code": "INR", "amount_check": "found", "execution_months": 12,
             "decision_note": "", "citations": []}
            for index, symbol in ((1, "USD1"), (2, "INR2"), (3, "XYZ3"), (4, "NOAMT4"))
        ]
        manifest = [{"seq_id": str(index), "symbol": symbol, "split": "testd"}
                    for index, symbol in ((1, "USD1"), (2, "INR2"), (3, "XYZ3"), (4, "NOAMT4"))]
        filing_dates = {str(index): "2026-12-10" for index in range(1, 5)}

        with _fx_table():
            result = evaluate_order_predictions(gold, predictions, manifest)
            html = _render_order_evaluation(result, filing_dates=filing_dates)

        positions = [html.index(f"<td>{symbol}</td>") for symbol in ("USD1", "INR2", "XYZ3", "NOAMT4")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("1,000,000 USD", html)
        self.assertIn("INR estimate 90,000,000", html)
        self.assertIn("fx_estimated: true", html)
        self.assertIn("fx_estimated: false", html)
        self.assertIn("fx_date 2026-12-01", html)
        self.assertIn("no_fx_rate", html)
        self.assertIn("no_amount", html)
        self.assertNotIn("10,000,000,000", html)

    def test_dashboard_computes_confusion_matrices_for_saved_rows_without_precomputed_summary(self):
        gold = [{
            "split": "testd", "split_code": "d", "seq_id": "1", "symbol": "CO1",
            "event": "new_order", "contract_value": 100, "currency": "INR", "execution_months": 12,
        }]
        predictions = [{
            "seq_id": "1", "symbol": "CO1", "status": "ok", "event": "new_order",
            "retention_event": "new_order", "order_amount": 100, "amount_unit": "unit",
            "currency_code": "INR", "amount_check": "found", "execution_months": 12,
            "citations": [],
        }]
        result = evaluate_order_predictions(
            gold, predictions, [{"seq_id": "1", "symbol": "CO1", "split": "testd"}],
        )
        for key in (
            "order_identification_confusion_matrix",
            "value_presence_confusion_matrix",
            "duration_presence_confusion_matrix",
        ):
            result["summary"].pop(key, None)

        html = _render_order_evaluation(result)

        self.assertIn("Order identification matrix", html)
        self.assertIn("Order-value presence matrix", html)
        self.assertIn("Execution-duration presence matrix", html)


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
