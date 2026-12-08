"""Door to door: one trip from the flights and the ways to and from the airports.

The route calculator for a whole trip (POST /trip). It takes one flight
option as /plan answers it (one-way or with `inbound`), the home address and
the place to stay, and adds the ways around the flights:

    home ──access──▶ airport ══outbound══▶ airport ──egress──▶ stay
    stay ──return_access──▶ airport ══inbound══▶ airport ──return_egress──▶ home

The traveller is at the airport AIRPORT_BUFFER_MINUTES before departure and
leaves it ARRIVAL_BUFFER_MINUTES after landing, as in the guided chat
(backend/planning/itinerary.py). Each way is the one the planner would plan
(`default_option`), or the mode asked for.

Nothing here is invented: a part without data is listed in `missing`, a
price that is not known stays unknown, an estimate says so, and demo flights
are named. The costs add up what is known; the budget check says "unknown"
as long as a part has no price.
"""

import datetime

from components.cities import terminal
from components.flights import is_demo
from components.geo import Point
from planner.local_ways import default_option

AIRPORT_BUFFER_MINUTES = 120
ARRIVAL_BUFFER_MINUTES = 30
WAY_MODES = ("auto", "transit", "taxi", "walk")

LABELS = {
    "access": "Weg zum Flughafen",
    "outbound": "Hinflug",
    "egress": "Weg vom Flughafen zur Unterkunft",
    "stay": "Unterkunft",
    "return_access": "Weg von der Unterkunft zum Flughafen",
    "inbound": "Rückflug",
    "return_egress": "Weg vom Flughafen nach Hause",
}


def door_to_door(
    journey: dict, *, router, travelers: int, home: dict | None = None, stay: dict | None = None,
    stay_price: dict | None = None, budget: dict | None = None, ways: dict | None = None,
) -> dict:
    """The trip in travel order, with what is missing, the costs and the budget check."""
    ways = ways or {}
    inbound = journey.get("inbound")
    outbound = {key: value for key, value in journey.items() if key != "inbound"}
    parts, missing = [], []

    def way(kind, origin, destination, **time):
        if origin is None or destination is None:
            # One end is always an airport: what is missing is the home or the stay.
            reason = "no_home" if kind in ("access", "return_egress") else "no_stay"
            missing.append({"kind": kind, "label": LABELS[kind], "reason": reason})
            return
        route = _way(router, origin, destination, ways.get(kind, "auto"), **time)
        parts.append(_part(kind, route=route, price=_route_price(route, travelers),
                           is_estimate=route["is_estimate"], source=route["source"]))

    first, last = _first_stop(outbound), _last_stop(outbound)
    way("access", home, first, arrive_by=_shift(outbound["legs"][0]["departure"], -AIRPORT_BUFFER_MINUTES))
    parts.append(_flight_part("outbound", outbound, travelers))
    way("egress", last, stay, depart_after=_shift(outbound["legs"][-1]["arrival"], ARRIVAL_BUFFER_MINUTES))

    nights = None
    if inbound:
        nights = (_date(inbound["legs"][0]["departure"]) - _date(outbound["legs"][-1]["arrival"])).days
    if stay is not None:
        parts.append(_part("stay", place=stay, nights=nights, price=_stay_price(stay_price, nights, travelers),
                           is_estimate=False, source=stay.get("source")))
    else:
        missing.append({"kind": "stay", "label": LABELS["stay"], "reason": "no_stay"})

    if inbound:
        way("return_access", stay, _first_stop(inbound),
            arrive_by=_shift(inbound["legs"][0]["departure"], -AIRPORT_BUFFER_MINUTES))
        parts.append(_flight_part("inbound", inbound, travelers))
        way("return_egress", _last_stop(inbound), home,
            depart_after=_shift(inbound["legs"][-1]["arrival"], ARRIVAL_BUFFER_MINUTES))

    costs = _costs(parts)
    moving = [part.get("route") or part["flight"] for part in parts if part["kind"] != "stay"]
    return {
        "status": "complete" if not missing else "incomplete",
        "parts": parts,
        "missing": missing,
        "costs": costs,
        "budget": _budget(costs, budget, travelers),
        "flags": {
            "estimates": [part["kind"] for part in parts if part["is_estimate"]],
            "demo_data": [part["kind"] for part in parts if part.get("demo_data")],
            "unpriced": costs["unpriced"],
        },
        "rules": {"airport_buffer_minutes": AIRPORT_BUFFER_MINUTES, "arrival_buffer_minutes": ARRIVAL_BUFFER_MINUTES},
        "departure": moving[0]["departure"],
        "arrival": moving[-1]["arrival"],
    }


def _way(router, origin, destination, mode: str, *, arrive_by=None, depart_after=None) -> dict:
    times = {"arrive_by": arrive_by, "depart_after": depart_after}
    if mode in ("taxi", "walk"):
        return router.estimate(origin, destination, mode=mode, **times)
    options = router.options(origin, destination, **times)
    if mode == "transit":
        rides = [option for option in options if option["mode"] == "transit"]
        if rides:
            return rides[0]
    return default_option(options)


def _part(kind: str, **fields) -> dict:
    return {"kind": kind, "label": LABELS[kind], **fields}


def _flight_part(kind: str, flight: dict, travelers: int) -> dict:
    legs = flight["legs"]
    price = flight.get("price")
    total = None
    if price:
        total = price["amount"] * travelers if price.get("basis") == "per_person" else price["amount"]
    return _part(
        kind,
        flight={
            "id": flight.get("id"),
            "departure": legs[0]["departure"],
            "arrival": legs[-1]["arrival"],
            "origin": _first_stop(flight),
            "destination": _last_stop(flight),
            "stops": len(legs) - 1,
            "carriers": sorted({leg.get("carrier") for leg in legs if leg.get("carrier")}),
            "numbers": [leg.get("number") for leg in legs if leg.get("number")],
            "price": price,
        },
        price={"amount": round(total, 2), "currency": price["currency"]} if total is not None else None,
        is_estimate=any(offer.get("is_price_estimate") for offer in flight.get("offers") or []),
        demo_data=is_demo(flight),
        source=sorted({offer.get("provider") for offer in flight.get("offers") or [] if offer.get("provider")}),
    )


def _route_price(route: dict, travelers: int) -> dict | None:
    """What a way costs for the group; walking is free, a ride without a fare is unknown."""
    if route["mode"] == "walk":
        return {"amount": 0.0, "currency": "EUR"}
    amount, currency = 0.0, None
    for leg in route["legs"]:
        if leg["mode"] == "walk":
            continue
        price = leg.get("price")
        if not price:
            return None
        amount += price["amount"] * (travelers if price.get("basis") == "per_person" else 1)
        currency = currency or price["currency"]
    return {"amount": round(amount, 2), "currency": currency or "EUR"}


def _stay_price(price: dict | None, nights: int | None, travelers: int) -> dict | None:
    if not price:
        return None
    basis = price.get("basis", "per_night")
    if basis == "trip_total":
        amount = price["amount"]
    elif nights is None:
        return None
    elif basis == "per_night":
        amount = price["amount"] * nights
    else:  # per_person_per_night
        amount = price["amount"] * nights * travelers
    return {"amount": round(amount, 2), "currency": price["currency"]}


def _costs(parts: list[dict]) -> dict:
    priced = [part for part in parts if part.get("price") is not None]
    currencies = {part["price"]["currency"] for part in priced}
    # Amounts in different currencies are not added up.
    single = len(currencies) <= 1
    return {
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
        "known_total": round(sum(part["price"]["amount"] for part in priced), 2) if single else None,
        "items": [{"kind": part["kind"], "label": part["label"], "amount": part["price"]["amount"],
                   "currency": part["price"]["currency"], "is_estimate": part["is_estimate"]} for part in priced],
        "estimated_share": round(sum(part["price"]["amount"] for part in priced if part["is_estimate"]), 2),
        "unpriced": [part["kind"] for part in parts if part.get("price") is None],
    }


def _budget(costs: dict, budget: dict | None, travelers: int) -> dict | None:
    if not budget:
        return None
    limit = budget["amount"] * (travelers if budget.get("basis") == "per_person" else 1)
    known = costs["known_total"]
    if known is None or (costs["currency"] and costs["currency"] != budget["currency"].upper()):
        status = "unknown"
    elif known > limit:
        status = "over"
    elif costs["unpriced"]:
        # Within the budget so far, but a part has no price yet.
        status = "unknown"
    else:
        status = "within"
    return {"limit": round(limit, 2), "currency": budget["currency"].upper(), "known_total": known,
            "status": status, "remaining": round(limit - known, 2) if known is not None else None,
            "unpriced": costs["unpriced"]}


def _first_stop(flight: dict) -> dict:
    return _stop(flight["legs"][0], "origin")


def _last_stop(flight: dict) -> dict:
    return _stop(flight["legs"][-1], "destination")


def _stop(leg: dict, end: str) -> dict:
    """The airport of a flight leg; routed to its terminal where that is known, as in /local-route."""
    stop = leg.get(f"{end}_stop") or {}
    coordinates = stop.get("coordinates") or {}
    if "latitude" not in coordinates:
        raise ValueError(f"The flight leg has no coordinates for its {end}.")
    latitude, longitude = terminal(stop.get("code")) or (coordinates["latitude"], coordinates["longitude"])
    return Point(latitude, longitude, stop.get("name") or leg.get(end), stop.get("code")).to_dict()


def _shift(iso: str, minutes: int) -> datetime.datetime:
    return datetime.datetime.fromisoformat(iso) + datetime.timedelta(minutes=minutes)


def _date(iso: str) -> datetime.date:
    return datetime.datetime.fromisoformat(iso).date()
