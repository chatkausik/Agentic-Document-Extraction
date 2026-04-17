"""Normalise any supported input file to a PDF so the rest of the pipeline
is uniform.

Routing by extension:
    .pdf                  → pass through (no conversion)
    .docx / .pptx / .ppt  → LibreOffice headless (`soffice --convert-to pdf`)
    .html / .htm          → xhtml2pdf (pure Python, no native deps)
    .md                   → markdown → HTML → xhtml2pdf
    .txt                  → wrapped as `<pre>` HTML → xhtml2pdf

Converted PDFs are cached under ``storage/documents/_converted/``; subsequent
calls return the cached path if mtime matches.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from .paths import DOCUMENTS, ensure_dirs

logger = logging.getLogger(__name__)

SUPPORTED_EXTS: set[str] = {
    ".pdf",
    ".docx",
    ".ppt", ".pptx",
    ".html", ".htm",
    ".md",
    ".txt",
}

CONVERTED_DIR = DOCUMENTS / "_converted"


class ConvertError(RuntimeError):
    """Raised when a document can't be converted (e.g., missing binary)."""


def _cache_path(src: Path) -> Path:
    ensure_dirs()
    CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
    # Include the original extension so `note.md` and `note.html` don't collide.
    ext_tag = src.suffix.lower().lstrip(".") or "bin"
    return CONVERTED_DIR / f"{src.stem}__{ext_tag}.pdf"


def _cache_is_fresh(src: Path, dst: Path) -> bool:
    return dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime


def _soffice_convert(src: Path, dst: Path) -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise ConvertError(
            "LibreOffice not found (need `soffice` on $PATH). "
            "Install with `brew install --cask libreoffice`."
        )
    out_dir = dst.parent
    cmd = [
        soffice, "--headless",
        "--convert-to", "pdf",
        "--outdir", str(out_dir),
        str(src),
    ]
    logger.info("convert: running %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise ConvertError(
            f"soffice failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    produced = out_dir / f"{src.stem}.pdf"
    if not produced.exists():
        raise ConvertError(f"soffice produced no output for {src}")
    if produced != dst:
        produced.replace(dst)


def _html_to_pdf(html: str, dst: Path) -> None:
    from xhtml2pdf import pisa

    with dst.open("wb") as out:
        status = pisa.CreatePDF(html, dest=out)
    if status.err:
        raise ConvertError(f"xhtml2pdf reported {status.err} errors rendering HTML")


def _markdown_to_html(md_text: str) -> str:
    import markdown as md

    body = md.markdown(md_text, extensions=["tables", "fenced_code"])
    return f"<html><body>{body}</body></html>"


def _txt_to_html(txt: str) -> str:
    # Escape minimally and wrap in <pre>; xhtml2pdf preserves whitespace.
    escaped = (
        txt.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return f"<html><body><pre>{escaped}</pre></body></html>"


def to_pdf(path: str | Path) -> Path:
    """Return a PDF path for ``path`` (converting if needed). Cached."""
    src = Path(path)
    ext = src.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ConvertError(
            f"Unsupported extension {ext!r}. Supported: {sorted(SUPPORTED_EXTS)}"
        )
    if ext == ".pdf":
        return src

    dst = _cache_path(src)
    if _cache_is_fresh(src, dst):
        logger.info("convert: cache hit for %s", src.name)
        return dst

    if ext in {".docx", ".ppt", ".pptx"}:
        _soffice_convert(src, dst)
    elif ext in {".html", ".htm"}:
        _html_to_pdf(src.read_text(encoding="utf-8", errors="replace"), dst)
    elif ext == ".md":
        _html_to_pdf(_markdown_to_html(src.read_text(encoding="utf-8", errors="replace")), dst)
    elif ext == ".txt":
        _html_to_pdf(_txt_to_html(src.read_text(encoding="utf-8", errors="replace")), dst)
    else:  # pragma: no cover — SUPPORTED_EXTS guards this
        raise ConvertError(f"No converter wired for {ext}")

    logger.info("convert: %s → %s", src.name, dst)
    return dst
