from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Govinix Pharmacy API"
    app_env: str = "development"
    debug: bool = False
    inventory_public_dev_mode: bool = False
    inventory_public_dev_write_mode: bool = False
    api_v1_prefix: str = "/api/v1"

    database_url: str
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    media_directory: str = "media"

    secret_key: str = "change-me"
    access_token_expire_minutes: int = Field(default=30, gt=0)
    refresh_token_cookie_secure: bool | None = None
    ai_history_days: int = Field(default=90, gt=0)
    ai_min_active_sales_days: int = Field(default=3, gt=0)
    ai_safety_stock_days: int = Field(default=7, ge=0)
    ai_target_coverage_days: int = Field(default=30, gt=0)
    ai_slow_moving_days: int = Field(default=90, gt=0)
    ai_slow_sales_days: int = Field(default=5, ge=0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def secure_refresh_token_cookie(self) -> bool:
        if self.refresh_token_cookie_secure is not None:
            return self.refresh_token_cookie_secure
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
