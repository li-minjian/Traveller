"""Google Routes answer (travelMode TRANSIT) -> journeys as defined in contract/openapi.yaml.

* One Google route = one journey.
* Every TRANSIT step = one leg; mode from ``transitLine.vehicle.type``.
* Consecutive WALK steps = one ``walk`` leg. Routes on foot only are dropped.
* Times: transit legs from ``stopDetails``; walks from ``staticDuration``. A walk
  before the first ride ends when the ride departs, any other walk starts when
  the previous ride arrives. All times in the offset of ``departure_after``.
* ``location_id`` only at the start (``origin_id``) and the end (``destination_id``).
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Any

from transit_request import contract_json
from transit_request.request import Point, SearchRequest

from . import polyline

PROVIDER_ID = "google-routes"

TRAIN_TYPES = {
    "RAIL", "HEAVY_RAIL", "COMMUTER_TRAIN", "HIGH_SPEED_TRAIN", "LONG_DISTANCE_TRAIN",
    "METRO_RAIL", "SUBWAY", "TRAM", "MONORAIL",
}
FERRY_TYPES = {"FERRY"}
# Everything else (BUS, INTERCITY_BUS, TROLLEYBUS, SHARE_TAXI, CABLE_CAR, ...) counts as bus.


def parse_routes(data: Any, request: SearchRequest) -> list[dict[str, Any]]:
    """Raises KeyError/TypeError/ValueError on answers that do not have the expected shape."""
    if not isinstance(data, dict):
        raise TypeError("answer is not an object")
    journeys = []
    for index, route in enumerate(data.get("routes") or []):
        built = _journey(index, route, request)
        if built is not None:
            journeys.append(built)
    return journeys


def mode_of(vehicle_type: str | None) -> str:
    if vehicle_type in TRAIN_TYPES:
        return "train"
    if vehicle_type in FERRY_TYPES:
        return "ferry"
    return "bus"


def _journey(index: int, route: dict[str, Any], request: SearchRequest) -> dict[str, Any] | None:
    steps = [step for route_leg in route.get("legs") or [] for step in route_leg.get("steps") or []]
    groups = _group(steps)
    if not any(kind == "TRANSIT" for kind, _ in groups):
        return None  # on foot only: not public transport
    zone = request.departure_after.tzinfo
    assert zone is not None  # the request requires an offset

    rides = [_ride(group[0], zone) for kind, group in groups if kind == "TRANSIT"]
    legs: list[dict[str, Any]] = []
    ride_index = 0
    for position, (kind, group) in enumerate(groups):
        if kind == "TRANSIT":
            legs.append(rides[ride_index]["leg"])
            ride_index += 1
            continue
        before = rides[ride_index - 1] if ride_index > 0 else None
        after = rides[ride_index] if ride_index < len(rides) else None
        legs.append(_walk(group, before, after, request, is_first=position == 0, is_last=position == len(groups) - 1))

    _set_location_ids(legs, request)
    departure = datetime.fromisoformat(legs[0]["departure_at"])
    journey_id = f"{PROVIDER_ID}-{departure:%Y%m%dT%H%M}-{index}"
    return contract_json.journey(journey_id, PROVIDER_ID, legs, _offers(route, journey_id))


def _group(steps: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Each TRANSIT step on its own, consecutive WALK steps together."""
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    for step in steps:
        kind = "TRANSIT" if step.get("travelMode") == "TRANSIT" else "WALK"
        if kind == "WALK" and groups and groups[-1][0] == "WALK":
            groups[-1][1].append(step)
        else:
            groups.append((kind, [step]))
    return groups


def _ride(step: dict[str, Any], zone: tzinfo) -> dict[str, Any]:
    details = step["transitDetails"]
    stops = details["stopDetails"]
    line = details.get("transitLine") or {}
    origin = _named_stop(stops["departureStop"])
    destination = _named_stop(stops["arrivalStop"])
    departure = _time(stops["departureTime"], zone)
    arrival = _time(stops["arrivalTime"], zone)
    agencies = line.get("agencies") or []
    leg = contract_json.leg(
        mode_of((line.get("vehicle") or {}).get("type")),
        origin,
        destination,
        departure,
        arrival,
        operator=(agencies[0].get("name") if agencies else None) or None,
        service_number=line.get("nameShort") or line.get("name") or None,
        geometry=_geometry([step], origin, destination),
    )
    return {"leg": leg, "departure": departure, "arrival": arrival}


def _walk(
    steps: list[dict[str, Any]],
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    request: SearchRequest,
    *,
    is_first: bool,
    is_last: bool,
) -> dict[str, Any]:
    origin = _request_stop(request.origin) if is_first or before is None else before["leg"]["destination"]
    destination = _request_stop(request.destination) if is_last or after is None else after["leg"]["origin"]
    duration = sum((_duration(step.get("staticDuration")) for step in steps), timedelta())
    if before is None:
        # Walk to the first ride: arrive when it departs.
        arrival = after["departure"]  # type: ignore[index]
        departure = arrival - duration
    else:
        departure = before["arrival"]
        arrival = departure + duration
        if after is not None and arrival > after["departure"]:
            arrival = after["departure"]  # rounding: never later than the next ride
    return contract_json.leg(
        "walk", origin, destination, departure, arrival,
        operator=None, service_number=None, geometry=_geometry(steps, origin, destination),
    )


def _geometry(steps: list[dict[str, Any]], origin: dict[str, Any], destination: dict[str, Any]) -> list[list[float]]:
    points: list[tuple[float, float]] = []
    for step in steps:
        encoded = (step.get("polyline") or {}).get("encodedPolyline")
        if encoded:
            points.extend(polyline.decode(encoded))
    geometry = polyline.to_geometry(points)
    if len(geometry) < 2:  # no line from Google: straight between the stops
        geometry = polyline.to_geometry([_point(origin), _point(destination)])
        if len(geometry) < 2:
            geometry = [geometry[0], geometry[0]]
    return geometry


def _set_location_ids(legs: list[dict[str, Any]], request: SearchRequest) -> None:
    for leg in legs:
        leg["origin"] = {**leg["origin"], "location_id": None}
        leg["destination"] = {**leg["destination"], "location_id": None}
    legs[0]["origin"]["location_id"] = request.origin_id
    legs[-1]["destination"]["location_id"] = request.destination_id


def _offers(route: dict[str, Any], journey_id: str) -> list[dict[str, Any]] | None:
    fare = (route.get("travelAdvisory") or {}).get("transitFare")
    if not fare:
        return None
    amount = Decimal(int(fare.get("units") or 0)) + Decimal(int(fare.get("nanos") or 0)) / Decimal(10**9)
    if amount <= 0:
        return None  # unknown price is null, never 0
    price = contract_json.money(amount, str(fare["currencyCode"]).upper(), "per_person")
    return [contract_json.offer(f"{journey_id}-0", PROVIDER_ID, price=price)]


def _named_stop(stop: dict[str, Any]) -> dict[str, Any]:
    lat_lng = stop["location"]["latLng"]
    return contract_json.stop(
        None, name=stop.get("name") or None, latitude=float(lat_lng["latitude"]), longitude=float(lat_lng["longitude"])
    )


def _request_stop(point: Point) -> dict[str, Any]:
    return contract_json.stop(None, name=None, latitude=point.latitude, longitude=point.longitude)


def _point(stop: dict[str, Any]) -> tuple[float, float]:
    return stop["coordinates"]["latitude"], stop["coordinates"]["longitude"]


def _time(value: str, zone: tzinfo) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("time without offset")
    return parsed.astimezone(zone)


def _duration(value: Any) -> timedelta:
    """Google durations are strings like "754s"."""
    if not value:
        return timedelta()
    if not isinstance(value, str) or not value.endswith("s"):
        raise ValueError("duration is not like '754s'")
    return timedelta(seconds=float(value[:-1]))
