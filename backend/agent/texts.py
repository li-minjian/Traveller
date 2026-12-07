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
    "return_access": "Rückweg zum Flughafen",
    "return_egress": "Rückweg nach Hause",
    "return_access_option": "Auswahl des Rückwegs zum Flughafen",
    "return_egress_option": "Auswahl des Rückwegs nach Hause",
    "edit_target": "Eintrag, der geändert werden soll",
    "plan_time": "Uhrzeit",
    "tools": "Suche",
    "appointment_place": "Ort des Termins",
    "day_ways": "Wege am Tag",
    "day_ends": "Start und Ende des Tages",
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
        "Wo übernachtest du in {destination}? Nenn mir die Adresse oder den Namen deiner "
        "Unterkunft, dann plane ich den Weg vom Flughafen dorthin. Wenn du noch keine hast, "
        "schreib „Unterkunft suchen“ und ich zeige dir Hotels und andere Unterkünfte."
    ),
}
PROGRESS = "Alles klar, das habe ich eingetragen:"
# What the agent says when the LLM leads but its sentence cannot be used.
TALK_DRAFT = "Alles klar."
#: Before facts that were looked up, when nothing was stored (agent/agent_loop.py).
FOUND = "Das habe ich dazu gefunden:"
#: Instead of a text of the LLM that named a time or a price the data does not contain,
#: when there are no facts to show either (agent/agent_loop.py).
NOT_SENT = (
    "Dazu kann ich dir gerade nichts Verlässliches sagen: Uhrzeiten und Preise nenne ich nur, "
    "wenn sie aus den Daten kommen. Frag mich gern noch einmal anders."
)
PLAN_DONE = (
    "Damit steht deine Reise von Tür zu Tür. Du siehst sie in der Liste und auf der Karte. "
    "Für die Tage dort kannst du mich nach Sehenswürdigkeiten und Restaurants fragen."
)
DAY_WAYS_REPLANNED = "Die Wege an deinen geplanten Tagen habe ich an die neue Unterkunft angepasst."
PLAN_DONE_TALK = (
    "Deine Reise ist von Tür zu Tür geplant. Du kannst den Flug, eine Adresse oder "
    "das Verkehrsmittel jederzeit ändern."
)
MODE_LABELS = {"transit": "Bahn und Bus", "taxi": "Taxi", "car": "Auto", "flight": "Flug", "walk": "Zu Fuß"}
VEHICLE_LABELS = {
    "subway": "U-Bahn", "metro": "U-Bahn", "tram": "Tram", "bus": "Bus", "coach": "Fernbus",
    "suburban": "S-Bahn", "regional_rail": "Regionalzug", "regional_fast_rail": "Regionalzug",
    "rail": "Zug", "long_distance": "Fernzug", "highspeed_rail": "Fernzug", "ferry": "Fähre",
}


def clock(iso: str) -> str:
    return iso[11:16]


def _airport(stop: dict) -> str:
    return f"{stop['name']} ({stop['code']})" if stop.get("code") else stop["name"]


def _flight_card(label: str, route: dict, be_there: str | None) -> str:
    """One flight as a card: the route as its heading, one fact per line below it.

    The lines are "   Name: value"; the chat shows them as rows of a small table.
    """
    legs = route["legs"]
    changes = len(legs) - 1
    via = "direkt" if changes == 0 else (
        f"{changes} Umstieg" + ("" if changes == 1 else "e")
        + " (" + ", ".join(leg["destination"]["name"] for leg in legs[:-1]) + ")"
    )
    day = datetime.date.fromisoformat(route["departure"][:10])
    rows = [
        f"{label}: {_airport(legs[0]['origin'])} → {_airport(legs[-1]['destination'])}",
        f"   Datum: {WEEKDAYS[day.weekday()]}, {date(route['departure'])}",
        f"   Zeit: {clock(route['departure'])}–{clock(route['arrival'])} Uhr · {via}",
    ]
    if route.get("price"):
        rows.append(
            f"   Preis: {money(route['price'])}" + (" (Schätzpreis)" if route.get("is_price_estimate") else "")
        )
    if be_there:
        rows.append(f"   Am Flughafen: spätestens {clock(be_there)} Uhr")
    return "\n".join(rows)


def chosen_flight(main: dict, back: dict | None, be_there: str, be_there_back: str | None = None) -> str:
    """The chosen connection, with the time to be at the airport, for both directions."""
    text = _flight_card("Flug", main, be_there)
    if back:
        text += "\n" + _flight_card("Rückflug", back, be_there_back)
    return text


def place_line(role: str, place: dict) -> str:
    return f"{'Start' if role == 'home' else 'Unterkunft'}: {place['label']}"


WAY_TITLES = {
    "access": "Weg zum Flughafen", "egress": "Weg zur Unterkunft",
    "return_access": "Rückweg zum Flughafen", "return_egress": "Rückweg nach Hause",
}
CHOICE_TITLES = {
    "access": "Zum Flughafen", "egress": "Zur Unterkunft",
    "return_access": "Für den Rückweg zum Flughafen", "return_egress": "Für den Rückweg nach Hause",
}
# How the user names a way of the trip back when they want another one.
_CHOICE_WORDS = {
    "access": "", "egress": "",
    "return_access": " für den Rückweg zum Flughafen", "return_egress": " für den Rückweg nach Hause",
}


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
    title = WAY_TITLES[kind]
    day = f"am {date(route['departure'])[:6]} " if kind.startswith("return") else ""
    text = (
        f"{title} ({MODE_LABELS[route['mode']]}): {day}{clock(route['departure'])}–"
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
        return text + (" (geschätzt)" if route["is_estimate"] else "")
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
    title = CHOICE_TITLES[kind]
    if kind.startswith("return"):
        title += f" am {date(chosen['departure'])[:6]}"
    words = _CHOICE_WORDS[kind]
    transit = [option for option in options if option["mode"] == "transit"]
    others = [option for option in options if option["mode"] != "transit"]
    rows = [f"   {number}. {_option_line(option)}" for number, option in enumerate(transit, start=1)]
    rows += [f"   {_option_line(option)}" for option in others]
    text = f"{title} gibt es diese Möglichkeiten:\n" + "\n".join(rows)
    advice = taxi_advice(chosen) if others else None
    if advice:
        text += f"\n{advice}"
    example = f" oder zum Beispiel „Variante 2{words}“" if len(transit) > 1 else ""
    taxi = f"„Taxi{words}“" if any(option["mode"] == "taxi" for option in others) else ""
    if chosen["mode"] == "walk":
        planned = "Eingeplant ist der Fußweg, weil er kurz ist."
    elif len(transit) > 1:
        planned = "Eingeplant ist Möglichkeit 1."
    else:
        planned = "Eingeplant ist die Fahrt mit Bahn und Bus."
    if taxi or example:
        planned += f" Sag {taxi}{example}, wenn du es anders möchtest."
    return f"{text}\n{planned}"


def option_label(route: dict) -> str:
    """One way as the text of a clickable answer: "09:59–10:56 Uhr · 57 min · ohne Umstieg · S85"."""
    line = _option_line(route)
    return line if route["mode"] == "transit" else line


def choice_question(kind: str, route: dict) -> str:
    """The question above the ways of one kind."""
    questions = {
        "access": "Wie möchtest du zum Flughafen kommen?",
        "egress": "Wie möchtest du vom Flughafen zur Unterkunft kommen?",
        "return_access": "Wie möchtest du am {day} zurück zum Flughafen kommen?",
        "return_egress": "Wie möchtest du am {day} vom Flughafen nach Hause kommen?",
    }
    return questions[kind].format(day=date(route["departure"])[:6])


# -- days of the stay ----------------------------------------------------------

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
CATEGORY_LABELS = {
    "attraction": "Sehenswürdigkeit", "museum": "Museum", "gallery": "Galerie", "viewpoint": "Aussichtspunkt",
    "castle": "Burg oder Schloss", "monument": "Denkmal", "restaurant": "Restaurant",
}
STAY_LABELS = {"hotel": "Hotel", "hostel": "Hostel", "guest_house": "Pension", "apartment": "Apartment"}
STAY_PLURALS = {"hotel": "Hotels", "hostel": "Hostels", "guest_house": "Pensionen", "apartment": "Apartments"}
DAY_PROGRESS = "Gern, hier ist das für deinen Tag:"
DAY_EDIT_HINT = (
    "Sag mir, was ich ändern soll, zum Beispiel „streich Nummer 2“, „verschieb das Museum auf "
    "15 Uhr“ oder „mach den Tag leer“. Du kannst auch nach weiteren Orten fragen."
)
DAY_PROBLEM = "Sag es mir bitte noch einmal etwas genauer, zum Beispiel mit Tag und Uhrzeit."


def day_ask_time(title: str) -> str:
    """The question after an entry without a time; the next message may answer with just "10 Uhr"."""
    return (
        f"Um wie viel Uhr möchtest du bei „{title}“ sein? Dann trage ich die Uhrzeit ein "
        "und plane den Weg dorthin."
    )


PLACE_LIST_CLOSING = {
    "restaurants": (
        "Bewertungen gibt es in diesen Daten nicht; die Liste ist nach Entfernung sortiert. "
        "Sag zum Beispiel „Nummer 2 um 19 Uhr“ oder übernimm einen Ort mit dem Knopf auf seiner Karte."
    ),
    "sights": (
        "Die Liste ist nach Bekanntheit sortiert. "
        "Sag zum Beispiel „Nummer 1 um 10 Uhr“ oder übernimm einen Ort mit dem Knopf auf seiner Karte."
    ),
    "accommodation": (
        "Preise und freie Zimmer stehen nicht in diesen Daten; die Liste ist nach Entfernung "
        "sortiert. Auf jeder Karte findest du die Website und einen Link, um die Preise für "
        "deine Nächte selbst zu prüfen. Buchen musst du selbst. Du kannst auch nach Hostels, "
        "Pensionen, Apartments oder einer anderen Gegend fragen. Welche möchtest du nehmen? "
        "Sag zum Beispiel „Nummer 2“ oder wähl sie auf der Karte aus."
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


def place_list(kind: str, places: list[dict], date_iso: str | None, near: str) -> str:
    """A list of sights or restaurants; without a day when none is clear yet."""
    title = "Restaurants" if kind == "restaurants" else "Sehenswürdigkeiten"
    rows = "\n".join(place_row(number, place) for number, place in enumerate(places, start=1))
    when = f" am {weekday(date_iso)}," if date_iso else ""
    return f"{title}{when} in der Nähe von {near}:\n{rows}"


def heading(title: str) -> str:
    """A small heading in the chat, before the next question: "— Unterkunft —"."""
    return f"— {title} —"


def day_ask_day(title: str) -> str:
    """The question after a place was picked from a list that belongs to no day."""
    return f"An welchem Tag möchtest du „{title}“ einplanen?"


def _when(item: dict) -> str:
    """ "Montag, 14.12., 19:00–20:30 Uhr" """
    when = weekday(item["date"])
    if item.get("start"):
        when += f", {item['start']}" + (f"–{item['end']}" if item.get("end") else "") + " Uhr"
    return when


def _titled(item: dict) -> str:
    where = (item.get("place") or {}).get("name")
    return item["title"] + (f" ({where})" if where and where != item["title"] else "")


def day_item(item: dict, warning: str | None = None) -> str:
    """ "Eingetragen: Montag, 14.12., 19:00–20:30 Uhr · Aqui há Peixe" """
    text = f"Eingetragen: {_when(item)} · {_titled(item)}" + ("" if item.get("start") else " (noch ohne Uhrzeit)")
    return text + (f"\n   Achtung: {warning}" if warning else "")


def day_item_removed(item: dict) -> str:
    return f"Gestrichen: {_when(item)} · {_titled(item)}"


def day_item_moved(old: dict, new: dict, warning: str | None = None) -> str:
    text = f"Verschoben: {_titled(new)} · jetzt {_when(new)} (vorher {_when(old)})"
    return text + (f"\n   Achtung: {warning}" if warning else "")


def day_cleared(date_iso: str, removed: list[dict]) -> str:
    count = "1 Eintrag" if len(removed) == 1 else f"{len(removed)} Einträge"
    names = ", ".join(item["title"] for item in removed)
    return f"Gestrichen: {weekday(date_iso)} ist wieder leer · {count} ({names})"


REMOVED_TITLES = {
    **WAY_TITLES,
    "start_address": "Startadresse (mit ihren Wegen zum und vom Flughafen)",
    "accommodation": "Unterkunft (mit ihren Wegen zum und vom Flughafen)",
}


def plan_removed(names: list[str]) -> str:
    """ "Gestrichen: Weg zum Flughafen, Rückweg nach Hause" (agent/agent_loop.py)."""
    return "Gestrichen: " + ", ".join(REMOVED_TITLES[name] for name in names)


def day_overview(date_iso: str, items: list[dict]) -> str:
    """The entries of one day, numbered as the user can name them."""
    if not items:
        return f"Am {weekday(date_iso)} ist noch nichts geplant."
    rows = []
    for number, item in enumerate(items, start=1):
        span = "ohne Uhrzeit"
        if item.get("start"):
            span = item["start"] + (f"–{item['end']}" if item.get("end") else "") + " Uhr"
        rows.append(f"{number}. {_titled(item)} · {span}")
    return f"Dein Plan für {weekday(date_iso)}:\n" + "\n".join(rows)


def day_too_early(arrival_clock: str, *, at_stay: bool) -> str:
    where = "in der Unterkunft" if at_stay else "aus dem Flughafen"
    return f"Du bist an dem Tag erst gegen {arrival_clock} Uhr {where}. Das liegt davor."


def day_too_late(leave_clock: str, flight_clock: str, *, from_stay: bool) -> str:
    what = "musst du los zum Flughafen" if from_stay else "solltest du am Flughafen sein"
    return f"Dein Rückflug geht um {flight_clock} Uhr, um {leave_clock} Uhr {what}. Das überschneidet sich."


def _way_means(way: dict) -> str:
    if way["mode"] == "walk":
        text = "zu Fuß"
    else:
        text = _lines(way) or MODE_LABELS.get(way["mode"], way["mode"])
        if way.get("walk_minutes"):
            text += f" und {way['walk_minutes']} min zu Fuß"
    return text + (" (geschätzt)" if way["is_estimate"] else "")


def day_ends(date_iso: str, start: str | None, end: str | None) -> str:
    """ "Tagesablauf am Dienstag, 08.12.: Du startest an der Unterkunft und gehst danach dorthin zurück." """
    parts = []
    if start == "stay":
        parts.append("Du startest an der Unterkunft")
    elif start == "open":
        parts.append("Wo du startest, ist wieder offen")
    if end == "stay":
        parts.append("gehst danach dorthin zurück" if start == "stay" else "Danach geht es zurück zur Unterkunft")
    elif end == "open":
        parts.append("Wohin es danach geht, ist wieder offen")
    joined = " und ".join(parts) if start == "stay" and end == "stay" else ". ".join(parts)
    return f"Tagesablauf am {weekday(date_iso)}: {joined}."


def _open_ends(open_start: bool, open_end: bool) -> str | None:
    """What is not known about the ends of a day, so no way from or to the accommodation is planned."""
    if open_start and open_end:
        return "   Offen: ob du an der Unterkunft startest und ob du danach dorthin zurückgehst."
    if open_start:
        return "   Offen: ob du an der Unterkunft startest."
    if open_end:
        return "   Offen: ob du danach zur Unterkunft zurückgehst."
    return None


def day_ways(
    date_iso: str, ways: list[dict], left_out: list[dict], *, stay_known: bool,
    open_start: bool = False, open_end: bool = False, timed: int = 0, next_door: list[str] = (),
) -> str | None:
    """The ways of one day, in the order of the day; None if there is nothing to say.

    `open_start` and `open_end`: the user has not said whether the day starts
    and ends at the accommodation; `timed`: how many entries have a time and a place;
    `next_door`: entries that lie next to the accommodation, so no way leads there.
    """
    open_note = _open_ends(open_start, open_end) if stay_known and timed else None
    near_note = None
    if next_door:
        names = " und ".join(f"„{name}“" for name in next_door)
        near_note = f"   Ohne Weg: {names} {'liegt' if len(next_door) == 1 else 'liegen'} direkt bei deiner Unterkunft."
    rows = []
    for way in ways:
        rows.append(
            f"   {clock(way['departure'])}–{clock(way['arrival'])} Uhr · {way['from']} → {way['to']} · "
            f"{_way_means(way)} · {duration(way['duration_minutes'])}"
        )
        if way.get("conflict_minutes"):
            rows.append(
                f"   Achtung: Dafür müsstest du schon um {clock(way['departure'])} Uhr los, "
                f"{way['conflict_minutes']} min bevor der Eintrag davor endet."
            )
    # Without any way there is nothing to list; the question for the time says what is missing.
    if not rows:
        if open_note:
            below = "\n".join(note for note in (near_note, open_note) if note)
            return f"Wege am {weekday(date_iso)}: noch keiner geplant\n{below}"
        if near_note:
            return f"Wege am {weekday(date_iso)}: keiner nötig\n{near_note}"
        return None
    notes = [note for note in (near_note, open_note) if note]
    if left_out:
        names = ", ".join(item["title"] for item in left_out)
        notes.append(f"   Ohne Uhrzeit oder Ort plane ich keinen Weg: {names}.")
    if not stay_known:
        notes.append("   Deine Unterkunft kenne ich noch nicht, deshalb fehlen die Wege von dort und zurück.")
    count = "1 Weg" if len(ways) == 1 else f"{len(ways)} Wege"
    return "\n".join([f"Wege am {weekday(date_iso)}: {count} geplant", *rows, *notes])


def stay_row(number: int, place: dict) -> str:
    """One accommodation of a list: name, what it is, stars, how far. Never a price."""
    parts = [place["name"], STAY_LABELS.get(place.get("category"), "Unterkunft")]
    if place.get("stars"):
        parts.append(f"{place['stars']:g} Sterne".replace(".", ","))
    for part in (_metres(place.get("distance_m")), place.get("address")):
        if part:
            parts.append(part)
    return f"{number}. " + " · ".join(parts)


def stay_list(places: list[dict], near: str, category: str | None = None) -> str:
    rows = "\n".join(stay_row(number, place) for number, place in enumerate(places, start=1))
    return f"{STAY_PLURALS.get(category, 'Unterkünfte')} in der Nähe von {near}:\n{rows}"


# -- the agent's own questions (agent/agent_loop.py) ------------------------------


def free_way(origin: str, destination: str, route: dict) -> str:
    """A way the user asked about between two points; it is not part of the plan."""
    text = (
        f"Weg {origin} → {destination} ({_way_means(route)}): am {date(route['departure'])[:6]} "
        f"{clock(route['departure'])}–{clock(route['arrival'])} Uhr, {duration(route['duration_minutes'])}"
    )
    if route.get("price"):
        text += f", etwa {money(route['price'])}"
    if not route["is_estimate"] and route["mode"] != "walk":
        text += "\n" + "\n".join(_leg_line(leg) for leg in route["legs"])
    return text


COST_TITLES = {"main": "Flug", "return": "Rückflug", **WAY_TITLES}


def costs(routes: list[dict], total: dict | None, travelers: int | None) -> str:
    """What the chosen parts of the trip cost, as far as a price is known."""
    if total is None:
        return "Kosten: Bisher ist nichts mit einem Preis eingeplant."
    rows = []
    for route in routes:
        if route["state"] != "chosen" or not route.get("price"):
            continue
        row = f"   {COST_TITLES.get(route['kind'], route['kind'])}: {money(route['price'])}"
        rows.append(row + (" (Schätzpreis)" if route.get("is_price_estimate") else ""))
    head = f"Kosten bisher: {money(total)}"
    if travelers and travelers > 1:
        head += f" für {people(travelers)}"
    if total.get("unpriced"):
        names = ", ".join(COST_TITLES.get(kind, kind) for kind in total["unpriced"])
        rows.append(f"   Ohne Preis in den Daten: {names}")
    return "\n".join([head, *rows])
