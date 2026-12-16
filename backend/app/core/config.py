"""Application settings, loaded from environment and validated at startup."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_INSECURE_DEFAULT = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "FashionVerse"
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    PUBLIC_BASE_URL: str = "http://localhost:8000"
    FRONTEND_BASE_URL: str = "http://localhost:3000"

    SECRET_KEY: str = _INSECURE_DEFAULT
    JWT_SECRET_KEY: str = _INSECURE_DEFAULT
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    # Encrypts sensitive columns at rest (TOTP secrets, payout details). 32 url-safe base64 bytes.
    FIELD_ENCRYPTION_KEY: str = ""

    DATABASE_URL: str = "postgresql+asyncpg://fashionverse:fashionverse@localhost:5432/fashionverse"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str | None = None

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    STORAGE_PROVIDER: Literal["local", "s3"] = "local"
    STORAGE_LOCAL_DIR: str = "uploads"
    STORAGE_LOCAL_PRIVATE_DIR: str = "uploads_private"  # never mounted/served
    STORAGE_PRIVATE_BUCKET: str = ""
    STORAGE_BUCKET: str = ""
    STORAGE_ENDPOINT: str = ""
    STORAGE_REGION: str = "ap-south-1"
    STORAGE_ACCESS_KEY: str = ""
    STORAGE_SECRET_KEY: str = ""
    CDN_BASE_URL: str = ""
    MAX_UPLOAD_BYTES: int = 15 * 1024 * 1024
    MAX_VIDEO_UPLOAD_BYTES: int = 200 * 1024 * 1024

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "FashionVerse <no-reply@fashionverse.local>"

    SMS_PROVIDER: Literal["console", "msg91", "twilio"] = "console"
    SMS_API_KEY: str = ""

    EXPO_PUSH_ACCESS_TOKEN: str = ""

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    PAYMENT_PROVIDER: Literal["razorpay", "fake"] = "razorpay"
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    PAYMENT_CURRENCY: str = "INR"

    QDRANT_URL: str = ""
    QDRANT_API_KEY: str = ""
    OLLAMA_BASE_URL: str = ""
    OLLAMA_MODEL: str = "qwen2.5:7b-instruct"
    # Self-hosted model behind an OpenAI-compatible API (vLLM, SGLang, llama.cpp, Ollama /v1, ...).
    # When LLM_BASE_URL is set it is used instead of OLLAMA_BASE_URL. Example: http://gpu-server:8000/v1
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_REASONING_EFFORT: str = ""  # gpt-oss: low | medium | high
    AI_SERVICE_URL: str = ""
    AI_SERVICE_TIMEOUT_SECONDS: float = 30.0
    AI_SERVICE_TOKEN: str = ""

    OPENWEATHER_API_KEY: str = ""

    SENTRY_DSN: str = ""
    LOG_LEVEL: str = "INFO"

    RATE_LIMIT_DEFAULT_PER_MINUTE: int = 120
    RATE_LIMIT_AUTH_PER_MINUTE: int = 10
    RATE_LIMIT_WRITE_PER_MINUTE: int = 60

    BOOTSTRAP_ADMIN_EMAIL: str = ""

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        # Accepts "a, b" or a JSON list '["a", "b"]' (the field is NoDecode, so both arrive as text).
        if isinstance(v, str):
            if v.strip().startswith("["):
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Settings:
        if self.APP_ENV in ("staging", "production"):
            problems: list[str] = []
            for name in ("SECRET_KEY", "JWT_SECRET_KEY"):
                value = getattr(self, name)
                if value == _INSECURE_DEFAULT or len(value) < 32:
                    problems.append(f"{name} must be set to a random value of at least 32 characters")
            if not self.FIELD_ENCRYPTION_KEY:
                problems.append("FIELD_ENCRYPTION_KEY is required")
            if self.PAYMENT_PROVIDER == "fake":
                problems.append("PAYMENT_PROVIDER=fake is not allowed outside development/test")
            if self.PAYMENT_PROVIDER == "razorpay" and not (
                self.RAZORPAY_KEY_ID and self.RAZORPAY_KEY_SECRET and self.RAZORPAY_WEBHOOK_SECRET
            ):
                problems.append("Razorpay keys and webhook secret are required")
            if self.STORAGE_PROVIDER == "s3" and (not self.STORAGE_PRIVATE_BUCKET
                                                 or self.STORAGE_PRIVATE_BUCKET == self.STORAGE_BUCKET):
                problems.append("STORAGE_PRIVATE_BUCKET must be set to a separate, non-public bucket")
            if self.STORAGE_PROVIDER != "s3":
                problems.append("STORAGE_PROVIDER must be s3 (object storage) in staging/production")
            if self.DEBUG:
                problems.append("DEBUG must be false")
            if problems:
                raise ValueError("Invalid configuration: " + "; ".join(problems))
        return self

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def celery_broker(self) -> str:
        return self.CELERY_BROKER_URL or self.REDIS_URL


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
