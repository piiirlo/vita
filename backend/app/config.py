from typing import Literal

from cryptography.fernet import Fernet
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str
    # Fernet key used to encrypt saved connection passwords.
    vita_secret_key: str

    # The admin user, created on startup if it doesn't exist yet. An existing user's
    # password is never overwritten (use `python -m app.reset_password`).
    vita_admin_username: str | None = None
    vita_admin_password: str | None = None

    # Login sessions.
    vita_session_days: int = 7
    # "auto": Secure cookie unless the request is for localhost / 127.0.0.1.
    vita_cookie_secure: Literal["auto", "true", "false"] = "auto"

    # File uploads (CSV / Excel -> a table in the built-in Uploads database, on the same
    # Postgres server as the metadata DB; see app/uploads/).
    vita_uploads_db: str = "vita_uploads"
    vita_upload_max_mb: int = 50
    vita_upload_max_rows: int = 5_000_000
    vita_upload_max_columns: int = 500
    # Where files wait between upload and import (deleted after import or after an hour).
    vita_upload_dir: str = "/tmp/vita-uploads"
    # Create the Uploads database, roles and connection on startup (tests turn this off).
    vita_uploads_on_startup: bool = True

    # Email (Part 19): reports and alerts are sent through this SMTP server. Only here (.env),
    # never in the database. Not configured = no SMTP_HOST or no SMTP_FROM.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    # "starttls" (default), "ssl" (implicit TLS, usually port 465) or "none" (e.g. Mailpit).
    smtp_tls: Literal["starttls", "ssl", "none"] = "starttls"
    # The address people open Vita at, for links in emails (no trailing slash).
    vita_public_url: str = "http://localhost:5173"
    # The scheduler service (`python -m app.scheduler`): how often it looks for due jobs
    # (and for "Send now" runs waiting for it).
    vita_scheduler_poll_seconds: int = 5
    # Chart images (Part 19 round 2): the scheduler's headless Chromium opens the app's
    # /render page here (the frontend inside the Docker network: dev Vite, prod nginx) and
    # sends that page's /internal/render calls to the backend directly.
    vita_render_url: str = "http://frontend:5173"
    vita_internal_api_url: str = "http://backend:8000"
    # Per chart: how long a chart may take to draw before it's left out of the email.
    vita_render_chart_timeout_seconds: int = 30
    # The most an email may weigh (images, PDF, CSV). Past it, images are dropped.
    vita_email_max_mb: int = 10

    @field_validator("smtp_tls", mode="before")
    @classmethod
    def _tls_aliases(cls, value: object) -> object:
        if isinstance(value, str):
            lowered = value.strip().lower()
            aliases = {"true": "starttls", "yes": "starttls", "false": "none", "no": "none"}
            return aliases.get(lowered, lowered)
        return value

    @field_validator("smtp_host", "smtp_user", "smtp_password", "smtp_from", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("vita_secret_key")
    @classmethod
    def _valid_fernet_key(cls, value: str) -> str:
        try:
            Fernet(value.encode())
        except ValueError as exc:
            raise ValueError(
                "VITA_SECRET_KEY is missing or not a valid Fernet key. "
                "See .env.example for how to generate one."
            ) from exc
        return value


settings = Settings()  # values come from the environment
