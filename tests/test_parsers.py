"""Tests for the file parsers."""

from __future__ import annotations

import io

import pytest
from docx import Document as DocxDocument
from pypdf import PdfWriter

from app.services.parsers import (
    UnsupportedFormatError,
    extract_text,
)


def _minimal_pdf_bytes() -> bytes:
    # Build a tiny valid PDF with pypdf (blank page; text extraction will be empty
    # but parse path is exercised). For content, we use a real sample instead.
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _docx_bytes(text: str) -> bytes:
    doc = DocxDocument()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_extract_docx_roundtrip():
    text = "Section 1. Confidentiality.\nThe parties agree to keep info secret."
    data = _docx_bytes(text)
    out = extract_text(data, filename="sample.docx")
    assert "Confidentiality" in out
    assert "parties agree" in out


def test_extract_pdf_valid():
    data = _minimal_pdf_bytes()
    # Blank PDF: parsing succeeds, text is empty.
    out = extract_text(data, content_type="application/pdf")
    assert isinstance(out, str)


def test_extract_unsupported_type():
    with pytest.raises(UnsupportedFormatError):
        extract_text(b"hello", filename="notes.txt")


def test_dispatch_by_extension_when_no_mime():
    data = _docx_bytes("hi")
    out = extract_text(data, filename="x.DOCX")  # case-insensitive
    assert "hi" in out
