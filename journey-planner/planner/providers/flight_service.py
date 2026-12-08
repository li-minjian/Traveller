"""Compatibility: the Flight Service client now lives in components/flights/service_client.py."""

from components.flights.service_client import FallbackFlightProvider, FlightServiceProvider

__all__ = ["FallbackFlightProvider", "FlightServiceProvider"]
