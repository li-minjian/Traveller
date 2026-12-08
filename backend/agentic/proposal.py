"""The proposal: put together by code from verified tool results.

The orchestrator names ids (`PlanChoice`); everything shown comes from the
registry: flights, the place to stay, the ways, prices, times, the costs and
the budget check of the route calculator. What is estimated, demo data,
missing or was not reachable is listed. The model writes only the short
summary, and that is replaced by the code's own sentence if it names a price
or a time that is not in the data, or says the budget is kept or exceeded
when the budget check does not.

It is a proposal: nothing is booked, reserved or paid.
"""

import datetime
import re

from agentic.registry import Registry

NOT_BOOKED = "Nur ein Vorschlag: Es ist nichts gebucht, reserviert oder bezahlt."
MODES = {"transit": "Nahverkehr", "taxi": "Taxi", "walk": "zu Fuß", "car": "Auto"}
TOOLS = {
    "search_flights": "Flugsuche", "search_places": "Ortssuche", "find_location": "Adresssuche",
    "transit_connections": "Fahrplan", "taxi_estimate": "Taxi-Schätzung", "plan_door_to_door": "Routenrechner",
}


def assemble(brief: dict, registry: Registry, choice, *, completed_by_code=(), interrupted: str | None = None) -> dict:
    task = brief.get("task") or "trip"
    flight = registry.get(getattr(choice, "flight_id", None), "flight")
    trip = registry.get(getattr(choice, "trip_id", None), "trip")
    if trip is None:
        # The latest door-to-door plan of the chosen flight (or of any flight) is the trip.
        trips = [entry for entry in registry.of_kind("trip") if flight is None or entry.data["flight_id"] == flight.id]
        trip = trips[-1] if trips else None
    if flight is None and trip is not None:
        flight = registry.get(trip.data["flight_id"], "flight")
    stay = registry.get(getattr(choice, "stay_id", None), "place", "location")
    if stay is None and trip is not None and trip.data.get("stay_id"):
        stay = registry.get(trip.data["stay_id"], "place", "location")

    proposal = {
        "task": task, "title": _title(brief), "sections": [], "places": [], "ways": [], "costs": None,
        "budget": None, "flags": {"estimates": [], "demo_data": [], "missing": [], "unavailable": [], "not_found": [],
                                  "not_planned": []},
        "open_points": [item for item in (getattr(choice, "open_points", None) or []) if isinstance(item, str)][:5],
        "alternatives": {"flights": []}, "booking": NOT_BOOKED, "completed_by_code": list(completed_by_code),
    }
    flags = proposal["flags"]

    if task == "trip":
        if trip is not None:
            _trip_sections(proposal, trip.data, stay, brief)
        elif flight is not None:
            _flight_only(proposal, flight, brief)
        else:
            flags["missing"].append("Flug: keine passende Option gefunden")
        if flight is not None:
            proposal["alternatives"]["flights"] = [
                entry.id for entry in registry.of_kind("flight") if entry.id != flight.id][:2]
        # A location as the stay is only the area the ways were planned to, not an accommodation.
        no_place = stay is None or (stay.kind == "location" and brief.get("accommodation") != "have")
        if no_place and (brief.get("accommodation") in ("wanted", "have") or brief.get("accommodation_wishes")):
            flags["missing"].append("Unterkunft: keine passende gefunden")
    elif task == "local_way":
        ids = list(getattr(choice, "way_ids", None) or [])
        ways = [registry.get(item, "transit", "taxi") for item in ids]
        ways = [entry for entry in ways if entry is not None] or _best_ways(registry)
        for entry in ways:
            proposal["ways"].append(_way(entry))
        if not ways:
            flags["missing"].append("Weg: keine Verbindung und keine Schätzung")
    else:
        ids = list(getattr(choice, "place_ids", None) or [])
        places = [registry.get(item, "place") for item in ids]
        places = [entry for entry in places if entry is not None] or registry.of_kind("place")[:3]
        proposal["places"] = [_place(entry) for entry in places]
        if not places:
            flags["missing"].append("Orte: nichts Passendes gefunden")

    for section in proposal["sections"] + proposal["ways"]:
        if section.get("is_estimate"):
            flags["estimates"].append(section["label"])
        if section.get("demo_data"):
            flags["demo_data"].append(section["label"])
    flags["demo_data"] += [place["name"] for place in proposal["places"] if place.get("demo_data")]
    if _uses_stand_in_addresses(registry, trip if task == "trip" else None, proposal):
        flags["demo_data"].append("Adressen: Ersatz-Adresssuche, Koordinaten und Wege nur ungefähr")
    seen = set()
    for failure in registry.failures:
        name = TOOLS.get(failure["tool"], failure["tool"])
        if name not in seen:
            seen.add(name)
            flags["unavailable"].append(f"{name}: {failure['message']}")
    for empty in registry.empty:
        name = TOOLS.get(empty["tool"], empty["tool"])
        if name not in flags["not_found"]:
            flags["not_found"].append(name)
    if interrupted:
        flags["missing"].append(interrupted)

    summary = (getattr(choice, "summary", None) or "").strip()
    verified = summary and _numbers_verified(summary, proposal) and _budget_verified(summary, proposal)
    proposal["summary_source"] = "model" if verified else "code"
    proposal["summary"] = summary if proposal["summary_source"] == "model" else _code_summary(proposal)
    return proposal


def _uses_stand_in_addresses(registry: Registry, trip, proposal: dict) -> bool:
    """Whether a shown result was computed from coordinates of the stand-in geocoder."""
    used = set()
    if trip is not None:
        used |= {trip.data.get("home_id"), trip.data.get("stay_id")}
    for way in proposal["ways"]:
        entry = registry.get(way.get("id"), "transit", "taxi")
        used |= set(entry.data.get("between") or []) if entry else set()
    for place in proposal["places"]:
        entry = registry.get(place.get("id"), "place")
        used.add(entry.data.get("near") if entry else None)
    return any(entry.demo for entry in registry.of_kind("location") if entry.id in used)


# -- the parts -------------------------------------------------------------------------


def _trip_sections(proposal: dict, trip: dict, stay, brief: dict) -> None:
    for part in trip["parts"]:
        section = {"kind": part["kind"], "label": part["label"], "is_estimate": part["is_estimate"],
                   "demo_data": bool(part.get("demo_data")), "price": part.get("price"), "source": part.get("source")}
        if part.get("route"):
            route = part["route"]
            section.update({"departure": route["departure"], "arrival": route["arrival"], "mode": route["mode"],
                            "detail": _route_detail(route), "duration_minutes": route["duration_minutes"]})
        elif part.get("flight"):
            flight = part["flight"]
            section.update({"departure": flight["departure"], "arrival": flight["arrival"], "mode": "flight",
                            "detail": _flight_detail(flight), "flight_id": flight.get("id")})
        else:
            section.update({"nights": part.get("nights"), "detail": _stay_detail(stay, part)})
            if stay is not None and stay.kind == "place":
                section["place"] = _place(stay)
                section["demo_data"] = stay.demo
        proposal["sections"].append(section)
    for item in trip["missing"]:
        if item["reason"] == "no_stay" and brief.get("accommodation") == "not_needed":
            # Asked for without accommodation: these parts are left out on purpose, not missing.
            proposal["flags"]["not_planned"].append(item["label"])
            continue
        reason = {"no_home": "Startadresse fehlt", "no_stay": "Unterkunft fehlt"}.get(item["reason"], item["reason"])
        proposal["flags"]["missing"].append(f"{item['label']}: {reason}")
    costs = trip["costs"]
    labels = {part["kind"]: part["label"] for part in trip["parts"]}
    proposal["costs"] = {**costs, "unpriced": [labels.get(kind, kind) for kind in costs["unpriced"]]}
    proposal["budget"] = trip.get("budget")


def _flight_only(proposal: dict, flight, brief: dict) -> None:
    journey = flight.data
    travelers = int(brief.get("travelers") or 1)
    for kind, label, part in (("outbound", "Hinflug", journey), ("inbound", "Rückflug", journey.get("inbound"))):
        if not part:
            continue
        legs = part["legs"]
        price = part.get("price")
        total = None
        if price:
            total = {"amount": round(price["amount"] * (travelers if price.get("basis") == "per_person" else 1), 2),
                     "currency": price["currency"]}
        proposal["sections"].append({
            "kind": kind, "label": label, "departure": legs[0]["departure"], "arrival": legs[-1]["arrival"],
            "mode": "flight", "detail": _flight_detail({
                "origin": {"code": (legs[0].get("origin_stop") or {}).get("code"), "label": legs[0].get("origin")},
                "destination": {"code": (legs[-1].get("destination_stop") or {}).get("code"),
                                "label": legs[-1].get("destination")},
                "stops": len(legs) - 1, "carriers": sorted({leg.get("carrier") for leg in legs if leg.get("carrier")}),
            }),
            "price": total, "is_estimate": flight.is_estimate, "demo_data": flight.demo, "source": flight.source,
            "flight_id": flight.id,
        })
    proposal["flags"]["missing"].append("Wege zu und von den Flughäfen: nicht berechnet")
    priced = [section["price"] for section in proposal["sections"] if section.get("price")]
    proposal["costs"] = {"currency": "EUR", "known_total": round(sum(item["amount"] for item in priced), 2),
                         "items": [], "estimated_share": 0, "unpriced": ["Wege", "Unterkunft"]}


def _best_ways(registry: Registry) -> list:
    rides = [entry for entry in registry.of_kind("transit") if entry.data.get("mode") != "walk"][:2]
    return rides + registry.of_kind("taxi")[:1]


def _way(entry) -> dict:
    route = entry.data["route"] if entry.kind == "taxi" else entry.data
    price = entry.data.get("price") if entry.kind == "taxi" else None
    return {
        "kind": entry.kind, "id": entry.id, "label": "Taxi (geschätzt)" if entry.kind == "taxi" else
        f"{MODES.get(route['mode'], route['mode'])}",
        "departure": route["departure"], "arrival": route["arrival"], "mode": route["mode"],
        "duration_minutes": route["duration_minutes"], "detail": _route_detail(route),
        "price": {"amount": price["amount"], "currency": price["currency"]} if price else None,
        "is_estimate": entry.is_estimate, "demo_data": entry.demo, "source": entry.source,
    }


def _place(entry) -> dict:
    data = entry.data
    return {
        "id": entry.id, "name": data.get("name"), "kind": data.get("kind"), "category": data.get("category"),
        "stars": data.get("stars"), "address": data.get("address"), "distance_m": data.get("distance_m"),
        "website": data.get("website"), "coordinates": data.get("coordinates"), "demo_data": entry.demo,
        "source": entry.source,
    }


def _route_detail(route: dict) -> str:
    lines = [leg.get("line") or leg.get("vehicle") for leg in route["legs"] if leg["mode"] != "walk"]
    parts = [MODES.get(route["mode"], route["mode"]), f"{route['duration_minutes']} min"]
    if lines and route["mode"] == "transit":
        parts.append(", ".join(line for line in lines if line))
    if route.get("transfers"):
        parts.append(f"{route['transfers']} Umstieg" + ("e" if route["transfers"] > 1 else ""))
    # "geschätzt" is a mark of the section (is_estimate), shown next to the detail.
    return " · ".join(part for part in parts if part)


def _flight_detail(flight: dict) -> str:
    origin = (flight.get("origin") or {}).get("code") or (flight.get("origin") or {}).get("label")
    destination = (flight.get("destination") or {}).get("code") or (flight.get("destination") or {}).get("label")
    stops = flight.get("stops") or 0
    parts = [f"{origin} → {destination}", "direkt" if stops == 0 else f"{stops} Umstieg" + ("e" if stops > 1 else "")]
    if flight.get("carriers"):
        parts.append(", ".join(flight["carriers"]))
    return " · ".join(parts)


def _stay_detail(stay, part: dict) -> str:
    nights = part.get("nights")
    parts = []
    if stay is not None and stay.kind == "location":
        # The user's own address, or only the area the ways were planned to.
        parts.append(f"Wege geplant bis {stay.data.get('label')}")
    elif stay is not None:
        data = stay.data
        parts.append(data.get("name") or data.get("label") or "")
        if data.get("stars"):
            parts.append(f"{data['stars']:g} Sterne")
        if data.get("address"):
            parts.append(data["address"])
    if nights:
        parts.append(f"{nights} Nächte")
    # The price (or "Preis unbekannt") is shown next to the detail, not in it.
    return " · ".join(part for part in parts if part)


def _title(brief: dict) -> str:
    task = brief.get("task")
    if task == "trip":
        days = " – ".join(_day(value) for value in (brief.get("departure_date"), brief.get("return_date")) if value)
        people = brief.get("travelers")
        who = f"{people} Person" + ("en" if people and people > 1 else "") if people else ""
        return " · ".join(part for part in (f"{brief.get('origin')} → {brief.get('destination')}", days, who) if part)
    if task == "local_way":
        return f"{brief.get('local_from')} → {brief.get('local_to')}"
    kinds = {"sights": "Sehenswürdigkeiten", "restaurants": "Restaurants", "accommodation": "Unterkünfte"}
    return f"{kinds.get(brief.get('places_kind'), 'Orte')} bei {brief.get('places_near')}"


def _day(iso: str) -> str:
    return datetime.date.fromisoformat(iso[:10]).strftime("%d.%m.%Y")


# -- checking and writing the text ----------------------------------------------------


_PRICE = re.compile(r"(\d[\d.]*(?:,\d+)?)\s*(?:€|EUR|Euro)", re.IGNORECASE)
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\b")


def _numbers_verified(summary: str, proposal: dict) -> bool:
    """False if the summary names a price or a clock time that is not in the proposal."""
    amounts, times = set(), set()
    for item in proposal["sections"] + proposal["ways"]:
        for key in ("departure", "arrival"):
            if item.get(key):
                moment = datetime.datetime.fromisoformat(item[key])
                times.add((moment.hour, moment.minute))
        if item.get("price"):
            amounts.add(round(item["price"]["amount"], 2))
    for block in (proposal.get("costs") or {}, proposal.get("budget") or {}):
        for key in ("known_total", "limit", "remaining", "estimated_share"):
            if block.get(key) is not None:
                amounts.add(round(block[key], 2))
    for match in _PRICE.finditer(summary):
        text = match.group(1).replace(".", "").replace(",", ".")
        try:
            value = round(float(text), 2)
        except ValueError:
            return False
        if not any(abs(value - amount) < 0.51 for amount in amounts):
            return False
    for hour, minute in _TIME.findall(summary):
        if (int(hour), int(minute)) not in times:
            return False
    return True


#: Sentence ends; "1.500 €" stays one sentence.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_BUDGET_CLAIMS = {
    "within": re.compile(r"eingehalten|einhalten|innerhalb|im rahmen|im budget|unter dem budget|reicht", re.IGNORECASE),
    "over": re.compile(r"überschritten|überschreitet|übersteigt|über dem budget|zu teuer", re.IGNORECASE),
}


def _budget_verified(summary: str, proposal: dict) -> bool:
    """False if a sentence about the budget says it is kept or exceeded, and the route calculator's check does not.

    The budget the traveller named is a verified number, so `_numbers_verified`
    lets "Das Budget von 1.500 € wird eingehalten" through even while prices are
    missing. In doubt (e.g. "nicht eingehalten") the code's sentence is shown.
    """
    status = (proposal.get("budget") or {}).get("status")
    for sentence in _SENTENCE_END.split(summary):
        if "budget" not in sentence.lower():
            continue
        for claim, pattern in _BUDGET_CLAIMS.items():
            if claim != status and pattern.search(sentence):
                return False
    return True


def _code_summary(proposal: dict) -> str:
    if proposal["task"] == "trip":
        kinds = [section["label"] for section in proposal["sections"]]
        if not kinds:
            return "Ich habe keinen vollständigen Vorschlag gefunden; was fehlt, steht unten."
        return "Mein Vorschlag besteht aus: " + ", ".join(kinds) + "."
    if proposal["task"] == "local_way":
        return f"Für diesen Weg habe ich {len(proposal['ways'])} Möglichkeiten gefunden." if proposal["ways"] else \
            "Für diesen Weg habe ich nichts gefunden."
    return f"Ich habe {len(proposal['places'])} passende Orte gefunden." if proposal["places"] else \
        "Ich habe keine passenden Orte gefunden."


def money(amount: float, currency: str = "EUR") -> str:
    text = f"{amount:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return f"{text} €" if currency == "EUR" else f"{text} {currency}"


def clock(iso: str) -> str:
    moment = datetime.datetime.fromisoformat(iso)
    return f"{moment:%d.%m.} {moment:%H:%M}"


def as_text(proposal: dict) -> str:
    """The proposal as a chat message, for the history and clients without the cards."""
    lines = [f"Vorschlag: {proposal['title']}", proposal["summary"], ""]
    for item in proposal["sections"] + proposal["ways"]:
        when = f"{clock(item['departure'])}–{clock(item['arrival'])[-5:]}" if item.get("departure") else ""
        price = money(item["price"]["amount"], item["price"]["currency"]) if item.get("price") else "Preis unbekannt"
        marks = [mark for mark, on in (("geschätzt", item.get("is_estimate")), ("Demo-Daten", item.get("demo_data")))
                 if on]
        lines.append(" · ".join(part for part in (item["label"].upper(), when, item.get("detail"), price,
                                                  *(f"[{mark}]" for mark in marks)) if part))
    for place in proposal["places"]:
        lines.append(" · ".join(part for part in (place["name"], place.get("address")) if part))
    costs = proposal.get("costs")
    if costs and costs.get("known_total") is not None:
        lines.append("")
        lines.append(f"Bekannte Kosten: {money(costs['known_total'])}"
                     + (f" (davon geschätzt {money(costs['estimated_share'])})" if costs.get("estimated_share") else "")
                     + (f"; ohne Preis: {', '.join(costs['unpriced'])}" if costs.get("unpriced") else ""))
    budget = proposal.get("budget")
    if budget:
        status = {"within": "eingehalten", "over": "überschritten", "unknown": "noch nicht sicher (Preise fehlen)"}
        lines.append(f"Budget {money(budget['limit'])}: {status.get(budget['status'], budget['status'])}")
    flags = proposal["flags"]
    for title, key in (("Geschätzt", "estimates"), ("Demo-Daten", "demo_data"), ("Fehlt", "missing"),
                       ("Nicht erreichbar", "unavailable"), ("Nichts gefunden", "not_found"),
                       ("Nicht geplant (ohne Unterkunft)", "not_planned")):
        if flags[key]:
            lines.append(f"{title}: {'; '.join(flags[key])}")
    lines += [f"Offen: {item}" for item in proposal["open_points"]]
    lines.append(proposal["booking"])
    return "\n".join(line for line in lines if line is not None).strip()
