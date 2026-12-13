"""Google Routes API (``computeRoutes``, travelMode TRANSIT) as provider.

    POST https://routes.googleapis.com/directions/v2:computeRoutes
    header X-Goog-Api-Key: <GOOGLE_MAPS_API_KEY>
    header X-Goog-FieldMask: <FIELD_MASK>

* One call per search, up to 3 routes (``computeAlternativeRoutes``), each with
  its line. There is no second call for a chosen route, so the line is asked
  for in high quality right away.
* The field mask decides the price: only fields that go into the contract.
* An answer without ``routes`` (``{}``) means: no connection.
"""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from adapters.base import (
    InvalidProviderResponse,
    ProviderAuthenticationFailed,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
)
from transit_request.request import Point, SearchRequest

from .convert import PROVIDER_ID, parse_routes

API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = ",".join(
    [
        "routes.legs.steps.travelMode",
        "routes.legs.steps.staticDuration",
        "routes.legs.steps.polyline",
        "routes.legs.steps.transitDetails",
        "routes.travelAdvisory.transitFare",
    ]
)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


#: (url, json_body, headers, timeout_seconds) -> HttpResponse; replaced in tests.
Transport = Callable[[str, bytes, Mapping[str, str], float], Awaitable[HttpResponse]]


async def urllib_transport(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    return await asyncio.to_thread(_post, url, body, headers, timeout)


def _post(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    request = Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URL
            return HttpResponse(response.status, response.read(), dict(response.headers))
    except HTTPError as exc:
        return HttpResponse(exc.code, exc.read() or b"", dict(exc.headers or {}))
    except (TimeoutError, socket.timeout) as exc:
        raise ProviderTimeout("Google Routes did not answer in time.") from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError | socket.timeout):
            raise ProviderTimeout("Google Routes did not answer in time.") from exc
        raise ProviderUnavailable("Google Routes is not reachable.") from exc


class GoogleRoutesAdapter:
    provider_id = PROVIDER_ID

    def __init__(self, api_key: str, *, transport: Transport | None = None, timeout_seconds: float = 6.0):
        if not api_key:
            raise ValueError("Google Routes needs an API key (GOOGLE_MAPS_API_KEY).")
        self._api_key = api_key
        self._transport = transport or urllib_transport
        self._timeout = timeout_seconds

    def __repr__(self) -> str:  # never show the key
        return "GoogleRoutesAdapter()"

    async def search(self, request: SearchRequest) -> list[dict[str, Any]]:
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self._api_key,
            "X-Goog-FieldMask": FIELD_MASK,
        }
        body = json.dumps(request_body(request)).encode()
        response = await self._transport(API_URL, body, headers, self._timeout)
        data = _check(response)
        try:
            return parse_routes(data, request)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, ArithmeticError) as exc:
            raise InvalidProviderResponse(f"Malformed Google Routes answer: {type(exc).__name__}.") from exc


def request_body(request: SearchRequest, now: datetime | None = None) -> dict[str, Any]:
    # Google rejects departure times in the past; then search from now on.
    departure = max(request.departure_after, now or datetime.now(UTC))
    return {
        "origin": _waypoint(request.origin),
        "destination": _waypoint(request.destination),
        "travelMode": "TRANSIT",
        "departureTime": departure.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "computeAlternativeRoutes": True,
        "polylineQuality": "HIGH_QUALITY",
        "languageCode": "de",
        "units": "METRIC",
    }


def _waypoint(point: Point) -> dict[str, Any]:
    return {"location": {"latLng": {"latitude": point.latitude, "longitude": point.longitude}}}


def _check(response: HttpResponse) -> Any:
    status = response.status
    message = _error_message(response.body)
    if status in (401, 403) or (status == 400 and "api key" in message.lower()):
        raise ProviderAuthenticationFailed("Google Routes rejected the API key.")
    if status == 429:
        raise ProviderRateLimited("Google Routes rate limit reached.")
    if status >= 500:
        raise ProviderUnavailable(f"Google Routes answered HTTP {status}.")
    if status != 200:
        raise InvalidProviderResponse(f"Google Routes answered HTTP {status}.")
    try:
        return json.loads(response.body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidProviderResponse("Google Routes answered with invalid JSON.") from exc


def _error_message(body: bytes) -> str:
    try:
        return str(json.loads(body)["error"]["message"])
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
        return ""
