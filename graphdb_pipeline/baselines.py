"""Run per-filing classification for plain-text, vector, and graph methods."""

from collections import Counter
from typing import Any
import time

from IPython.display import HTML
from IPython.display import display
import requests

from graphdb_pipeline import config
from graphdb_pipeline.classification import classify_order_filing
from graphdb_pipeline.execution import iter_batched
from graphdb_pipeline.graph_store import retrieve_order_evidence
from graphdb_pipeline.pdf_parsing_v4 import extract_plain_text_pages
from graphdb_pipeline.rendering import _render_order_predictions
from graphdb_pipeline.rendering import _render_order_progress
from graphdb_pipeline.rendering import _render_vector_prediction_traces
from graphdb_pipeline.rendering import _render_vector_run_progress
from graphdb_pipeline.vector_store import retrieve_vector_order_evidence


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
            prediction = _plain_failure(document, "extraction_error", str(exc), type(exc).__name__)
        else:
            extraction_seconds = time.perf_counter() - extraction_started
            chars = sum(len(row["text"]) for row in pages)
            if not pages:
                prediction = _plain_failure(document, "extraction_error", "No text could be extracted from the PDF")
            else:
                try:
                    prediction = classify_order_filing(document, pages, num_ctx=config.PLAIN_TEXT_NUM_CTX)
                except (requests.RequestException, ValueError, RuntimeError) as exc:
                    prediction = _plain_failure(
                        document, "model_error", str(exc), type(exc).__name__,
                        {"evidence_nodes": len(pages), "plain_pages": len(pages), "plain_chars": chars},
                    )
                else:
                    prediction["telemetry"].update({"plain_pages": len(pages), "plain_chars": chars})
                    if prediction["telemetry"].get("prompt_eval_count", 0) >= config.PLAIN_OVERFLOW_FRACTION * config.PLAIN_TEXT_NUM_CTX:
                        prediction = _plain_failure(
                            document, "context_overflow",
                            f"Prompt used {prediction['telemetry']['prompt_eval_count']:,} of {config.PLAIN_TEXT_NUM_CTX:,} "
                            "context tokens; the filing may have been cut off, so the answer was discarded",
                            telemetry=prediction["telemetry"],
                        )
        prediction.setdefault("telemetry", {})["retrieval_seconds"] = extraction_seconds
        prediction["retrieval_method"] = "Plain text"
        return prediction

    for index, prediction in iter_batched(run_documents, process, batch_size):
        rows[index] = prediction
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | role={prediction['role']} | stage={prediction['stage']} | "
                    f"value_inr={prediction['value_inr']} | execution_months={prediction['execution_months']} | "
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
                prediction = classify_order_filing(document, evidence or [])
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                prediction = {
                    "filing_id": document["filing_id"], "split": document["split"],
                    "seq_id": document["seq_id"], "symbol": document["symbol"],
                    "status": "model_error", "error_type": type(exc).__name__, "error": str(exc),
                    "event": None, "value_inr": None, "execution_months": None, "citations": [],
                    "telemetry": {"evidence_nodes": len(evidence or [])},
                }
        prediction.setdefault("telemetry", {})["retrieval_seconds"] = retrieval_seconds
        prediction["retrieval_method"] = "Vector database"
        return prediction

    for index, prediction in iter_batched(prepared, classify, batch_size):
        rows[index] = prediction
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | value_inr={prediction['value_inr']} | "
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
                prediction = classify_order_filing(document, evidence or [])
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                prediction = {
                    "filing_id": document["filing_id"], "split": document["split"],
                    "seq_id": document["seq_id"], "symbol": document["symbol"],
                    "status": "model_error", "error_type": type(exc).__name__, "error": str(exc),
                    "event": None, "value_inr": None, "execution_months": None, "citations": [],
                    "telemetry": {"evidence_nodes": len(evidence or [])},
                }
        prediction.setdefault("telemetry", {})["retrieval_seconds"] = retrieval_seconds
        prediction["retrieval_method"] = "Graph database"
        return prediction

    for index, prediction in iter_batched(prepared, classify, batch_size):
        rows[index] = prediction
        if progress is not None:
            detail = prediction.get("error", "")
            if prediction.get("status") == "ok":
                detail = (
                    f"event={prediction['event']} | role={prediction['role']} | stage={prediction['stage']} | "
                    f"value_inr={prediction['value_inr']} | execution_months={prediction['execution_months']} | "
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
