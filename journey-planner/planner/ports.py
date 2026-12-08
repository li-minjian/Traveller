"""The interfaces the route calculator works with.

The route calculator (planner/service.py for flights, planner/local_ways.py
for the ways on the ground, planner/trip.py for a whole trip) combines,
checks, filters and ranks. It does not talk to a data source itself: it gets
the components below through these interfaces. Which implementation answers
is configuration (planner/providers/__init__.py).

    flights   FlightSource     components/flights    (Flight Service, demo flights)
    transit   TransitSource    components/transit    (Transitous)
    taxi      TaxiEstimator    components/taxi       (formula, always an estimate)

Geocoding and places are not used by the route calculator; they are their
own components (components/geocoding, components/places).
"""

from components.errors import SourceUnavailable
from components.flights.types import FlightSource
from components.taxi import TaxiEstimate, TaxiEstimator, TaxiQuery
from components.transit.types import TransitAnswer, TransitQuery, TransitSource, TransitUnavailable

__all__ = [
    "FlightSource", "SourceUnavailable", "TaxiEstimate", "TaxiEstimator", "TaxiQuery", "TransitAnswer",
    "TransitQuery", "TransitSource", "TransitUnavailable",
]
