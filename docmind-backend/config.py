"""Application configuration loaded from environment variables.

Uses pydantic-settings so values can come from a `.env` file in dev or from
HuggingFace Space Secrets in production. Keep this module import-light — it's
imported by nearly everything.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # --- Database ---
    # For local + HF Spaces we use SQLite. The aiosqlite driver only needs the
    # plain path; the "sqlite+aiosqlite://" prefix here is purely informational
    # so the value matches SQLAlchemy-style URLs if we ever migrate.
    DATABASE_URL: str = "sqlite+aiosqlite:///./docmind.db"

    # --- Auth (used from Step 2 onward) ---
    SECRET_KEY: str = "dev-only-insecure-change-me"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # --- LLM / Embeddings ---
    GEMINI_API_KEY: str = ""

    # --- Billing ---
    # Blank API key => mock billing mode (see routers/billing.py later).
    LEMONSQUEEZY_API_KEY: str = ""
    LEMONSQUEEZY_WEBHOOK_SECRET: str = ""
    LS_STORE_ID: str = ""
    LS_PRO_VARIANT_ID: str = ""

    # --- Misc ---
    FRONTEND_URL: str = "http://localhost:3000"
    CHROMA_PERSIST_PATH: str = "./chroma_db"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def sqlite_path(self) -> str:
        """Strip the SQLAlchemy-style prefix so aiosqlite gets a plain path."""
        url = self.DATABASE_URL
        for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
            if url.startswith(prefix):
                return url[len(prefix):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
