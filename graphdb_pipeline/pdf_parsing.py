"""PDF text and table extraction into graph-ready nodes."""

from collections import Counter
from typing import Any
import re

import pymupdf


HEADING_RE = re.compile(r"^(?=.{3,120}$)[A-Z0-9][A-Z0-9\s&.,()/'-]*$")



def _normalized_text(text: str) -> str:
    """Collapse extracted whitespace so graph text and evidence quotes use one consistent form."""
    return re.sub(r"\s+", " ", text).strip()


def _prose_lines(page: Any, table_boxes: list[tuple[float, float, float, float]]) -> list[str]:
    """Rebuild a page's text lines from words whose centres sit outside every detected table."""
    lines: dict[tuple[int, int], list[str]] = {}
    for x0, y0, x1, y1, word, block_no, line_no, _word_no in page.get_text("words"):
        center_x = (x0 + x1) / 2
        center_y = (y0 + y1) / 2
        if any(bx0 <= center_x <= bx1 and by0 <= center_y <= by1 for bx0, by0, bx1, by1 in table_boxes):
            continue
        lines.setdefault((block_no, line_no), []).append(word)
    return [" ".join(words) for words in lines.values()]



def parse_pdf(document: dict[str, str]) -> tuple[list[dict[str, Any]], str, int]:
    """Turn one PDF into filing-scoped section, paragraph, and table-row nodes with page provenance."""
    filing_id = document["filing_id"]
    nodes: list[dict[str, Any]] = [
        {
            "node_id": filing_id,
            "filing_id": filing_id,
            "label": "Filing",
            "parent_id": None,
            "page": 1,
            "verbatim_text": f"{document['symbol']} disclosure {document['seq_id']}",
            "char_start": 0,
            "char_end": 0,
        }
    ]
    full_chunks: list[str] = []
    cursor = 0
    node_counts: Counter[str] = Counter()
    current_section_id: str | None = None

    def append_node(
        label: str,
        parent_id: str,
        page_num: int,
        text: str,
        cells: dict[str, str] | None = None,
    ) -> str | None:
        """Normalize a text span, assign its stable filing-local ID, and record its source offsets."""
        nonlocal cursor
        clean_text = _normalized_text(text)
        if not clean_text:
            return None
        start = cursor
        end = start + len(clean_text)
        full_chunks.append(clean_text)
        cursor = end + 1
        node_counts[label] += 1
        node_prefix = {"Section": "SEC", "Paragraph": "PARA", "TableRow": "ROW"}[label]
        node_id = f"{filing_id}_{node_prefix}_{node_counts[label]:04d}"
        node: dict[str, Any] = {
            "node_id": node_id,
            "filing_id": filing_id,
            "label": label,
            "parent_id": parent_id,
            "page": page_num,
            "verbatim_text": clean_text,
            "char_start": start,
            "char_end": end,
        }
        if cells is not None:
            node["cells"] = cells
        nodes.append(node)
        return node_id

    with pymupdf.open(document["path"]) as pdf:
        page_count = len(pdf)
        for page_index in range(page_count):
            page = pdf[page_index]
            page_num = page_index + 1
            tables = page.find_tables().tables
            table_boxes = [tuple(table.bbox) for table in tables]
            lines = _prose_lines(page, table_boxes)
            paragraph_lines: list[str] = []

            def flush_paragraph() -> None:
                """Join the current page's prose lines and store them under the active section."""
                if not paragraph_lines:
                    return
                if current_section_id is None:
                    raise RuntimeError("Paragraph encountered before a section was created")
                append_node(
                    "Paragraph",
                    current_section_id,
                    page_num,
                    " ".join(paragraph_lines),
                )
                paragraph_lines.clear()

            for line in lines:
                stripped = line.strip()
                if not stripped:
                    flush_paragraph()
                    continue
                if HEADING_RE.match(stripped) or stripped.upper().startswith("REGULATION 30"):
                    flush_paragraph()
                    current_section_id = append_node("Section", filing_id, page_num, stripped)
                else:
                    if current_section_id is None:
                        current_section_id = append_node(
                            "Section", filing_id, page_num, f"Document body (page {page_num})"
                        )
                    paragraph_lines.append(stripped)
            flush_paragraph()

            for table in tables:
                rows = table.extract()
                if not rows or len(rows) < 2:
                    continue
                if current_section_id is None:
                    current_section_id = append_node(
                        "Section", filing_id, page_num, f"Document body (page {page_num})"
                    )
                headers = [_normalized_text(cell or "") for cell in rows[0]]
                for row_index, row in enumerate(rows[1:], start=1):
                    values = [_normalized_text(cell or "") for cell in row]
                    cells = {
                        header or f"column_{index + 1}": value
                        for index, (header, value) in enumerate(zip(headers, values))
                    }
                    text = " | ".join(f"{key}: {value}" for key, value in cells.items())
                    append_node("TableRow", current_section_id, page_num, text, cells)

    if not full_chunks:
        raise ValueError(
            f"No extractable text found in {document['source_file']}; OCR is needed for this scanned PDF."
        )
    return nodes, "\n".join(full_chunks), page_count



def extract_plain_text_pages(document: dict[str, str]) -> list[dict[str, Any]]:
    """Read every page of one PDF as normalized plain text, one evidence row per non-empty page."""
    pages: list[dict[str, Any]] = []
    with pymupdf.open(document["path"]) as pdf:
        for page_num in range(1, len(pdf) + 1):
            text = _normalized_text(pdf[page_num - 1].get_text("text") or "")
            if text:
                pages.append({
                    "node_id": f"{document['filing_id']}_PAGE_{page_num:03d}",
                    "label": "Page",
                    "symbol": document["symbol"],
                    "seq_id": document["seq_id"],
                    "page": page_num,
                    "text": text,
                })
    return pages
