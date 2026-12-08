"""Typed input and output of the public-transport search."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Protocol

from components.errors import SourceUnavailable
from components.geo import Point
from components.routes import Route


class TransitUnavailable(SourceUnavailable):
    """The timetable source could not answer."""


@dataclass(frozen=True)
class TransitQuery:
    """Connections between two points, tied to exactly one time.

    `arrive_by`: be there at the latest then (the way to an airport).
    `depart_after`: leave at the earliest then (the way from an airport).
    """

    origin: Point
    destination: Point
    arrive_by: datetime.datetime | None = None
    depart_after: datetime.datetime | None = None
    #: False: only the walk is wanted, the connections are not read.
    include_connections: bool = True

    def __post_init__(self):
        if (self.arrive_by is None) == (self.depart_after is None):
            raise ValueError("Give exactly one of arrive_by and depart_after.")

    @property
    def moment(self) -> datetime.datetime:
        return self.arrive_by or self.depart_after


@dataclass(frozen=True)
class TransitAnswer:
    """What the timetable knows. Nothing here is estimated.

    `connections`: local public transport that keeps the time, in the order of
    the source (ranking is the route calculator's job). `walk`: the walk the
    source knows, if any.
    """

    connections: tuple[Route, ...] = field(default_factory=tuple)
    walk: Route | None = None
    source: str = ""


class TransitSource(Protocol):
    name: str

    def search(self, query: TransitQuery) -> TransitAnswer:
        """Raises TransitUnavailable if the source cannot answer; an empty answer means nothing was found."""
        ...
