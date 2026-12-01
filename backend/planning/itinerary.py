"""The trip from door to door: places, routes and legs of one planning session.

The agent works on an `Itinerary` in memory, the same way it works on the trip
state: `load_itinerary` reads it, the agent changes it, `save_itinerary` writes
it back. Nothing here talks to an LLM or to the Journey Planner.

    places   home, accommodation                      (model Place)
    items    what the user does on the days there     (model DayItem)
    routes   access -> main -> egress, return         (model Route)
    legs     the sections of one route                (model Leg)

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
"""

import copy
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from planning.models import DayItem, Leg, Place, PlanningSession, Route

ACCESS, MAIN, EGRESS, RETURN = "access", "main", "egress", "return"
# Order of a trip; also the order in the API.
KINDS = (ACCESS, MAIN, EGRESS, RETURN)
HOME, ACCOMMODATION = "home", "accommodation"
MODES = ("transit", "taxi", "car")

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
    modes: dict[str, str] = field(default_factory=lambda: {ACCESS: "transit", EGRESS: "transit"})
    #: The ways to choose from, per kind (access, egress); the best by public transport first.
    options: dict[str, list[dict]] = field(default_factory=dict)
    #: The entries of the days of the stay, ordered by day and time:
    #: {"date", "start", "end", "kind", "title", "place"}; times are "HH:MM" or None.
    items: list[dict] = field(default_factory=list)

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
        return True

    def mark_dependents_stale(self) -> None:
        for kind in (ACCESS, EGRESS):
            self.options.pop(kind, None)
            if kind in self.routes:
                self.routes[kind]["state"] = "stale"

    def set_place(self, role: str, address: str, point: dict) -> None:
        self.places[role] = {
            "role": role,
            "address": address,
            "label": point.get("label") or address,
            "latitude": point["latitude"],
            "longitude": point["longitude"],
            "source": point.get("source") or "",
        }
        kind = ACCESS if role == HOME else EGRESS
        self.options.pop(kind, None)
        if kind in self.routes:
            self.routes[kind]["state"] = "stale"

    def drop_place(self, role: str) -> None:
        kind = ACCESS if role == HOME else EGRESS
        self.places.pop(role, None)
        self.routes.pop(kind, None)
        self.options.pop(kind, None)

    def set_route(self, kind: str, route: dict, options: list[dict]) -> None:
        """A freshly planned way, with the other ways the user could take instead."""
        self.routes[kind] = route
        self.options[kind] = options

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
        return item

    def clear_routes(self) -> None:
        """A new search: the old choice no longer belongs to the results."""
        self.routes.clear()
        self.options.clear()

    # -- questions -------------------------------------------------------

    def needs_planning(self, kind: str) -> bool:
        """Whether the way to (or from) the airport can and must be planned now."""
        role = HOME if kind == ACCESS else ACCOMMODATION
        route = self.routes.get(kind)
        return (
            MAIN in self.routes
            and role in self.places
            and (route is None or route["state"] == "stale")
        )

    def hub(self, kind: str) -> dict:
        """The airport the way to (access) or from (egress) the flight ends at."""
        legs = self.routes[MAIN]["legs"]
        return legs[0]["origin"] if kind == ACCESS else legs[-1]["destination"]

    def deadline(self, kind: str) -> str:
        """Be at the airport by then (access), or leave it then at the earliest (egress)."""
        main = self.routes[MAIN]
        if kind == ACCESS:
            return shift(main["departure"], -AIRPORT_BUFFER_MINUTES)
        return shift(main["arrival"], ARRIVAL_BUFFER_MINUTES)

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
            "options": {kind: self.options.get(kind, []) for kind in (ACCESS, EGRESS)},
            "items": list(self.items),
            "airport_buffer_minutes": AIRPORT_BUFFER_MINUTES,
            "total_price": total_price(routes, travelers),
        }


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
    for kind, mode in ((ACCESS, session.access_mode), (EGRESS, session.egress_mode)):
        if mode in MODES:
            itinerary.modes[kind] = mode
        offered = (session.way_options or {}).get(kind)
        if isinstance(offered, list) and offered:
            itinerary.options[kind] = offered
    for place in session.places.all():
        itinerary.places[place.role] = {
            "role": place.role,
            "address": place.address,
            "label": place.label,
            "latitude": place.latitude,
            "longitude": place.longitude,
            "source": place.data_source,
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
    session.access_mode = itinerary.modes[ACCESS]
    session.egress_mode = itinerary.modes[EGRESS]
    session.way_options = itinerary.options
    session.save(update_fields=["access_mode", "egress_mode", "way_options"])

    session.places.all().delete()
    Place.objects.bulk_create(
        Place(
            session=session, role=role, address=place["address"][:200], label=place["label"][:300],
            latitude=place["latitude"], longitude=place["longitude"],
            data_source=place.get("source") or "",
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
    main_row = None
    # The flight first, so the ways to and from the airport can point to it.
    for kind in (MAIN, RETURN, ACCESS, EGRESS):
        route = itinerary.routes.get(kind)
        if route is None:
            continue
        price = route.get("price") or {}
        row = Route.objects.create(
            session=session,
            kind=kind,
            state=route["state"],
            depends_on=main_row if kind in (ACCESS, EGRESS) else None,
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
        if kind == MAIN:
            main_row = row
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
