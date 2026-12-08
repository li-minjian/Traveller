"""Typed input and output of the address search."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

from components.errors import SourceUnavailable


class GeocodingUnavailable(SourceUnavailable):
    """The address search could not answer."""


@dataclass(frozen=True)
class GeocodeQuery:
    #: What the user wrote: an address, a district, a station, a building.
    text: str
    #: The city the place is expected in, e.g. the origin of the trip. Prefers results there.
    near: str | None = None

    def __post_init__(self):
        if not self.text or not self.text.strip():
            raise ValueError("text must not be empty.")


@dataclass(frozen=True)
class GeocodeResult:
    label: str
    latitude: float
    longitude: float
    #: Who found it: "photon" or "dummy".
    source: str

    def to_dict(self) -> dict:
        return asdict(self)


class Geocoder(Protocol):
    name: str

    def search(self, query: GeocodeQuery) -> list[GeocodeResult]:
        """Up to three matches, the best first; an empty list if nothing was found."""
        ...
