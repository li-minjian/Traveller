"""Places Service: sights, restaurants and accommodation around a point.

    POST /api/v1/place-searches/   SearchRequest -> result with places
    GET  /health

Start (from src/):  uvicorn main:create_app_from_env --factory --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from config import Settings
from places.sample import SampleSearch
from places.search import PlaceSearch, handle_search
from sources.osm import OsmSource
from sources.photon import PhotonSource
from sources.wikimedia import WikidataSource, WikipediaSource

SEARCH_PATH = "/api/v1/place-searches/"


def create_app(search) -> FastAPI:
    app = FastAPI(title="Places Service", version="1.0")

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "service_id": "places", "sources": list(search.source_ids)}

    @app.post(SEARCH_PATH)
    async def place_searches(request: Request) -> JSONResponse:
        status_code, payload = await handle_search(await request.body(), search)
        return JSONResponse(payload, status_code=status_code)

    return app


def create_app_from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if settings.source == "sample":
        return create_app(SampleSearch())
    agent = settings.user_agent
    return create_app(PlaceSearch(
        PhotonSource(agent), OsmSource(agent), WikidataSource(agent), WikipediaSource(agent),
        cache_seconds=settings.cache_seconds,
    ))
