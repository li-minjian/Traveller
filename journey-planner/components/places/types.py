"""Typed input and output of the search for places (the Places Service interface)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from components.errors import SourceUnavailable
from components.geo import Point

KINDS = ("sights", "restaurants", "accommodation")
CATEGORIES = ("hotel", "hostel", "guest_house", "apartment")


class PlacesUnavailable(SourceUnavailable):
    """The Places Service (or its sources) could not answer."""


@dataclass(frozen=True)
class PlaceQuery:
    """POST /api/v1/place-searches/ of the Places Service, as typed values."""

    kind: str
    center: Point
    limit: int = 6
    radius_km: float | None = None
    #: Restaurants only, one English word such as "italian".
    cuisine: str | None = None
    #: Accommodation only: one kind of it.
    category: str | None = None
    #: Accommodation only: at least this many stars; places without stars drop out.
    min_stars: float | None = None
    #: How many matches to skip, to continue the same search.
    offset: int = 0
    #: Places that must not come back.
    exclude_ids: tuple[str, ...] = ()
    language: str = "de"

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}.")
        if self.category is not None and self.category not in CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(CATEGORIES)}.")

    def body(self) -> dict:
        """The request body of the Places Service."""
        body = {
            "kind": self.kind,
            "center": {"latitude": self.center.latitude, "longitude": self.center.longitude},
            "limit": self.limit, "language": self.language, "cuisine": self.cuisine or None,
        }
        if self.radius_km is not None:
            body["radius_km"] = self.radius_km
        if self.category:
            body["category"] = self.category
        if self.min_stars is not None:
            body["min_stars"] = self.min_stars
        if self.offset:
            body["offset"] = self.offset
        if self.exclude_ids:
            body["exclude_ids"] = list(self.exclude_ids)
        return body


@dataclass(frozen=True)
class PlaceResults:
    """Places as the Places Service delivers them (dicts with `id`, `kind`, `name`, `coordinates` …).

    There are no ratings, no room prices and no free rooms: no source has them.
    """

    places: list[dict] = field(default_factory=list)
    total: int = 0
    offset: int = 0
    has_more: bool = False
    radius_km: float | None = None
    #: "places-service" or "dummy" (demo data).
    source: str = ""

    def to_dict(self) -> dict:
        return {
            "places": self.places, "total": self.total, "offset": self.offset, "has_more": self.has_more,
            "radius_km": self.radius_km, "source": self.source,
        }


class PlaceFinder(Protocol):
    name: str

    def find(self, query: PlaceQuery) -> PlaceResults: ...
