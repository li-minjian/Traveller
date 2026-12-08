"""The two sources of places: the Places Service over HTTP, and demo data for tests.

* `PlacesServiceClient`: the Places Service
  (domain-services/services/places-service), asked over HTTP like the Flight
  Service. It answers with places from OpenStreetMap, ranked and described
  with Wikidata and Wikipedia.
* `DummyPlaces`: no network. A few invented places at fixed offsets from the
  centre, so tests and the CI stack always get the same answer. Every place
  says `sources: ["dummy"]`.

A place is a dict as the Places Service delivers it: `id`, `kind` ("sight",
"restaurant" or "accommodation"), `name`, `category`, `coordinates`,
`distance_m`, `address`, `description`, `image_url`, `wikipedia_url`,
`website`, `phone`, `opening_hours`, `fee`, `charge`, `cuisine`, `popularity`,
`stars`, `sources`. There are no room prices: no source has them.

Moved here from planner/providers/place_search.py.
"""

import json
import logging
import math
import urllib.error
import urllib.request

from components.places.types import PlaceQuery, PlaceResults, PlacesUnavailable

logger = logging.getLogger(__name__)

_KIND = {"sights": "sight", "restaurants": "restaurant", "accommodation": "accommodation"}
SEARCH_PATH = "/api/v1/place-searches/"

# (name, category, offset north, offset east, extras)
_DUMMY = {
    "sights": (
        ("Beispiel-Burg", "attraction", 0.004, 0.002,
         {"popularity": 31, "opening_hours": "Mo-Su 09:00-18:00", "fee": True, "charge": "15 EUR",
          "description": "Die Beispiel-Burg ist ein erfundener Ort für Tests."}),
        ("Beispiel-Museum", "museum", -0.003, 0.004,
         {"popularity": 26, "opening_hours": "Tu-Su 10:00-18:00", "fee": True, "charge": "10 EUR",
          "description": "Das Beispiel-Museum ist ein erfundener Ort für Tests."}),
        ("Beispiel-Aussichtspunkt", "viewpoint", 0.006, -0.003, {"popularity": 18, "fee": False}),
    ),
    "restaurants": (
        ("Beispiel-Fischrestaurant", "restaurant", 0.001, 0.001,
         {"cuisine": ["seafood", "portuguese"], "opening_hours": "Tu-Sa 12:00-22:30"}),
        ("Trattoria Beispiel", "restaurant", -0.002, 0.001,
         {"cuisine": ["italian", "pizza"], "opening_hours": "Mo-Su 12:00-23:00"}),
        ("Beispiel-Bistro", "restaurant", 0.002, -0.002, {"cuisine": ["regional"]}),
    ),
    "accommodation": (
        ("Hotel Beispiel", "hotel", 0.001, -0.001, {"stars": 4.0, "phone": "+00 000 000 001"}),
        ("Beispiel-Hostel", "hostel", -0.001, 0.002, {}),
        ("Pension Beispiel", "guest_house", 0.003, 0.001, {"stars": 2.0}),
    ),
}


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((phi2 - phi1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return round(6371000 * 2 * math.asin(math.sqrt(a)))


class DummyPlaces:
    name = "dummy"

    def find(self, query: PlaceQuery) -> PlaceResults:
        center = query.center
        places = []
        for index, (name, what, north, east, extras) in enumerate(_DUMMY[query.kind], start=1):
            latitude = round(center.latitude + north, 6)
            longitude = round(center.longitude + east, 6)
            places.append({
                "id": f"dummy-{query.kind}-{index}",
                "kind": _KIND[query.kind],
                "name": name,
                "category": what,
                "coordinates": {"latitude": latitude, "longitude": longitude},
                "distance_m": _metres(center.latitude, center.longitude, latitude, longitude),
                "address": f"Beispielstraße {index}",
                "description": None, "image_url": None, "wikipedia_url": None,
                "website": f"https://example.org/{query.kind}/{index}", "phone": None,
                "opening_hours": None, "fee": None, "charge": None, "cuisine": [],
                "popularity": None, "stars": None, "sources": [self.name],
                **extras,
            })
        if query.cuisine:
            wanted = query.cuisine.lower()
            places = [
                place for place in places
                if wanted in place["name"].lower() or any(wanted in item for item in place["cuisine"])
            ]
        if query.category and query.kind == "accommodation":
            places = [place for place in places if place["category"] == query.category]
        if query.min_stars is not None and query.kind == "accommodation":
            places = [place for place in places if (place.get("stars") or 0) >= query.min_stars]
        places = [place for place in places if place["id"] not in query.exclude_ids]
        total = len(places)
        shown = places[query.offset:query.offset + query.limit]
        return PlaceResults(
            places=shown, total=total, offset=query.offset, has_more=query.offset + len(shown) < total,
            radius_km=query.radius_km, source=self.name,
        )


class PlacesServiceClient:
    name = "places-service"

    def __init__(self, base_url: str, timeout_seconds: float = 12.0, opener=None):
        self._url = base_url.rstrip("/") + SEARCH_PATH
        self._timeout = timeout_seconds
        # `opener(url, body, timeout) -> (status code or None, parsed JSON)`; tests pass a fake.
        self._post = opener or _post_json

    def find(self, query: PlaceQuery) -> PlaceResults:
        status, answer = self._post(self._url, query.body(), self._timeout)
        if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("places"), list):
            logger.warning("Places Service: no usable answer (HTTP %s)", status)
            raise PlacesUnavailable("Places Service: no usable answer.")
        if answer.get("status") == "unavailable":
            raise PlacesUnavailable("Places Service: sources unavailable.")
        # "partial": the places are there, some details are missing. Good enough to show.
        places = [place for place in answer["places"] if isinstance(place, dict) and place.get("name")]
        return PlaceResults(
            places=places,
            total=answer.get("total", len(places)),
            offset=answer.get("offset", query.offset),
            has_more=bool(answer.get("has_more")),
            radius_km=answer.get("radius_km") or query.radius_km,
            source=self.name,
        )


def _post_json(url: str, body: dict, timeout: float) -> tuple[int | None, object]:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, None
    except (OSError, ValueError):
        return None, None
