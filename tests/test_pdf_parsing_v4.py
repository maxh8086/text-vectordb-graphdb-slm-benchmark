from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from pdfminer.pdfparser import PDFSyntaxError

from graphdb_pipeline.pdf_parsing_v4 import _extract_pages, extract_plain_text_pages, parse_pdf


DOCUMENT = {
    "filing_id": "F_123_X", "symbol": "X", "seq_id": "123",
    "source_file": "123.pdf", "path": "123.pdf",
}


class V4PdfParsingTests(unittest.TestCase):
    def test_pdfminer_eof_falls_back_to_pdfium_rendering_and_ocr(self):
        image_pdf = MagicMock()
        image_doc = image_pdf.__enter__.return_value
        image_doc.__len__.return_value = 1
        render_page = image_doc.__getitem__.return_value
        bitmap = render_page.render.return_value

        with TemporaryDirectory() as directory, \
             patch("graphdb_pipeline.pdf_parsing_v4.config.PAGE_IMAGE_DIR", Path(directory)), \
             patch("graphdb_pipeline.pdf_parsing_v4.pdfplumber.open",
                   side_effect=PDFSyntaxError("Unexpected EOF")), \
             patch("graphdb_pipeline.pdf_parsing_v4.pdfium.PdfDocument", return_value=image_pdf), \
             patch("graphdb_pipeline.pdf_parsing_v4._ocr_pages",
                   side_effect=lambda paths: {paths[0]: "Recovered page text"}):
            pages = _extract_pages(DOCUMENT)

        self.assertEqual(pages[0]["native_text"], "")
        self.assertEqual(pages[0]["ocr_text"], "Recovered page text")
        self.assertEqual(pages[0]["text"], "Recovered page text")
        bitmap.to_pil.return_value.__enter__.return_value.save.assert_called_once()
        bitmap.close.assert_called_once_with()
        render_page.close.assert_called_once_with()

    def test_failed_page_extraction_releases_native_resources(self):
        text_page = MagicMock()
        text_page.extract_text.side_effect = ValueError("invalid page text")
        text_pdf = MagicMock()
        text_pdf.__enter__.return_value.pages = [text_page]
        image_pdf = MagicMock()
        image_doc = image_pdf.__enter__.return_value
        image_doc.__len__.return_value = 1
        render_page = image_doc.__getitem__.return_value
        bitmap = render_page.render.return_value

        with TemporaryDirectory() as directory, \
             patch("graphdb_pipeline.pdf_parsing_v4.config.PAGE_IMAGE_DIR", Path(directory)), \
             patch("graphdb_pipeline.pdf_parsing_v4.pdfplumber.open", return_value=text_pdf), \
             patch("graphdb_pipeline.pdf_parsing_v4.pdfium.PdfDocument", return_value=image_pdf):
            with self.assertRaisesRegex(ValueError, "invalid page text"):
                _extract_pages(DOCUMENT)

        bitmap.to_pil.return_value.__exit__.assert_called_once()
        bitmap.close.assert_called_once_with()
        render_page.close.assert_called_once_with()
        text_page.close.assert_called_once_with()

    def test_parse_pdf_keeps_ocr_text_and_page_image_provenance(self):
        page = {
            "page": 1, "native_text": "", "ocr_text": "ORDER VALUE 120 CRORE",
            "text": "ORDER VALUE 120 CRORE", "tables": [], "image_path": "images/page-0001.png",
        }
        with patch("graphdb_pipeline.pdf_parsing_v4._extract_pages", return_value=[page]):
            nodes, full_text, page_count = parse_pdf(DOCUMENT)

        self.assertEqual(page_count, 1)
        self.assertIn("OCR: ORDER VALUE 120 CRORE", full_text)
        self.assertTrue(any(node["label"] == "PageImage" and node["image_path"] == page["image_path"] for node in nodes))
        self.assertTrue(any(node["label"] == "Paragraph" and "120 CRORE" in node["verbatim_text"] for node in nodes))

    def test_plain_text_pages_carry_page_images_and_ocr_text(self):
        page = {
            "page": 2, "native_text": "", "ocr_text": "WORK ORDER",
            "text": "WORK ORDER", "tables": [], "image_path": "images/page-0002.png",
        }
        with patch("graphdb_pipeline.pdf_parsing_v4._extract_pages", return_value=[page]):
            result = extract_plain_text_pages(DOCUMENT)

        self.assertEqual(result, [{
            "node_id": "F_123_X_PAGE_002", "label": "Page", "symbol": "X", "seq_id": "123",
            "page": 2, "text": "WORK ORDER", "image_path": "images/page-0002.png",
        }])
