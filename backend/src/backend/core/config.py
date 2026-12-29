import base64
import binascii
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT_ENV_FILE = Path(__file__).resolve().parents[4] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        env_parse_none_str="null",
        hide_input_in_errors=True,
        secrets_dir="/run/secrets" if Path("/run/secrets").is_dir() else None,
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5433, ge=1, le=65535)
    postgres_user: str = "flowpilot"
    postgres_password: SecretStr
    postgres_db: str = "flowpilot"

    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0)

    dependency_timeout_seconds: int = Field(default=2, ge=2, le=10)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    http_allowed_origins: list[str] = Field(default_factory=list)
    http_private_origins: list[str] = Field(default_factory=list)
    file_max_bytes: int = Field(default=10 * 1024**2, ge=1, le=32 * 1024**2)
    file_workspace_bytes: int = Field(default=128 * 1024**2, ge=1, le=1024**3)
    file_upload_concurrency: int = Field(default=4, ge=1, le=16)
    file_retention_days: int = Field(default=7, ge=1, le=90)
    studio_max_columns: int = Field(default=256, ge=51, le=2048)
    studio_scratch_bytes: int = Field(default=256 * 1024**2, ge=16 * 1024**2, le=1024**3)
    studio_export_bytes: int = Field(default=64 * 1024**2, ge=1024**2, le=512 * 1024**2)
    studio_record_bytes: int = Field(default=1024**2, ge=64 * 1024, le=16 * 1024**2)
    pdf_font_path: str | None = None
    template_root: Path = ROOT_ENV_FILE.parent / "examples"
    ocr_endpoint: str | None = None
    bootstrap_token: SecretStr | None = None
    metrics_token: SecretStr | None = None
    session_cookie_secure: bool = True
    session_hours: int = Field(default=12, ge=1, le=168)
    workspace_concurrency: int = Field(default=4, ge=1, le=50)
    execution_retention_days: int | None = Field(default=None, ge=1, le=3650)
    rate_limit_namespace: str = Field(
        default="flowpilot", pattern=r"^[A-Za-z0-9_-]{1,60}$"
    )
    credential_key: SecretStr | None = None
    reset_frontend_origin: str | None = None
    postgres_connector_host: str | None = None
    postgres_connector_port: int = Field(default=5432, ge=1, le=65535)
    postgres_connector_tls: bool = True
    mysql_connector_host: str | None = None
    mysql_connector_port: int = Field(default=3306, ge=1, le=65535)
    mysql_connector_tls: bool = True
    smtp_host: str | None = None
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_tls_mode: Literal["implicit", "starttls"] = "implicit"
    smtp_sender: str | None = None
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or "*" in origin
                or parsed.username is not None
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins")
            # Accessing port also validates its syntax and range.
            if parsed.port == 0:
                raise ValueError("CORS origin ports must be positive")
        return origins

    @field_validator("http_allowed_origins", "http_private_origins")
    @classmethod
    def normalize_http_origins(cls, origins: list[str]) -> list[str]:
        cls.validate_origins(origins)
        return [
            str(httpx.URL(origin).copy_with(path="/")).removesuffix("/")
            for origin in origins
        ]

    @field_validator("ocr_endpoint")
    @classmethod
    def check_ocr_endpoint(cls, value: str | None) -> str | None:
        if not value:
            return None
        parsed = urlsplit(value)
        cls.validate_origins([f"{parsed.scheme}://{parsed.netloc}"])
        if parsed.query or parsed.fragment or not parsed.path.startswith("/"):
            raise ValueError("OCR endpoint must be a fixed HTTP(S) URL with a path")
        return value

    @field_validator("bootstrap_token", "metrics_token")
    @classmethod
    def check_bootstrap_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("Installation token must contain at least 32 characters")
        return value

    @field_validator("credential_key")
    @classmethod
    def check_credential_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return value
        try:
            key = base64.b64decode(
                value.get_secret_value(), altchars=b"-_", validate=True
            )
        except (binascii.Error, ValueError):
            raise ValueError("Credential key must be URL-safe base64") from None
        if len(key) != 32:
            raise ValueError("Credential key must decode to 32 bytes")
        return value

    @field_validator("reset_frontend_origin")
    @classmethod
    def check_reset_origin(cls, value: str | None) -> str | None:
        if value is not None:
            cls.validate_origins([value])
        return value

    @property
    def credential_key_bytes(self) -> bytes | None:
        if self.credential_key is None:
            return None
        return base64.urlsafe_b64decode(self.credential_key.get_secret_value())

    @property
    def postgres_connector(self) -> tuple[str, int, bool] | None:
        if not self.postgres_connector_host:
            return None
        return (
            self.postgres_connector_host,
            self.postgres_connector_port,
            self.postgres_connector_tls,
        )

    @property
    def mysql_connector(self) -> tuple[str, int, bool] | None:
        if not self.mysql_connector_host:
            return None
        return (
            self.mysql_connector_host,
            self.mysql_connector_port,
            self.mysql_connector_tls,
        )

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def redis_url(self) -> str:
        return URL.create(
            "redis",
            host=self.redis_host,
            port=self.redis_port,
            database=str(self.redis_db),
        ).render_as_string()
