import base64
import json
import os
import signal
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from app import backup_repository as repo
from app.config import get_settings
from app.operations import EncryptedWriter, read_key
from conftest import login


def key_file(tmp_path):
    p = tmp_path / "key"
    p.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    p.chmod(0o600)
    return p


def fixture(client):
    login(client, "author")
    upload = client.post(
        "/api/files", files={"file": ("evidence.txt", b"SYNTHETIC original")}
    ).json()
    report = client.post("/api/reports", json={"title": "First", "file_ids": [upload["id"]]}).json()
    return upload, report


def test_reuse_restore_boundary_and_changed_missing_object(app_env, tmp_path):
    client, _ = app_env
    upload, report = fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    first = repo.backup(vault, key)
    assert first["copied_assets"] == 1 and first["reused_assets"] == 0
    assert (
        first["snapshot_epoch"]
        <= first["independently_restorable_epoch"]
        <= first["current_published_epoch"]
    )
    changed = client.patch(
        f"/api/reports/{report['id']}", json={"version": report["version"], "body_md": "Second"}
    ).json()
    second = repo.backup(vault, key)
    assert second["copied_assets"] == 0 and second["reused_assets"] == 1
    for point, expected in [(first, ""), (second, "Second")]:
        target = tmp_path / point["point"]
        repo.restore(vault, point["point"], target, key)
        with sqlite3.connect(target / "db/ofc.sqlite3") as db:
            assert db.execute("select body_md from report_projects").fetchone()[0] == expected
            assert db.execute("select count(*) from browser_sessions").fetchone()[0] == 0
            assert (
                Path(
                    db.execute("select stored_path from uploaded_files").fetchone()[0]
                ).read_bytes()
                == b"SYNTHETIC original"
            )
        assert all(p.stat().st_mode & 0o777 == 0o600 for p in target.rglob("*") if p.is_file())
    manifest = repo.load_point(vault, second["point"], read_key(key))
    asset = next(v for k, v in manifest["files"].items() if k != "db/ofc.sqlite3")
    repo.object_path(vault, asset["object"]).unlink()
    third = repo.backup(vault, key)
    assert third["copied_assets"] == 1
    assert changed["version"] == 2


def test_capture_keeps_deleted_inode_and_database_boundary(app_env, tmp_path, monkeypatch):
    client, _ = app_env
    _, report = fixture(client)
    root = get_settings().ofc_data_dir
    with sqlite3.connect(get_settings().db_path) as db:
        asset = Path(db.execute("select stored_path from uploaded_files").fetchone()[0])
    original = repo.store_object
    called = False

    def during_copy(*args):
        nonlocal called
        if not called:
            called = True
            response = client.patch(
                f"/api/reports/{report['id']}",
                json={"version": report["version"], "body_md": "Later"},
            )
            assert response.status_code == 200
            asset.unlink()
            asset.write_bytes(b"new replacement")
        return original(*args)

    monkeypatch.setattr(repo, "store_object", during_copy)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    point = repo.backup(vault, key)
    target = tmp_path / "restored"
    repo.restore(vault, point["point"], target, key)
    assert (target / asset.relative_to(root)).read_bytes() == b"SYNTHETIC original"
    with sqlite3.connect(target / "db/ofc.sqlite3") as db:
        assert db.execute("select body_md from report_projects").fetchone()[0] == ""


def test_killed_mid_copy_preserves_previous_point(app_env, tmp_path):
    client, _ = app_env
    fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    first = repo.backup(vault, key)
    large = get_settings().themes_dir / "new.bin"
    large.write_bytes(os.urandom(4 * 1024**2))
    program = """
import os,signal,sys
from app import backup_repository as r
original=r.EncryptedWriter.write
count=0
def interrupted(self,data):
 global count
 result=original(self,data);count+=len(data)
 if count>=1024**2:os.kill(os.getpid(),signal.SIGKILL)
 return result
r.EncryptedWriter.write=interrupted
r.backup(sys.argv[1],sys.argv[2])
"""
    env = os.environ | {"PYTHONPATH": str(Path(__file__).parents[1] / "backend")}
    child = subprocess.run(
        [sys.executable, "-c", program, str(vault), str(key)], env=env, capture_output=True
    )
    assert child.returncode == -signal.SIGKILL
    assert (vault / "CURRENT").read_text().strip() == first["point"]
    assert len(list((vault / "points").glob("*.ofcp"))) == 1
    restored = tmp_path / "preceding"
    repo.restore(vault, None, restored, key)
    assert not (restored / "themes/new.bin").exists()
    # No lock or partial object blocks a subsequent valid recovery point.
    next_point = repo.backup(vault, key)
    assert next_point["copied_assets"] == 1 and next_point["reused_assets"] == 1


@pytest.mark.parametrize("damage", ["object", "manifest", "trailing", "wrong_key", "limit"])
def test_fail_closed_without_destination(app_env, tmp_path, damage):
    client, _ = app_env
    fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    point = repo.backup(vault, key)
    if damage == "object":
        p = next((vault / "objects").glob("*.ofco"))
    elif damage in ("manifest", "trailing"):
        p = repo.point_path(vault, point["point"])
    if damage in ("object", "manifest"):
        value = bytearray(p.read_bytes())
        value[-1] ^= 1
        p.write_bytes(value)
    elif damage == "trailing":
        with p.open("ab") as out:
            out.write(b"extra")
    elif damage == "wrong_key":
        key.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    with pytest.raises(Exception):
        repo.restore(
            vault, None, tmp_path / "bad", key, max_bytes=1 if damage == "limit" else 128 * 1024**3
        )
    assert not (tmp_path / "bad").exists()
    assert not list(tmp_path.glob(".ofc-restore-*"))


def test_authenticated_manifest_cannot_escape(app_env, tmp_path):
    key, vault = key_file(tmp_path), tmp_path / "vault"
    point = repo.backup(vault, key)
    manifest = repo.load_point(vault, point["point"], read_key(key))
    manifest["files"]["../escape"] = manifest["files"]["db/ofc.sqlite3"]
    target = repo.point_path(vault, point["point"])
    with target.open("wb") as out:
        writer = EncryptedWriter(out, repo.object_key(read_key(key), "point", point["point"]))
        writer.write(json.dumps(manifest).encode())
        writer.finish()
    with pytest.raises(ValueError, match="path"):
        repo.restore(vault, None, tmp_path / "bad", key)
    assert not (tmp_path / "escape").exists()
    assert not (tmp_path / "bad").exists()


def test_object_and_manifest_keys_are_domain_separated():
    key = bytes(32)
    assert repo.object_key(key, "object", "a" * 32) != repo.object_key(key, "point", "a" * 32)
    assert repo.object_key(key, "object", "a" * 32) != repo.object_key(key, "object", "b" * 32)


@pytest.mark.parametrize("hard_limited", [False, True])
def test_descriptor_budget_above_default_and_failure_preserves_point(
    app_env, tmp_path, hard_limited
):
    client, _ = app_env
    fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    previous = repo.backup(vault, key)
    for i in range(96):
        (get_settings().themes_dir / f"descriptor-{i}.bin").write_bytes(b"synthetic")
    program = """
import json,resource,sys
from app import backup_repository as r
soft,hard=resource.getrlimit(resource.RLIMIT_NOFILE)
limited=sys.argv[3]=='True'
resource.setrlimit(resource.RLIMIT_NOFILE,(64,64 if limited else hard))
try:
 result=r.backup(sys.argv[1],sys.argv[2])
 assert not limited
 assert result['file_descriptor_limits']['soft']>=161
 assert resource.getrlimit(resource.RLIMIT_NOFILE)[0]==64
 print(json.dumps({'passed':True,'limits':result['file_descriptor_limits']}))
except ValueError as error:
 assert limited and 'hard limit' in str(error)
 print(json.dumps({'hard_limit_failure':True}))
"""
    env = os.environ | {"PYTHONPATH": str(Path(__file__).parents[1] / "backend")}
    child = subprocess.run(
        [sys.executable, "-c", program, str(vault), str(key), str(hard_limited)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert child.returncode == 0, child.stderr
    result = json.loads(child.stdout)
    if hard_limited:
        assert result["hard_limit_failure"]
        assert (vault / "CURRENT").read_text().strip() == previous["point"]
        repo.restore(vault, None, tmp_path / "preceding", key)
    else:
        assert result["passed"]
        assert (vault / "CURRENT").read_text().strip() != previous["point"]


def test_slow_copy_recaptures_edits_and_new_assets_before_first_publication(
    app_env, tmp_path, monkeypatch
):
    import time as clock
    from types import SimpleNamespace

    client, _ = app_env
    _, report = fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    offset = [0]
    monkeypatch.setattr(
        repo,
        "time",
        SimpleNamespace(
            time=lambda: clock.time() + offset[0], monotonic=lambda: clock.monotonic() + offset[0]
        ),
    )
    original = repo.store_object
    changed = False

    def during_copy(*args):
        nonlocal changed
        result = original(*args)
        if not changed:
            changed = True
            upload = client.post("/api/files", files={"file": ("later.txt", b"new evidence")})
            assert upload.status_code == 200
            response = client.patch(
                f"/api/reports/{report['id']}",
                json={"version": report["version"], "body_md": "Saved during slow copy"},
            )
            assert response.status_code == 200
            offset[0] += 301
        return result

    monkeypatch.setattr(repo, "store_object", during_copy)
    point = repo.backup(vault, key)
    first, selected = point["capture_passes"]
    assert not first["selected_for_publication"] and selected["selected_for_publication"]
    assert selected["copied_assets"] == 1 and selected["reused_assets"] == 1
    assert point["copied_assets"] == 2 and point["copied_asset_operations"] == 2
    assert point["snapshot_epoch"] == selected["snapshot_epoch"] > first["snapshot_epoch"]
    assert len(list((vault / "points").glob("*.ofcp"))) == 1
    manifest = repo.load_point(vault, point["point"], read_key(key))
    assert manifest["capture_history"] == point["capture_passes"]
    restored = tmp_path / "fresh"
    repo.restore(vault, None, restored, key)
    with sqlite3.connect(restored / "db/ofc.sqlite3") as db:
        assert (
            db.execute("select body_md from report_projects").fetchone()[0]
            == "Saved during slow copy"
        )
        assert db.execute("select count(*) from uploaded_files").fetchone()[0] == 2
        for (path,) in db.execute("select stored_path from uploaded_files"):
            assert Path(path).is_file()


def test_repeated_slow_captures_preserve_previous_point(app_env, tmp_path, monkeypatch):
    import resource
    import time as clock
    from types import SimpleNamespace

    client, _ = app_env
    fixture(client)
    key, vault = key_file(tmp_path), tmp_path / "vault"
    previous = repo.backup(vault, key)
    limits = resource.getrlimit(resource.RLIMIT_NOFILE)
    original = repo.store_object
    offset = [0]
    monkeypatch.setattr(
        repo,
        "time",
        SimpleNamespace(
            time=lambda: clock.time() + offset[0], monotonic=lambda: clock.monotonic() + offset[0]
        ),
    )

    def slow(*args):
        result = original(*args)
        offset[0] += 301
        return result

    monkeypatch.setattr(repo, "store_object", slow)
    with pytest.raises(ValueError, match="three captures"):
        repo.backup(vault, key)
    assert offset[0] == 3 * 301
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == limits
    assert (vault / "CURRENT").read_text().strip() == previous["point"]
    assert len(list((vault / "points").glob("*.ofcp"))) == 1
    assert not list(get_settings().db_path.parent.glob(".ofc-point-*"))
    assert not list(vault.glob(".ofc-objects-*"))
    repo.restore(vault, None, tmp_path / "preceding", key)
