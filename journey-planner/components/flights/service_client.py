"""Flights from the Flight Service (domain-services/services/flight-service).

The provider translates the planner's search request into a request of the
Domain Service contract (domain-services/contract/openapi.yaml), calls the
service over HTTP and maps the answer back to the planner's journeys.

The planner still works with city names (docs/SEARCH_CONTRACT.md); the service
wants coordinates and finds the airports around them itself. The coordinates of
the city centres come from the place table of the sample flights.
"""

import datetime
import json
import logging
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from journey_planner.contract import (
    Coordinates,
    ContractValidationError,
    JourneySearchRequest,
    Passenger,
    SearchStatus,
)
from journey_planner.http_binding import SEARCH_PATH, result_from_http

from components.cities import place_listing, resolve_place
from components.cities.data import COORDINATES, PLACES
from components.flights.types import FlightsUnavailable

logger = logging.getLogger(__name__)

SERVICE_ID = "flight"
MAX_PASSENGERS = 9


class FlightServiceProvider:
    mode = "flight"
    name = "flight-service"

    def __init__(self, base_url: str, timeout_seconds: float = 12.0, opener=None):
        self._url = base_url.rstrip("/") + SEARCH_PATH
        self._timeout = timeout_seconds
        # `opener(url, body, timeout) -> (status or None, parsed body)`; tests pass a fake.
        self._open = opener or _post_json

    def places(self) -> list[dict]:
        # The service works for any coordinates; the planner offers the places
        # it can turn into coordinates.
        return place_listing()

    def search(self, request: dict) -> list[dict]:
        origin = resolve_place(request["origin"])
        destination = resolve_place(request["destination"])
        if origin is None or destination is None or origin == destination:
            return []
        try:
            body = self._request(origin, destination, request).to_dict()
        except ContractValidationError as error:
            raise FlightsUnavailable(f"Search request does not fit the contract: {error}") from error

        status, answer = self._open(self._url, body, self._timeout)
        result = result_from_http(SERVICE_ID, status, answer)
        if result.status in (SearchStatus.UNAVAILABLE, SearchStatus.INVALID_REQUEST):
            codes = ", ".join(sorted({error.code.value for error in result.errors})) or result.status.value
            raise FlightsUnavailable(f"Flight Service: {codes}")
        if result.status is SearchStatus.PARTIAL:
            logger.warning("Flight Service answered partially: %d error(s)", len(result.errors))
        return [_journey(journey, origin, destination) for journey in result.journeys]

    def _request(self, origin: str, destination: str, request: dict) -> JourneySearchRequest:
        zone = ZoneInfo(PLACES[origin][1])
        window = request["departure"]
        return JourneySearchRequest(
            origin_id=origin,
            destination_id=destination,
            origin_coordinates=Coordinates(*COORDINATES[origin]),
            destination_coordinates=Coordinates(*COORDINATES[destination]),
            departure_after=datetime.datetime.combine(window["earliest"], datetime.time(0, 0), zone),
            departure_before=datetime.datetime.combine(window["latest"], datetime.time(23, 59), zone),
            passengers=tuple(Passenger() for _ in range(min(request["travelers"], MAX_PASSENGERS))),
        )


def _journey(journey, origin: str, destination: str) -> dict:
    last = len(journey.legs) - 1
    legs = []
    for index, leg in enumerate(journey.legs):
        legs.append({
            "mode": leg.mode.value,
            # City names as in the rest of the planner; the airport is in the stop.
            "origin": PLACES[origin][0] if index == 0 else _stop_name(leg.origin),
            "destination": PLACES[destination][0] if index == last else _stop_name(leg.destination),
            "departure": leg.departure_at.isoformat(),
            "arrival": leg.arrival_at.isoformat(),
            "carrier": leg.operator,
            "number": leg.service_number,
            "origin_stop": _stop(leg.origin),
            "destination_stop": _stop(leg.destination),
        })
    offers = []
    for offer in journey.offers or ():
        if offer.price is None:
            continue
        offers.append({
            "id": offer.id,
            "provider": offer.provider_id,
            "price": {
                "amount": float(offer.price.amount),
                "currency": offer.price.currency,
                "basis": offer.price.basis.value,
            },
            "is_price_estimate": offer.is_price_estimate,
            "booking_url": offer.booking_url,
        })
    return {"id": journey.id, "legs": legs, "offers": offers}


def _stop_name(stop) -> str:
    return stop.name or stop.code or stop.location_id


def _stop(stop) -> dict:
    coordinates = stop.coordinates
    return {
        "name": stop.name,
        "code": stop.code,
        "coordinates": (
            {"latitude": coordinates.latitude, "longitude": coordinates.longitude} if coordinates else None
        ),
    }


def _post_json(url: str, body: dict, timeout: float) -> tuple[int | None, object]:
    """POST `body` as JSON. Returns (status, parsed body); status None = no answer."""
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _parse(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _parse(error.read())
    except (OSError, ValueError):
        return None, None


def _parse(raw: bytes) -> object:
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None


class FallbackFlightProvider:
    """Ask the Flight Service; if it cannot answer, use the sample flights.

    The sample flights keep `offers[].provider == "dummy"`, so a reader of the
    result can always tell which source answered.
    """

    mode = "flight"
    name = "flight-service"

    def __init__(self, primary, fallback):
        self._primary = primary
        self._fallback = fallback

    def places(self) -> list[dict]:
        return self._fallback.places()

    def search(self, request: dict) -> list[dict]:
        try:
            return self._primary.search(request)
        except FlightsUnavailable as error:
            logger.warning("Flight Service unavailable, using sample flights: %s", error)
            return self._fallback.search(request)
