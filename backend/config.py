"""Runtime configuration from environment variables.

All values are test-environment defaults. Nothing here is a secret: the default demo password is
documented in the README and is refused whenever the app is reachable from the network.
"""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEMO_PASSWORD = "Helyi-demo-2026!"
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}


def _is_loopback(host: str) -> bool:
    host = (host or "").strip().strip("[]")
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def database_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    path = Path(os.environ.get("BEOSZTAS_DB", str(ROOT / "data" / "demo.sqlite3")))
    return f"sqlite:///{path}"


@dataclass(frozen=True)
class Settings:
    demo_password: str
    bind_addr: str
    cookie_secure: bool
    session_hours: int
    timezone: str

    @property
    def exposed(self) -> bool:
        """True when the app is published beyond the local machine (BIND_ADDR is not a loopback address)."""
        return not _is_loopback(self.bind_addr)

    @property
    def using_default_password(self) -> bool:
        return self.demo_password == DEFAULT_DEMO_PASSWORD


def load_settings() -> Settings:
    return Settings(
        demo_password=os.environ.get("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD,
        bind_addr=os.environ.get("BIND_ADDR", "127.0.0.1"),
        cookie_secure=os.environ.get("COOKIE_SECURE") == "1",
        session_hours=int(os.environ.get("SESSION_HOURS", "8")),
        timezone=os.environ.get("APP_TIMEZONE", "Europe/Budapest"),
    )


class InsecureConfiguration(RuntimeError):
    pass


def check_exposure(settings: Settings) -> None:
    """Refuse network-reachable runs with the publicly known demo password."""
    if not settings.exposed:
        return
    if settings.using_default_password or len(settings.demo_password) < 12:
        raise InsecureConfiguration(
            "A BIND_ADDR nem localhost, ezért kötelező egyedi, legalább 12 karakteres DEMO_PASSWORD megadása. "
            "(Network binding requires a custom DEMO_PASSWORD of at least 12 characters.)"
        )


settings = load_settings()
