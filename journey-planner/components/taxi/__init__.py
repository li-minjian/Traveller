"""Taxi: a ride between two points as an estimate from a fixed formula.

    from components.taxi import FormulaTaxi, TaxiQuery

    estimate = FormulaTaxi().estimate(TaxiQuery(home, airport, arrive_by=deadline))
    estimate.price        # {"amount": 51.0, "currency": "EUR", "basis": "trip_total"}
    estimate.is_estimate  # always True: no taxi service is asked

The formula is the one the planner has always used: road distance =
straight line × 1.3; price = 4.30 € + 2.40 €/km; time at 45 km/h plus 6
minutes for waiting, rounded up to 5 minutes and at least 5. Nothing is
booked and no operator confirms it: every result is marked as an estimate
(`is_estimate`, `is_price_estimate`, `method`).

HTTP: POST /components/taxi.
"""

from __future__ import annotations

import datetime
import math
from dataclasses import dataclass
from typing import Protocol

from components.geo import Point, distance_km
from components.routes import Route, make_route, straight_leg, time_window

ROAD_FACTOR = 1.3
BASE_EUR = 4.30
EUR_PER_KM = 2.40
SPEED_KMH = 45
WAIT_MINUTES = 6
METHOD = (
    "Schätzung: Straßenweg = Luftlinie × 1,3; Preis 4,30 € + 2,40 € je km; "
    "Fahrzeit bei 45 km/h plus 6 Minuten Wartezeit"
)
#: The source a taxi route names; the same as before the split.
SOURCE = "estimate"


@dataclass(frozen=True)
class TaxiQuery:
    origin: Point
    destination: Point
    arrive_by: datetime.datetime | None = None
    depart_after: datetime.datetime | None = None

    def __post_init__(self):
        if (self.arrive_by is None) == (self.depart_after is None):
            raise ValueError("Give exactly one of arrive_by and depart_after.")


@dataclass(frozen=True)
class TaxiEstimate:
    route: Route
    price: dict
    distance_km: float
    duration_minutes: int
    #: Always True: a formula, not a quote of a taxi service.
    is_estimate: bool = True
    method: str = METHOD

    def to_dict(self) -> dict:
        return {
            "route": self.route, "price": self.price, "distance_km": self.distance_km,
            "duration_minutes": self.duration_minutes, "is_estimate": self.is_estimate, "method": self.method,
        }


class TaxiEstimator(Protocol):
    name: str

    def estimate(self, query: TaxiQuery) -> TaxiEstimate: ...


class FormulaTaxi:
    name = SOURCE

    def estimate(self, query: TaxiQuery) -> TaxiEstimate:
        km = distance_km(query.origin, query.destination) * ROAD_FACTOR
        minutes = max(5, int(math.ceil((km / SPEED_KMH * 60 + WAIT_MINUTES) / 5) * 5))
        departure, arrival = time_window(query.arrive_by, query.depart_after, minutes)
        price = {"amount": float(round(BASE_EUR + EUR_PER_KM * km)), "currency": "EUR", "basis": "trip_total"}
        leg = straight_leg(
            query.origin, query.destination, mode="taxi", departure=departure, arrival=arrival,
            distance_km=km, price=price,
        )
        route = make_route([leg], mode="taxi", is_estimate=True, source=SOURCE)
        return TaxiEstimate(route=route, price=price, distance_km=round(km, 1), duration_minutes=route["duration_minutes"])


__all__ = ["FormulaTaxi", "METHOD", "TaxiEstimate", "TaxiEstimator", "TaxiQuery"]
