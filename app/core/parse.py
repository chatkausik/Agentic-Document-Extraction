"""Parse API equivalent: PDF → structured markdown via Claude native PDF input.

If the PDF has no embedded text layer (a scan), we fall back to a local
Tesseract OCR pre-pass and hand the raw OCR text to Claude for markdown
structuring instead of sending the PDF as image.
"""
from __future__ import annotations

import logging
from pathlib import Path

from .claude_client import OPUS, call, pdf_block, text_block
from .convert import SUPPORTED_EXTS, to_pdf
from .ocr import OCRUnavailableError, ocr_pdf, pdf_has_text_layer
from .paths import PARSED, PO_PARSED, doc_id_from_path, ensure_dirs

logger = logging.getLogger(__name__)

PARSE_SYSTEM = """You are a precise document parser. Convert the supplied PDF \
into faithful GitHub-flavored Markdown.

Rules:
- Preserve every heading, label, value, and unit exactly as shown.
- Render tables using pipe syntax; keep column order.
- Never invent, summarise, or drop content.
- Use `**label:** value` for key/value fields outside tables.
- Preserve measurement units (mg/dL, g/L, %, etc.) attached to the value.
- Include page breaks as `\\n\\n---\\n\\n` between pages if the PDF has many.
- Output *only* the markdown — no preamble, no commentary.
"""

OCR_STRUCTURE_SYSTEM = """You are a precise document structurer. The user will \
supply raw OCR text from a scanned lab report (page breaks shown as `---`). \
Convert it into faithful GitHub-flavored Markdown following the same rules as \
a PDF parser.

Rules:
- Preserve every heading, label, value, and unit exactly as shown — do NOT \
correct OCR typos on numbers/units/names.
- Render tables using pipe syntax; keep column order.
- Never invent, summarise, or drop content.
- Use `**label:** value` for key/value fields outside tables.
- Preserve measurement units (mg/dL, g/L, %, etc.) attached to the value.
- Keep page breaks as `\\n\\n---\\n\\n`.
- Output *only* the markdown — no preamble, no commentary.
"""


def _parse_pdf_to_markdown(pdf_path: Path, *, model: str, ocr_fallback: bool) -> str:
    """Run the Claude-based PDF→markdown pipeline *without* touching the cache."""
    use_ocr = False
    if ocr_fallback:
        if not pdf_has_text_layer(pdf_path):
            logger.info("parse: %s has no text layer — using OCR fallback", pdf_path.name)
            use_ocr = True

    if use_ocr:
        try:
            ocr_text = ocr_pdf(pdf_path)
        except OCRUnavailableError as exc:
            logger.warning("parse: OCR unavailable (%s) — falling back to Claude vision", exc)
            use_ocr = False

    if use_ocr:
        logger.info("parse: structuring OCR text for %s via Claude", pdf_path.name)
        messages = [
            {
                "role": "user",
                "content": [
                    text_block(
                        "Raw OCR text from a scanned PDF:\n\n```\n"
                        + ocr_text
                        + "\n```\n\nConvert to markdown following the rules."
                    ),
                ],
            }
        ]
        return call(OCR_STRUCTURE_SYSTEM, messages, model=model, max_tokens=8000)

    logger.info("parse: calling Claude on %s", pdf_path.name)
    messages = [
        {
            "role": "user",
            "content": [
                pdf_block(pdf_path),
                text_block("Parse this PDF into markdown following the rules above."),
            ],
        }
    ]
    return call(PARSE_SYSTEM, messages, model=model, max_tokens=8000)


def parse_pdf(
    pdf_path: str | Path,
    *,
    model: str = OPUS,
    cache: bool = True,
    ocr_fallback: bool = True,
) -> str:
    """Return the parsed markdown for a PDF. Cached to ``storage/parsed/<id>.md``.

    If ``ocr_fallback`` is True (default) and the PDF has no extractable
    text layer, Tesseract runs locally and its output is passed to Claude
    for markdown structuring instead of sending the PDF as image.
    """
    ensure_dirs()
    pdf_path = Path(pdf_path)
    doc_id = doc_id_from_path(pdf_path)
    out_path = PARSED / f"{doc_id}.md"

    if cache and out_path.exists():
        logger.info("parse: cache hit for %s", doc_id)
        md = out_path.read_text()
        po_out = PO_PARSED / f"{doc_id}_markdown.md"
        if not po_out.exists():
            po_out.write_text(md)
        return md

    md = _parse_pdf_to_markdown(pdf_path, model=model, ocr_fallback=ocr_fallback)
    out_path.write_text(md)
    (PO_PARSED / f"{doc_id}_markdown.md").write_text(md)
    return md


def parse_many(
    pdf_paths: list[str | Path],
    *,
    model: str = OPUS,
    ocr_fallback: bool = True,
) -> dict[str, str]:
    """Parse several PDFs sequentially (cheap on cache hit)."""
    return {
        doc_id_from_path(p): parse_pdf(p, model=model, ocr_fallback=ocr_fallback)
        for p in pdf_paths
    }


def parse_document(
    path: str | Path,
    *,
    model: str = OPUS,
    cache: bool = True,
    ocr_fallback: bool = True,
) -> str:
    """Parse any supported document (PDF / DOCX / PPT(X) / HTML / MD / TXT).

    Non-PDF inputs are converted to PDF first via :mod:`app.core.convert`,
    then routed through the normal :func:`parse_pdf` path.
    """
    p = Path(path)
    if p.suffix.lower() not in SUPPORTED_EXTS:
        raise ValueError(
            f"Unsupported file extension {p.suffix!r}. "
            f"Supported: {sorted(SUPPORTED_EXTS)}"
        )
    ensure_dirs()
    doc_id = doc_id_from_path(p)
    out_path = PARSED / f"{doc_id}.md"
    if cache and out_path.exists():
        logger.info("parse_document: cache hit for %s", doc_id)
        return out_path.read_text()
    pdf_path = to_pdf(p)
    md = _parse_pdf_to_markdown(pdf_path, model=model, ocr_fallback=ocr_fallback)
    out_path.write_text(md)
    return md


def parse_documents(
    paths: list[str | Path],
    *,
    model: str = OPUS,
    ocr_fallback: bool = True,
) -> dict[str, str]:
    """Parse several documents of any supported type."""
    return {
        doc_id_from_path(p): parse_document(p, model=model, ocr_fallback=ocr_fallback)
        for p in paths
    }
