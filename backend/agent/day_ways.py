"""The ways of a day at the destination: from entry to entry, and from and to
the accommodation where the user starts or ends the day there.

A way is planned for every pair of neighbours in that chain that both have a
place on the map and a time: the way arrives in time for the next entry, and
the last one leaves when the last entry ends. The Journey Planner decides
between walking and public transport (POST /local-route with mode "auto").

Nothing is assumed about the ends of a day: the way from the accommodation to
the first entry and the way back after the last one are planned only if the
user said so (`Itinerary.at_stay`), or on the day of the arrival and the day
of the flight home, where the accommodation is the fixed point anyway.

Entries without a time or without a place are left out of the chain; the
answer says so (`texts.day_ways`). If a way would have to start before the
entry before it ends, it is still planned and marked with `conflict_minutes`.

Nothing here talks to an LLM. The ways are stored with the itinerary
(`Itinerary.day_ways`) and planned again whenever the entries of the day or
the accommodation change.
"""

import datetime
import math
from concurrent.futures import ThreadPoolExecutor

from agent.planner_client import PlannerUnavailable
from planning.itinerary import ACCOMMODATION, DAY, MAIN, Itinerary, local_route

#: Requests to the planner that run at the same time.
MAX_WORKERS = 4
#: Two points closer than this are the same place: no way between them.
SAME_PLACE_METRES = 60


def point_of(item: dict) -> dict | None:
    """Where an entry is, for the planner; None if it has no place on the map."""
    place = item.get("place") or {}
    coordinates = place.get("coordinates")
    if not coordinates:
        return None
    return {
        "label": place.get("name") or item["title"],
        "latitude": coordinates["latitude"],
        "longitude": coordinates["longitude"],
    }


def stay_point(itinerary: Itinerary) -> dict | None:
    """The accommodation as the start and the end of every day; None if it is not known yet."""
    stay = itinerary.places.get(ACCOMMODATION)
    if stay is None:
        return None
    name = (stay.get("info") or {}).get("name") or "Unterkunft"
    return {"label": name, "latitude": stay["latitude"], "longitude": stay["longitude"]}


def chain(itinerary: Itinerary, date: str) -> tuple[list[tuple[int, dict, dict]], list[dict]]:
    """The entries of a day that ways can be planned for, and those that are left out.

    The first list holds (index in the day, entry, point) in the order of the day.
    """
    stops, left_out = [], []
    for index, item in enumerate(itinerary.day_items(date)):
        point = point_of(item)
        if item.get("start") and point:
            stops.append((index, item, point))
        else:
            left_out.append(item)
    return stops, left_out


def _metres(first: dict, second: dict) -> float:
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (first["latitude"], first["longitude"], second["latitude"], second["longitude"])
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def _minutes_between(earlier: str, later: str) -> int:
    """Minutes from one "HH:MM" to another on the same day (negative if `later` is earlier)."""
    first = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(earlier))
    second = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(later))
    return round((second - first).total_seconds() / 60)


def jobs(itinerary: Itinerary, date: str) -> list[dict]:
    """What has to be asked from the planner for one day, in the order of the day."""
    main = itinerary.routes.get(MAIN)
    if main is None:
        return []
    # Times of the entries are local times at the destination: use its UTC offset.
    offset = main["arrival"][19:] or "+00:00"
    stops, _ = chain(itinerary, date)
    if not stops:
        return []
    home = stay_point(itinerary)
    from_home = home if itinerary.at_stay(date, "start") else None
    to_home = home if itinerary.at_stay(date, "end") else None

    def moment(clock: str) -> str:
        return f"{date}T{clock}:00{offset}"

    wanted = []
    index, first, point = stops[0]
    if from_home:
        wanted.append({
            "origin": from_home, "destination": point, "arrive_by": moment(first["start"]),
            "position": index, "free_from": None,
        })
    for (_, before, start), (index, after, end) in zip(stops, stops[1:]):
        wanted.append({
            "origin": start, "destination": end, "arrive_by": moment(after["start"]),
            "position": index, "free_from": before.get("end") or before["start"],
        })
    _, last, point = stops[-1]
    if to_home:
        wanted.append({
            "origin": point, "destination": to_home, "depart_after": moment(last.get("end") or last["start"]),
            "position": None, "free_from": None,
        })
    return [job for job in wanted if _metres(job["origin"], job["destination"]) > SAME_PLACE_METRES]


def next_door(itinerary: Itinerary, date: str) -> list[str]:
    """The entries the day starts or ends with that lie next to the accommodation.

    No way is planned between them and the accommodation; the answer says so.
    """
    stops, _ = chain(itinerary, date)
    home = stay_point(itinerary)
    if not stops or home is None:
        return []
    names = []
    for end, (_, item, point) in (("start", stops[0]), ("end", stops[-1])):
        near = _metres(home, point) <= SAME_PLACE_METRES
        if near and itinerary.at_stay(date, end) and item["title"] not in names:
            names.append(item["title"])
    return names


def plan(itinerary: Itinerary, date: str, planner) -> bool:
    """Plan the ways of one day again. False if the planner could not be reached.

    In that case nothing is stored for the day, so the next message tries again.
    """
    itinerary.day_ways.pop(date, None)
    wanted = jobs(itinerary, date)
    if not wanted:
        return True

    def ask(job: dict) -> dict:
        route, _ = planner.local_routes(
            job["origin"], job["destination"], arrive_by=job.get("arrive_by"),
            depart_after=job.get("depart_after"), mode="auto",
        )
        return route

    try:
        if len(wanted) == 1:
            answers = [ask(wanted[0])]
        else:
            with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(wanted))) as pool:
                answers = list(pool.map(ask, wanted))
    except PlannerUnavailable:
        return False

    ways = []
    for job, answer in zip(wanted, answers):
        way = local_route(DAY, answer.get("mode") or "transit", answer)
        conflict = None
        if job["free_from"]:
            # The way has to start before the entry before it is over.
            early = _minutes_between(way["departure"][11:16], job["free_from"])
            conflict = early if early > 0 else None
        ways.append({
            **way,
            "date": date,
            "position": job["position"],
            "from": job["origin"]["label"],
            "to": job["destination"]["label"],
            "conflict_minutes": conflict,
        })
    itinerary.day_ways[date] = ways
    return True


def plan_missing(itinerary: Itinerary, planner) -> list[str]:
    """Plan the ways of every day that has entries but no ways yet.

    Returns the days whose ways could not be planned because the planner did
    not answer. Days without anything to plan cost no request.
    """
    failed = []
    for date in sorted({item["date"] for item in itinerary.items}):
        if date not in itinerary.day_ways and not plan(itinerary, date, planner):
            failed.append(date)
    # Ways of days that have no entries any more.
    for date in [date for date in itinerary.day_ways if not itinerary.day_items(date)]:
        del itinerary.day_ways[date]
    return failed
