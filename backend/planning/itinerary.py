"""The trip from door to door: places, routes and legs of one planning session.

The agent works on an `Itinerary` in memory, the same way it works on the trip
state: `load_itinerary` reads it, the agent changes it, `save_itinerary` writes
it back. Nothing here talks to an LLM or to the Journey Planner.

    places   home, accommodation                      (model Place)
    items    what the user does on the days there     (model DayItem)
    routes   access -> main -> egress                 (model Route)
             return_access -> return -> return_egress
    legs     the sections of one route                (model Leg)
    day_ways the ways between the entries of a day    (JSON on the session)

A route in memory and in the API looks like this:

    {"kind": "access", "state": "chosen", "mode": "transit", "journey_id": None,
     "is_estimate": False, "source": "transitous", "transfers": 1, "walk_minutes": 10,
     "price": None, "is_price_estimate": False, "booking_url": None,
     "departure": "2026-12-13T08:31:00+01:00", "arrival": "…", "duration_minutes": 48,
     "legs": [{"mode": "walk", "vehicle": None,
               "origin": {"name", "code", "latitude", "longitude"}, "destination": {…},
               "departure", "arrival", "operator", "number", "distance_km", "geometry"}]}

All times are local ISO strings with their UTC offset, exactly as the data
source delivered them.

For the ways to and from the airport the Journey Planner offers several
`options` (up to three by public transport, and a taxi). One of them is the
route of the trip; the others are kept so the user can switch without a new
request to the planner.

A way of a day (`day_ways[date]`) is a route of the kind "day" with four more
keys: `date`, `position` (the index of the entry of that day it leads to, or
None for the way back to the accommodation), `from` and `to` (names), and
`conflict_minutes` (how many minutes it would have to start before the entry
before it ends; None if it fits).

Whether a day starts and ends at the accommodation is not assumed: the user
says so (`day_ends`), see `Itinerary.at_stay`.
"""

import copy
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from planning.models import DayItem, Leg, Place, PlanningSession, Route

ACCESS, MAIN, EGRESS, RETURN = "access", "main", "egress", "return"
RETURN_ACCESS, RETURN_EGRESS = "return_access", "return_egress"
DAY = "day"
# Order of a trip; also the order in the API.
KINDS = (ACCESS, MAIN, EGRESS, RETURN_ACCESS, RETURN, RETURN_EGRESS)
HOME, ACCOMMODATION = "home", "accommodation"
#: The two ends of a day of the stay.
DAY_ENDS = ("start", "end")
MODES = ("transit", "taxi", "car", "walk")
# The ways to and from an airport, in the order of the trip:
# way -> (the place at its other end, the flight it hangs on, whether it leads to the airport).
WAYS = {
    ACCESS: (HOME, MAIN, True),
    EGRESS: (ACCOMMODATION, MAIN, False),
    RETURN_ACCESS: (ACCOMMODATION, RETURN, True),
    RETURN_EGRESS: (HOME, RETURN, False),
}

# Be at the airport this long before the flight leaves.
AIRPORT_BUFFER_MINUTES = 120
# From landing to leaving the airport (walk to the exit, luggage).
ARRIVAL_BUFFER_MINUTES = 30


def shift(iso: str, minutes: int) -> str:
    """Move a local ISO time by minutes and keep its offset."""
    moment = datetime.datetime.fromisoformat(iso) + datetime.timedelta(minutes=minutes)
    return moment.isoformat()


def _minutes(start: str, end: str) -> int:
    delta = datetime.datetime.fromisoformat(end) - datetime.datetime.fromisoformat(start)
    return round(delta.total_seconds() / 60)


def _shape(legs: list[dict]) -> dict:
    """How many changes a route has and how long the traveller walks."""
    rides = [leg for leg in legs if leg["mode"] != "walk"]
    return {
        "transfers": max(0, len(rides) - 1),
        "walk_minutes": sum(
            _minutes(leg["departure"], leg["arrival"]) for leg in legs if leg["mode"] == "walk"
        ),
    }


def _stop(stop: dict | None, fallback_name: str) -> dict:
    stop = stop or {}
    coordinates = stop.get("coordinates") or {}
    return {
        "name": stop.get("name") or fallback_name,
        "code": stop.get("code"),
        "latitude": coordinates.get("latitude"),
        "longitude": coordinates.get("longitude"),
    }


def flight_route(kind: str, part: dict, journey_id: str) -> dict | None:
    """A connection of the search result (or its way back) as a route.

    None if the legs carry no coordinates: such a connection cannot be shown
    on the map and no way to the airport can be planned for it.
    """
    legs = []
    for leg in part["legs"]:
        origin = _stop(leg.get("origin_stop"), leg["origin"])
        destination = _stop(leg.get("destination_stop"), leg["destination"])
        if None in (origin["latitude"], origin["longitude"],
                    destination["latitude"], destination["longitude"]):
            return None
        legs.append({
            "mode": "flight",
            "vehicle": None,
            "origin": origin,
            "destination": destination,
            "departure": leg["departure"],
            "arrival": leg["arrival"],
            "operator": leg.get("carrier"),
            "number": leg.get("number"),
            "distance_km": None,
            "geometry": [],
        })
    if not legs:
        return None
    offers = part.get("offers") or []
    offer = offers[0] if offers else {}
    return {
        "kind": kind,
        "state": "chosen",
        "mode": "flight",
        "journey_id": journey_id,
        "is_estimate": False,
        "source": offer.get("provider") or "",
        "price": part.get("price"),
        "is_price_estimate": bool(offer.get("is_price_estimate")),
        "booking_url": offer.get("booking_url"),
        "departure": legs[0]["departure"],
        "arrival": legs[-1]["arrival"],
        "duration_minutes": part.get("duration_minutes")
        or _minutes(legs[0]["departure"], legs[-1]["arrival"]),
        **_shape(legs),
        "legs": legs,
    }


def local_route(kind: str, mode: str, answer: dict) -> dict:
    """A way from the Journey Planner (POST /local-route) as a route."""
    legs = [
        {
            "mode": leg["mode"],
            "vehicle": leg.get("vehicle"),
            "origin": {**leg["origin"], "code": None},
            "destination": {**leg["destination"], "code": None},
            "departure": leg["departure"],
            "arrival": leg["arrival"],
            "operator": leg.get("operator"),
            "number": leg.get("line"),
            "distance_km": leg.get("distance_km"),
            "geometry": leg.get("geometry") or [],
        }
        for leg in answer["legs"]
    ]
    priced = [leg for leg in answer["legs"] if leg.get("price")]
    return {
        "kind": kind,
        "state": "chosen",
        "mode": mode,
        "journey_id": None,
        "is_estimate": bool(answer.get("is_estimate")),
        "source": answer.get("source") or "",
        # Only a taxi has a price so far, and it is one leg.
        "price": priced[0]["price"] if len(priced) == 1 else None,
        "is_price_estimate": any(leg.get("is_price_estimate") for leg in priced),
        "booking_url": None,
        "departure": answer["departure"],
        "arrival": answer["arrival"],
        "duration_minutes": answer["duration_minutes"],
        **_shape(legs),
        "legs": legs,
    }


@dataclass
class Itinerary:
    places: dict[str, dict] = field(default_factory=dict)
    routes: dict[str, dict] = field(default_factory=dict)
    modes: dict[str, str] = field(default_factory=lambda: dict.fromkeys(WAYS, "transit"))
    #: The ways to choose from, per way (access, egress, …); the best by public transport first.
    options: dict[str, list[dict]] = field(default_factory=dict)
    #: The entries of the days of the stay, ordered by day and time:
    #: {"date", "start", "end", "kind", "title", "place"}; times are "HH:MM" or None.
    items: list[dict] = field(default_factory=list)
    #: The ways between the entries of a day, per date; see the module text.
    day_ways: dict[str, list[dict]] = field(default_factory=dict)
    #: The entry the agent just asked the time for, {"date", "title"}, or None.
    #: It is the open question of exactly one turn (agent/day_plan.py).
    awaiting_time: dict | None = None
    #: The day the last reply was about, or None. Like `awaiting_time` it holds
    #: for one turn: the next message is about that day unless it names another.
    talk_day: str | None = None
    #: What the last reply asked for when the LLM leads (agent/conversation.py), one turn long.
    asked_topic: str | None = None
    #: A place picked from a list without a day, waiting for the day; one turn long.
    awaiting_pick: dict | None = None
    #: Topics the user does not want to be asked about again: {"accommodation": "declined"}.
    topic_notes: dict = field(default_factory=dict)
    #: Where a day starts and ends, as the user said: {date: {"start": "stay", "end": "open"}}.
    day_ends: dict[str, dict] = field(default_factory=dict)

    # -- changes ---------------------------------------------------------

    def choose_main(self, journey: dict) -> bool:
        """Take a connection of the search result as the flight of the trip.

        The ways to and from the airport hang on the flight times, so they are
        marked stale. False if the connection has no coordinates.
        """
        main = flight_route(MAIN, journey, journey["id"])
        if main is None:
            return False
        self.routes[MAIN] = main
        self.routes.pop(RETURN, None)
        if journey.get("inbound"):
            back = flight_route(RETURN, journey["inbound"], journey["id"])
            if back is not None:
                self.routes[RETURN] = back
        self.mark_dependents_stale()
        if RETURN not in self.routes:
            # One way only: there is no way back to plan.
            for kind in (RETURN_ACCESS, RETURN_EGRESS):
                self.routes.pop(kind, None)
        return True

    def mark_dependents_stale(self) -> None:
        for kind in WAYS:
            self.options.pop(kind, None)
            if kind in self.routes:
                self.routes[kind]["state"] = "stale"

    def set_place(self, role: str, address: str, point: dict, info: dict | None = None) -> None:
        self.places[role] = {
            "role": role,
            "address": address,
            "label": point.get("label") or address,
            "latitude": point["latitude"],
            "longitude": point["longitude"],
            "source": point.get("source") or "",
            "info": info or {},
        }
        for kind in ways_of(role):
            self.options.pop(kind, None)
            if kind in self.routes:
                self.routes[kind]["state"] = "stale"
            if self.modes[kind] == "walk":
                # Walking fitted the old place; for the new one the planner decides again.
                self.modes[kind] = "transit"
        if role == ACCOMMODATION:
            # Days can start and end at the accommodation.
            self.day_ways.clear()

    def drop_place(self, role: str) -> None:
        self.places.pop(role, None)
        for kind in ways_of(role):
            self.routes.pop(kind, None)
            self.options.pop(kind, None)
        if role == ACCOMMODATION:
            self.day_ways.clear()

    def set_route(self, kind: str, route: dict, options: list[dict]) -> None:
        """A freshly planned way, with the other ways the user could take instead."""
        self.routes[kind] = route
        self.options[kind] = options
        if route["mode"] == "walk":
            # The planner chose the walk because it is short: remember it, so
            # that "lieber mit der Bahn" is a change and not what is planned anyway.
            self.modes[kind] = "walk"

    def set_mode(self, kind: str, mode: str) -> bool:
        """True if the means of transport for this way changed.

        If the planner already offered a way by this means, it becomes the
        route at once; otherwise the route is stale and planned again.
        """
        if mode not in MODES or self.modes[kind] == mode:
            return False
        self.modes[kind] = mode
        offered = next((option for option in self.options.get(kind, []) if option["mode"] == mode), None)
        if offered is not None:
            self.routes[kind] = copy.deepcopy(offered)
        elif kind in self.routes:
            self.routes[kind]["state"] = "stale"
        return True

    def transit_options(self, kind: str) -> list[dict]:
        """The ways by public transport, numbered from 1 in the chat."""
        return [option for option in self.options.get(kind, []) if option["mode"] == "transit"]

    def choose_option(self, kind: str, number: int) -> bool:
        """Take way number `number` by public transport; False if there is no such way."""
        offered = self.transit_options(kind)
        if not 1 <= number <= len(offered):
            return False
        self.routes[kind] = copy.deepcopy(offered[number - 1])
        self.modes[kind] = "transit"
        return True

    def add_item(self, item: dict) -> dict:
        """Put an entry into its day. The same place on the same day is replaced, not doubled."""
        place_id = (item.get("place") or {}).get("id")
        self.items = [
            other for other in self.items
            if not (other["date"] == item["date"] and (
                (place_id and (other.get("place") or {}).get("id") == place_id)
                or (not place_id and other["kind"] == item["kind"] and other["title"] == item["title"])
            ))
        ]
        self.items.append(item)
        # Entries without a time come last in their day.
        self.items.sort(key=lambda entry: (entry["date"], entry.get("start") or "99:99"))
        self.day_ways.pop(item["date"], None)
        return item

    def remove_item(self, item: dict) -> None:
        """Take an entry out of its day; the ways of that day no longer fit."""
        self.items = [other for other in self.items if other is not item]
        self.day_ways.pop(item["date"], None)

    def day_items(self, date: str) -> list[dict]:
        """The entries of one day, in the order of the plan."""
        return [item for item in self.items if item["date"] == date]

    def set_day_end(self, date: str, end: str, value: str) -> None:
        """Say where a day starts ("start") or ends ("end"): "stay" or "open". Its ways no longer fit."""
        assert end in DAY_ENDS and value in ("stay", "open")
        self.day_ends.setdefault(date, {})[end] = value
        self.day_ways.pop(date, None)

    def at_stay(self, date: str, end: str) -> bool:
        """Whether a day starts ("start") or ends ("end") at the accommodation.

        Only if the user said so. Two things need no saying: the day of the
        arrival starts there (the way from the airport ends there), and the day
        of the flight home ends there (the way to the airport starts there).
        """
        if ACCOMMODATION not in self.places:
            return False
        said = (self.day_ends.get(date) or {}).get(end)
        if said in ("stay", "open"):
            return said == "stay"
        days = self.stay()
        if days is None:
            return False
        return date == (days[0] if end == "start" else days[1])

    def clear_routes(self) -> None:
        """A new search: the old choice no longer belongs to the results."""
        self.routes.clear()
        self.options.clear()

    # -- questions -------------------------------------------------------

    def needs_planning(self, kind: str) -> bool:
        """Whether the way to (or from) the airport can and must be planned now."""
        role, flight, _ = WAYS[kind]
        route = self.routes.get(kind)
        return (
            flight in self.routes
            and role in self.places
            and (route is None or route["state"] == "stale")
        )

    def hub(self, kind: str) -> dict:
        """The airport a way leads to (access, return_access) or starts at (egress, return_egress)."""
        _, flight, to_airport = WAYS[kind]
        legs = self.routes[flight]["legs"]
        return legs[0]["origin"] if to_airport else legs[-1]["destination"]

    def deadline(self, kind: str) -> str:
        """Be at the airport by then (ways to it), or leave it then at the earliest (ways from it)."""
        _, flight, to_airport = WAYS[kind]
        if to_airport:
            return shift(self.routes[flight]["departure"], -AIRPORT_BUFFER_MINUTES)
        return shift(self.routes[flight]["arrival"], ARRIVAL_BUFFER_MINUTES)

    def stay(self) -> tuple[str, str | None] | None:
        """First and last day at the destination (the last is None for a one-way trip)."""
        main = self.routes.get(MAIN)
        if main is None:
            return None
        back = self.routes.get(RETURN)
        return main["arrival"][:10], back["departure"][:10] if back else None

    # -- output ----------------------------------------------------------

    def to_dict(self, travelers: int | None = None) -> dict:
        """The trip for the API: GET …/itinerary/."""
        routes = [self.routes[kind] for kind in KINDS if kind in self.routes]
        main = self.routes.get(MAIN)
        title = None
        if main:
            title = f"{main['legs'][0]['origin']['name']} → {main['legs'][-1]['destination']['name']}"
        return {
            "status": "planned" if main else "empty",
            "title": title,
            "places": {role: self.places.get(role) for role in (HOME, ACCOMMODATION)},
            "modes": dict(self.modes),
            "routes": routes,
            "options": {kind: self.options.get(kind, []) for kind in WAYS},
            "items": list(self.items),
            "day_ways": {date: ways for date, ways in sorted(self.day_ways.items()) if ways},
            # For every day with entries: whether it starts and ends at the accommodation.
            "day_ends": {
                date: {end: "stay" if self.at_stay(date, end) else "open" for end in DAY_ENDS}
                for date in sorted({item["date"] for item in self.items})
            },
            "airport_buffer_minutes": AIRPORT_BUFFER_MINUTES,
            "total_price": total_price(routes, travelers),
        }


def ways_of(role: str) -> list[str]:
    """The ways that start or end at this place (home or accommodation)."""
    return [kind for kind, (place, _, _) in WAYS.items() if place == role]


def total_price(routes: list[dict], travelers: int | None) -> dict | None:
    """Everything that has a price, for the whole group.

    `unpriced` names the routes without a price (public transport has no
    fares yet), so nobody takes the sum for the full cost of the trip.
    """
    priced = [route for route in routes if route["state"] == "chosen" and route.get("price")]
    if not priced:
        return None
    total = Decimal("0")
    for route in priced:
        amount = Decimal(str(route["price"]["amount"]))
        if route["price"].get("basis") == "per_person":
            amount *= travelers or 1
        total += amount
    return {
        "amount": float(total),
        "currency": priced[0]["price"]["currency"],
        "basis": "trip_total",
        "is_estimate": any(route["is_price_estimate"] for route in priced),
        "unpriced": [route["kind"] for route in routes if not route.get("price")],
    }


# -- database ---------------------------------------------------------------


def _moment(iso: str) -> tuple[datetime.datetime, int]:
    moment = datetime.datetime.fromisoformat(iso)
    offset = moment.utcoffset() or datetime.timedelta()
    return moment, int(offset.total_seconds() // 60)


def _iso(moment: datetime.datetime, offset: int) -> str:
    zone = datetime.timezone(datetime.timedelta(minutes=offset))
    return moment.astimezone(zone).isoformat()


def load_itinerary(session: PlanningSession) -> Itinerary:
    itinerary = Itinerary()
    for kind in WAYS:
        mode = getattr(session, f"{kind}_mode")
        if mode in MODES:
            itinerary.modes[kind] = mode
        offered = (session.way_options or {}).get(kind)
        if isinstance(offered, list) and offered:
            itinerary.options[kind] = offered
    if isinstance(session.day_ways, dict):
        itinerary.day_ways = {
            date: ways for date, ways in session.day_ways.items() if isinstance(ways, list) and ways
        }
    if isinstance(session.awaiting_time, dict) and {"date", "title"} <= set(session.awaiting_time):
        itinerary.awaiting_time = dict(session.awaiting_time)
    itinerary.talk_day = session.talk_day or None
    itinerary.asked_topic = session.asked_topic or None
    if isinstance(session.awaiting_pick, dict) and isinstance(session.awaiting_pick.get("place"), dict):
        itinerary.awaiting_pick = dict(session.awaiting_pick)
    if isinstance(session.topic_notes, dict):
        itinerary.topic_notes = dict(session.topic_notes)
    if isinstance(session.day_ends, dict):
        itinerary.day_ends = {
            date: {end: value for end, value in ends.items() if end in DAY_ENDS and value in ("stay", "open")}
            for date, ends in session.day_ends.items() if isinstance(ends, dict)
        }
    for place in session.places.all():
        itinerary.places[place.role] = {
            "role": place.role,
            "address": place.address,
            "label": place.label,
            "latitude": place.latitude,
            "longitude": place.longitude,
            "source": place.data_source,
            "info": place.info or {},
        }
    for item in session.day_items.all():
        itinerary.items.append({
            "date": item.date.isoformat(),
            "start": item.start.strftime("%H:%M") if item.start else None,
            "end": item.end.strftime("%H:%M") if item.end else None,
            "kind": item.kind,
            "title": item.title,
            "place": item.place,
        })
    itinerary.items.sort(key=lambda entry: (entry["date"], entry.get("start") or "99:99"))
    for route in session.routes.prefetch_related("legs"):
        legs = [
            {
                "mode": leg.mode,
                "vehicle": leg.vehicle or None,
                "origin": {
                    "name": leg.origin_name, "code": leg.origin_code or None,
                    "latitude": leg.origin_latitude, "longitude": leg.origin_longitude,
                },
                "destination": {
                    "name": leg.destination_name, "code": leg.destination_code or None,
                    "latitude": leg.destination_latitude, "longitude": leg.destination_longitude,
                },
                "departure": _iso(leg.departure_at, leg.departure_offset),
                "arrival": _iso(leg.arrival_at, leg.arrival_offset),
                "operator": leg.operator or None,
                "number": leg.number or None,
                "distance_km": leg.distance_km,
                "geometry": leg.geometry,
            }
            for leg in route.legs.all()
        ]
        if not legs:
            continue
        price = None
        if route.price_amount is not None:
            price = {
                "amount": float(route.price_amount),
                "currency": route.price_currency,
                "basis": route.price_basis,
            }
        itinerary.routes[route.kind] = {
            "kind": route.kind,
            "state": route.state,
            "mode": route.mode,
            "journey_id": route.journey_id or None,
            "is_estimate": route.is_estimate,
            "source": route.data_source,
            "price": price,
            "is_price_estimate": route.price_source == "estimate",
            "booking_url": route.booking_url or None,
            "departure": legs[0]["departure"],
            "arrival": legs[-1]["arrival"],
            "duration_minutes": _minutes(legs[0]["departure"], legs[-1]["arrival"]),
            **_shape(legs),
            "legs": legs,
        }
    return itinerary


@transaction.atomic
def save_itinerary(session: PlanningSession, itinerary: Itinerary) -> None:
    """Write the trip back. It is small, so it is replaced as a whole."""
    for kind in WAYS:
        setattr(session, f"{kind}_mode", itinerary.modes[kind])
    session.way_options = itinerary.options
    session.day_ways = itinerary.day_ways
    session.awaiting_time = itinerary.awaiting_time
    session.talk_day = itinerary.talk_day or ""
    session.asked_topic = itinerary.asked_topic or ""
    session.awaiting_pick = itinerary.awaiting_pick
    session.topic_notes = itinerary.topic_notes
    session.day_ends = itinerary.day_ends
    session.save(update_fields=[
        *(f"{kind}_mode" for kind in WAYS), "way_options", "day_ways", "awaiting_time", "talk_day",
        "asked_topic", "awaiting_pick", "topic_notes", "day_ends",
    ])

    session.places.all().delete()
    Place.objects.bulk_create(
        Place(
            session=session, role=role, address=place["address"][:200], label=place["label"][:300],
            latitude=place["latitude"], longitude=place["longitude"],
            data_source=place.get("source") or "", info=place.get("info") or {},
        )
        for role, place in itinerary.places.items()
    )

    session.day_items.all().delete()
    DayItem.objects.bulk_create(
        DayItem(
            session=session, date=item["date"], start=item.get("start"), end=item.get("end"),
            kind=item["kind"], title=item["title"][:200], place=item.get("place") or {},
        )
        for item in itinerary.items
    )

    session.routes.all().delete()
    flights: dict[str, Route] = {}
    # The flights first, so the ways to and from the airport can point to theirs.
    for kind in (MAIN, RETURN, *WAYS):
        route = itinerary.routes.get(kind)
        if route is None:
            continue
        price = route.get("price") or {}
        row = Route.objects.create(
            session=session,
            kind=kind,
            state=route["state"],
            depends_on=flights.get(WAYS[kind][1]) if kind in WAYS else None,
            mode=route["mode"],
            journey_id=route.get("journey_id") or "",
            is_estimate=route["is_estimate"],
            data_source=route.get("source") or "",
            price_amount=Decimal(str(price["amount"])) if price else None,
            price_currency=price.get("currency", ""),
            price_basis=price.get("basis", ""),
            price_source=("estimate" if route["is_price_estimate"] else "service") if price else "",
            booking_url=route.get("booking_url") or "",
        )
        if kind in (MAIN, RETURN):
            flights[kind] = row
        legs = []
        for position, leg in enumerate(route["legs"]):
            departure, departure_offset = _moment(leg["departure"])
            arrival, arrival_offset = _moment(leg["arrival"])
            legs.append(Leg(
                route=row, position=position, mode=leg["mode"], vehicle=leg.get("vehicle") or "",
                origin_name=leg["origin"]["name"][:300], origin_code=leg["origin"].get("code") or "",
                origin_latitude=leg["origin"]["latitude"], origin_longitude=leg["origin"]["longitude"],
                destination_name=leg["destination"]["name"][:300],
                destination_code=leg["destination"].get("code") or "",
                destination_latitude=leg["destination"]["latitude"],
                destination_longitude=leg["destination"]["longitude"],
                departure_at=departure, departure_offset=departure_offset,
                arrival_at=arrival, arrival_offset=arrival_offset,
                operator=(leg.get("operator") or "")[:100], number=(leg.get("number") or "")[:30],
                distance_km=leg.get("distance_km"), geometry=leg.get("geometry") or [],
            ))
        Leg.objects.bulk_create(legs)
