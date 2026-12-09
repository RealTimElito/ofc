import base64
import os
import sqlite3
from pathlib import Path

import pytest
from app.operations import backup, restore
from conftest import login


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
