import io
import zipfile
from pathlib import Path

from app.services.export_docx import markdown_to_docx_bytes
from app.services.export_html import render_html_export
from app.services.ingestion import validate_upload
from app.services.theme import extract_theme_from_docx
from conftest import login
from docx import Document
from docx.shared import Inches
from PIL import Image


def test_docx_theme_tables_and_offline_assets(app_env, tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGB", (180, 48), (10, 100, 150)).save(logo)
    source = tmp_path / "example.docx"
    doc = Document()
    doc.add_heading("Synthetic reference", 0)
    doc.add_paragraph("Synthetic body for offline theme regression.")
    doc.sections[0].header.paragraphs[0].text = "SYNTHETIC HEADER"
    doc.sections[0].header.paragraphs[0].add_run().add_picture(str(logo), width=Inches(1))
    doc.sections[0].footer.paragraphs[0].text = "SYNTHETIC FOOTER"
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Widgets"
    table.cell(1, 1).text = "42"
    doc.save(source)
    assert "Widgets" in validate_upload(source)
    assets = tmp_path / "theme"
    theme = extract_theme_from_docx(source, assets, source_label="synthetic.docx")
    body = "## Key results\n\n| Metric | Value |\n| --- | --- |\n| Widgets | 42 count |\n"
    exported = markdown_to_docx_bytes(
        "Synthetic qualification", body, theme=theme, theme_assets_dir=assets
    )
    with zipfile.ZipFile(io.BytesIO(exported)) as z:
        assert b"<w:tbl>" in z.read("word/document.xml")
        assert b"SYNTHETIC HEADER" in z.read("word/header1.xml")
        assert b"SYNTHETIC FOOTER" in z.read("word/footer1.xml")
        assert any(p.startswith("word/media/") for p in z.namelist())
        assert all(
            b'TargetMode="External"' not in z.read(p) for p in z.namelist() if p.endswith(".rels")
        )
    html = render_html_export("Synthetic qualification", body, theme=theme, theme_assets_dir=assets)
    assert "data:image/png;base64," in html and "<table>" in html
    import os

    if os.environ.get("OFC_EVIDENCE_DIR"):
        out = Path(os.environ["OFC_EVIDENCE_DIR"])
        out.mkdir(exist_ok=True, parents=True)
        (out / "representative.docx").write_bytes(exported)
        (out / "representative.html").write_text(html)
    c, _ = app_env
    login(c, "author")
    response = c.post("/api/files", files={"file": ("same.docx", source.read_bytes())})
    assert response.status_code == 200, response.text
    report = c.post(
        "/api/reports", json={"title": "theme report", "use_all_examples": False}
    ).json()
    imported = c.post(
        f"/api/reports/{report['id']}/theme/import",
        json={"source": "file", "source_id": response.json()["id"], "version": report["version"]},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["theme"]["header_logo"]
