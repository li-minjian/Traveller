"""Compatibility: the demo flights now live in components/flights/demo.py, the cities in components/cities."""

from components.cities import resolve_place
from components.cities.data import COORDINATES, COUNTRIES, PLACES
from components.flights.demo import HUBS, ROUTES, DummyFlightProvider

__all__ = ["COORDINATES", "COUNTRIES", "HUBS", "PLACES", "ROUTES", "DummyFlightProvider", "resolve_place"]
