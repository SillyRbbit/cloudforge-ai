"""Explicit local-only defaults; no external identity or lab services."""

import os
from pathlib import Path


def database_url() -> str:
    default_path = Path(__file__).resolve().parents[3] / ".data" / "cloudforge.sqlite3"
    return os.getenv("CLOUDFORGE_DATABASE_URL", f"sqlite:///{default_path}")


def beta_invites_enabled() -> bool:
    return os.getenv("CLOUDFORGE_BETA_INVITES", "").lower() == "true"


def allowed_origins() -> set[str]:
    return {
        origin.strip().rstrip("/")
        for origin in os.getenv(
            "CLOUDFORGE_ALLOWED_ORIGINS",
            "http://127.0.0.1:3000,http://localhost:3000",
        ).split(",")
        if origin.strip()
    }
