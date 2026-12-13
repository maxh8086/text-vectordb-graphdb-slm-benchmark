import json
import logging
import unittest
from unittest.mock import Mock, patch

from graphdb_pipeline import classification
from graphdb_pipeline.inference import (
    _AnonymousHubNoticeFilter,
    _ExpectedTiedWeightReportFilter,
)


class InferenceLogFilterTests(unittest.TestCase):
    def test_suppresses_only_optional_unauthenticated_hub_notice(self):
        log_filter = _AnonymousHubNoticeFilter()
        self.assertFalse(log_filter.filter(logging.LogRecord(
            "huggingface_hub.utils._http", logging.WARNING, "", 1,
            "Warning: You are sending unauthenticated requests to the HF Hub.", (), None,
        )))
        self.assertTrue(log_filter.filter(logging.LogRecord(
            "huggingface_hub.utils._http", logging.WARNING, "", 1,
            "A different download warning", (), None,
        )))

    def test_suppresses_only_single_missing_tied_lm_head_report(self):
        log_filter = _ExpectedTiedWeightReportFilter()
        self.assertFalse(log_filter.filter(logging.LogRecord(
            "transformers.modeling_utils", logging.WARNING, "", 1,
            "Qwen2ForCausalLM LOAD REPORT\nKey | Status\nlm_head.weight | MISSING |", (), None,
        )))
        self.assertTrue(log_filter.filter(logging.LogRecord(
            "transformers.modeling_utils", logging.WARNING, "", 1,
            "Qwen2ForCausalLM LOAD REPORT\nKey | Status\nmodel.layers.0.weight | MISSING |", (), None,
        )))


class LlamaCppClassificationTests(unittest.TestCase):
    def test_preserves_llama_cpp_stop_reason_and_token_counts_on_truncated_json(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": "Order filing"}]
        with patch.object(classification.config, "INFERENCE_BACKEND", "llama.cpp"), \
             patch.object(classification.requests, "post") as post:
            post.return_value.json.return_value = {
                "choices": [{"finish_reason": "length", "message": {"content": '{"event":'}}],
                "usage": {"prompt_tokens": 4000, "completion_tokens": 1200},
            }
            with self.assertRaisesRegex(ValueError, "invalid JSON.*done_reason=length.*generated_tokens=1200"):
                classification._classify_once(document, evidence, "lfm3-omni", "http://localhost:8080")
        self.assertEqual(post.call_args.args[0], "http://localhost:8080/v1/chat/completions")
        self.assertIn("order_amount", post.call_args.kwargs["json"]["response_format"]["schema"]["properties"])


class OllamaClassificationTests(unittest.TestCase):
    def test_qwen_requests_visible_json_and_reports_failed_generation(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": "Order filing"}]
        model = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
        for content, error in (("", "no answer"), ('{"event":', "invalid JSON")):
            with self.subTest(content=content), \
                 patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), \
                 patch.object(classification.requests, "post") as post:
                post.return_value = Mock(ok=True, **{"json.return_value": {
                    "message": {"content": content}, "done_reason": "length",
                    "prompt_eval_count": 4000, "eval_count": 1200,
                }})
                with self.assertRaisesRegex(ValueError, f"{error}.*done_reason=length.*generated_tokens=1200"):
                    classification._classify_once(document, evidence, model=model, base_url="http://localhost:11434")
                payload = post.call_args.kwargs["json"]
                self.assertIs(payload["think"], False)
                self.assertEqual(payload["format"]["type"], "object")


    def test_runtime_error_during_quote_retry_keeps_first_attempt(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        first = {
            "citations": [{
                "field": "event", "valid": False, "source_node_id": "node-1",
                "verbatim_quote": "bad quote",
            }], "uncited_claims": [],
            "telemetry": {
                "latency_seconds": 1.0, "prompt_eval_count": 10, "eval_count": 10,
                "model_total_seconds": 1.0, "model_load_seconds": 0.0,
                "model_prompt_eval_seconds": 0.0, "model_eval_seconds": 1.0,
            },
        }
        with patch.object(classification, "_classify_once", side_effect=[first, RuntimeError("token repeat limit reached")]):
            prediction = classification.classify_order_filing(document, [{"text": "evidence"}])

        self.assertIn("token repeat limit reached", prediction["telemetry"]["retry_error"])
        self.assertEqual(prediction["telemetry"]["attempts"], 2)

    def test_amount_quote_recognizes_rupee_symbol_without_regex_pattern_error(self):
        quote = "Order exceeding " + chr(0x20B9) + "1,800 crore"
        self.assertEqual(
            classification._amount_from_quote(quote),
            (1800.0, "crore", "INR", "lower_bound"),
        )

    def test_order_amount_is_recovered_from_its_valid_verbatim_quote(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        quote = "Estimated order value exceeding Rs. 1,800 crore"
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": None, "amount_qualifier": None, "amount_unit": None,
            "currency_code": None, "duration_value": None, "duration_unit": None,
            "currency": None, "unit_price": None, "order_quantity": None,
            "capacity": None, "contract_period": None, "decision_note": quote,
            "evidence": [
                {"field": "event", "source_node_id": "node-1", "verbatim_quote": quote},
                {"field": "amount_qualifier", "source_node_id": "node-1", "verbatim_quote": quote},
            ],
        }
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": quote}]
        response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification.requests, "post", return_value=response
        ):
            prediction = classification.classify_order_filing(
                document, evidence, model="test-model", base_url="http://localhost:11434",
            )

        self.assertEqual(prediction["order_amount"], 1800)
        self.assertEqual(prediction["amount_unit"], "crore")
        self.assertEqual(prediction["currency_code"], "INR")
        self.assertEqual(prediction["amount_qualifier"], "lower_bound")
        self.assertEqual(prediction["value_inr"], 18_000_000_000)

    def test_gemma_accepts_metadata_and_note_citations_and_normalizes_units(self):
        document = {"symbol": "GLOBAL", "seq_id": "106787446", "filing_id": "one", "split": "test"}
        amount_quote = "\u20b93,04,50,000/- excluding GST"
        text = f"Order awarded for {amount_quote}, to be completed in 6 Months. Scope includes civil works."
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": None, "amount_qualifier": None, "amount_unit": " Unit ",
            "currency_code": "inr", "duration_value": 6, "duration_unit": "Months",
            "currency": None, "unit_price": None, "order_quantity": None,
            "capacity": None, "contract_period": None, "decision_note": "Scope includes civil works.",
            "evidence": [
                {"field": field, "source_node_id": "node-1", "verbatim_quote": quote}
                for field, quote in (("event", "Order awarded"), ("amount_unit", amount_quote),
                                     ("decision_note", "Scope includes civil works."))
            ],
        }
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": text}]
        response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification.requests, "post", return_value=response
        ):
            prediction = classification.classify_order_filing(
                document, evidence, model="gemma4-e4b-draft", base_url="http://localhost:11434",
            )
        self.assertEqual(prediction["status"], "ok")
        self.assertEqual(prediction["order_amount"], 30_450_000)
        self.assertEqual(prediction["value_inr"], 30_450_000)
        self.assertEqual(prediction["execution_months"], 6)
        self.assertTrue(all(citation["valid"] for citation in prediction["citations"]))

    def test_reported_value_keeps_its_qualifier_without_inventing_a_range_amount(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        for event, event_cited, quote, amount, qualifier, expected in (
            ("new_order", True, "Order exceeding Rs. 240 crore", 240, "lower_bound", 2_400_000_000),
            ("new_order", True, "Order of roughly Rs. 240 crore", 240, "approximate", 2_400_000_000),
            ("other", True, "Earlier order worth Rs. 200 to 240 crore", None, "range", None),
            ("new_order", True, "Estimated value exceeding Rs. 240 crore", None, "lower_bound", 2_400_000_000),
            ("other", True, "Earlier order capped at Rs. 240 crore", 240, "upper_bound", 2_400_000_000),
            ("results_or_order_book", True, "Named order worth Rs. 240 crore", None, "exact", 2_400_000_000),
            ("new_order", False, "Order worth around Rs. 240 crore", None, "approximate", 2_400_000_000),
            ("other", True, "Earlier order stated at Rs. 240 crore", 240, "not_asserted", 2_400_000_000),
            ("other", True, "Earlier order worth Rs. 240 crore", None, None, 2_400_000_000),
        ):
            result = {
                "event": event, "role": "receives_work",
                "stage": "contract_signed" if event == "new_order" else "not_applicable",
                "order_amount": amount, "amount_qualifier": qualifier, "amount_unit": "crore",
                "currency_code": "INR", "duration_value": None, "duration_unit": None,
                "currency": None, "unit_price": None, "order_quantity": None,
                "capacity": None, "contract_period": None, "decision_note": quote,
                "evidence": [
                    {"field": "event", "source_node_id": "node-1", "verbatim_quote": quote},
                    {"field": "amount_qualifier", "source_node_id": "node-1", "verbatim_quote": quote},
                ],

            }
            if not event_cited:
                result["evidence"].pop(0)
            if qualifier is None:
                del result["amount_qualifier"]
            evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": quote}]
            response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
            with self.subTest(event=event, event_cited=event_cited, qualifier=qualifier), \
                 patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), \
                 patch.object(classification.requests, "post", return_value=response):
                prediction = classification.classify_order_filing(
                    document, evidence, model="test-model", base_url="http://localhost:11434",
                )
            self.assertEqual(prediction["event"], event if event_cited else None)
            self.assertEqual(prediction["order_amount"], 240 if expected is not None else None)
            expected_qualifier = {"not_asserted": "other", None: "exact"}.get(qualifier, qualifier)
            self.assertEqual(prediction["amount_qualifier"], expected_qualifier)
            self.assertEqual(prediction["value_inr"], expected)


if __name__ == "__main__":
    unittest.main()
