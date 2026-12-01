"""Configuration from environment variables. Nothing is required: no source needs a key.

    PLACES_SOURCE         "live" (default) or "sample" (invented places, no network)
    PLACES_USER_AGENT     how the service names itself to the sources
    PLACES_CACHE_SECONDS  how long an answer is kept in memory (default 6 hours)
"""

from __future__ import annotations

import os
from dataclasses import dataclass

SOURCES = ("live", "sample")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


@dataclass(frozen=True)
class Settings:
    source: str
    user_agent: str
    cache_seconds: float

    @classmethod
    def from_env(cls) -> Settings:
        source = _env("PLACES_SOURCE", "live").lower()
        if source not in SOURCES:
            raise RuntimeError(f"PLACES_SOURCE has an invalid value: {source!r}; use 'live' or 'sample'.")
        raw = _env("PLACES_CACHE_SECONDS", "21600")
        try:
            cache_seconds = float(raw)
        except ValueError as exc:
            raise RuntimeError(f"PLACES_CACHE_SECONDS has an invalid value: {raw!r}.") from exc
        return cls(
            source=source,
            user_agent=_env("PLACES_USER_AGENT", "traveller-prototype/0.1"),
            cache_seconds=cache_seconds,
        )
