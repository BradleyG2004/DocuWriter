"""Render a completed document for in-browser preview.

DOCX is converted to semantic HTML with mammoth (headings, lists, tables,
highlighted runs). PDF pages are rasterised to PNG with PyMuPDF so the preview
is pixel-faithful. The HTML comes from a user-supplied document: the UI must
display it in a sandboxed iframe.
"""

import base64
from pathlib import Path
from typing import Literal, TypedDict

import fitz
import mammoth

# Keep Word's yellow highlight visible so reviewers can spot generated text.
_STYLE_MAP = "highlight[color='yellow'] => mark"
_PDF_ZOOM = 1.5
_MAX_PDF_PAGES = 30


class HtmlPreview(TypedDict):
    format: Literal["html"]
    html: str
    warnings: list[str]


class ImagesPreview(TypedDict):
    format: Literal["images"]
    pages: list[str]  # data: URIs
    total_pages: int


def render_docx_html(path: Path) -> HtmlPreview:
    with path.open("rb") as handle:
        result = mammoth.convert_to_html(handle, style_map=_STYLE_MAP)
    return {"format": "html", "html": result.value,
            "warnings": [str(message.message) for message in result.messages]}


def render_pdf_images(path: Path) -> ImagesPreview:
    pages: list[str] = []
    with fitz.open(path) as document:
        total = document.page_count
        for page in document.pages(0, min(total, _MAX_PDF_PAGES)):
            png = page.get_pixmap(matrix=fitz.Matrix(_PDF_ZOOM, _PDF_ZOOM)).tobytes("png")
            pages.append("data:image/png;base64," + base64.b64encode(png).decode("ascii"))
    return {"format": "images", "pages": pages, "total_pages": total}


def render_preview(path: Path) -> HtmlPreview | ImagesPreview:
    if path.suffix.lower() == ".docx":
        return render_docx_html(path)
    if path.suffix.lower() == ".pdf":
        return render_pdf_images(path)
    raise ValueError(f"Unsupported document format: {path.suffix}")
