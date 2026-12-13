"""Configuration from environment variables (in Docker e.g. via --env-file ../../../.env).

Only GOOGLE_MAPS_API_KEY is needed; an empty value counts as not set.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    google_maps_api_key: str

    def __repr__(self) -> str:  # never show the key
        return "Settings(google_maps_api_key=***)"

    @classmethod
    def from_env(cls) -> Settings:
        key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
        if not key:
            raise RuntimeError("GOOGLE_MAPS_API_KEY is not set.")
        return cls(google_maps_api_key=key)
