"""Performance test: 50-page synthetic PDF pipeline.

Generates a 50-page PDF in-memory (text-rich, no scans) and runs the full
pipeline. Verifies:
  - parser handles 50 pages without hanging
  - parser_backend is pymupdf (or pymupdf+pdfplumber)
  - page_count == 50
  - block_count is reasonable (>50, one block per page minimum)
  - OCR skip-text-pages kicks in (all pages have text)
  - slicer produces a sane number of slices
  - total time < 30s (rough budget; allows CI variance)

Catches regressions where:
  - parser re-opens the PDF per page (would take minutes)
  - OCR runs on every page despite skip-text-pages (would take minutes)
  - slicer loads the full parsed JSON instead of streaming blocks
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.main import create_app


def _make_50_page_pdf() -> bytes:
    import fitz

    doc = fitz.open()
    for page_num in range(1, 51):
        page = doc.new_page(width=595, height=842)
        # Heading.
        page.insert_text((72, 72), f"Section {page_num}: Nickel Laterite Processing", fontsize=16)
        # Two paragraphs of body text (each > 50 chars to trigger skip-text-pages).
        page.insert_text(
            (72, 110),
            f"Page {page_num} paragraph 1: acid leaching at 80°C with 150 g/L sulfuric acid concentration.",
            fontsize=11,
        )
        page.insert_text(
            (72, 130),
            f"Page {page_num} paragraph 2: nickel recovery was measured at 87 percent under these conditions.",
            fontsize=11,
        )
        # A bullet list.
        page.insert_text((72, 160), "• pH maintained at 1.5", fontsize=11)
        page.insert_text((72, 180), "• Residence time 4 hours", fontsize=11)
        page.insert_text((72, 200), "• Solids content 30%", fontsize=11)
    return doc.tobytes()


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_50_page_pdf_pipeline(client: TestClient):
    pdf_bytes = _make_50_page_pdf()
    print(f"\n[setup] 50-page PDF size: {len(pdf_bytes)} bytes")

    # 1. Upload
    files = {"file": ("perf_test_50p.pdf", pdf_bytes, "application/pdf")}
    r = client.post("/api/v1/documents/upload", files=files)
    assert r.status_code == 201, r.text
    document_id = r.json()["data"]["document_id"]

    # 2. Storage upload
    r = client.post(
        "/api/v1/storage/upload",
        files=files,
        data={"document_id": document_id},
    )
    assert r.status_code == 201

    # 3. Parse — this is the critical performance test.
    t0 = time.perf_counter()
    r = client.post("/api/v1/parser/parse-document", json={"document_id": document_id})
    parse_elapsed = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    parsed = r.json()
    assert parsed["status"] == "real"
    pdata = parsed["data"]
    print(f"\n[parse] backend={pdata['parser_backend']} pages={pdata['page_count']} blocks={pdata['block_count']} elapsed={parse_elapsed:.2f}s")
    assert pdata["page_count"] == 50, f"expected 50 pages, got {pdata['page_count']}"
    assert pdata["block_count"] >= 50, f"expected ≥50 blocks, got {pdata['block_count']}"
    assert pdata["parser_backend"].startswith("pymupdf"), f"expected pymupdf backend, got {pdata['parser_backend']}"

    # 4. OCR — should skip ALL 50 pages (text-rich).
    t0 = time.perf_counter()
    r = client.post(
        "/api/v1/ocr/run-document",
        json={
            "document_id": document_id,
            "options": {
                "preferred_backend": "auto",
                "skip_text_pages": True,
                "skip_text_min_chars": 50,
                "fallback_to_mock": True,
            },
        },
    )
    ocr_elapsed = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    ocr = r.json()
    print(f"[ocr] status={ocr['status']} elapsed={ocr_elapsed:.2f}s")
    assert ocr["status"] == "skipped", f"expected skipped, got {ocr['status']}"
    assert ocr["data"]["skipped_count"] == 50, f"expected 50 skipped pages, got {ocr['data']['skipped_count']}"

    # 5. Slicer — should produce slices from 50 pages of blocks.
    t0 = time.perf_counter()
    r = client.post("/api/v1/slicer/slice-document", json={"document_id": document_id})
    slice_elapsed = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    sliced = r.json()["data"]
    print(f"[slicer] slices={sliced['slice_count']} blocks={sliced['block_count']} elapsed={slice_elapsed:.2f}s")
    assert sliced["slice_count"] >= 10, f"expected ≥10 slices for 50 pages, got {sliced['slice_count']}"
    assert sliced["block_count"] == pdata["block_count"]

    # 6. Total time budget — generous to allow CI variance.
    total = parse_elapsed + ocr_elapsed + slice_elapsed
    print(f"\n[total] parse+ocr+slice = {total:.2f}s")
    assert total < 30.0, f"pipeline took {total:.2f}s, expected <30s — possible regression"
