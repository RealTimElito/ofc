import base64
import os
import sqlite3
from pathlib import Path

import pytest
from app.operations import backup, restore
from conftest import login


def backup_key(tmp_path):
    key = tmp_path / "key"
    key.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    key.chmod(0o600)
    return key


def test_streaming_qualification_inventory_keeps_reference_hashes(app_env, capsys):
    import hashlib
    import json
    import runpy

    from app.config import get_settings

    client, _ = app_env
    login(client, "author")
    helpers = runpy.run_path(str(Path(__file__).parents[1] / "scripts/qualification_helpers.py"))
    capsys.readouterr()
    exec(helpers["INVENTORY_CODE"].replace("AUDIT_LIMIT", "0"), {})
    result = json.loads(capsys.readouterr().out)
    with sqlite3.connect(get_settings().db_path) as db:
        for table, actual in result["tables"].items():
            rows = db.execute("SELECT * FROM " + table + " ORDER BY id").fetchall()
            assert actual == {
                "rows": len(rows),
                "sha256": hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest(),
            }


def test_streaming_backup_needs_neither_tmp_archive_nor_whole_file_reads(
    app_env, tmp_path, monkeypatch
):
    import tempfile

    from app.config import get_settings

    root = get_settings().ofc_data_dir
    theme = root / "themes" / "stream.bin"
    theme.parent.mkdir(exist_ok=True)
    # Cross multiple encryption frames; an incompressible, synthetic asset.
    blob = os.urandom(5 * 1024**2 + 19)
    theme.write_bytes(blob)
    key = backup_key(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "unavailable-tmp"))

    def forbidden(*args, **kwargs):
        raise AssertionError("Whole-file read would exhaust memory at qualification scale")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    target = tmp_path / "stream.ofcb"
    backup(target, key)
    destination = tmp_path / "stream-restored"
    restore(target, destination, key)
    with (destination / "themes/stream.bin").open("rb") as source:
        assert source.read() == blob
    assert not list(tmp_path.glob(".ofc-*-*"))


@pytest.mark.parametrize("damage", ["last_tag", "missing_final_frame", "trailing", "first_tag"])
def test_restore_authenticates_through_tar_eof_and_cleans_stage(app_env, tmp_path, damage):
    key = backup_key(tmp_path)
    target = tmp_path / "snapshot.ofcb"
    backup(target, key)
    data = bytearray(target.read_bytes())
    if damage == "last_tag":
        data[-1] ^= 1
    elif damage == "missing_final_frame":
        data = data[:-20]
    elif damage == "trailing":
        data += b"unexpected"
    else:
        data[30] ^= 1
    target.write_bytes(data)
    with pytest.raises(Exception):
        restore(target, tmp_path / "recovered", key)
    assert not (tmp_path / "recovered").exists()
    assert not list(tmp_path.glob(".ofc-restore-*"))


@pytest.mark.parametrize("limit", [{"max_bytes": 1}, {"max_files": 1}, {"max_bytes": 0}])
def test_restore_operator_limits_are_enforced_without_publication(app_env, tmp_path, limit):
    key = backup_key(tmp_path)
    target = tmp_path / "snapshot.ofcb"
    backup(target, key)
    with pytest.raises(ValueError, match="limit"):
        restore(target, tmp_path / "recovered", key, **limit)
    assert not (tmp_path / "recovered").exists()
    assert not list(tmp_path.glob(".ofc-restore-*"))


@pytest.mark.parametrize("kind", ["traversal", "symlink", "duplicate"])
def test_authenticated_malformed_archive_is_rejected(app_env, tmp_path, kind):
    import io
    import tarfile

    from app.operations import encrypt_file, read_key

    key = backup_key(tmp_path)
    plain = tmp_path / "bad.tar"
    with tarfile.open(plain, "w") as archive:
        member = tarfile.TarInfo("../escape" if kind == "traversal" else "file")
        if kind == "symlink":
            member.type = tarfile.SYMTYPE
            member.linkname = "../escape"
        else:
            member.size = 4
        archive.addfile(member, io.BytesIO(b"test"))
        if kind == "duplicate":
            archive.addfile(member, io.BytesIO(b"test"))
    encrypted = tmp_path / "bad.ofcb"
    encrypt_file(plain, encrypted, read_key(key))
    with pytest.raises((ValueError, FileExistsError)):
        restore(encrypted, tmp_path / "recovered", key)
    assert not (tmp_path / "escape").exists()
    assert not (tmp_path / "recovered").exists()
    assert not list(tmp_path.glob(".ofc-restore-*"))


def test_backup_restore_permissions_assets_and_tamper(app_env, tmp_path):
    c, path = app_env
    login(c, "author")
    assert (
        c.post(
            "/api/files", files={"file": ("fixture.txt", b"SYNTHETIC backup content")}
        ).status_code
        == 200
    )
    key = tmp_path / "backup.key"
    key.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode())
    key.chmod(0o600)
    target = tmp_path / "snapshot.ofcb"
    result = backup(target, key)
    assert result["asset_count"] == 1
    assert b"SYNTHETIC" not in target.read_bytes()
    destination = tmp_path / "restored"
    restore(target, destination, key)
    with sqlite3.connect(destination / "db/ofc.sqlite3") as db:
        assert db.execute("select count(*) from memberships").fetchone()[0] == 3
        assert db.execute("select count(*) from browser_sessions").fetchone()[0] == 0
        stored = db.execute("select stored_path from uploaded_files").fetchone()[0]
        assert Path(stored).is_relative_to(destination)
        assert Path(stored).read_bytes() == b"SYNTHETIC backup content"
    with pytest.raises(ValueError):
        restore(target, destination, key)
    corrupted = tmp_path / "bad.ofcb"
    raw = bytearray(target.read_bytes())
    raw[-10] ^= 1
    corrupted.write_bytes(raw)
    with pytest.raises(Exception):
        restore(corrupted, tmp_path / "should-not-exist", key)
    assert not (tmp_path / "should-not-exist").exists()
