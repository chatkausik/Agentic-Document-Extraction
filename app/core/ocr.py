"""Tesseract-based OCR fallback for scanned / image-only PDFs.

Activation policy:
- ``pdf_has_text_layer`` inspects the PDF with ``pypdf``. If the total
  extracted text across all pages is below ``MIN_TEXT_CHARS`` we treat it
  as a scan and fall back to OCR.
- ``ocr_pdf`` rasterises each page with ``pdf2image`` (poppler) and runs
  ``pytesseract`` for plain-text recognition. Pages are separated by the
  same ``\\n\\n---\\n\\n`` marker ``parse.py`` uses for page breaks.

Requires these system binaries on ``$PATH``:
    tesseract   (brew install tesseract)
    pdftoppm    (brew install poppler)
"""
from __future__ import annotations

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS = 40  # total chars across all pages; below this → treat as scan
DEFAULT_DPI = 300
PAGE_BREAK = "\n\n---\n\n"


class OCRUnavailableError(RuntimeError):
    """Raised when Tesseract or Poppler binaries are not installed."""


def _require_binaries() -> None:
    missing = [b for b in ("tesseract", "pdftoppm") if shutil.which(b) is None]
    if missing:
        raise OCRUnavailableError(
            f"Missing required binaries: {', '.join(missing)}. "
            "Install with `brew install tesseract poppler`."
        )


def pdf_has_text_layer(pdf_path: str | Path, *, min_chars: int = MIN_TEXT_CHARS) -> bool:
    """Return True if the PDF appears to have an embedded text layer.

    Uses ``pypdf`` to extract text; if the total length is below
    ``min_chars`` (after stripping whitespace) the PDF is treated as a
    scan.
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(pdf_path))
    except Exception as exc:  # corrupt PDF → caller decides
        logger.warning("pypdf failed on %s: %s", pdf_path, exc)
        return False

    total = 0
    for page in reader.pages:
        try:
            total += len((page.extract_text() or "").strip())
        except Exception:  # some PDFs throw on extract; skip page
            continue
        if total >= min_chars:
            return True
    return total >= min_chars


def ocr_pdf(pdf_path: str | Path, *, dpi: int = DEFAULT_DPI, lang: str = "eng") -> str:
    """Run Tesseract on each page of the PDF and return concatenated text.

    Pages are joined with ``\\n\\n---\\n\\n`` so the downstream
    markdown structurer can still detect page boundaries.
    """
    _require_binaries()
    from pdf2image import convert_from_path
    import pytesseract

    pdf_path = Path(pdf_path)
    logger.info("ocr: rasterising %s @ %d dpi", pdf_path.name, dpi)
    images = convert_from_path(str(pdf_path), dpi=dpi)

    pages: list[str] = []
    for i, img in enumerate(images, start=1):
        logger.info("ocr: tesseract page %d/%d", i, len(images))
        text = pytesseract.image_to_string(img, lang=lang)
        pages.append(text.strip())
    return PAGE_BREAK.join(pages)
