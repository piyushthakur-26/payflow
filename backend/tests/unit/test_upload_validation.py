"""Upload validation: only real PDF/PNG/JPG invoices within the limits reach the agents."""

from __future__ import annotations

import io
import re

import pytest
from PIL import Image

from backend.datagen.render import render_pdf
from backend.guardrails.document import (
    UploadRejected,
    load_document,
    safe_file_name,
    validate_upload,
)
from backend.tests.helpers import spec

MB = 1024 * 1024
LIMITS = {"max_bytes": 5 * MB, "max_pages": 5}


def png(width: int = 200, height: int = 100) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_a_generated_invoice_passes() -> None:
    doc, name = validate_upload(render_pdf(spec("clean")), "INV 001.pdf", **LIMITS)
    assert doc.mime_type == "application/pdf" and name == "INV 001.pdf"


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"", "a.pdf", "empty"),
        (b"MZ\x90\x00 not an invoice", "a.pdf", "Only PDF, PNG and JPG"),
        (b"<html><script>alert(1)</script>", "a.pdf", "Only PDF, PNG and JPG"),
        (b"%PDF-1.7\n1 0 obj << /Encrypt 2 0 R >>", "a.pdf", "Password-protected"),
        (b"%PDF-1.7 broken", "a.pdf", "could not be read"),
        (b"\x89PNG\r\n\x1a\n truncated", "a.png", "image could not be read"),
    ],
)
def test_bad_files_are_refused_with_a_clear_message(data: bytes, name: str, message: str) -> None:
    with pytest.raises(UploadRejected, match=message):
        validate_upload(data, name, **LIMITS)


def test_size_limit() -> None:
    with pytest.raises(UploadRejected, match="larger than 5 MB"):
        load_document(b"%PDF-" + b"0" * (5 * MB), **LIMITS)


def test_page_limit() -> None:
    with pytest.raises(UploadRejected, match="at most 1"):
        load_document(_two_page_pdf(), max_bytes=5 * MB, max_pages=1)


def _two_page_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 750, "page one")
    c.showPage()
    c.drawString(100, 750, "page two")
    c.save()
    return buf.getvalue()


def test_huge_image_dimensions_are_refused() -> None:
    with pytest.raises(UploadRejected, match="too large"):
        validate_upload(png(8000, 6000), "scan.png", **LIMITS)


def test_extension_must_match_content() -> None:
    with pytest.raises(UploadRejected, match=re.escape("named .png")):
        validate_upload(render_pdf(spec("clean")), "invoice.png", **LIMITS)
    with pytest.raises(UploadRejected, match=re.escape("Only .pdf, .png and .jpg")):
        validate_upload(png(), "invoice.exe", **LIMITS)
    doc, _ = validate_upload(png(), "scan", **LIMITS)  # no extension: the content decides
    assert doc.mime_type == "image/png"


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\inv.pdf", "inv.pdf"),
        ("inv<script>.pdf", "inv_script_.pdf"),
        ("\x00\x1b[31m.pdf", "___31m.pdf"),
        ("", "invoice"),
        (None, "invoice"),
        ("a" * 300 + ".pdf", "a" * 116 + ".pdf"),
    ],
)
def test_file_names_are_display_only_and_safe(raw: str | None, safe: str) -> None:
    assert safe_file_name(raw) == safe
