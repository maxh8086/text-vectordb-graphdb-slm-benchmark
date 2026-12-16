import tempfile
import unittest
from pathlib import Path

from graphdb_pipeline.reporting import _prediction_html, write_benchmark_html_report


class BenchmarkHtmlReportTests(unittest.TestCase):
    def test_writes_standalone_quality_first_report_with_safe_filenames_and_escaped_content(self):
        report = {
            "run_id": "run-123",
            "saved_at_utc": "2026-12-13T20:28:31+00:00",
            "environment": {
                "platform": "Windows",
                "python_version": "3.13",
                "processor": "Test CPU",
                "logical_cpu_count": 8,
                "git_revision": "abc123",
                "ollama_cli_version": "ollama version 1.0",
            },
            "configuration": {
                "inference_backend": "ollama",
                "model": "test-model",
                "embedding_backend": "transformers",
                "embedding_model": "test-embedder",
                "context_tokens": 8192,
                "batch_size": 1,
                "max_filings": 2,
            },
            "gold_key_available": True,
            "field_evaluation": {
                "Text (plain)": {
                    "currency": {"accuracy_pct": 100.0, "correct": 1, "labelled": 1},
                },
            },
            "methods": {
                "plain_text": {
                    "runtime": {"processing_seconds": 4.0, "resources": {"sample_count": 2}},
                    "evaluation": {
                        "summary": {
                            "row_accuracy_pct": 100.0,
                            "event_f1_pct": 100.0,
                            "mean_latency_seconds": 1.0,
                            "total_prompt_tokens": 500,
                        },
                        "rows": [{
                            "gold_event": "new_order",
                            "predicted_event": "new_order",
                            "status": "ok",
                            "use_case_scored": False,
                            "gold_contract_value": 2_000_000,
                            "gold_currency": "USD",
                            "predicted_contract_value": 2_000_000,
                            "predicted_currency": "USD",
                            "predicted_value_inr": 180_000_000,
                            "gold_execution_months": 3,
                            "predicted_execution_months": 3,
                        }],
                    },
                    "predictions": [{
                        "symbol": "<script>alert(1)</script>",
                        "seq_id": "1",
                        "status": "ok",
                        "event": "new_order",
                        "role": "receives_work",
                        "stage": "contract_signed",
                        "order_amount": 2,
                        "amount_qualifier": "approximate",
                        "amount_unit": "million",
                        "currency_code": "USD",
                        "contract_value": 2_000_000,
                        "value_inr": 180_000_000,
                        "fx_rate": 90.0,
                        "fx_date": "2026-12-01",
                        "fx_status": "ok",
                        "duration_value": 90,
                        "duration_unit": "days",
                        "numeric_diagnostics": {
                            "regex_hints": {"amount": ["USD 2 million"], "duration": ["delivery in 90 days"]},
                            "model_output": {"order_amount": None},
                            "postprocessed": {"order_amount": 2},
                            "attempts": [{
                                "call_kind": "initial_extraction",
                                "model_output": {"order_amount": None, "duration_value": 90, "duration_unit": "days"},
                                "postprocessed": {"order_amount": 2, "amount_unit": "million", "currency_code": "USD", "execution_months": 3},
                            }],
                        },
                        "citations": [{
                            "field": "order_amount",
                            "source_node_id": "page-1",
                            "page": 1,
                            "valid": True,
                            "verbatim_quote": "USD 2 million",
                        }],
                        "telemetry": {
                            "model_response_records": [{
                                "call_kind": "initial_extraction",
                                "done_reason": "stop",
                                "latency_seconds": 1,
                                "prompt_eval_count": 400,
                                "eval_count": 20,
                                "model_load_seconds": 0.1,
                                "model_prompt_eval_seconds": 0.2,
                                "model_eval_seconds": 0.3,
                                "structured_response_valid": True,
                            }],
                        },
                    }],
                },
                "vector": {"evaluation": {"summary": {}}, "predictions": []},
                "graph": {"evaluation": {"summary": {}}, "predictions": []},
            },
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = write_benchmark_html_report(
                Path(temporary_directory), report, notebook_version="v5-local",
            )
            content = path.read_text(encoding="utf-8")

        self.assertIn("Text_Vector_Graph_Comparison_v5-local_20261213_202831_run-123.html", path.name)
        self.assertIn("Text, Vector and Graph Comparison", content)
        self.assertIn("response quality and source evidence are primary", content)
        self.assertIn("Retrieval Recall@k", content)
        self.assertIn("Retrieval Precision@k", content)
        self.assertIn("Retrieval MRR", content)
        self.assertIn("Answer correctness (task row accuracy)", content)
        self.assertIn("Groundedness proxy (exact quote/source match)", content)
        self.assertIn("Citation correctness (exact quote/source match)", content)
        self.assertIn("not measured without gold relevant-passage annotations", content)
        self.assertIn("Order identification matrix", content)
        self.assertIn("Order-value presence matrix", content)
        self.assertIn("Execution-duration presence matrix", content)
        self.assertIn("Gold \\ Predicted", content)
        self.assertIn("initial_extraction", content)
        self.assertIn("USD 2 million", content)
        self.assertIn("Numeric extraction diagnostics", content)
        self.assertIn("Raw model", content)
        self.assertIn("delivery in 90 days", content)
        self.assertIn("Extraction attempts", content)
        self.assertIn("initial_extraction", content)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", content)
        self.assertNotIn("<script>alert(1)</script>", content)
        self.assertNotIn("https://", content)
        self.assertIn("2,000,000 USD", content)
        self.assertIn("fx_estimated: true", content)
        self.assertNotIn("value_inr", content)


class PredictionAmountDisplayTests(unittest.TestCase):
    def _prediction(self, **overrides):
        prediction = {
            "symbol": "AAA", "seq_id": "1", "status": "ok", "event": "new_order",
            "role": "receives_work", "stage": "contract_signed", "execution_months": 3,
            "telemetry": {}, "citations": [], "decision_note": "",
        }
        prediction.update(overrides)
        return prediction

    def test_usd_contract_shows_native_amount_and_fx_fields_flagged_as_estimate(self):
        html = _prediction_html(self._prediction(
            order_amount=2, amount_unit="million", currency_code="USD", contract_value=2_000_000,
            value_inr=180_000_000, fx_rate=90.0, fx_date="2026-12-01", fx_status="ok",
        ))

        self.assertIn("2,000,000 USD", html)
        self.assertIn("180,000,000 INR", html)
        self.assertIn("fx_rate 90.0", html)
        self.assertIn("fx_date 2026-12-01", html)
        self.assertIn("fx_status ok", html)
        self.assertIn("fx_estimated: true", html)

    def test_inr_contract_is_not_flagged_as_fx_estimate(self):
        html = _prediction_html(self._prediction(
            order_amount=5, amount_unit="crore", currency_code="INR", contract_value=50_000_000,
            value_inr=50_000_000, fx_rate=1.0, fx_date="2026-12-01", fx_status="ok",
        ))

        self.assertIn("50,000,000 INR", html)
        self.assertIn("fx_estimated: false", html)

    def test_missing_amount_shows_not_stated_without_estimate(self):
        html = _prediction_html(self._prediction(
            order_amount=None, amount_unit=None, currency_code=None, contract_value=None,
            value_inr=None, fx_rate=None, fx_date=None, fx_status="no_amount",
        ))

        self.assertIn("not stated", html)
        self.assertIn("fx_estimated: false", html)

    def test_rejects_missing_or_invalid_timestamp_and_unsafe_version(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(ValueError, "saved_at_utc"):
                write_benchmark_html_report(
                    Path(temporary_directory), {"run_id": "run-1"}, "v5-local",
                )
            with self.assertRaisesRegex(ValueError, "notebook_version"):
                write_benchmark_html_report(
                    Path(temporary_directory),
                    {"run_id": "run-1", "saved_at_utc": "2026-12-13T20:00:00+00:00"},
                    "../v5",
                )


if __name__ == "__main__":
    unittest.main()
