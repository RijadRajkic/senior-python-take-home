"""Text extraction from PDF and DOCX files."""

from __future__ import annotations

import io
import re

import pypdf
from docx import Document as DocxDocument

PDF_MIME_TYPES = {"application/pdf"}
DOCX_MIME_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

PDF_EXTS = {".pdf"}
DOCX_EXTS = {".docx"}


class UnsupportedFormatError(ValueError):
    pass


class ParseError(RuntimeError):
    pass


_WS_RE = re.compile(r"[ \t]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WS_RE.sub(" ", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def _from_pdf(data: bytes) -> str:
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
    except Exception as exc:  # pragma: no cover - pypdf raises many types
        raise ParseError(f"Failed to read PDF: {exc}") from exc
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return _normalize("\n\n".join(pages))


def _from_docx(data: bytes) -> str:
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"Failed to read DOCX: {exc}") from exc
    paragraphs = [p.text for p in doc.paragraphs]
    # Include tables too - contracts often use them.
    for table in doc.tables:
        for row in table.rows:
            paragraphs.append(" | ".join(cell.text for cell in row.cells))
    return _normalize("\n".join(paragraphs))


def extract_text(
    data: bytes,
    *,
    content_type: str | None = None,
    filename: str | None = None,
) -> str:
    """Extract plain text from a contract file.

    Dispatches on content_type when available, falling back to the filename extension.
    """
    ct = (content_type or "").lower()
    ext = ""
    if filename:
        dot = filename.rfind(".")
        if dot != -1:
            ext = filename[dot:].lower()

    if ct in PDF_MIME_TYPES or ext in PDF_EXTS:
        return _from_pdf(data)
    if ct in DOCX_MIME_TYPES or ext in DOCX_EXTS:
        return _from_docx(data)
    raise UnsupportedFormatError(
        f"Unsupported file type (content_type={content_type!r}, filename={filename!r}). "
        "Supported: PDF, DOCX."
    )
