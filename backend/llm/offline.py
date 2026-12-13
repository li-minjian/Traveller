"""Rule-based stand-in for the LLM, so the chat runs without any LLM access.

It is not intelligent: it recognises a few fixed patterns in German and
English. It follows the conventions of the agent's prompts (package `agent`):

- For a reply, the agent passes the answer it would give without an LLM as
  `fallback`; it is returned unchanged.
- A schema with a `strategy` enum is answered with the first allowed strategy.
- Any other schema is the extraction of trip data from the user's last message.
"""

import datetime
import json
import re

from llm.base import Generation, LLMClient, Message

_MONTHS = {
    "januar": 1, "january": 1, "jan": 1, "februar": 2, "february": 2, "feb": 2,
    "märz": 3, "maerz": 3, "march": 3, "mar": 3, "april": 4, "apr": 4, "mai": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6, "juli": 7, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9, "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11, "dezember": 12, "december": 12, "dez": 12, "dec": 12,
}
_NUMBER_WORDS = {
    "ein": 1, "eine": 1, "einen": 1, "einem": 1, "eins": 1, "one": 1, "zwei": 2, "two": 2,
    "drei": 3, "three": 3, "vier": 4, "four": 4, "fünf": 5, "five": 5, "sechs": 6, "six": 6,
}
_GROUP_WORDS = {
    "alleine": 1, "allein": 1, "alone": 1, "solo": 1, "zu zweit": 2, "wir beide": 2,
    "zu dritt": 3, "zu viert": 4, "zu fünft": 5, "zu sechst": 6,
}
_NOT_A_PLACE = {
    "hallo", "hi", "hey", "moin", "ja", "nein", "ok", "okay", "danke", "egal", "yes", "no",
    "thanks", "hello",
}
_PLACE = r"([A-ZÄÖÜ][\wäöüß.\-]*(?:\s[A-ZÄÖÜ][\wäöüß.\-]*)?)"
_NUMBER = r"(\d+|" + "|".join(_NUMBER_WORDS) + r")"
_PEOPLE = r"(?:personen|person|leuten|leute|erwachsenen|erwachsene|reisenden|reisende|people|persons|travell?ers|adults)"
_STOPS = r"(?:umstiegen|umstiege|umstieg|zwischenstopps|zwischenstopp|stopps|stopp|stops|stop)"
# Door to door: picking a connection, addresses, means of transport.
_ORDINALS = {
    "erste": 1, "ersten": 1, "erster": 1, "first": 1, "zweite": 2, "zweiten": 2, "second": 2,
    "dritte": 3, "dritten": 3, "third": 3, "vierte": 4, "vierten": 4, "fourth": 4,
    "fünfte": 5, "fünften": 5, "fifth": 5,
}
_ADDRESS_FIELDS = ("home_address", "accommodation_address")
_LINK = r"(?:in der|in dem|in|im|am|an der|an dem|von der|vom|von|bei|at|on|from)"
_HOME = re.compile(
    r"\b(?:ich wohne|wir wohnen|ich starte|wir starten|ich lebe|ich fahre los|i live|i start)\s+"
    + _LINK + r"\s+(.+)", re.IGNORECASE,
)
_STAY = re.compile(
    r"\b(?:hotel|unterkunft|hostel|airbnb|ferienwohnung|apartment|accommodation)\b"
    r"(?:\s+(?:ist|liegt|is))?\s*(?::|" + _LINK + r")\s+(.+)", re.IGNORECASE,
)
_STREET = re.compile(
    r"\d|straße|strasse|str\.|weg\b|platz|allee|gasse|ufer|damm|chaussee|bahnhof|hbf|"
    r"street|road|avenue|station|\brua\b|\bcalle\b|\bvia\b", re.IGNORECASE,
)


class OfflineLLM(LLMClient):
    model = "offline"

    def __init__(self, *, today: datetime.date | None = None):
        super().__init__(max_attempts=1, retry_delay_seconds=0, rate_limit_wait_seconds=0)
        self._today = today

        self._fallback = None

    def chat(self, messages, *, system=None, fallback=None):
        self._fallback = fallback
        try:
            return super().chat(messages, system=system)
        finally:
            self._fallback = None

    def _generate(
        self, messages: list[Message], system: str | None, schema: dict | None
    ) -> Generation:
        last = messages[-1].content if messages else ""
        if schema is None:
            text = self._fallback if self._fallback is not None else last
        elif "strategy" in schema.get("properties", {}):
            text = json.dumps({"strategy": schema["properties"]["strategy"]["enum"][0]})
        else:
            asked = re.search(r"^Asked field: (\w+)", system or "", re.MULTILINE)
            text = json.dumps(
                extract(last, today=self._today, asked=asked.group(1) if asked else None)
            )
        return Generation(text=text, input_tokens=0, output_tokens=0)


def extract(text: str, *, today: datetime.date | None = None, asked: str | None = None) -> dict:
    """Read trip data from one message; unknown values are None."""
    today = today or datetime.date.today()
    lower = text.lower()
    result = dict.fromkeys(
        ("origin", "destination", "departure_earliest", "departure_latest",
         "return_earliest", "return_latest", "one_way",
         "travelers", "budget_amount", "budget_basis", "max_stops",
         "selected_option", "home_address", "accommodation_address",
         "access_mode", "egress_mode", "access_option", "egress_option",
         "return_access_mode", "return_access_option", "return_egress_mode", "return_egress_option",
         "suggest_kind", "plan_date", "plan_time", "plan_end", "suggest_near",
         "suggest_cuisine", "picked_place", "appointment", "appointment_place",
         "edit_action", "edit_target", "move_to_date", "stay_type", "day_start", "day_end")
    )
    result["cleared"] = []
    result["inferred"] = []
    result["intent"] = "trip_info"
    result["note"] = None
    # "ja", "passt" … confirm whatever the agent asked to confirm.
    agrees = re.fullmatch(
        r"(ja|jo|jep|jap|genau|passt|passt so|stimmt|richtig|ok|okay|yes|yep|correct|exactly)[.! ]*",
        lower.strip(),
    )
    result["confirmed"] = (
        ["origin", "destination", "departure", "return", "travelers"] if agrees else []
    )

    origin = re.search(r"\b(?:von|ab|aus|from)\s+" + _PLACE, text)
    destination = re.search(r"\b(?:nach|to)\s+" + _PLACE, text)
    # An answer to "where do you start?" names an address, not another city.
    if asked in _ADDRESS_FIELDS:
        origin = destination = None
    if origin:
        result["origin"] = origin.group(1)
    if destination:
        result["destination"] = destination.group(1)

    # Each part of the sentence is either about the way there or about the
    # way back: "am 20. Mai nach Lissabon und am 27. Mai zurück". Inside one
    # part, "bis" separates the two: "vom 20. bis 27. Mai".
    out_dates, back_dates = [], []
    in_range, was_return = False, False
    for part in re.split(r",(?!\s*\d{4})|;|\bund\b|\band\b", lower):
        is_return = asked == "return" or bool(
            re.search(r"\b(zurück|zurueck|rückflug|rückreise|heimflug|return|back)\b", part)
        )
        # "zurück zwischen 27. Mai und 30. Mai": the part after "und" belongs to the range.
        if in_range:
            is_return = was_return
        in_range, was_return = bool(re.search(r"\b(zwischen|between)\b", part)), is_return
        # "vom 20. bis 27. Mai", but not "bis zu 300 €" or "bis zu 2 Umstiege".
        until = re.search(r"\bbis(?: zum)?\b(?! zu\b)", part)
        if until and not is_return:
            out_dates += _dates(part[: until.start()], today)
            back_dates += _dated(part[until.end():], today)
        elif is_return:
            back_dates += _dated(part, today)
        else:
            out_dates += _dates(part, today)
    if out_dates:
        result["departure_earliest"] = min(out_dates).isoformat()
        result["departure_latest"] = max(out_dates).isoformat()
        # A return without a year is the next such date after the departure.
        # A year the user wrote is never changed: "zurück am 5.1.2027" stays 2027
        # even if that is before the departure; the trip state then rejects it.
        back_dates = [
            (date.replace(year=date.year + 1) if date < min(out_dates) and not explicit else date, explicit)
            for date, explicit in back_dates
        ]
    back_dates = [date for date, _ in back_dates]
    if back_dates:
        result["return_earliest"] = min(back_dates).isoformat()
        result["return_latest"] = max(back_dates).isoformat()
    if re.search(r"\b(nur hinflug|nur hin|ohne rückflug|kein rückflug|one way|one-way|oneway)\b", lower):
        result["one_way"] = True

    budget = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:€|euro\b|eur\b)", lower)
    if budget:
        result["budget_amount"] = float(budget.group(1).replace(",", "."))
        total = re.search(r"\b(insgesamt|gesamt|zusammen|total|in total)\b", lower)
        result["budget_basis"] = "trip_total" if total else "per_person"

    if re.search(r"\b(direkt|direktflug|nonstop|non-stop|ohne umstieg|ohne zwischenstopp)", lower):
        result["max_stops"] = 0
    else:
        stops = re.search(
            r"\b(?:max(?:imal)?\.?|höchstens|at most)\s+" + _NUMBER + r"\s*(?:x\s*)?" + _STOPS, lower
        )
        if stops:
            result["max_stops"] = _number(stops.group(1))

    people = re.search(r"\b" + _NUMBER + r"\s+" + _PEOPLE + r"\b", lower)
    if people:
        result["travelers"] = _number(people.group(1))
    else:
        for words, count in _GROUP_WORDS.items():
            if re.search(r"\b" + words + r"\b", lower):
                result["travelers"] = count
                break

    # A bare answer to the question the agent just asked, e.g. "Berlin" or "2".
    bare = text.strip().strip(".!")
    if asked in ("origin", "destination") and result[asked] is None:
        if _looks_like_a_place(bare):
            result[asked] = bare
    elif asked == "travelers" and result["travelers"] is None:
        if bare.lower() in _NUMBER_WORDS or bare.isdigit():
            result["travelers"] = _number(bare.lower())
    _door_to_door(result, text, lower, bare, asked)
    _day_plan(result, text, lower, bare, asked)
    # A message without any trip data is small talk, not a search request.
    said_something = result["confirmed"] or any(
        result[name] is not None
        for name in result
        if name not in ("inferred", "confirmed", "cleared", "intent", "note")
    )
    if not said_something:
        result["intent"] = "smalltalk"
    return result


def _door_to_door(result: dict, text: str, lower: str, bare: str, asked: str | None) -> None:
    """Picking a connection, the two addresses and the way to the airport."""
    chooses = re.search(r"\b(nehme|nimm|nehmen|wähle|buche|take|choose|pick)\b", lower)
    if asked == "selected_option" or chooses:
        numbered = re.search(r"\b(?:nummer|nr\.?|option|verbindung|flug|number)\s*(\d+)\b", lower)
        ordinal = re.search(r"\b(" + "|".join(_ORDINALS) + r")\b", lower)
        if numbered:
            result["selected_option"] = int(numbered.group(1))
        elif ordinal:
            result["selected_option"] = _ORDINALS[ordinal.group(1)]
        elif asked == "selected_option" and bare.isdigit():
            result["selected_option"] = int(bare)

    # The way back of a round trip: "für den Rückweg zum Flughafen", "… nach Hause".
    back = re.search(r"\b(rückweg|rueckweg|rückreise|rückfahrt|zurück|heimweg|way back)\b", lower)
    back_home = re.search(r"\b(nach hause|heim|heimweg|home)\b", lower)
    back_kind = None
    if back or back_home:
        back_kind = "return_egress" if back_home else "return_access"

    # "Variante 2": one of the listed ways to the airport or to the accommodation.
    way = re.search(r"\b(?:variante|möglichkeit|moeglichkeit|weg)\s*(?:nummer\s*|nr\.?\s*)?(\d)\b", lower)
    if way:
        to_stay = re.search(r"\b(hotel|unterkunft|accommodation)\b", lower)
        kind = back_kind or ("egress" if to_stay else "access")
        result[f"{kind}_option"] = int(way.group(1))
        result["selected_option"] = None

    # With a lead-in ("ich wohne in der …") an address is taken when it looks
    # like one or was asked for; a bare answer only when it was asked for and
    # the message holds no trip data.
    for name, pattern in (("home_address", _HOME), ("accommodation_address", _STAY)):
        found = pattern.search(text)
        if found and (asked == name or _STREET.search(found.group(1))):
            result[name] = _address(found.group(1))
    trip_data = any(
        result[name] is not None
        for name in ("departure_earliest", "return_earliest", "travelers", "budget_amount",
                     "max_stops", "one_way", "selected_option", "access_option", "egress_option",
                     "return_access_option", "return_egress_option")
    )
    mode = None
    if re.search(r"\btaxi\b", lower):
        mode = "taxi"
    elif re.search(r"\b(mit dem auto|mit auto|eigenes auto|by car)\b", lower):
        mode = "car"
    elif re.search(r"\b(bahn|s-bahn|u-bahn|bus|öffis|öpnv|public transport)\b", lower):
        mode = "transit"
    elif re.search(r"\b(zu fuß|zu fuss|laufe|laufen|gehe ich|on foot|walk)\b", lower):
        mode = "walk"
    # "mit dem Taxi" alone is an answer about the means of transport, not an address.
    only_mode = mode is not None and not _STREET.search(bare)
    # A question ("Welche Restaurants gibt es?") or a pick ("Nummer 2") is no address either.
    other = (
        "?" in bare or re.match(r"(nummer|nr\.?|option|variante|möglichkeit)\s*\d", bare.lower())
        # "Taxi für den Rückweg" is about the way back, not an address.
        or (mode is not None and back_kind is not None)
    )
    if asked in _ADDRESS_FIELDS and result[asked] is None and not trip_data and len(bare) > 2 and not other:
        if not result["confirmed"] and not only_mode and bare.lower() not in _NOT_A_PLACE:
            result[asked] = _address(bare)
    if mode and back_kind:
        if not (back_kind == "return_access" and mode == "car"):
            result[f"{back_kind}_mode"] = mode
    elif mode:
        # The sentence itself says which way is meant; otherwise the open question does.
        if re.search(r"\b(zum flughafen|to the airport)\b", lower):
            to_stay = False
        elif re.search(r"\b(zum hotel|zur unterkunft|vom flughafen|to the hotel|from the airport)\b", lower):
            to_stay = True
        else:
            to_stay = asked == "accommodation_address" or result["accommodation_address"]
        if to_stay and mode != "car":
            result["egress_mode"] = mode
        elif not to_stay:
            result["access_mode"] = mode


# The days of the stay: appointments, sights, restaurants.
_CUISINES = {
    "italienisch": "italian", "italiener": "italian", "pizza": "pizza", "sushi": "sushi",
    "japanisch": "japanese", "fisch": "seafood", "portugiesisch": "portuguese",
    "vegetarisch": "vegetarian", "vegan": "vegan", "indisch": "indian", "chinesisch": "chinese",
    "burger": "burger", "tapas": "tapas",
}
_RANGE = re.compile(r"\bvon\s+(\d{1,2})(?:[:.](\d{2}))?\s*(?:uhr\s*)?bis\s+(\d{1,2})(?:[:.](\d{2}))?\s*uhr")
_AT = re.compile(r"\b(?:um|ab|gegen|at)\s+(\d{1,2})(?:[:.](\d{2}))?\s*uhr")
_APPOINTMENT = re.compile(
    r"\bbis\s+\d{1,2}(?:[:.]\d{2})?\s*uhr\s+(?:eine[nrm]?\s+|ein\s+|das\s+|die\s+|den\s+)?([^,.;?!]+?)"
    r"(?:\s+(?:in der|in dem|im|in|am|bei|an der)\s+([^,.;?!]+))?(?=[,.;?!]|$)", re.IGNORECASE,
)
_NEAR = re.compile(r"in der nähe (?:von |vom |des |der )?([^,.?!]+)", re.IGNORECASE)
# "Unterkunft suchen", "ich habe noch kein Hotel", "zeig mir Hotels in Alfama".
_STAY_SEARCH = re.compile(
    r"\b(?:unterkunft|unterkünfte|hotel|hotels|hostel|hostels|pension|ferienwohnung|übernachtung)\s+"
    r"(?:suchen|finden|vorschlagen|empfehlen|zeigen)\b"
    r"|\blieber\s+(?:hotels|hostels|pensionen|apartments|ferienwohnungen)\b"
    r"|\b(?:such|suche|suchen|find|finde|zeig|zeige|empfiehl|welche|was für)\b[^.?!]*"
    r"\b(?:unterkunft|unterkünfte|hotel|hotels|hostel|hostels|pension|pensionen|apartments?|ferienwohnung|ferienwohnungen|zum übernachten)\b"
    r"|\bnoch (?:keine|kein|keinen)\s+(?:unterkunft|hotel|hostel|zimmer)\b"
    r"|\bgibt es\b[^.?!]*\b(?:hotels|unterkünfte|hostels|pensionen|apartments|ferienwohnungen)\b",
    re.IGNORECASE,
)
_STAY_TYPES = (
    ("any", r"\b(alle unterkünfte|egal was|alle arten)\b"),
    ("hostel", r"\bhostels?\b"),
    ("guest_house", r"\b(pension|pensionen|gästehaus|gästehäuser|b&b)\b"),
    ("apartment", r"\b(apartments?|ferienwohnung|ferienwohnungen)\b"),
    ("hotel", r"\bhotels?\b"),
)
_STAY_AREA = re.compile(
    r"\b(?:hotels?|unterkunft|unterkünfte|hostels?|pensionen|apartments?|ferienwohnungen)\s+"
    r"(?:in|im|bei|am)\s+([^,.?!]+)", re.IGNORECASE,
)
# Changes to what is planned: "streich das Restaurant", "verschieb das Museum auf 15 Uhr".
_REMOVE = re.compile(
    r"\b(?:streich|streiche|lösch|lösche|entfern|entferne|nimm|cancel|remove)\b\s+(.+?)"
    r"(?:\s+(?:wieder\s+)?(?:raus|heraus|weg))?(?=\s+(?:am|vom|von|aus|für)\b|[,.;?!]|$)", re.IGNORECASE,
)
_MOVE = re.compile(
    r"\b(?:verschieb|verschiebe|verleg|verlege|move)\b\s+(.+?)(?=\s+(?:auf|um|am|nach|in den|to)\b|[,.;?!]|$)",
    re.IGNORECASE,
)
_CLEAR = re.compile(
    r"\b(?:mach|mache)\b.*?\b(?:leer|frei)\b|\balles\b.*?\b(?:streichen|löschen|raus)\b"
    r"|\b(?:tag|plan)\b.*?\b(?:leeren|zurücksetzen)\b", re.IGNORECASE,
)
_SHOW = re.compile(
    r"\b(?:zeig|zeige)\b.*?\b(?:tag|plan|\d{1,2}\.)|\bwas habe ich\b.*?\bvor\b"
    r"|\büberarbeiten\b|\bwie sieht\b.*?\b(?:tag|plan)\b", re.IGNORECASE,
)
_ARTICLE = re.compile(r"^(?:bitte\s+)?(?:das|den|die|der|dem|mein|meinen|meine|the)\s+", re.IGNORECASE)
# Where a day starts and ends: "am Dienstag starte ich am Hotel", "danach zurück zur Unterkunft".
_STAY_WORD = r"(?:hotel|unterkunft|hostel|apartment|ferienwohnung)"
_BOTH_ENDS = re.compile(r"\bhin und zurück\b[^.?!]*\b" + _STAY_WORD + r"\b|\b" + _STAY_WORD + r"\b[^.?!]*\bhin und zurück\b")
_FROM_STAY = re.compile(
    r"\b(?:starte|starten|beginne|beginnen|los)\b[^.?!]*\b" + _STAY_WORD + r"\b"
    r"|\b(?:vom|von der|von dem|ab der|ab dem)\s+" + _STAY_WORD + r"\s+(?:aus|los)\b"
)
_TO_STAY = re.compile(
    r"\b(?:zurück|wieder)\s+(?:zur|zum|ins|in die|in das|in mein|zu meiner|zu meinem)\s+" + _STAY_WORD + r"\b"
    r"|\b" + _STAY_WORD + r"\b[^.?!]*\bdorthin zurück\b"
)


def _day_ends(lower: str) -> tuple[str | None, str | None] | None:
    """("stay", None) for "ich starte am Hotel", (None, "stay") for "danach zurück ins Hotel"."""
    if re.search(r"\bflughafen\b", lower):
        # "Vom Hotel zurück zum Flughafen" is about the way to the flight.
        return None
    if _BOTH_ENDS.search(lower):
        return "stay", "stay"
    start = "stay" if _FROM_STAY.search(lower) else None
    end = "stay" if _TO_STAY.search(lower) else None
    return (start, end) if start or end else None
_TO_TIME = re.compile(r"\bauf\s+(\d{1,2})(?:[:.](\d{2}))?\s*uhr")


def _target(text: str) -> str | None:
    """ "das Restaurant" -> "Restaurant", "Nummer 2" -> "2" """
    text = _ARTICLE.sub("", text.strip())
    numbered = re.match(r"(?:nummer|nr\.?|eintrag|punkt)\s*(\d+)$", text, re.IGNORECASE)
    if numbered:
        return numbered.group(1)
    return text or None


def _hhmm(hour: str, minute: str | None) -> str | None:
    return f"{int(hour):02d}:{minute or '00'}" if int(hour) < 24 else None


def _day_plan(result: dict, text: str, lower: str, bare: str, asked: str | None) -> None:
    """Appointments, wishes for sights or restaurants, and picks from a list of places."""
    food = re.search(r"\b(restaurants?|essen gehen|abendessen|mittagessen|etwas essen)\b", lower)
    sights = re.search(
        r"\b(sehenswürdigkeit\w*|sightseeing|museum|museen|ansehen|anschauen|besichtigen|unternehmen)\b", lower
    )
    span = _RANGE.search(lower)
    appointment = _APPOINTMENT.search(text) if span else None
    stays = _STAY_SEARCH.search(lower)
    remove, move = _REMOVE.search(text), _MOVE.search(text)
    edit = None
    if _CLEAR.search(lower):
        edit = "clear_day"
    elif move:
        edit = "move"
    elif remove and not re.match(r"(?:nimm)\b", remove.group(0).lower()):
        edit = "remove"
    elif remove and re.search(r"\b(raus|heraus|weg)\b", lower):
        # "Nimm das Museum wieder raus" removes; "nimm die erste" picks.
        edit = "remove"
    elif _SHOW.search(lower):
        edit = "show_day"

    number = None
    if asked == "picked_place":
        numbered = re.search(r"\b(?:nummer|nr\.?|option|platz)\s*(\d+)\b", lower)
        ordinal = re.search(r"\b(" + "|".join(_ORDINALS) + r"|erstes|zweites|drittes)\b", lower)
        leading = re.match(r"\s*(\d+)\b(?!\s*(?:uhr|:|\.))", lower)
        if result["selected_option"] is not None:
            number = result["selected_option"]
        elif numbered:
            number = int(numbered.group(1))
        elif ordinal:
            number = _ORDINALS.get(ordinal.group(1)) or {"erstes": 1, "zweites": 2, "drittes": 3}[ordinal.group(1)]
        elif leading:
            number = int(leading.group(1))
    # The answer to "at what time?": a bare time such as "10 Uhr", "um 14:30", "gegen 9".
    clock = None
    if asked == "plan_time" and not (food or sights or appointment or stays or edit):
        clock = re.fullmatch(
            r"\s*(?:um|gegen|ab|at)?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:uhr|h)?\s*[.!]?\s*", lower
        )
        if clock and _hhmm(clock.group(1), clock.group(2)):
            result["plan_time"] = _hhmm(clock.group(1), clock.group(2))
            # "10" answers the question for a time: it is not a number of people or an address.
            for name in ("travelers", "home_address", "accommodation_address", "selected_option"):
                result[name] = None
            return
        if span:
            # "von 10 bis 13 Uhr": start and end.
            result["plan_time"] = _hhmm(span.group(1), span.group(2))
            result["plan_end"] = _hhmm(span.group(3), span.group(4))
            return
    ends = None if asked in _ADDRESS_FIELDS else _day_ends(lower)
    if not (food or sights or appointment or number is not None or stays or edit or ends):
        return

    # A date in such a message is a day of the stay, not a new travel date.
    result["plan_date"] = result["departure_earliest"] or result["return_earliest"]
    for name in ("departure_earliest", "departure_latest", "return_earliest", "return_latest"):
        result[name] = None
    at = _AT.search(lower)
    if span:
        result["plan_time"] = _hhmm(span.group(1), span.group(2))
        result["plan_end"] = _hhmm(span.group(3), span.group(4))
    elif at:
        result["plan_time"] = _hhmm(at.group(1), at.group(2))
    if appointment:
        result["appointment"] = appointment.group(1).strip()
        result["appointment_place"] = (appointment.group(2) or "").strip() or None
    if ends:
        # Where the day starts and ends: no address and no other city.
        result["day_start"], result["day_end"] = ends
        for name in ("home_address", "accommodation_address", "origin", "destination"):
            result[name] = None
        # "Danach gehe ich zurück" is not a wish to walk to the airport.
        for name in [name for name in result if name.endswith("_mode")]:
            result[name] = None
    if number is not None:
        # The number picks a place, not a flight.
        result["picked_place"] = number
        result["selected_option"] = None
    if edit:
        # A change to the plan: nothing is searched, nothing picked, no address given.
        result["edit_action"] = edit
        result["picked_place"] = None
        for name in ("home_address", "accommodation_address", "origin", "destination"):
            result[name] = None
        found = move if edit == "move" else remove if edit == "remove" else None
        if found:
            result["edit_target"] = _target(found.group(1))
        if edit == "move":
            to_time = _TO_TIME.search(lower)
            if to_time:
                result["plan_time"] = _hhmm(to_time.group(1), to_time.group(2))
            # One date in a move is the day it goes to.
            result["move_to_date"], result["plan_date"] = result["plan_date"], None
        return
    if stays:
        # A search for a place to stay: not an address, not a day.
        result["suggest_kind"] = "accommodation"
        result["accommodation_address"] = result["plan_date"] = None
        result["picked_place"] = None
        result["stay_type"] = next((kind for kind, words in _STAY_TYPES if re.search(words, lower)), None)
        area = _NEAR.search(text) or _STAY_AREA.search(text)
        if area:
            result["suggest_near"] = area.group(1).strip()
            for name in ("origin", "destination"):
                if result[name] and result[name] in result["suggest_near"]:
                    result[name] = None
        return
    if food:
        result["suggest_kind"] = "restaurants"
        result["suggest_cuisine"] = next(
            (kind for word, kind in _CUISINES.items() if re.search(r"\b" + word, lower)), None
        )
    elif sights and not appointment:
        result["suggest_kind"] = "sights"
    near = _NEAR.search(text)
    if near and result["suggest_kind"]:
        result["suggest_near"] = near.group(1).strip()
        # "in der Nähe von Belém" names a place there, not the city to fly from.
        for name in ("origin", "destination"):
            if result[name] and result[name] in result["suggest_near"]:
                result[name] = None


def _address(text: str) -> str:
    """"Florastraße 10 in Pankow." -> "Florastraße 10, Pankow"."""
    text = re.split(r"\s+(?:und|and)\s+(?:ich|wir|i|we)\b", text.strip(), maxsplit=1)[0]
    return re.sub(r"\s+in\s+", ", ", text.strip(" .!"))


def _looks_like_a_place(text: str) -> bool:
    words = text.split()
    if not words or len(words) > 3 or re.search(r"\d", text):
        return False
    if len(words) == 1:
        return text.lower() not in _NOT_A_PLACE
    return all(word[0].isupper() for word in words)


def _number(text: str) -> int:
    return int(text) if text.isdigit() else _NUMBER_WORDS[text]


def _dates(lower: str, today: datetime.date) -> list[datetime.date]:
    return [date for date, _ in _dated(lower, today)]


def _dated(lower: str, today: datetime.date) -> list[tuple[datetime.date, bool]]:
    """The dates in a text, each with whether the user wrote its year."""
    found: list[tuple[datetime.date, bool]] = []
    for year, month, day in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", lower):
        _add(found, int(year), int(month), int(day), today)
    # 20.05.2027, 20.5.27, 20.5.
    for day, month, year in re.findall(r"\b(\d{1,2})\.\s?(\d{1,2})\.(\d{4}|\d{2})?(?!\d)", lower):
        full_year = int(year) + (2000 if year and len(year) == 2 else 0) if year else None
        _add(found, full_year, int(month), int(day), today)
    # 20. Mai, 20. Mai 2027, May 20
    names = "|".join(sorted(_MONTHS, key=len, reverse=True))
    for day, name, year in re.findall(rf"\b(\d{{1,2}})\.?\s+({names})\b\.?(?:\s+(\d{{4}}))?", lower):
        _add(found, int(year) if year else None, _MONTHS[name], int(day), today)
    for name, day, year in re.findall(
        rf"\b({names})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", lower
    ):
        _add(found, int(year) if year else None, _MONTHS[name], int(day), today)
    return found


def _add(found, year, month, day, today):
    try:
        if year is None:
            # Without a year, the next such date that is not in the past.
            date = datetime.date(today.year, month, day)
            if date < today:
                date = datetime.date(today.year + 1, month, day)
        else:
            date = datetime.date(year, month, day)
    except ValueError:
        return
    if all(date != known for known, _ in found):
        found.append((date, year is not None))
