"""HTML cards and tables for progress, traces and comparisons."""

from collections import Counter
from typing import Any

from html import escape

from graphdb_pipeline import config
from graphdb_pipeline.classification import convert_amount_to_inr
from graphdb_pipeline.evaluation import compute_confusion_matrices


def _format_optional(value: Any, format_spec: str) -> str:
    return "not available" if value is None else format(value, format_spec)


def format_amount(value: Any) -> str:
    """Thousands-separated number without decimals when whole, e.g. 11,000,000 or 1,234.50."""
    number = float(value)
    return f"{number:,.0f}" if number.is_integer() else f"{number:,.2f}"


def native_amount_text(amount: Any, currency: Any) -> str:
    """Native amount with its currency, e.g. '11,000,000 USD'. Never converted or summed here."""
    if amount is None or not currency:
        return "not stated"
    return f"{format_amount(amount)} {currency}"


def fx_estimated(currency_code: Any, value_inr: Any) -> bool:
    """True when the INR figure was converted from the FX table; False for INR-native or no figure."""
    return value_inr is not None and str(currency_code or "").strip().upper() != "INR"


def inr_estimate(amount: Any, currency_code: Any, filing_date: str | None) -> dict[str, Any]:
    """INR estimate of a native amount (already in units) via the classification FX table, with its FX fields."""
    outcome = convert_amount_to_inr(amount, "unit", currency_code, filing_date)
    outcome["fx_estimated"] = fx_estimated(currency_code, outcome["value_inr"])
    return outcome


def _amount_cell(amount: Any, currency: Any, estimate: dict[str, Any]) -> str:
    """Native amount and currency, then the INR estimate with fx_rate, fx_date, fx_status and fx_estimated."""
    native = escape(native_amount_text(amount, currency))
    if estimate["value_inr"] is None:
        return f"{native}<br><small>INR estimate not available; fx_status {escape(str(estimate['status']))}</small>"
    return (
        f"{native}<br>INR estimate {escape(format_amount(estimate['value_inr']))}"
        f"<br><small>fx_rate {escape(str(estimate['fx_rate']))}; fx_date {escape(str(estimate['fx_date']))}; "
        f"fx_status {escape(str(estimate['status']))}; fx_estimated: {str(estimate['fx_estimated']).lower()}</small>"
    )


def _top_failure_reasons(rows: list[dict[str, Any]], use_case_profile: bool) -> list[tuple[str, int]]:
    counts = Counter()
    for row in rows:
        is_failed = row.get("use_case_row_correct") if use_case_profile else row.get("row_correct")
        if is_failed:
            continue
        if row.get("status") not in {"ok", "needs_review"}:
            counts["Processing / extraction failure"] += 1
            continue
        if not row.get("event_correct"):
            counts["Event classification"] += 1
        if use_case_profile:
            if row.get("direction_correct") is False:
                counts["Listed-company role / direction"] += 1
            if row.get("stage_correct") is False:
                counts["Award milestone"] += 1
            if row.get("binding_status_correct") is False:
                counts["Binding status"] += 1
            if row.get("source_amount_correct") is False:
                counts["Source amount, currency, scale or qualifier"] += 1
            if row.get("months_correct") is False:
                counts["Delivery timeline"] += 1
        else:
            if row.get("value_correct") is False:
                counts["Order value (amount or currency)"] += 1
            if row.get("months_correct") is False:
                counts["Delivery timeline"] += 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:3]


def _render_confusion_matrix(title: str, data: dict[str, Any] | None, note: str) -> str:
    if not data:
        return ""
    gold_labels = data.get("gold_labels") or []
    predicted_labels = data.get("predicted_labels") or []
    matrix = data.get("matrix") or {}
    headers = "".join(f"<th>{escape(label)}</th>" for label in predicted_labels)
    rows = "".join(
        f"<tr><th>{escape(gold_label)}</th>"
        + "".join(
            f"<td>{int((matrix.get(gold_label) or {}).get(predicted_label, 0))}</td>"
            for predicted_label in predicted_labels
        )
        + "</tr>"
        for gold_label in gold_labels
    )
    return (
        f"<section><h3>{escape(title)}</h3><p>{escape(note)}</p>"
        "<table style='border-collapse:collapse;width:100%'><thead><tr>"
        f"<th>Gold \\ Predicted</th>{headers}</tr></thead><tbody>{rows}</tbody></table></section>"
    )


def _render_order_evaluation(result: dict[str, Any], filing_dates: dict[str, str | None] | None = None) -> str:
    """Render a theme-aware score dashboard with per-split results and row-level failures.

    filing_dates maps seq_id to the ISO filing date, used only for the FX lookup of non-INR amounts.
    """
    summary = result["summary"]
    passed = "var(--vscode-testing-iconPassed,#16794b)"
    failed = "var(--vscode-testing-iconFailed,#b42318)"

    rows = result["rows"]
    use_case_profile = bool(summary.get("use_case_rows"))
    effective_row_accuracy = (
        summary.get("use_case_row_accuracy_pct") if use_case_profile else summary["row_accuracy_pct"]
    )
    effective_retention = (
        summary.get("incoming_award_recall_pct") if use_case_profile else summary["real_order_retention_pct"]
    )
    review_rows = sum(row["status"] == "needs_review" for row in rows)
    technical_errors = sum(row["status"] not in {"ok", "needs_review"} for row in rows)
    wrong_answers = sum(
        row["status"] in {"ok", "needs_review"}
        and not (row.get("use_case_row_correct") if row.get("use_case_scored") else row["row_correct"])
        for row in rows
    )

    def percentage(value):
        return "not available" if value is None else f"{value:.1f}%"

    def metric(label, value, target, color, explanation, score=False):
        """Render one labeled score card, including its target and pass/fail color."""
        if value is None and target == "not measured":
            shown = "not measured"
        elif score and value is not None:
            shown = f"{value:.3f}"
        else:
            shown = percentage(value)
        return (
            "<div style='padding:12px;background:var(--vscode-editorWidget-background,#f6f8fa);"
            "border:1px solid var(--vscode-panel-border,#d0d7de);border-radius:8px'>"
            f"<small>{escape(label)}</small><br><b style='color:{color}'>{escape(shown)}</b>"
            f"<br><small>target {escape(target)}</small><br><small>{escape(explanation)}</small></div>"
        )

    def failure_reason(row):
        if row["status"] not in {"ok", "needs_review"}:
            return "Technical error."
        if not row["event_correct"]:
            return "Wrong event type."
        if row.get("use_case_scored"):
            if row.get("direction_correct") is False:
                return "Wrong listed-company direction/role."
            if row.get("stage_correct") is False:
                return "Wrong event milestone."
            if row.get("binding_status_correct") is False:
                return "Wrong binding status."
            if row.get("source_amount_correct") is False:
                return "Wrong disclosed amount, currency, scale, or qualifier."
            if row.get("months_correct") is False:
                return "Wrong delivery timeline."
            return "Wrong use-case answer."
        if row["value_correct"] is False:
            return "Wrong value."
        if row["months_correct"] is False:
            return "Wrong months."
        return "Wrong answer."

    split_row_label = "Use-case core row accuracy" if use_case_profile else "Combined row accuracy"
    split_rows = "".join(
        f"<tr><td>{code}</td><td>{stats['rows']}</td><td>{percentage(stats['event_accuracy_pct'])}</td>"
        f"<td>{percentage(stats.get('use_case_row_accuracy_pct') if use_case_profile else stats['row_accuracy_pct'])}</td>"
        f"<td>{percentage(stats.get('incoming_award_recall_pct') if use_case_profile else stats['real_order_retention_pct'])}</td></tr>"
        for code, stats in result["by_split"].items()
    )
    fallback_matrices = (
        compute_confusion_matrices(rows)
        if rows and any(
            summary.get(key) is None
            for key in (
                "order_identification_confusion_matrix",
                "value_presence_confusion_matrix",
                "duration_presence_confusion_matrix",
            )
        )
        else {}
    )
    confusion_matrices = (
        _render_confusion_matrix(
            "Order identification matrix",
            summary.get("order_identification_confusion_matrix")
            or fallback_matrices.get("order_identification_confusion_matrix"),
            "Compares gold new-order vs non-order filings. Technical failures or missing predictions are unclassified.",
        )
        + _render_confusion_matrix(
            "Order-value presence matrix",
            summary.get("value_presence_confusion_matrix")
            or fallback_matrices.get("value_presence_confusion_matrix"),
            "Restricted to gold new-order rows. Measures whether an amount was present, not numeric value accuracy.",
        )
        + _render_confusion_matrix(
            "Execution-duration presence matrix",
            summary.get("duration_presence_confusion_matrix")
            or fallback_matrices.get("duration_presence_confusion_matrix"),
            "Restricted to gold new-order rows. Measures whether a duration was present, not numeric month correctness.",
        )
    )
    failures = [
        row for row in rows
        if not (row.get("use_case_row_correct") if row.get("use_case_scored") else row["row_correct"])
    ]
    top_reasons = _top_failure_reasons(rows, use_case_profile)
    top_reasons_html = (
        "<section><h3>Top common issues</h3><ol>"
        + "".join(f"<li>{escape(reason)}: <b>{count}</b> rows</li>" for reason, count in top_reasons)
        + "</ol><small>Reasons are counted independently, so one failed filing may appear under multiple reasons.</small></section>"
        if failures and top_reasons else ""
    )

    value_mismatches = [
        row for row in rows if row.get("value_correct") is False
    ]
    filing_dates = filing_dates or {}

    def gold_estimate(row):
        return inr_estimate(row.get("gold_contract_value"), row.get("gold_currency"), filing_dates.get(row.get("seq_id")))

    def predicted_estimate(row):
        return inr_estimate(row.get("predicted_contract_value"), row.get("predicted_currency"), filing_dates.get(row.get("seq_id")))

    top_value_examples = sorted(
        value_mismatches,
        key=lambda row: (gold_estimate(row)["value_inr"] is None, -(gold_estimate(row)["value_inr"] or 0)),
    )[:5]
    top_value_examples_html = ""
    if top_value_examples:
        example_rows = []
        for row in top_value_examples:
            predicted_source = " ".join(
                str(value) for value in (
                    row.get("predicted_source_amount"), row.get("predicted_source_currency"),
                    row.get("predicted_source_scale"),
                ) if value is not None
            ) or "not extracted"
            example_rows.append(
                "<tr>"
                f"<td>{escape(str(row['symbol']))}</td>"
                f"<td>{_amount_cell(row.get('gold_contract_value'), row.get('gold_currency'), gold_estimate(row))}</td>"
                f"<td>{_amount_cell(row.get('predicted_contract_value'), row.get('predicted_currency'), predicted_estimate(row))}</td>"
                f"<td>{escape(predicted_source)}</td>"
                f"<td>{escape(str(row.get('predicted_amount_check') or 'not available'))}</td>"
                "</tr>"
            )
        top_value_examples_html = (
            "<section><h3>Top 5 real examples: largest order amounts with value mismatches</h3>"
            "<p>Ranked by the gold contract value converted to INR at the filing-date FX rate (INR-native rows need no conversion). "
            "Rows with no gold amount or no FX rate rank last. Amounts are never summed or ranked across currencies on their raw numbers. "
            "Source amount is shown to help diagnose scale/extraction issues; it is not itself gold-validated.</p>"
            "<table style='border-collapse:collapse;width:100%'><thead><tr>"
            "<th>Filing</th><th>Gold amount and INR estimate</th><th>Predicted amount and INR estimate</th><th>Extracted source amount</th><th>Amount check</th>"
            f"</tr></thead><tbody>{''.join(example_rows)}</tbody></table></section>"
        )

    def use_case_trace(row):
        if not row.get("use_case_scored"):
            return ""
        return (
            f"<p>Role: {escape(str(row.get('gold_use_case_role')))} / {escape(str(row.get('predicted_role')))}; "
            f"stage correct: {escape(str(row.get('stage_correct')))}; binding status correct: "
            f"{escape(str(row.get('binding_status_correct')))}; source amount correct: "
            f"{escape(str(row.get('source_amount_correct')))}</p>"
            f"<p>Source amount (gold / model): {escape(str(row.get('gold_source_amount')))} "
            f"{escape(str(row.get('gold_source_currency')))} {escape(str(row.get('gold_source_scale')))} / "
            f"{escape(str(row.get('predicted_source_amount')))}</p>"
        )

    failure_details = "".join(
        "<details><summary>"
        f"{escape(row['symbol'])} ({escape(row['seq_id'])}) â€” {escape(row['status'])}; "
        f"Correct answer: {escape(str(row['gold_event']))}; Model answered: {escape(str(row['predicted_event']))}</summary>"
        f"<p>{escape(failure_reason(row))}</p>"
        f"<p>{escape(row['decision_note'])}</p>"
        + use_case_trace(row)
        + f"<p>Correct amount / Model amount: {escape(native_amount_text(row.get('gold_contract_value'), row.get('gold_currency')))} / {escape(native_amount_text(row.get('predicted_contract_value'), row.get('predicted_currency')))}; "
        f"Correct months / Model months: {escape(str(row['gold_execution_months']))} / {escape(str(row['predicted_execution_months']))}</p>"
        + "".join(
            f"<blockquote><b>{escape(citation.get('field',''))} â€” {'PASS' if citation.get('valid') else 'FAIL'}</b> "
            f"p.{escape(str(citation.get('page','?')))}: {escape(citation.get('verbatim_quote',''))}</blockquote>"
            for citation in row["citations"]
        ) + "</details>"
        for row in failures
    ) or "<p>No row-level mismatches.</p>"
    row_color = (
        "var(--vscode-editor-foreground,#24292f)" if use_case_profile
        else passed if summary["row_target_met"] else failed
    )
    recall_color = (
        "var(--vscode-editor-foreground,#24292f)" if use_case_profile
        else passed if summary["retention_target_met"] else failed
    )
    quote = "not available" if summary["quote_validity_pct"] is None else f"{summary['quote_validity_pct']:.1f}% ({summary['valid_citations']}/{summary['total_citations']})"
    latency = "not available" if summary["mean_latency_seconds"] is None else f"{summary['mean_latency_seconds']:.1f}s"
    response_time = f"{float(summary.get('total_model_response_seconds', 0) or 0):.1f}s"
    use_case_metrics = ""
    if summary.get("use_case_rows"):
        use_case_metrics = (
            metric("Incoming-award precision", summary.get("incoming_award_precision_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Share of predicted incoming awards that are gold incoming-work cases.")
            + metric("Source amount accuracy", summary.get("source_amount_accuracy_pct"), "exact", "var(--vscode-editor-foreground,#24292f)", "Matches the disclosed number, currency, scale and qualifier without INR/FX conversion.")
            + metric("Direction accuracy", summary.get("direction_accuracy_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Matches the listed company's role in the transaction.")
            + metric("Milestone accuracy", summary.get("stage_accuracy_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Matches the documented award or tender/agreement stage.")
            + metric("Binding-status accuracy", summary.get("binding_status_accuracy_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Distinguishes confirmed, pending, conditional and unclear award status.")
            + metric("Conditions match", summary.get("conditions_match_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Exact normalized match for explicitly stated material conditions; qualitative review is still appropriate.")
        )
    fully_right = round(summary["rows"] * (effective_row_accuracy or 0) / 100)
    incoming_count = summary.get("incoming_award_rows", 0) if use_case_profile else summary["new_order_rows"]
    spotted = round(incoming_count * (effective_retention or 0) / 100)
    if summary["benchmark_complete"] and use_case_profile:
        plain_words = (
            f"Under the source-amount use-case criteria, {fully_right} of {summary['rows']} filings were fully correct "
            f"({percentage(effective_row_accuracy)}). Incoming-award recall was {percentage(effective_retention)} "
            f"({spotted}/{incoming_count}). No pass threshold is set for these revised metrics yet. "
            f"{review_rows} need evidence review; {technical_errors} had model, extraction, or retrieval errors; "
            f"{wrong_answers} had incorrect use-case answers."
        )
    elif summary["benchmark_complete"]:
        plain_words = (f"Out of {summary['rows']} filings checked, {fully_right} were fully correct ({summary['row_accuracy_pct']:.1f}%). The goal is at least 95%, so this goal is {'met' if summary['row_target_met'] else 'NOT met'}. Of the {summary['new_order_rows']} filings that really announced a new order, the method spotted {spotted}. The 98% goal is {'met' if summary['retention_target_met'] else 'NOT met'}. {review_rows} need evidence review; {technical_errors} had model, extraction, or retrieval errors; {wrong_answers} had incorrect extracted answers.")
    else:
        plain_words = (f"This is a partial test run: {len(summary['missing_manifest_predictions'])} filings were not processed. Unprocessed filings count as wrong, so the percentages must not be judged and no goals can be called met or missed. Of the incoming-work rows, the method spotted {spotted}.")
    glossary = ("<details><summary>Glossary</summary><ul><li><b>Filing:</b> a company announcement sent to the exchange.</li>"
                "<li><b>Answer key (gold):</b> the independently checked correct answer.</li>"
                "<li><b>Event:</b> the kind of announcement: new_order (the company won a new order or contract), results_or_order_book (quarterly results or a general order-book update), or other (anything else).</li>"
                "<li><b>Row:</b> one filing and its answer.</li><li><b>Split d/e/f:</b> three groups checked separately.</li>"
                "<li><b>Quote validity:</b> whether cited text appears exactly in the filing.</li><li><b>Latency:</b> how long the model call took.</li></ul></details>")
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff);border:1px solid var(--vscode-panel-border,#d0d7de);"
        "border-radius:12px;padding:16px'><h2>Qualifying-order benchmark</h2>"
        f"<div style='padding:10px;background:var(--vscode-editorWidget-background,#f6f8fa);border:1px solid var(--vscode-panel-border,#d0d7de);border-radius:8px'><b>In plain words</b><p>{escape(plain_words)}</p></div>"
        f"<p>Scored rows: <b>{summary['rows']}</b>; gold new-order rows: <b>{summary['new_order_rows']}</b>. "
        f"Full-run coverage: <b>{'complete' if summary['benchmark_complete'] else 'incomplete'}</b> "
        f"({summary['manifest_predictions']}/{summary['manifest_rows']} loaded PDFs predicted). "
        f"Prediction statuses: {escape(str(summary['prediction_status_counts']))}</p>"
        f"<p>Ensemble inference: <b>{summary.get('model_call_count', 0)}</b> model calls; "
        f"<b>{escape(response_time)}</b> total response time; "
        f"<b>{summary.get('total_prompt_tokens', 0):,}</b> prompt tokens; "
        f"<b>{summary.get('total_generated_tokens', 0):,}</b> generated tokens; "
        f"<b>{summary.get('react_search_count', 0)}</b> targeted evidence searches; "
        f"<b>{summary.get('successful_model_call_count', 0)}</b> valid structured responses; "
        f"<b>{summary.get('invalid_structured_response_count', 0)}</b> invalid structured responses.</p>"
        "<div style='display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px'>"
        + metric(
            "Answer correctness",
            summary.get("answer_correctness_pct", effective_row_accuracy),
            "reported" if use_case_profile else ">=95%", row_color,
            "Requires correct direction, milestone/status, disclosed amount and delivery timeline." if use_case_profile
            else "Share of filings with event and needed details all correct.",
        )
        + metric(
            "Retrieval Recall@k", summary.get("retrieval_recall_at_k_pct"), "not measured",
            "var(--vscode-editor-foreground,#24292f)", summary.get("retrieval_metric_note", "Gold evidence labels are required."),
        )
        + metric(
            "Retrieval Precision@k", summary.get("retrieval_precision_at_k_pct"), "not measured",
            "var(--vscode-editor-foreground,#24292f)", summary.get("retrieval_metric_note", "Gold evidence labels are required."),
        )
        + metric(
            "Retrieval MRR", summary.get("retrieval_mrr"), "not measured",
            "var(--vscode-editor-foreground,#24292f)", summary.get("retrieval_metric_note", "Gold evidence labels are required."),
            score=True,
        )
        + metric(
            "Incoming-award recall" if use_case_profile else "Real-order retention",
            effective_retention, "reported" if use_case_profile else ">=98%", recall_color,
            "Share of incoming-work filings identified with role receives_work." if use_case_profile
            else "Share of real orders the method spotted.",
        )
        + metric("Event accuracy", summary["event_accuracy_pct"], "reported", "var(--vscode-editor-foreground,#24292f)", "How often it identified the right kind of event.")
        + metric("Incoming-award F1" if use_case_profile else "New-order event F1", summary.get("incoming_award_f1_pct") if use_case_profile else summary.get("event_f1_pct"), "reported", "var(--vscode-editor-foreground,#24292f)", "Balances incoming-award precision and recall." if use_case_profile else "Balances new-order precision and recall.")
        + metric("Legacy INR value accuracy on new orders", summary["new_order_value_accuracy_pct"], "within 0.5%", "var(--vscode-editor-foreground,#24292f)", "Historical INR-normalized score; source currency and qualifier are not scored.")
        + metric("Months accuracy on new orders", summary["new_order_months_accuracy_pct"], "within 0.51", "var(--vscode-editor-foreground,#24292f)", "How often the execution time was close enough.")
        + metric("Groundedness proxy (exact quote/source match)", summary.get("groundedness_proxy_pct"), "diagnostic", "var(--vscode-editor-foreground,#24292f)", "Exact quote match only; does not judge semantic entailment.")
        + metric("Citation correctness (exact quote/source match)", summary.get("citation_correctness_pct"), "diagnostic", "var(--vscode-editor-foreground,#24292f)", "Checks source text, not whether the quote supports its cited field.")
        + use_case_metrics
        + "</div><h3>Results by split</h3><table style='border-collapse:collapse;width:100%'><thead><tr>"
        f"<th>Split</th><th>Rows</th><th>Event accuracy</th><th>{escape(split_row_label)}</th><th>{'Incoming-award recall' if use_case_profile else 'Order retention'}</th>"
        f"</tr></thead><tbody>{split_rows}</tbody></table>"
        f"{confusion_matrices}"
        f"<p>Exact-quote validity: <b>{escape(quote)}</b> (grounding diagnostic, not semantic accuracy). "
        f"Mean per-filing model response: <b>{escape(latency)}</b>. Extraction/model/retrieval errors count as misses "
        "when their gold row is scored; excluded malformed PDFs remain separate.</p>"
        "<p>Retrieval Recall@k, Precision@k, and MRR are not measured without gold relevant-passage annotations and a common K. "
        "Groundedness and citation correctness are exact quote-to-source checks, not semantic entailment judgments.</p>"
        "<p>Needs-review status is reported separately from extraction accuracy: a structured event and its values "
        "are scored even when its event citation needs human review. Technical failures remain misses.</p>"
        f"<p>{'Use-case row scoring is active: event direction, milestone, binding status, disclosed amount fields and delivery timeline determine the core score.' if use_case_profile else 'The current row score is legacy: event must match and INR value plus execution months are required for new-order rows.'} "
        "The INR-value metric remains historical and does not establish whether source currency, scale, or qualifier were captured. "
        "Use-case amount scoring compares the source number/currency/scale/qualifier with no INR conversion and no amount-citation gate. "
        "Quote validity is a diagnostic, not task accuracy or retrieval recall.</p>"
        + top_reasons_html + top_value_examples_html
        + glossary + f"<h3>Filings the method got wrong ({len(failures)})</h3>{failure_details}</section>"
    )



def _render_order_progress(index: int, total: int, document: dict[str, str], status: str, detail: str = "") -> str:
    """Render the theme-aware live progress card for the filing currently being processed."""
    percent = 100 * index / total if total else 0
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff);border:1px solid var(--vscode-panel-border,#d0d7de);"
        "border-radius:10px;padding:14px;margin:10px 0'>"
        f"<b>Filing {index}/{total}:</b> {escape(document['symbol'])} ({escape(document['seq_id'])})"
        f" &middot; {escape(status)}<br><span style='color:var(--vscode-descriptionForeground,#57606a)'>{escape(detail)}</span>"
        "<div style='height:8px;background:var(--vscode-input-background,#eaeef2);border-radius:6px;margin-top:8px'>"
        f"<div style='height:8px;width:{percent:.1f}%;background:var(--vscode-progressBar-background,#0969da);border-radius:6px'></div></div></section>"
    )



def _render_order_predictions(rows: list[dict[str, Any]]) -> str:
    """Render collapsible per-filing decisions and their exact-quote evidence."""
    if not rows:
        return "<p>No per-filing predictions to display.</p>"
    cards = []
    for row in rows:
        status = row.get("status", "unknown")
        status_color = (
            "var(--vscode-testing-iconPassed,#16794b)"
            if status == "ok" else "var(--vscode-editorWarning-foreground,#9a6700)"
        )
        citations = "".join(
            "<li>"
            f"<b style='color:{'var(--vscode-testing-iconPassed,#16794b)' if item.get('valid') else 'var(--vscode-testing-iconFailed,#b42318)'}'>"
            f"{'PASS' if item.get('valid') else 'FAIL'}</b> {escape(item.get('field',''))}, "
            f"p.{escape(str(item.get('page','?')))}: "
            f"<q>{escape(item.get('verbatim_quote',''))}</q></li>"
            for item in row.get("citations", [])
        ) or "<li>No field-level quotes returned.</li>"
        warning = row.get("stage_warning")
        warning_html = (
            f"<p style='color:var(--vscode-editorWarning-foreground,#9a6700)'>"
            f"Stage note: {escape(str(warning))}</p>"
            if warning else ""
        )
        telemetry = row.get("telemetry", {})
        model_usage = (
            f"<p>Model response: {float(telemetry.get('latency_seconds', 0) or 0):.1f}s across "
            f"{int(telemetry.get('model_call_attempts', telemetry.get('attempts', 1)) or 1)} attempts, "
            f"{int(telemetry.get('model_response_count', 0) or 0)} responses, "
            f"{int(telemetry.get('successful_model_call_count', 0) or 0)} valid structured; "
            f"{int(telemetry.get('invalid_structured_response_count', 0) or 0)} invalid; "
            f"prompt tokens: {int(telemetry.get('prompt_eval_count', 0) or 0):,}; "
            f"generated tokens: {int(telemetry.get('eval_count', 0) or 0):,}; "
            f"prompt/generation throughput: {_format_optional(telemetry.get('prompt_tokens_per_second'), ',.1f')} / "
            f"{_format_optional(telemetry.get('generated_tokens_per_second'), ',.1f')} tok/s; "
            f"Ollama load/prompt/generation: {_format_optional(telemetry.get('model_load_seconds'), '.2f')} / "
            f"{_format_optional(telemetry.get('model_prompt_eval_seconds'), '.2f')} / "
            f"{_format_optional(telemetry.get('model_eval_seconds'), '.2f')} s; "
            f"evidence: {int(telemetry.get('initial_evidence_nodes', 0) or 0)} nodes / "
            f"{int(telemetry.get('initial_evidence_chars', 0) or 0):,} chars; "
            f"valid/invalid citations: {int(telemetry.get('citations_valid', 0) or 0)} / "
            f"{int(telemetry.get('citations_invalid', 0) or 0)}; "
            f"targeted searches: {int(telemetry.get('react_searches', 0) or 0)} "
            f"({int(telemetry.get('react_evidence_nodes', 0) or 0)} passage"
            f"{'s' if int(telemetry.get('react_evidence_nodes', 0) or 0) != 1 else ''}, "
            f"{int(telemetry.get('react_evidence_chars', 0) or 0):,} chars).</p>"
        )
        ensemble_note = (
            f"<p>Ensemble fields needing review: {escape(', '.join(row.get('conflicting_fields', [])))}</p>"
            if row.get("review_needed") and row.get("conflicting_fields") else ""
        )
        event_review_note = (
            "<p>Review reason: missing a valid event-field citation.</p>"
            if status == "needs_review" and "event" in row.get("uncited_claims", []) else ""
        )
        cards.append(
            "<details style='margin:8px 0;padding:10px;border:1px solid var(--vscode-panel-border,#d0d7de);"
            "border-radius:8px;background:var(--vscode-editorWidget-background,#fff)'>"
            f"<summary><b>{escape(row.get('symbol','?'))} ({escape(row.get('seq_id','?'))})</b> â€” "
            f"<span style='color:{status_color}'>{escape(status)}</span> â€” "
            f"{escape(str(row.get('event')))} | {_amount_trace_label(row)} | "
            f"{escape(str(row.get('execution_months')))} months"
            f"{_contract_trace_labels(row)}"
            f"{_amount_qualifier_trace_label(row)}</summary>"
            f"<p>{escape(str(row.get('decision_note', row.get('error',''))))}</p>{warning_html}"
            f"{event_review_note}{ensemble_note}{model_usage}"
            f"<p>{escape(_reported_extra_fields(row))}</p>"
            f"<ol>{citations}</ol></details>"
        )
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff)'><h3>Per-filing traces "
        "(expand a row to inspect the model decision and cited passages)</h3>"
        + "".join(cards) + "</section>"
    )



def _render_vector_run_progress(index: int, total: int, document: dict[str, str], status: str, detail: str = "") -> str:
    """Render a theme-aware progress card for the vector baseline."""
    percent = 100 * index / total if total else 0
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff);border:1px solid var(--vscode-panel-border,#d0d7de);"
        "border-radius:10px;padding:14px;margin:10px 0'>"
        f"<b>Vector filing {index}/{total}:</b> {escape(document['symbol'])} ({escape(document['seq_id'])})"
        f" &middot; {escape(status)}<br><span>{escape(detail)}</span></section>"
    )



def _amount_trace_label(row: dict[str, Any]) -> str:
    amount = row.get("order_amount")
    unit = row.get("amount_unit")
    qualifier = row.get("amount_qualifier")
    if amount is not None:
        formatted_amount = str(amount)
        currency = row.get("currency_code") or row.get("currency")
        label = f"reported amount {formatted_amount} {currency or ''} {unit or ''}".strip()
    else:
        label = "no single amount" if qualifier == "range" else "no numeric amount"
    return escape(label)


def _amount_qualifier_trace_label(row: dict[str, Any]) -> str:
    qualifier = row.get("amount_qualifier")
    return f" | ({escape(qualifier.replace('_', ' '))})" if qualifier else ""


def _contract_trace_labels(row: dict[str, Any]) -> str:
    labels = [("contract period", row.get("contract_period") or "not stated")]
    labels.extend(
        (label, row[field])
        for field, label in (("capacity", "capacity"), ("order_quantity", "order quantity"))
        if row.get(field) is not None
    )
    return "".join(f" | {label}: {escape(str(value))}" for label, value in labels)


def _reported_extra_fields(row: dict[str, Any]) -> str:
    fields = ("capacity", "currency", "unit_price", "order_quantity", "contract_period")
    return " | ".join(f"{field}: {row[field]}" for field in fields if row.get(field) is not None)


def _render_vector_prediction_traces(rows: list[dict[str, Any]]) -> str:
    """Render collapsible vector decisions with their exact-quote citations."""
    cards = []
    for row in rows:
        telemetry = row.get("telemetry", {})
        citations = "".join(
            f"<li>{'PASS' if item.get('valid') else 'FAIL'} {escape(item.get('field', ''))}, "
            f"p.{escape(str(item.get('page', '?')))}: "
            f"<q>{escape(item.get('verbatim_quote', ''))}</q></li>"
            for item in row.get("citations", [])
        ) or "<li>No citations returned.</li>"
        detail = escape(str(row.get("decision_note", row.get("error", ""))))
        usage = (
            f"<p>Model response: {float(telemetry.get('latency_seconds', 0) or 0):.1f}s across "
            f"{int(telemetry.get('model_call_attempts', telemetry.get('attempts', 1)) or 1)} attempts, "
            f"{int(telemetry.get('model_response_count', 0) or 0)} responses, "
            f"{int(telemetry.get('successful_model_call_count', 0) or 0)} valid structured; "
            f"{int(telemetry.get('invalid_structured_response_count', 0) or 0)} invalid; "
            f"prompt tokens: {int(telemetry.get('prompt_eval_count', 0) or 0):,}; "
            f"generated tokens: {int(telemetry.get('eval_count', 0) or 0):,}; "
            f"prompt/generation throughput: {_format_optional(telemetry.get('prompt_tokens_per_second'), ',.1f')} / "
            f"{_format_optional(telemetry.get('generated_tokens_per_second'), ',.1f')} tok/s; "
            f"Ollama load/prompt/generation: {_format_optional(telemetry.get('model_load_seconds'), '.2f')} / "
            f"{_format_optional(telemetry.get('model_prompt_eval_seconds'), '.2f')} / "
            f"{_format_optional(telemetry.get('model_eval_seconds'), '.2f')} s; "
            f"evidence: {int(telemetry.get('initial_evidence_nodes', 0) or 0)} nodes / "
            f"{int(telemetry.get('initial_evidence_chars', 0) or 0):,} chars; "
            f"valid/invalid citations: {int(telemetry.get('citations_valid', 0) or 0)} / "
            f"{int(telemetry.get('citations_invalid', 0) or 0)}; "
            f"targeted searches: {int(telemetry.get('react_searches', 0) or 0)} "
            f"({int(telemetry.get('react_evidence_nodes', 0) or 0)} passage"
            f"{'s' if int(telemetry.get('react_evidence_nodes', 0) or 0) != 1 else ''}, "
            f"{int(telemetry.get('react_evidence_chars', 0) or 0):,} chars).</p>"
        )
        conflicts = (
            f"<p>Ensemble fields needing review: {escape(', '.join(row.get('conflicting_fields', [])))}</p>"
            if row.get("review_needed") and row.get("conflicting_fields") else ""
        )
        event_review_note = (
            "<p>Review reason: missing a valid event-field citation.</p>"
            if row.get("status") == "needs_review" and "event" in row.get("uncited_claims", []) else ""
        )
        cards.append(
            "<details style='margin:8px 0;padding:10px;border:1px solid var(--vscode-panel-border,#d0d7de)'>"
            f"<summary>{escape(row.get('symbol', '?'))} ({escape(row.get('seq_id', '?'))}) - "
            f"{escape(row.get('status', 'unknown'))} | {escape(str(row.get('event')))} | "
            f"{_amount_trace_label(row)} | {escape(str(row.get('execution_months')))} months"
            f"{_contract_trace_labels(row)}"
            f"{_amount_qualifier_trace_label(row)}</summary>"
            f"<p>{detail}</p>{event_review_note}{conflicts}{usage}"
            f"<p>{escape(_reported_extra_fields(row))}</p><ol>{citations}</ol></details>"
        )
    return "<section style='color:var(--vscode-editor-foreground,#24292f)'>" + "".join(cards) + "</section>"



def _render_retrieval_comparison(results: list[tuple[str, str, dict[str, Any]]]) -> str:
    """Render quality first, with model and retrieval performance as supporting context."""
    columns = [
        ("Rows scored", "rows", "count", "How many filings were checked."),
        ("Answer correctness", "answer_correctness_pct", "percent", "Task-specific fully correct row accuracy; uses source-amount use-case scoring when available."),
        ("Retrieval Recall@k", "retrieval_recall_at_k_pct", "percent", "Not measured: no gold relevant-passage annotations or common K."),
        ("Retrieval Precision@k", "retrieval_precision_at_k_pct", "percent", "Not measured: no gold relevant-passage annotations or common K."),
        ("Retrieval MRR", "retrieval_mrr", "score", "Not measured: no gold relevant-passage annotations or common K."),
        ("Combined row accuracy", "row_accuracy_pct", "percent", "How often the event and needed details were all right."),
        ("New-order precision", "event_precision_pct", "percent", "Share of predicted new orders that were real orders."),
        ("New-order recall", "event_recall_pct", "percent", "Share of real new orders that were found."),
        ("New-order F1", "event_f1_pct", "percent", "Harmonic mean of new-order precision and recall."),
        ("Real-order retention", "real_order_retention_pct", "percent", "How many real new orders were spotted."),
        ("New-order value accuracy", "new_order_value_accuracy_pct", "percent", "How often the amount was close enough."),
        ("Execution-month accuracy", "new_order_months_accuracy_pct", "percent", "How often the timeline was close enough."),
        ("Groundedness proxy (exact quote/source match)", "groundedness_proxy_pct", "percent", "Checks exact quoted text against its source; not semantic entailment."),
        ("Citation correctness (exact quote/source match)", "citation_correctness_pct", "percent", "Checks exact quoted text against its source; not whether it supports the cited field."),
        ("Exact-quote validity", "quote_validity_pct", "percent", "Whether cited words appear in the filing."),
        ("Cited-field coverage", "citation_field_coverage_pct", "percent", "Average share of cited fields with a valid source quote."),
        ("Needs review", "needs_review_pct", "percent", "Share of predictions that need a human evidence check."),
        ("Mean model latency", "mean_latency_seconds", "seconds", "Average time for a model response."),
        ("Prompt tokens / second", "prompt_tokens_per_second", "rate", "Ollama prompt-processing throughput."),
        ("Generated tokens / second", "generated_tokens_per_second", "rate", "Ollama generation throughput."),
        ("Model calls attempted", "attempted_model_call_count", "count", "Includes failed calls; compare with successful responses."),
        ("Invalid structured responses", "invalid_structured_response_count", "count", "Model returned content that did not pass JSON/schema validation."),
        ("Model calls successful", "successful_model_call_count", "count", "Structured model responses returned."),
        ("Targeted evidence searches", "react_search_count", "count", "ReAct evidence searches used after disagreement or invalid citations."),
        ("Retrieval time total", "total_retrieval_seconds", "seconds", "Initial PDF extraction or method-specific retrieval time."),
        ("React retrieval time", "total_react_retrieval_seconds", "seconds", "Time spent retrieving targeted follow-up evidence."),
        ("Evidence chars sent", "total_initial_evidence_chars", "count", "Initial evidence volume before targeted follow-up."),
        ("Baseline processing time", "method_wall_clock_seconds", "seconds", "Wall time for this baseline, excluding initial/final resource sampling."),
        ("Resource monitoring overhead", "resource_monitor_overhead_seconds", "seconds", "Time spent starting/stopping resource sampling; excluded from baseline processing time."),
        ("Peak process RAM", "process_peak_rss_mib", "mib", "Highest sampled memory use of the benchmark Python process."),
        ("Peak Ollama RAM", "ollama_process_peak_rss_mib", "mib", "Highest sampled combined RSS of processes whose name contains Ollama."),
        ("Avg Ollama CPU", "ollama_process_avg_cpu_pct", "percent", "Mean CPU utilization reported for sampled Ollama processes."),
        ("Peak GPU memory", "gpu_peak_memory_used_mib", "mib", "Highest sampled system-wide GPU memory use on one device."),
        ("Average GPU utilization", "gpu_avg_utilization_pct", "percent", "Mean sampled utilization; it may include other GPU processes."),
        ("GPU resource samples", "gpu_resource_sample_count", "count", "Number of GPU measurements; zero means unavailable, not zero utilization."),
        ("Benchmark complete", "benchmark_complete", "boolean", "Whether every expected filing was processed."),
    ]
    names = [name for name, _, _ in results]
    summaries = {name: result["summary"] for name, _, result in results}
    body = []
    for label, key, kind, meaning in columns:
        cells_html = []
        for name in names:
            value = summaries[name].get(key)
            if value is None:
                shown = "Not measured"
            elif kind == "percent":
                shown = f"{value:.1f}%"
            elif kind == "seconds":
                shown = f"{value:.2f} s"
            elif kind == "rate":
                shown = f"{value:,.1f} tok/s"
            elif kind == "score":
                shown = f"{value:.3f}"
            elif kind == "mib":
                shown = f"{value:,.0f} MiB"
            elif kind == "boolean":
                shown = "yes" if value else "no"
            else:
                shown = str(value)
            cells_html.append(f"<td>{escape(shown)}</td>")
        body.append(f"<tr><th>{escape(label)}</th>{''.join(cells_html)}<td>{escape(meaning)}</td></tr>")

    if not all(summaries[name].get("benchmark_complete") for name in names):
        verdict = "Diagnostic only: at least one run is incomplete. Do not rank solution quality until all methods have been evaluated on the same gold-labelled filings."
    else:
        verdict = (
            "Compare quality measures first: combined correctness, new-order precision/recall, "
            "field extraction, and evidence support. Read response time, token rate, and system resources "
            "as trade-offs; execution speed alone does not determine the preferred solution."
        )
    headers = "".join(f"<th>{escape(label)}</th>" for _, label, _ in results)
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff)'>"
        "<h2>Plain text vs Vector DB vs Graph DB: evaluation results</h2>"
        "<p>Same PDFs, gold key, local decision model, prompt, and response schema; only how evidence reaches the model differs "
        "(whole text vs vector retrieval vs graph retrieval). Plain text uses a larger context window by design. "
        "Quality is the primary comparison; latency, token throughput, retrieval effort, and hardware use are supporting trade-offs. "
        "Targets: combined row accuracy &gt;=95%; real-order retention &gt;=98%.</p>"
        "<p>Retrieval Recall@k, Precision@k, and MRR are not measured until gold relevant-passage annotations and a common K are supplied. "
        "Event precision/recall are answer-classification metrics, not retrieval metrics. Groundedness and citation correctness here are "
        "exact quote-to-source checks, not semantic entailment judgments.</p>"
        f"<p><b>In plain words:</b> {escape(verdict)}</p>"
        f"<table style='border-collapse:collapse;width:100%'><thead><tr><th>Metric</th>{headers}"
        "<th>What it means</th></tr></thead><tbody>"
        + "".join(body) + "</tbody></table></section>"
    )



def _resource_stats(predictions: list[dict[str, Any]], result: dict[str, Any]) -> dict[str, Any]:
    """Average token use and time per filing from each prediction's telemetry (model-called filings only)."""
    called = [
        row["telemetry"] for row in predictions
        if row.get("telemetry", {}).get("latency_seconds") is not None
    ]
    n = len(called)
    prompt = [t.get("prompt_eval_count", 0) or 0 for t in called]
    output = [t.get("eval_count", 0) or 0 for t in called]
    model_s = [t["latency_seconds"] for t in called]
    retrieval_s = [t.get("retrieval_seconds", 0.0) or 0.0 for t in called]
    total_tokens, total_seconds = sum(prompt) + sum(output), sum(model_s) + sum(retrieval_s)
    correct = sum(1 for row in result["rows"] if row["row_correct"])
    avg = lambda values: sum(values) / n if n else None
    return {
        "filings_with_model_call": n,
        "avg_input_tokens": avg(prompt),
        "avg_output_tokens": avg(output),
        "avg_total_tokens": total_tokens / n if n else None,
        "avg_model_seconds": avg(model_s),
        "avg_retrieval_seconds": avg(retrieval_s),
        "avg_end_to_end_seconds": total_seconds / n if n else None,
        "total_minutes": total_seconds / 60 if n else None,
        "tokens_per_correct": total_tokens / correct if correct else None,
        "seconds_per_correct": total_seconds / correct if correct else None,
    }



def _render_cost_comparison(results: list[tuple[str, str, dict[str, Any]]], predictions_by_method: dict[str, list[dict[str, Any]]]) -> str:
    """Compare token use and time per method, with change versus plain text and an optimisation verdict."""
    stats = {name: _resource_stats(predictions_by_method[name], result) for name, _, result in results}
    summaries = {name: result["summary"] for name, _, result in results}
    names = [name for name, _, _ in results]
    base = names[0]
    rows_spec = [
        ("Filings sent to the model", "filings_with_model_call", "{:,.0f}", False, "Filings that reached the model; failed reads are excluded from the averages below."),
        ("Avg input tokens / filing", "avg_input_tokens", "{:,.0f}", True, "Text the model had to read (Ollama prompt tokens)."),
        ("Avg output tokens / filing", "avg_output_tokens", "{:,.0f}", True, "Text the model wrote back."),
        ("Avg total tokens / filing", "avg_total_tokens", "{:,.0f}", True, "Input plus output: the compute cost of one decision."),
        ("Avg model time / filing", "avg_model_seconds", "{:.2f} s", True, "Time the model spent answering."),
        ("Avg retrieval / extraction time / filing", "avg_retrieval_seconds", "{:.3f} s", True, "Time to find the evidence (search) or read the PDF (plain text)."),
        ("Avg end-to-end time / filing", "avg_end_to_end_seconds", "{:.2f} s", True, "Model time plus retrieval or extraction time."),
        ("Total time for the whole run", "total_minutes", "{:.1f} min", True, "End-to-end time summed over all filings that were run."),
        ("Tokens per fully correct filing", "tokens_per_correct", "{:,.0f}", True, "Total tokens spent divided by filings fully right: cost of each correct answer."),
        ("Time per fully correct filing", "seconds_per_correct", "{:.1f} s", True, "Total time divided by filings fully right."),
    ]
    body = []
    for label, key, fmt, compare, meaning in rows_spec:
        cells_html = []
        for name in names:
            value = stats[name][key]
            if value is None:
                shown = "Not enough data"
            else:
                shown = fmt.format(value)
                reference = stats[base][key]
                if compare and name != base and reference:
                    shown += f" ({100 * (value - reference) / reference:+.0f}% vs plain text)"
            cells_html.append(f"<td>{escape(shown)}</td>")
        body.append(f"<tr><th>{escape(label)}</th>{''.join(cells_html)}<td>{escape(meaning)}</td></tr>")

    complete = all(summaries[name].get("benchmark_complete") for name in names)
    lines = []
    for name in names[1:]:
        acc_delta = None
        if summaries[name].get("row_accuracy_pct") is not None and summaries[base].get("row_accuracy_pct") is not None:
            acc_delta = summaries[name]["row_accuracy_pct"] - summaries[base]["row_accuracy_pct"]
        tok, base_tok = stats[name]["avg_total_tokens"], stats[base]["avg_total_tokens"]
        sec, base_sec = stats[name]["avg_end_to_end_seconds"], stats[base]["avg_end_to_end_seconds"]
        if None in (acc_delta, tok, base_tok, sec, base_sec) or not base_tok or not base_sec:
            lines.append(f"{name}: not enough data to judge.")
            continue
        holds, cheaper = acc_delta >= -config.EFFICIENCY_ACCURACY_TOLERANCE_PP, tok < base_tok
        if holds and cheaper:
            call = "Helps optimise: accuracy holds while it uses fewer tokens"
        elif holds:
            call = "No optimisation: accuracy holds but it does not use fewer tokens"
        elif cheaper:
            call = "Trade-off: it is cheaper but loses accuracy"
        else:
            call = "No benefit: it is less accurate and not cheaper"
        lines.append(
            f"{name}: {call} (row accuracy {acc_delta:+.1f} points, tokens {100 * (tok - base_tok) / base_tok:+.0f}%, "
            f"time {100 * (sec - base_sec) / base_sec:+.0f}% per filing versus plain text)."
        )
    prefix = "" if complete else "Diagnostic only, because at least one run is incomplete. "
    verdict = prefix + " ".join(lines)
    headers = "".join(f"<th>{escape(label)}</th>" for _, label, _ in results)
    return (
        "<section style='font-family:Segoe UI,Arial,sans-serif;color:var(--vscode-editor-foreground,#24292f);"
        "background:var(--vscode-editor-background,#fff)'>"
        "<h2>Runtime and resource profile</h2>"
        "<p>These are operational trade-offs, not a speed ranking. Interpret token and time savings only alongside "
        f"quality; \"holds accuracy\" in this diagnostic means within {config.EFFICIENCY_ACCURACY_TOLERANCE_PP:.0f} percentage points "
        "of plain text's combined row accuracy.</p>"
        f"<p><b>In plain words:</b> {escape(verdict)}</p>"
        f"<table style='border-collapse:collapse;width:100%'><thead><tr><th>Cost</th>{headers}"
        "<th>What it means</th></tr></thead><tbody>" + "".join(body) + "</tbody></table>"
        "<p><small>Not included: one-time setup that retrieval needs and plain text does not (KÃ¹zu ingestion, "
        "building the Chroma embedding index); those costs are spread over every later question. Token counts come "
        "from Ollama; a cached prompt prefix can make input counts read lower than the true prompt size. "
        "Times depend on this machine and its load.</small></p></section>"
    )



def _phase_average(predictions, key):
    values = [
        row["telemetry"][key] for row in predictions
        if isinstance(row.get("telemetry"), dict) and row["telemetry"].get(key) is not None
    ]
    return sum(values) / len(values) if values else None



def _fmt_seconds(value):
    return "not measured" if value is None else f"{value:,.2f} s"
