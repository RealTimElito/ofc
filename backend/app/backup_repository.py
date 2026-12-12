"""Encrypted immutable objects and atomic, independently restorable recovery points.

No object/point deletion or garbage collection. Retention and key custody are
operator responsibilities. Existing OFCB1 single-file backups remain supported.
"""

import argparse
import fcntl
import hashlib
import io
import json
import math
import os
import re
import resource
import sqlite3
import tempfile
import time
import uuid
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings
from app.operations import (
    CHUNK,
    DecryptedReader,
    EncryptedWriter,
    contained,
    read_key,
    referenced_assets,
    sync_directory,
)

POINT_LIMIT = 16 * 1024**2
IDENTIFIER = re.compile(r"[0-9a-f]{32}")


def object_key(key, kind, ident):
    # Each immutable object/manifest uses a separate key: OFCB1's random nonce
    # prefix is never shared across thousands of encryptions under one key.
    if kind not in ("object", "point") or not IDENTIFIER.fullmatch(ident):
        raise ValueError("Invalid encryption domain")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=f"OFC-OBJECTS-1/{kind}/{ident}".encode(),
    ).derive(key)


@contextmanager
def descriptor_budget(required):
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and required > hard:
        raise ValueError("Backup file descriptor hard limit is insufficient")
    raised = soft != resource.RLIM_INFINITY and required > soft
    if raised:
        resource.setrlimit(resource.RLIMIT_NOFILE, (required, hard))
    try:
        yield {"soft": required if raised else soft, "hard": hard, "required": required}
    finally:
        if raised:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def identity(stat):
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Repository requires regular files")
    return path.stat()


def object_path(repository, ident):
    if not isinstance(ident, str) or not IDENTIFIER.fullmatch(ident):
        raise ValueError("Invalid object identifier")
    return repository / "objects" / (ident + ".ofco")


def point_path(repository, ident):
    if not isinstance(ident, str) or not IDENTIFIER.fullmatch(ident):
        raise ValueError("Invalid recovery point identifier")
    return repository / "points" / (ident + ".ofcp")


def load_point(repository, point, key):
    path = point_path(repository, point)
    regular(path)
    with (
        path.open("rb") as source,
        io.BufferedReader(
            DecryptedReader(source, object_key(key, "point", point), POINT_LIMIT)
        ) as reader,
    ):
        data = json.loads(reader.read())
    if data.get("format") != "OFC-OBJECTS-1" or data.get("point") != point:
        raise ValueError("Unsupported recovery point")
    return data


class DigestWriter:
    def __init__(self, stream):
        self.stream, self.digest = stream, hashlib.sha256()

    def write(self, data):
        self.digest.update(data)
        return self.stream.write(data)

    def flush(self):
        self.stream.flush()

    def fileno(self):
        return self.stream.fileno()


class DigestReader:
    def __init__(self, stream):
        self.stream, self.digest = stream, hashlib.sha256()

    def read(self, size=-1):
        value = self.stream.read(size)
        self.digest.update(value)
        return value


def store_object(repository, source, key, staging):
    ident = uuid.uuid4().hex
    temporary = staging / ident
    digest = hashlib.sha256()
    count = 0
    with temporary.open("xb") as stream:
        temporary.chmod(0o600)
        output = DigestWriter(stream)
        writer = EncryptedWriter(output, object_key(key, "object", ident))
        while data := source.read(CHUNK):
            digest.update(data)
            count += len(data)
            writer.write(data)
        writer.finish()
    target = object_path(repository, ident)
    os.link(temporary, target)  # no-clobber publication; immutable after this point
    temporary.unlink()
    sync_directory(target.parent)
    stat = regular(target)
    return {
        "object": ident,
        "bytes": count,
        "sha256": digest.hexdigest(),
        "cipher_bytes": stat.st_size,
        "cipher_sha256": output.digest.hexdigest(),
        "object_identity": identity(stat),
    }


def capture_objects(repository, prior, key, settings):
    root = settings.ofc_data_dir.resolve()
    with ExitStack() as stack:
        # Only the small DB snapshot is plaintext staging, on the live DB volume.
        local = Path(
            stack.enter_context(
                tempfile.TemporaryDirectory(prefix=".ofc-point-", dir=settings.db_path.parent)
            )
        )
        staging = Path(
            stack.enter_context(tempfile.TemporaryDirectory(prefix=".ofc-objects-", dir=repository))
        )
        snapshot = local / "db.sqlite3"
        files, new_files = {}, {}
        opened = []
        try:
            with (
                closing(sqlite3.connect(settings.db_path, timeout=30)) as guard,
                closing(sqlite3.connect(settings.db_path)) as source,
            ):
                guard.execute("BEGIN IMMEDIATE")
                locked = time.monotonic()
                captured = time.time()
                source.execute("BEGIN")
                source.execute("SELECT count(*) FROM sqlite_schema").fetchone()
                assets = sorted(referenced_assets(source, root))
                # Adjust only this process's soft limit, within its existing hard limit.
                # ExitStack restores it after the pinned descriptors have closed.
                descriptors = stack.enter_context(descriptor_budget(len(assets) + 64))
                for path in assets:
                    stat = regular(path)
                    rel = str(path.relative_to(root))
                    old = prior.get(rel)
                    reusable = False
                    if old and old.get("source_identity") == identity(stat):
                        obj = object_path(repository, old["object"])
                        try:
                            reusable = identity(regular(obj)) == old["object_identity"]
                        except (OSError, ValueError):
                            pass
                    if reusable:
                        files[rel] = old
                    else:
                        # An open FD pins the captured immutable inode without changing ctime.
                        fd = path.open("rb")
                        opened.append(fd)
                        if identity(os.fstat(fd.fileno())) != identity(stat):
                            raise ValueError("Asset changed during capture")
                        new_files[rel] = (fd, stat)
                guard.rollback()
                lock_seconds = time.monotonic() - locked
                with closing(sqlite3.connect(snapshot)) as target:
                    source.backup(target)
                source.rollback()
            snapshot.chmod(0o600)
            copied_bytes = 0
            for rel, (fd, before) in new_files.items():
                record = store_object(repository, fd, key, staging)
                after = os.fstat(fd.fileno())
                # Application assets are immutable; unlink is allowed while an FD pins bytes.
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (
                    before.st_ctime_ns != after.st_ctime_ns and before.st_nlink == after.st_nlink
                ):
                    raise ValueError("Asset mutated during backup")
                record["source_identity"] = identity(before)
                files[rel] = record
                copied_bytes += record["bytes"]
                fd.close()
            with snapshot.open("rb") as db:
                files["db/ofc.sqlite3"] = store_object(repository, db, key, staging)
            return files, {
                "snapshot_epoch": captured,
                "copy_completed_epoch": time.time(),
                "elapsed_seconds": time.monotonic() - locked,
                "writer_lock_seconds": lock_seconds,
                "file_descriptor_limits": descriptors,
                "copied_assets": len(new_files),
                "reused_assets": len(files) - 1 - len(new_files),
                "copied_asset_bytes": copied_bytes,
                "database_bytes": files["db/ofc.sqlite3"]["bytes"],
            }
        finally:
            for fd in opened:
                fd.close()


def backup(repository, key_file, *, refresh_after_seconds=300):
    if not math.isfinite(refresh_after_seconds) or refresh_after_seconds <= 0:
        raise ValueError("Capture refresh interval must be positive and finite")
    started = time.monotonic()
    repository = Path(repository).resolve()
    settings = get_settings()
    root = settings.ofc_data_dir.resolve()
    if repository.is_relative_to(root):
        raise ValueError("Repository must be outside application storage")
    repository.mkdir(mode=0o700, parents=True, exist_ok=True)
    repository.chmod(0o700)
    for name in ("objects", "points"):
        path = repository / name
        if path.is_symlink():
            raise ValueError("Invalid repository directory")
        path.mkdir(mode=0o700, exist_ok=True)
        path.chmod(0o700)
    sync_directory(repository)
    sync_directory(repository.parent)
    key = read_key(key_file)
    lock_path = repository / "LOCK"
    if lock_path.is_symlink():
        raise ValueError("Invalid repository lock")
    with lock_path.open("a+b") as lock:
        lock_path.chmod(0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = repository / "CURRENT"
        prior = {}
        if current.exists():
            regular(current)
            prior = load_point(repository, current.read_text().strip(), key)["files"]
        original_objects = {r["object"] for rel, r in prior.items() if rel != "db/ofc.sqlite3"}
        history = []
        for _ in range(3):
            files, capture = capture_objects(repository, prior, key, settings)
            capture["selected_for_publication"] = (
                capture["elapsed_seconds"] <= refresh_after_seconds
            )
            history.append(capture)
            if capture["selected_for_publication"]:
                break
            # The next fixed DB/asset capture reuses the already durable objects.
            # Never publish an old capture merely because its bulk copy completed.
            prior = files
        else:
            raise ValueError(
                "No fresh recovery point after three captures; previous point preserved"
            )
        with tempfile.TemporaryDirectory(prefix=".ofc-objects-", dir=repository) as scratch:
            staging = Path(scratch)
            point = uuid.uuid4().hex
            manifest = {
                "format": "OFC-OBJECTS-1",
                "point": point,
                "original_root": str(root),
                "snapshot_epoch": capture["snapshot_epoch"],
                "capture_history": history,
                "files": files,
            }
            data = json.dumps(manifest, sort_keys=True).encode()
            if len(data) > POINT_LIMIT:
                raise ValueError("Recovery point manifest too large")
            temporary = staging / "point"
            with temporary.open("xb") as out:
                temporary.chmod(0o600)
                writer = EncryptedWriter(out, object_key(key, "point", point))
                writer.write(data)
                writer.finish()
            target = point_path(repository, point)
            os.link(temporary, target)
            sync_directory(target.parent)
            restorable = time.time()
            pointer = staging / "current"
            with pointer.open("x") as out:
                pointer.chmod(0o600)
                out.write(point + "\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(pointer, current)
            sync_directory(repository)
            reused = sum(
                r["object"] in original_objects
                for rel, r in files.items()
                if rel != "db/ofc.sqlite3"
            )
            return {
                "operation": "repository_backup",
                "point": point,
                "snapshot_epoch": capture["snapshot_epoch"],
                "capture_passes": history,
                "capture_refresh_after_seconds": refresh_after_seconds,
                "independently_restorable_epoch": restorable,
                "current_published_epoch": time.time(),
                "seconds": time.monotonic() - started,
                "writer_lock_seconds": capture["writer_lock_seconds"],
                "total_writer_lock_seconds": sum(c["writer_lock_seconds"] for c in history),
                "asset_count": len(files) - 1,
                "file_descriptor_limits": capture["file_descriptor_limits"],
                "copied_assets": len(files) - 1 - reused,
                "reused_assets": reused,
                "copied_asset_operations": sum(c["copied_assets"] for c in history),
                "copied_asset_bytes": sum(c["copied_asset_bytes"] for c in history),
                "copied_database_bytes": sum(c["database_bytes"] for c in history),
                "database_bytes": files["db/ofc.sqlite3"]["bytes"],
            }


def restore(repository, point, destination, key_file, max_bytes=128 * 1024**3, max_files=100000):
    from app.operations import finalize_database

    started = time.monotonic()
    repository, destination = Path(repository).resolve(), Path(destination).resolve()
    key = read_key(key_file)
    if point is None:
        regular(repository / "CURRENT")
        point = (repository / "CURRENT").read_text().strip()
    manifest = load_point(repository, point, key)
    files = manifest["files"]
    if destination.exists() or max_bytes <= 0 or max_files <= 0:
        raise ValueError("Invalid restore destination or limits")
    if len(files) > max_files or sum(r["bytes"] for r in files.values()) > max_bytes:
        raise ValueError("Restore exceeds operator limit")
    if "db/ofc.sqlite3" not in files:
        raise ValueError("Database missing from recovery point")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ofc-restore-", dir=destination.parent) as scratch:
        stage = Path(scratch) / "data"
        stage.mkdir(mode=0o700)
        for rel, record in files.items():
            if not isinstance(rel, str) or Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ValueError("Invalid recovery point path")
            path = contained(stage / rel, stage)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            obj = object_path(repository, record["object"])
            if regular(obj).st_size != record["cipher_bytes"]:
                raise ValueError("Object size mismatch")
            digest, count = hashlib.sha256(), 0
            with obj.open("rb") as src, path.open("xb") as out:
                path.chmod(0o600)
                source = DigestReader(src)
                with io.BufferedReader(
                    DecryptedReader(
                        source, object_key(key, "object", record["object"]), record["bytes"]
                    )
                ) as reader:
                    while data := reader.read(CHUNK):
                        digest.update(data)
                        count += len(data)
                        out.write(data)
                out.flush()
                os.fsync(out.fileno())
            if (
                count != record["bytes"]
                or digest.hexdigest() != record["sha256"]
                or source.digest.hexdigest() != record["cipher_sha256"]
            ):
                raise ValueError("Object integrity mismatch")
        finalize_database(stage, destination, manifest["original_root"])
        for directory in sorted((p for p in stage.rglob("*") if p.is_dir()), reverse=True):
            sync_directory(directory)
        sync_directory(stage)
        os.rename(stage, destination)
        sync_directory(destination.parent)
    return {
        "operation": "repository_restore",
        "point": point,
        "seconds": time.monotonic() - started,
        "snapshot_epoch": manifest["snapshot_epoch"],
        "asset_count": len(files) - 1,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore"))
    parser.add_argument("repository", type=Path)
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--point")
    parser.add_argument("--refresh-after-seconds", type=float, default=300)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--max-bytes", type=int, default=128 * 1024**3)
    parser.add_argument("--max-files", type=int, default=100000)
    args = parser.parse_args()
    if args.operation == "backup":
        result = backup(
            args.repository, args.key_file, refresh_after_seconds=args.refresh_after_seconds
        )
    else:
        if args.destination is None:
            parser.error("Restore requires --destination")
        result = restore(
            args.repository,
            args.point,
            args.destination,
            args.key_file,
            args.max_bytes,
            args.max_files,
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
