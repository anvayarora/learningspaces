"""Application settings loaded from environment variables."""

from __future__ import annotations

import ssl
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "staging", "production"]
SslMode = Literal["disable", "require", "verify-full"]


class Settings(BaseSettings):
    """Runtime configuration. Every value comes from the environment."""

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "LearnSpaces API"
    app_env: Environment = "local"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    app_base_url: str = "http://127.0.0.1:8000"
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # Database (PostgreSQL only)
    database_url: str = (
        "postgresql+asyncpg://learnspaces_app:learnspaces_local@127.0.0.1:5432/learnspaces"
    )
    database_ssl_mode: SslMode = "disable"
    database_ca_cert_path: str | None = None
    db_pool_size: int = Field(default=5, ge=1, le=20)
    db_max_overflow: int = Field(default=5, ge=0, le=20)
    db_pool_timeout: int = Field(default=10, ge=1, le=60)

    # Redis
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_socket_timeout: float = Field(default=2.0, gt=0)

    # Authentication
    jwt_secret: str = "change-me-local-development-secret"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expiry: int = Field(default=60, ge=1)  # minutes
    password_min_length: int = Field(default=10, ge=8)
    allowed_origins: list[str] = Field(default_factory=list)

    # Storage
    storage_root: Path = Path("./storage")
    max_upload_size: int = Field(default=10 * 1024 * 1024, ge=1024)
    upload_chunk_size: int = Field(default=1024 * 1024, ge=64 * 1024)

    # AI
    llm_provider: Literal["mock", "groq"] = "mock"
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    agent_max_retries: int = Field(default=1, ge=0, le=3)

    # Video
    livekit_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: str | None = None
    # Short-lived by default: a token issued before an end request must expire
    # quickly even if LiveKit cleanup fails. The SDK refreshes live sessions.
    livekit_token_ttl_seconds: int = Field(default=600, ge=60, le=21600)
    livekit_cleanup_max_attempts: int = Field(default=3, ge=1, le=5)

    # Test harness (synthetic accounts only). Disabled by default.
    test_harness_enabled: bool = False
    test_harness_dir: Path | None = None

    # OCR
    ocr_provider: Literal["mock", "azure"] = "mock"
    azure_document_intelligence_endpoint: str | None = None
    azure_document_intelligence_key: str | None = None
    ocr_timeout_seconds: float = Field(default=45.0, gt=0)
    # Azure OCR stays disabled until resource use and failure handling are verified.
    ocr_azure_enabled: bool = False
    ocr_max_concurrency: int = Field(default=2, ge=1, le=8)
    ocr_max_file_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)

    # Public endpoint throttling (in-process, per client address).
    rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = Field(default=10, ge=1)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1)
    upload_rate_limit_requests: int = Field(default=20, ge=1)
    upload_rate_limit_window_seconds: int = Field(default=60, ge=1)

    @field_validator("database_url")
    @classmethod
    def _require_postgresql(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg:// driver")
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def azure_ocr_configured(self) -> bool:
        return bool(
            self.azure_document_intelligence_endpoint and self.azure_document_intelligence_key
        )

    def database_connect_args(self) -> dict:
        """Build asyncpg connect arguments, including TLS verification."""
        args: dict = {}
        if self.database_ssl_mode == "disable":
            return args
        if self.database_ssl_mode == "require":
            args["ssl"] = "require"
            return args

        context = ssl.create_default_context(cafile=self.database_ca_cert_path or None)
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        args["ssl"] = context
        return args

    def production_safety_checks(self) -> None:
        """Refuse to start production with unsafe configuration."""
        problems: list[str] = []
        if "change-me" in self.jwt_secret or len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be a strong, non-default value")
        if self.database_ssl_mode != "verify-full":
            problems.append("DATABASE_SSL_MODE must be verify-full in production")
        if self.log_level.upper() == "DEBUG":
            problems.append("LOG_LEVEL must not be DEBUG in production")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
