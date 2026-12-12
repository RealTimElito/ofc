"""Exact operator allowlists, checked before credentials are released."""

from urllib.parse import urlsplit

from fastapi import HTTPException

from app.config import get_settings


def validate_llm_url(value: str) -> str:
    value = value.rstrip("/")
    parsed = urlsplit(value)
    allowed = {
        v.strip().rstrip("/") for v in get_settings().ofc_allowed_llm_urls.split(",") if v.strip()
    }
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or value not in allowed
    ):
        raise HTTPException(400, "LLM destination is not approved by the operator")
    return value
