"""Gold-key loading, scoring and extra-field scoring."""

from collections import Counter
from pathlib import Path
from typing import Any
import csv
import math

from graphdb_pipeline.classification import ORDER_EVENTS


EXPECTED_SCORED_ROWS_BY_SPLIT = {"d": 49, "e": 50, "f": 50}



def _split_code(value: str) -> str:
    """Normalize a split name to d, e, or f for benchmark count checks."""
    normalized = str(value).strip().casefold()
    code = normalized[-1:] if normalized else ""
    if code not in EXPECTED_SCORED_ROWS_BY_SPLIT:
        raise ValueError(f"Expected a d/e/f evaluation split label, received {value!r}")
    return code



def _optional_number(value, field: str, seq_id: str) -> float | None:
    """Parse a gold numeric field while preserving blank values as None and rejecting malformed values."""
    if value is None or str(value).strip().casefold() in {"", "none", "null", "na", "n/a"}:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field} for {seq_id}: {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"Non-finite {field} for {seq_id}: {value!r}")
    return number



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
        prediction_ok = prediction.get("status") == "ok"
        predicted_event = prediction.get("event") if prediction_ok else None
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
    latencies = [
        row["telemetry"]["latency_seconds"] for row in predictions
        if row.get("telemetry", {}).get("latency_seconds") is not None
    ]
    summary = summarize(scored_rows)
    summary.update({
        "quote_validity_pct": 100 * valid / len(citations) if citations else None,
        "valid_citations": valid, "total_citations": len(citations),
        "mean_latency_seconds": sum(latencies) / len(latencies) if latencies else None,
        "prediction_status_counts": dict(Counter(row.get("status", "missing_prediction") for row in predictions)),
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
        correct = sum(
            _label_matches((by_id.get(seq_id) or {}).get(field), label) for seq_id, label in labelled
        )
        scores[field] = {
            "labelled": len(labelled),
            "correct": correct,
            "accuracy_pct": 100 * correct / len(labelled) if labelled else None,
        }
    return scores
