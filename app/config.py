"""Settings (from the environment / .env) and the per-client business profile."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEFAULT_ADMIN_PASSWORD = "demo123"


@dataclass(frozen=True)
class Settings:
    business_dir: Path
    db_path: Path
    gemini_api_key: str | None
    gemini_model: str
    admin_password: str
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    chat_rate_per_min: int = 20

    @classmethod
    def from_env(cls) -> "Settings":
        origins = os.getenv("CORS_ORIGINS", "*")
        return cls(
            business_dir=Path(os.getenv("BUSINESS_DIR", ROOT / "business")),
            db_path=Path(os.getenv("DB_PATH", ROOT / "data" / "easyquery.db")),
            gemini_api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None,
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            admin_password=os.getenv("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD),
            cors_origins=[o.strip() for o in origins.split(",") if o.strip()],
            chat_rate_per_min=int(os.getenv("CHAT_RATE_PER_MIN", "20")),
        )


def load_business(business_dir: Path) -> dict:
    """Read business.json: the name, branding, contact details and widget text for one client."""
    with open(business_dir / "business.json", encoding="utf-8") as f:
        return json.load(f)
