"""Pull a short text sample out of a file so the model has something to read."""

from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

import exifread
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from tidy_mcp.core.models import FileInfo, FileKind

MAX_CHARS = 4000
_TEXT_SUFFIXES = {".txt", ".md", ".csv", ".rtf"}


def extract_text(info: FileInfo, max_chars: int = MAX_CHARS) -> str:
    """Return up to max_chars of readable text, or "" when there is none."""
    try:
        suffix = info.path.suffix.lower()
        if suffix == ".pdf":
            text = _pdf_text(info.path, max_chars)
        elif suffix == ".docx":
            text = "\n".join(p.text for p in Document(str(info.path)).paragraphs)
        elif suffix == ".xlsx":
            text = _xlsx_text(info.path, max_chars)
        elif suffix == ".pptx":
            text = _pptx_text(info.path, max_chars)
        elif info.kind == FileKind.CODE or suffix in _TEXT_SUFFIXES:
            with info.path.open("r", encoding="utf-8", errors="replace") as f:
                text = f.read(max_chars)
        else:
            text = ""
    except Exception:
        return ""
    return text[:max_chars].strip()


def _pdf_text(path: Path, max_chars: int) -> str:
    reader = PdfReader(str(path))
    parts: list[str] = []
    title = reader.metadata.title if reader.metadata else None
    if title:
        parts.append(f"Title: {title}")
    for page in reader.pages[:5]:
        parts.append(page.extract_text() or "")
        if sum(map(len, parts)) >= max_chars:
            break
    return "\n".join(parts)


def _xlsx_text(path: Path, max_chars: int) -> str:
    """Sample the first worksheet's header and up to five data rows."""
    parts: list[str] = []
    with closing(load_workbook(path, read_only=True, data_only=True, keep_links=False)) as book:
        if not book.worksheets:
            return ""
        sheet = book.worksheets[0]
        # Keep leading blank lines and formatting far from the data from inflating the sample.
        for row in sheet.iter_rows(max_row=50, max_col=64, values_only=True):
            line = "\t".join("" if v is None else str(v) for v in row).rstrip()
            if line:
                parts.append(line)
            if len(parts) >= 6 or sum(map(len, parts)) >= max_chars:
                break
    return "\n".join(parts)


def _pptx_text(path: Path, max_chars: int) -> str:
    parts: list[str] = []
    size = 0
    for line in _slide_lines(path):
        if not line.strip():
            continue
        parts.append(line)
        size += len(line) + 1
        if size >= max_chars:
            break
    return "\n".join(parts)


def _slide_lines(path: Path) -> Iterator[str]:
    for slide in Presentation(path).slides:
        title = slide.shapes.title
        if title is not None and title.text:
            yield title.text
        for shape in slide.shapes:
            if shape == title:
                continue
            if shape.has_text_frame and shape.text:
                yield shape.text
            elif shape.has_table:
                for row in shape.table.rows:
                    yield "\t".join(cell.text for cell in row.cells)


def photo_date(path: Path) -> datetime | None:
    """The date a photo was taken, from EXIF, if present."""
    try:
        with path.open("rb") as f:
            tags = exifread.process_file(f, details=False, stop_tag="DateTimeOriginal")
        value = tags.get("EXIF DateTimeOriginal")
        return datetime.strptime(str(value), "%Y:%m:%d %H:%M:%S") if value else None
    except Exception:
        return None
