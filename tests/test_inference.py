import json
import logging
import unittest
from unittest.mock import Mock, patch

from graphdb_pipeline import classification
from graphdb_pipeline.inference import (
    _AnonymousHubNoticeFilter,
    _ExpectedTiedWeightReportFilter,
)
from graphdb_pipeline.order_schema import native_amount


def _assert_native_amount(test, prediction, expected_native):
    """The scorer reads order_amount x amount_unit (native currency); check that basis next to the legacy INR value."""
    native = native_amount(prediction["order_amount"], prediction["amount_unit"])
    if expected_native is None:
        test.assertIsNone(native)
    else:
        test.assertAlmostEqual(native, expected_native, places=2)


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


class EvidenceBudgetTests(unittest.TestCase):
    def test_evidence_character_budget_spreads_across_passages(self):
        evidence = [
            {"node_id": f"page-{index}", "text": "abcdef"}
            for index in range(3)
        ]

        limited = classification._limit_evidence_chars(evidence, 9)

        self.assertEqual([row["node_id"] for row in limited], ["page-0", "page-1", "page-2"])
        self.assertEqual([row["text"] for row in limited], ["abc", "abc", "abc"])
        self.assertLessEqual(sum(len(row["text"]) for row in limited), 9)
        self.assertEqual(evidence[0]["text"], "abcdef")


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
    @patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", True)
    def test_prompt_teaches_direction_of_work_and_an_unmatched_wording_fallback(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        evidence = [{
            **document, "node_id": "node-1", "label": "Page", "page": 1,
            "text": "The company placed a purchase order on a supplier.",
        }]
        result = {
            "event": "other", "role": "awards_work", "stage": "not_applicable",
            "binding_status": "not_applicable", "stage_conditions": None,
            "order_amount": None, "amount_qualifier": None, "amount_unit": None,
            "currency_code": None, "duration_value": None, "duration_unit": None,
            "currency": None, "unit_price": None, "order_quantity": None,
            "capacity": None, "contract_period": None,
            "decision_note": "The company is buying from a supplier.",
            "evidence": [{
                "field": "event", "source_node_id": "node-1",
                "verbatim_quote": "The company placed a purchase order on a supplier.",
            }],
        }
        payload = {"prompt_eval_count": 1, "eval_count": 1}
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification, "_generate_structured_response",
            return_value=(json.dumps(result), payload, "test-model"),
        ) as generate:
            prediction = classification.classify_order_filing(
                document, evidence, model="test-model", base_url="http://localhost:11434",
            )

        self.assertEqual(prediction["binding_status"], "not_applicable")
        self.assertIsNone(prediction["stage_conditions"])
        prompt = generate.call_args_list[0].args[0]
        self.assertIn("direction of work", prompt)
        self.assertIn("placed purchase orders on Orion Supplies", prompt)
        self.assertIn("awarded an LOA to Kestrel Services", prompt)
        self.assertIn("received a purchase order from Orion Supplies", prompt)
        self.assertIn("Amount citations are optional", prompt)
        self.assertIn("L1/tender is not a confirmed award", prompt)
        self.assertIn("material conditions explicitly stated in the filing", prompt)
        self.assertIn("If a differently worded filing does not match these examples", prompt)
        self.assertIn("if the listed company's role remains unclear", prompt)
        self.assertEqual(len(generate.call_args_list), 1)

    def test_qwen_requests_visible_json_and_reports_failed_generation(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": "Order filing"}]
        model = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
        for content, error in (("", "no answer"), ('{"event":', "invalid JSON")):
            with self.subTest(content=content), \
                 patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), \
                 patch.object(classification.config, "MAX_GENERATION_TOKENS", 2048), \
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
                self.assertEqual(payload["options"]["num_predict"], 2048)

    def test_invalid_first_response_keeps_ollama_usage_telemetry(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{
            **document, "node_id": "node-1", "label": "Page", "page": 1,
            "text": "Order filing",
        }]
        response = Mock(ok=True, **{"json.return_value": {
            "message": {"content": '{"event":'},
            "done_reason": "stop",
            "prompt_eval_count": 900,
            "eval_count": 80,
            "total_duration": 2_000_000_000,
            "load_duration": 100_000_000,
            "prompt_eval_duration": 500_000_000,
            "eval_duration": 1_000_000_000,
        }})
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification.requests, "post", return_value=response
        ):
            with self.assertRaisesRegex(ValueError, "invalid JSON") as error:
                classification.classify_order_filing(
                    document, evidence, model="test-model", base_url="http://localhost:11434",
                )

        [record] = error.exception.model_response_records
        self.assertEqual(record["call_kind"], "initial_extraction")
        self.assertEqual(record["prompt_eval_count"], 900)
        self.assertEqual(record["eval_count"], 80)
        self.assertEqual(record["model_load_seconds"], 0.1)
        self.assertEqual(record["model_prompt_eval_seconds"], 0.5)
        self.assertEqual(record["model_eval_seconds"], 1.0)
        self.assertFalse(record["structured_response_valid"])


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
        with patch.object(classification.config, "RETRIEVAL_NUM_CTX", 8192), patch.object(
            classification.config, "ENSEMBLE_EXTRACTION_PASSES", 2
        ), patch.object(
            classification, "_classify_once", side_effect=[first, RuntimeError("token repeat limit reached")]
        ) as classify, patch.object(
            classification, "_plan_react_search", side_effect=RuntimeError("planner unavailable")
        ):
            prediction = classification.classify_order_filing(document, [{"text": "evidence"}])

        self.assertEqual([call.kwargs["num_ctx"] for call in classify.call_args_list], [8192, 8192])
        self.assertIn("token repeat limit reached", prediction["telemetry"]["verification_error"])
        self.assertEqual(prediction["telemetry"]["attempts"], 3)

    def test_disagreement_triggers_one_scoped_search_and_adjudication(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{
            **document, "filing_id": "one", "node_id": "page-1", "label": "Page",
            "page": 1, "text": "Order amount Rs. 20 lakh; delivery within 18 months.",
        }]

        def candidate(duration, event_valid):
            return {
                "event": "new_order", "raw_event": "new_order", "status": "ok" if event_valid else "needs_review",
                "role": "receives_work", "stage": "contract_signed", "order_amount": 20,
                "amount_qualifier": "exact", "amount_unit": "lakh", "currency_code": "INR",
                "duration_value": duration, "duration_unit": "months", "currency": None,
                "unit_price": None, "order_quantity": None, "capacity": None,
                "contract_period": None, "execution_months": duration,
                "decision_note": "delivery within 18 months",
                "citations": [{"field": "event", "source_node_id": "page-1",
                               "verbatim_quote": "Order", "valid": event_valid}],
                "uncited_claims": [],
                "telemetry": {
                    "model": "test", "latency_seconds": 1.0, "prompt_eval_count": 10,
                    "eval_count": 2, "model_total_seconds": 0.8, "model_load_seconds": 0.1,
                    "model_prompt_eval_seconds": 0.2, "model_eval_seconds": 0.5,
                },
            }

        first, independent, final = candidate(18, False), candidate(None, False), candidate(18, True)
        retrieved = [{
            **document, "filing_id": "one", "node_id": "page-2", "label": "Page",
            "page": 2, "text": "Time period by which the order is to be executed: 18 months.",
        }]
        with patch.object(classification.config, "ENSEMBLE_EXTRACTION_PASSES", 2), patch.object(
            classification, "_classify_once", side_effect=[first, independent, final]
        ) as classify, patch.object(
            classification, "_plan_react_search",
            return_value=(["time period for execution"], ["duration_value"], {
                "latency_seconds": 0.5, "prompt_eval_count": 4, "eval_count": 1,
            }),
        ), patch.object(
            classification.config, "RETRIEVAL_NUM_CTX", 8192
        ):
            prediction = classification.classify_order_filing(
                document, evidence, evidence_retriever=lambda terms: retrieved
            )

        self.assertEqual(len(classify.call_args_list), 3)
        self.assertEqual(classify.call_args_list[-1].args[1][0]["node_id"], "page-2")
        self.assertEqual(prediction["duration_value"], 18)
        self.assertEqual(prediction["status"], "ok")
        self.assertEqual(prediction["telemetry"]["react_searches"], 1)
        self.assertEqual(prediction["telemetry"]["attempts"], 4)
        self.assertEqual(prediction["telemetry"]["prompt_eval_count"], 34)
        self.assertEqual(prediction["telemetry"]["eval_count"], 7)
        self.assertEqual(prediction["telemetry"]["latency_seconds"], 3.5)
        self.assertEqual(prediction["telemetry"]["successful_model_call_count"], 4)
        self.assertAlmostEqual(prediction["telemetry"]["prompt_tokens_per_second"], 34 / 0.6)
        self.assertAlmostEqual(prediction["telemetry"]["generated_tokens_per_second"], 7 / 1.5)
        self.assertEqual(prediction["telemetry"]["react_evidence_nodes"], 1)
        self.assertEqual(prediction["telemetry"]["react_added_nodes"], 1)

    def test_numeric_evidence_matching_uses_decimal_value_not_text_format(self):
        for number, text in (
            (87.1, "INR 87.10 crore"),
            (7.49, "INR 07.49 Crores approx."),
            (30450000, "₹3,04,50,000/- excluding GST"),
            (386.87, "INR 386,87 Crores"),
            (1649997420, "Rs. 1,64,99,97,420/-"),
        ):
            with self.subTest(number=number, text=text):
                self.assertTrue(classification._number_in_evidence(number, [text]))

        self.assertFalse(classification._number_in_evidence(87.1, ["INR 87.11 crore"]))
        self.assertFalse(classification._number_in_evidence(7.49, ["INR 17.49 crore"]))

    def test_amount_quote_recognizes_rupee_symbol_without_regex_pattern_error(self):
        quote = "Order exceeding " + chr(0x20B9) + "1,800 crore"
        self.assertEqual(
            classification._amount_from_quote(quote),
            (1800.0, "crore", "INR", "lower_bound"),
        )

    def test_amount_parser_handles_indian_separators_slash_and_adjacent_currency(self):
        self.assertEqual(
            classification._amount_from_quote("3,26,88,550/-"),
            (32688550.0, "unit", None, "exact"),
        )
        self.assertEqual(
            classification._amount_from_quote("Approximately Rs.44 Crores Plus Tax"),
            (44.0, "crore", "INR", "approximate"),
        )
        self.assertEqual(classification._currency_from_quote("Rs."), "INR")
        self.assertEqual(classification._unit_from_quote("crores"), "crore")

    def test_amount_parser_handles_comma_decimals_and_ocr_letters_before_scale(self):
        self.assertEqual(
            classification._amount_from_quote("INR 386,87 Crores"),
            (386.87, "crore", "INR", "exact"),
        )
        self.assertEqual(
            classification._amount_from_quote("t 300 er Crores"),
            (300.0, "crore", None, "exact"),
        )

    def test_amount_parser_selects_only_the_money_figure_from_a_mixed_quote(self):
        self.assertEqual(
            classification._amount_from_quote(
                "Order for 10 units valued at Rs.44 Crores, delivery in 12 months"
            ),
            (44.0, "crore", "INR", "exact"),
        )

    def test_numeric_extraction_hints_include_amount_and_duration_context(self):
        evidence = [{
            "node_id": "page-1", "page": 1,
            "text": "Order value Rs.44 Crores. Delivery to be completed within 12 months.",
        }]
        hints = classification._numeric_extraction_hints(evidence)
        self.assertIn("Rs.44 Crores", hints)
        self.assertIn("12 months", hints)
        self.assertIn("regex hints", hints)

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
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1,
                     "text": quote + ". Delivery to be completed within 12 months."}]
        response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification.requests, "post", return_value=response
        ) as post:
            prediction = classification.classify_order_filing(
                document, evidence, model="test-model", base_url="http://localhost:11434",
            )

        model_input = post.call_args_list[0].kwargs["json"]["messages"][-1]["content"]
        self.assertIn("Regex-located numeric hints", model_input)
        self.assertIn("Possible time-period passages", model_input)
        self.assertIn("12 months", model_input)
        self.assertEqual(prediction["order_amount"], 1800)
        self.assertEqual(prediction["amount_unit"], "crore")
        self.assertEqual(prediction["currency_code"], "INR")
        self.assertEqual(prediction["amount_qualifier"], "lower_bound")
        self.assertEqual(prediction["value_inr"], 18_000_000_000)
        _assert_native_amount(self, prediction, 18_000_000_000)
        self.assertEqual(prediction["currency_code"], "INR")
        diagnostics = prediction["numeric_diagnostics"]
        self.assertIsNone(diagnostics["model_output"]["order_amount"])
        self.assertEqual(diagnostics["postprocessed"]["order_amount"], 1800)
        self.assertTrue(diagnostics["regex_hints"]["amount"])
        self.assertTrue(diagnostics["attempts"])
        self.assertIn("model_output", diagnostics["attempts"][0])

    def test_separate_currency_and_scale_quotes_complete_amount_for_inr_conversion(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        event_quote = "The company received a work order worth Rs. 44 crores"
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": None, "amount_qualifier": "exact", "amount_unit": None,
            "currency_code": None, "duration_value": None, "duration_unit": None,
            "currency": None, "unit_price": None, "order_quantity": None,
            "capacity": None, "contract_period": None, "decision_note": event_quote,
            "evidence": [
                {"field": "event", "source_node_id": "node-1", "verbatim_quote": event_quote},
                {"field": "order_amount", "source_node_id": "node-1", "verbatim_quote": "44"},
                {"field": "currency_code", "source_node_id": "node-1", "verbatim_quote": "Rs."},
                {"field": "amount_unit", "source_node_id": "node-1", "verbatim_quote": "crores"},
            ],
        }
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": event_quote}]
        response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
        with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
            classification.requests, "post", return_value=response
        ):
            prediction = classification.classify_order_filing(
                document, evidence, model="test-model", base_url="http://localhost:11434",
            )

        self.assertEqual(prediction["order_amount"], 44)
        self.assertEqual(prediction["currency_code"], "INR")
        self.assertEqual(prediction["amount_unit"], "crore")
        self.assertEqual(prediction["value_inr"], 440_000_000)
        _assert_native_amount(self, prediction, 440_000_000)

    def test_multiline_currency_and_amount_are_verified_from_normalized_passage(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        event_quote = "The company has received a work order."
        text = f"{event_quote}\nOrder value Rs.\n1,64,99,97,420/-"
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": 1649997420, "amount_qualifier": "exact",
            "amount_unit": "unit", "currency_code": "INR",
            "duration_value": None, "duration_unit": None, "currency": None,
            "unit_price": None, "order_quantity": None, "capacity": None,
            "contract_period": None, "decision_note": event_quote,
            "evidence": [{
                "field": "event", "source_node_id": "node-1", "verbatim_quote": event_quote,
            }],
        }
        evidence = [{
            **document, "node_id": "node-1", "label": "Page", "page": 1, "text": text,
        }]
        payload = {"prompt_eval_count": 1, "eval_count": 1}
        with patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", False), \
             patch.object(classification.config, "ENSEMBLE_EXTRACTION_PASSES", 1), \
             patch.object(classification, "_generate_structured_response",
                          return_value=(json.dumps(result), payload, "test-model")):
            prediction = classification.classify_order_filing(document, evidence)

        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 1649997420)

    def test_buyer_side_new_order_is_coerced_and_role_precedes_event_in_schema(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        quote = "The company placed a purchase order on a supplier."
        result = {
            "event": "new_order", "role": "awards_work", "stage": "contract_signed",
            "order_amount": None, "amount_qualifier": None, "amount_unit": None,
            "currency_code": None, "duration_value": None, "duration_unit": None,
            "currency": None, "unit_price": None, "order_quantity": None,
            "capacity": None, "contract_period": None, "decision_note": quote,
            "evidence": [{
                "field": "event", "source_node_id": "node-1", "verbatim_quote": quote,
            }],
        }
        evidence = [{
            **document, "node_id": "node-1", "label": "Page", "page": 1, "text": quote,
        }]
        payload = {"prompt_eval_count": 1, "eval_count": 1}
        with patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", False), \
             patch.object(classification, "_generate_structured_response",
                          return_value=(json.dumps(result), payload, "test-model")) as generate:
            prediction = classification._classify_once(document, evidence)

        schema = generate.call_args.args[2]
        self.assertLess(list(schema["properties"]).index("role"), list(schema["properties"]).index("event"))
        self.assertLess(schema["required"].index("stage"), schema["required"].index("event"))
        self.assertEqual(prediction["event"], "other")
        self.assertEqual(prediction["stage"], "not_applicable")

    def test_expanded_rupee_amount_discards_unsubstantiated_scale(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        quote = "Rs. 16,290,315,000"
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": 16290315000, "amount_qualifier": "exact",
            "amount_unit": "lakh", "currency_code": "INR",
            "duration_value": None, "duration_unit": None, "currency": None,
            "unit_price": None, "order_quantity": None, "capacity": None,
            "contract_period": None, "decision_note": "Received a work order.",
            "evidence": [{
                "field": "order_amount", "source_node_id": "node-1", "verbatim_quote": quote,
            }],
        }
        evidence = [{
            **document, "node_id": "node-1", "label": "Page", "page": 1,
            "text": "Received a work order valued at " + quote,
        }]
        payload = {"prompt_eval_count": 1, "eval_count": 1}
        with patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", False), \
             patch.object(classification, "_generate_structured_response",
                          return_value=(json.dumps(result), payload, "test-model")):
            prediction = classification._classify_once(document, evidence)

        self.assertEqual(prediction["amount_unit"], "unit")
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["value_inr"], 16290315000)
        _assert_native_amount(self, prediction, 16290315000)

    @patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", True)
    def test_event_citation_recovery_requires_label_specific_source_text(self):
        cases = (
            ("HPL", "new_order", "receives_work", "HPL Electric & Power Limited has received Work Order", True),
            ("GULPOLY", "new_order", "receives_work", "the Company has been allocated additional quantity for ethanol supply", True),
            ("NBCC", "other", "neither", "NBCC (India) Limited has successfully sold 111 residential units", True),
            ("NMDC", "other", "neither", "appointment of Shri Vivek as Director (Commercial) on the Board of the Company", True),
            ("JASH", "results_or_order_book", "neither", "The total consolidated order book position of the company", True),
            ("JASH", "other", "neither", "The total consolidated order book position of the company", False),
            ("HPL", "new_order", "receives_work", "HPL said Orion has received a work order", False),
        )
        for symbol, event, role, text, supported in cases:
            with self.subTest(symbol=symbol, event=event, text=text):
                document = {"symbol": symbol, "seq_id": "1", "filing_id": "one", "split": "test"}
                note = text if symbol in {"HPL", "JASH"} else "The filing reports a company update."
                result = {
                    "event": event, "role": role,
                    "stage": "contract_signed" if event == "new_order" else "not_applicable",
                    "order_amount": None, "amount_qualifier": None, "amount_unit": None,
                    "currency_code": None, "duration_value": None, "duration_unit": None,
                    "currency": None, "unit_price": None, "order_quantity": None,
                    "capacity": None, "contract_period": None, "decision_note": note,
                    "evidence": [{"field": "decision_note", "source_node_id": "page-1", "verbatim_quote": note}],
                }
                evidence = [{**document, "node_id": "page-1", "label": "Page", "page": 1, "text": text}]
                response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
                with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
                    classification.requests, "post", return_value=response
                ):
                    prediction = classification._classify_once(document, evidence, "test-model", "http://localhost:11434")
                    if supported:
                        with patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", False):
                            baseline = classification._classify_once(document, evidence, "test-model", "http://localhost:11434")
                        self.assertEqual(baseline["status"], "needs_review")
                        self.assertEqual(len(baseline["citations"]), 1)
                        self.assertNotIn("binding_status", baseline)
                self.assertEqual(prediction["event"], event)
                self.assertEqual(prediction["status"], "ok" if supported else "needs_review")
                self.assertEqual(prediction["citations"][0]["field"], "decision_note")
                if supported:
                    recovered = prediction["citations"][1]
                    self.assertEqual((recovered["field"], recovered["source_node_id"]), ("event", "page-1"))
                    self.assertIn(recovered["verbatim_quote"], text)
                else:
                    self.assertEqual(len(prediction["citations"]), 1)

    def test_grounding_rejects_capacity_and_recovers_conflicting_or_missing_fields(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        for quote, amount, field, expected_inr, expected_months in (
            ("Order to develop a 300 MW battery system", 300, "capacity", None, None),
            ("Order Classification: Significant; Value in ₹ Cr 1,000 to 2,500", 1000, "order_amount", None, None),
            ("The combined EPC value stands at approximately Rs. 1,369/- crore", 1369, "order_amount", 13_690_000_000, None),
            ("Order awarded for ₹ 2,360,00,00,000/-", 2_360_000_000, "order_amount", 23_600_000_000, None),
            ("The company received an order for INR 87.10 crore", 87.1, "event", 871_000_000, None),
            ("The company received an order for INR 87.10 crore", 88, "event", None, None),
            ("18 Months from Letter of Intent", None, "duration", None, 18),
            ("Maintenance for 18 months", None, "duration", None, None),
        ):
            with self.subTest(quote=quote):
                result = {
                    "event": "new_order", "role": "receives_work", "stage": "contract_signed",
                    "order_amount": amount, "amount_qualifier": None,
                    "amount_unit": ("crore" if field == "event" else "unit") if amount is not None else None,
                    "currency_code": "INR" if amount is not None else None,
                    "duration_value": None, "duration_unit": None,
                    "currency": None, "unit_price": None, "order_quantity": None,
                    "capacity": None, "contract_period": None, "decision_note": "Order received",
                    "evidence": [{"field": key, "source_node_id": "node-1", "verbatim_quote": quote}
                                 for key in dict.fromkeys(("event", field))],
                }
                text = f"Filed on 12 December. {quote}" if field == "event" else quote
                evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": text}]
                response = Mock(ok=True, **{"json.return_value": {"message": {"content": json.dumps(result)}}})
                with patch.object(classification.config, "INFERENCE_BACKEND", "ollama"), patch.object(
                    classification.requests, "post", return_value=response
                ):
                    prediction = classification._classify_once(document, evidence, "test-model", "http://localhost:11434")
                self.assertEqual(prediction["value_inr"], expected_inr)
                if expected_inr is not None:
                    _assert_native_amount(self, prediction, expected_inr)
                self.assertEqual(prediction["execution_months"], expected_months)

    def test_unverified_amount_triggers_one_targeted_retry_even_with_valid_event(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1"}
        evidence = [{"node_id": "node-1", "text": "Order to develop 300 MW"}]
        first = {
            "event": "new_order", "status": "ok", "order_amount": 300,
            "amount_check": "unverified_monetary_amount", "telemetry": {},
            "citations": [{"field": "event", "valid": True}],
        }
        final = {**first, "order_amount": None, "amount_check": None}
        retriever = Mock(return_value=evidence)
        with patch.object(classification.config, "ENSEMBLE_EXTRACTION_PASSES", 1), patch.object(
            classification, "_classify_once", side_effect=[first, final]
        ) as classify, patch.object(classification, "_plan_react_search", return_value=([], [], {})):
            prediction = classification.classify_order_filing(document, evidence, evidence_retriever=retriever)
        retriever.assert_called_once_with(["order value", "contract value", "consideration"])
        self.assertEqual(classify.call_count, 1)
        self.assertEqual(prediction["order_amount"], 300)
        self.assertEqual(prediction["telemetry"]["react_error"], "Targeted evidence search returned no new passages")

    def test_multiple_hints_do_not_override_already_verified_numeric_fields(self):
        candidate = {
            "event": "new_order", "order_amount": 44, "duration_value": 12,
            "amount_check": "found", "duration_check": "found",
            "numeric_diagnostics": {"regex_hints": {
                "amount": ["Rs. 44 crore", "aggregate Rs. 52 crore"],
                "duration": ["delivery in 12 months", "contract term 36 months"],
            }},
        }
        self.assertEqual(
            classification._unresolved_numeric_fields(candidate),
            [],
        )

    def test_missing_amount_and_duration_with_regex_hints_trigger_targeted_search(self):
        document = {"symbol": "EXAMPLE", "seq_id": "2"}
        evidence = [{"node_id": "node-1", "text": "The work order is to be completed within 12 months."}]
        first = {
            "event": "new_order", "status": "ok", "order_amount": None,
            "duration_value": None, "duration_check": None, "amount_check": None,
            "numeric_diagnostics": {"regex_hints": {"amount": ["Rs. 44 crore"], "duration": ["12 months"]}},
            "telemetry": {}, "citations": [{"field": "event", "valid": True}],
        }
        final = {
            **first, "duration_value": 12, "duration_unit": "months",
            "execution_months": 12, "duration_check": "found",
        }
        additional_evidence = [{
            "node_id": "node-2", "text": "The execution period for this work order is 12 months.",
        }]
        retriever = Mock(return_value=additional_evidence)
        with patch.object(classification.config, "ENSEMBLE_EXTRACTION_PASSES", 1), patch.object(
            classification, "_classify_once", side_effect=[first, final]
        ) as classify, patch.object(classification, "_plan_react_search", return_value=([], [], {})):
            prediction = classification.classify_order_filing(document, evidence, evidence_retriever=retriever)

        retriever.assert_called_once_with([
            "order value", "contract value", "consideration",
            "time period", "delivery period", "execution period",
        ])
        self.assertEqual(classify.call_args_list[-1].kwargs["prompt_mode"], "adjudicate")
        self.assertEqual(prediction["execution_months"], 12)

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
            classification.config, "ENSEMBLE_EXTRACTION_PASSES", 2
        ), patch.object(classification.requests, "post", return_value=response):
            prediction = classification.classify_order_filing(
                document, evidence, model="gemma4-e4b-draft", base_url="http://localhost:11434",
            )
        self.assertEqual(prediction["status"], "ok")
        self.assertEqual(prediction["order_amount"], 30_450_000)
        self.assertEqual(prediction["value_inr"], 30_450_000)
        _assert_native_amount(self, prediction, 30_450_000)
        self.assertEqual(prediction["execution_months"], 6)
        self.assertTrue(all(citation["valid"] for citation in prediction["citations"]))
        self.assertEqual(prediction["telemetry"]["model_response_count"], 2)
        self.assertEqual(prediction["telemetry"]["successful_model_call_count"], 2)
        self.assertEqual(
            [call["call_kind"] for call in prediction["telemetry"]["model_response_records"]],
            ["initial_extraction", "independent_verification"],
        )
        self.assertIsNone(prediction["telemetry"]["model_load_seconds"])

    def test_reported_value_keeps_its_qualifier_without_inventing_a_range_amount(self):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        for event, event_cited, quote, amount, qualifier, expected in (
            ("new_order", True, "Estimated Contract Value - Rs. 240 crore", 240, "approximate", 2_400_000_000),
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
                 patch.object(classification, "_plan_react_search", return_value=(
                     ["time period", "order value"], ["event"], {},
                 )), \
                 patch.object(classification.requests, "post", return_value=response):
                prediction = classification.classify_order_filing(
                    document, evidence, model="test-model", base_url="http://localhost:11434",
                )
            self.assertEqual(prediction["event"], event)
            self.assertEqual(prediction["status"], "ok" if event_cited else "needs_review")
            self.assertEqual(prediction["order_amount"], 240 if expected is not None else None)
            expected_qualifier = {"not_asserted": "other", None: "exact"}.get(qualifier, qualifier)
            self.assertEqual(prediction["amount_qualifier"], expected_qualifier)
            self.assertEqual(prediction["value_inr"], expected)
            _assert_native_amount(self, prediction, expected)

    def _classify_amount_case(self, *, text, event_quote, order_amount, unit, currency,
                              qualifier="approximate", citations=()):
        document = {"symbol": "EXAMPLE", "seq_id": "1", "filing_id": "one", "split": "test"}
        result = {
            "event": "new_order", "role": "receives_work", "stage": "contract_signed",
            "order_amount": order_amount, "amount_qualifier": qualifier,
            "amount_unit": unit, "currency_code": currency,
            "duration_value": None, "duration_unit": None, "currency": None,
            "unit_price": None, "order_quantity": None, "capacity": None,
            "contract_period": None, "decision_note": event_quote,
            "evidence": [{
                "field": "event", "source_node_id": "node-1", "verbatim_quote": event_quote,
            }, *[{
                "field": "order_amount", "source_node_id": "node-1", "verbatim_quote": quote,
            } for quote in citations]],
        }
        evidence = [{**document, "node_id": "node-1", "label": "Page", "page": 1, "text": text}]
        payload = {"prompt_eval_count": 1, "eval_count": 1}
        with patch.object(classification.config, "EXPERIMENTAL_AWARD_EXTRACTION", False), \
             patch.object(classification.config, "ENSEMBLE_EXTRACTION_PASSES", 1), \
             patch.object(classification, "_generate_structured_response",
                          return_value=(json.dumps(result), payload, "test-model")):
            return classification.classify_order_filing(document, evidence)

    def test_powermech_multi_amount_quote_verifies_approximate_crore_value(self):
        event_quote = "The company has received an order from a customer."
        citation = "Aggregating to USD 52,119,109 equivalent to ~ INR 492 Crores* (excluding taxes)"
        prediction = self._classify_amount_case(
            text=f"{event_quote}\n{citation}", event_quote=event_quote, order_amount=492,
            unit="crore", currency="INR", citations=[citation],
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 492)
        self.assertEqual(prediction["amount_unit"], "crore")
        self.assertEqual(prediction["currency_code"], "INR")

    def test_atlantaele_multi_amount_evidence_verifies_decimal_crore_value(self):
        event_quote = "ATLANTAELE has secured an order worth approximately X285 crore from PSTCL."
        text = (f"{event_quote} The aggregate order value is approximately X285.15 crore, "
                "including applicable taxes. Rs 285 cr order")
        prediction = self._classify_amount_case(
            text=text, event_quote=event_quote, order_amount=285.15, unit="crore", currency="INR",
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 285.15)
        self.assertEqual(prediction["amount_unit"], "crore")

    def test_newgen_repeated_gbp_amount_with_words_verifies_unit_amount(self):
        event_quote = "NEWGEN has been awarded a contract by a customer."
        amount_text = ("GBP £1,125,608 (One million, One Hundred and twenty-five thousand, "
                       "Six hundred eight pounds)")
        text = f"{event_quote} {amount_text}. Payment terms follow. {amount_text}."
        prediction = self._classify_amount_case(
            text=text, event_quote=event_quote, order_amount=1125608, unit="unit", currency="GBP",
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 1125608)
        self.assertEqual(prediction["currency_code"], "GBP")

    def test_knrcon_table_header_scale_applies_to_undecorated_decimal_amount(self):
        event_quote = "KNRCON has been declared the lowest bidder for a four lane road project."
        text = (f"{event_quote} Construction Cost/Bid Price period & (Rs. In Crores) "
                "Operation period 1. Construction of Four Lane road 2,163.07 Annuity "
                "period of 1095 days")
        prediction = self._classify_amount_case(
            text=text, event_quote=event_quote, order_amount=2163.07, unit="crore", currency="INR",
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 2163.07)
        self.assertEqual(prediction["amount_unit"], "crore")
        self.assertEqual(prediction["currency_code"], "INR")

    def test_bajel_plus_before_scale_is_read_as_crore(self):
        event_quote = "The company has received an ultra-mega order."
        citation = "The combined order value falls under the ultra-mega category (₹400+ Crores)"
        prediction = self._classify_amount_case(
            text=f"{event_quote} {citation}", event_quote=event_quote, order_amount=400,
            unit="crore", currency="INR", qualifier="lower_bound", citations=[citation],
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 400)
        self.assertEqual(prediction["amount_unit"], "crore")

    def test_vasconeq_rupee_words_scale_crore_from_amount_in_words(self):
        event_quote = "The company has received a work order from a state utility."
        citation = ("Rs. 660.79/- (Rupees Six Hundred & Sixty Crore and Seventy-Nine Lakhs only)")
        prediction = self._classify_amount_case(
            text=f"{event_quote} {citation}", event_quote=event_quote, order_amount=660.79,
            unit="unit", currency="INR", citations=[citation],
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 660.79)
        self.assertEqual(prediction["amount_unit"], "crore")

    def test_words_scale_is_not_applied_to_large_rupee_figures(self):
        event_quote = "The company has received an order from a customer."
        citation = "Rs. 5,00,00,000/- (Rupees Five Crore only)"
        prediction = self._classify_amount_case(
            text=f"{event_quote} {citation}", event_quote=event_quote, order_amount=50000000,
            unit="unit", currency="INR", citations=[citation],
        )
        self.assertEqual(prediction["order_amount"], 50000000)
        self.assertEqual(prediction["amount_unit"], "unit")

    def test_words_scale_does_not_multiply_already_expanded_thousands(self):
        event_quote = "The company has received an order from a customer."
        citation = "Rs. 50,000/- (Rupees Fifty Thousand only)"
        prediction = self._classify_amount_case(
            text=f"{event_quote} {citation}", event_quote=event_quote, order_amount=50000,
            unit="unit", currency="INR", citations=[citation],
        )
        self.assertEqual(prediction["amount_check"], "found")
        self.assertEqual(prediction["order_amount"], 50000)
        self.assertEqual(prediction["amount_unit"], "unit")


if __name__ == "__main__":
    unittest.main()
