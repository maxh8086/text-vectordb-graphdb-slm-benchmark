"""Build a cumulative, model-aware HTML comparison from saved V5 benchmark JSON files."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "data" / "v5_local" / "results"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "v5_local" / "reports" / "Run_History_Comparison.html"
METHODS = (("plain_text", "Plain text"), ("vector", "Vector"), ("graph", "Graph"))
METRICS = (
    ("Combined row", "row_accuracy_pct"),
    ("Event", "event_accuracy_pct"),
    ("Order retention", "real_order_retention_pct"),
    ("INR value", "new_order_value_accuracy_pct"),
    ("Execution months", "new_order_months_accuracy_pct"),
)


def _text(value: Any) -> str:
    return escape(str(value if value is not None else "—"))


def _timestamp(report: dict[str, Any]) -> datetime:
    value = report.get("saved_at_utc") or report.get("created_at_utc") or ""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _summaries(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    methods = report.get("methods") or {}
    return {
        method: ((methods.get(method) or {}).get("evaluation") or {}).get("summary") or {}
        for method, _ in METHODS
    }


def _percent(value: Any) -> str:
    return "—" if not isinstance(value, (int, float)) else f"{value:.1f}%"


def _delta(current: Any, previous: Any) -> str:
    if not isinstance(current, (int, float)) or not isinstance(previous, (int, float)):
        return "—"
    change = current - previous
    return f"{change:+.1f} pp"


def _load_reports(results_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    reports = []
    warnings = []
    seen_ids = set()
    for path in sorted(results_dir.glob("benchmark_*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"Skipped {path.name}: {exc}")
            continue
        run_id = str(report.get("run_id") or path.stem.removeprefix("benchmark_"))
        if run_id in seen_ids:
            warnings.append(f"Skipped duplicate run ID {run_id} from {path.name}.")
            continue
        seen_ids.add(run_id)
        report["_run_id"] = run_id
        report["_source_file"] = path.name
        reports.append(report)
    reports.sort(key=lambda report: (_timestamp(report), report["_run_id"]))
    return reports, warnings


def _summary_rows(reports: list[dict[str, Any]]) -> str:
    rows = []
    for report in reports:
        config = report.get("configuration") or {}
        summaries = _summaries(report)
        run_id = report["_run_id"]
        json_href = "../results/" + escape(report["_source_file"], quote=True)
        for method, label in METHODS:
            summary = summaries[method]
            metrics = "".join(f"<td>{_percent(summary.get(key))}</td>" for _, key in METRICS)
            rows.append(
                "<tr>"
                f"<td>{_text(_timestamp(report).strftime('%Y-%m-%d %H:%M UTC'))}</td>"
                f"<td>{_text(config.get('model') or 'Unknown model')}</td>"
                f"<td>{_text(config.get('embedding_model') or '—')}</td>"
                f"<td><a href='{json_href}'>{_text(run_id)}</a></td>"
                f"<td>{_text(label)}</td><td>{_text(summary.get('rows'))}</td>{metrics}"
                f"<td>{'Complete' if summary.get('benchmark_complete') else 'Partial/unknown'}</td>"
                "</tr>"
            )
    return "".join(rows) or "<tr><td colspan='12'>No benchmark JSON reports found.</td></tr>"


def _same_model_deltas(reports: list[dict[str, Any]]) -> str:
    previous_by_model: dict[str, dict[str, Any]] = {}
    rows = []
    for report in reports:
        config = report.get("configuration") or {}
        model = str(config.get("model") or "Unknown model")
        previous = previous_by_model.get(model)
        if previous is not None:
            old_config = previous.get("configuration") or {}
            old_summaries, new_summaries = _summaries(previous), _summaries(report)
            for method, label in METHODS:
                old, new = old_summaries[method], new_summaries[method]
                values = "".join(
                    f"<td>{_delta(new.get(key), old.get(key))}</td>"
                    for _, key in (METRICS[0], METRICS[3], METRICS[4])
                )
                rows.append(
                    "<tr>"
                    f"<td>{_text(model)}</td><td>{_text(previous['_run_id'])}</td>"
                    f"<td>{_text(report['_run_id'])}</td><td>{_text(label)}</td>"
                    f"<td>{_text(old_config.get('embedding_model') or '—')} → {_text(config.get('embedding_model') or '—')}</td>"
                    f"{values}</tr>"
                )
        previous_by_model[model] = report
    return "".join(rows) or "<tr><td colspan='8'>At least two saved runs for the same model are needed to calculate changes.</td></tr>"


def _latest_by_model(reports: list[dict[str, Any]]) -> str:
    latest: dict[str, dict[str, Any]] = {}
    for report in reports:
        model = str((report.get("configuration") or {}).get("model") or "Unknown model")
        latest[model] = report
    rows = []
    for model, report in sorted(latest.items()):
        summaries = _summaries(report)
        method_scores = "".join(
            f"<td>{_percent(summaries[method].get('row_accuracy_pct'))}</td>"
            f"<td>{_percent(summaries[method].get('new_order_value_accuracy_pct'))}</td>"
            for method, _ in METHODS
        )
        rows.append(
            "<tr>"
            f"<td>{_text(model)}</td><td>{_text(_timestamp(report).strftime('%Y-%m-%d %H:%M UTC'))}</td>"
            f"<td>{_text(report['_run_id'])}</td><td>{_text((report.get('configuration') or {}).get('embedding_model') or '—')}</td>"
            f"{method_scores}</tr>"
        )
    return "".join(rows) or "<tr><td colspan='10'>No benchmark JSON reports found.</td></tr>"


def build_run_history(results_dir: Path = DEFAULT_RESULTS_DIR, output_path: Path = DEFAULT_OUTPUT) -> tuple[Path, int, list[str]]:
    """Regenerate the cumulative run-history page from all saved benchmark JSON files."""
    reports, warnings = _load_reports(results_dir)
    summary_headers = "".join(f"<th>{_text(label)}</th>" for label, _ in METRICS)
    delta_headers = "".join(f"<th>{_text(label)} Δ</th>" for label, key in (METRICS[0], METRICS[3], METRICS[4]))
    latest_headers = "".join(
        f"<th>{_text(label)} {method_label}</th>"
        for _, method_label in METHODS
        for label in ("Combined row", "INR value")
    )
    warning_html = "" if not warnings else "<ul class='warnings'>" + "".join(f"<li>{_text(item)}</li>" for item in warnings) + "</ul>"
    html = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>V5 Benchmark Run History</title><style>"
        "body{font:15px/1.5 Segoe UI,Arial,sans-serif;max-width:1500px;margin:28px auto;padding:0 18px;color:#17212b}"
        "h1,h2{line-height:1.2}table{border-collapse:collapse;width:100%;margin:12px 0 28px}"
        "th,td{border:1px solid #ccd4dd;padding:7px;text-align:left;vertical-align:top}"
        "thead th{background:#edf2f7;position:sticky;top:0}tbody tr:nth-child(even){background:#f8fafc}"
        ".note{padding:12px;background:#eef6ff;border-left:4px solid #1769aa}.muted{color:#596579}"
        ".scroll{overflow:auto}.warnings{color:#8a2d16}code{overflow-wrap:anywhere}"
        "</style></head><body>"
        "<h1>V5 Benchmark Run History</h1>"
        f"<p class='muted'>Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}; {len(reports)} saved run(s).</p>"
        "<p class='note'><b>How to compare:</b> use the same-model delta table for each model’s sequential runs. Changes are percentage-point differences. Embedding model is shown because a change there can affect vector/graph retrieval; row count and benchmark completeness should also match before interpreting a delta. INR-value accuracy is legacy FX-normalized scoring, not source-amount extraction accuracy.</p>"
        f"{warning_html}"
        f"<h2>Latest run per model</h2><div class='scroll'><table><thead><tr><th>Inference model</th><th>Saved (UTC)</th><th>Run ID</th><th>Embedding model</th>{latest_headers}</tr></thead>"
        f"<tbody>{_latest_by_model(reports)}</tbody></table></div>"
        f"<h2>Change from the previous run using the same model</h2><div class='scroll'><table><thead><tr><th>Inference model</th><th>Previous run</th><th>Current run</th><th>Method</th><th>Embedding model (previous → current)</th>{delta_headers}</tr></thead>"
        f"<tbody>{_same_model_deltas(reports)}</tbody></table></div>"
        "<h2>All saved run summaries</h2><p class='muted'>Click a run ID to open its source JSON. Each run is shown once per retrieval method.</p>"
        "<div class='scroll'><table><thead><tr><th>Saved (UTC)</th><th>Inference model</th><th>Embedding model</th><th>Run ID / JSON</th><th>Method</th><th>Rows</th>"
        f"{summary_headers}<th>Completeness</th></tr></thead><tbody>{_summary_rows(reports)}</tbody></table></div>"
        "</body></html>"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8", newline="\n")
    return output_path, len(reports), warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output_path, count, warnings = build_run_history(args.results_dir, args.output)
    print(f"Wrote {output_path} using {count} benchmark run(s).")
    for warning in warnings:
        print(f"Warning: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
