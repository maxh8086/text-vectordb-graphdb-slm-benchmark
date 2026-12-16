"""Re-score a saved V5 benchmark JSON against a gold key. Read-only: prints per-method row accuracy.

Usage: rescore_run.py <benchmark.json> [--key PATH]

Dev vs held-out grouping follows measurement_foundation.md section 4: sort the scored seq_ids by
sha256("v5-heldout-<seq_id>") ascending; the first 35 are held-out, the rest are dev.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from graphdb_pipeline.corpus import choose_corpus_dir, load_manifest  # noqa: E402
from graphdb_pipeline.evaluation import (  # noqa: E402
    _optional_number,
    _optional_numbers_match,
    evaluate_order_predictions,
    load_order_gold_key,
)


HELDOUT_COUNT = 35
METHOD_LABELS = (("plain_text", "Plain Text"), ("vector", "Vector"), ("graph", "Graph"))
LEGACY_KEY_PATH = PROJECT_ROOT / "data" / "corpora" / "evaluation_key.before_x4.csv"


def heldout_seq_ids(seq_ids: list[str], count: int = HELDOUT_COUNT) -> set[str]:
    """Return the first `count` seq_ids when sorted by their held-out sha256 digest."""
    ordered = sorted(seq_ids, key=lambda sid: hashlib.sha256(f"v5-heldout-{sid}".encode()).hexdigest())
    return set(ordered[:count])


def count_rows_by_group(rows: list[dict[str, Any]], heldout: set[str]) -> dict[str, tuple[int, int]]:
    """Count correct and total scored rows overall, for dev, and for held-out, as (correct, total)."""
    counts = {"overall": [0, 0], "dev": [0, 0], "heldout": [0, 0]}
    for row in rows:
        group = "heldout" if str(row["seq_id"]) in heldout else "dev"
        correct = 1 if row.get("row_correct") else 0
        for key in ("overall", group):
            counts[key][0] += correct
            counts[key][1] += 1
    return {key: (correct, total) for key, (correct, total) in counts.items()}


def format_method_line(label: str, counts: dict[str, tuple[int, int]]) -> str:
    correct, total = counts["overall"]
    pct = 100 * correct / total if total else 0.0
    dev_correct, dev_total = counts["dev"]
    held_correct, held_total = counts["heldout"]
    return (
        f"{label} {correct}/{total} ({pct:.1f}%) | dev {dev_correct}/{dev_total} "
        f"| held-out {held_correct}/{held_total}"
    )


def rescore(benchmark: dict[str, Any], gold_rows: list[dict[str, Any]], documents: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Score each saved method's predictions against the gold rows; keys are the benchmark method names."""
    results: dict[str, dict[str, Any]] = {}
    for key, label in METHOD_LABELS:
        method = benchmark["methods"].get(key)
        if method is None:
            continue
        evaluation = evaluate_order_predictions(gold_rows, method["predictions"], documents)
        rows = evaluation["rows"]
        heldout = heldout_seq_ids([str(row["seq_id"]) for row in rows])
        results[key] = {
            "label": label, "counts": count_rows_by_group(rows, heldout),
            "summary": evaluation["summary"], "rows": rows,
        }
    return results


def load_legacy_value_inr(path: Path) -> dict[str, int | float | None]:
    """Read the pre-X4 snapshot's value_inr per seq_id (the basis the scorer used before X3)."""
    import csv

    with path.open(newline="", encoding="utf-8-sig") as handle:
        return {
            (row.get("seq_id") or "").strip(): _optional_number(row.get("value_inr"), "value_inr", row.get("seq_id"))
            for row in csv.DictReader(handle)
        }


def legacy_value_correct(row: dict[str, Any], legacy_values: dict[str, int | float | None]) -> bool | None:
    """Old value check: predicted value_inr within 0.5% of the snapshot value_inr; None for non-order rows."""
    if row["gold_event"] != "new_order":
        return None
    return _optional_numbers_match(row.get("predicted_value_inr"), legacy_values.get(str(row["seq_id"])), 0.005, True)


def legacy_row_correct(row: dict[str, Any], old_value_ok: bool | None) -> bool:
    """Old row check: same as the new row rule, with the legacy value check substituted."""
    if not row["event_correct"]:
        return False
    return row["gold_event"] != "new_order" or (old_value_ok is True and row["months_correct"] is True)


def compare_legacy_lines(label: str, rows: list[dict[str, Any]], legacy_values: dict[str, Any]) -> list[str]:
    """Old vs new row accuracy for one method, then every row whose value_correct differs."""
    total = len(rows)
    old_flags = [(row, legacy_value_correct(row, legacy_values)) for row in rows]
    old_correct = sum(legacy_row_correct(row, old_value) for row, old_value in old_flags)
    new_correct = sum(bool(row.get("row_correct")) for row in rows)
    lines = [
        f"{label} row accuracy: old {old_correct}/{total} ({100 * old_correct / total:.1f}%) "
        f"-> new {new_correct}/{total} ({100 * new_correct / total:.1f}%)"
    ]
    differing = [
        (row, old_value) for row, old_value in old_flags
        if row["gold_event"] == "new_order" and old_value is not None and old_value != row.get("value_correct")
    ]
    lines.append(f"{label} value_correct differs on {len(differing)} rows")
    for row, old_value in differing:
        lines.append(
            f"  {row['seq_id']} {row['symbol']}: old={old_value} new={row.get('value_correct')} | "
            f"gold value_inr={legacy_values.get(str(row['seq_id']))} contract={row.get('gold_contract_value')} "
            f"{row.get('gold_currency')} | predicted value_inr={row.get('predicted_value_inr')} "
            f"native={row.get('predicted_contract_value')} {row.get('predicted_currency')}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Re-score a saved benchmark JSON without writing anything.")
    parser.add_argument("benchmark", type=Path, help="path to benchmark_<run_id>.json")
    parser.add_argument("--key", type=Path, default=None, help="gold key CSV (default: evaluation_key.csv in the selected corpus)")
    parser.add_argument(
        "--compare-legacy", action="store_true",
        help="also print old (value_inr, 0.5%% on evaluation_key.before_x4.csv) vs new (native) row accuracy and differing rows",
    )
    args = parser.parse_args(argv)

    corpus_dir = choose_corpus_dir(PROJECT_ROOT)
    key_path = args.key or corpus_dir / "evaluation_key.csv"
    benchmark = json.loads(args.benchmark.read_text(encoding="utf-8"))
    documents = load_manifest(corpus_dir)
    gold_rows = load_order_gold_key(key_path, documents)
    results = rescore(benchmark, gold_rows, documents)
    for result in results.values():
        print(format_method_line(result["label"], result["counts"]))
    if args.compare_legacy:
        legacy_values = load_legacy_value_inr(LEGACY_KEY_PATH)
        for result in results.values():
            for line in compare_legacy_lines(result["label"], result["rows"], legacy_values):
                print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
