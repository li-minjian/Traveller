"""Traveller tools as an MCP server (Model Context Protocol, streamable HTTP).

    POST /mcp      the MCP endpoint: initialize, tools/list, tools/call
    GET  /health

The Main-Agent connects as an MCP client, reads the list of tools from here
and hands them to the LLM. The LLM decides when to call one; the backend runs
the call through this server. Any other MCP client can use the same tools.

Start (from src/):  python server.py
"""

from __future__ import annotations

import os
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

import tools

SETTINGS = tools.Settings(
    places_url=os.environ.get("PLACES_SERVICE_URL", "http://places-service:8000"),
    planner_url=os.environ.get("JOURNEY_PLANNER_URL", "http://journey-planner:8001"),
    timeout_seconds=float(os.environ.get("TOOLS_TIMEOUT_SECONDS", "15")),
    use_cloud_run_iam=os.environ.get("TOOLS_USE_CLOUD_RUN_IAM") == "true",
)
allowed_host = os.environ.get("MCP_ALLOWED_HOST", "")

mcp = FastMCP(
    "traveller-tools",
    instructions=(
        "Tools of the Traveller travel planner: search for sights, restaurants and places to stay "
        "around a point, and find the coordinates of a named place. All data comes from "
        "OpenStreetMap, Wikidata and Wikipedia; there are no ratings, prices or availability."
    ),
    host=os.environ.get("MCP_HOST", "0.0.0.0"),
    port=int(os.environ.get("MCP_PORT", "8000")),
    # One request, one answer: no session to keep, plain JSON back.
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=bool(allowed_host),
        allowed_hosts=[allowed_host] if allowed_host else [],
    ),
)


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "service_id": "traveller-tools", "tools": ["search_places", "find_location"]})


@mcp.tool()
def search_places(
    kind: Annotated[
        Literal["sights", "restaurants", "accommodation"],
        Field(description="What to look for."),
    ],
    latitude: Annotated[float, Field(description="Latitude of the point to search around.")],
    longitude: Annotated[float, Field(description="Longitude of the point to search around.")],
    radius_km: Annotated[
        float | None,
        Field(description="How far around the point, in km (0.1 to 20). Default: 3 for sights, 1 for restaurants, 1.5 for accommodation."),
    ] = None,
    category: Annotated[
        Literal["hotel", "hostel", "guest_house", "apartment"] | None,
        Field(description="Accommodation only: one kind of it. Omit for all kinds."),
    ] = None,
    min_stars: Annotated[
        float | None,
        Field(description="Accommodation only: at least this many stars (1 to 5). Places without stars on record drop out."),
    ] = None,
    cuisine: Annotated[
        str | None,
        Field(description="Restaurants only: kind of food as one English word, e.g. italian, seafood, sushi."),
    ] = None,
    limit: Annotated[int, Field(description="How many places to return, 1 to 10.")] = 6,
    offset: Annotated[
        int,
        Field(description="How many matches to skip. Use the number of places already shown to get the next ones of the same search."),
    ] = 0,
    exclude_ids: Annotated[
        list[str] | None,
        Field(description="IDs of places that must not come back."),
    ] = None,
) -> dict:
    """Sights, restaurants or places to stay around a point.

    Sights come ordered by how well known they are, restaurants and
    accommodation by distance. The answer says how many places match in all
    (`total`) and whether there are more (`has_more`). There are no ratings,
    no prices and no free rooms in this data.
    """
    return tools.search_places(
        SETTINGS, kind=kind, latitude=latitude, longitude=longitude, radius_km=radius_km,
        category=category, min_stars=min_stars, cuisine=cuisine, limit=limit, offset=offset,
        exclude_ids=exclude_ids,
    )


@mcp.tool()
def find_location(
    query: Annotated[str, Field(description="Name or address of the place, e.g. \"Alfama\" or \"Flughafen München\".")],
    near: Annotated[
        str | None,
        Field(description="City the place is expected in, e.g. the destination of the trip."),
    ] = None,
) -> dict:
    """The coordinates of a named place: a district, a station, an address, a building.

    Use it before `search_places` when the user names a place whose
    coordinates are not known yet. Up to three matches, the best first.
    """
    return tools.find_location(SETTINGS, query=query, near=near)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
