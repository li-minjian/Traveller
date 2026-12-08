"""What the tools do, without anything of MCP in it.

Two tools for the Main-Agent:

* `search_places`: sights, restaurants or accommodation around a point, from
  the Places Service. The search can be continued (`offset`, `exclude_ids`)
  and narrowed (`radius_km`, `category`, `min_stars`, `cuisine`).
* `find_location`: the coordinates of a named place, from the address search
  of the Journey Planner.

Both answer with plain dicts and never raise: a source that does not answer
is a result with `status: "unavailable"`, so the model can say so.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

KINDS = ("sights", "restaurants", "accommodation")
CATEGORIES = ("hotel", "hostel", "guest_house", "apartment")
#: What a place carries towards the model and the chat; nothing else leaves the service.
PLACE_FIELDS = (
    "id", "kind", "name", "category", "coordinates", "distance_m", "address", "description",
    "image_url", "wikipedia_url", "website", "phone", "opening_hours", "fee", "charge",
    "cuisine", "popularity", "stars", "sources",
)


@dataclass(frozen=True)
class Settings:
    places_url: str = "http://places-service:8000"
    planner_url: str = "http://journey-planner:8001"
    timeout_seconds: float = 15.0


def post_json(url: str, body: dict, timeout: float) -> tuple[int | None, object]:
    """POST JSON; (status code or None, parsed body or None). Tests pass a fake instead."""
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read().decode("utf-8"))
        except ValueError:
            return error.code, None
    except (OSError, ValueError):
        return None, None


def _invalid(message: str) -> dict:
    return {"status": "invalid", "message": message, "places": [], "total": 0, "has_more": False}


def search_places(
    settings: Settings,
    *,
    kind: str,
    latitude: float,
    longitude: float,
    radius_km: float | None = None,
    category: str | None = None,
    min_stars: float | None = None,
    cuisine: str | None = None,
    limit: int = 6,
    offset: int = 0,
    exclude_ids: list[str] | None = None,
    language: str = "de",
    post=post_json,
) -> dict:
    if kind not in KINDS:
        return _invalid("kind must be sights, restaurants or accommodation.")
    if category is not None and category not in CATEGORIES:
        return _invalid("category must be hotel, hostel, guest_house or apartment.")
    body: dict = {
        "kind": kind,
        "center": {"latitude": latitude, "longitude": longitude},
        "limit": max(1, min(int(limit), 10)),
        "offset": max(0, int(offset)),
        "language": language if language in ("de", "en") else "de",
    }
    if radius_km is not None:
        body["radius_km"] = max(0.1, min(float(radius_km), 20.0))
    if kind == "accommodation":
        if category:
            body["category"] = category
        if min_stars is not None:
            body["min_stars"] = max(1.0, min(float(min_stars), 5.0))
    if kind == "restaurants" and cuisine:
        body["cuisine"] = str(cuisine)[:40]
    if exclude_ids:
        body["exclude_ids"] = [str(item)[:60] for item in exclude_ids][:100]

    status, answer = post(settings.places_url.rstrip("/") + "/api/v1/place-searches/", body, settings.timeout_seconds)
    if status == 400:
        return _invalid("The Places Service rejected the search: " + json.dumps(_fields(answer), ensure_ascii=False))
    if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("places"), list):
        return {"status": "unavailable", "message": "The search for places cannot be reached right now.",
                "places": [], "total": 0, "has_more": False}
    if answer.get("status") == "unavailable":
        return {"status": "unavailable", "message": "The map data cannot be reached right now.",
                "places": [], "total": 0, "has_more": False}
    places = [
        {name: place.get(name) for name in PLACE_FIELDS}
        for place in answer["places"] if isinstance(place, dict) and place.get("name")
    ]
    return {
        "status": "ok" if places else "no_results",
        "places": places,
        "total": answer.get("total", len(places)),
        "offset": answer.get("offset", body["offset"]),
        "has_more": bool(answer.get("has_more")),
        # How far around the point was searched, to show the area on the map.
        "radius_km": answer.get("radius_km") or body.get("radius_km"),
        # What was asked, in the arguments of this tool: repeat it with another `offset` for other places.
        "query": {
            "kind": kind, "latitude": latitude, "longitude": longitude,
            **{name: body[name] for name in ("radius_km", "category", "min_stars", "cuisine") if name in body},
        },
        "notes": _notes(kind),
    }


def _fields(answer) -> dict:
    try:
        return answer["errors"][0]["fields"]
    except (KeyError, IndexError, TypeError):
        return {}


def _notes(kind: str) -> str:
    if kind == "accommodation":
        return ("Ordered by distance. The data has no room prices, no free rooms and no ratings; "
                "stars are only known for some places.")
    if kind == "restaurants":
        return "Ordered by distance. The data has no ratings and no prices."
    return "Ordered by how well known a sight is (number of Wikipedia languages). The data has no ratings."


def find_location(settings: Settings, *, query: str, near: str | None = None, post=post_json) -> dict:
    query = (query or "").strip()
    if not query:
        return {"status": "invalid", "message": "query must not be empty.", "results": []}
    status, answer = post(
        settings.planner_url.rstrip("/") + "/geocode", {"query": query[:200], "near": (near or None)},
        settings.timeout_seconds,
    )
    if status != 200 or not isinstance(answer, dict) or answer.get("status") == "error":
        return {"status": "unavailable", "message": "The address search cannot be reached right now.", "results": []}
    found = [
        item for item in (answer.get("results") or [])
        if isinstance(item, dict) and "latitude" in item and "longitude" in item
    ][:3]
    results = [
        {"label": item.get("label") or query, "latitude": item["latitude"], "longitude": item["longitude"]}
        for item in found
    ]
    reply = {"status": "ok" if results else "no_results", "results": results}
    if any(item.get("source") == "dummy" for item in found):
        # The planner's stand-in (GEOCODER=dummy) guesses a point near the city centre.
        reply["demo_data"] = True
        reply["notes"] = "Stand-in address search: the coordinates are only near the named city, not the real address."
    return reply


# --- The components and the route calculator of the Journey Planner (#188) ---------------------
#
# These four tools answer from the Journey Planner (docs/PLANNER_COMPONENTS.md). They pass the
# planner's data on unchanged, so a client can hand a flight option to `plan_door_to_door` as it
# came. Every price and time in the answers comes from a source or is marked `is_estimate`.


def _planner(settings: Settings, path: str, body: dict, post, what: str) -> tuple[dict | None, dict | None]:
    """(answer, None), or (None, the tool's answer) when the planner rejected or missed the call."""
    status, answer = post(settings.planner_url.rstrip("/") + path, body, settings.timeout_seconds)
    if status == 400:
        error = answer.get("error", {}) if isinstance(answer, dict) else {}
        detail = error.get("fields") or error.get("message") or {}
        return None, {"status": "invalid",
                      "message": f"The {what} rejected the request: " + json.dumps(detail, ensure_ascii=False)}
    if status != 200 or not isinstance(answer, dict) or answer.get("status") == "error":
        return None, {"status": "unavailable", "message": f"The {what} cannot be reached right now."}
    return answer, None


def _point(latitude: float, longitude: float, label: str | None = None) -> dict:
    return {"latitude": float(latitude), "longitude": float(longitude), "label": label or None}


def _one_time(arrive_by: str | None, depart_after: str | None) -> dict | None:
    if bool(arrive_by) == bool(depart_after):
        return None
    return {"arrive_by": arrive_by} if arrive_by else {"depart_after": depart_after}


def search_flights(
    settings: Settings,
    *,
    origin: str,
    destination: str,
    departure_earliest: str,
    departure_latest: str | None = None,
    return_earliest: str | None = None,
    return_latest: str | None = None,
    travelers: int = 1,
    max_price_eur: float | None = None,
    max_price_basis: str = "trip_total",
    max_stops: int | None = None,
    post=post_json,
) -> dict:
    body = {
        "origin": str(origin)[:100],
        "destination": str(destination)[:100],
        "departure": {"earliest": departure_earliest, "latest": departure_latest or departure_earliest},
        "return": (
            {"earliest": return_earliest, "latest": return_latest or return_earliest} if return_earliest else None
        ),
        "travelers": max(1, min(int(travelers), 9)),
        "max_price": (
            {"amount": float(max_price_eur), "currency": "EUR",
             "basis": max_price_basis if max_price_basis in ("trip_total", "per_person") else "trip_total"}
            if max_price_eur else None
        ),
        "max_stops": max_stops,
        "modes": ["flight"],
    }
    answer, failed = _planner(settings, "/plan", body, post, "flight search")
    if failed:
        return {**failed, "journeys": []}
    journeys = answer.get("journeys") or []
    demo = any(
        offer.get("provider") == "dummy"
        for journey in journeys
        for flight in (journey, journey.get("inbound") or {})
        for offer in flight.get("offers") or []
    )
    return {
        "status": "ok" if journeys else "no_results",
        "journeys": journeys,
        "no_results": answer.get("no_results"),
        "demo_data": demo,
        "notes": ("At most five options, best first (price, then duration). `price` is per person unless its "
                  "basis says otherwise; `total_price` covers outbound and return. Offers from provider "
                  "'dummy' are invented demo flights."),
    }


def transit_connections(
    settings: Settings,
    *,
    origin_latitude: float,
    origin_longitude: float,
    destination_latitude: float,
    destination_longitude: float,
    origin_label: str | None = None,
    destination_label: str | None = None,
    arrive_by: str | None = None,
    depart_after: str | None = None,
    post=post_json,
) -> dict:
    time = _one_time(arrive_by, depart_after)
    if time is None:
        return {"status": "invalid", "message": "Give exactly one of arrive_by and depart_after.",
                "connections": [], "walk": None}
    body = {"origin": _point(origin_latitude, origin_longitude, origin_label),
            "destination": _point(destination_latitude, destination_longitude, destination_label), **time}
    answer, failed = _planner(settings, "/components/transit", body, post, "timetable")
    if failed:
        return {**failed, "connections": [], "walk": None}
    if answer.get("status") == "unavailable":
        return {"status": "unavailable", "message": (answer.get("error") or {}).get("message"),
                "connections": [], "walk": None}
    return {"status": answer.get("status"), "connections": answer.get("connections") or [],
            "walk": answer.get("walk"), "source": answer.get("source"),
            "notes": "Timetable connections of local public transport; fares are not known."}


def taxi_estimate(
    settings: Settings,
    *,
    origin_latitude: float,
    origin_longitude: float,
    destination_latitude: float,
    destination_longitude: float,
    origin_label: str | None = None,
    destination_label: str | None = None,
    arrive_by: str | None = None,
    depart_after: str | None = None,
    post=post_json,
) -> dict:
    time = _one_time(arrive_by, depart_after)
    if time is None:
        return {"status": "invalid", "message": "Give exactly one of arrive_by and depart_after."}
    body = {"origin": _point(origin_latitude, origin_longitude, origin_label),
            "destination": _point(destination_latitude, destination_longitude, destination_label), **time}
    answer, failed = _planner(settings, "/components/taxi", body, post, "taxi estimate")
    if failed:
        return failed
    return {"status": "ok", "estimate": answer.get("estimate"),
            "notes": "An estimate from the distance, not a fare of a taxi company."}


def plan_door_to_door(
    settings: Settings,
    *,
    journey: dict,
    travelers: int = 1,
    home: dict | None = None,
    stay: dict | None = None,
    stay_price: dict | None = None,
    budget: dict | None = None,
    ways: dict | None = None,
    post=post_json,
) -> dict:
    if not isinstance(journey, dict) or not journey.get("legs"):
        return {"status": "invalid", "message": "journey must be one option of search_flights, unchanged.",
                "trip": None}
    body = {"journey": journey, "travelers": max(1, min(int(travelers), 9))}
    for name, value in (("home", home), ("stay", stay), ("stay_price", stay_price), ("budget", budget),
                        ("ways", ways)):
        if value:
            body[name] = value
    answer, failed = _planner(settings, "/trip", body, post, "route calculator")
    if failed:
        return {**failed, "trip": None}
    return {"status": "ok", "trip": answer.get("trip")}
