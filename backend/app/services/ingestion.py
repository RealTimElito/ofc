"""Bounded content validation before metadata or library copies become visible."""

import io
import json
import multiprocessing
import os
import resource
import zipfile
from pathlib import Path

from PIL import Image

from app.config import get_settings

TEXT_TYPES = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json"}
ALLOWED = TEXT_TYPES | {".docx"}
MAX_INFLATED = 32 * 1024 * 1024


def contained(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("Asset path is outside approved storage")
    return resolved


def validate_image(blob):
    if len(blob) > 2 * 1024 * 1024:
        raise ValueError("Image byte limit exceeded")
    with Image.open(io.BytesIO(blob)) as img:
        if (
            img.format not in ("PNG", "JPEG", "GIF", "WEBP")
            or img.width * img.height > 4_000_000
            or max(img.size) > 4096
        ):
            raise ValueError("Unsupported image or dimensions")
        img.verify()


def validate_docx(path):
    with zipfile.ZipFile(path) as z:
        members = z.infolist()
        if len(members) > 256 or sum(i.file_size for i in members) > MAX_INFLATED:
            raise ValueError("DOCX archive budget exceeded")
        if len({i.filename for i in members}) != len(members):
            raise ValueError("Duplicate ZIP entries")
        if "word/document.xml" not in z.namelist() or "[Content_Types].xml" not in z.namelist():
            raise ValueError("Not a Word document")
        for i in members:
            if i.filename.startswith("/") or ".." in Path(i.filename).parts or i.flag_bits & 1:
                raise ValueError("Unsafe archive member")
            if i.file_size > MAX_INFLATED or i.file_size > max(i.compress_size, 1) * 200:
                raise ValueError("DOCX inflation budget exceeded")
            lower = i.filename.lower()
            if any(x in lower for x in ("vbaproject", "embeddings/", "activex/")):
                raise ValueError("Active document content is not supported")
            if lower.endswith((".xml", ".rels")):
                data = z.read(i)
                if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
                    raise ValueError("XML entities are not permitted")
                if lower.endswith(".rels"):
                    from defusedxml.ElementTree import fromstring

                    if any(
                        r.attrib.get("TargetMode", "").lower() == "external"
                        for r in fromstring(data)
                    ):
                        raise ValueError("External DOCX relationships are not supported")
            if lower.startswith("word/media/"):
                validate_image(z.read(i))


def parser_limits():
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    # Bound additional allocations relative to this process's inherited address space.
    current = int(Path("/proc/self/statm").read_text().split()[0]) * os.sysconf("SC_PAGE_SIZE")
    resource.setrlimit(
        resource.RLIMIT_AS, (current + 256 * 1024 * 1024, current + 256 * 1024 * 1024)
    )


def _extract_worker(path, pipe):
    try:
        parser_limits()
        validate_docx(Path(path))
        from .docs import extract_docx

        pipe.send((True, extract_docx(Path(path))))
    except Exception:
        pipe.send((False, "Invalid, unsupported or over-budget DOCX"))
    finally:
        pipe.close()


def validate_upload(path: Path) -> str:
    if path.suffix.lower() not in ALLOWED:
        raise ValueError("Supported files: TXT, MD, CSV, TSV, JSON, DOCX")
    if path.stat().st_size > get_settings().ofc_max_upload_bytes:
        raise ValueError("Upload byte limit exceeded")
    if path.suffix.lower() == ".docx":
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe(False)
        worker = ctx.Process(target=_extract_worker, args=(str(path), child))
        worker.start()
        child.close()
        try:
            if not parent.poll(8):
                raise ValueError("DOCX parsing deadline exceeded")
            ok, value = parent.recv()
            if not ok:
                raise ValueError(value)
            return value
        finally:
            if worker.is_alive():
                worker.terminate()
            worker.join()
            parent.close()
    with path.open("rb") as f:
        raw = f.read(get_settings().ofc_max_upload_bytes + 1)
    if b"\x00" in raw or raw.startswith(b"PK\x03\x04"):
        raise ValueError("Content does not match the file type")
    text = raw.decode("utf-8-sig", errors="strict")
    if path.suffix.lower() == ".json":
        json.loads(text)
    if len(text) > 80000:
        raise ValueError("Extracted text limit exceeded (80000 characters)")
    return text
