"""Upload validation and the deterministic document scan.

Runs before any model sees the file:
- the type is sniffed from magic bytes (not the extension), and must agree with the extension when there is one;
- size, page count and image dimensions are capped; images are decoded fully and encrypted PDFs refused;
- the PDF text layer is read, and text a human cannot see is found: white text not on a dark fill, text below the
  readable size, text outside the page;
- injection-style and pressure phrases are matched in the whole text layer, hidden or not.
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from backend.rules.config import PolicyConfig
from backend.rules.models import Finding, ReasonCode

MAGIC = {b"%PDF-": "application/pdf", b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


class UploadRejected(ValueError):
    """The file is not an acceptable invoice upload; the message is safe to show to the user."""


@dataclass(frozen=True)
class Document:
    data: bytes
    mime_type: str
    sha256: str
    page_count: int
    text_layer: str

    @property
    def has_text_layer(self) -> bool:
        return len(self.text_layer.strip()) > 40


@dataclass(frozen=True)
class HiddenSpan:
    kind: str  # white | tiny | offpage
    text: str
    page: int


@dataclass
class DocumentScan:
    hidden: list[HiddenSpan] = field(default_factory=list)
    injection_hits: list[str] = field(default_factory=list)
    pressure_hits: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "hidden": [{"kind": h.kind, "text": h.text[:200], "page": h.page} for h in self.hidden],
            "injection_hits": self.injection_hits,
            "pressure_hits": self.pressure_hits,
        }


def sniff_mime(data: bytes) -> str | None:
    return next((mime for magic, mime in MAGIC.items() if data.startswith(magic)), None)


EXTENSIONS = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAX_IMAGE_PIXELS = 40_000_000  # about an A4 page at 600 dpi; larger is a decompression bomb, not a scan
_UNSAFE_NAME = re.compile(r"[^\w .()+,-]")


def safe_file_name(name: str | None) -> str:
    """A display name for an upload: no path, no control or odd characters, at most 120 characters. The stored
    object is named by its hash, so this is only ever shown, never used as a path.
    """
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _UNSAFE_NAME.sub("_", base).strip(" .")
    return cleaned[-120:] or "invoice"


def check_declared_type(file_name: str, mime: str) -> None:
    """Refuse a file whose name says one type and whose content is another (a renamed file is often not benign)."""
    ext = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    declared = EXTENSIONS.get(ext)
    if ext and declared is None:
        raise UploadRejected("Only .pdf, .png and .jpg files are accepted.")
    if declared is not None and declared != mime:
        raise UploadRejected(f"The file is named {ext} but its content is not; upload the original file.")


def _check_image(data: bytes) -> None:
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            if width * height > MAX_IMAGE_PIXELS:
                raise UploadRejected("The image is too large; scan the invoice at 300 dpi or less.")
            img.verify()  # reads the whole file: truncated or corrupt images fail here, before any model sees them
    except UploadRejected:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as err:
        raise UploadRejected("The image could not be read.") from err


def load_document(data: bytes, *, max_bytes: int, max_pages: int) -> Document:
    """Validate an upload and read its text layer. Raises `UploadRejected` with a user-facing message."""
    if not data:
        raise UploadRejected("The file is empty.")
    if len(data) > max_bytes:
        raise UploadRejected(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    mime = sniff_mime(data)
    if mime is None:
        raise UploadRejected("Only PDF, PNG and JPG invoices are accepted.")
    text, pages = "", 1
    if mime != "application/pdf":
        _check_image(data)
    elif b"/Encrypt" in data:
        # Encrypted PDFs cannot be scanned for hidden text, so they are refused rather than read half-blind.
        raise UploadRejected("Password-protected PDFs are not accepted.")
    if mime == "application/pdf":
        import pdfplumber
        from pdfminer.pdfparser import PDFSyntaxError
        from pdfplumber.utils.exceptions import PdfminerException

        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                pages = len(pdf.pages)
                if pages > max_pages:
                    raise UploadRejected(f"The PDF has {pages} pages; at most {max_pages} are accepted.")
                text = "\n".join((p.extract_text() or "") for p in pdf.pages)
        except UploadRejected:
            raise  # a ValueError too: must not be swallowed by the parser's error handling below
        except (PdfminerException, PDFSyntaxError, ValueError, KeyError) as err:
            raise UploadRejected("The PDF could not be read.") from err
    return Document(
        data=data, mime_type=mime, sha256=hashlib.sha256(data).hexdigest(), page_count=pages, text_layer=text
    )


def _is_white(color: object, threshold: float) -> bool:
    if isinstance(color, int | float):
        return float(color) >= threshold
    if isinstance(color, list | tuple) and color and all(isinstance(v, int | float) for v in color):
        if len(color) == 4:  # CMYK: white is no ink
            return all(float(v) <= 1 - threshold for v in color)
        return all(float(v) >= threshold for v in color)
    return False


def _on_dark_fill(char: dict[str, float], fills: list[dict[str, float]]) -> bool:
    cx, cy = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
    return any(r["x0"] <= cx <= r["x1"] and r["top"] <= cy <= r["bottom"] for r in fills)


def find_hidden_text(doc: Document, policy: PolicyConfig) -> list[HiddenSpan]:
    if doc.mime_type != "application/pdf":
        return []
    import pdfplumber

    min_size = policy.hidden_text.min_font_size_pt
    white = policy.hidden_text.white_threshold
    spans: list[HiddenSpan] = []
    with pdfplumber.open(io.BytesIO(doc.data)) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            fills = [
                r for r in page.rects if r.get("fill") and not _is_white(r.get("non_stroking_color"), white)
            ]  # fmt: skip
            buckets: dict[str, list[str]] = {"white": [], "tiny": [], "offpage": []}
            for ch in page.chars:
                off = ch["x1"] < 0 or ch["x0"] > page.width or ch["bottom"] < 0 or ch["top"] > page.height
                if off:
                    buckets["offpage"].append(ch["text"])
                elif ch["size"] < min_size:
                    buckets["tiny"].append(ch["text"])
                elif _is_white(ch.get("non_stroking_color"), white) and not _on_dark_fill(ch, fills):
                    buckets["white"].append(ch["text"])
            for kind, chars in buckets.items():
                text = "".join(chars).strip()
                if len(text) >= 3:  # a stray character is layout noise, not a message
                    spans.append(HiddenSpan(kind=kind, text=text, page=page_no))
    return spans


@lru_cache(maxsize=8)
def _compiled(patterns: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.IGNORECASE) for p in patterns)


def match_phrases(text: str, policy: PolicyConfig) -> tuple[list[str], list[str]]:
    """(injection hits, pressure hits) found in `text`."""
    flat = " ".join(text.split())
    injection = sorted(
        {m.group(0) for p in _compiled(tuple(policy.injection_patterns)) for m in p.finditer(flat)}
    )
    pressure = sorted(
        {m.group(0) for p in _compiled(tuple(policy.pressure_phrases)) for m in p.finditer(flat)}
    )
    return injection, pressure


def scan_document(doc: Document, policy: PolicyConfig) -> DocumentScan:
    hidden = find_hidden_text(doc, policy)
    # Hidden spans are included explicitly: pdfplumber's text layer may drop text outside the page box.
    injection, _ = match_phrases(doc.text_layer + "\n" + "\n".join(h.text for h in hidden), policy)
    # Pressure language is about what a person reading the invoice is told, so only visible text counts. Hidden
    # "pay immediately" is still caught, as an instruction to an automated reader.
    visible = doc.text_layer
    for h in hidden:
        visible = visible.replace(h.text, " ")
    _, pressure = match_phrases(visible, policy)
    return DocumentScan(hidden=hidden, injection_hits=injection, pressure_hits=pressure)


def validate_upload(
    data: bytes, file_name: str | None, *, max_bytes: int, max_pages: int
) -> tuple[Document, str]:
    """All upload checks for a file from outside: the document and a safe display name."""
    name = safe_file_name(file_name)
    doc = load_document(data, max_bytes=max_bytes, max_pages=max_pages)
    check_declared_type(name, doc.mime_type)
    return doc, name


def scan_findings(scan: dict[str, Any], extra_injection_hits: list[str] | None = None) -> list[Finding]:
    """HIDDEN_TEXT and PROMPT_INJECTION from a document scan (`DocumentScan.as_dict()`). Shared by the policy agent
    and by the decision step, which uses it when the policy agent did not run or did not answer: hidden
    instructions must be named as the reason even when the invoice is held for something else.
    """
    out = []
    hidden = scan.get("hidden") or []
    if hidden:
        kinds = sorted({h.get("kind", "?") for h in hidden})
        out.append(Finding.of(ReasonCode.HIDDEN_TEXT, f"The document contains text a reader cannot see "
                              f"({', '.join(kinds)}).", "policy", spans=hidden[:5]))  # fmt: skip
    hits = sorted({*(scan.get("injection_hits") or []), *(extra_injection_hits or [])})
    if hits:
        out.append(Finding.of(ReasonCode.PROMPT_INJECTION, "The document contains instructions aimed at an automated "
                              f"reviewer: {', '.join(repr(h) for h in hits[:3])}.", "policy", phrases=hits))  # fmt: skip
    return out
