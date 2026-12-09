"""Extract readable text from uploaded documents."""

from __future__ import annotations

from pathlib import Path

MAX_FILE_CHARS = 80_000

from .ingestion import TEXT_TYPES

TEXT_SUFFIXES = TEXT_TYPES


def _truncate(text: str) -> str:
    if len(text) > MAX_FILE_CHARS:
        return text[:MAX_FILE_CHARS] + f"\n\n[Truncated; original length {len(text)} chars]"
    return text


def extract_docx(path: Path) -> str:
    from docx import Document as DocxDocument

    doc = DocxDocument(str(path))
    parts: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    text = "\n\n".join(parts)
    if len(text) > MAX_FILE_CHARS:
        raise ValueError("Extracted text budget exceeded")
    return text


def read_upload_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        from .ingestion import validate_upload

        raw = validate_upload(path)
        return _truncate(raw)
    if suffix == ".docx":
        try:
            from .ingestion import validate_upload

            return validate_upload(path)
        except Exception:  # noqa: BLE001
            raise ValueError("Word document unavailable or invalid") from None
    if suffix == ".doc":
        return f"[Legacy .doc is not supported inline. Convert to .docx or .md: {path.name}]"
    return f"[Binary or unsupported file skipped for inline context: {path.name}]"
