"""Patch benchmark notebook run cells to reuse per-filing predictions."""

from __future__ import annotations

import argparse
import difflib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


CONFIG_SNIPPET = '''USE_PREDICTION_CACHE = True      # reuse saved per-filing predictions; set False to force fresh model calls
PREDICTION_CACHE_VERSION = "1"   # bump when prompts, retrieval or decision logic change
PREDICTION_CACHE_DIR = CORPUS_DIR / ".prediction_cache"

from prediction_cache import PredictionCache, build_cache_config


def _prediction_cache(method: str, **extra) -> PredictionCache:
    """Open the per-filing prediction cache for one method under the current model settings."""
    config = build_cache_config(
        method, version=PREDICTION_CACHE_VERSION, model=OLLAMA_MODEL,
        num_ctx=OLLAMA_NUM_CTX, parser_version=PARSER_VERSION, **extra,
    )
    return PredictionCache(PREDICTION_CACHE_DIR, config, enabled=USE_PREDICTION_CACHE)
'''

CELLS = (
    {
        "name": "Cell A (vector)",
        "anchor": "def _run_vector_baseline(",
        "cache_after": "    rows: list[dict[str, Any]] = []",
        "cache_line": '    cache = _prediction_cache("vector", embed_model=OLLAMA_EMBED_MODEL, collection=VECTOR_COLLECTION_NAME)',
        "loop": "    for index, document in enumerate(run_documents, start=1):",
        "start": "        retrieval_seconds = 0.0",
        "end": '        prediction["retrieval_method"] = "Vector database"',
        "count_prefix": '    print("Vector database status counts:",',
        "count_line": '    print("Vector database predictions reused from cache:", sum(1 for row in rows if row.get("cache_hit")))',
    },
    {
        "name": "Cell B (graph)",
        "anchor": "def _render_order_predictions(",
        "cache_after": "    order_predictions = []",
        "cache_line": '    cache = _prediction_cache("graph")',
        "loop": "    for index, document in enumerate(run_documents, start=1):",
        "start": "        retrieval_seconds = 0.0",
        "end": '        prediction.setdefault("telemetry", {})["retrieval_seconds"] = retrieval_seconds',
        "count_prefix": '    print("Per-filing run status:",',
        "count_line": '    print("Graph predictions reused from cache:", sum(1 for row in order_predictions if row.get("cache_hit")))',
    },
    {
        "name": "Cell C (plain text)",
        "anchor": "def _run_plain_text_baseline(",
        "cache_after": "    rows: list[dict[str, Any]] = []",
        "cache_line": '    cache = _prediction_cache("plain_text", plain_num_ctx=PLAIN_TEXT_NUM_CTX, overflow_fraction=PLAIN_OVERFLOW_FRACTION)',
        "loop": "    for index, document in enumerate(run_documents, start=1):",
        "start": "        _extraction_started = time.perf_counter()",
        "end": '        prediction["retrieval_method"] = "Plain text"',
        "count_prefix": '    print("Plain text status counts:",',
        "count_line": '    print("Plain text predictions reused from cache:", sum(1 for row in rows if row.get("cache_hit")))',
    },
)


class PatchError(Exception):
    """Raised when a notebook does not match the expected patch structure."""


def _find_exact(lines: list[str], target: str, cell_name: str) -> int:
    """Find one exact notebook source line or raise a contextual error."""
    matches = [index for index, line in enumerate(lines) if line.rstrip("\r\n") == target]
    if len(matches) != 1:
        raise PatchError(f"{cell_name}: expected line exactly once: {target!r} (found {len(matches)})")
    return matches[0]


def _find_prefix(lines: list[str], prefix: str, cell_name: str) -> int:
    """Find one notebook source line beginning with a target prefix."""
    matches = [index for index, line in enumerate(lines) if line.startswith(prefix)]
    if len(matches) != 1:
        raise PatchError(f"{cell_name}: expected line exactly once: {prefix!r} (found {len(matches)})")
    return matches[0]


def _as_source(text: str) -> list[str]:
    """Split source text into notebook lines while preserving line endings."""
    return text.splitlines(keepends=True)


def _patch_cell(source: list[str], spec: dict[str, str]) -> tuple[list[str], bool]:
    """Apply cache setup, loop wrapping, and reuse reporting to one cell."""
    original = "".join(source)
    if "_prediction_cache(" in original:
        return source, False

    lines = list(source)
    name = spec["name"]
    if spec["anchor"] == "def _run_vector_baseline(":
        max_line = "MAX_FILINGS_TO_RUN: int | None = None"
        index = _find_exact(lines, max_line, name)
        snippet_lines = _as_source(CONFIG_SNIPPET)
        if lines[index].endswith(("\n", "\r")) and snippet_lines and not snippet_lines[0].endswith(("\n", "\r")):
            snippet_lines[0] += "\n"
        lines[index + 1:index + 1] = snippet_lines

    after_index = _find_exact(lines, spec["cache_after"], name)
    lines.insert(after_index + 1, spec["cache_line"] + "\n")
    _find_exact(lines, spec["loop"], name)
    start_index = _find_exact(lines, spec["start"], name)
    end_index = _find_exact(lines, spec["end"], name)
    if end_index < start_index:
        raise PatchError(f"{name}: end line appears before start line")
    original_body = lines[start_index:end_index + 1]
    wrapped = [
        "        cached = cache.get(document)\n",
        "        if cached is not None:\n",
        "            prediction = cached\n",
        "        else:\n",
    ]
    for line in original_body:
        wrapped.append(("    " + line) if line.strip() else line)
    wrapped.append("            cache.put(document, prediction)\n")
    lines[start_index:end_index + 1] = wrapped
    count_index = _find_prefix(lines, spec["count_prefix"], name)
    lines.insert(count_index, spec["count_line"] + "\n")
    return lines, True


def _patch_notebook(path: Path, dry_run: bool) -> int:
    """Validate and patch the three anchored cells in a notebook file."""
    try:
        with path.open("r", encoding="utf-8") as stream:
            notebook = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise PatchError(f"Cannot read notebook {path}: {exc}") from exc
    cells: list[dict[str, Any]] = notebook.get("cells", [])
    plans: list[tuple[dict[str, Any], list[str], list[str], dict[str, str]]] = []
    for spec in CELLS:
        matches = [cell for cell in cells if spec["anchor"] in "".join(cell.get("source", []))]
        if len(matches) != 1:
            raise PatchError(f'{spec["name"]}: anchor {spec["anchor"]!r} must occur exactly once (found {len(matches)})')
        cell = matches[0]
        old_source = list(cell.get("source", []))
        new_source, changed = _patch_cell(old_source, spec)
        if changed:
            plans.append((cell, old_source, new_source, spec))
        else:
            print(f'{spec["name"]}: skipped (already contains _prediction_cache()')

    if dry_run:
        for _, old_source, new_source, spec in plans:
            diff = difflib.unified_diff(
                "".join(old_source).splitlines(keepends=True),
                "".join(new_source).splitlines(keepends=True),
                fromfile=f'{spec["name"]} before',
                tofile=f'{spec["name"]} after',
            )
            sys.stdout.writelines(diff)
        return len(plans)

    if plans:
        for cell, _, new_source, _ in plans:
            cell["source"] = new_source
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        backup = Path(f"{path}.bak-{timestamp}")
        shutil.copy2(path, backup)
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(notebook, stream, indent=1, ensure_ascii=False)
            stream.write("\n")
        print(f"Backup: {backup}")
        for _, _, _, spec in plans:
            print(f'{spec["name"]}: patched')
    return len(plans)


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and patch the requested notebook."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="print diffs without writing files")
    args = parser.parse_args(argv)
    try:
        _patch_notebook(args.notebook, args.dry_run)
    except PatchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
