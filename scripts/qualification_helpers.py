"""Synthetic qualification helpers. Evidence contains counts/hashes, never credentials."""

import hashlib
import io
import json
import random
import subprocess


def inspect_security(compose, require_nnp=True):
    result = {}
    for service in ("api", "ui"):
        ident = compose("ps", "-q", service).strip()
        meta = json.loads(subprocess.check_output(["docker", "inspect", ident]))[0]
        state = compose(
            "exec", "-T", service, "sh", "-c", "cat /proc/1/attr/current; cat /proc/1/status"
        )
        selected = [
            x
            for x in state.splitlines()
            if x.startswith(("NoNewPrivs:", "CapEff:", "Seccomp:", "Uid:"))
        ]
        assert f"NoNewPrivs:\t{int(require_nnp)}" in selected
        assert "CapEff:\t0000000000000000" in selected
        assert "docker-default" in state
        result[service] = {
            "image_id": meta["Image"],
            "security_opt": meta["HostConfig"]["SecurityOpt"],
            "apparmor": state.splitlines()[0],
            "process_status": selected,
            "read_only": meta["HostConfig"]["ReadonlyRootfs"],
            "published_ports": meta["NetworkSettings"]["Ports"],
        }
    # Migration exits normally, so inspect its effective settings inside the same one-shot service.
    result["migrate"] = compose(
        "run",
        "--rm",
        "-T",
        "--no-deps",
        "migrate",
        "sh",
        "-c",
        "cat /proc/self/attr/current; cat /proc/self/status | sed -n '/NoNewPrivs/p;/CapEff/p;/Seccomp:/p;/Uid:/p'",
    ).strip()
    assert f"NoNewPrivs:\t{int(require_nnp)}" in result["migrate"]
    return result


def probe_lan(host, address, port):
    # No credentials. Certificate checking is skipped only for this one-day synthetic cert.
    target = f"https://{address}:{port}/"
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=8",
        host,
        "curl",
        "--noproxy",
        "'*'",
        "-k",
        "-sS",
        "--max-time",
        "10",
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        target,
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0 and result.stdout == "200", result.stderr
    return {
        "client": host,
        "target": target,
        "http_status": 200,
        "synthetic_certificate_only": True,
    }


def seed_mixed_files(request):
    from docx import Document
    from docx.shared import Inches
    from PIL import Image

    inventory = []

    def upload(name, blob):
        boundary = "ofcqualificationboundary"
        data = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
            + blob
            + f"\r\n--{boundary}--\r\n".encode()
        )
        item = request("/files", data, content_type=f"multipart/form-data; boundary={boundary}")
        inventory.append(
            {"name": name, "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        )
        return item["id"]

    # 40 valid text inputs near the 80,000-character extraction ceiling.
    for suffix in ("txt", "md", "csv", "tsv", "json"):
        blob = (b"SYNTHETIC widgets data.\n" * 3500)[:77000]
        if suffix == "json":
            blob = json.dumps({"synthetic": "x" * 77000}).encode()
        if suffix in ("csv", "tsv"):
            sep = b"," if suffix == "csv" else b"\t"
            blob = b"metric" + sep + b"value\n" + (b"widgets" + sep + b"42\n") * 6000
        for i in range(8):
            upload(f"synthetic-{i}.{suffix}", blob)
    doc = Document()
    doc.add_heading("Synthetic recovery fixture", 0)
    doc.add_paragraph("Widgets 42 count in 2026-Q4.")
    doc.sections[0].header.paragraphs[0].text = "SYNTHETIC RECOVERY HEADER"
    doc.sections[0].footer.paragraphs[0].text = "SYNTHETIC RECOVERY FOOTER"
    rng = random.Random(42)
    for i in range(6):
        buf = io.BytesIO()
        Image.frombytes("RGB", (1024, 512), rng.randbytes(1024 * 512 * 3)).save(buf, format="PNG")
        buf.seek(0)
        paragraph = doc.sections[0].header.paragraphs[0] if i == 0 else doc.add_paragraph()
        paragraph.add_run().add_picture(buf, width=Inches(1))
    output = io.BytesIO()
    doc.save(output)
    theme_id = None
    for i in range(8):
        theme_id = upload(f"synthetic-{i}.docx", output.getvalue())
    return {"inventory": inventory, "theme_id": theme_id}


INVENTORY_CODE = r"""
import json,sqlite3,hashlib,datetime,os
from pathlib import Path
def file_hash(path):
 with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
root=Path(os.environ['OFC_DATA_DIR'])
result={'tables':{},'assets':{},'asset_bytes':0,'database_bytes':(root/'db/ofc.sqlite3').stat().st_size}
with sqlite3.connect(root/'db/ofc.sqlite3') as db:
 db.execute('BEGIN')
 for table in ('users','projects','memberships','source_shares','report_projects','report_revisions','approvals','documents','uploaded_files','audit_events','db_connections','saved_queries'):
  where=' WHERE id <= AUDIT_LIMIT' if table=='audit_events' and AUDIT_LIMIT else ''
  digest=hashlib.sha256(b'[');count=0
  for row in db.execute('SELECT * FROM '+table+where+' ORDER BY id'):
   if count:digest.update(b', ')
   digest.update(json.dumps(row,default=str).encode());count+=1
  digest.update(b']')
  result['tables'][table]={'rows':count,'sha256':digest.hexdigest()}
 result['audit_max_id']=db.execute('SELECT max(id) FROM audit_events').fetchone()[0]
 result['newest_audit_epoch']=datetime.datetime.fromisoformat(db.execute('SELECT max(created_at) FROM audit_events').fetchone()[0]).replace(tzinfo=datetime.timezone.utc).timestamp()
 result['sessions']=db.execute('SELECT count(*) FROM browser_sessions').fetchone()[0]
 result['integrity']=db.execute('PRAGMA integrity_check').fetchone()[0]
 result['foreign_key_errors']=db.execute('PRAGMA foreign_key_check').fetchall()
 for table,column in [('uploaded_files','stored_path'),('documents','stored_docx_path')]:
  for (value,) in db.execute('SELECT '+column+' FROM '+table):
   if value:
    p=Path(value);result['assets'][str(p.relative_to(root))]={'bytes':p.stat().st_size,'sha256':file_hash(p),'mode':oct(p.stat().st_mode & 0o777),'uid':p.stat().st_uid}
for p in (root/'themes').rglob('*'):
 if p.is_file():result['assets'][str(p.relative_to(root))]={'bytes':p.stat().st_size,'sha256':file_hash(p),'mode':oct(p.stat().st_mode & 0o777),'uid':p.stat().st_uid}
result['asset_bytes']=sum(x['bytes'] for x in result['assets'].values())
print(json.dumps(result))
"""


def recovery_inventory(compose, audit_limit=0, stopped=False):
    prefix = ("run", "--rm", "-T", "--no-deps", "api") if stopped else ("exec", "-T", "api")
    code = INVENTORY_CODE.replace("AUDIT_LIMIT", str(audit_limit))
    return json.loads(compose(*prefix, "python", "-c", code))


def verify_restored(compose, before):
    after = recovery_inventory(compose, before["audit_max_id"])
    assert after["integrity"] == "ok" and not after["foreign_key_errors"]
    assert after["sessions"] == 0
    assert before["tables"] == after["tables"], (before["tables"], after["tables"])
    assert before["assets"].keys() == after["assets"].keys()
    for name, old in before["assets"].items():
        new = after["assets"][name]
        assert (new["sha256"], new["bytes"]) == (old["sha256"], old["bytes"])
        assert new["mode"] == "0o600" and new["uid"] == 10001
    return {
        "database_integrity": "ok",
        "table_rows_and_hashes_equal": True,
        "tables": sorted(after["tables"]),
        "assets_equal": len(after["assets"]),
        "asset_mode": "0600",
        "asset_uid": 10001,
        "sessions_revoked": True,
        "original_audit_history_preserved_through_id": before["audit_max_id"],
        "current_audit_max_id": after["audit_max_id"],
    }
