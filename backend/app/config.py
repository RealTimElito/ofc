"""OFC application settings — air-gapped by default."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ofc_data_dir: Path = Path("./data")
    ofc_secret_key: str = "change-me-to-a-long-random-string"
    ofc_fernet_key: str = ""

    ofc_environment: str = "development"
    ofc_secret_key_file: str = ""
    ofc_keyring_file: str = ""
    ofc_key_id: str = "primary"
    ofc_cookie_secure: bool = True
    ofc_session_seconds: int = 28800
    ofc_allowed_llm_urls: str = "http://127.0.0.1:11434/v1"
    ofc_allowed_db_hosts: str = ""
    ofc_sqlite_roots: str = ""
    ofc_max_upload_bytes: int = 10 * 1024 * 1024
    ofc_project_quota_bytes: int = 100 * 1024 * 1024
    ofc_query_timeout_seconds: int = 5
    ofc_query_max_bytes: int = 1024 * 1024
    ofc_max_active_jobs: int = 2
    ofc_context_tokens: int = 32768

    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "llama3.1"
    llm_timeout_seconds: int = 300
    llm_max_tokens: int = 4096
    llm_temperature: float = 0.3
    llm_system_prompt: str = (
        "You are a careful technical report writer in an air-gapped environment. "
        "Use only the provided context, examples, and brief. Do not invent facts. "
        "If data is missing, say so explicitly. Match the tone and structure of "
        "example reports when they are supplied."
    )

    ofc_host: str = "0.0.0.0"
    ofc_port: int = 8000
    ofc_cors_origins: str = "http://localhost:5173,http://localhost:8080"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.ofc_cors_origins.split(",") if o.strip()]

    @property
    def uploads_dir(self) -> Path:
        return self.ofc_data_dir / "uploads"

    @property
    def library_docx_dir(self) -> Path:
        """Durable .docx binaries for library docs (theme import without re-upload)."""
        return self.ofc_data_dir / "library_docx"

    @property
    def reports_dir(self) -> Path:
        return self.ofc_data_dir / "reports"

    @property
    def themes_dir(self) -> Path:
        return self.ofc_data_dir / "themes"

    def theme_assets_dir(self, report_id: int) -> Path:
        return self.themes_dir / f"report_{report_id}"

    @property
    def style_cache_dir(self) -> Path:
        return self.ofc_data_dir / "style_cache"

    @property
    def db_path(self) -> Path:
        return self.ofc_data_dir / "db" / "ofc.sqlite3"

    def ensure_dirs(self) -> None:
        for path in (
            self.ofc_data_dir,
            self.uploads_dir,
            self.library_docx_dir,
            self.reports_dir,
            self.themes_dir,
            self.style_cache_dir,
            self.db_path.parent,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.ofc_secret_key_file:
        secret_path = Path(settings.ofc_secret_key_file)
        if secret_path.stat().st_mode & 0o077:
            raise ValueError("Secret files must be readable only by their owner")
        settings.ofc_secret_key = secret_path.read_text().strip()
    if settings.ofc_environment == "production":
        if len(settings.ofc_secret_key) < 32 or settings.ofc_secret_key.startswith("change-me"):
            raise ValueError(
                "Production requires a non-sample encryption secret of at least 32 characters"
            )
        if not settings.ofc_cookie_secure:
            raise ValueError("Production requires secure cookies")
    settings.ensure_dirs()
    return settings
