"""Typed input of the flight search and the failure of a flight source."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Protocol

from components.errors import SourceUnavailable


class FlightsUnavailable(SourceUnavailable):
    """The flight source could not answer."""


@dataclass(frozen=True)
class FlightQuery:
    """Flights of one direction: from a city to a city, leaving inside a window of days."""

    origin: str
    destination: str
    earliest: datetime.date
    latest: datetime.date
    travelers: int = 1

    def __post_init__(self):
        if self.latest < self.earliest:
            raise ValueError("latest must not be before earliest.")
        if not 1 <= self.travelers <= 9:
            raise ValueError("travelers must be from 1 to 9.")

    def request(self) -> dict:
        """The search request of docs/SEARCH_CONTRACT.md for one direction, as the sources read it."""
        return {
            "origin": self.origin,
            "destination": self.destination,
            "departure": {"earliest": self.earliest, "latest": self.latest},
            "return": None,
            "travelers": self.travelers,
            "max_price": None,
            "max_stops": None,
            "modes": ["flight"],
        }


class FlightSource(Protocol):
    """What the route calculator asks for flights (planner/ports.py names the same interface).

    `search` gets the validated search request of docs/SEARCH_CONTRACT.md and
    returns single flights of that direction with `id`, `legs` and `offers`,
    an empty list for "nothing found", and raises FlightsUnavailable if the
    source cannot answer. Filtering and ranking are the route calculator's job.
    """

    mode: str
    name: str

    def search(self, request: dict) -> list[dict]: ...

    def places(self) -> list[dict]: ...
