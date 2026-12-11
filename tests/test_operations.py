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


def test_backup_releases_writer_before_database_copy_and_pins_deleted_assets(
    app_env, tmp_path, monkeypatch
):
    from app import operations
    from app.config import get_settings

    client, _ = app_env
    login(client, "author")
    uploaded = client.post(
        "/api/files", files={"file": ("evidence.txt", b"SYNTHETIC original evidence")}
    ).json()
    report = client.post("/api/reports", json={"title": "Before backup"}).json()
    root = get_settings().ofc_data_dir
    theme = root / "themes" / "immutable.bin"
    theme.write_bytes(b"original theme")
    original_connect = sqlite3.connect
    copied = []

    class Connection(sqlite3.Connection):
        def backup(self, target, **kwargs):
            # Runs after the guard is released, BEFORE the SQLite snapshot is
            # copied. These commits must succeed yet remain outside the backup.
            response = client.patch(
                f"/api/reports/{report['id']}",
                json={"version": report["version"], "body_md": "Later edit"},
            )
            assert response.status_code == 200, response.text
            assert client.delete(f"/api/files/{uploaded['id']}").status_code == 200
            theme.unlink()
            theme.write_bytes(b"replacement theme")
            copied.append(True)
            return super().backup(target, **kwargs)

    monkeypatch.setattr(
        operations.sqlite3,
        "connect",
        lambda *args, **kwargs: original_connect(*args, **(kwargs | {"factory": Connection})),
    )
    target = tmp_path / "online.ofcb"
    key = backup_key(tmp_path)
    backup(target, key)
    assert copied == [True]
    restored = tmp_path / "restored-online"
    restore(target, restored, key)
    with original_connect(restored / "db/ofc.sqlite3") as db:
        assert db.execute("SELECT version,body_md FROM report_projects").fetchone() == (1, "")
        stored = db.execute("SELECT stored_path FROM uploaded_files").fetchone()[0]
        assert Path(stored).read_bytes() == b"SYNTHETIC original evidence"
        assert db.execute("SELECT count(*) FROM report_revisions").fetchone()[0] == 1
    assert (restored / "themes/immutable.bin").read_bytes() == b"original theme"
    assert not list(root.glob(".ofc-snapshot-*"))


def test_backup_pin_failure_is_closed_and_cleans_both_stages(app_env, tmp_path, monkeypatch):
    import errno

    from app import operations
    from app.config import get_settings

    root = get_settings().ofc_data_dir
    (root / "themes/cross-device.bin").write_bytes(b"synthetic")

    def unsupported(*args, **kwargs):
        raise OSError(errno.EXDEV, "Cross-device link")

    monkeypatch.setattr(operations.os, "link", unsupported)
    with pytest.raises(ValueError, match="Cannot pin referenced asset"):
        backup(tmp_path / "failed.ofcb", backup_key(tmp_path))
    assert not (tmp_path / "failed.ofcb").exists()
    assert not list(root.glob(".ofc-snapshot-*"))
    assert not list(tmp_path.glob(".ofc-backup-*"))
    with sqlite3.connect(get_settings().db_path, timeout=0) as db:
        db.execute("BEGIN IMMEDIATE")  # The failed backup did not leave its guard.


def test_backup_shared_inodes_restore_as_regular_files(app_env, tmp_path):
    from app.config import get_settings

    root = get_settings().ofc_data_dir
    first = root / "themes/first.bin"
    first.write_bytes(b"synthetic shared inode")
    os.link(first, root / "themes/second.bin")
    key = backup_key(tmp_path)
    backup(tmp_path / "linked.ofcb", key)
    restore(tmp_path / "linked.ofcb", tmp_path / "linked-restored", key)
    assert (tmp_path / "linked-restored/themes/second.bin").read_bytes() == first.read_bytes()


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
