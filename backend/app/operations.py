"""Offline encrypted backup, restore and asset reconciliation. No network calls."""

import argparse
import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import struct
import tarfile
import tempfile
import time
from contextlib import closing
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


def file_sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


class EncryptedWriter:
    """OFCB1 framing, shared with existing backups; never buffers a full archive."""

    def __init__(self, output, key):
        self.output = output
        self.header = b"OFCB1" + os.urandom(8)
        self.cipher = AESGCM(key)
        self.counter = 0
        self.buffer = bytearray()
        output.write(self.header)

    def frame(self, data):
        sequence = struct.pack(">I", self.counter)
        encrypted = self.cipher.encrypt(self.header[5:] + sequence, data, self.header + sequence)
        self.output.write(struct.pack(">I", len(encrypted)))
        self.output.write(encrypted)
        self.counter += 1

    def write(self, data):
        view = memoryview(data)
        size = len(view)
        while view:
            take = min(CHUNK - len(self.buffer), len(view))
            self.buffer.extend(view[:take])
            view = view[take:]
            if len(self.buffer) == CHUNK:
                self.frame(bytes(self.buffer))
                self.buffer.clear()
        return size

    def finish(self):
        if self.buffer:
            self.frame(bytes(self.buffer))
            self.buffer.clear()
        self.frame(b"")
        self.output.flush()
        os.fsync(self.output.fileno())


class DecryptedReader(io.RawIOBase):
    def __init__(self, source, key, max_bytes):
        self.source = source
        self.cipher = AESGCM(key)
        self.header = source.read(13)
        if len(self.header) != 13 or self.header[:5] != b"OFCB1":
            raise ValueError("Invalid backup header")
        self.counter = 0
        self.buffer = b""
        self.finished = False
        self.total = 0
        self.max_bytes = max_bytes

    def readable(self):
        return True

    def readinto(self, target):
        if not target:
            return 0
        if not self.buffer and not self.finished:
            length = self.source.read(4)
            if len(length) != 4:
                raise ValueError("Truncated backup")
            size = struct.unpack(">I", length)[0]
            if not 16 <= size <= CHUNK + 16:
                raise ValueError("Invalid backup frame")
            sequence = struct.pack(">I", self.counter)
            self.buffer = self.cipher.decrypt(
                self.header[5:] + sequence, self.source.read(size), self.header + sequence
            )
            self.counter += 1
            self.total += len(self.buffer)
            if self.total > self.max_bytes:
                raise ValueError("Restore archive exceeds operator limit")
            if not self.buffer:
                if self.source.read(1):
                    raise ValueError("Trailing backup content")
                self.finished = True
        count = min(len(target), len(self.buffer))
        target[:count] = self.buffer[:count]
        self.buffer = self.buffer[count:]
        return count


def encrypt_file(source, destination, key):
    with open(source, "rb") as src, open(destination, "xb") as out:
        os.chmod(destination, 0o600)
        writer = EncryptedWriter(out, key)
        shutil.copyfileobj(src, writer, CHUNK)
        writer.finish()


def decrypt_file(source, destination, key):
    # Compatibility helper for operators/tests. Restore itself streams directly to members.
    with open(source, "rb") as src, open(destination, "xb") as out:
        os.chmod(destination, 0o600)
        with io.BufferedReader(DecryptedReader(src, key, 2**63 - 1)) as reader:
            shutil.copyfileobj(reader, out, CHUNK)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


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
    if destination.exists():
        raise ValueError("Backup destination exists")
    key = read_key(key_file)
    # Pin immutable asset inodes on their own filesystem, and establish a SQLite
    # read snapshot, under a short writer guard. Unlink/replacement after that
    # boundary cannot remove the pinned bytes. No writer lock during bulk I/O.
    # Both staging directories are private; only ciphertext reaches the vault.
    with (
        tempfile.TemporaryDirectory(prefix=".ofc-snapshot-", dir=root) as local,
        tempfile.TemporaryDirectory(prefix=".ofc-backup-", dir=destination.parent) as scratch,
    ):
        local = Path(local)
        snapshot = local / "db.sqlite3"
        staging = Path(scratch) / "snapshot.ofcb.partial"
        with (
            closing(sqlite3.connect(settings.db_path, timeout=30)) as guard,
            closing(sqlite3.connect(settings.db_path)) as source,
        ):
            guard.execute("BEGIN IMMEDIATE")
            locked_at = time.monotonic()
            captured_at = time.time()
            # BEGIN alone is deferred: read before releasing the guard so the
            # backup API cannot advance/restart onto later committed revisions.
            source.execute("BEGIN")
            source.execute("SELECT count(*) FROM sqlite_schema").fetchone()
            assets = referenced_assets(source, root)
            pinned = {}
            for path in sorted(assets):
                if not path.is_file():
                    raise ValueError("Referenced asset missing or nonregular; backup aborted")
                rel = str(path.relative_to(root))
                pin = local / "assets" / rel
                pin.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(path, pin)
                except OSError as exc:
                    raise ValueError(
                        "Cannot pin referenced asset; backup requires immutable regular files "
                        "on the application filesystem"
                    ) from exc
                pinned[rel] = pin
            guard.rollback()
            writer_lock_seconds = time.monotonic() - locked_at
            with closing(sqlite3.connect(snapshot)) as target:
                source.backup(target)
            source.rollback()
        snapshot.chmod(0o600)
        manifest = {
            "format": 1,
            "original_root": str(root),
            "created_at": captured_at,
            "files": {},
        }
        with staging.open("xb") as output:
            staging.chmod(0o600)
            writer = EncryptedWriter(output, key)
            # Always regular members, including source files sharing an inode.
            with tarfile.open(fileobj=writer, mode="w|", dereference=True) as tar:
                tar.add(snapshot, arcname="db/ofc.sqlite3")
                manifest["files"]["db/ofc.sqlite3"] = file_sha256(snapshot)
                for rel, path in pinned.items():
                    manifest["files"][rel] = file_sha256(path)
                    tar.add(path, arcname=rel, recursive=False)
                data = json.dumps(manifest, sort_keys=True).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            writer.finish()
        # Atomic no-clobber publication; concurrent backups cannot replace each other.
        os.link(staging, destination)
        sync_directory(destination.parent)
    archive_digest = file_sha256(destination)
    return {
        "operation": "backup",
        "seconds": round(time.monotonic() - started, 3),
        "bytes": destination.stat().st_size,
        "sha256": archive_digest,
        "asset_count": len(assets),
        "rpo_snapshot_epoch": manifest["created_at"],
        "writer_lock_seconds": round(writer_lock_seconds, 6),
    }


def restore(
    source, destination, key_file, runtime_root=None, *, max_bytes=128 * 1024**3, max_files=100_000
):
    started = time.monotonic()
    if max_bytes <= 0 or max_files <= 0:
        raise ValueError("Restore limits must be positive")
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
        stage = scratch / "data"
        stage.mkdir(mode=0o700)
        # Bound member bytes, member count, manifest and serialized tar overhead.
        # Authentication of the final empty frame is mandatory even after tar EOF.
        with (
            open(source, "rb") as encrypted,
            io.BufferedReader(
                DecryptedReader(
                    encrypted, read_key(key_file), max_bytes + max_files * 16384 + 32 * 1024**2
                )
            ) as reader,
        ):
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                names = set()
                total = 0
                for member in tar:
                    path = contained(stage / member.name, stage)
                    if not member.isfile() or member.name in names:
                        raise ValueError("Invalid archive member")
                    names.add(member.name)
                    total += member.size
                    if total > max_bytes or len(names) > max_files:
                        raise ValueError("Restore size exceeds operator limit")
                    if member.name == "manifest.json" and member.size > 16 * 1024**2:
                        raise ValueError("Restore manifest exceeds operator limit")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as src, path.open("xb") as out:
                        path.chmod(0o600)
                        shutil.copyfileobj(src, out, CHUNK)
                        out.flush()
                        os.fsync(out.fileno())
            while reader.read(CHUNK):
                pass
        manifest = json.loads((stage / "manifest.json").read_text())
        if manifest.get("format") != 1:
            raise ValueError("Unsupported backup format")
        if names != set(manifest["files"]) | {"manifest.json"}:
            raise ValueError("Backup file inventory mismatch")
        for rel, expected in manifest["files"].items():
            if file_sha256(contained(stage / rel, stage)) != expected:
                raise ValueError("Backup integrity mismatch")
        finalize_database(stage, runtime_root, manifest["original_root"])
        (stage / "manifest.json").unlink()
        for directory in sorted((p for p in stage.rglob("*") if p.is_dir()), reverse=True):
            sync_directory(directory)
        sync_directory(stage)
        os.rename(stage, destination)
        sync_directory(destination.parent)
    return {
        "operation": "restore",
        "seconds": round(time.monotonic() - started, 3),
        "asset_count": len(manifest["files"]) - 1,
        "rpo_snapshot_epoch": manifest["created_at"],
    }


def finalize_database(stage, runtime_root, original_root):
    with closing(sqlite3.connect(stage / "db/ofc.sqlite3")) as db, db:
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
                    relative = Path(value).relative_to(original_root)
                    db.execute(
                        f"UPDATE {table} SET {column}=? WHERE id=?",
                        (str(runtime_root / relative), ident),
                    )
        # Restored sessions are revoked; identities and memberships remain intact.
        db.execute("DELETE FROM browser_sessions")
        db.execute(
            "UPDATE generation_jobs SET status='failed',outcome='restored_backup' WHERE status='running'"
        )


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
            p.add_argument("--max-bytes", type=int, default=128 * 1024**3)
            p.add_argument("--max-files", type=int, default=100_000)
    p = sub.add_parser("reconcile")
    p.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.command == "backup":
        result = backup(args.path, args.key_file)
    elif args.command == "restore":
        result = restore(
            args.path,
            args.destination,
            args.key_file,
            args.runtime_root,
            max_bytes=args.max_bytes,
            max_files=args.max_files,
        )
    else:
        result = reconcile(args.apply)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
