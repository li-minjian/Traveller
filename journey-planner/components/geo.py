"""A point on the map and the distance between two points."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class Point:
    """A place as WGS 84 coordinates, optionally with a name and an IATA code."""

    latitude: float
    longitude: float
    label: str | None = None
    #: IATA code if the point is an airport.
    code: str | None = None

    def __post_init__(self):
        if not -90 <= self.latitude <= 90 or not -180 <= self.longitude <= 180:
            raise ValueError("latitude must lie in [-90, 90] and longitude in [-180, 180].")

    @classmethod
    def of(cls, value: "Point | Mapping[str, Any]") -> "Point":
        """A Point from a Point or from a dict with latitude, longitude and optionally label/name and code."""
        if isinstance(value, Point):
            return value
        return cls(
            latitude=float(value["latitude"]),
            longitude=float(value["longitude"]),
            label=value.get("label") or value.get("name"),
            code=value.get("code"),
        )

    def to_dict(self) -> dict:
        return {"latitude": self.latitude, "longitude": self.longitude, "label": self.label, "code": self.code}


def distance_km(origin: "Point | Mapping[str, Any]", destination: "Point | Mapping[str, Any]") -> float:
    """Great-circle distance in km."""
    first, second = Point.of(origin), Point.of(destination)
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (first.latitude, first.longitude, second.latitude, second.longitude)
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))
