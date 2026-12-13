"""Address -> coordinates.

Two sources behind one interface:

* `DummyGeocoder`: no network. Every address gets a fixed point near the centre
  of the city it names, so tests and the CI stack always get the same answer.
* `PhotonGeocoder`: Photon (https://photon.komoot.io), a search on
  OpenStreetMap data. No key, no account.
"""

import json
import logging
import urllib.parse
import urllib.request
import zlib

from planner.providers.base import ProviderError
from planner.providers.dummy_flights import COORDINATES, PLACES, resolve_place

logger = logging.getLogger(__name__)


def _place_key(text: str) -> str | None:
    """The known city an address or a city name refers to, if any."""
    key = resolve_place(text)
    if key:
        return key
    folded = text.lower()
    for candidate, (name, _, aliases) in PLACES.items():
        if name.lower() in folded or candidate in folded:
            return candidate
    return None


class DummyGeocoder:
    name = "dummy"

    def geocode(self, query: str, near: str | None = None) -> list[dict]:
        key = _place_key(query) or (near and _place_key(near))
        if not key:
            return []
        latitude, longitude = COORDINATES[key]
        # A stable offset of up to about 4 km, so two addresses differ.
        number = zlib.crc32(query.strip().lower().encode("utf-8"))
        latitude += ((number % 2001) - 1000) / 1000 * 0.036
        longitude += (((number // 2001) % 2001) - 1000) / 1000 * 0.058
        return [{
            "label": query.strip(),
            "latitude": round(latitude, 5),
            "longitude": round(longitude, 5),
            "source": self.name,
        }]


class PhotonGeocoder:
    name = "photon"
    URL = "https://photon.komoot.io/api/"

    def __init__(self, user_agent: str, timeout_seconds: float = 8.0, opener=None):
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        # `opener(url, headers, timeout) -> parsed JSON`; tests pass a fake.
        self._open = opener or _get_json

    def geocode(self, query: str, near: str | None = None) -> list[dict]:
        params = {"q": query, "limit": "3", "lang": "de"}
        # Prefer results near the city the trip starts or ends in.
        key = near and _place_key(near)
        if key:
            params["lat"], params["lon"] = (str(value) for value in COORDINATES[key])
        url = f"{self.URL}?{urllib.parse.urlencode(params)}"
        try:
            answer = self._open(url, {"User-Agent": self._user_agent}, self._timeout)
            features = answer["features"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ProviderError(f"Photon: {type(error).__name__}") from error
        results = []
        for feature in features:
            try:
                longitude, latitude = feature["geometry"]["coordinates"][:2]
                results.append({
                    "label": _label(feature.get("properties") or {}),
                    "latitude": round(float(latitude), 6),
                    "longitude": round(float(longitude), 6),
                    "source": self.name,
                })
            except (KeyError, TypeError, ValueError):
                continue
        return results


def _label(properties: dict) -> str:
    street = " ".join(
        str(part) for part in (properties.get("street"), properties.get("housenumber")) if part
    )
    town = " ".join(str(part) for part in (properties.get("postcode"), properties.get("city")) if part)
    parts = [part for part in (properties.get("name"), street, town, properties.get("country")) if part]
    # "Alexanderplatz, Alexanderplatz 1, …": the name often repeats the street.
    unique = [part for index, part in enumerate(parts) if part not in parts[:index]]
    return ", ".join(unique) or "?"


def _get_json(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))
