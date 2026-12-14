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
from functools import partial
from urllib.parse import urlencode, urlsplit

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
    use_cloud_run_iam: bool = False


def post_json(url: str, body: dict, timeout: float, *, use_cloud_run_iam=False) -> tuple[int | None, object]:
    """POST JSON; (status code or None, parsed body or None). Tests pass a fake instead."""
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
    )
    try:
        if use_cloud_run_iam:
            target = urlsplit(url)
            if (target.scheme != "https" or target.netloc != target.hostname or
                    not (target.hostname or "").endswith(".run.app")):
                raise ValueError("Cloud Run identity requires a Run HTTPS URL.")
            query = urlencode({"audience": f"https://{target.netloc}"})
            identity = urllib.request.Request(
                "http://metadata.google.internal/computeMetadata/v1/"
                f"instance/service-accounts/default/identity?{query}",
                headers={"Metadata-Flavor": "Google"},
            )
            with urllib.request.urlopen(identity, timeout=2) as response:
                token = response.read().decode("ascii").strip()
            if not token:
                raise OSError("Cloud Run identity response was empty.")
            request.add_unredirected_header("Authorization", f"Bearer {token}")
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
    post=None,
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

    post = post or partial(post_json, use_cloud_run_iam=settings.use_cloud_run_iam)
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


def find_location(settings: Settings, *, query: str, near: str | None = None, post=None) -> dict:
    query = (query or "").strip()
    if not query:
        return {"status": "invalid", "message": "query must not be empty.", "results": []}
    post = post or partial(post_json, use_cloud_run_iam=settings.use_cloud_run_iam)
    status, answer = post(
        settings.planner_url.rstrip("/") + "/geocode", {"query": query[:200], "near": (near or None)},
        settings.timeout_seconds,
    )
    if status != 200 or not isinstance(answer, dict) or answer.get("status") == "error":
        return {"status": "unavailable", "message": "The address search cannot be reached right now.", "results": []}
    results = [
        {"label": item.get("label") or query, "latitude": item["latitude"], "longitude": item["longitude"]}
        for item in (answer.get("results") or [])
        if isinstance(item, dict) and "latitude" in item and "longitude" in item
    ][:3]
    return {"status": "ok" if results else "no_results", "results": results}
