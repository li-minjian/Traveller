"""Flights: single flights of one direction from the Flight Service, with demo flights as stand-in.

    from components.flights import FlightQuery, flight_sources

    sources = flight_sources("auto", service_url="http://flight-service:8000", timeout_seconds=12)
    flights = sources[0].search(FlightQuery("Berlin", "Lissabon", earliest, latest, travelers=2).request())

Sources (all implement `FlightSource`):

* `FlightServiceProvider`: the Flight Service (domain-services/services/
  flight-service) over the Domain Service contract.
* `DummyFlightProvider`: demo data, invented flights between the 30 known
  cities. Every offer says `provider: "dummy"`.
* `FallbackFlightProvider`: the Flight Service, and the demo flights if it
  cannot answer.

`flight_sources(choice)` keeps the selection of FLIGHT_PROVIDER exactly:
"dummy" -> demo flights only; "flight-service" -> the service, no fallback;
"auto" -> the service with the demo flights as fallback.

Pairs of outbound and return flights, filtering by stops and budget and the
ranking are the route calculator's job (planner/service.py, POST /plan).
HTTP for one direction: POST /components/flights.
"""

from components.flights.demo import DummyFlightProvider
from components.flights.service_client import FallbackFlightProvider, FlightServiceProvider
from components.flights.types import FlightQuery, FlightSource, FlightsUnavailable

CHOICES = ("dummy", "flight-service", "auto")


def flight_sources(choice: str, *, service_url: str, timeout_seconds: float) -> list[FlightSource]:
    """The flight sources for a FLIGHT_PROVIDER value; ValueError for an unknown one."""
    if choice == "dummy":
        return [DummyFlightProvider()]
    if choice in ("flight-service", "auto"):
        service = FlightServiceProvider(service_url, timeout_seconds)
        if choice == "auto":
            return [FallbackFlightProvider(service, DummyFlightProvider())]
        return [service]
    raise ValueError(f"Unknown FLIGHT_PROVIDER {choice!r}; use 'dummy', 'flight-service' or 'auto'.")


def is_demo(journey: dict) -> bool:
    """Whether a flight (or a pair) comes from the demo data and not from a real source."""
    offers = list(journey.get("offers") or [])
    inbound = journey.get("inbound")
    if inbound:
        offers += list(inbound.get("offers") or [])
    return any(offer.get("provider") == DummyFlightProvider.name for offer in offers)


__all__ = [
    "CHOICES", "DummyFlightProvider", "FallbackFlightProvider", "FlightQuery", "FlightServiceProvider",
    "FlightSource", "FlightsUnavailable", "flight_sources", "is_demo",
]
