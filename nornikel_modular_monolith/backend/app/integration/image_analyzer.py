"""Image analysis module — extracts images from PDFs and analyzes them with VLM.

Pipeline:
  1. Extract images from PDF pages using PyMuPDF (fitz)
  2. For each image, send to VLM (z-ai vision CLI / glm-4.6v)
  3. VLM determines: is this image useful (contains data, diagrams, charts)?
  4. If useful: generate text description → store as a synthetic text block
  5. The text block flows into slicer → entities → relations like normal text

This makes image content searchable and analyzable alongside text.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def extract_images_from_pdf(pdf_path: str | Path, output_dir: str | Path) -> list[dict[str, Any]]:
    """Extract all images from a PDF file using PyMuPDF.

    Args:
        pdf_path: Path to the PDF file.
        output_dir: Directory to save extracted images.

    Returns:
        List of {image_id, page_number, width, height, file_path, format} dicts.
    """
    import fitz  # PyMuPDF

    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    images: list[dict[str, Any]] = []
    doc = fitz.open(str(pdf_path))

    for page_num in range(len(doc)):
        page = doc[page_num]
        image_list = page.get_images(full=True)

        for img_index, img_info in enumerate(image_list):
            xref = img_info[0]
            try:
                pix = fitz.Pixmap(doc, xref)
                if pix.n - pix.alpha >= 4:  # CMYK → convert to RGB
                    pix = fitz.Pixmap(fitz.csRGB, pix)

                img_id = f"img-p{page_num + 1}-{img_index + 1}"
                img_filename = f"{img_id}.png"
                img_path = output_dir / img_filename

                pix.save(str(img_path))
                images.append({
                    "image_id": img_id,
                    "page_number": page_num + 1,
                    "width": pix.width,
                    "height": pix.height,
                    "file_path": str(img_path),
                    "format": "png",
                    "xref": xref,
                })
                pix = None  # free memory
            except Exception as e:
                print(f"[image_extract] Failed to extract image {xref} on page {page_num + 1}: {e}")
                continue

    doc.close()
    return images


def analyze_image_with_vlm(image_path: str, timeout: int = 30) -> dict[str, Any] | None:
    """Analyze an image using the z-ai vision CLI (glm-4.6v model).

    Args:
        image_path: Path to the image file.
        timeout: Maximum seconds to wait for the VLM response.

    Returns:
        {
            "is_useful": bool,       — does the image contain useful data/diagram/chart?
            "description": str,      — text description of the image content
            "extracted_data": str,   — any text/numbers visible in the image
        }
        Or None if analysis failed.
    """
    prompt = (
        "Проанализируй это изображение из технического/научного документа. "
        "Ответь в формате JSON:\n"
        '{"is_useful": true/false, "description": "краткое описание что на изображении", '
        '"extracted_data": "все видимые тексты, числа, подписи осей, заголовки таблиц"}\n\n'
        "Критерий полезности: изображение считается полезным, если оно содержит:\n"
        "- График с данными (оси, легенда, числовые значения)\n"
        "- Таблицу с числовыми данными\n"
        "- Схему/диаграмму процесса с подписями\n"
        "- Карту/геологический разрез с обозначениями\n"
        "- Фотографию образца с масштабом\n"
        "Не полезно: декоративные элементы, логотипы, пустые страницы, разделители."
    )

    # Use z-ai vision CLI
    output_json = tempfile.mktemp(suffix=".json")
    cmd = [
        "z-ai", "vision",
        "-p", prompt,
        "-i", image_path,
        "-o", output_json,
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            print(f"[vlm] z-ai vision failed (exit {result.returncode}): {result.stderr[:200]}")
            return None

        # Read output JSON
        if not os.path.exists(output_json):
            # Try parsing stdout
            output = result.stdout.strip()
        else:
            with open(output_json, "r", encoding="utf-8") as f:
                output = f.read().strip()

        # Clean up
        if os.path.exists(output_json):
            os.unlink(output_json)

        # Parse JSON from output (may be wrapped in markdown code block)
        if "```json" in output:
            output = output.split("```json")[1].split("```")[0].strip()
        elif "```" in output:
            output = output.split("```")[1].split("```")[0].strip()

        parsed = json.loads(output)
        return {
            "is_useful": bool(parsed.get("is_useful", False)),
            "description": str(parsed.get("description", "")),
            "extracted_data": str(parsed.get("extracted_data", "")),
        }
    except subprocess.TimeoutExpired:
        print(f"[vlm] z-ai vision timed out after {timeout}s for {image_path}")
        return None
    except json.JSONDecodeError as e:
        print(f"[vlm] Failed to parse VLM response as JSON: {e}")
        return None
    except FileNotFoundError:
        print("[vlm] z-ai CLI not found — skipping image analysis")
        return None
    except Exception as e:
        print(f"[vlm] Error analyzing image {image_path}: {e}")
        return None


def process_document_images(
    pdf_path: str | Path,
    document_id: str,
    data_root: str | Path,
    max_images: int = 20,
) -> list[dict[str, Any]]:
    """Extract + analyze all images from a PDF document.

    For each useful image, creates a synthetic text block that can be fed
    into the slicer alongside regular text blocks.

    Args:
        pdf_path: Path to the PDF file.
        document_id: Document ID for naming.
        data_root: Root data directory.
        max_images: Maximum images to analyze (skip rest to save time).

    Returns:
        List of synthetic text blocks from useful images:
        [{block_id, page_number, text, kind, metadata}, ...]
    """
    pdf_path = Path(pdf_path)
    images_dir = Path(data_root) / "images" / document_id
    images_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Extract images
    images = extract_images_from_pdf(pdf_path, images_dir)
    print(f"[image_analysis] Extracted {len(images)} images from {pdf_path.name}")

    if not images:
        return []

    # Step 2: Analyze each image with VLM (limit to max_images)
    synthetic_blocks: list[dict[str, Any]] = []
    analyzed = 0

    for img in images[:max_images]:
        analyzed += 1
        print(f"[image_analysis] Analyzing {img['image_id']} ({analyzed}/{min(len(images), max_images)})...")

        result = analyze_image_with_vlm(img["file_path"])
        if not result:
            continue

        if not result.get("is_useful"):
            print(f"  → not useful, skipping")
            continue

        # Build synthetic text block from image description
        description = result.get("description", "")
        extracted_data = result.get("extracted_data", "")
        text_parts = [f"[ИЗОБРАЖЕНИЕ: {description}]"]
        if extracted_data:
            text_parts.append(f"[ДАННЫЕ ИЗ ИЗОБРАЖЕНИЯ: {extracted_data}]")

        synthetic_blocks.append({
            "block_id": f"img-block-{img['image_id']}",
            "block_type": "image_description",
            "page_number": img["page_number"],
            "text": "\n".join(text_parts),
            "kind": "image_description",
            "metadata": {
                "source_image": img["image_id"],
                "image_width": img["width"],
                "image_height": img["height"],
                "vlm_description": description,
                "vlm_extracted_data": extracted_data,
            },
        })
        print(f"  → useful! Description: {description[:100]}...")

    print(f"[image_analysis] Done: {len(synthetic_blocks)} useful images out of {analyzed} analyzed")
    return synthetic_blocks
