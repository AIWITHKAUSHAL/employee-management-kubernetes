"""Application configuration (12-factor: everything comes from the environment)."""

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed, validated settings loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- Application metadata -------------------------------------------------
    PROJECT_NAME: str = "Employee Management API"
    VERSION: str = "1.0.0"
    DESCRIPTION: str = "Production-style Employee Management REST API built with FastAPI."
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # --- API ------------------------------------------------------------------
    API_V1_PREFIX: str = "/api/v1"
    DOCS_URL: str = "/docs"
    REDOC_URL: str = "/redoc"
    OPENAPI_URL: str = "/openapi.json"
    CORS_ORIGINS: str = "*"

    # --- Database -------------------------------------------------------------
    DATABASE_URL: str = "sqlite:///./employees.db"
    SQL_ECHO: bool = False
    SEED_ON_STARTUP: bool = True

    # --- Pagination -----------------------------------------------------------
    DEFAULT_PAGE_SIZE: int = 10
    MAX_PAGE_SIZE: int = 100

    # --- Security / JWT -------------------------------------------------------
    # MUST be overridden in production. The app refuses to start if it is not.
    SECRET_KEY: str = "CHANGE-ME-dev-only-do-not-use-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "employee-management-api"
    JWT_AUDIENCE: str = "employee-management-clients"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    BCRYPT_ROUNDS: int = 12

    # --- Bootstrap admin (created on first start when seeding is enabled) ------
    FIRST_ADMIN_EMAIL: str = "admin@example.com"
    FIRST_ADMIN_PASSWORD: str = "Admin@12345"

    # --- Logging --------------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in {"production", "prod"}

    @model_validator(mode="after")
    def guard_production_secrets(self) -> "Settings":
        """Fail fast rather than shipping a publicly known signing key."""
        if self.is_production:
            if "CHANGE-ME" in self.SECRET_KEY or len(self.SECRET_KEY) < 32:
                raise ValueError(
                    "SECRET_KEY must be set to a strong random value in production. "
                    "Generate one with: python -c \'import secrets; print(secrets.token_urlsafe(64))\'"
                )
            if self.CORS_ORIGINS.strip() == "*":
                raise ValueError("CORS_ORIGINS must not be '*' in production.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor - also usable as a FastAPI dependency."""
    return Settings()


settings = get_settings()
