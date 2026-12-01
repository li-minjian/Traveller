"""German wording the agent builds from data, without an LLM.

All numbers in the agent's answers come from here, i.e. straight from the
data. A real LLM writes its replies from facts and never sees these drafts;
they are what the agent says without one (the `fallback` of llm.chat). Lists of
connections are always appended by the code.
"""

import datetime

QUESTIONS = {
    "origin": "Von wo möchtest du starten?",
    "destination": "Wohin soll die Reise gehen?",
    "departure": "Wann möchtest du losfliegen? Ein Datum oder ein Zeitraum reicht.",
    "return": "Wann möchtest du zurückfliegen? Wenn du nur den Hinflug brauchst, sag es einfach.",
    "travelers": "Wie viele Personen reisen mit?",
}

FIELD_LABELS = {
    "origin": "Startort",
    "destination": "Ziel",
    "departure": "Reisedatum",
    "return": "Rückflug",
    "travelers": "Anzahl der Reisenden",
    "budget": "Budget",
    "max_stops": "Umstiege",
    "trip_type": "Reiseart",
}
# Door to door (agent/door_to_door.py); these are not fields of the trip state.
DOOR_LABELS = {
    "selected_option": "Auswahl der Verbindung",
    "home_address": "Startadresse",
    "accommodation_address": "Adresse der Unterkunft",
    "access": "Weg zum Flughafen",
    "egress": "Weg zur Unterkunft",
    "access_option": "Auswahl des Wegs zum Flughafen",
    "day_plan": "Tagesplanung",
    "plan_date": "Tag",
    "picked_place": "Auswahl aus der Liste",
    "suggestions": "Vorschläge",
    "suggest_near": "Ort für die Suche",
    "egress_option": "Auswahl des Wegs zur Unterkunft",
}

# English names of the fields, for the instructions to the LLM.
FIELD_LABELS_EN = {
    "origin": "city the trip starts in",
    "destination": "destination city",
    "departure": "departure date or period",
    "return": "date or period of the return flight, or whether the user only needs a one-way flight",
    "travelers": "number of travellers",
}

PLANNER_UNAVAILABLE = (
    "Die Flugsuche ist gerade nicht erreichbar. Deine Angaben sind gespeichert, "
    "bitte versuch es gleich noch einmal."
)
SEARCH_FAILED = (
    "Bei der Flugsuche ist ein Fehler aufgetreten, deshalb kann ich gerade keine "
    "Verbindungen zeigen. Deine Angaben sind gespeichert, bitte versuch es gleich noch einmal."
)

TAG_LABELS = {"cheapest": "günstigste", "fastest": "schnellste", "recommended": "Empfehlung"}


def money(price: dict | None) -> str:
    if price is None:
        return "Preis unbekannt"
    amount = f"{price['amount']:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    symbol = "€" if price["currency"] == "EUR" else price["currency"]
    basis = "pro Person" if price["basis"] == "per_person" else "insgesamt"
    return f"{amount} {symbol} {basis}"


def duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


def date(iso: str) -> str:
    return datetime.date.fromisoformat(iso[:10]).strftime("%d.%m.%Y")


def window(departure: dict) -> str:
    if departure["earliest"] == departure["latest"]:
        return f"am {date(departure['earliest'])}"
    return f"zwischen {date(departure['earliest'])} und {date(departure['latest'])}"


def people(count: int) -> str:
    return "1 Person" if count == 1 else f"{count} Personen"


def stops(journey: dict) -> str:
    if journey["stops"] == 0:
        return "direkt"
    via = ", ".join(leg["destination"] for leg in journey["legs"][:-1])
    word = "Umstieg" if journey["stops"] == 1 else "Umstiege"
    return f"{journey['stops']} {word} ({via})"


def total_price(journey: dict) -> dict | None:
    """Price of the whole trip: both flights for a round trip."""
    return journey.get("total_price") or journey["price"]


def flight_line(part: dict) -> str:
    start = part["legs"][0]["departure"]
    return (
        f"{money(part['price'])} · {duration(part['duration_minutes'])} · "
        f"{stops(part)} · ab {date(start)} {start[11:16]} Uhr"
    )


def journey_line(number: int, journey: dict, review: dict) -> str:
    notes = review.get(journey["id"], {})
    tags = [TAG_LABELS[tag] for tag in notes.get("tags", [])]
    inbound = journey.get("inbound")
    if inbound:
        line = f"{number}. {money(total_price(journey))} für Hin- und Rückflug"
    else:
        line = f"{number}. {flight_line(journey)}"
    if tags:
        line += f" · {', '.join(tags)}"
    if inbound:
        line += f"\n   Hin: {flight_line(journey)}\n   Zurück: {flight_line(inbound)}"
    for warning in notes.get("warnings", []):
        line += f"\n   Achtung: {warning}"
    return line


def journey_list(journeys: list[dict], review: dict) -> str:
    return "\n".join(
        journey_line(number, journey, review) for number, journey in enumerate(journeys, start=1)
    )


def summary(request: dict) -> str:
    text = f"{request['origin']} nach {request['destination']} {window(request['departure'])}"
    if request.get("return"):
        text += f", zurück {window(request['return'])},"
    text += f" für {people(request['travelers'])}"
    if request["max_price"]:
        text += f", höchstens {money(request['max_price'])}"
    if request["max_stops"] is not None:
        text += ", nur direkt" if request["max_stops"] == 0 else (
            f", höchstens {request['max_stops']} Umstieg"
            + ("" if request["max_stops"] == 1 else "e")
        )
    return text


def results_intro(request: dict, journeys: list[dict]) -> str:
    count = "eine Verbindung" if len(journeys) == 1 else f"{len(journeys)} Verbindungen"
    return (
        f"Ich habe alles, was ich brauche: {summary(request)}. "
        f"Dafür habe ich {count} gefunden:"
    )


def confirmation(state, guessed: list[str]) -> str:
    """Ask the user to confirm the required values the agent only guessed."""
    parts = []
    for name in guessed:
        value = state.value(name)
        if name == "departure":
            parts.append(f"Abflug {window(value)}")
        elif name == "return":
            parts.append(f"Rückflug {window(value)}")
        elif name == "travelers":
            parts.append(people(value))
        else:
            parts.append(f"{FIELD_LABELS[name]} {value}")
    return (
        f"Ich habe das so verstanden: {', '.join(parts)}. "
        "Passt das, oder möchtest du es genauer angeben?"
    )


def nothing_changed(request: dict) -> str:
    return (
        f"Deine Suche steht weiterhin: {summary(request)}. "
        "Sag mir einfach, was ich ändern soll, zum Beispiel Datum, Budget oder Umstiege."
    )


def no_results(request: dict, details: dict) -> str:
    closest = details["closest_journey"]
    way = {"outbound": " für den Hinflug", "inbound": " für den Rückflug"}.get(
        details.get("direction"), ""
    )
    text = f"Für {summary(request)} habe ich leider nichts gefunden. "
    if details["reason"] == "budget":
        text += "Alle Verbindungen liegen über deinem Budget."
        if closest:
            text += f" Die günstigste kostet {money(total_price(closest))}."
        text += " Du könntest das Budget erhöhen oder beim Datum flexibler sein."
    elif details["reason"] == "max_stops":
        text += f"Es gibt{way} keine Verbindung mit so wenigen Umstiegen."
        if closest:
            text += f" Die beste hat {stops(closest)}."
        text += " Du könntest mehr Umstiege zulassen."
    else:
        text += (
            f"An diesen Tagen gibt es{way} keine Verbindung auf dieser Strecke. "
            "Du könntest ein anderes Datum oder einen Zeitraum angeben."
        )
    return text


def rejected(names: list[str]) -> str:
    labels = ", ".join(FIELD_LABELS.get(name) or DOOR_LABELS.get(name, name) for name in names)
    return f"Diese Angabe konnte ich nicht übernehmen: {labels}. "


# -- door to door ------------------------------------------------------------

DOOR_QUESTIONS = {
    "selected_option": (
        "Welche Verbindung möchtest du nehmen? Sag zum Beispiel „die erste“ "
        "oder klick sie in der Liste an."
    ),
    "home_address": (
        "Von wo startest du in {origin}? Nenn mir deine Adresse oder eine Haltestelle, "
        "dann plane ich den Weg zum Flughafen."
    ),
    "accommodation_address": (
        "Wo übernachtest du in {destination}? Mit der Adresse plane ich den Weg "
        "vom Flughafen dorthin."
    ),
}
PROGRESS = "Alles klar, das habe ich eingetragen:"
PLAN_DONE = (
    "Damit steht deine Reise von Tür zu Tür. Du siehst sie in der Liste und auf der Karte."
)
PLAN_DONE_TALK = (
    "Deine Reise ist von Tür zu Tür geplant. Du kannst den Flug, eine Adresse oder "
    "das Verkehrsmittel jederzeit ändern."
)
MODE_LABELS = {"transit": "Bahn und Bus", "taxi": "Taxi", "car": "Auto", "flight": "Flug"}
VEHICLE_LABELS = {
    "subway": "U-Bahn", "metro": "U-Bahn", "tram": "Tram", "bus": "Bus", "coach": "Fernbus",
    "suburban": "S-Bahn", "regional_rail": "Regionalzug", "regional_fast_rail": "Regionalzug",
    "rail": "Zug", "long_distance": "Fernzug", "highspeed_rail": "Fernzug", "ferry": "Fähre",
}


def clock(iso: str) -> str:
    return iso[11:16]


def _airport(stop: dict) -> str:
    return f"{stop['name']} ({stop['code']})" if stop.get("code") else stop["name"]


def _flight(route: dict) -> str:
    legs = route["legs"]
    changes = len(legs) - 1
    via = "direkt" if changes == 0 else (
        f"{changes} Umstieg" + ("" if changes == 1 else "e")
        + " (" + ", ".join(leg["destination"]["name"] for leg in legs[:-1]) + ")"
    )
    line = (
        f"{_airport(legs[0]['origin'])} → {_airport(legs[-1]['destination'])} "
        f"am {date(route['departure'])}, {clock(route['departure'])}–{clock(route['arrival'])} Uhr, {via}"
    )
    if route.get("price"):
        line += f", {money(route['price'])}"
        if route.get("is_price_estimate"):
            line += " (Schätzpreis)"
    return line


def chosen_flight(main: dict, back: dict | None, be_there: str) -> str:
    """The chosen connection, with the time to be at the airport."""
    text = f"Flug: {_flight(main)}. Sei spätestens um {clock(be_there)} Uhr am Flughafen."
    if back:
        text += f"\nRückflug: {_flight(back)}."
    return text


def place_line(role: str, place: dict) -> str:
    return f"{'Start' if role == 'home' else 'Unterkunft'}: {place['label']}"


def _leg_line(leg: dict) -> str:
    if leg["mode"] == "walk":
        what = "Fußweg"
    elif leg["mode"] == "transit":
        what = leg.get("number") or VEHICLE_LABELS.get(leg.get("vehicle") or "", "Bahn oder Bus")
    else:
        what = MODE_LABELS.get(leg["mode"], leg["mode"])
    return f"   {clock(leg['departure'])} {what} bis {leg['destination']['name']}"


def way(kind: str, route: dict) -> str:
    """The way to the airport or to the accommodation, leg by leg."""
    title = "Weg zum Flughafen" if kind == "access" else "Weg zur Unterkunft"
    text = (
        f"{title} ({MODE_LABELS[route['mode']]}): {clock(route['departure'])}–"
        f"{clock(route['arrival'])} Uhr, {duration(route['duration_minutes'])}"
    )
    if route.get("price"):
        text += f", etwa {money(route['price'])}"
    if route["is_estimate"]:
        text += (
            " (ohne Fahrplan aus der Entfernung geschätzt)" if route["mode"] == "transit"
            else " (geschätzt)"
        )
    else:
        text += "\n" + "\n".join(_leg_line(leg) for leg in route["legs"])
    return text


def _lines(route: dict) -> str:
    """The lines of a way by public transport: "M10, S9"."""
    names = [
        leg.get("number") or VEHICLE_LABELS.get(leg.get("vehicle") or "", "Bahn oder Bus")
        for leg in route["legs"]
        if leg["mode"] == "transit"
    ]
    return ", ".join(names)


def _option_line(route: dict) -> str:
    span = f"{clock(route['departure'])}–{clock(route['arrival'])} Uhr · {duration(route['duration_minutes'])}"
    if route["mode"] != "transit":
        text = f"{MODE_LABELS[route['mode']]}: {span}"
        if route.get("price"):
            text += f" · etwa {money(route['price'])}"
        return text + " (geschätzt)"
    if route["is_estimate"]:
        return f"etwa {span} · ohne Fahrplan aus der Entfernung geschätzt"
    changes = route["transfers"]
    parts = [span, "ohne Umstieg" if changes == 0 else f"{changes} Umstieg" + ("" if changes == 1 else "e")]
    if route["walk_minutes"]:
        parts.append(f"{route['walk_minutes']} min zu Fuß")
    lines = _lines(route)
    if lines:
        parts.append(lines)
    return " · ".join(parts)


def taxi_advice(route: dict) -> str | None:
    """Say honestly when public transport is a bad deal; None if it is fine.

    The reasons come from the timetable data, so the sentence can name them.
    """
    if route["mode"] != "transit" or route["is_estimate"]:
        return None
    reasons = []
    if int(route["departure"][11:13]) < 5:
        reasons.append("die Fahrt liegt mitten in der Nacht")
    if route["transfers"] >= 3:
        reasons.append(f"{route['transfers']} Umstiege")
    if route["walk_minutes"] >= 25:
        reasons.append(f"{route['walk_minutes']} min Fußweg")
    if route["duration_minutes"] >= 90:
        reasons.append(f"{duration(route['duration_minutes'])} unterwegs")
    if not reasons:
        return None
    return "Ehrlich gesagt würde ich hier ein Taxi nehmen: " + ", ".join(reasons) + "."


def way_choices(kind: str, options: list[dict], chosen: dict) -> str:
    """The ways the user can choose from, the planned one named, a taxi always among them."""
    title = "Zum Flughafen" if kind == "access" else "Zur Unterkunft"
    transit = [option for option in options if option["mode"] == "transit"]
    others = [option for option in options if option["mode"] != "transit"]
    rows = [f"   {number}. {_option_line(option)}" for number, option in enumerate(transit, start=1)]
    rows += [f"   {_option_line(option)}" for option in others]
    text = f"{title} gibt es diese Möglichkeiten:\n" + "\n".join(rows)
    advice = taxi_advice(chosen) if others else None
    if advice:
        text += f"\n{advice}"
    example = " oder zum Beispiel „Variante 2“" if len(transit) > 1 else ""
    taxi = "„Taxi“" if others else ""
    planned = "Eingeplant ist Möglichkeit 1." if len(transit) > 1 else "Eingeplant ist die Fahrt mit Bahn und Bus."
    if taxi or example:
        planned += f" Sag {taxi}{example}, wenn du es anders möchtest."
    return f"{text}\n{planned}"


# -- days of the stay ----------------------------------------------------------

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
CATEGORY_LABELS = {
    "attraction": "Sehenswürdigkeit", "museum": "Museum", "gallery": "Galerie", "viewpoint": "Aussichtspunkt",
    "castle": "Burg oder Schloss", "monument": "Denkmal", "restaurant": "Restaurant",
}
DAY_PROGRESS = "Gern, hier ist das für deinen Tag:"
DAY_PROBLEM = "Sag es mir bitte noch einmal etwas genauer, zum Beispiel mit Tag und Uhrzeit."
DAY_ASK_TIME = "Um wie viel Uhr möchtest du dort sein? Dann trage ich die Uhrzeit ein."
PLACE_LIST_CLOSING = {
    "restaurants": (
        "Bewertungen gibt es in diesen Daten nicht; die Liste ist nach Entfernung sortiert. "
        "Sag zum Beispiel „Nummer 2 um 19 Uhr“ oder klick auf „In den Tag übernehmen“."
    ),
    "sights": (
        "Die Liste ist nach Bekanntheit sortiert. "
        "Sag zum Beispiel „Nummer 1 um 10 Uhr“ oder klick auf „In den Tag übernehmen“."
    ),
}


def weekday(iso: str) -> str:
    """ "2026-12-14" -> "Montag, 14.12." """
    day = datetime.date.fromisoformat(iso[:10])
    return f"{WEEKDAYS[day.weekday()]}, {day.strftime('%d.%m.')}"


def _metres(distance) -> str | None:
    if distance is None:
        return None
    return f"{distance} m" if distance < 1000 else f"{distance / 1000:.1f} km".replace(".", ",")


def place_row(number: int, place: dict) -> str:
    """One place of a list: name, what it is, how far, when it is open, what it costs."""
    if place.get("kind") == "restaurant":
        what = ", ".join(place.get("cuisine") or []) or "Restaurant"
    else:
        what = CATEGORY_LABELS.get(place.get("category"), "Sehenswürdigkeit")
    parts = [place["name"], what]
    for part in (_metres(place.get("distance_m")), place.get("opening_hours")):
        if part:
            parts.append(part)
    if place.get("charge"):
        parts.append(f"Eintritt {place['charge']}")
    elif place.get("fee") is False:
        parts.append("Eintritt frei")
    return f"{number}. " + " · ".join(parts)


def place_list(kind: str, places: list[dict], date_iso: str, near: str) -> str:
    title = "Restaurants" if kind == "restaurants" else "Sehenswürdigkeiten"
    rows = "\n".join(place_row(number, place) for number, place in enumerate(places, start=1))
    return f"{title} am {weekday(date_iso)}, in der Nähe von {near}:\n{rows}"


def day_item(item: dict) -> str:
    """ "Eingetragen: Montag, 14.12., 19:00–20:30 Uhr · Aqui há Peixe" """
    when = weekday(item["date"])
    if item.get("start"):
        when += f", {item['start']}" + (f"–{item['end']}" if item.get("end") else "") + " Uhr"
    where = (item.get("place") or {}).get("name")
    title = item["title"] + (f" ({where})" if where and where != item["title"] else "")
    return f"Eingetragen: {when} · {title}" + ("" if item.get("start") else " (noch ohne Uhrzeit)")
