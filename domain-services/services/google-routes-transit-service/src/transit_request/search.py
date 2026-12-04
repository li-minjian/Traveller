"""Transit search: request -> adapter (Google Routes) -> result (contract/openapi.yaml).

One call to one adapter with its own timeout. Status rules:
domain-services/contract/README.md §4 (``success``, ``no_results``, ``unavailable``).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

from adapters.base import ProviderError, TransitAdapter

from . import contract_json
from .request import RequestInvalid, SearchRequest, parse_request

logger = logging.getLogger(__name__)

ADAPTER_TIMEOUT_SECONDS = 8.0  # below the Journey Planner's 10 s


class TransitSearch:
    def __init__(self, adapter: TransitAdapter, *, timeout_seconds: float = ADAPTER_TIMEOUT_SECONDS):
        self.adapter = adapter
        self.timeout_seconds = timeout_seconds

    async def search(self, request: SearchRequest) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self.timeout_seconds):
                journeys = await self.adapter.search(request)
        except TimeoutError:
            code, message = "timeout", f"No answer within {self.timeout_seconds:g} seconds."
        except ProviderError as exc:
            code, message = exc.code, exc.message
        except Exception:
            logger.exception("Provider %s: unexpected error in adapter", self.adapter.provider_id)
            code, message = "internal_error", "The provider adapter failed unexpectedly."
        else:
            # Google answers from departure_after on; only the end of the window is checked.
            journeys = [j for j in journeys if _departure(j) <= request.latest_departure]
            journeys.sort(key=lambda j: (_departure(j), j["id"]))
            return contract_json.result(journeys, [])
        # Provider and code only: no key, no times, no coordinates.
        logger.warning("Provider %s: %s", self.adapter.provider_id, code)
        return contract_json.result([], [contract_json.error(code, message, provider_id=self.adapter.provider_id)])


def _departure(journey: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(journey["legs"][0]["departure_at"])


async def handle_search(body: bytes, search: TransitSearch) -> tuple[int, dict[str, Any]]:
    """HTTP body in, (status code, JSON body) out. Used by the FastAPI endpoint."""
    try:
        data = json.loads(body or b"null")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 400, contract_json.parse_error_body("Body is not valid JSON.")
    try:
        request = parse_request(data)
    except RequestInvalid as exc:
        return 400, contract_json.validation_error_body(exc.fields)
    return 200, await search.search(request)
