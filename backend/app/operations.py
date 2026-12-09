"""Offline encrypted backup, restore and asset reconciliation. No network calls."""

import argparse
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tarfile
import tempfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.services.ingestion import contained

CHUNK = 1024 * 1024


def read_key(path):
    p = Path(path)
    if p.stat().st_mode & 0o077:
        raise ValueError("Backup key must have owner-only permissions")
    key = base64.urlsafe_b64decode(p.read_text().strip())
    if len(key) != 32:
        raise ValueError("Backup key must encode 32 random bytes")
    return key


def encrypt_file(source, destination, key):
    header = b"OFCB1" + os.urandom(8)
    cipher = AESGCM(key)
    with open(source, "rb") as src, open(destination, "xb") as out:
        os.chmod(destination, 0o600)
        out.write(header)
        counter = 0
        while True:
            data = src.read(CHUNK)
            sequence = struct.pack(">I", counter)
            encrypted = cipher.encrypt(header[5:] + sequence, data, header + sequence)
            out.write(struct.pack(">I", len(encrypted)))
            out.write(encrypted)
            if not data:
                break
            counter += 1
        out.flush()
        os.fsync(out.fileno())


def decrypt_file(source, destination, key):
    cipher = AESGCM(key)
    with open(source, "rb") as src, open(destination, "xb") as out:
        os.chmod(destination, 0o600)
        header = src.read(13)
        if len(header) != 13 or header[:5] != b"OFCB1":
            raise ValueError("Invalid backup header")
        counter = 0
        while True:
            length = src.read(4)
            if len(length) != 4:
                raise ValueError("Truncated backup")
            size = struct.unpack(">I", length)[0]
            if not 16 <= size <= CHUNK + 16:
                raise ValueError("Invalid backup frame")
            sequence = struct.pack(">I", counter)
            data = cipher.decrypt(header[5:] + sequence, src.read(size), header + sequence)
            if not data:
                if src.read(1):
                    raise ValueError("Trailing backup content")
                break
            out.write(data)
            counter += 1


def referenced_assets(db, root):
    files = set()
    for table, column in [("uploaded_files", "stored_path"), ("documents", "stored_docx_path")]:
        for (value,) in db.execute(f"SELECT {column} FROM {table}"):
            if value:
                files.add(contained(Path(value), root))
    # Versioned themes are immutable, and every prior reviewed version is retained.
    themes = root / "themes"
    if themes.exists():
        for path in themes.rglob("*"):
            if path.is_file():
                files.add(contained(path, root))
    return files


def backup(destination, key_file):
    started = time.monotonic()
    settings = get_settings()
    root = settings.ofc_data_dir.resolve()
    destination = Path(destination).resolve()
    if destination.is_relative_to(root):
        raise ValueError("Backups must be outside application storage")
    key = read_key(key_file)
    with tempfile.TemporaryDirectory(prefix="ofc-backup-") as scratch:
        scratch = Path(scratch)
        snapshot = scratch / "db.sqlite3"
        archive = scratch / "snapshot.tar"
        with sqlite3.connect(settings.db_path, timeout=30) as guard:
            guard.execute("BEGIN IMMEDIATE")
            with sqlite3.connect(settings.db_path) as source, sqlite3.connect(snapshot) as target:
                source.backup(target)
            assets = referenced_assets(guard, root)
            manifest = {
                "format": 1,
                "original_root": str(root),
                "created_at": time.time(),
                "files": {},
            }
            with tarfile.open(archive, "w") as tar:
                tar.add(snapshot, arcname="db/ofc.sqlite3")
                manifest["files"]["db/ofc.sqlite3"] = hashlib.sha256(
                    snapshot.read_bytes()
                ).hexdigest()
                for path in sorted(assets):
                    if not path.is_file():
                        raise ValueError("Referenced asset missing; backup aborted")
                    rel = str(path.relative_to(root))
                    manifest["files"][rel] = hashlib.sha256(path.read_bytes()).hexdigest()
                    tar.add(path, arcname=rel, recursive=False)
                manifest_path = scratch / "manifest.json"
                manifest_path.write_text(json.dumps(manifest, sort_keys=True))
                tar.add(manifest_path, arcname="manifest.json")
            guard.rollback()
        staging = destination.with_name(destination.name + ".partial")
        try:
            if destination.exists():
                raise ValueError("Backup destination exists")
            encrypt_file(archive, staging, key)
            os.replace(staging, destination)
        finally:
            staging.unlink(missing_ok=True)
    return {
        "operation": "backup",
        "seconds": round(time.monotonic() - started, 3),
        "bytes": destination.stat().st_size,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "asset_count": len(assets),
        "rpo_snapshot_epoch": manifest["created_at"],
    }


def restore(source, destination, key_file, runtime_root=None):
    started = time.monotonic()
    destination = Path(destination).resolve()
    runtime_root = Path(runtime_root) if runtime_root else destination
    if not runtime_root.is_absolute():
        raise ValueError("Runtime root must be absolute")
    if destination.exists():
        raise ValueError("Restore destination must not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Stage beside destination: final rename is atomic on the same filesystem.
    with tempfile.TemporaryDirectory(prefix=".ofc-restore-", dir=destination.parent) as scratch:
        scratch = Path(scratch)
        archive = scratch / "snapshot.tar"
        stage = scratch / "data"
        stage.mkdir(mode=0o700)
        decrypt_file(source, archive, read_key(key_file))
        with tarfile.open(archive) as tar:
            names = set()
            total = 0
            for member in tar:
                path = contained(stage / member.name, stage)
                if not member.isfile() or member.name in names:
                    raise ValueError("Invalid archive member")
                names.add(member.name)
                total += member.size
                if total > 20 * 1024**3:
                    raise ValueError("Restore size exceeds operator limit")
                path.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out)
                path.chmod(0o600)
        manifest = json.loads((stage / "manifest.json").read_text())
        if names != set(manifest["files"]) | {"manifest.json"}:
            raise ValueError("Backup file inventory mismatch")
        for rel, expected in manifest["files"].items():
            if hashlib.sha256(contained(stage / rel, stage).read_bytes()).hexdigest() != expected:
                raise ValueError("Backup integrity mismatch")
        with sqlite3.connect(stage / "db/ofc.sqlite3") as db:
            if (
                db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchall()
            ):
                raise ValueError("Restored database integrity failed")
            for table, column in [
                ("uploaded_files", "stored_path"),
                ("documents", "stored_docx_path"),
            ]:
                for ident, value in db.execute(f"SELECT id,{column} FROM {table}").fetchall():
                    if value:
                        relative = Path(value).relative_to(manifest["original_root"])
                        db.execute(
                            f"UPDATE {table} SET {column}=? WHERE id=?",
                            (str(runtime_root / relative), ident),
                        )
            # Restored sessions are revoked; identities and memberships remain intact.
            db.execute("DELETE FROM browser_sessions")
            db.execute(
                "UPDATE generation_jobs SET status='failed',outcome='restored_backup' WHERE status='running'"
            )
        (stage / "manifest.json").unlink()
        os.replace(stage, destination)
    return {
        "operation": "restore",
        "seconds": round(time.monotonic() - started, 3),
        "asset_count": len(manifest["files"]) - 1,
        "rpo_snapshot_epoch": manifest["created_at"],
    }


def reconcile(apply=False):
    root = get_settings().ofc_data_dir.resolve()
    removed = []
    with sqlite3.connect(get_settings().db_path, timeout=30) as db:
        db.execute("BEGIN IMMEDIATE")
        referenced = referenced_assets(db, root)
        missing = [str(p.relative_to(root)) for p in referenced if not p.is_file()]
        for folder in ("uploads", "library_docx", "reports", "style_cache"):
            for path in (root / folder).rglob("*"):
                if (
                    path.is_file()
                    and contained(path, root) not in referenced
                    and time.time() - path.stat().st_mtime > 86400
                ):
                    removed.append(str(path.relative_to(root)))
                    if apply:
                        path.unlink()
        db.rollback()
    return {"missing": missing, "unreferenced_older_than_24h": removed, "applied": apply}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "restore"):
        p = sub.add_parser(name)
        p.add_argument("path")
        p.add_argument("--key-file", required=True)
        if name == "restore":
            p.add_argument("--destination", required=True)
            p.add_argument("--runtime-root")
    p = sub.add_parser("reconcile")
    p.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.command == "backup":
        result = backup(args.path, args.key_file)
    elif args.command == "restore":
        result = restore(args.path, args.destination, args.key_file, args.runtime_root)
    else:
        result = reconcile(args.apply)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
