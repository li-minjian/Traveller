"""Place search: request -> places near the point -> details -> result.

Sights:       Photon (what is near) -> OpenStreetMap (tags) -> Wikidata (how
              well known) -> Wikipedia (text and picture for the best ones)
Restaurants:  Photon (what is near) -> OpenStreetMap (cuisine, hours, web site)
Accommodation: Photon (what is near) -> OpenStreetMap (stars, web site, phone)

Sights are ordered by how well known they are, restaurants and accommodation
by distance. There are no ratings and no room prices in these sources, so the
service never says "good" or "best" and never names a price per night.

Status of a result:
    success      places found, all sources answered
    no_results   all sources answered, nothing found
    partial      places found, but a source for the details failed
    unavailable  the list of places itself could not be loaded
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from typing import Any

from sources.base import SourceError
from sources.osm import OsmSource
from sources.photon import Nearby, PhotonSource
from sources.wikimedia import WikidataSource, WikipediaSource

from .request import RequestInvalid, SearchRequest, parse_request

logger = logging.getLogger(__name__)

ATTRIBUTION = (
    "Places: © OpenStreetMap contributors (ODbL). Texts and pictures: Wikipedia and "
    "Wikimedia Commons (CC BY-SA and others, see the linked article)."
)
# OpenStreetMap tags ("key:value") that make a place a sight. Two requests,
# because Photon answers with at most 50 places each.
SIGHT_TAGS = (
    ("tourism:attraction", "tourism:viewpoint", "historic:castle", "historic:monument"),
    ("tourism:museum", "tourism:gallery"),
)
RESTAURANT_TAGS = (("amenity:restaurant",),)
# Hotels in a request of their own: in a city centre they alone fill the 50 places.
ACCOMMODATION_TAGS = (("tourism:hotel",), ("tourism:hostel", "tourism:guest_house", "tourism:apartment"))


def stars(text: str | None) -> float | None:
    """ "4", "4S", "3.5" -> 4.0, 4.0, 3.5; None if the tag is missing or not a number from 1 to 5."""
    digits = "".join(char for char in (text or "").replace(",", ".") if char.isdigit() or char == ".")
    try:
        value = float(digits)
    except ValueError:
        return None
    return value if 1 <= value <= 5 else None


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((phi2 - phi1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return round(6371000 * 2 * math.asin(math.sqrt(a)))


def _error(error: SourceError) -> dict[str, str]:
    return {"code": error.code, "message": error.message, "source": error.source}


def window(request: SearchRequest, places: list[dict]) -> tuple[list[dict], int]:
    """The part of the ordered matches this request asks for, and how many matches there are.

    Places the caller excludes and, for accommodation, places below the wanted
    stars drop out first; then `offset` places are skipped and `limit` taken.
    """
    matches = [entry for entry in places if entry["id"] not in request.exclude_ids]
    if request.min_stars is not None:
        matches = [entry for entry in matches if (entry.get("stars") or 0) >= request.min_stars]
    return matches[request.offset:request.offset + request.limit], len(matches)


def result(
    request: SearchRequest, places: list[dict], errors: list[dict], *, failed: bool = False,
    total: int | None = None,
) -> dict:
    total = len(places) if total is None else total
    if failed:
        status = "unavailable"
    elif errors:
        status = "partial" if places else "unavailable"
    else:
        status = "success" if places else "no_results"
    return {
        "status": status,
        "kind": request.kind,
        "center": {"latitude": request.latitude, "longitude": request.longitude},
        # How far around the centre was searched: the default of the kind if none was asked for.
        "radius_km": request.radius_km,
        "places": places,
        # How many places match in all, and whether there are more after these.
        "total": total,
        "offset": request.offset,
        "has_more": request.offset + len(places) < total,
        "errors": errors,
        "attribution": ATTRIBUTION,
    }


class PlaceSearch:
    source_ids = ("photon", "openstreetmap", "wikidata", "wikipedia")

    def __init__(
        self,
        photon: PhotonSource,
        osm: OsmSource,
        wikidata: WikidataSource,
        wikipedia: WikipediaSource,
        *,
        cache_seconds: float = 6 * 3600,
        clock=time.monotonic,
    ):
        self.photon, self.osm, self.wikidata, self.wikipedia = photon, osm, wikidata, wikipedia
        self._cache: dict[tuple, tuple[float, dict]] = {}
        # What Photon and OpenStreetMap said about an area, so that "show me
        # others" does not ask them again: {source key: (time, nearby, tags)}.
        self._areas: dict[tuple, tuple[float, list, dict]] = {}
        self._cache_seconds = cache_seconds
        self._clock = clock

    async def search(self, request: SearchRequest) -> dict[str, Any]:
        key = request.cache_key()
        cached = self._cache.get(key)
        if cached and self._clock() - cached[0] < self._cache_seconds:
            return cached[1]
        steps = {"sights": self._sights, "restaurants": self._restaurants, "accommodation": self._accommodation}
        answer = await steps[request.kind](request)
        # Only complete answers are kept; a failed source is asked again next time.
        if answer["status"] in ("success", "no_results"):
            self._cache[key] = (self._clock(), answer)
        return answer

    # -- shared steps ------------------------------------------------------

    async def _area(self, request: SearchRequest, tag_groups) -> tuple[list[Nearby], dict, list[dict]]:
        """The places of an area with their tags; (places, tags, errors of the tag source).

        Raises SourceError if the list of places itself cannot be loaded.
        """
        key = request.source_key()
        known = self._areas.get(key)
        if known and self._clock() - known[0] < self._cache_seconds:
            return known[1], known[2], []
        nearby = await self._nearby(request, tag_groups)
        errors: list[dict] = []
        tags: dict = {}
        try:
            tags = await self.osm.tags([place.key for place in nearby])
        except SourceError as error:
            errors.append(_error(error))
        if not errors:
            self._areas[key] = (self._clock(), nearby, tags)
        return nearby, tags, errors

    async def _nearby(self, request: SearchRequest, tag_groups) -> list[Nearby]:
        groups = await asyncio.gather(*(
            self.photon.nearby(request.latitude, request.longitude, list(tags),
                               radius_km=request.radius_km, language=request.language)
            for tags in tag_groups
        ))
        seen, places = set(), []
        for place in (place for group in groups for place in group):
            if place.key not in seen:
                seen.add(place.key)
                places.append(place)
        return places

    def _base(self, request: SearchRequest, place: Nearby, tags: dict[str, str], kind: str) -> dict:
        street = " ".join(part for part in (tags.get("addr:street"), tags.get("addr:housenumber")) if part)
        town = " ".join(part for part in (tags.get("addr:postcode"), tags.get("addr:city")) if part)
        return {
            "id": f"osm-{place.osm_type}{place.osm_id}",
            "kind": kind,
            "name": place.name,
            "category": place.tag[1] or kind,
            "coordinates": {"latitude": round(place.latitude, 6), "longitude": round(place.longitude, 6)},
            "distance_m": distance_m(request.latitude, request.longitude, place.latitude, place.longitude),
            "address": ", ".join(part for part in (street, town) if part) or place.address,
            "description": None,
            "image_url": None,
            "wikipedia_url": None,
            "website": tags.get("website") or tags.get("contact:website") or tags.get("url"),
            "phone": tags.get("phone") or tags.get("contact:phone"),
            # In OpenStreetMap's own notation, e.g. "Tu-Su 10:00-18:00".
            "opening_hours": tags.get("opening_hours"),
            # Whether it costs an entrance fee, and how much, if someone wrote it down.
            "fee": {"yes": True, "no": False}.get(tags.get("fee", "")),
            "charge": tags.get("charge"),
            "cuisine": [part.strip().replace("_", " ") for part in tags.get("cuisine", "").split(";") if part.strip()],
            # Sights only: number of Wikipedia language editions with an article.
            "popularity": None,
            # Accommodation only: the stars someone wrote down (1 to 5), else None.
            "stars": stars(tags.get("stars")) if kind == "accommodation" else None,
            "sources": ["openstreetmap"],
        }

    # -- sights --------------------------------------------------------------

    async def _sights(self, request: SearchRequest) -> dict:
        try:
            nearby, tags, errors = await self._area(request, SIGHT_TAGS)
        except SourceError as error:
            logger.warning("Places: %s failed (%s)", error.source, error.code)
            return result(request, [], [_error(error)], failed=True)

        places, ids = [], {}
        for place in nearby:
            own = tags.get(place.key, {})
            entry = self._base(request, place, own, "sight")
            wikidata_id = own.get("wikidata", "")
            if wikidata_id.startswith("Q") and wikidata_id[1:].isdigit():
                ids[entry["id"]] = wikidata_id
            places.append(entry)

        entities: dict = {}
        if ids:
            try:
                entities = await self.wikidata.entities(sorted(set(ids.values())), language=request.language)
            except SourceError as error:
                errors.append(_error(error))
        for entry in places:
            entity = entities.get(ids.get(entry["id"], ""))
            if entity:
                entry["popularity"] = entity.sitelinks
                entry["name"] = entity.label or entry["name"]
                entry["description"] = entity.description
                entry["sources"].append("wikidata")

        # The best known first; places nobody wrote about come last, nearest first.
        places.sort(key=lambda entry: (-(entry["popularity"] or 0), entry["distance_m"]))
        places, total = window(request, places)

        # Text and picture only for the places that are shown.
        wanted: dict[str, dict[str, dict]] = {}
        for entry in places:
            entity = entities.get(ids.get(entry["id"], ""))
            if entity and entity.article:
                wanted.setdefault(entity.article_language, {})[entity.article] = entry
        for language, by_title in wanted.items():
            try:
                summaries = await self.wikipedia.summaries(list(by_title), language=language)
            except SourceError as error:
                errors.append(_error(error))
                continue
            for title, entry in by_title.items():
                summary = summaries.get(title)
                if summary:
                    entry["description"] = summary.extract or entry["description"]
                    entry["image_url"] = summary.image_url
                    entry["wikipedia_url"] = summary.url
                    entry["sources"].append("wikipedia")
        return result(request, places, errors, total=total)

    # -- restaurants ---------------------------------------------------------

    async def _restaurants(self, request: SearchRequest) -> dict:
        try:
            nearby, tags, errors = await self._area(request, RESTAURANT_TAGS)
        except SourceError as error:
            logger.warning("Places: %s failed (%s)", error.source, error.code)
            return result(request, [], [_error(error)], failed=True)

        places = [self._base(request, place, tags.get(place.key, {}), "restaurant") for place in nearby]
        if request.cuisine:
            wanted = request.cuisine.lower()
            places = [
                entry for entry in places
                if wanted in entry["name"].lower() or any(wanted in kind.lower() for kind in entry["cuisine"])
            ]
        places.sort(key=lambda entry: entry["distance_m"])
        places, total = window(request, places)
        return result(request, places, errors, total=total)

    # -- accommodation -------------------------------------------------------

    async def _accommodation(self, request: SearchRequest) -> dict:
        """Hotels, hostels, guest houses and apartments, nearest first. No prices: none of the sources has them."""
        # One kind only: all 50 places of the request are of that kind.
        groups = ((f"tourism:{request.category}",),) if request.category else ACCOMMODATION_TAGS
        try:
            nearby, tags, errors = await self._area(request, groups)
        except SourceError as error:
            logger.warning("Places: %s failed (%s)", error.source, error.code)
            return result(request, [], [_error(error)], failed=True)
        places = [self._base(request, place, tags.get(place.key, {}), "accommodation") for place in nearby]
        places.sort(key=lambda entry: entry["distance_m"])
        places, total = window(request, places)
        return result(request, places, errors, total=total)


async def handle_search(body: bytes, search) -> tuple[int, dict[str, Any]]:
    """HTTP body in, (status code, JSON body) out. Used by the FastAPI endpoint."""
    try:
        data = json.loads(body or b"null")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 400, _invalid({"body": "Body is not valid JSON."})
    try:
        request = parse_request(data)
    except RequestInvalid as exc:
        return 400, _invalid(exc.fields)
    return 200, await search.search(request)


def _invalid(fields: dict[str, str]) -> dict:
    return {
        "status": "invalid_request",
        "places": [],
        "errors": [{"code": "validation_error", "message": "The request is invalid.", "fields": fields}],
    }
