"""Disposable repository interruption worker; synthetic data only."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
from app import backup_repository as repository


def interrupted_copy(path):
    root = Path(path)
    previous = (root / "CURRENT").read_text().strip()
    asset = Path("/data/themes/repository-interruption.bin")
    with asset.open("xb") as stream:
        asset.chmod(0o600)
        block = os.urandom(1024**2)
        for _ in range(16):
            stream.write(block)
        stream.flush()
        os.fsync(stream.fileno())
    ready = Path("/trial/repository-interruption.ready")
    ready.unlink(missing_ok=True)
    child = subprocess.Popen(
        [sys.executable, __file__, "pause-mid-copy", path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 120
        while not ready.exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Interruption boundary was not reached")
            time.sleep(0.05)
        boundary = json.loads(ready.read_text())
        child.kill()
        child.wait(timeout=10)
        assert child.returncode == -9
        assert (root / "CURRENT").read_text().strip() == previous
        return dict(
            operation="interrupted_repository_backup",
            previous_point=previous,
            killed_epoch=time.time(),
            returncode=child.returncode,
            current_unchanged=True,
            **boundary,
        )
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def main():
    mode, path = sys.argv[1:]
    if mode == "backup":
        result = repository.backup(path, "/trial/key")
    elif mode == "interrupt":
        result = interrupted_copy(path)
    elif mode == "pause-mid-copy":
        write = repository.EncryptedWriter.write

        def pause(self, data):
            result = write(self, data)
            if len(data) >= 1024**2:
                Path("/trial/repository-interruption.ready").write_text(
                    json.dumps(
                        {"mid_copy_epoch": time.time(), "plaintext_bytes_written": len(data)}
                    )
                )
                while True:
                    time.sleep(1)
            return result

        repository.EncryptedWriter.write = pause
        repository.backup(path, "/trial/key")
        raise RuntimeError("No copy was interrupted")
    else:
        raise ValueError("Unknown qualification operation")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
