"""Extract native PDF text, scanned-page OCR, tables, and auditable page images."""

from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any
import re
import struct

import pdfplumber
import pypdfium2 as pdfium
from pdfminer.pdfexceptions import PDFException

from graphdb_pipeline import config

HEADING_RE = re.compile(r"^(?=.{3,120}$)[A-Z0-9][A-Z0-9\s&.,()/'-]*$")
OCR_BATCH_SIZE = 2
OCR_MIN_NATIVE_CHARS = 40


def _normalized_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _image_dir(document: dict[str, str]) -> Path:
    configured = getattr(config, "PAGE_IMAGE_DIR", None)
    root = Path(configured) if configured else Path(document["path"]).parent / ".page_images"
    return (root / Path(document["source_file"]).stem).resolve()


@lru_cache(maxsize=1)
def _ocr_predictor():
    from doctr.models import ocr_predictor

    return ocr_predictor(pretrained=True).to("cpu")


def _ocr_pages(image_paths: list[Path]) -> dict[Path, str]:
    """OCR in batches on CPU so it does not compete with model inference on the GPU."""
    if not image_paths:
        return {}
    from doctr.io import DocumentFile

    predictor = _ocr_predictor()
    extracted: dict[Path, str] = {}
    for start in range(0, len(image_paths), OCR_BATCH_SIZE):
        batch = image_paths[start:start + OCR_BATCH_SIZE]
        result = predictor(DocumentFile.from_images([str(path) for path in batch])).export()
        for path, page in zip(batch, result.get("pages", [])):
            words = [word.get("value", "") for block in page.get("blocks", [])
                     for line in block.get("lines", []) for word in line.get("words", [])]
            extracted[path] = _normalized_text(" ".join(words))
    return extracted


def _extract_ocr_pages(pdf_path: Path, image_dir: Path) -> list[dict[str, Any]]:
    """Render every page with PDFium and OCR it when native PDF parsing fails."""
    image_paths = []
    with pdfium.PdfDocument(str(pdf_path)) as image_pdf:
        for index in range(len(image_pdf)):
            image_path = image_dir / f"page-{index + 1:04d}.png"
            if not image_path.is_file():
                render_page = image_pdf[index]
                try:
                    bitmap = render_page.render(scale=1.5)
                    try:
                        with bitmap.to_pil() as image:
                            image.save(image_path, format="PNG")
                    finally:
                        bitmap.close()
                finally:
                    render_page.close()
            image_paths.append(image_path)

    pending = [path for path in image_paths if not path.with_suffix(".ocr.txt").is_file()]
    ocr_results = _ocr_pages(pending) if pending else {}
    pages = []
    for index, image_path in enumerate(image_paths, start=1):
        cache_path = image_path.with_suffix(".ocr.txt")
        if cache_path.is_file():
            ocr_text = cache_path.read_text(encoding="utf-8").strip()
        else:
            ocr_text = ocr_results.get(image_path, "")
            cache_path.write_text(ocr_text, encoding="utf-8")
        ocr_text = _normalized_text(ocr_text)
        pages.append({
            "page": index, "native_text": "", "tables": [],
            "image_path": str(image_path), "ocr_text": ocr_text, "text": ocr_text,
        })
    return pages


def _extract_pages(document: dict[str, str]) -> list[dict[str, Any]]:
    pdf_path = Path(document["path"])
    image_dir = _image_dir(document)
    image_dir.mkdir(parents=True, exist_ok=True)
    pages: list[dict[str, Any]] = []
    scan_images: list[Path] = []
    try:
        text_pdf = pdfplumber.open(str(pdf_path))
    except (PDFException, EOFError, OSError, ValueError, struct.error):
        return _extract_ocr_pages(pdf_path, image_dir)
    with text_pdf as text_pdf, pdfium.PdfDocument(str(pdf_path)) as image_pdf:
        if len(text_pdf.pages) != len(image_pdf):
            raise ValueError("PDF text and image renderers returned different page counts")
        for index, text_page in enumerate(text_pdf.pages, start=1):
            image_path = image_dir / f"page-{index:04d}.png"
            try:
                if not image_path.is_file():
                    render_page = image_pdf[index - 1]
                    try:
                        bitmap = render_page.render(scale=1.5)
                        try:
                            with bitmap.to_pil() as image:
                                image.save(image_path, format="PNG")
                        finally:
                            bitmap.close()
                    finally:
                        render_page.close()
                native_text = _normalized_text(text_page.extract_text(layout=True) or "")
                tables = text_page.extract_tables() or []
            finally:
                text_page.close()
            pages.append({
                "page": index, "native_text": native_text, "tables": tables,
                "image_path": str(image_path), "ocr_text": "",
            })
            if len(native_text) < OCR_MIN_NATIVE_CHARS:
                scan_images.append(image_path)

    pending = [path for path in scan_images if not path.with_suffix(".ocr.txt").is_file()]
    ocr_results = _ocr_pages(pending) if pending else {}
    for page in pages:
        path = Path(page["image_path"])
        if len(page["native_text"]) >= OCR_MIN_NATIVE_CHARS:
            page["text"] = page["native_text"]
            continue
        cache_path = path.with_suffix(".ocr.txt")
        if cache_path.is_file():
            ocr_text = cache_path.read_text(encoding="utf-8").strip()
        else:
            ocr_text = ocr_results.get(path, "")
            cache_path.write_text(ocr_text, encoding="utf-8")
        page["ocr_text"] = _normalized_text(ocr_text)
        page["text"] = _normalized_text(" ".join(part for part in (page["native_text"], page["ocr_text"]) if part))
    return pages


def parse_pdf(document: dict[str, str]) -> tuple[list[dict[str, Any]], str, int]:
    """Create graph-ready text/table/image nodes with page-level provenance."""
    filing_id = document["filing_id"]
    pages = _extract_pages(document)
    nodes: list[dict[str, Any]] = [{
        "node_id": filing_id, "filing_id": filing_id, "label": "Filing", "parent_id": None,
        "page": 1, "verbatim_text": f"{document['symbol']} disclosure {document['seq_id']}",
        "char_start": 0, "char_end": 0,
    }]
    full_chunks: list[str] = []
    cursor = 0
    counts: Counter[str] = Counter()
    section_id: str | None = None

    def append_node(label: str, parent_id: str, page_num: int, text: str,
                    cells: dict[str, str] | None = None) -> str | None:
        nonlocal cursor
        text = _normalized_text(text)
        if not text:
            return None
        start, end = cursor, cursor + len(text)
        full_chunks.append(text)
        cursor = end + 1
        counts[label] += 1
        node_id = f"{filing_id}_{ {'Section': 'SEC', 'Paragraph': 'PARA', 'TableRow': 'ROW'}[label] }_{counts[label]:04d}"
        node: dict[str, Any] = {
            "node_id": node_id, "filing_id": filing_id, "label": label, "parent_id": parent_id,
            "page": page_num, "verbatim_text": text, "char_start": start, "char_end": end,
        }
        if cells is not None:
            node["cells"] = cells
        nodes.append(node)
        return node_id

    for page in pages:
        page_num = page["page"]
        nodes.append({"node_id": f"{filing_id}_IMAGE_{page_num:04d}", "filing_id": filing_id,
                              "label": "PageImage", "parent_id": filing_id, "page": page_num,
                              "image_path": page["image_path"]})
        text = page["text"]
        if page["ocr_text"]:
            text = f"{page['native_text']} OCR: {page['ocr_text']}"
        for block in re.split(r"\n\s*\n", text):
            block = _normalized_text(block)
            if not block:
                continue
            if HEADING_RE.match(block) or block.upper().startswith("REGULATION 30"):
                section_id = append_node("Section", filing_id, page_num, block)
            else:
                if section_id is None:
                    section_id = append_node("Section", filing_id, page_num, f"Document body (page {page_num})")
                append_node("Paragraph", section_id, page_num, block)
        for table in page["tables"]:
            if not table or len(table) < 2:
                continue
            if section_id is None:
                section_id = append_node("Section", filing_id, page_num, f"Document body (page {page_num})")
            headers = [_normalized_text(cell or "") for cell in table[0]]
            for row in table[1:]:
                cells = {header or f"column_{i + 1}": _normalized_text(value or "")
                         for i, (header, value) in enumerate(zip(headers, row))}
                append_node("TableRow", section_id, page_num,
                            " | ".join(f"{key}: {value}" for key, value in cells.items()), cells)
    if not full_chunks:
        raise ValueError(f"No extractable text found in {document['source_file']}; the PDF may contain no readable text")
    return nodes, "\n".join(full_chunks), len(pages)


def extract_plain_text_pages(document: dict[str, str]) -> list[dict[str, Any]]:
    """Return page text, including OCR on scanned pages, with image provenance."""
    return [{
        "node_id": f"{document['filing_id']}_PAGE_{page['page']:03d}", "label": "Page",
        "symbol": document["symbol"], "seq_id": document["seq_id"], "page": page["page"],
        "text": page["text"], "image_path": page["image_path"],
    } for page in _extract_pages(document) if page["text"]]
