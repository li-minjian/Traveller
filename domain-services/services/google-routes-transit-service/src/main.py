"""Google Routes Transit Service: HTTP endpoint defined in domain-services/contract/openapi.yaml.

    POST /api/v1/journey-searches/   JourneySearchRequest -> JourneySearchResult
    GET  /health

Start (from src/):  uvicorn main:create_app_from_env --factory --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from adapters.google_routes import GoogleRoutesAdapter
from config import Settings
from transit_request.contract_json import SERVICE_ID
from transit_request.search import TransitSearch, handle_search

SEARCH_PATH = "/api/v1/journey-searches/"

# The body is read and checked by hand (handle_search); this only shows a body field
# with an example on /docs. The full schema is JourneySearchRequest in contract/openapi.yaml.
_DOCS_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {"type": "object"},
                "example": {
                    "origin_id": "berlin",
                    "destination_id": "berlin",
                    "origin_coordinates": {"latitude": 52.5251, "longitude": 13.3694},
                    "destination_coordinates": {"latitude": 52.5117, "longitude": 13.3897},
                    "departure_after": "2026-12-15T08:00:00+01:00",
                },
            }
        },
    }
}


def create_app(search: TransitSearch) -> FastAPI:
    app = FastAPI(title="Google Routes Transit Service", version="1.1")

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "service_id": SERVICE_ID, "providers": [search.adapter.provider_id]}

    @app.post(SEARCH_PATH, openapi_extra=_DOCS_BODY)
    async def journey_searches(request: Request) -> JSONResponse:
        status_code, payload = await handle_search(await request.body(), search)
        return JSONResponse(payload, status_code=status_code)

    return app


def create_app_from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()  # fails at start-up without key
    return create_app(TransitSearch(GoogleRoutesAdapter(settings.google_maps_api_key)))
