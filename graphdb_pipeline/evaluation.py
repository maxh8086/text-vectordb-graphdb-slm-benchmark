"""Gold-key loading, scoring and extra-field scoring."""

from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
import csv
import math

from graphdb_pipeline.order_schema import (
    ORDER_BINDING_STATUSES,
    ORDER_EVENTS,
    ORDER_ROLES,
    ORDER_STAGES,
    native_amount,
    normalize_contract_period,
)


EXPECTED_SCORED_ROWS_BY_SPLIT = {"d": 49, "e": 50, "f": 50}

USE_CASE_GOLD_COLUMNS = {
    "use_case_role", "use_case_stage", "use_case_binding_status", "use_case_conditions",
    "source_amount", "source_currency", "source_scale", "source_qualifier",
}


def _split_code(value: str) -> str:
    """Normalize a split name to d, e, or f for benchmark count checks."""
    normalized = str(value).strip().casefold()
    code = normalized[-1:] if normalized else ""
    if code not in EXPECTED_SCORED_ROWS_BY_SPLIT:
        raise ValueError(f"Expected a d/e/f evaluation split label, received {value!r}")
    return code



def _optional_number(value, field: str, seq_id: str) -> int | float | None:
    """Parse a gold numeric field, using integers for whole values and floats for decimals."""
    if value is None or str(value).strip().casefold() in {"", "none", "null", "na", "n/a"}:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field} for {seq_id}: {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"Non-finite {field} for {seq_id}: {value!r}")
    return int(number) if number.is_integer() else number


def _build_confusion_matrix(
    rows: list[dict[str, Any]],
    gold_labels: list[str],
    predicted_labels: list[str],
    gold_key: str,
    predicted_key: str,
) -> dict[str, Any]:
    matrix = {
        gold_label: {predicted_label: 0 for predicted_label in predicted_labels}
        for gold_label in gold_labels
    }
    for row in rows:
        gold_label = row[gold_key]
        predicted_label = row[predicted_key]
        if gold_label not in matrix:
            raise ValueError(f"Unexpected gold label for {gold_key}: {gold_label!r}")
        if predicted_label not in predicted_labels:
            predicted_label = "unclassified"
        matrix[gold_label][predicted_label] += 1
    return {
        "gold_labels": gold_labels,
        "predicted_labels": predicted_labels,
        "matrix": matrix,
    }


def compute_confusion_matrices(scored_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build order-identification and amount/duration presence matrices from scored rows."""
    order_identification_rows = [
        {
            "gold_order": "order" if row.get("gold_event") == "new_order" else "not_order",
            "predicted_order": (
                "unclassified" if row.get("predicted_event") is None
                else "order" if row.get("predicted_event") == "new_order" else "not_order"
            ),
        }
        for row in scored_rows
    ]
    order_rows = [row for row in scored_rows if row.get("gold_event") == "new_order"]
    value_confusion_rows = [
        {
            "gold_presence": (
                "present" if (
                    row.get("gold_source_amount") if row.get("use_case_scored") else row.get("gold_contract_value")
                ) is not None else "absent"
            ),
            "predicted_presence": (
                "unclassified" if row.get("status") not in {"ok", "needs_review"}
                else "present" if (
                    row.get("predicted_source_amount") if row.get("use_case_scored")
                    else row.get("predicted_contract_value")
                ) is not None else "absent"
            ),
        }
        for row in order_rows
    ]
    duration_confusion_rows = [
        {
            "gold_presence": "present" if row.get("gold_execution_months") is not None else "absent",
            "predicted_presence": (
                "unclassified"
                if row.get("status") not in {"ok", "needs_review"}
                else "present" if row.get("predicted_execution_months") is not None else "absent"
            ),
        }
        for row in order_rows
    ]
    return {
        "order_identification_confusion_matrix": _build_confusion_matrix(
            order_identification_rows,
            ["order", "not_order"],
            ["order", "not_order", "unclassified"],
            "gold_order",
            "predicted_order",
        ),
        "value_presence_confusion_matrix": _build_confusion_matrix(
            value_confusion_rows,
            ["present", "absent"],
            ["present", "absent", "unclassified"],
            "gold_presence",
            "predicted_presence",
        ),
        "duration_presence_confusion_matrix": _build_confusion_matrix(
            duration_confusion_rows,
            ["present", "absent"],
            ["present", "absent", "unclassified"],
            "gold_presence",
            "predicted_presence",
        ),
    }



def load_order_gold_key(
    path: Path,
    manifest_documents: list[dict[str, str]],
    only_loaded: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate independent labels against manifest IDs, symbols, and split sizes.

    only_loaded=True (sample runs) skips gold rows whose filing was not loaded instead of failing.
    """
    if not path.is_file():
        raise FileNotFoundError(
            "Gold key is missing. Set ORDER_GOLD_KEY_PATH or place evaluation_key.csv in the selected corpus. "
            "Required columns: split, seq_id, symbol, event, contract_value, currency, execution_months; "
            "score_eligible is optional for excluded malformed PDFs."
        )
    required = {"split", "seq_id", "symbol", "event", "contract_value", "currency", "execution_months"}
    manifest_by_id = {row["seq_id"]: row for row in manifest_documents}
    gold_rows = []
    seen_ids = set()
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"Gold key must include columns: {', '.join(sorted(required))}")
        present_use_case_fields = USE_CASE_GOLD_COLUMNS.intersection(reader.fieldnames)
        if present_use_case_fields and present_use_case_fields != USE_CASE_GOLD_COLUMNS:
            missing_use_case_fields = USE_CASE_GOLD_COLUMNS - present_use_case_fields
            raise ValueError(
                "Use-case gold schema must include all of: "
                + ", ".join(sorted(missing_use_case_fields))
            )
        has_use_case_schema = present_use_case_fields == USE_CASE_GOLD_COLUMNS
        has_eligibility = "score_eligible" in reader.fieldnames
        for row in reader:
            seq_id = (row.get("seq_id") or "").strip()
            if not seq_id or seq_id in seen_ids:
                raise ValueError(f"Missing or duplicate seq_id in gold key: {seq_id!r}")
            seen_ids.add(seq_id)
            if seq_id not in manifest_by_id:
                if only_loaded:
                    continue
                raise ValueError(f"Gold key seq_id {seq_id} is not in the loaded PDF manifest")
            eligible_text = (row.get("score_eligible") or "").strip().casefold()
            if has_eligibility:
                if eligible_text not in {"true", "false", "1", "0", "yes", "no"}:
                    raise ValueError(f"Invalid score_eligible for {seq_id}: {eligible_text!r}")
                if eligible_text in {"false", "0", "no"}:
                    continue
            split = (row.get("split") or "").strip()
            split_code = _split_code(split)
            if split_code != _split_code(manifest_by_id[seq_id]["split"]):
                raise ValueError(f"Split mismatch for {seq_id}: key={split!r}")
            symbol = (row.get("symbol") or "").strip()
            if symbol.casefold() != manifest_by_id[seq_id]["symbol"].casefold():
                raise ValueError(f"Symbol mismatch for {seq_id}: {symbol!r}")
            event = (row.get("event") or "").strip()
            if event not in ORDER_EVENTS:
                raise ValueError(f"Unsupported gold event for {seq_id}: {event!r}")
            use_case_labels = {}
            if has_use_case_schema:
                use_case_role = (row.get("use_case_role") or "").strip()
                use_case_stage = (row.get("use_case_stage") or "").strip()
                use_case_binding_status = (row.get("use_case_binding_status") or "").strip()
                if use_case_role not in ORDER_ROLES:
                    raise ValueError(f"Unsupported or missing use_case_role for {seq_id}: {use_case_role!r}")
                if use_case_stage not in ORDER_STAGES:
                    raise ValueError(f"Unsupported or missing use_case_stage for {seq_id}: {use_case_stage!r}")
                if use_case_binding_status not in ORDER_BINDING_STATUSES:
                    raise ValueError(
                        f"Unsupported or missing use_case_binding_status for {seq_id}: {use_case_binding_status!r}"
                    )
                source_amount = _optional_number(row.get("source_amount"), "source_amount", seq_id)
                source_currency = (row.get("source_currency") or "").strip() or None
                source_scale = (row.get("source_scale") or "").strip() or None
                source_qualifier = (row.get("source_qualifier") or "").strip() or None
                if source_amount is not None and (source_currency is None or source_scale is None):
                    raise ValueError(f"A disclosed source amount for {seq_id} requires source_currency and source_scale")
                use_case_labels = {
                    "use_case_role": use_case_role,
                    "use_case_stage": use_case_stage,
                    "use_case_binding_status": use_case_binding_status,
                    "use_case_conditions": (row.get("use_case_conditions") or "").strip() or None,
                    "source_amount": source_amount,
                    "source_currency": source_currency,
                    "source_scale": source_scale,
                    "source_qualifier": source_qualifier,
                }
            gold_rows.append({
                "split": split, "split_code": split_code, "seq_id": seq_id,
                "symbol": symbol, "event": event,
                "contract_value": _optional_number(row.get("contract_value"), "contract_value", seq_id),
                "currency": (row.get("currency") or "").strip() or None,
                "execution_months": _optional_number(row.get("execution_months"), "execution_months", seq_id),
                **use_case_labels,
            })
    counts = Counter(row["split_code"] for row in gold_rows)
    if not only_loaded and counts != Counter(EXPECTED_SCORED_ROWS_BY_SPLIT):
        raise ValueError(f"Expected scored split sizes d/e/f=49/50/50; received {dict(counts)}")
    if only_loaded and not gold_rows:
        raise ValueError("The selected manifest sample contains no score-eligible gold rows")
    return gold_rows



def _normalized_source_label(value: Any, aliases: dict[str, str]) -> str | None:
    if value is None or not str(value).strip():
        return None
    normalized = " ".join(str(value).strip().casefold().replace("_", " ").split())
    return aliases.get(normalized, normalized)


def _source_amount_matches(prediction: dict[str, Any], gold: dict[str, Any]) -> bool:
    """Compare the disclosed amount in its source currency and scale, without FX conversion."""
    actual = prediction.get("order_amount")
    expected = gold.get("source_amount")
    if expected is None:
        return actual is None
    try:
        actual_decimal = Decimal(str(actual))
        expected_decimal = Decimal(str(expected))
    except (InvalidOperation, TypeError, ValueError):
        return False
    if not actual_decimal.is_finite() or actual_decimal != expected_decimal:
        return False
    currency_aliases = {
        "₹": "inr", "rs": "inr", "inr": "inr", "rupee": "inr", "rupees": "inr",
        "$": "usd", "us$": "usd", "usd": "usd", "€": "eur", "eur": "eur",
        "£": "gbp", "gbp": "gbp",
    }
    scale_aliases = {
        "": "unit", "units": "unit", "ones": "unit", "k": "thousand", "thousands": "thousand",
        "lac": "lakh", "lacs": "lakh", "lakhs": "lakh", "cr": "crore", "crores": "crore",
        "mn": "million", "mln": "million", "bn": "billion",
    }
    qualifier_aliases = {
        "approx": "approximate", "approximately": "approximate", "about": "approximate", "~": "approximate",
        "at least": "lower_bound", "more than": "lower_bound", "over": "lower_bound", "exceeding": "lower_bound",
        "up to": "upper_bound", "less than": "upper_bound", "below": "upper_bound",
    }
    return (
        _normalized_source_label(prediction.get("currency_code"), currency_aliases)
        == _normalized_source_label(gold.get("source_currency"), currency_aliases)
        and _normalized_source_label(prediction.get("amount_unit") or "unit", scale_aliases)
        == _normalized_source_label(gold.get("source_scale") or "unit", scale_aliases)
        and _normalized_source_label(prediction.get("amount_qualifier"), qualifier_aliases)
        == _normalized_source_label(gold.get("source_qualifier"), qualifier_aliases)
    )


def _optional_numbers_match(actual, expected, tolerance: float, relative: bool) -> bool:
    """Compare nullable numeric fields using the benchmark's relative or absolute tolerance."""
    if expected is None:
        return actual is None
    if isinstance(actual, bool) or not isinstance(actual, (int, float)) or not math.isfinite(actual):
        return False
    if relative:
        return actual == expected if expected == 0 else abs(actual - expected) / abs(expected) <= tolerance
    return abs(actual - expected) <= tolerance



def _usable_predicted_amount(prediction: dict[str, Any]) -> float | None:
    """Predicted native amount, or None when the classifier did not verify the amount.

    Only amount_check == "found" counts. A prediction without the amount_check key (old or hand-built
    fixtures) is treated as usable. fx_status and value_inr are not consulted.
    """
    if "amount_check" in prediction and prediction.get("amount_check") != "found":
        return None
    return native_amount(prediction.get("order_amount"), prediction.get("amount_unit"))


def _native_value_matches(predicted_amount: Any, predicted_currency: Any, gold: dict[str, Any]) -> bool:
    """Score an order amount on the native basis: no FX, gold contract_value within 0.5% and the same currency.

    Both amounts absent counts as correct; exactly one absent counts as wrong.
    """
    gold_amount = gold.get("contract_value")
    if gold_amount is None and predicted_amount is None:
        return True
    return (
        _optional_numbers_match(predicted_amount, gold_amount, 0.005, True)
        and predicted_currency == gold.get("currency")
    )


def evaluate_order_predictions(
    gold_rows: list[dict[str, Any]],
    predictions: list[dict[str, Any]],
    manifest_documents: list[dict[str, str]],
    run_telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Join predictions to gold rows and calculate event, extraction, row, and retention scores."""
    prediction_by_id = {}
    for prediction in predictions:
        seq_id = prediction["seq_id"]
        if seq_id in prediction_by_id:
            raise ValueError(f"Duplicate prediction for {seq_id}")
        prediction_by_id[seq_id] = prediction

    gold_ids = {row["seq_id"] for row in gold_rows}
    manifest_ids = {row["seq_id"] for row in manifest_documents}
    unexpected_ids = set(prediction_by_id) - manifest_ids
    if unexpected_ids:
        raise ValueError(f"Predictions not present in the loaded manifest: {sorted(unexpected_ids)}")
    missing_scored = sorted(gold_ids - set(prediction_by_id))
    missing_manifest = sorted(manifest_ids - set(prediction_by_id))
    benchmark_complete = (
        len(gold_rows) == 149
        and len(manifest_ids) == 150
        and not missing_scored
        and not missing_manifest
    )

    scored_rows = []
    for gold in gold_rows:
        prediction = prediction_by_id.get(gold["seq_id"], {})
        prediction_status = prediction.get("status")
        predicted_event = (
            prediction.get("event")
            if prediction_status in {"ok", "needs_review"} else None
        )
        event_ok = predicted_event == gold["event"]
        is_order = gold["event"] == "new_order"
        use_case_enabled = "use_case_role" in gold
        predicted_role = prediction.get("role") if prediction_status in {"ok", "needs_review"} else None
        direction_ok = predicted_role == gold.get("use_case_role") if use_case_enabled else None
        stage_ok = (
            prediction.get("stage") == gold.get("use_case_stage")
            if use_case_enabled else None
        )
        binding_status_ok = (
            prediction.get("binding_status") == gold.get("use_case_binding_status")
            if use_case_enabled else None
        )
        conditions_ok = (
            _field_text(prediction.get("stage_conditions")) == _field_text(gold.get("use_case_conditions"))
            if use_case_enabled else None
        )
        source_amount_ok = _source_amount_matches(prediction, gold) if use_case_enabled else None
        use_case_row_ok = (
            event_ok and direction_ok and stage_ok and binding_status_ok and source_amount_ok
            and _optional_numbers_match(
                prediction.get("execution_months"), gold["execution_months"], 0.51, False
            )
        ) if use_case_enabled and gold["use_case_role"] == "receives_work" else (
            event_ok and direction_ok and stage_ok
            if use_case_enabled else None
        )
        predicted_contract_value = _usable_predicted_amount(prediction)
        value_ok = _native_value_matches(
            predicted_contract_value, prediction.get("currency_code"), gold
        ) if is_order else None
        months_ok = _optional_numbers_match(
            prediction.get("execution_months"), gold["execution_months"], 0.51, False
        ) if is_order else None
        row_ok = event_ok and (not is_order or (value_ok and months_ok))
        scored_rows.append({
            "split": gold["split"], "split_code": gold["split_code"],
            "seq_id": gold["seq_id"], "symbol": gold["symbol"],
            "gold_event": gold["event"], "predicted_event": predicted_event,
            "status": prediction.get("status", "missing_prediction"),
            "event_correct": event_ok, "value_correct": value_ok,
            "months_correct": months_ok, "row_correct": row_ok,
            "use_case_scored": use_case_enabled,
            "gold_use_case_role": gold.get("use_case_role"),
            "predicted_role": predicted_role,
            "direction_correct": direction_ok,
            "stage_correct": stage_ok,
            "binding_status_correct": binding_status_ok,
            "conditions_correct": conditions_ok,
            "source_amount_correct": source_amount_ok,
            "use_case_row_correct": use_case_row_ok,
            "gold_source_amount": gold.get("source_amount"),
            "predicted_source_amount": prediction.get("order_amount"),
            "predicted_source_currency": prediction.get("currency_code"),
            "predicted_source_scale": prediction.get("amount_unit"),
            "predicted_amount_check": prediction.get("amount_check"),
            "gold_source_currency": gold.get("source_currency"),
            "gold_source_scale": gold.get("source_scale"),
            "gold_source_qualifier": gold.get("source_qualifier"),
            "gold_use_case_binding_status": gold.get("use_case_binding_status"),
            "gold_use_case_conditions": gold.get("use_case_conditions"),
            "gold_value_inr": None,  # value_inr left the key in v5.0.11; this field is removed in J7.
            "predicted_value_inr": prediction.get("value_inr"),
            "gold_contract_value": gold.get("contract_value"),
            "gold_currency": gold.get("currency"),
            "predicted_contract_value": predicted_contract_value,
            "predicted_currency": prediction.get("currency_code"),
            "gold_execution_months": gold["execution_months"],
            "predicted_execution_months": prediction.get("execution_months"),
            "decision_note": prediction.get("decision_note", ""),
            "retained": prediction.get("retention_event") == "new_order",
            "citations": prediction.get("citations", []),
        })

    def summarize(rows):
        """Calculate the same benchmark metrics for an overall set or one split."""
        total = len(rows)
        order_rows = [row for row in rows if row["gold_event"] == "new_order"]
        event_correct = sum(row["event_correct"] for row in rows)
        row_correct = sum(row["row_correct"] for row in rows)
        retained = sum(row["retained"] for row in order_rows)
        value_correct = sum(row["value_correct"] is True for row in order_rows)
        months_correct = sum(row["months_correct"] is True for row in order_rows)
        use_case_rows = [row for row in rows if row["use_case_scored"]]
        incoming_rows = [row for row in use_case_rows if row["gold_use_case_role"] == "receives_work"]
        predicted_incoming_rows = [
            row for row in use_case_rows
            if row["predicted_event"] == "new_order" and row["predicted_role"] == "receives_work"
        ]
        incoming_tp = sum(row["gold_use_case_role"] == "receives_work" for row in predicted_incoming_rows)
        incoming_precision = incoming_tp / len(predicted_incoming_rows) if predicted_incoming_rows else None
        incoming_recall = incoming_tp / len(incoming_rows) if incoming_rows else None
        incoming_f1 = (
            2 * incoming_precision * incoming_recall / (incoming_precision + incoming_recall)
            if incoming_precision is not None and incoming_recall is not None and incoming_precision + incoming_recall
            else None
        )
        return {
            "rows": total,
            "new_order_rows": len(order_rows),
            "event_accuracy_pct": 100 * event_correct / total if total else None,
            "row_accuracy_pct": 100 * row_correct / total if total else None,
            "real_order_retention_pct": 100 * retained / len(order_rows) if order_rows else None,
            "new_order_value_accuracy_pct": 100 * value_correct / len(order_rows) if order_rows else None,
            "new_order_months_accuracy_pct": 100 * months_correct / len(order_rows) if order_rows else None,
            "use_case_rows": len(use_case_rows),
            "incoming_award_rows": len(incoming_rows),
            "incoming_award_retention_pct": 100 * incoming_recall if incoming_recall is not None else None,
            "incoming_award_precision_pct": 100 * incoming_precision if incoming_precision is not None else None,
            "incoming_award_recall_pct": 100 * incoming_recall if incoming_recall is not None else None,
            "incoming_award_f1_pct": 100 * incoming_f1 if incoming_f1 is not None else None,
            "direction_accuracy_pct": (
                100 * sum(row["direction_correct"] is True for row in use_case_rows) / len(use_case_rows)
                if use_case_rows else None
            ),
            "stage_accuracy_pct": (
                100 * sum(row["stage_correct"] is True for row in use_case_rows) / len(use_case_rows)
                if use_case_rows else None
            ),
            "binding_status_accuracy_pct": (
                100 * sum(row["binding_status_correct"] is True for row in use_case_rows) / len(use_case_rows)
                if use_case_rows else None
            ),
            "conditions_match_pct": (
                100 * sum(row["conditions_correct"] is True for row in use_case_rows) / len(use_case_rows)
                if use_case_rows else None
            ),
            "source_amount_accuracy_pct": (
                100 * sum(row["source_amount_correct"] is True for row in incoming_rows) / len(incoming_rows)
                if incoming_rows else None
            ),
            "use_case_row_accuracy_pct": (
                100 * sum(row["use_case_row_correct"] is True for row in use_case_rows) / len(use_case_rows)
                if use_case_rows else None
            ),
        }

    by_split = {
        code: summarize([row for row in scored_rows if row["split_code"] == code])
        for code in ("d", "e", "f")
    }
    confusion_matrices = compute_confusion_matrices(scored_rows)
    citations = [citation for prediction in predictions for citation in prediction.get("citations", [])]
    valid = sum(bool(citation.get("valid")) for citation in citations)
    model_telemetry = [prediction.get("telemetry", {}) for prediction in predictions]
    latencies = [
        telemetry["latency_seconds"] for telemetry in model_telemetry
        if telemetry.get("latency_seconds") is not None
    ]
    event_tp = sum(
        row["gold_event"] == "new_order" and row["predicted_event"] == "new_order"
        for row in scored_rows
    )
    event_fp = sum(
        row["gold_event"] != "new_order" and row["predicted_event"] == "new_order"
        for row in scored_rows
    )
    event_fn = sum(
        row["gold_event"] == "new_order" and row["predicted_event"] != "new_order"
        for row in scored_rows
    )
    event_precision = event_tp / (event_tp + event_fp) if event_tp + event_fp else None
    event_recall = event_tp / (event_tp + event_fn) if event_tp + event_fn else None
    event_f1 = (
        2 * event_precision * event_recall / (event_precision + event_recall)
        if event_precision is not None and event_recall is not None and event_precision + event_recall
        else None
    )
    prompt_eval_seconds = sum(float(t.get("model_prompt_eval_seconds") or 0) for t in model_telemetry)
    generation_seconds = sum(float(t.get("model_eval_seconds") or 0) for t in model_telemetry)
    successful_calls = sum(int(t.get("successful_model_call_count", 0) or 0) for t in model_telemetry)
    response_count = sum(int(t.get("model_response_count", t.get("successful_model_call_count", 0)) or 0) for t in model_telemetry)
    invalid_responses = sum(int(t.get("invalid_structured_response_count", 0) or 0) for t in model_telemetry)
    attempted_calls = sum(int(t.get("model_call_attempts", t.get("attempts", 0)) or 0) for t in model_telemetry)
    reviewed = sum(prediction.get("status") == "needs_review" for prediction in predictions)
    total_prompt_tokens = sum(int(t.get("prompt_eval_count", 0) or 0) for t in model_telemetry)
    total_generated_tokens = sum(int(t.get("eval_count", 0) or 0) for t in model_telemetry)
    run_telemetry = run_telemetry or {}
    resource_telemetry = run_telemetry.get("resources", {})
    gpu_telemetry = resource_telemetry.get("gpus", [])
    summary = summarize(scored_rows)
    quote_validity_pct = 100 * valid / len(citations) if citations else None
    has_use_case_labels = any(row["use_case_scored"] for row in scored_rows)
    summary.update({
        "event_precision_pct": 100 * event_precision if event_precision is not None else None,
        "event_recall_pct": 100 * event_recall if event_recall is not None else None,
        "event_f1_pct": 100 * event_f1 if event_f1 is not None else None,
        **confusion_matrices,
        "answer_correctness_pct": (
            summary["use_case_row_accuracy_pct"] if has_use_case_labels
            else summary["row_accuracy_pct"]
        ),
        "groundedness_proxy_pct": quote_validity_pct,
        "groundedness_proxy_basis": "exact_quote_source_match",
        "citation_correctness_pct": quote_validity_pct,
        "citation_correctness_basis": "exact_quote_source_match",
        "retrieval_recall_at_k_pct": None,
        "retrieval_precision_at_k_pct": None,
        "retrieval_mrr": None,
        "retrieval_k": None,
        "retrieval_metric_status": "not_measured",
        "retrieval_metric_note": (
            "Gold relevant-passage annotations and a common K are not available; "
            "do not infer retrieval relevance from model-generated citations."
        ),
        "quote_validity_pct": quote_validity_pct,
        "valid_citations": valid, "total_citations": len(citations),
        "citation_field_coverage_pct": (
            sum(
                float(t["citation_field_coverage_pct"])
                for t in model_telemetry if t.get("citation_field_coverage_pct") is not None
            ) / sum(t.get("citation_field_coverage_pct") is not None for t in model_telemetry)
            if any(t.get("citation_field_coverage_pct") is not None for t in model_telemetry)
            else None
        ),
        "uncited_claim_count": sum(int(t.get("uncited_claim_count", 0) or 0) for t in model_telemetry),
        "needs_review_count": reviewed,
        "needs_review_pct": 100 * reviewed / len(predictions) if predictions else None,
        "mean_latency_seconds": sum(latencies) / len(latencies) if latencies else None,
        "total_model_response_seconds": sum(float(t.get("latency_seconds", 0) or 0) for t in model_telemetry),
        "total_prompt_tokens": total_prompt_tokens,
        "total_generated_tokens": total_generated_tokens,
        "model_call_count": attempted_calls or sum(
            int(t.get("attempts", 1 if t.get("model") else 0) or 0) for t in model_telemetry
        ),
        "attempted_model_call_count": attempted_calls,
        "model_response_count": response_count,
        "successful_model_call_count": successful_calls,
        "invalid_structured_response_count": invalid_responses,
        "ensemble_pass_count": sum(int(t.get("ensemble_passes", 0) or 0) for t in model_telemetry),
        "react_planner_attempt_count": sum(int(t.get("react_planner_attempted", 0) or 0) for t in model_telemetry),
        "adjudication_call_count": sum(int(t.get("adjudication_calls", 0) or 0) for t in model_telemetry),
        "react_search_count": sum(int(t.get("react_searches", 0) or 0) for t in model_telemetry),
        "total_react_retrieval_seconds": sum(float(t.get("react_retrieval_seconds", 0) or 0) for t in model_telemetry),
        "total_initial_evidence_nodes": sum(int(t.get("initial_evidence_nodes", 0) or 0) for t in model_telemetry),
        "total_initial_evidence_chars": sum(int(t.get("initial_evidence_chars", 0) or 0) for t in model_telemetry),
        "total_react_evidence_nodes": sum(int(t.get("react_evidence_nodes", 0) or 0) for t in model_telemetry),
        "total_react_evidence_chars": sum(int(t.get("react_evidence_chars", 0) or 0) for t in model_telemetry),
        "ollama_total_runtime_seconds": sum(float(t.get("model_total_seconds") or 0) for t in model_telemetry),
        "ollama_model_load_seconds": sum(float(t.get("model_load_seconds") or 0) for t in model_telemetry),
        "ollama_prompt_eval_seconds": prompt_eval_seconds or None,
        "ollama_generation_seconds": generation_seconds or None,
        "prompt_tokens_per_second": (
            total_prompt_tokens / prompt_eval_seconds if prompt_eval_seconds > 0 else None
        ),
        "generated_tokens_per_second": (
            total_generated_tokens / generation_seconds if generation_seconds > 0 else None
        ),
        "total_retrieval_seconds": sum(float(t.get("retrieval_seconds", 0) or 0) for t in model_telemetry),
        "method_wall_clock_seconds": run_telemetry.get(
            "processing_seconds", run_telemetry.get("wall_clock_seconds")
        ),
        "resource_monitor_overhead_seconds": run_telemetry.get("resource_monitor_overhead_seconds"),
        "process_peak_rss_mib": resource_telemetry.get("process_peak_rss_mib"),
        "ollama_process_peak_rss_mib": resource_telemetry.get("ollama_process_peak_rss_mib"),
        "ollama_process_avg_cpu_pct": resource_telemetry.get("ollama_process_avg_cpu_pct"),
        "ollama_process_metrics_available": resource_telemetry.get("ollama_process_metrics_available"),
        "gpu_peak_memory_used_mib": (
            max((gpu["max_memory_used_mib"] for gpu in gpu_telemetry), default=None)
        ),
        "gpu_avg_utilization_pct": (
            sum(gpu["avg_utilization_pct"] for gpu in gpu_telemetry) / len(gpu_telemetry)
            if gpu_telemetry else None
        ),
        "gpu_resource_sample_count": sum(gpu.get("sample_count", 0) for gpu in gpu_telemetry),
        "prediction_status_counts": dict(Counter(row.get("status", "missing_prediction") for row in predictions)),
        "run_telemetry": run_telemetry,
        "benchmark_complete": benchmark_complete,
        "manifest_rows": len(manifest_ids),
        "manifest_predictions": len(manifest_ids) - len(missing_manifest),
        "missing_manifest_predictions": missing_manifest,
        "missing_scored_predictions": missing_scored,
        "row_target_met": benchmark_complete and summary["row_accuracy_pct"] is not None and summary["row_accuracy_pct"] >= 95,
        "retention_target_met": benchmark_complete and summary["real_order_retention_pct"] is not None and summary["real_order_retention_pct"] >= 98,
    })
    return {"summary": summary, "by_split": by_split, "rows": scored_rows}



EXTRA_FIELDS = ("currency", "unit_price", "order_quantity", "capacity", "contract_period")



def _field_text(value) -> str | None:
    """Normalize free text for matching: casefold, collapse spaces, and keep None as None."""
    if value is None:
        return None
    text = " ".join(str(value).split()).casefold()
    return text or None



def load_field_gold_key(path: Path, gold_seq_ids: set[str]) -> dict[str, dict[str, str]]:
    """Return only the filled labels, keyed by seq_id; blank cells are unlabelled and skipped."""
    if not path.is_file():
        return {}
    labels: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        missing_columns = set(EXTRA_FIELDS) - set(reader.fieldnames or [])
        if missing_columns:
            raise ValueError(f"Field gold key is missing columns: {sorted(missing_columns)}")
        for row in reader:
            seq_id = (row.get("seq_id") or "").strip()
            if seq_id not in gold_seq_ids:
                raise ValueError(f"Field gold key seq_id {seq_id!r} is not a scored filing")
            filled = {
                field: (row.get(field) or "").strip()
                for field in EXTRA_FIELDS if (row.get(field) or "").strip()
            }
            if filled:
                labels[seq_id] = filled
    return labels



def _label_matches(predicted, label: str) -> bool:
    """A label of none needs a null prediction; any other label must appear in the predicted text."""
    if _field_text(label) == "none":
        return predicted is None
    if predicted is None or _field_text(predicted) is None:
        return False
    return _field_text(label) in _field_text(predicted)



def score_extra_fields(predictions: list[dict[str, Any]], labels: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Score each extra field only on filings that have a label for it."""
    by_id = {row["seq_id"]: row for row in predictions}
    scores = {}
    for field in EXTRA_FIELDS:
        labelled = [(seq_id, fields[field]) for seq_id, fields in labels.items() if field in fields]
        correct = 0
        for seq_id, label in labelled:
            predicted = (by_id.get(seq_id) or {}).get(field)
            if field == "contract_period":
                matched = _field_text(normalize_contract_period(predicted)) == _field_text(normalize_contract_period(label))
            else:
                matched = _label_matches(predicted, label)
            correct += matched
        scores[field] = {
            "labelled": len(labelled),
            "correct": correct,
            "accuracy_pct": 100 * correct / len(labelled) if labelled else None,
        }
    return scores
