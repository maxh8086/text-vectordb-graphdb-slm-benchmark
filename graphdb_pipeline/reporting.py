"""Standalone HTML export for saved benchmark run reports."""

from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any
import re

from graphdb_pipeline.evaluation import compute_confusion_matrices
from graphdb_pipeline.order_schema import native_amount
from graphdb_pipeline.rendering import format_amount, fx_estimated, native_amount_text


def _native_contract_text(record: dict[str, Any]) -> str:
    """Native amount and currency; uses the recorded contract_value, else order_amount x amount_unit."""
    amount = record.get("contract_value")
    if amount is None:
        amount = native_amount(record.get("order_amount"), record.get("amount_unit"))
    return native_amount_text(amount, record.get("currency_code"))


def _inr_estimate_text(prediction: dict[str, Any]) -> str:
    """Report-time INR estimate with its FX fields and the fx_estimated flag (False for INR-native)."""
    value = prediction.get("value_inr")
    estimate = f"{format_amount(value)} INR" if value is not None else "not available"
    return (
        f"{estimate}; fx_rate {prediction.get('fx_rate')}; fx_date {prediction.get('fx_date')}; "
        f"fx_status {prediction.get('fx_status')}; "
        f"fx_estimated: {str(fx_estimated(prediction.get('currency_code'), value)).lower()}"
    )


_COMPARISON_METRICS = (
    ("Answer correctness (task row accuracy)", "answer_correctness_pct", "%", "quality"),
    ("Retrieval Recall@k", "retrieval_recall_at_k_pct", "%", "quality"),
    ("Retrieval Precision@k", "retrieval_precision_at_k_pct", "%", "quality"),
    ("Retrieval MRR", "retrieval_mrr", "score", "quality"),
    ("Combined row accuracy", "row_accuracy_pct", "%", "quality"),
    ("New-order precision", "event_precision_pct", "%", "quality"),
    ("New-order recall", "event_recall_pct", "%", "quality"),
    ("New-order F1", "event_f1_pct", "%", "quality"),
    ("Real-order retention", "real_order_retention_pct", "%", "quality"),
    ("INR value accuracy (gold key)", "new_order_value_accuracy_pct", "%", "quality"),
    ("Execution-month accuracy", "new_order_months_accuracy_pct", "%", "quality"),
    ("Groundedness proxy (exact quote/source match)", "groundedness_proxy_pct", "%", "quality"),
    ("Citation correctness (exact quote/source match)", "citation_correctness_pct", "%", "quality"),
    ("Exact-quote validity", "quote_validity_pct", "%", "quality"),
    ("Cited-field coverage", "citation_field_coverage_pct", "%", "quality"),
    ("Needs review", "needs_review_pct", "%", "quality"),
    ("Mean model response", "mean_latency_seconds", "s", "performance"),
    ("Baseline processing time", "method_wall_clock_seconds", "s", "performance"),
    ("Total model response time", "total_model_response_seconds", "s", "performance"),
    ("Prompt tokens", "total_prompt_tokens", "count", "performance"),
    ("Generated tokens", "total_generated_tokens", "count", "performance"),
    ("Prompt throughput", "prompt_tokens_per_second", "tok/s", "performance"),
    ("Generation throughput", "generated_tokens_per_second", "tok/s", "performance"),
    ("Model calls attempted", "attempted_model_call_count", "count", "performance"),
    ("Valid structured responses", "successful_model_call_count", "count", "performance"),
    ("Invalid structured responses", "invalid_structured_response_count", "count", "performance"),
    ("Targeted evidence searches", "react_search_count", "count", "performance"),
    ("Initial retrieval/extraction time", "total_retrieval_seconds", "s", "performance"),
    ("Targeted retrieval time", "total_react_retrieval_seconds", "s", "performance"),
    ("Python process peak RAM", "process_peak_rss_mib", "MiB", "resources"),
    ("Ollama process peak RAM", "ollama_process_peak_rss_mib", "MiB", "resources"),
    ("Ollama process average CPU", "ollama_process_avg_cpu_pct", "%", "resources"),
    ("Peak system GPU memory", "gpu_peak_memory_used_mib", "MiB", "resources"),
    ("Average system GPU utilization", "gpu_avg_utilization_pct", "%", "resources"),
)


def _display_value(value: Any, unit: str = "") -> str:
    if value is None:
        return "Not measured"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        if unit == "count":
            formatted = f"{value:,.0f}"
        else:
            formatted = f"{value:,.2f}"
        return f"{formatted} {unit}".strip()
    return str(value)


def _html(value: Any) -> str:
    return escape(str(value if value is not None else ""))


def _citations_html(citations: list[dict[str, Any]]) -> str:
    if not citations:
        return "<p>No field-level citations were returned.</p>"
    items = []
    for citation in citations:
        validity = "Valid quote" if citation.get("valid") else "Invalid quote"
        items.append(
            "<li>"
            f"<b>{_html(validity)} — {_html(citation.get('field'))}</b>, "
            f"page {_html(citation.get('page', 'unknown'))}, node {_html(citation.get('source_node_id'))}: "
            f"<q>{_html(citation.get('verbatim_quote'))}</q>"
            "</li>"
        )
    return f"<ol>{''.join(items)}</ol>"


def _confusion_matrix_html(title: str, data: dict[str, Any] | None, note: str) -> str:
    if not data:
        return ""
    gold_labels = data.get("gold_labels") or []
    predicted_labels = data.get("predicted_labels") or []
    matrix = data.get("matrix") or {}
    headers = "".join(f"<th>{_html(label)}</th>" for label in predicted_labels)
    rows = "".join(
        f"<tr><th>{_html(gold_label)}</th>"
        + "".join(
            f"<td>{int((matrix.get(gold_label) or {}).get(predicted_label, 0))}</td>"
            for predicted_label in predicted_labels
        )
        + "</tr>"
        for gold_label in gold_labels
    )
    return (
        f"<h3>{_html(title)}</h3><p class='muted'>{_html(note)}</p>"
        "<div class='table-scroll'><table><thead><tr>"
        f"<th>Gold \\ Predicted</th>{headers}</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def _numeric_diagnostics_html(diagnostics: dict[str, Any] | None) -> str:
    if not diagnostics:
        return ""
    model_output = diagnostics.get("model_output") or {}
    postprocessed = diagnostics.get("postprocessed") or {}
    fields = ("order_amount", "amount_unit", "currency_code", "amount_qualifier", "duration_value", "duration_unit")
    rows = "".join(
        f"<tr><th>{_html(field)}</th><td>{_html(model_output.get(field))}</td>"
        f"<td>{_html(postprocessed.get(field))}</td></tr>"
        for field in fields
    )
    hints = diagnostics.get("regex_hints") or {}
    attempts = diagnostics.get("attempts") or []
    attempt_rows = "".join(
        "<tr>"
        f"<td>{_html(attempt.get('call_kind'))}</td>"
        f"<td>{_html((attempt.get('model_output') or {}).get('order_amount'))} / "
        f"{_html((attempt.get('model_output') or {}).get('duration_value'))} "
        f"{_html((attempt.get('model_output') or {}).get('duration_unit'))}</td>"
        f"<td>{_html(_native_contract_text(attempt.get('postprocessed') or {}))}; "
        f"{_html((attempt.get('postprocessed') or {}).get('execution_months'))} months</td>"
        "</tr>"
        for attempt in attempts
    )
    hint_sections = []
    for key, label in (("amount", "Amount hints"), ("duration", "Duration hints")):
        passages = hints.get(key) or []
        if passages:
            hint_sections.append(
                f"<h5>{_html(label)}</h5><ul>" + "".join(f"<li>{_html(passage)}</li>" for passage in passages) + "</ul>"
            )
    return (
        "<h4>Numeric extraction diagnostics</h4>"
        "<div class='table-scroll'><table><thead><tr><th>Field</th><th>Raw model</th><th>Post-processed</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
        + (
            "<h5>Extraction attempts</h5><div class='table-scroll'><table><thead><tr>"
            "<th>Call</th><th>Raw model amount / duration</th><th>Post-processed native amount / months</th>"
            f"</tr></thead><tbody>{attempt_rows}</tbody></table></div>" if attempt_rows else ""
        )
        + ("".join(hint_sections) or "<p>No regex numeric hints were found.</p>")
    )


def _prediction_html(prediction: dict[str, Any]) -> str:
    raw_amount = prediction.get("order_amount")
    if raw_amount is not None:
        try:
            raw_amount = f"{float(raw_amount):.2f}"
        except (TypeError, ValueError):
            raw_amount = str(raw_amount)
    amount = " / ".join(
        str(value) for value in (
            raw_amount,
            prediction.get("amount_qualifier"),
            prediction.get("amount_unit"),
            prediction.get("currency_code"),
        ) if value is not None
    ) or "Not extracted"
    duration = " / ".join(
        str(value) for value in (
            prediction.get("duration_value"),
            prediction.get("duration_unit"),
        ) if value is not None
    ) or "Not extracted"
    telemetry = prediction.get("telemetry", {})
    response_rows = "".join(
        "<tr>"
        f"<td>{_html(call.get('call_kind'))}</td>"
        f"<td>{_html(call.get('done_reason') or 'not supplied')}</td>"
        f"<td>{_html(_display_value(call.get('latency_seconds'), 's'))}</td>"
        f"<td>{_html(_display_value(call.get('prompt_eval_count'), 'tokens'))}</td>"
        f"<td>{_html(_display_value(call.get('eval_count'), 'tokens'))}</td>"
        f"<td>{_html(_display_value(call.get('model_load_seconds'), 's'))}</td>"
        f"<td>{_html(_display_value(call.get('model_prompt_eval_seconds'), 's'))}</td>"
        f"<td>{_html(_display_value(call.get('model_eval_seconds'), 's'))}</td>"
        f"<td>{_html(_display_value(call.get('structured_response_valid')))}</td>"
        "</tr>"
        for call in telemetry.get("model_response_records", [])
    )
    if not response_rows:
        response_rows = "<tr><td colspan='9'>No model response telemetry recorded.</td></tr>"
    return (
        "<details class='prediction'><summary>"
        f"<b>{_html(prediction.get('symbol'))} ({_html(prediction.get('seq_id'))})</b> — "
        f"{_html(prediction.get('status'))}; event: {_html(prediction.get('event'))}"
        "</summary>"
        "<div class='prediction-body'>"
        "<table><tbody>"
        f"<tr><th>Role / stage</th><td>{_html(prediction.get('role'))} / {_html(prediction.get('stage'))}</td></tr>"
        f"<tr><th>Reported amount (raw)</th><td>{_html(amount)}</td></tr>"
        f"<tr><th>Execution duration (raw)</th><td>{_html(duration)}</td></tr>"
        f"<tr><th>Contract amount (native)</th><td>{_html(_native_contract_text(prediction))}</td></tr>"
        f"<tr><th>INR estimate (FX) / duration</th><td>{_html(_inr_estimate_text(prediction))}; {_html(prediction.get('execution_months'))} months</td></tr>"
        f"<tr><th>Currency, price, quantity, capacity, tenure</th><td>{_html(prediction.get('currency'))}; {_html(prediction.get('unit_price'))}; {_html(prediction.get('order_quantity'))}; {_html(prediction.get('capacity'))}; {_html(prediction.get('contract_period'))}</td></tr>"
        f"<tr><th>Review / conflicts</th><td>{_html(prediction.get('review_needed'))}; {_html(', '.join(prediction.get('conflicting_fields', [])))}</td></tr>"
        f"<tr><th>Evidence volume</th><td>{_html(telemetry.get('initial_evidence_nodes', 0))} nodes / {_html(telemetry.get('initial_evidence_chars', 0))} chars; targeted retrieval {_html(_display_value(telemetry.get('react_retrieval_seconds'), 's'))}</td></tr>"
        f"<tr><th>Decision note</th><td>{_html(prediction.get('decision_note'))}</td></tr>"
        "</tbody></table>"
        f"{_numeric_diagnostics_html(prediction.get('numeric_diagnostics'))}"
        "<h4>Citations</h4>"
        f"{_citations_html(prediction.get('citations', []))}"
        "<h4>Per-call model telemetry</h4>"
        "<div class='table-scroll'><table><thead><tr><th>Call type</th><th>Stop reason</th><th>Response time</th><th>Prompt tokens</th><th>Generated tokens</th><th>Model load</th><th>Prompt processing</th><th>Generation</th><th>Structured output valid</th></tr></thead>"
        f"<tbody>{response_rows}</tbody></table></div>"
        "</div></details>"
    )


def write_benchmark_html_report(
    reports_dir: Path,
    report: dict[str, Any],
    notebook_version: str,
) -> Path:
    """Write a self-contained HTML review without embedding it in the notebook."""
    run_id = str(report.get("run_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("Report run_id must contain only letters, digits, hyphens, or underscores")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", notebook_version):
        raise ValueError("notebook_version must contain only letters, digits, dots, hyphens, or underscores")
    try:
        saved_at = datetime.fromisoformat(str(report["saved_at_utc"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Report must contain a valid saved_at_utc timestamp") from exc
    if saved_at.tzinfo is None:
        raise ValueError("saved_at_utc must include a timezone")
    timestamp = saved_at.astimezone(timezone.utc).strftime("%Y%m%d_%H%M%S")
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / (
        f"Text_Vector_Graph_Comparison_{notebook_version}_{timestamp}_{run_id}.html"
    )

    methods = report.get("methods", {})
    method_order = (
        ("plain_text", "Plain text"),
        ("vector", "Vector"),
        ("graph", "Graph"),
    )
    method_summaries = {
        key: (methods.get(key, {}).get("evaluation") or {}).get("summary", {})
        for key, _ in method_order
    }
    quality_rows = []
    performance_rows = []
    resource_rows = []
    for label, key, unit, category in _COMPARISON_METRICS:
        values = "".join(
            f"<td>{_html(_display_value(method_summaries[method].get(key), unit))}</td>"
            for method, _ in method_order
        )
        row = f"<tr><th>{_html(label)}</th>{values}</tr>"
        if category == "quality":
            quality_rows.append(row)
        elif category == "resources":
            resource_rows.append(row)
        else:
            performance_rows.append(row)
    headers = "".join(f"<th>{_html(label)}</th>" for _, label in method_order)

    field_scores = report.get("field_evaluation") or {}
    field_rows = []
    all_fields = sorted({
        field for method_scores in field_scores.values()
        for field in method_scores
    })
    for field in all_fields:
        values = []
        for method_key, method_label in method_order:
            score_key = {
                "plain_text": "Text (plain)",
                "vector": "Vector DB",
                "graph": "Graph DB",
            }[method_key]
            score = field_scores.get(score_key, {}).get(field)
            if not score or score.get("accuracy_pct") is None:
                shown = "Not scored"
            else:
                shown = (
                    f"{score['accuracy_pct']:.1f}% "
                    f"({score.get('correct', 0)}/{score.get('labelled', 0)})"
                )
            values.append(f"<td>{_html(shown)}</td>")
        field_rows.append(f"<tr><th>{_html(field)}</th>{''.join(values)}</tr>")
    field_body = ''.join(field_rows) or '<tr><td colspan="4">No extra-field labels were scored.</td></tr>'
    field_table = (
        "<table><thead><tr><th>Gold-labelled field</th>" + headers + "</tr></thead>"
        f"<tbody>{field_body}</tbody></table>"
    )

    environment = report.get("environment", {})
    configuration = report.get("configuration", {})
    method_sections = []
    for method_key, label in method_order:
        method = methods.get(method_key, {})
        predictions = method.get("predictions", [])
        evaluation = method.get("evaluation") or {}
        evaluation_summary = evaluation.get("summary") or {}
        evaluation_rows = evaluation.get("rows") or []
        runtime = method.get("runtime") or {}
        resources = runtime.get("resources", {})
        resource_errors = resources.get("errors_or_unavailable_metrics", [])
        fallback_matrices = (
            compute_confusion_matrices(evaluation_rows)
            if evaluation_rows and any(
                evaluation_summary.get(key) is None
                for key in (
                    "order_identification_confusion_matrix",
                    "value_presence_confusion_matrix",
                    "duration_presence_confusion_matrix",
                )
            )
            else {}
        )
        confusion_matrices = (
            _confusion_matrix_html(
                "Order identification matrix",
                evaluation_summary.get("order_identification_confusion_matrix")
                or fallback_matrices.get("order_identification_confusion_matrix"),
                "Compares gold new-order vs non-order filings. Technical failures or missing predictions are unclassified.",
            )
            + _confusion_matrix_html(
                "Order-value presence matrix",
                evaluation_summary.get("value_presence_confusion_matrix")
                or fallback_matrices.get("value_presence_confusion_matrix"),
                "Restricted to gold new-order rows. Measures whether an amount was present, not numeric value accuracy.",
            )
            + _confusion_matrix_html(
                "Execution-duration presence matrix",
                evaluation_summary.get("duration_presence_confusion_matrix")
                or fallback_matrices.get("duration_presence_confusion_matrix"),
                "Restricted to gold new-order rows. Measures whether a duration was present, not numeric month correctness.",
            )
        )
        method_sections.append(
            f"<section><h2>{_html(label)} method</h2>"
            f"<p>Processing time: {_html(_display_value(runtime.get('processing_seconds'), 's'))}; "
            f"resource sampling overhead: {_html(_display_value(runtime.get('resource_monitor_overhead_seconds'), 's'))}; "
            f"resource samples: {_html(resources.get('sample_count', 0))}. "
            f"Python RSS peak: {_html(_display_value(resources.get('process_peak_rss_mib'), 'MiB'))}; "
            f"Ollama RSS peak: {_html(_display_value(resources.get('ollama_process_peak_rss_mib'), 'MiB'))}.</p>"
            + (
                "<p class='muted'>Resource collection notes: "
                + _html("; ".join(resource_errors))
                + "</p>" if resource_errors else ""
            )
            + confusion_matrices
            + "".join(_prediction_html(row) for row in predictions)
            + "</section>"
        )

    filing_count = len(report.get("filings", []))
    html = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>Text, Vector and Graph Comparison — {_html(notebook_version)}</title>"
        "<style>"
        "body{font:15px/1.5 Segoe UI,Arial,sans-serif;max-width:1200px;margin:32px auto;padding:0 20px;color:#17212b;background:#fff}"
        "h1,h2,h3{line-height:1.2}h1{margin-bottom:4px}h2{margin-top:32px}h3{margin-top:24px}"
        "table{border-collapse:collapse;width:100%;margin:12px 0 24px}th,td{border:1px solid #c9d2dc;padding:8px;text-align:left;vertical-align:top}"
        "thead th{background:#edf2f7}tbody th{width:260px;background:#f7f9fb}"
        ".notice{padding:12px;border-left:4px solid #1769aa;background:#eef6ff}"
        ".meta{color:#455468}.muted{color:#596579;font-size:.92em}"
        ".prediction{border:1px solid #c9d2dc;border-radius:6px;margin:10px 0;background:#fbfcfe}"
        ".prediction summary{padding:10px;cursor:pointer}.prediction-body{padding:0 12px 12px}"
        ".table-scroll{overflow-x:auto}.table-scroll table{min-width:900px}"
        "blockquote{margin:8px 0;padding:8px 12px;border-left:3px solid #9aa8b6;background:#f6f8fa}"
        "@media print{body{max-width:none;margin:0}.prediction{break-inside:avoid}details:not([open])>*:not(summary){display:block}}"
        "</style></head><body>"
        "<header><h1>Text, Vector and Graph Comparison</h1>"
        f"<p class='meta'>Notebook version: <b>{_html(notebook_version)}</b> · "
        f"Run: <code>{_html(run_id)}</code> · Saved: {_html(report.get('saved_at_utc'))} · "
        f"Filings in run: {filing_count}</p></header>"
        "<p class='notice'><b>Review principle:</b> response quality and source evidence are primary. "
        "Latency, token throughput, retrieval effort, and hardware use are supporting trade-offs; "
        "this report does not name a fastest method as the winner.</p>"
        "<h2>Quality comparison</h2>"
        f"<table><thead><tr><th>Quality metric</th>{headers}</tr></thead><tbody>{''.join(quality_rows)}</tbody></table>"
        "<p class='muted'>INR value accuracy compares the converted amount with the current numeric gold key "
        "using a 0.5% relative tolerance. The key does not label source currency or amount qualifier, so this "
        "metric does not score whether an amount was reported as estimated, approximate, or a bound.</p>"
        "<p class='muted'>Retrieval Recall@k, Precision@k, and MRR are not measured without gold relevant-passage annotations "
        "and a common K. Event precision/recall measure answer classification, not retrieval. Groundedness and citation correctness "
        "are exact quote-to-source checks, not semantic entailment judgments.</p>"
        f"<h2>Manually gold-labelled extra fields</h2>{field_table}"
        "<h2>Performance comparison</h2>"
        f"<table><thead><tr><th>Runtime metric</th>{headers}</tr></thead><tbody>{''.join(performance_rows)}</tbody></table>"
        "<h2>Machine resource observations</h2>"
        f"<table><thead><tr><th>Resource metric</th>{headers}</tr></thead><tbody>{''.join(resource_rows)}</tbody></table>"
        "<h2>Run configuration and environment</h2><table><tbody>"
        f"<tr><th>Model backend / model</th><td>{_html(configuration.get('inference_backend'))} / {_html(configuration.get('model'))}</td></tr>"
        f"<tr><th>Embedding backend / model</th><td>{_html(configuration.get('embedding_backend'))} / {_html(configuration.get('embedding_model'))}</td></tr>"
        f"<tr><th>Context / batch / sample cap</th><td>{_html(configuration.get('context_tokens'))} / {_html(configuration.get('batch_size'))} / {_html(configuration.get('max_filings'))}</td></tr>"
        f"<tr><th>Platform / Python</th><td>{_html(environment.get('platform'))} / {_html(environment.get('python_version'))}</td></tr>"
        f"<tr><th>Processor / logical CPUs</th><td>{_html(environment.get('processor'))} / {_html(environment.get('logical_cpu_count'))}</td></tr>"
        f"<tr><th>Git revision / Ollama CLI</th><td>{_html(environment.get('git_revision'))} / {_html(environment.get('ollama_cli_version'))}</td></tr>"
        f"<tr><th>Gold key available</th><td>{_html(report.get('gold_key_available'))}</td></tr>"
        "</tbody></table>"
        + "".join(method_sections)
        + "</body></html>"
    )
    path.write_text(html, encoding="utf-8", newline="\n")
    return path
