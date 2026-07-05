"""End-to-end pipeline test: upload → storage → parse → ocr → slice.

Uses small synthetic files (TXT, DOCX, XLSX, PDF) so the test runs fast and does
not require the user-provided Tony Keating PDF.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def _upload_txt(client: TestClient, filename: str, text: str):
    files = {"file": (filename, text.encode("utf-8"), "text/plain")}
    r = client.post("/api/v1/documents/upload", files=files)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _upload_to_storage(client: TestClient, document_id: str, filename: str, content: bytes):
    files = {"file": (filename, content, "application/octet-stream")}
    data = {"document_id": document_id}
    r = client.post("/api/v1/storage/upload", files=files, data=data)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_pipeline_txt(client: TestClient):
    """Upload TXT → store → parse → OCR (skipped, text-rich) → slice."""
    text = (
        "Введение в переработку латеритных руд.\n"
        "1. Подготовка руды\n"
        "Руду измельчают до фракции менее 1 мм.\n"
        "Затем проводят классификацию по размеру.\n"
        "2. Выщелачивание\n"
        "Применяют сернокислотное выщелачивание при температуре 80°C.\n"
        "Концентрация кислоты составляет 150 г/л.\n"
        "3. Осаждение\n"
        "Никель осаждают из раствора сульфидом натрия.\n"
        "Соосаждение кобальта составляет 15-20%.\n"
        "4. Заключение\n"
        "Технология обеспечивает извлечение никеля на уровне 85-90%.\n"
    )
    # 1. Upload to documents
    doc = _upload_txt(client, "laterite_test.txt", text)
    document_id = doc["document_id"]
    assert doc["filename"] == "laterite_test.txt"
    assert doc["size_bytes"] > 0

    # 2. Upload to storage (linked to document_id)
    artifact = _upload_to_storage(client, document_id, "laterite_test.txt", text.encode("utf-8"))
    assert artifact["document_id"] == document_id
    artifact_id = artifact["artifact_id"]

    # 3. Parse by document_id — parser resolves through source_roots → storage cache.
    r = client.post("/api/v1/parser/parse-document", json={"document_id": document_id})
    assert r.status_code == 200, r.text
    parsed = r.json()
    assert parsed["status"] == "real"
    assert parsed["data"]["document_id"] == document_id
    assert parsed["data"]["parser_backend"] == "text"
    assert parsed["data"]["page_count"] == 1
    assert parsed["data"]["block_count"] > 0

    # Verify summary-only contract: parse-document must NOT inline pages/blocks.
    assert "pages" not in parsed["data"]
    assert "blocks" not in parsed["data"]

    # 4. Blocks collection endpoint with pagination.
    r = client.get(f"/api/v1/parser/documents/{document_id}/blocks?limit=5&offset=0")
    assert r.status_code == 200
    blocks_body = r.json()["data"]
    assert blocks_body["count"] >= 5
    assert blocks_body["returned_count"] == 5
    assert len(blocks_body["items"]) == 5

    # 5. OCR — should skip because parser already extracted text on page 1.
    r = client.post("/api/v1/ocr/run-document", json={"document_id": document_id})
    assert r.status_code == 200, r.text
    ocr_body = r.json()
    # Either OCR skipped (preferred for text-rich pages) or returned real OCR.
    assert ocr_body["status"] in {"skipped", "real", "mock"}, ocr_body
    if ocr_body["status"] == "skipped":
        assert ocr_body["data"]["skipped_count"] >= 1
        assert ocr_body["data"]["reason"].startswith("all pages already have text")

    # 6. Slice — should pull blocks from parser cache.
    r = client.post("/api/v1/slicer/slice-document", json={"document_id": document_id})
    assert r.status_code == 200, r.text
    slicer_body = r.json()
    assert slicer_body["status"] == "real", slicer_body
    assert slicer_body["data"]["slice_count"] >= 1
    assert slicer_body["data"]["block_count"] > 0
    assert slicer_body["data"]["document_id"] == document_id

    # 7. Slices collection endpoint.
    r = client.get(f"/api/v1/slicer/documents/{document_id}/slices")
    assert r.status_code == 200
    slices_body = r.json()["data"]
    assert slices_body["count"] == slicer_body["data"]["slice_count"]


def test_pipeline_pdf_synthetic(client: TestClient):
    """Generate a 2-page PDF in-memory, run pipeline, verify it doesn't hang."""
    pdf_bytes = _make_simple_pdf()
    files = {"file": ("synthetic.pdf", pdf_bytes, "application/pdf")}
    r = client.post("/api/v1/documents/upload", files=files)
    assert r.status_code == 201, r.text
    document_id = r.json()["data"]["document_id"]

    # Parse PDF — should pick pymupdf backend (fitz is installed).
    r = client.post("/api/v1/parser/parse-document", json={"document_id": document_id})
    assert r.status_code == 200, r.text
    parsed = r.json()
    assert parsed["status"] == "real"
    assert parsed["data"]["parser_backend"] in {"pymupdf", "pymupdf+pdfplumber", "text"}
    assert parsed["data"]["page_count"] == 2

    # Pages collection endpoint should return 2 pages.
    r = client.get(f"/api/v1/parser/documents/{document_id}/pages")
    assert r.status_code == 200
    pages_body = r.json()["data"]
    assert pages_body["count"] == 2

    # Slice it.
    r = client.post("/api/v1/slicer/slice-document", json={"document_id": document_id})
    assert r.status_code == 200, r.text
    slicer_body = r.json()
    assert slicer_body["status"] == "real"
    assert slicer_body["data"]["slice_count"] >= 1


def _make_simple_pdf() -> bytes:
    """Build a tiny 2-page PDF with text using PyMuPDF. No external files needed."""
    import fitz

    doc = fitz.open()
    page1 = doc.new_page(width=595, height=842)
    page1.insert_text((72, 72), "Title: Synthetic test PDF", fontsize=18)
    page1.insert_text((72, 110), "Paragraph 1 about nickel laterite ores.", fontsize=12)
    page1.insert_text((72, 130), "Paragraph 2 about acid leaching process.", fontsize=12)

    page2 = doc.new_page(width=595, height=842)
    page2.insert_text((72, 72), "Section 2: Results", fontsize=18)
    page2.insert_text((72, 110), "Recovery rate of nickel was measured at 87%.", fontsize=12)

    return doc.tobytes()
