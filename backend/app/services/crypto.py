"""Versioned encryption keys with explicit legacy recovery and offline rotation."""

import base64
import hashlib
import json
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _keys():
    s = get_settings()
    if s.ofc_keyring_file:
        path = Path(s.ofc_keyring_file)
        if path.stat().st_mode & 0o077:
            raise ValueError("Keyring must have owner-only permissions")
        keys = {
            name: Fernet(value.encode()) for name, value in json.loads(path.read_text()).items()
        }
        if s.ofc_key_id not in keys:
            raise ValueError("Active encryption key is missing")
        return keys
    value = s.ofc_fernet_key or s.ofc_secret_key
    try:
        key = Fernet(value.encode())
    except (ValueError, TypeError):
        key = Fernet(base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()))
    return {s.ofc_key_id: key, "legacy": key}


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    name = get_settings().ofc_key_id
    return name + ":" + _keys()[name].encrypt(plaintext.encode()).decode()


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    name, payload = token.split(":", 1) if ":" in token else ("legacy", token)
    try:
        return _keys()[name].decrypt(payload.encode()).decode()
    except (KeyError, InvalidToken) as exc:
        raise ValueError("Credential key unavailable; use protected key recovery") from exc


def rotate_credentials(db):
    from app.models import DbConnection, LlmProfile

    # One transaction: old keys must remain in the protected keyring until backups expire.
    for row in db.query(DbConnection):
        row.dsn_enc = encrypt_secret(decrypt_secret(row.dsn_enc))
    for row in db.query(LlmProfile):
        row.api_key_enc = encrypt_secret(decrypt_secret(row.api_key_enc))
    db.commit()
