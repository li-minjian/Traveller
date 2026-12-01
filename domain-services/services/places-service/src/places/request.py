"""The search request of the Places Service, checked field by field.

    {"kind": "sights", "center": {"latitude": 38.71, "longitude": -9.14},
     "radius_km": 2, "limit": 8, "language": "de", "cuisine": null, "category": null}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KINDS = ("sights", "restaurants", "accommodation")
LANGUAGES = ("de", "en")
#: The kinds of accommodation a request can be limited to.
STAY_CATEGORIES = ("hotel", "hostel", "guest_house", "apartment")
DEFAULT_RADIUS_KM = {"sights": 3.0, "restaurants": 1.0, "accommodation": 1.5}
MAX_RADIUS_KM = 20.0
DEFAULT_LIMIT = 8
MAX_LIMIT = 20


class RequestInvalid(Exception):
    def __init__(self, fields: dict[str, str]):
        super().__init__("invalid request")
        self.fields = fields


@dataclass(frozen=True)
class SearchRequest:
    kind: str
    latitude: float
    longitude: float
    radius_km: float
    limit: int
    language: str
    #: Only for restaurants, e.g. "italian" or "fisch"; None for any.
    cuisine: str | None
    #: Only for accommodation: "hotel", "hostel", "guest_house" or "apartment"; None for any.
    category: str | None = None

    def cache_key(self) -> tuple:
        # About 100 m: two requests from the same block share an answer.
        return (self.kind, round(self.latitude, 3), round(self.longitude, 3), self.radius_km,
                self.limit, self.language, (self.cuisine or "").lower(), self.category)


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def parse_request(data: Any) -> SearchRequest:
    if not isinstance(data, dict):
        raise RequestInvalid({"body": "Must be a JSON object."})
    fields: dict[str, str] = {}

    kind = data.get("kind")
    if kind not in KINDS:
        fields["kind"] = "Must be 'sights', 'restaurants' or 'accommodation'."

    center = data.get("center")
    latitude = _number(center.get("latitude")) if isinstance(center, dict) else None
    longitude = _number(center.get("longitude")) if isinstance(center, dict) else None
    if latitude is None or longitude is None or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        fields["center"] = "Needs latitude (-90 to 90) and longitude (-180 to 180)."

    radius = data.get("radius_km")
    if radius is None:
        radius = DEFAULT_RADIUS_KM.get(kind, 1.0)
    elif _number(radius) is None or not 0 < radius <= MAX_RADIUS_KM:
        fields["radius_km"] = f"Must be a number above 0 and at most {MAX_RADIUS_KM:g}."

    limit = data.get("limit", DEFAULT_LIMIT)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_LIMIT:
        fields["limit"] = f"Must be a whole number from 1 to {MAX_LIMIT}."

    language = data.get("language") or "de"
    if language not in LANGUAGES:
        fields["language"] = "Must be 'de' or 'en'."

    cuisine = data.get("cuisine")
    if cuisine is not None and (not isinstance(cuisine, str) or len(cuisine) > 40):
        fields["cuisine"] = "Must be a short text or null."

    category = data.get("category")
    if category is not None and category not in STAY_CATEGORIES:
        fields["category"] = "Must be 'hotel', 'hostel', 'guest_house', 'apartment' or null."

    if fields:
        raise RequestInvalid(fields)
    return SearchRequest(
        kind=kind, latitude=latitude, longitude=longitude, radius_km=float(radius), limit=limit,
        language=language, cuisine=(cuisine or "").strip() or None,
        category=category if kind == "accommodation" else None,
    )
