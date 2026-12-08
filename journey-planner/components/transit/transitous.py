"""Transitous (https://transitous.org): public-transport routing on open timetable data.

No key, no account. Real departure times and the line for the map, but no
fares. Only local transport is asked for: no coaches and no long-distance
trains, which need a ticket of their own.

One request answers both questions a caller has: the connections of the
timetable (`itineraries`) and the walk (`direct`). This client turns them into
routes (components/routes.py) and keeps only connections that keep the time
and use local transport. It does not rank and does not estimate: if Transitous
finds nothing, the answer is empty; if it cannot be reached, it raises
TransitUnavailable. What to do then is the route calculator's decision
(planner/local_ways.py).

Moved here from planner/providers/local_routes.py.
"""

import datetime
import json
import logging
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from components.geo import Point
from components.routes import Leg, Route, make_route
from components.transit.polyline import decode_polyline
from components.transit.types import TransitAnswer, TransitQuery, TransitUnavailable

logger = logging.getLogger(__name__)

# The map does not need every point of a long line.
MAX_POINTS = 120
# Longest walk to the first stop and from the last one.
MAX_WALK_SECONDS = 1800
# What counts as local transport when asking Transitous …
LOCAL_MODES = "TRAM,SUBWAY,BUS,SUBURBAN,REGIONAL_RAIL,REGIONAL_FAST_RAIL,FERRY"
# … and what is dropped should it come back anyway.
NOT_LOCAL = {"COACH", "HIGHSPEED_RAIL", "LONG_DISTANCE", "NIGHT_RAIL", "AIRPLANE"}
# The longest walk Transitous is asked for.
MAX_DIRECT_WALK_SECONDS = 5400
# Too many requests at once (HTTP 429): asked again twice, after 0.5 s and 1 s (or Retry-After, at most 2 s).
RATE_LIMIT_RETRIES = 2
MAX_RETRY_WAIT = 2.0


class TransitousClient:
    name = "transitous"
    URL = "https://api.transitous.org/api/v1/plan"

    def __init__(self, user_agent: str, timeout_seconds: float = 12.0, opener=None, sleep=time.sleep):
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        # `opener(url, headers, timeout) -> parsed JSON`; tests pass a fake.
        self._open = opener or _get_json
        self._sleep = sleep

    def search(self, query: TransitQuery) -> TransitAnswer:
        moment = query.moment
        url = f"{self.URL}?{urllib.parse.urlencode(self._params(query))}"
        connections: list[Route] = []
        walk = None
        try:
            answer = self._get(url)
            if query.include_connections:
                for itinerary in _usable(answer.get("itineraries") or [], query.arrive_by, query.depart_after):
                    legs = _legs(itinerary, query.origin, query.destination, moment.tzinfo)
                    # A "connection" that is only a walk is the walk, not a ride.
                    if legs and any(leg["mode"] != "walk" for leg in legs):
                        connections.append(make_route(legs, mode="transit", is_estimate=False, source=self.name))
            for itinerary in answer.get("direct") or []:
                legs = _legs(itinerary, query.origin, query.destination, moment.tzinfo)
                if legs and all(leg["mode"] == "walk" for leg in legs):
                    walk = make_route(legs, mode="walk", is_estimate=False, source=self.name)
                    break
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            status = f" {error.code}" if isinstance(error, urllib.error.HTTPError) else ""
            raise TransitUnavailable(f"Transitous: {type(error).__name__}{status}") from error
        return TransitAnswer(connections=tuple(connections), walk=walk, source=self.name)

    def _get(self, url: str):
        """One request; a refusal for too many requests at once (HTTP 429) is repeated after a short wait.

        Transitous answers 429 when several requests from one address arrive
        together, as they do when the route calculator or an agent asks for
        several ways at the same time.
        """
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                return self._open(url, {"User-Agent": self._user_agent}, self._timeout)
            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == RATE_LIMIT_RETRIES:
                    raise
                wait = _retry_after(error) or 0.5 * 2 ** attempt
                logger.info("Transitous: too many requests, again in %.1f s", min(wait, MAX_RETRY_WAIT))
                self._sleep(min(wait, MAX_RETRY_WAIT))

    @staticmethod
    def _params(query: TransitQuery) -> dict:
        origin, destination = query.origin, query.destination
        return {
            "fromPlace": f"{origin.latitude},{origin.longitude}",
            "toPlace": f"{destination.latitude},{destination.longitude}",
            "time": query.moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "arriveBy": "true" if query.arrive_by is not None else "false",
            # An airport's coordinates are the middle of the airfield, often more
            # than the default 15 minutes on foot from its station.
            "maxPreTransitTime": str(MAX_WALK_SECONDS),
            "maxPostTransitTime": str(MAX_WALK_SECONDS),
            "transitModes": LOCAL_MODES,
            "directModes": "WALK",
            "maxDirectTime": str(MAX_DIRECT_WALK_SECONDS),
        }


def _time(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def _usable(itineraries: list, arrive_by, depart_after) -> list[dict]:
    """The connections that keep the time and use local transport only."""
    usable = []
    for itinerary in itineraries:
        start, end = _time(itinerary["startTime"]), _time(itinerary["endTime"])
        if arrive_by is not None and end > arrive_by:
            continue
        if depart_after is not None and start < depart_after:
            continue
        if any(leg["mode"] in NOT_LOCAL for leg in itinerary["legs"]):
            continue
        usable.append(itinerary)
    return usable


def _zone(place: dict, default):
    try:
        return ZoneInfo(place["tz"]) if place.get("tz") else default
    except (ZoneInfoNotFoundError, ValueError):
        return default


def _legs(itinerary: dict, origin: Point, destination: Point, default_zone) -> list[Leg]:
    legs = []
    for leg in itinerary["legs"]:
        start, end = leg["from"], leg["to"]
        walking = leg["mode"] == "WALK"
        # Changing platforms inside one station is not a step of its own.
        if walking and start.get("name") == end.get("name"):
            continue
        legs.append({
            "mode": "walk" if walking else "transit",
            "vehicle": None if walking else str(leg["mode"]).lower(),
            "origin": _named(start, origin),
            "destination": _named(end, destination),
            "departure": _time(leg["startTime"]).astimezone(_zone(start, default_zone)).isoformat(),
            "arrival": _time(leg["endTime"]).astimezone(_zone(end, default_zone)).isoformat(),
            "line": leg.get("routeShortName"),
            "operator": leg.get("agencyName"),
            "distance_km": round(leg["distance"] / 1000, 1) if leg.get("distance") else None,
            "price": None,
            "is_price_estimate": False,
            "geometry": _geometry(leg, start, end),
        })
    return legs


def _named(place: dict, endpoint: Point) -> dict:
    """Transitous calls the two ends START and END; use the caller's names there."""
    name = place.get("name")
    if name in ("START", "END", None):
        name = endpoint.label
    return {"name": name, "latitude": place["lat"], "longitude": place["lon"]}


def _geometry(leg: dict, start: dict, end: dict) -> list[list[float]]:
    shape = leg.get("legGeometry") or {}
    points = decode_polyline(shape.get("points") or "", int(shape.get("precision") or 5))
    if len(points) < 2:
        return [[start["lat"], start["lon"]], [end["lat"], end["lon"]]]
    if len(points) > MAX_POINTS:
        step = math.ceil(len(points) / MAX_POINTS)
        points = [*points[:-1:step], points[-1]]
    return [[round(lat, 6), round(lon, 6)] for lat, lon in points]


def _retry_after(error) -> float | None:
    try:
        return float(error.headers.get("Retry-After"))
    except (AttributeError, TypeError, ValueError):
        return None


def _get_json(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))
