"""Runtime configuration.

Live trading is off unless EXBOT_ALLOW_LIVE is the string "true".
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    exbot_env: str = "development"
    exbot_secret_key: str = "dev-only-change-me"
    exbot_encryption_key: str = ""
    exbot_allow_live: bool = False
    exbot_enable_streams: bool = True

    database_url: str = "sqlite:///./data/exbot.db"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:3010,http://127.0.0.1:3010"
    )

    cryptopanic_token: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    binance_demo_api_key: str = ""
    binance_demo_api_secret: str = ""
    bybit_demo_api_key: str = ""
    bybit_demo_api_secret: str = ""
    okx_demo_api_key: str = ""
    okx_demo_api_secret: str = ""
    okx_demo_passphrase: str = ""

    quote_max_age_seconds: int = 20
    scan_interval_seconds: int = 60

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
