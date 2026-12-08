"""Traveller tools as an MCP server (Model Context Protocol, streamable HTTP).

    POST /mcp      the MCP endpoint: initialize, tools/list, tools/call
    GET  /health

The Main-Agent connects as an MCP client, reads the list of tools from here
and hands them to the LLM. The LLM decides when to call one; the backend runs
the call through this server. Any other MCP client can use the same tools.

Start (from src/):  python server.py
"""

from __future__ import annotations

import functools
import os
from typing import Annotated, Literal

import anyio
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
)

mcp = FastMCP(
    "traveller-tools",
    instructions=(
        "Tools of the Traveller travel planner: search for sights, restaurants and places to stay "
        "around a point, and find the coordinates of a named place (data from OpenStreetMap, "
        "Wikidata and Wikipedia; no ratings, prices or availability). From the Journey Planner: "
        "flights, local public transport, taxi estimates and a trip from door to door."
    ),
    host=os.environ.get("MCP_HOST", "0.0.0.0"),
    port=int(os.environ.get("MCP_PORT", "8000")),
    # One request, one answer: no session to keep, plain JSON back.
    stateless_http=True,
    json_response=True,
    # Reached only inside the Docker network, under its service name.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


#: The tools of the guided chat (backend/agent/conversation.py), and those of the
#: agentic mode (backend/agentic/), which uses all of them.
GUIDED_TOOLS = ["search_places", "find_location"]
PLANNER_TOOLS = ["search_flights", "transit_connections", "taxi_estimate", "plan_door_to_door"]


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "service_id": "traveller-tools", "tools": GUIDED_TOOLS + PLANNER_TOOLS})


async def _in_thread(function, *args, **kwargs):
    """Runs a blocking tool (HTTP to the domain services) in a worker thread.

    FastMCP calls a plain `def` tool directly in its event loop, so two calls
    at once would wait for each other; the agentic mode makes such calls.
    """
    return await anyio.to_thread.run_sync(functools.partial(function, *args, **kwargs))


@mcp.tool()
async def search_places(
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
    return await _in_thread(tools.search_places,
        SETTINGS, kind=kind, latitude=latitude, longitude=longitude, radius_km=radius_km,
        category=category, min_stars=min_stars, cuisine=cuisine, limit=limit, offset=offset,
        exclude_ids=exclude_ids,
    )


@mcp.tool()
async def find_location(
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
    return await _in_thread(tools.find_location, SETTINGS, query=query, near=near)


Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Moment = Annotated[
    str | None,
    Field(description="ISO 8601 with offset, e.g. 2027-05-20T07:40:00+02:00. Give exactly one of arrive_by and depart_after."),
]


@mcp.tool()
async def search_flights(
    origin: Annotated[str, Field(description="City of departure, e.g. \"Berlin\".")],
    destination: Annotated[str, Field(description="City of arrival, e.g. \"Lissabon\".")],
    departure_earliest: Annotated[str, Field(description="First possible day of the outbound flight, YYYY-MM-DD.")],
    departure_latest: Annotated[str | None, Field(description="Last possible day of the outbound flight; default: the first.")] = None,
    return_earliest: Annotated[str | None, Field(description="First possible day of the return flight; omit for one-way.")] = None,
    return_latest: Annotated[str | None, Field(description="Last possible day of the return flight; default: the first.")] = None,
    travelers: Annotated[int, Field(ge=1, le=9)] = 1,
    max_price_eur: Annotated[float | None, Field(description="Most the flights may cost, in EUR.")] = None,
    max_price_basis: Annotated[Literal["trip_total", "per_person"], Field(description="Whether max_price_eur is for all travellers or each.")] = "trip_total",
    max_stops: Annotated[int | None, Field(ge=0, description="Most changes per direction; 0 = direct only.")] = None,
) -> dict:
    """Flights between two cities: one-way, or outbound and return as pairs.

    The Journey Planner's route calculator combines, filters (budget, stops)
    and ranks them: at most five options, best first. Each option can be
    handed to `plan_door_to_door` unchanged.
    """
    return await _in_thread(tools.search_flights,
        SETTINGS, origin=origin, destination=destination, departure_earliest=departure_earliest,
        departure_latest=departure_latest, return_earliest=return_earliest, return_latest=return_latest,
        travelers=travelers, max_price_eur=max_price_eur, max_price_basis=max_price_basis, max_stops=max_stops,
    )


@mcp.tool()
async def transit_connections(
    origin_latitude: Latitude,
    origin_longitude: Longitude,
    destination_latitude: Latitude,
    destination_longitude: Longitude,
    origin_label: str | None = None,
    destination_label: str | None = None,
    arrive_by: Moment = None,
    depart_after: Moment = None,
) -> dict:
    """Local public transport between two points, from the timetable (Transitous).

    Only real connections: nothing found or no answer is said so, never
    estimated. Fares are not known.
    """
    return await _in_thread(tools.transit_connections,
        SETTINGS, origin_latitude=origin_latitude, origin_longitude=origin_longitude,
        destination_latitude=destination_latitude, destination_longitude=destination_longitude,
        origin_label=origin_label, destination_label=destination_label, arrive_by=arrive_by, depart_after=depart_after,
    )


@mcp.tool()
async def taxi_estimate(
    origin_latitude: Latitude,
    origin_longitude: Longitude,
    destination_latitude: Latitude,
    destination_longitude: Longitude,
    origin_label: str | None = None,
    destination_label: str | None = None,
    arrive_by: Moment = None,
    depart_after: Moment = None,
) -> dict:
    """A taxi ride between two points: time and price estimated from the distance, always marked as such."""
    return await _in_thread(tools.taxi_estimate,
        SETTINGS, origin_latitude=origin_latitude, origin_longitude=origin_longitude,
        destination_latitude=destination_latitude, destination_longitude=destination_longitude,
        origin_label=origin_label, destination_label=destination_label, arrive_by=arrive_by, depart_after=depart_after,
    )


@mcp.tool()
async def plan_door_to_door(
    journey: Annotated[dict, Field(description="One option of search_flights, unchanged.")],
    travelers: Annotated[int, Field(ge=1, le=9)] = 1,
    home: Annotated[dict | None, Field(description="{latitude, longitude, label} where the trip starts and ends.")] = None,
    stay: Annotated[dict | None, Field(description="{latitude, longitude, label} of the place to stay.")] = None,
    stay_price: Annotated[dict | None, Field(description="{amount, currency, basis: per_night|per_person_per_night|trip_total}, only if known.")] = None,
    budget: Annotated[dict | None, Field(description="{amount, currency, basis: trip_total|per_person}.")] = None,
    ways: Annotated[dict | None, Field(description="Mode per way (access, egress, return_access, return_egress): auto, transit, taxi or walk.")] = None,
) -> dict:
    """The route calculator: a flight option from door to door.

    Adds the ways to and from the airports (at the airport 120 min before
    departure, off it 30 min after landing), adds up the known costs, checks
    the budget and lists what is missing, estimated or demo data.
    """
    return await _in_thread(tools.plan_door_to_door,
        SETTINGS, journey=journey, travelers=travelers, home=home, stay=stay, stay_price=stay_price,
        budget=budget, ways=ways,
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
