"""The shape of a way on the ground, shared by transit, taxi and the estimates of the route calculator.

A route is `{"mode", "legs": [...], "departure", "arrival", "duration_minutes",
"transfers", "walk_minutes", "is_estimate", "source"}`; times are local ISO
strings with offset. It is the format of POST /local-route
(docs/DOOR_TO_DOOR.md) and of the itinerary in the backend.
"""

from __future__ import annotations

import datetime
from typing import Any, TypedDict

from components.geo import Point


class Stop(TypedDict):
    name: str | None
    latitude: float
    longitude: float


class Leg(TypedDict):
    mode: str  # "walk", "transit", "taxi", "car"
    vehicle: str | None  # for public transport: "subway", "bus", "regional_rail" …
    origin: Stop
    destination: Stop
    departure: str
    arrival: str
    line: str | None
    operator: str | None
    distance_km: float | None
    price: dict | None
    is_price_estimate: bool
    geometry: list[list[float]]


class Route(TypedDict):
    mode: str
    transfers: int
    walk_minutes: int
    legs: list[Leg]
    departure: str
    arrival: str
    duration_minutes: int
    #: True if the times come from a formula, not from a timetable.
    is_estimate: bool
    #: Who delivered the route: "transitous", "estimate" …
    source: str


def stop(place: Point) -> Stop:
    return {"name": place.label, "latitude": place.latitude, "longitude": place.longitude}


def minutes_between(start: str, end: str) -> int:
    delta = datetime.datetime.fromisoformat(end) - datetime.datetime.fromisoformat(start)
    return round(delta.total_seconds() / 60)


def make_route(legs: list[Leg], *, mode: str, is_estimate: bool, source: str) -> Route:
    start = datetime.datetime.fromisoformat(legs[0]["departure"])
    end = datetime.datetime.fromisoformat(legs[-1]["arrival"])
    rides = [leg for leg in legs if leg["mode"] != "walk"]
    return {
        "mode": mode,
        "transfers": max(0, len(rides) - 1),
        "walk_minutes": sum(
            minutes_between(leg["departure"], leg["arrival"]) for leg in legs if leg["mode"] == "walk"
        ),
        "legs": legs,
        "departure": legs[0]["departure"],
        "arrival": legs[-1]["arrival"],
        "duration_minutes": round((end - start).total_seconds() / 60),
        "is_estimate": is_estimate,
        "source": source,
    }


def straight_leg(
    origin: Point, destination: Point, *, mode: str, departure: datetime.datetime,
    arrival: datetime.datetime, distance_km: float, price: dict | None = None,
) -> Leg:
    """One leg along a straight line, for a way computed from the distance."""
    return {
        "mode": mode,
        "vehicle": None,
        "origin": stop(origin),
        "destination": stop(destination),
        "departure": departure.isoformat(),
        "arrival": arrival.isoformat(),
        "line": None,
        "operator": None,
        "distance_km": round(distance_km, 1),
        "price": price,
        "is_price_estimate": price is not None,
        "geometry": [
            [origin.latitude, origin.longitude],
            [destination.latitude, destination.longitude],
        ],
    }


def time_window(arrive_by: datetime.datetime | None, depart_after: datetime.datetime | None, minutes: int):
    """(departure, arrival) of a way that takes `minutes`, tied to exactly one of the two times."""
    if arrive_by is not None:
        return arrive_by - datetime.timedelta(minutes=minutes), arrive_by
    return depart_after, depart_after + datetime.timedelta(minutes=minutes)


__all__ = ["Leg", "Route", "Stop", "make_route", "minutes_between", "stop", "straight_leg", "time_window"]
