"""Materialize >=100 GiB of synthetic retained data, never sparse/deduplicated.

Container mounts /data (new live directory), /trial (private control directory).
The operator mix is by bytes: 40% DOCX, 30% CSV/JSON, 15% TXT/Markdown,
15% database and retained DOCX/Markdown exports. These are storage fixtures,
not evidence that the present upload/extraction limits accept these sizes.
"""

import base64
import io
import json
import os
import shutil
import sys
import time
import zipfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, "/app")
GIB = 1024**3
CHUNK = 16 * 1024**2


def docx_blob():
    from docx import Document
    from PIL import Image

    png = io.BytesIO()
    Image.frombytes("RGBA", (2000, 2000), os.urandom(16_000_000)).save(png, "PNG", compress_level=0)
    document = Document()
    document.add_paragraph("SYNTHETIC capacity report. Widgets: 42. Not production evidence.")
    document.add_picture(io.BytesIO(png.getvalue()))
    output = io.BytesIO()
    document.save(output)
    # A valid custom XML part fills the final fraction of the 16 MiB fixture.
    name = "customXml/qualification.xml"
    size = CHUNK - len(output.getvalue()) - 76 - 2 * len(name)
    prefix, suffix = b'<qualification xmlns="urn:ofc:synthetic">', b"</qualification>"
    assert size > len(prefix) + len(suffix)
    with zipfile.ZipFile(output, "a", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(name, prefix + b"S" * (size - len(prefix) - len(suffix)) + suffix)
    result = output.getvalue()
    assert len(result) == CHUNK
    Document(io.BytesIO(result))
    return result


def write(path, blob):
    with path.open("xb") as output:
        path.chmod(0o600)
        output.write(blob)
        output.flush()
        os.fsync(output.fileno())


def main():
    from app.auth import hasher
    from app.config import get_settings
    from app.db.session import get_engine
    from app.manage import migrate
    from app.models import Document, Membership, Project, UploadedFile, User
    from sqlalchemy import insert
    from sqlalchemy.orm import Session

    settings = get_settings()
    assert not settings.db_path.exists(), "Only a new disposable fixture is accepted"
    started = time.time()
    migrate()
    body = ("SYNTHETIC capacity content.\n" * 2600)[:65536]
    with Session(get_engine()) as db:
        for batch in range(128):
            db.execute(
                insert(Document),
                [
                    dict(
                        title=f"Synthetic {batch * 64 + i}",
                        filename="capacity.md",
                        format="text",
                        body_md=body,
                        role="context",
                        workspace_id=1,
                    )
                    for i in range(64)
                ],
            )
            db.commit()
        db.add(Project(id=2, name="Synthetic 100 GiB recovery"))
        password = hasher.hash("synthetic-editor-password")
        for i in range(5):
            db.add(User(id=10 + i, username=f"editor{i}", password_hash=password))
        db.commit()
        for i in range(5):
            db.add(Membership(user_id=10 + i, project_id=2, role="author"))
        db.commit()
    get_engine().dispose()
    docx = docx_blob()
    csv_row = b"synthetic-widget,42,qualification\n"
    csv = (csv_row * (CHUNK // len(csv_row) + 1))[: CHUNK - 1] + b"\n"
    # Valid JSON containing a large synthetic captured-result value.
    json_prefix, json_suffix = b'{"synthetic_results":"', b'"}\n'
    json_blob = json_prefix + b"Q" * (CHUNK - len(json_prefix) - len(json_suffix)) + json_suffix
    assert len(json_blob) == CHUNK
    json.loads(json_blob)
    text = (b"SYNTHETIC retained evidence, widgets 42.\n" * (CHUNK // 38 + 1))[:CHUNK]
    assert len(text) == CHUNK
    categories = {}
    with Session(get_engine()) as db:
        for category, budget, extensions in (
            ("docx_and_themes", 40 * GIB, (".docx",)),
            ("csv_json_results", 30 * GIB, (".csv", ".json")),
            ("text_markdown", 15 * GIB, (".txt", ".md")),
            ("database_and_exports", 15 * GIB - settings.db_path.stat().st_size, (".docx",)),
        ):
            category_bytes = 0
            count = budget // CHUNK
            for index in range(count):
                extension = extensions[index % len(extensions)]
                blob = (
                    docx
                    if extension == ".docx"
                    else json_blob
                    if extension == ".json"
                    else csv
                    if extension == ".csv"
                    else text
                )
                folder = settings.library_docx_dir if extension == ".docx" else settings.uploads_dir
                path = folder / f"{category}-{index:04}{extension}"
                write(path, blob)
                category_bytes += len(blob)
                if extension == ".docx":
                    db.add(
                        Document(
                            workspace_id=1,
                            title=f"Synthetic {category} {index}",
                            filename=path.name,
                            format="docx",
                            body_md="SYNTHETIC report: widgets 42.",
                            role="context",
                            stored_docx_path=str(path),
                        )
                    )
                else:
                    db.add(
                        UploadedFile(
                            workspace_id=2,
                            original_name=path.name,
                            stored_path=str(path),
                            size_bytes=len(blob),
                            role="context",
                        )
                    )
                if index % 32 == 31:
                    db.commit()
            db.commit()
            categories[category] = dict(asset_bytes=category_bytes, assets=count)
            print(json.dumps({"finished_category": category, **categories[category]}), flush=True)
    get_engine().dispose()
    total = sum(p.stat().st_size for p in settings.ofc_data_dir.rglob("*") if p.is_file())
    # Finish at >=100 GiB after database metadata growth, using a retained text export.
    if total < 100 * GIB:
        path = settings.uploads_dir / "final-export.md"
        size = 100 * GIB - total
        assert size < CHUNK
        line = b"SYNTHETIC final report export.\n"
        write(path, (line * (size // len(line) + 1))[:size])
        with Session(get_engine()) as db:
            db.add(
                UploadedFile(
                    workspace_id=2,
                    original_name=path.name,
                    stored_path=str(path),
                    size_bytes=size,
                    role="context",
                )
            )
            db.commit()
        categories["database_and_exports"]["asset_bytes"] += size
        categories["database_and_exports"]["assets"] += 1
    get_engine().dispose()
    import sqlite3

    with closing(sqlite3.connect(settings.db_path)) as db:
        documents = db.execute("SELECT count(*) FROM documents").fetchone()[0]
    files = [p for p in settings.ofc_data_dir.rglob("*") if p.is_file()]
    result = dict(
        bytes=sum(p.stat().st_size for p in files),
        files=len(files),
        allocated_bytes=sum(p.stat().st_blocks * 512 for p in files),
        documents=documents,
        database_bytes=settings.db_path.stat().st_size,
        categories=categories,
        mix="40% DOCX, 30% CSV/JSON, 15% TXT/MD, 15% SQLite and retained DOCX/MD exports",
        created_seconds=time.time() - started,
    )
    assert result["bytes"] >= 100 * GIB
    shutil.copyfile(settings.db_path, "/trial/seed.sqlite3")
    Path("/trial/seed.sqlite3").chmod(0o600)
    Path("/trial/fixture.json").write_text(json.dumps(result, indent=2))
    key = Path("/trial/key")
    key.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    key.chmod(0o600)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
