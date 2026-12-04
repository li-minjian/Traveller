"""Builds the JSON defined in domain-services/contract/openapi.yaml as plain dicts.

The contract has no shared code; these helpers only make sure every field of
openapi.yaml is always present (missing values are ``null``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

CONTRACT_VERSION = "1.1"
SERVICE_ID = "transit"

RETRYABLE = {
    "validation_error": False,
    "timeout": True,
    "rate_limited": True,
    "provider_unavailable": True,
    "authentication_failed": False,
    "invalid_provider_response": False,
    "internal_error": False,
}


def stop(location_id: str | None, *, name: str | None, latitude: float, longitude: float) -> dict[str, Any]:
    return {
        "location_id": location_id,
        "name": name,
        "code": None,
        "coordinates": {"latitude": latitude, "longitude": longitude},
    }


def leg(
    mode: str,
    origin: dict[str, Any],
    destination: dict[str, Any],
    departure_at: datetime,
    arrival_at: datetime,
    *,
    operator: str | None,
    service_number: str | None,
    geometry: list[list[float]],
) -> dict[str, Any]:
    return {
        "mode": mode,
        "origin": origin,
        "destination": destination,
        "departure_at": departure_at.isoformat(),
        "arrival_at": arrival_at.isoformat(),
        "operator": operator,
        "service_number": service_number,
        "is_on_demand": False,
        "geometry": geometry,
    }


def money(amount: Decimal, currency: str, basis: str) -> dict[str, Any]:
    value = amount.quantize(Decimal("0.01"))
    return {"amount": int(value) if value == value.to_integral_value() else float(value), "currency": currency, "basis": basis}


def offer(offer_id: str, provider_id: str, *, price: dict[str, Any]) -> dict[str, Any]:
    """A fare from the provider: an estimate, availability unknown, nothing to book."""
    return {
        "id": offer_id,
        "provider_id": provider_id,
        "price": price,
        "price_upper": None,
        "availability": "unknown",
        "is_price_estimate": True,
        "fare_name": None,
        "booking_url": None,
    }


def journey(journey_id: str, provider_id: str, legs: list[dict[str, Any]], offers: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {"id": journey_id, "provider_id": provider_id, "legs": legs, "offers": offers}


def error(code: str, message: str, *, provider_id: str | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "provider_id": provider_id, "field": None, "is_retryable": RETRYABLE[code]}


def result(journeys: list[dict[str, Any]], errors: list[dict[str, Any]]) -> dict[str, Any]:
    """Picks the status (domain-services/contract/README.md §4). One provider only:
    an error means ``unavailable``, ``partial`` cannot happen."""
    if errors:
        status, journeys = "unavailable", []
    else:
        status = "success" if journeys else "no_results"
    return {
        "contract_version": CONTRACT_VERSION,
        "service_id": SERVICE_ID,
        "status": status,
        "journeys": journeys,
        "errors": errors,
        "retrieved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def validation_error_body(fields: dict[str, list[str]]) -> dict[str, Any]:
    """HTTP 400 body (API conventions §4)."""
    return {"error": {"code": "validation_error", "message": "The input is invalid.", "fields": fields}}


def parse_error_body(message: str) -> dict[str, Any]:
    return {"error": {"code": "parse_error", "message": message}}
