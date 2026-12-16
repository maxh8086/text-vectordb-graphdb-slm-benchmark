"""Run per-filing classification for plain-text, vector, and graph methods."""

from collections import Counter
from functools import wraps
from typing import Any
import time

from IPython.display import HTML
from IPython.display import display
import requests

from graphdb_pipeline import config
from graphdb_pipeline.classification import aggregate_model_response_telemetry
from graphdb_pipeline.classification import classify_order_filing
from graphdb_pipeline.execution import iter_batched
from graphdb_pipeline.graph_store import retrieve_order_evidence
from graphdb_pipeline.order_schema import native_amount
from graphdb_pipeline.pdf_parsing_v4 import extract_plain_text_pages
from graphdb_pipeline.rendering import _render_order_predictions
from graphdb_pipeline.rendering import _render_order_progress
from graphdb_pipeline.rendering import _render_vector_prediction_traces
from graphdb_pipeline.rendering import _render_vector_run_progress
from graphdb_pipeline.run_metrics import SystemResourceMonitor
from graphdb_pipeline.run_metrics import utc_now
from graphdb_pipeline.vector_store import retrieve_vector_order_evidence


baseline_run_metrics: dict[str, dict[str, Any]] = {}


def _track_method_run(method: str):
    """Capture wall time and best-effort system resource samples for one baseline."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            wall_started = time.perf_counter()
            method_started = None
            method_started_at = None
            processing_seconds = None
            monitor = SystemResourceMonitor()
            try:
                with monitor:
                    method_started = time.perf_counter()
                    method_started_at = utc_now()
                    try:
                        return function(*args, **kwargs)
                    finally:
                        processing_seconds = time.perf_counter() - method_started
            finally:
                finished_at = utc_now()
                wall_clock_seconds = time.perf_counter() - wall_started
                baseline_run_metrics[method] = {
                    "started_at_utc": method_started_at,
                    "finished_at_utc": finished_at,
                    "processing_seconds": processing_seconds,
                    "wall_clock_seconds": wall_clock_seconds,
                    "resource_monitor_overhead_seconds": (
                        max(0.0, wall_clock_seconds - processing_seconds)
                        if processing_seconds is not None else wall_clock_seconds
                    ),
                    "resources": monitor.snapshot(),
                }
        return wrapped
    return decorate


def _with_contract_value(prediction: dict[str, Any]) -> dict[str, Any]:
    """Add the native contract amount (order_amount x amount_unit, no FX; None if missing) beside value_inr."""
    prediction["contract_value"] = native_amount(prediction.get("order_amount"), prediction.get("amount_unit"))
    return prediction


def _plain_failure(document: dict[str, str], status: str, error: str, error_type: str = "", telemetry: dict | None = None) -> dict[str, Any]:
    """Build a prediction row for a filing the plain-text method could not answer."""
    row = {
        "filing_id": document["filing_id"], "split": document["split"],
        "seq_id": document["seq_id"], "symbol": document["symbol"],
        "status": status, "error": error,
        "event": None, "value_inr": None, "execution_months": None,
        "citations": [], "telemetry": telemetry or {},
    }
    if error_type:
        row["error_type"] = error_type
    return row


def _failed_inference_telemetry(exc: Exception, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    records = getattr(exc, "model_response_records", [])
    telemetry = aggregate_model_response_telemetry(records)
    telemetry.update({
        "model_call_attempts": 1,
        "model_call_count": 1,
        "attempts": 1,
        "evidence_nodes": len(evidence),
        "evidence_chars": sum(len(str(row.get("text") or "")) for row in evidence),
        "initial_evidence_nodes": len(evidence),
        "initial_evidence_chars": sum(len(str(row.get("text") or "")) for row in evidence),
    })
    return telemetry


def _rank_plain_react_evidence(
    pages: list[dict[str, Any]], terms: list[str], max_pages: int = 12, max_chars: int = 14000
) -> list[dict[str, Any]]:
    """Return a bounded page-level observation for a targeted extraction follow-up."""
    normalized_terms = [term.casefold().strip() for term in terms if term.strip()]
    ranked = sorted(
        pages,
        key=lambda page: (
            -sum(str(page.get("text", "")).casefold().count(term) for term in normalized_terms),
            int(page.get("page") or 0),
        ),
    )
    selected = []
    used_chars = 0
    for page in ranked:
        text = str(page.get("text") or "")
        if not text or len(text) > max_chars - used_chars:
            continue
        selected.append(page)
        used_chars += len(text)
        if len(selected) == max_pages:
            break
    return selected



@_track_method_run("plain_text")
def _run_plain_text_baseline(
    run_documents: list[dict[str, str]], batch_size: int = 5
) -> list[dict[str, Any]]:
    """Classify full filing text in bounded parallel batches, with no retrieval step."""
    rows: list[dict[str, Any] | None] = [None] * len(run_documents)
    progress = (
        display(HTML(_render_order_progress(0, len(run_documents), run_documents[0], "starting")), display_id=True)
        if run_documents else None
    )

    def process(document: dict[str, str]) -> dict[str, Any]:
        extraction_started = time.perf_counter()
        try:
            pages = extract_plain_text_pages(document)
        except Exception as exc:  # malformed PDFs raise assorted pdfminer errors
            extraction_seconds = time.perf_counter() - extraction_started
            prediction = _plain_failure(
                document, "extraction_error", str(exc), type(exc).__name__,
                {"initial_evidence_nodes": 0, "initial_evidence_chars": 0},
            )
        else:
            extraction_seconds = time.perf_counter() - extraction_started
            chars = sum(len(row["text"]) for row in pages)
            if not pages:
                prediction = _plain_failure(
                    document, "extraction_error", "No text could be extracted from the PDF",
                    telemetry={"initial_evidence_nodes": 0, "initial_evidence_chars": 0},
                )
            else:
                try:
                    prediction = classify_order_filing(
                        document,
                        pages,
                        num_ctx=config.PLAIN_TEXT_NUM_CTX,
                        evidence_retriever=lambda terms: _rank_plain_react_evidence(pages, terms),
                    )

                except (requests.RequestException, ValueError, RuntimeError) as exc:
                    prediction = _plain_failure(
                        document, "model_error", str(exc), type(exc).__name__,
                        _failed_inference_telemetry(exc, pages),
                    )
                    prediction["telemetry"].update({"plain_pages": len(pages), "plain_chars": chars})
                else:
                    prediction["telemetry"].update({
                        "plain_pages": len(pages),
                        "plain_chars": chars,
                        "initial_evidence_nodes": len(pages),
                        "initial_evidence_chars": chars,
                    })
                    if prediction["telemetry"].get("prompt_eval_count", 0) >= config.PLAIN_OVERFLOW_FRACTION * config.PLAIN_TEXT_NUM_CTX:
                        prediction = _plain_failure(
                            document, "context_overflow",
                            f"Prompt used {prediction['telemetry']['prompt_eval_count']:,} of {config.PLAIN_TEXT_NUM_CTX:,} "
                            "context tokens; the filing may have been cut off, so the answer was discarded",
                            telemetry=prediction["telemetry"],
                        )
        telemetry = prediction.setdefault("telemetry", {})
        telemetry["retrieval_seconds"] = extraction_seconds
        telemetry["pdf_extraction_seconds"] = extraction_seconds
        prediction["retrieval_method"] = "Plain text"
        return prediction

    for index, prediction in iter_batched(run_documents, process, batch_size):
        rows[index] = _with_contract_value(prediction)
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | role={prediction['role']} | stage={prediction['stage']} | "
                    f"value_inr={prediction['value_inr']} | contract_value={prediction['contract_value']} | currency={prediction.get('currency_code')} | execution_months={prediction['execution_months']} | "
                    f"valid quotes={prediction['telemetry']['citations_valid']} | "
                    f"{prediction['telemetry']['plain_pages']} pages, {prediction['telemetry']['plain_chars']:,} chars"
                )
            progress.update(HTML(_render_order_progress(
                index + 1, len(run_documents), run_documents[index], prediction["status"], detail
            )))
    results = [row for row in rows if row is not None]
    print("Plain text status counts:", dict(Counter(row["status"] for row in results)))
    print(f"Plain text predictions: {len(results)} / {len(run_documents)}")
    display(HTML(_render_order_predictions(results)))
    return results



@_track_method_run("vector")
def _run_vector_baseline(
    run_documents: list[dict[str, str]], collection, ingestion_summary, batch_size: int = 5
) -> list[dict[str, Any]]:
    """Retrieve sequentially and classify filings in bounded parallel batches."""
    rows: list[dict[str, Any] | None] = [None] * len(run_documents)
    ingestion_by_id = {row["filing_id"]: row for row in ingestion_summary}
    progress = (
        display(HTML(_render_vector_run_progress(0, len(run_documents), run_documents[0], "starting")), display_id=True)
        if run_documents else None
    )
    prepared: list[tuple[dict[str, str], list[dict[str, Any]] | None, dict[str, Any] | None, float]] = []
    for document in run_documents:
        retrieval_seconds = 0.0
        ingestion = ingestion_by_id.get(document["filing_id"])
        if not ingestion or ingestion.get("status") != "ok":
            error = {
                "status": "extraction_error",
                "error": ingestion.get("error", "Filing was not successfully ingested") if ingestion else "No ingestion record",
                "telemetry": {},
            }
            prepared.append((document, None, error, retrieval_seconds))
            continue
        try:
            retrieval_started = time.perf_counter()
            evidence = retrieve_vector_order_evidence(document, collection)
            retrieval_seconds = time.perf_counter() - retrieval_started
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            error = {"status": "retrieval_error", "error_type": type(exc).__name__, "error": str(exc), "telemetry": {}}
            prepared.append((document, None, error, retrieval_seconds))
        else:
            error = None if evidence else {
                "status": "retrieval_no_evidence", "error": "No vector passages were retrieved for this filing",
                "telemetry": {"evidence_nodes": 0},
            }
            prepared.append((document, evidence, error, retrieval_seconds))

    def classify(prepared_item: tuple[dict[str, str], list[dict[str, Any]] | None, dict[str, Any] | None, float]) -> dict[str, Any]:
        document, evidence, error, retrieval_seconds = prepared_item
        if error is not None:
            prediction = {
                "filing_id": document["filing_id"], "split": document["split"],
                "seq_id": document["seq_id"], "symbol": document["symbol"],
                **error, "event": None, "value_inr": None, "execution_months": None, "citations": [],
            }
        else:
            try:
                prediction = classify_order_filing(
                    document,
                    evidence or [],
                    evidence_retriever=lambda terms: retrieve_vector_order_evidence(
                        document, collection, query=" ".join(terms)
                    ),
                )

            except (requests.RequestException, ValueError, RuntimeError) as exc:
                prediction = {
                    "filing_id": document["filing_id"], "split": document["split"],
                    "seq_id": document["seq_id"], "symbol": document["symbol"],
                    "status": "model_error", "error_type": type(exc).__name__, "error": str(exc),
                    "event": None, "value_inr": None, "execution_months": None, "citations": [],
                    "telemetry": _failed_inference_telemetry(exc, evidence or []),
                }
        telemetry = prediction.setdefault("telemetry", {})
        telemetry["retrieval_seconds"] = retrieval_seconds
        telemetry["initial_evidence_nodes"] = len(evidence or [])
        telemetry["initial_evidence_chars"] = sum(len(str(row.get("text") or "")) for row in evidence or [])
        relevance = [float(row["relevance"]) for row in evidence or [] if row.get("relevance") is not None]
        telemetry["retrieval_relevance_mean"] = sum(relevance) / len(relevance) if relevance else None
        telemetry["retrieval_relevance_min"] = min(relevance) if relevance else None
        prediction["retrieval_method"] = "Vector database"
        return prediction

    for index, prediction in iter_batched(prepared, classify, batch_size):
        rows[index] = _with_contract_value(prediction)
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | value_inr={prediction['value_inr']} | "
                    f"contract_value={prediction['contract_value']} | currency={prediction.get('currency_code')} | "
                    f"execution_months={prediction['execution_months']} | "
                    f"valid quotes={prediction['telemetry']['citations_valid']}"
                )
            progress.update(HTML(_render_vector_run_progress(
                index + 1, len(run_documents), run_documents[index], prediction["status"], detail
            )))
    results = [row for row in rows if row is not None]
    print("Vector database status counts:", dict(Counter(row["status"] for row in results)))
    print(f"Vector database predictions: {len(results)} / {len(run_documents)}")
    display(HTML(_render_vector_prediction_traces(results)))
    return results



@_track_method_run("graph")
def _run_graph_baseline(
    run_documents: list[dict[str, str]], corpus, ingestion_summary, batch_size: int = 5
) -> list[dict[str, Any]]:
    """Retrieve graph evidence sequentially, then classify each batch concurrently."""
    rows: list[dict[str, Any] | None] = [None] * len(run_documents)
    ingestion_by_id = {row["filing_id"]: row for row in ingestion_summary}
    progress = (
        display(HTML(_render_order_progress(0, len(run_documents), run_documents[0], "starting")), display_id=True)
        if run_documents else None
    )
    prepared: list[tuple[dict[str, str], list[dict[str, Any]] | None, dict[str, Any] | None, float]] = []
    for document in run_documents:
        ingestion = ingestion_by_id.get(document["filing_id"])
        if not ingestion or ingestion.get("status") != "ok":
            error = {
                "status": "extraction_error",
                "error": ingestion.get("error", "Filing was not successfully ingested") if ingestion else "No ingestion record",
                "telemetry": {},
            }
            prepared.append((document, None, error, 0.0))
            continue
        retrieval_started = time.perf_counter()
        try:
            evidence = retrieve_order_evidence(corpus, document)
        except Exception as exc:
            retrieval_seconds = time.perf_counter() - retrieval_started
            error = {"status": "retrieval_error", "error_type": type(exc).__name__, "error": str(exc), "telemetry": {}}
            prepared.append((document, None, error, retrieval_seconds))
        else:
            retrieval_seconds = time.perf_counter() - retrieval_started
            error = None if evidence else {
                "status": "retrieval_no_evidence",
                "error": "No paragraph or table-row evidence was retrieved",
                "telemetry": {"evidence_nodes": 0},
            }
            prepared.append((document, evidence, error, retrieval_seconds))

    def classify(prepared_item: tuple[dict[str, str], list[dict[str, Any]] | None, dict[str, Any] | None, float]) -> dict[str, Any]:
        document, evidence, error, retrieval_seconds = prepared_item
        if error is not None:
            prediction = {
                "filing_id": document["filing_id"], "split": document["split"],
                "seq_id": document["seq_id"], "symbol": document["symbol"],
                **error, "event": None, "value_inr": None, "execution_months": None, "citations": [],
            }
        else:
            try:
                prediction = classify_order_filing(
                    document,
                    evidence or [],
                    evidence_retriever=lambda terms: retrieve_order_evidence(
                        corpus, document, query_terms=terms
                    ),
                )

            except (requests.RequestException, ValueError, RuntimeError) as exc:
                prediction = {
                    "filing_id": document["filing_id"], "split": document["split"],
                    "seq_id": document["seq_id"], "symbol": document["symbol"],
                    "status": "model_error", "error_type": type(exc).__name__, "error": str(exc),
                    "event": None, "value_inr": None, "execution_months": None, "citations": [],
                    "telemetry": _failed_inference_telemetry(exc, evidence or []),
                }
        telemetry = prediction.setdefault("telemetry", {})
        telemetry["retrieval_seconds"] = retrieval_seconds
        telemetry["initial_evidence_nodes"] = len(evidence or [])
        telemetry["initial_evidence_chars"] = sum(len(str(row.get("text") or "")) for row in evidence or [])
        prediction["retrieval_method"] = "Graph database"
        return prediction

    for index, prediction in iter_batched(prepared, classify, batch_size):
        rows[index] = _with_contract_value(prediction)
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | role={prediction['role']} | stage={prediction['stage']} | "
                    f"value_inr={prediction['value_inr']} | contract_value={prediction['contract_value']} | currency={prediction.get('currency_code')} | execution_months={prediction['execution_months']} | "
                    f"valid quotes={prediction['telemetry']['citations_valid']}"
                )
                if prediction.get("stage_warning"):
                    detail += f" | warning={prediction['stage_warning']}"
            progress.update(HTML(_render_order_progress(
                index + 1, len(run_documents), run_documents[index], prediction["status"], detail
            )))
    results = [row for row in rows if row is not None]
    print("Graph database status counts:", dict(Counter(row["status"] for row in results)))
    print(f"Graph database predictions: {len(results)} / {len(run_documents)}")
    display(HTML(_render_order_predictions(results)))
    return results
