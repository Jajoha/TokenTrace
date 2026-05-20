from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    upstream_base_url: str
    upstream_api_key: str
    host: str
    port: int
    database_path: Path


def _resolve_db_path(raw: str) -> Path:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load_settings() -> Settings:
    return Settings(
        upstream_base_url=os.getenv("UPSTREAM_BASE_URL", "https://api.openai.com").rstrip("/"),
        upstream_api_key=os.getenv("UPSTREAM_API_KEY", ""),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "4000")),
        database_path=_resolve_db_path(os.getenv("DATABASE_PATH", "database/llminspect.db")),
    )


settings = load_settings()
