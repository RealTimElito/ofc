"""Operator-only offline bootstrap, recovery and migration. No HTTP bootstrap."""

import argparse
import getpass
import json
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import BrowserSession, User


def migrate():
    import sqlite3
    from contextlib import closing

    from alembic import command
    from alembic.config import Config

    from app.config import get_settings
    from app.db.session import require_safe_sqlite

    require_safe_sqlite()
    command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")
    # Persistent database setting, changed only by the offline maintenance command.
    # WAL needs local storage and a SQLite build with the WAL-reset fix.
    get_engine().dispose()
    with closing(sqlite3.connect(get_settings().db_path, timeout=30)) as db:
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("Could not enable WAL on application storage")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=["migrate", "bootstrap", "recover", "rotate-keys", "assign-legacy", "map-docx"],
    )
    parser.add_argument("--username", default="admin")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--document-id", type=int)
    parser.add_argument("--upload-id", type=int)
    args = parser.parse_args()
    if args.command == "migrate":
        migrate()
        return
    if args.command in ("rotate-keys", "assign-legacy", "map-docx"):
        with Session(get_engine()) as db:
            if args.command == "rotate-keys":
                from app.services.crypto import rotate_credentials

                rotate_credentials(db)
                print("Credentials rotated atomically; retain recovery keys until backup expiry")
            elif args.command == "map-docx":
                if not args.document_id or not args.upload_id:
                    parser.error("--document-id and --upload-id are required")
                from app.legacy import map_docx

                print(json.dumps(map_docx(db, args.document_id, args.upload_id)))
            else:
                if not args.manifest:
                    parser.error("--manifest is required; dry-run unless --apply")
                from app.legacy import assign

                print(
                    json.dumps(assign(db, json.loads(args.manifest.read_text()), apply=args.apply))
                )
        return
    from app.auth import hasher

    password = getpass.getpass("New password (at least 14 characters): ")
    if len(password) < 14:
        raise SystemExit("Password too short")
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.username == args.username))
        if args.command == "bootstrap":
            if db.scalar(select(User.id).limit(1)):
                raise SystemExit("Bootstrap disabled: users already exist")
            user = User(username=args.username, admin=True, password_hash=hasher.hash(password))
            db.add(user)
        else:
            if not user:
                raise SystemExit("User not found")
            user.password_hash = hasher.hash(password)
            user.disabled = False
            db.execute(delete(BrowserSession).where(BrowserSession.user_id == user.id))
        db.commit()
    print("Account updated; no secret written to configuration or logs")


if __name__ == "__main__":
    main()
