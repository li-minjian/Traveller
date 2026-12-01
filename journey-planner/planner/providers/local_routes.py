"""Ways that are not the main leg: from home to the airport, from the airport
to the accommodation, and between the places of a day at the destination.

* `EstimateRoutes`: no network. Duration from the straight-line distance and
  the means of transport, one leg, a straight line for the map. Always marked
  as an estimate.
* `TransitousRoutes`: Transitous (https://transitous.org), public-transport
  routing on open timetable data. No key, no account. Real departure times and
  the line for the map, but no fares. Only local transport is asked for: no
  coaches and no long-distance trains, which need a ticket of their own. If it
  finds nothing or cannot be reached, the estimate answers instead.

A route is `{"mode", "legs": [...], "departure", "arrival", "duration_minutes",
"transfers", "walk_minutes", "is_estimate", "source"}`; times are local ISO
strings with offset.

`options()` answers with the ways a traveller can choose from: up to three by
public transport, the best first, a walk if it takes at most half an hour, and
always a taxi. `default_option()` says which of them is planned unless the
traveller chooses: public transport, but the walk if it is short or if there
is no connection in the timetable.

Two more means of transport exist for the short ways of a day: "walk", and
"auto", which walks when that is short or not slower than public transport
and takes public transport otherwise.
"""

import datetime
import json
import logging
import math
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

MODES = ("transit", "taxi", "car", "walk", "auto")
# Straight line -> road or track.
ROAD_FACTOR = 1.3
# mode -> (average km/h door to door, fixed minutes for waiting, parking, walking)
_SPEEDS = {"transit": (28, 12), "taxi": (45, 6), "car": (45, 8), "walk": (4.5, 0)}
_TAXI_BASE_EUR, _TAXI_EUR_PER_KM = 4.30, 2.40
# The map does not need every point of a long line.
MAX_POINTS = 120
# Longest walk to the first stop and from the last one.
MAX_WALK_SECONDS = 1800
# What counts as local transport when asking Transitous …
LOCAL_MODES = "TRAM,SUBWAY,BUS,SUBURBAN,REGIONAL_RAIL,REGIONAL_FAST_RAIL,FERRY"
# … and what is dropped should it come back anyway.
NOT_LOCAL = {"COACH", "HIGHSPEED_RAIL", "LONG_DISTANCE", "NIGHT_RAIL", "AIRPLANE"}
# How many ways by public transport are offered.
MAX_OPTIONS = 3
# Choosing between connections: a change counts like this many minutes.
TRANSFER_PENALTY_MINUTES = 10
# "auto": a walk up to this long is taken without looking at the timetable …
SHORT_WALK_MINUTES = 20
# … and a longer one if public transport saves less than this.
WALK_TOLERANCE_MINUTES = 5
# The longest walk Transitous is asked for.
MAX_DIRECT_WALK_SECONDS = 5400
# A walk is offered next to public transport and taxi up to this long.
MAX_OFFERED_WALK_MINUTES = 30


def default_option(options: list[dict]) -> dict:
    """The way that is planned when the traveller has not chosen one.

    Public transport, unless walking is short or the only thing that is known:
    nobody takes a taxi or waits for a bus for a ten-minute walk, and an
    estimate without a timetable is worse than a real walk.
    """
    walk = next((option for option in options if option["mode"] == "walk"), None)
    rides = [option for option in options if option["mode"] == "transit"]
    timetabled = [option for option in rides if not option["is_estimate"]]
    if walk and (walk["duration_minutes"] <= SHORT_WALK_MINUTES or not timetabled):
        return walk
    return (rides or options)[0]


def distance_km(origin: dict, destination: dict) -> float:
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (origin["latitude"], origin["longitude"], destination["latitude"], destination["longitude"])
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _stop(place: dict) -> dict:
    return {
        "name": place.get("label") or place.get("name"),
        "latitude": place["latitude"],
        "longitude": place["longitude"],
    }


def _minutes(start: str, end: str) -> int:
    delta = datetime.datetime.fromisoformat(end) - datetime.datetime.fromisoformat(start)
    return round(delta.total_seconds() / 60)


def _route(legs: list[dict], *, mode: str, is_estimate: bool, source: str) -> dict:
    start = datetime.datetime.fromisoformat(legs[0]["departure"])
    end = datetime.datetime.fromisoformat(legs[-1]["arrival"])
    rides = [leg for leg in legs if leg["mode"] != "walk"]
    return {
        "mode": mode,
        "transfers": max(0, len(rides) - 1),
        "walk_minutes": sum(
            _minutes(leg["departure"], leg["arrival"]) for leg in legs if leg["mode"] == "walk"
        ),
        "legs": legs,
        "departure": legs[0]["departure"],
        "arrival": legs[-1]["arrival"],
        "duration_minutes": round((end - start).total_seconds() / 60),
        "is_estimate": is_estimate,
        "source": source,
    }


class EstimateRoutes:
    name = "estimate"

    def options(self, origin, destination, *, arrive_by=None, depart_after=None) -> list[dict]:
        ways = {
            mode: self.route(origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode)
            for mode in ("transit", "walk", "taxi")
        }
        if ways["walk"]["duration_minutes"] > MAX_OFFERED_WALK_MINUTES:
            del ways["walk"]
        return list(ways.values())

    def route(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit") -> dict:
        km = distance_km(origin, destination) * ROAD_FACTOR
        if mode == "auto":
            walk_minutes = km / _SPEEDS["walk"][0] * 60
            mode = "walk" if walk_minutes <= SHORT_WALK_MINUTES else "transit"
        speed, fixed = _SPEEDS[mode]
        minutes = max(5, int(math.ceil((km / speed * 60 + fixed) / 5) * 5))
        if arrive_by is not None:
            arrival = arrive_by
            departure = arrival - datetime.timedelta(minutes=minutes)
        else:
            departure = depart_after
            arrival = departure + datetime.timedelta(minutes=minutes)
        price = None
        if mode == "taxi":
            amount = round(_TAXI_BASE_EUR + _TAXI_EUR_PER_KM * km)
            price = {"amount": float(amount), "currency": "EUR", "basis": "trip_total"}
        leg = {
            "mode": mode,
            "vehicle": None,
            "origin": _stop(origin),
            "destination": _stop(destination),
            "departure": departure.isoformat(),
            "arrival": arrival.isoformat(),
            "line": None,
            "operator": None,
            "distance_km": round(km, 1),
            "price": price,
            "is_price_estimate": price is not None,
            "geometry": [
                [origin["latitude"], origin["longitude"]],
                [destination["latitude"], destination["longitude"]],
            ],
        }
        return _route([leg], mode=mode, is_estimate=True, source=self.name)


class TransitousRoutes:
    name = "transitous"
    URL = "https://api.transitous.org/api/v1/plan"

    def __init__(self, user_agent: str, timeout_seconds: float = 12.0, opener=None, fallback=None):
        self._user_agent = user_agent
        self._timeout = timeout_seconds
        # `opener(url, headers, timeout) -> parsed JSON`; tests pass a fake.
        self._open = opener or _get_json
        self._fallback = fallback or EstimateRoutes()

    def options(self, origin, destination, *, arrive_by=None, depart_after=None) -> list[dict]:
        taxi = self._fallback.route(
            origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode="taxi"
        )
        rides, walk = self._ask(origin, destination, arrive_by, depart_after)
        if walk is None:
            # No walk from the timetable source: the estimate knows the distance.
            walk = self._fallback.route(
                origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode="walk"
            )
        offered = [walk] if walk["duration_minutes"] <= MAX_OFFERED_WALK_MINUTES else []
        if not rides and not offered:
            # Neither a connection nor a short walk: an estimate by public transport, marked as such.
            rides = [self._fallback.route(
                origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode="transit"
            )]
        return [*rides, *offered, taxi]

    def route(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit") -> dict:
        if mode in ("walk", "auto"):
            return self._short_way(origin, destination, arrive_by, depart_after, mode)
        if mode != "transit":
            return self._fallback.route(
                origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode
            )
        return self._transit(origin, destination, arrive_by, depart_after)[0]

    def _short_way(self, origin, destination, arrive_by, depart_after, mode) -> dict:
        """On foot ("walk"), or on foot or by public transport, whichever suits ("auto").

        One request answers both: Transitous returns the walk as `direct` next
        to the connections of the timetable.
        """
        moment = arrive_by or depart_after
        url = f"{self.URL}?{urllib.parse.urlencode(self._params(origin, destination, moment, arrive_by, walk=True))}"
        walk, rides = None, []
        try:
            answer = self._open(url, {"User-Agent": self._user_agent}, self._timeout)
            for itinerary in answer.get("direct") or []:
                legs = _legs(itinerary, origin, destination, moment.tzinfo)
                if legs and all(leg["mode"] == "walk" for leg in legs):
                    walk = _route(legs, mode="walk", is_estimate=False, source=self.name)
                    break
            if mode == "auto":
                for itinerary in _usable(answer.get("itineraries") or [], arrive_by, depart_after):
                    legs = _legs(itinerary, origin, destination, moment.tzinfo)
                    # A "connection" that is only a walk is the walk again.
                    if legs and any(leg["mode"] != "walk" for leg in legs):
                        rides.append(_route(legs, mode="transit", is_estimate=False, source=self.name))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("Transitous failed, using an estimate: %s", type(error).__name__)
            walk, rides = None, []
        ride = _ranked(rides, arrive_by, depart_after)[0] if rides else None
        if walk is not None and (
            ride is None
            or walk["duration_minutes"] <= SHORT_WALK_MINUTES
            or walk["duration_minutes"] <= ride["duration_minutes"] + WALK_TOLERANCE_MINUTES
        ):
            return walk
        if ride is not None:
            return ride
        return self._fallback.route(
            origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode
        )

    def _params(self, origin, destination, moment, arrive_by, *, walk: bool = False) -> dict:
        params = {
            "fromPlace": f"{origin['latitude']},{origin['longitude']}",
            "toPlace": f"{destination['latitude']},{destination['longitude']}",
            "time": moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "arriveBy": "true" if arrive_by is not None else "false",
            # An airport's coordinates are the middle of the airfield, often more
            # than the default 15 minutes on foot from its station.
            "maxPreTransitTime": str(MAX_WALK_SECONDS),
            "maxPostTransitTime": str(MAX_WALK_SECONDS),
            "transitModes": LOCAL_MODES,
        }
        if walk:
            params["directModes"] = "WALK"
            params["maxDirectTime"] = str(MAX_DIRECT_WALK_SECONDS)
        return params

    def _ask(self, origin, destination, arrive_by, depart_after) -> tuple[list[dict], dict | None]:
        """One request to Transitous: the rides, the best first, and the walk if it knows one.

        Both are empty if it finds nothing or does not answer.
        """
        moment = arrive_by or depart_after
        params = self._params(origin, destination, moment, arrive_by, walk=True)
        url = f"{self.URL}?{urllib.parse.urlencode(params)}"
        routes, walk = [], None
        try:
            answer = self._open(url, {"User-Agent": self._user_agent}, self._timeout)
            for itinerary in _usable(answer.get("itineraries") or [], arrive_by, depart_after):
                legs = _legs(itinerary, origin, destination, moment.tzinfo)
                # A "connection" that is only a walk is the walk, not a ride.
                if legs and any(leg["mode"] != "walk" for leg in legs):
                    routes.append(_route(legs, mode="transit", is_estimate=False, source=self.name))
            for itinerary in answer.get("direct") or []:
                legs = _legs(itinerary, origin, destination, moment.tzinfo)
                if legs and all(leg["mode"] == "walk" for leg in legs):
                    walk = _route(legs, mode="walk", is_estimate=False, source=self.name)
                    break
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("Transitous failed, using an estimate: %s", type(error).__name__)
            return [], None
        return _ranked(routes, arrive_by, depart_after)[:MAX_OPTIONS], walk

    def _transit(self, origin, destination, arrive_by, depart_after) -> list[dict]:
        """The ways by public transport, the best first; never empty."""
        rides, _ = self._ask(origin, destination, arrive_by, depart_after)
        if not rides:
            # No connection in the timetable data (or no answer): say so by
            # answering with a marked estimate instead of nothing.
            return [self._fallback.route(
                origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode="transit"
            )]
        return rides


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


def _ranked(routes: list[dict], arrive_by, depart_after) -> list[dict]:
    """The best way first, each sequence of lines once.

    What counts is the time the way takes out of the traveller's day: from
    leaving home to the deadline at the airport, or from being free to leave
    the airport to arriving. A change counts like ten more minutes, and walking
    counts twice. Leaving as late as possible is not the goal in itself: the
    last connection is often the one with the most changes.
    """
    def cost(route: dict) -> float:
        if arrive_by is not None:
            total = _minutes(route["departure"], arrive_by.isoformat())
        else:
            total = _minutes(depart_after.isoformat(), route["arrival"])
        return total + TRANSFER_PENALTY_MINUTES * route["transfers"] + route["walk_minutes"]

    best: dict[tuple, dict] = {}
    for route in sorted(routes, key=cost):
        lines = tuple(leg["line"] or leg["vehicle"] for leg in route["legs"] if leg["mode"] != "walk")
        best.setdefault(lines, route)
    return list(best.values())


def _zone(place: dict, default):
    try:
        return ZoneInfo(place["tz"]) if place.get("tz") else default
    except (ZoneInfoNotFoundError, ValueError):
        return default


def _legs(itinerary: dict, origin: dict, destination: dict, default_zone) -> list[dict]:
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


def _named(place: dict, endpoint: dict) -> dict:
    """Transitous calls the two ends START and END; use the caller's names there."""
    name = place.get("name")
    if name in ("START", "END", None):
        name = endpoint.get("label") or endpoint.get("name")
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


def decode_polyline(text: str, precision: int = 5) -> list[tuple[float, float]]:
    """Decode an encoded polyline (the format of Google Maps, any precision)."""
    factor = 10 ** precision
    points, index, lat, lon = [], 0, 0, 0
    while index < len(text):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(text[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / factor, lon / factor))
    return points


def _get_json(url: str, headers: dict, timeout: float):
    request = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

