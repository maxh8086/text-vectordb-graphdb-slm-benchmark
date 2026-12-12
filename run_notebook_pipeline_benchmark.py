"""Run the GraphDB notebook's exact pipeline and save per-call telemetry/results.

This wrapper executes the notebook's code cells without pip-installing anything.
The notebook source remains the authority for parsing, graph retrieval, prompts,
and quote validation. It writes run artifacts under `data/benchmark_runs/`.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
NOTEBOOK = ROOT / "neo4j_gemma4_quote_grounded_debugger-v2.ipynb"
MARKET_SCANNER = ROOT.parent / "Market-Scanner"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument(
        "--corpus",
        type=Path,
        default=ROOT / "data" / "corpora" / "grounding_pilot_2026-12-08",
    )
    args = parser.parse_args()
    corpus_path = args.corpus.resolve()
    if not NOTEBOOK.is_file():
        raise FileNotFoundError(NOTEBOOK)
    if not (corpus_path / "manifest.csv").is_file():
        raise FileNotFoundError(corpus_path / "manifest.csv")
    if not MARKET_SCANNER.is_dir():
        raise FileNotFoundError(f"Market-Scanner checkout not found at {MARKET_SCANNER}")

    sys.path.insert(0, str(MARKET_SCANNER))
    from scanner.eval_telemetry import append_event, make_event, new_run_id

    import requests
    from IPython.core.interactiveshell import InteractiveShell

    output_dir = ROOT / "data" / "benchmark_runs" / args.run_name
    output_dir.mkdir(parents=True, exist_ok=True)
    telemetry_path = output_dir / "telemetry.jsonl"
    results_path = output_dir / "results.json"
    log_path = output_dir / "execution.log"
    run_id = new_run_id()
    call_number = 0

    os.environ["PDF_CORPUS_DIR"] = str(corpus_path)
    os.environ["OLLAMA_MODEL"] = args.model
    os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434")
    os.environ.setdefault("OLLAMA_NUM_CTX", "65536")
    os.environ.setdefault("NEO4J_URI", "bolt://localhost:27687")
    os.environ.setdefault("NEO4J_USER", "neo4j")
    os.environ.setdefault("NEO4J_DATABASE", "neo4j")

    original_post = requests.post

    def tracked_post(url: Any, *positional: Any, **kwargs: Any) -> Any:
        nonlocal call_number
        if not isinstance(url, str) or not url.rstrip("/").endswith("/api/chat"):
            return original_post(url, *positional, **kwargs)

        call_number += 1
        call_id = f"{args.run_name}:{call_number}"
        payload = kwargs.get("json") or {}
        model_id = str(payload.get("model") or args.model)
        start = time.perf_counter()
        status = "error"
        input_tokens = output_tokens = thought_tokens = 0
        try:
            response = original_post(url, *positional, **kwargs)
            try:
                response_data = response.json()
            except Exception:
                response_data = {}
            status = "success" if 200 <= response.status_code < 400 else "error"
            input_tokens = int(response_data.get("prompt_eval_count") or 0)
            output_tokens = int(response_data.get("eval_count") or 0)
            thought_tokens = int(response_data.get("thought_eval_count") or 0)
            return response
        finally:
            event = make_event(
                run_id=run_id,
                call_id=call_id,
                provider_type="ollama",
                model_id=model_id,
                feature_tag="graphdb_notebook_comparison",
                status=status,
                latency_ms=round((time.perf_counter() - start) * 1000),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                thought_tokens=thought_tokens,
            )
            append_event(telemetry_path, event)

    requests.post = tracked_post
    shell = InteractiveShell.instance()
    shell.user_ns.clear()
    notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    selected_cells = [4, 6, 8, 10, 12, 14, 16, 18, 20, 22]
    try:
        with log_path.open("w", encoding="utf-8") as log:
            for index in selected_cells:
                cell = notebook["cells"][index]
                if cell.get("cell_type") != "code":
                    raise ValueError(f"Selected notebook cell {index} is not executable code")
                source = "".join(cell.get("source", []))
                if not source.strip():
                    continue
                print(f"RUN_CELL={index}", file=log, flush=True)
                with redirect_stdout(log), redirect_stderr(log):
                    result = shell.run_cell(source, store_history=False)
                if result.error_before_exec:
                    raise result.error_before_exec
                if result.error_in_exec:
                    raise result.error_in_exec

            namespace = shell.user_ns
            corpus = namespace.get("corpus")
            documents = namespace.get("documents", [])
            cleanup_status = "not_needed"
            if corpus is not None and documents:
                filing_ids = [str(item["filing_id"]) for item in documents]
                try:
                    corpus.run_cypher(
                        "MATCH (n) WHERE n.filing_id IN $ids DETACH DELETE n",
                        ids=filing_ids,
                    )
                    cleanup_status = "deleted_notebook_filing_nodes"
                except Exception as exc:  # preserve run artifacts if cleanup fails
                    cleanup_status = f"failed:{type(exc).__name__}"
                finally:
                    corpus.close()

            case_results = namespace.get("case_results", [])
            summary: dict[str, Any] = {
                "run_id": run_id,
                "run_name": args.run_name,
                "notebook": NOTEBOOK.name,
                "corpus": str(corpus_path),
                "document_count": len(documents),
                "model": args.model,
                "case_results": case_results,
                "ingestion_summary": namespace.get("ingestion_summary", []),
                "ingestion_errors": namespace.get("ingestion_errors", []),
                "inventory": namespace.get("inventory", {}),
                "telemetry_path": str(telemetry_path),
                "telemetry_calls": call_number,
                "neo4j_cleanup": cleanup_status,
            }
            results_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            quote_valid = sum(
                int(row.get("telemetry", {}).get("citations_valid", 0))
                for row in case_results
            )
            quote_invalid = sum(
                int(row.get("telemetry", {}).get("citations_invalid", 0))
                for row in case_results
            )
            print(
                json.dumps(
                    {
                        "model": args.model,
                        "cases": len(case_results),
                        "exact_quotes_valid": quote_valid,
                        "exact_quotes_invalid": quote_invalid,
                        "quote_validity_pct": round(
                            100 * quote_valid / (quote_valid + quote_invalid), 2
                        )
                        if quote_valid + quote_invalid
                        else None,
                        "telemetry_calls": call_number,
                        "results": str(results_path),
                        "telemetry": str(telemetry_path),
                        "neo4j_cleanup": cleanup_status,
                    },
                    ensure_ascii=False,
                )
            )
    finally:
        requests.post = original_post
        try:
            shell.reset(new_session=False)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
