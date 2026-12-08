"""Compatibility: the airports of the known cities now live in components/cities/airports.py."""

from components.cities.airports import AIRPORTS, TERMINALS, airport_stop

__all__ = ["AIRPORTS", "TERMINALS", "airport_stop"]
