"""Document -> Markdown conversion with a graceful fallback chain.

    MarkItDown  (fast, structure-aware: PDF/DOCX/PPTX/XLSX/...)
        v  (on failure or near-empty output)
    Unstructured  (robust partitioning)
        v  (on failure or near-empty output)
    OCR  (scanned PDFs / images via pytesseract)

All heavy parsers are imported lazily so importing this module never requires
them; a worker that lacks an optional parser simply falls through to the next.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class ConversionResult:
    markdown: str
    method: str  # markitdown | unstructured | ocr
    attempts: list[str]


def _markitdown(path: str) -> str:
    from markitdown import MarkItDown

    result = MarkItDown().convert(path)
    return result.text_content or ""


def _unstructured(path: str) -> str:
    from unstructured.partition.auto import partition

    elements = partition(filename=path)
    return "\n\n".join(str(el) for el in elements if str(el).strip())


def _ocr(path: str, mime_type: str | None) -> str:
    import pytesseract
    from PIL import Image

    is_pdf = (mime_type or "").endswith("pdf") or path.lower().endswith(".pdf")
    if is_pdf:
        from pdf2image import convert_from_path

        pages = convert_from_path(path)
        return "\n\n".join(pytesseract.image_to_string(page) for page in pages)
    return pytesseract.image_to_string(Image.open(path))


def convert(data: bytes, filename: str, mime_type: str | None = None) -> ConversionResult:
    suffix = os.path.splitext(filename)[1] or ""
    threshold = settings.ocr_min_chars_threshold
    attempts: list[str] = []
    errors: dict[str, str] = {}

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name

    try:
        for name, fn in (
            ("markitdown", lambda: _markitdown(tmp_path)),
            ("unstructured", lambda: _unstructured(tmp_path)),
            ("ocr", lambda: _ocr(tmp_path, mime_type)),
        ):
            attempts.append(name)
            try:
                markdown = (fn() or "").strip()
            except Exception as exc:  # noqa: BLE001 - record and fall through
                errors[name] = str(exc)
                logger.warning("converter %s failed for %s: %s", name, filename, exc)
                continue
            if len(markdown) >= threshold:
                return ConversionResult(markdown=markdown, method=name, attempts=attempts)
        raise RuntimeError(f"all converters failed/empty for {filename}: {errors}")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
