"""Compatibility: the provider interface under its old name.

The interfaces of the route calculator are in planner/ports.py, the
implementations in components/. `ProviderError` is the common failure of all
components (components.errors.SourceUnavailable), so code that catches it
keeps working.
"""

from components.errors import SourceUnavailable as ProviderError
from components.flights.types import FlightSource as TransportProvider

__all__ = ["ProviderError", "TransportProvider"]
