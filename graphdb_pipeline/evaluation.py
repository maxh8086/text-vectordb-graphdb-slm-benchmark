"""Gold-key loading, scoring and extra-field scoring."""

from collections import Counter
from pathlib import Path
from typing import Any
import csv
import math

from graphdb_pipeline.classification import ORDER_EVENTS, normalize_contract_period


EXPECTED_SCORED_ROWS_BY_SPLIT = {"d": 49, "e": 50, "f": 50}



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
            "Required columns: split, seq_id, symbol, event, value_inr, execution_months; "
            "score_eligible is optional for excluded malformed PDFs."
        )
    required = {"split", "seq_id", "symbol", "event", "value_inr", "execution_months"}
    manifest_by_id = {row["seq_id"]: row for row in manifest_documents}
    gold_rows = []
    seen_ids = set()
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError(f"Gold key must include columns: {', '.join(sorted(required))}")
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
            gold_rows.append({
                "split": split, "split_code": split_code, "seq_id": seq_id,
                "symbol": symbol, "event": event,
                "value_inr": _optional_number(row.get("value_inr"), "value_inr", seq_id),
                "execution_months": _optional_number(row.get("execution_months"), "execution_months", seq_id),
            })
    counts = Counter(row["split_code"] for row in gold_rows)
    if not only_loaded and counts != Counter(EXPECTED_SCORED_ROWS_BY_SPLIT):
        raise ValueError(f"Expected scored split sizes d/e/f=49/50/50; received {dict(counts)}")
    if only_loaded and not gold_rows:
        raise ValueError("The selected manifest sample contains no score-eligible gold rows")
    return gold_rows



def _optional_numbers_match(actual, expected, tolerance: float, relative: bool) -> bool:
    """Compare nullable numeric fields using the benchmark's relative or absolute tolerance."""
    if expected is None:
        return actual is None
    if isinstance(actual, bool) or not isinstance(actual, (int, float)) or not math.isfinite(actual):
        return False
    if relative:
        return actual == expected if expected == 0 else abs(actual - expected) / abs(expected) <= tolerance
    return abs(actual - expected) <= tolerance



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
        value_ok = _optional_numbers_match(
            prediction.get("value_inr"), gold["value_inr"], 0.005, True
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
            "gold_value_inr": gold["value_inr"],
            "predicted_value_inr": prediction.get("value_inr"),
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
        return {
            "rows": total,
            "new_order_rows": len(order_rows),
            "event_accuracy_pct": 100 * event_correct / total if total else None,
            "row_accuracy_pct": 100 * row_correct / total if total else None,
            "real_order_retention_pct": 100 * retained / len(order_rows) if order_rows else None,
            "new_order_value_accuracy_pct": 100 * value_correct / len(order_rows) if order_rows else None,
            "new_order_months_accuracy_pct": 100 * months_correct / len(order_rows) if order_rows else None,
        }

    by_split = {
        code: summarize([row for row in scored_rows if row["split_code"] == code])
        for code in ("d", "e", "f")
    }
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
    summary.update({
        "event_precision_pct": 100 * event_precision if event_precision is not None else None,
        "event_recall_pct": 100 * event_recall if event_recall is not None else None,
        "event_f1_pct": 100 * event_f1 if event_f1 is not None else None,
        "quote_validity_pct": 100 * valid / len(citations) if citations else None,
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
    if predicted is None:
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
