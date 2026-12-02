"""Planning the days of the stay: own appointments, sights, restaurants, and
the search for an accommodation.

Once a connection is chosen, the user can fill the days at the destination:

    "Am 14.12. habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum"
        -> an appointment on that day
    "Welche Restaurants gibt es danach in der Nähe?"
        -> a list of restaurants near the last entry of the day
    "Nummer 2 um 19 Uhr"  (or a click on a card)
        -> that restaurant becomes an entry of the day
    "Verschieb das Restaurant auf 20 Uhr" / "Streich das Castelo" / "Mach den 15. leer"
        -> the entry is moved or removed; nothing is changed in the plan by hand
    "Zeig mir den 15.12." / "Ich will den Tag noch einmal überarbeiten"
        -> the entries of that day, numbered, and how to change them
    "Ich habe noch keine Unterkunft, zeig mir Hotels in Alfama"
        -> a list of accommodation; a pick becomes the accommodation of the trip
           (agent/door_to_door.py plans the ways from and to the airport)

An entry without a time is asked about: "Um wie viel Uhr möchtest du bei … sein?"
The next message may answer with just "10 Uhr". Which entry the question was
about is kept for exactly that one turn (`Itinerary.awaiting_time`). Without
an answer the entry stays an open idea of its day; the plan shows it apart
from the timeline, and a time picked there arrives here as a click
(`entry_answers`).

Where a day starts and ends is not assumed either: "am Dienstag starte ich am
Hotel", "danach zurück zur Unterkunft" or a click in the plan says so
(`end_answers`, `Itinerary.set_day_end`); only then the way from or to the
accommodation is planned.

The code decides what is searched, where and for which day, and writes every
name, distance and opening hour into the answer. The LLM only reads what the
user wants (`extras`) and writes one sentence around it. Places come from the
Journey Planner (POST /place-search) and are never invented: there are no
ratings and no room prices in the data, so the agent never calls a place
"good" or "the best" and never names a price per night.

The ways between the entries of a day are planned in agent/day_ways.py; this
module only says which days changed (`DayStep.dates`).
"""

import datetime
import math
import re
import unicodedata
from dataclasses import dataclass, field

from agent import local_info, texts
from agent.planner_client import PlannerUnavailable
from planning.itinerary import (
    ACCOMMODATION,
    DAY_ENDS,
    EGRESS,
    MAIN,
    RETURN,
    RETURN_ACCESS,
    Itinerary,
    shift,
)

KINDS = ("sights", "restaurants", "accommodation")
STAYS = "accommodation"
EDITS = ("remove", "move", "clear_day", "show_day")
#: Kinds of accommodation the user can ask for; "any" means all of them.
STAY_TYPES = ("hotel", "hostel", "guest_house", "apartment", "any")
#: Without a wish the list shows hotels: in a city centre the nearest places
#: of all kinds are mostly hostels, which is rarely what "a place to stay" means.
DEFAULT_STAY_TYPE = "hotel"
#: How many places one list offers.
LIST_LENGTH = 6
#: A visit or a meal is planned for this long unless the user says otherwise.
DEFAULT_MINUTES = 90
#: A place for a day of the stay lies at most this far from the destination.
#: Further away it is a wrong match of the address search: a café of the same
#: name in another city would otherwise get a "way" of several hours by train.
MAX_KM_FROM_DESTINATION = 80
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_HOTEL = re.compile(r"\b(hotel|unterkunft|hostel|ferienwohnung|apartment|accommodation)\b", re.IGNORECASE)
# Words that mean a kind of entry instead of a name: "streich das Restaurant".
_KIND_WORDS = {
    "restaurant": ("restaurant", "essen", "abendessen", "mittagessen", "dinner", "lunch"),
    "appointment": ("termin", "appointment"),
    "sight": ("sehenswürdigkeit", "sehenswuerdigkeit", "besichtigung", "sight"),
}


@dataclass
class DayStep:
    """What a turn about the days of the stay did."""

    #: For the LLM: what happened, in a few words.
    done: list[str] = field(default_factory=list)
    #: Blocks the code appends to the answer.
    details: list[str] = field(default_factory=list)
    closing: str | None = None
    #: What could not be used, with the reason the user is told.
    problems: dict[str, str] = field(default_factory=dict)
    #: A new list of places for the chat, or None.
    suggestions: dict | None = None
    #: The days whose entries changed or were shown: their ways are reported.
    dates: list[str] = field(default_factory=list)
    #: A place picked from a list that belongs to no day: it waits for the day.
    pending_pick: dict | None = None

    def touch(self, date: str) -> None:
        if date not in self.dates:
            self.dates.append(date)


def extras(data: dict) -> dict:
    """The day-plan answers in the LLM's reading of a message, cleaned."""
    found: dict = {}
    if data.get("suggest_kind") in KINDS:
        found["suggest_kind"] = data["suggest_kind"]
    for name in ("plan_date", "move_to_date"):
        try:
            found[name] = datetime.date.fromisoformat(str(data.get(name))).isoformat()
        except ValueError:
            pass
    for name in ("plan_time", "plan_end"):
        clock = _clock(data.get(name))
        if clock:
            found[name] = clock
    for name in ("suggest_near", "suggest_cuisine", "appointment", "appointment_place", "edit_target"):
        value = data.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and name == "edit_target":
            value = str(value)
        if isinstance(value, str) and value.strip():
            found[name] = value.strip()[:120]
    number = data.get("picked_place")
    if isinstance(number, int) and not isinstance(number, bool):
        found["picked_place"] = number
    if data.get("edit_action") in EDITS:
        found["edit_action"] = data["edit_action"]
    if data.get("stay_type") in STAY_TYPES:
        found["stay_type"] = data["stay_type"]
    for end in DAY_ENDS:
        if data.get(f"day_{end}") in ("stay", "open"):
            found[f"day_{end}"] = data[f"day_{end}"]
    return found


def end_answers(clicked) -> dict | None:
    """A click in the plan on where a day starts or ends, as day-plan answers.

    `clicked` is {"date": "2026-12-08", "start": "stay"} (or "end", or both;
    "open" takes it back). None if it is not that.
    """
    if not isinstance(clicked, dict):
        return None
    try:
        date = datetime.date.fromisoformat(str(clicked.get("date"))).isoformat()
    except ValueError:
        return None
    ends = {end: clicked[end] for end in DAY_ENDS if end in clicked}
    if not ends or set(clicked) - {"date", *DAY_ENDS} or any(value not in ("stay", "open") for value in ends.values()):
        return None
    return {"plan_date": date, **{f"day_{end}": value for end, value in ends.items()}}


def entry_answers(clicked) -> dict | None:
    """A click on an entry of a day, as day-plan answers.

    `clicked` is {"date", "title", "start": "14:00"} (optionally "end") to give
    the entry a time, or {"date", "title", "remove": true} to take it out.
    None if it is not that.
    """
    if not isinstance(clicked, dict) or set(clicked) - {"date", "title", "start", "end", "remove"}:
        return None
    try:
        date = datetime.date.fromisoformat(str(clicked.get("date"))).isoformat()
    except ValueError:
        return None
    title = clicked.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    answers = {"plan_date": date, "edit_target": title.strip()[:200], "exact_target": True}
    if clicked.get("remove") is True and "start" not in clicked and "end" not in clicked:
        return {**answers, "edit_action": "remove"}
    start, end = _clock(clicked.get("start")), _clock(clicked.get("end"))
    if "remove" in clicked or not start or ("end" in clicked and not end) or (end and end <= start):
        return None
    return {**answers, "edit_action": "move", "plan_time": start, **({"plan_end": end} if end else {})}


def click_text(answers: dict) -> str:
    """What a click says, in the user's words: the chat shows it as their message."""
    when = texts.weekday(answers["plan_date"])
    if "edit_action" in answers:
        title = answers["edit_target"]
        if answers["edit_action"] == "remove":
            # The date already ends with a full stop: "… am Samstag, 22.05."
            return f"Streich „{title}“ am {when}"
        span = answers["plan_time"] + (f"–{answers['plan_end']}" if answers.get("plan_end") else "")
        return f"„{title}“ am {when} um {span} Uhr."
    start, end = answers.get("day_start"), answers.get("day_end")
    parts = []
    if start == "stay":
        parts.append("starte ich an der Unterkunft")
    if end == "stay":
        parts.append("gehe ich danach zurück zur Unterkunft" if not parts else "gehe danach dorthin zurück")
    if start == "open":
        parts.append("ist offen, wo ich starte")
    if end == "open":
        parts.append("ist offen, wohin ich danach gehe" if not parts else "wohin ich danach gehe")
    return f"Am {when} " + " und ".join(parts) + "."


def _clock(value) -> str | None:
    match = _TIME.match(value.strip()) if isinstance(value, str) else None
    return f"{int(match.group(1)):02d}:{match.group(2)}" if match else None


def _later(clock: str, minutes: int) -> str:
    moment = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(clock))
    return (moment + datetime.timedelta(minutes=minutes)).strftime("%H:%M")


def _minutes(start: str, end: str) -> int:
    first = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(start))
    second = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(end))
    return round((second - first).total_seconds() / 60)


def stay(itinerary: Itinerary) -> tuple[str, str | None] | None:
    """First and last day at the destination (the last is None for a one-way trip)."""
    return itinerary.stay()


def entries(itinerary: Itinerary) -> list[dict]:
    """The entries of the days, short, for the LLM that reads a message about them."""
    return [
        {"date": item["date"], "start": item.get("start"), "title": item["title"], "kind": item["kind"]}
        for item in itinerary.items
    ]


def stay_pick(answers: dict, suggestions: dict | None, picked_id: str | None) -> tuple[dict | None, str | None]:
    """The accommodation the user picked from the last list, if that list offered accommodation.

    Returns (place, None), or (None, reason) if the number is not in the list,
    or (None, None) if this message picks no accommodation.
    """
    if (suggestions or {}).get("kind") != STAYS:
        return None, None
    places = suggestions.get("places") or []
    if picked_id is not None:
        return next((place for place in places if place.get("id") == picked_id), None), None
    number = answers.get("picked_place")
    if number is None:
        return None, None
    if not 1 <= number <= len(places):
        return None, f"The list has {len(places)} places to stay; ask for a number from 1 to {len(places)}."
    return places[number - 1], None


def advance(
    itinerary: Itinerary,
    answers: dict,
    *,
    state,
    planner,
    suggestions: dict | None = None,
    picked_id: str | None = None,
    focus_date: str | None = None,
    awaiting: dict | None = None,
    awaiting_pick: dict | None = None,
) -> DayStep | None:
    """Apply what the user said about the days. None if the message is about something else.

    `focus_date` is the day the user has open in the plan: a message that
    names no day is about that one. `awaiting` is the entry the agent asked
    the time for with its last reply: a message that only names a time
    answers that question. `awaiting_pick` is a place picked from a list
    without a day: a message that only names a day puts it there.
    """
    # A pick from a list of accommodation is not an entry of a day (see `stay_pick`).
    picks = (suggestions or {}).get("kind") != STAYS
    picking = picks and ("picked_place" in answers or picked_id is not None)
    # "Lieber Hostels" after a list of accommodation is a new list of that kind.
    if "stay_type" in answers and "suggest_kind" not in answers and not picks:
        answers = {**answers, "suggest_kind": STAYS}
    ends = {end: answers[f"day_{end}"] for end in DAY_ENDS if f"day_{end}" in answers}
    wants = (
        "appointment" in answers or "suggest_kind" in answers or "edit_action" in answers or picking
        or bool(ends)
    )
    # Only a time, right after the question for one: the answer to that question.
    timing = awaiting is not None and "plan_time" in answers and not wants
    # Only a day, right after the question "on which day?": the answer to that question.
    dating = awaiting_pick is not None and "plan_date" in answers and not wants and not timing
    if not wants and not timing and not dating:
        return None
    step = DayStep()
    days = stay(itinerary)
    if days is None:
        step.problems["day_plan"] = "No connection is chosen yet. The days can be planned after that."
        return step
    if focus_date and (focus_date < days[0] or (days[1] and focus_date > days[1])):
        focus_date = None
    city = state.value("destination")

    # 0. The answer to "at what time do you want to be there?".
    asked_next = None
    if timing:
        asked_next = _set_time(itinerary, answers, awaiting, step)
    if dating:
        # The answer to "on which day?": the place that waited goes into that day.
        date = _day(answers["plan_date"], days, step, required=True)
        if date is None:
            step.pending_pick = awaiting_pick
        else:
            place = awaiting_pick["place"]
            start = answers.get("plan_time") or awaiting_pick.get("start")
            end = answers.get("plan_end") or awaiting_pick.get("end") or (
                _later(start, DEFAULT_MINUTES) if start else None
            )
            item = itinerary.add_item({
                "date": date, "start": start, "end": end,
                "kind": "restaurant" if place.get("kind") == "restaurant" else "sight",
                "title": place["name"], "place": place,
            })
            step.done.append("place added to the day")
            step.details.append(texts.day_item(item, _warning(itinerary, item)))
            step.touch(date)
            if not start:
                asked_next = item

    # 1. Change what is already planned.
    if "edit_action" in answers:
        _edit(itinerary, answers, days, step, focus_date)

    # 2. An appointment of the user's own.
    appointment_end = None
    if "appointment" in answers:
        date = _day(answers.get("plan_date") or focus_date, days, step, required=True)
        if date:
            place = _appointment_place(answers.get("appointment_place"), city, planner, itinerary, step)
            start, end = answers.get("plan_time"), answers.get("plan_end")
            item = itinerary.add_item({
                "date": date, "start": start, "end": end, "kind": "appointment",
                "title": answers["appointment"], "place": place,
            })
            appointment_end = end
            step.done.append("appointment stored")
            step.details.append(texts.day_item(item, _warning(itinerary, item)))
            step.touch(date)
            if not start:
                asked_next = item

    # 3. A place picked from the last list.
    place = _picked(answers, suggestions, picked_id, step) if picking else None
    if place is not None:
        date = _day(
            answers.get("plan_date") or suggestions.get("date") or focus_date, days, step, required=True
        )
        if not date and not (answers.get("plan_date") or suggestions.get("date") or focus_date):
            # The list belongs to no day and the message names none: keep the pick and ask.
            start = answers.get("plan_time")
            step.pending_pick = {
                "place": place, "start": start,
                "end": answers.get("plan_end") or (_later(start, DEFAULT_MINUTES) if start else None),
            }
            step.closing = texts.day_ask_day(place["name"])
        if date:
            start = answers.get("plan_time") or suggestions.get("time")
            end = answers.get("plan_end") or (_later(start, DEFAULT_MINUTES) if start else None)
            item = itinerary.add_item({
                "date": date, "start": start, "end": end,
                "kind": "restaurant" if place.get("kind") == "restaurant" else "sight",
                "title": place["name"], "place": place,
            })
            step.done.append("place added to the day")
            step.details.append(texts.day_item(item, _warning(itinerary, item)))
            step.touch(date)
            if not start:
                asked_next = item

    # 4. A list of sights, restaurants or accommodation.
    if answers.get("suggest_kind") == STAYS:
        _stays(itinerary, answers, city, days, state, planner, step)
    elif "suggest_kind" in answers:
        kind = answers["suggest_kind"]
        date = _day(
            answers.get("plan_date") or focus_date or (suggestions or {}).get("date") or days[0],
            days, step, required=False,
        )
        # "Danach": after the appointment of the same message.
        time = appointment_end or answers.get("plan_time")
        center = _center(itinerary, answers, city, planner, date, time, step) if date else None
        if center:
            places = _search(planner, kind, center, step, cuisine=answers.get("suggest_cuisine"))
            if places:
                step.suggestions = {
                    "kind": kind, "date": date, "time": time, "near": center, "places": places,
                }
                step.done.append(f"list of {kind}")
                step.details.append(texts.place_list(kind, places, date, center["label"]))
                step.closing = texts.PLACE_LIST_CLOSING[kind]

    # 5. Where the day starts and ends: at the accommodation, or open again.
    if ends:
        _ends(itinerary, ends, answers.get("plan_date") or focus_date, days, step)

    # An entry without a time: ask for it, unless a list is shown, which has its own closing.
    if asked_next is not None and step.closing is None:
        step.closing = texts.day_ask_time(asked_next["title"])
        itinerary.awaiting_time = {"date": asked_next["date"], "title": asked_next["title"]}
    return step


def _set_time(itinerary: Itinerary, answers: dict, awaiting: dict, step: DayStep) -> dict | None:
    """Give the entry the agent asked about its time. Returns the next entry of that day without one."""
    item = next(
        (entry for entry in itinerary.items
         if entry["date"] == awaiting["date"] and entry["title"] == awaiting["title"] and not entry.get("start")),
        None,
    )
    if item is None:
        step.problems["plan_time"] = (
            f"The entry {awaiting['title']!r} is no longer waiting for a time. Ask which entry the time is for."
        )
        return None
    start = answers["plan_time"]
    # A visit or a meal gets the usual length; an appointment of the user's own has no guessed end.
    end = answers.get("plan_end") or (None if item["kind"] == "appointment" else _later(start, DEFAULT_MINUTES))
    timed = {**item, "start": start, "end": end}
    itinerary.remove_item(item)
    itinerary.add_item(timed)
    step.done.append("time set")
    step.details.append(texts.day_item(timed, _warning(itinerary, timed)))
    step.touch(timed["date"])
    return next((entry for entry in itinerary.day_items(timed["date"]) if not entry.get("start")), None)


def _search(planner, kind: str, center: dict, step: DayStep, *, cuisine=None, category=None) -> list[dict]:
    """Places from the planner; an empty list with the reason in `step.problems` if there are none."""
    try:
        places = planner.place_search(kind, center, limit=LIST_LENGTH, cuisine=cuisine, category=category)
    except PlannerUnavailable:
        step.problems["suggestions"] = (
            "The search for places cannot be reached right now. Ask to try again in a moment."
        )
        return []
    if not places:
        other = "another place or another kind of food"
        if kind == STAYS:
            other = "another place, or another kind of accommodation (hotel, hostel, guest house, apartment)"
        step.problems["suggestions"] = f"Nothing was found near {center['label']}. Suggest {other}."
    return places


def _stays(itinerary: Itinerary, answers, city, days, state, planner, step: DayStep) -> None:
    """A list of accommodation: near the place the user names, else in the middle of the city."""
    near = answers.get("suggest_near")
    named = bool(near) and not _HOTEL.search(near)
    center = _geocoded(near if named else city, city if named else None, planner, step, itinerary)
    if not center:
        return
    wanted = answers.get("stay_type") or DEFAULT_STAY_TYPE
    category = None if wanted == "any" else wanted
    places = _search(planner, STAYS, center, step, category=category)
    if not places:
        return
    for place in places:
        # Where the user can look up prices for exactly these nights.
        place["price_url"] = local_info.price_check_url(
            place["name"], city, check_in=days[0], check_out=days[1], travelers=state.value("travelers")
        )
    step.suggestions = {
        "kind": STAYS, "date": None, "time": None, "near": center, "places": places, "category": category,
    }
    step.done.append("list of accommodation")
    step.details.append(texts.stay_list(places, center["label"], category))
    step.closing = texts.PLACE_LIST_CLOSING[STAYS]


def _ends(itinerary: Itinerary, ends: dict, named, days, step: DayStep) -> None:
    """Note where a day starts and ends; its ways are planned again by the caller."""
    if ACCOMMODATION not in itinerary.places:
        step.problems["day_ends"] = (
            "The accommodation is not known yet, so no way from or to it can be planned. "
            "Ask where the user stays."
        )
        return
    if not named:
        # No day named: the one day that has entries with a time is meant.
        timed = sorted({item["date"] for item in itinerary.items if item.get("start")})
        named = timed[0] if len(timed) == 1 else None
    date = _day(named, days, step, required=True)
    if date is None:
        return
    for end, value in ends.items():
        itinerary.set_day_end(date, end, value)
    step.done.append("start and end of the day noted")
    step.details.append(texts.day_ends(date, ends.get("start"), ends.get("end")))
    step.touch(date)


# -- changes ---------------------------------------------------------------


def _edit(itinerary: Itinerary, answers: dict, days, step: DayStep, focus_date) -> None:
    action = answers["edit_action"]
    named = answers.get("plan_date")

    if action == "show_day":
        date = _day(named or focus_date or days[0], days, step, required=False)
        if date:
            step.done.append("day shown")
            step.details.append(texts.day_overview(date, itinerary.day_items(date)))
            step.closing = texts.DAY_EDIT_HINT
            step.touch(date)
        return

    if action == "clear_day":
        date = _day(named or focus_date, days, step, required=True)
        if not date:
            return
        removed = itinerary.day_items(date)
        if not removed:
            step.problems["edit_target"] = f"Nothing is planned on {date} yet."
            return
        for item in removed:
            itinerary.remove_item(item)
        step.done.append("day cleared")
        step.details.append(texts.day_cleared(date, removed))
        step.touch(date)
        return

    if named and _day(named, days, step, required=False) is None:
        return
    item = _find(itinerary, answers.get("edit_target"), named, focus_date, step, exact=bool(answers.get("exact_target")))
    if item is None:
        return
    if action == "remove":
        itinerary.remove_item(item)
        step.done.append("entry removed")
        step.details.append(texts.day_item_removed(item))
        step.touch(item["date"])
        return

    # move: another day, another time, or both.
    target = answers.get("move_to_date")
    start, end = answers.get("plan_time"), answers.get("plan_end")
    if not target and not start and not end:
        step.problems["edit_target"] = (
            f"It is not clear where to move {item['title']!r}. Ask for the new day or the new time."
        )
        return
    date = _day(target, days, step, required=False) if target else item["date"]
    if date is None:
        return
    new_start = start or item.get("start")
    if end:
        new_end = end
    elif start and item.get("start") and item.get("end"):
        # Another start: the entry keeps its length.
        new_end = _later(start, max(0, _minutes(item["start"], item["end"])))
    elif start and item["kind"] != "appointment":
        new_end = _later(start, DEFAULT_MINUTES)
    else:
        new_end = item.get("end")
    moved = {**item, "date": date, "start": new_start, "end": new_end}
    itinerary.remove_item(item)
    itinerary.add_item(moved)
    if not item.get("start") and date == item["date"]:
        # An open idea of the day gets its time: that is not a move.
        step.done.append("time set")
        step.details.append(texts.day_item(moved, _warning(itinerary, moved)))
    else:
        step.done.append("entry moved")
        step.details.append(texts.day_item_moved(item, moved, _warning(itinerary, moved)))
    step.touch(item["date"])
    step.touch(date)


def _plain(text: str) -> str:
    """Lower case without accents, so "Sao Jorge" finds "São Jorge"."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip()


def _find(itinerary: Itinerary, target, date, focus_date, step: DayStep, *, exact: bool = False) -> dict | None:
    """The entry the user means; None with the reason in `step.problems`.

    `exact`: the title comes from a click on the entry, so only that very title fits.
    """
    pool = itinerary.day_items(date) if date else list(itinerary.items)
    if exact:
        item = next((entry for entry in pool if entry["title"] == target), None)
        if item is None:
            step.problems["edit_target"] = f"The entry {target!r} is no longer in the plan of that day."
        return item
    if not pool:
        step.problems["edit_target"] = (
            f"Nothing is planned on {date}." if date else "Nothing is planned on any day yet."
        )
        return None

    def ask(matches: list[dict]) -> None:
        listed = "; ".join(f"{item['title']} ({item['date']})" for item in matches[:6])
        step.problems["edit_target"] = f"Several entries fit: {listed}. Ask which one is meant."

    if not target:
        if len(pool) == 1:
            return pool[0]
        ask(pool)
        return None
    if target.isdigit():
        # A number counts within one day, as the overview of that day lists it.
        day = itinerary.day_items(date or focus_date) if (date or focus_date) else []
        if not 1 <= int(target) <= len(day):
            step.problems["edit_target"] = (
                f"That day has {len(day)} entries; ask for a number from 1 to {len(day)}." if day
                else "A number needs a day. Ask which day is meant."
            )
            return None
        return day[int(target) - 1]

    wanted = _plain(target)
    matches = [
        item for item in pool
        if wanted in _plain(item["title"]) or _plain(item["title"]) in wanted
        or wanted in _plain((item.get("place") or {}).get("name") or "")
    ]
    if not matches:
        kinds = [kind for kind, words in _KIND_WORDS.items() if any(_plain(word) in wanted for word in words)]
        matches = [item for item in pool if item["kind"] in kinds]
    if len(matches) > 1 and focus_date and not date:
        # Several fit: the one on the day the user has open is meant.
        on_focus = [item for item in matches if item["date"] == focus_date]
        matches = on_focus or matches
    if len(matches) == 1:
        return matches[0]
    if matches:
        ask(matches)
    else:
        step.problems["edit_target"] = f"No entry fits {target!r}. Ask which entry is meant."
    return None


def _warning(itinerary: Itinerary, item: dict) -> str | None:
    """Say when an entry cannot work out: before the arrival or after leaving for the flight home."""
    if not item.get("start"):
        return None
    main, back = itinerary.routes.get(MAIN), itinerary.routes.get(RETURN)
    if main and item["date"] == main["arrival"][:10]:
        way = itinerary.routes.get(EGRESS)
        there = way["arrival"] if way and way["state"] == "chosen" else shift(main["arrival"], 30)
        if item["start"] < there[11:16]:
            return texts.day_too_early(there[11:16], at_stay=bool(way))
    if back and item["date"] == back["departure"][:10]:
        way = itinerary.routes.get(RETURN_ACCESS)
        leave = way["departure"] if way and way["state"] == "chosen" else itinerary.deadline(RETURN_ACCESS)
        if (item.get("end") or item["start"]) > leave[11:16]:
            return texts.day_too_late(leave[11:16], back["departure"][11:16], from_stay=bool(way))
    return None


# -- helpers -----------------------------------------------------------------


def _day(value, days, step: DayStep, *, required: bool) -> str | None:
    """A day of the stay, or None with the reason in `step.problems`."""
    first, last = days
    if not value:
        if required:
            step.problems["plan_date"] = "The day is missing. Ask which day of the stay is meant."
        return None
    if value < first or (last and value > last):
        span = f"from {first} to {last}" if last else f"from {first}"
        step.problems["plan_date"] = f"The stay runs {span}. Ask for a day in that time."
        return None
    return value


def _picked(answers: dict, suggestions, picked_id, step: DayStep) -> dict | None:
    number = answers.get("picked_place")
    if number is None and picked_id is None:
        return None
    places = (suggestions or {}).get("places") or []
    if not places:
        step.problems["picked_place"] = "There is no list of places to choose from yet."
        return None
    if picked_id is not None:
        return next((place for place in places if place.get("id") == picked_id), None)
    if not 1 <= number <= len(places):
        step.problems["picked_place"] = (
            f"The list has {len(places)} places; ask for a number from 1 to {len(places)}."
        )
        return None
    return places[number - 1]


def _reference(itinerary: Itinerary) -> dict | None:
    """Where the stay is: the accommodation, else the airport the user arrives at."""
    stay = itinerary.places.get(ACCOMMODATION)
    if stay:
        return stay
    return itinerary.hub(EGRESS) if MAIN in itinerary.routes else None


def _km(first: dict, second: dict) -> float:
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (first["latitude"], first["longitude"], second["latitude"], second["longitude"])
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _nearby(found: list[dict], itinerary: Itinerary) -> dict | None:
    """The first match of the address search that lies at the destination."""
    reference = _reference(itinerary)
    for point in found:
        if reference is None or _km(point, reference) <= MAX_KM_FROM_DESTINATION:
            return point
    return None


def _appointment_place(text, city, planner, itinerary: Itinerary, step: DayStep) -> dict:
    """Where an appointment is; without coordinates if the place is not found at the destination."""
    if not text:
        return {}
    place = {"name": text}
    try:
        found = planner.geocode(text, city)
    except PlannerUnavailable:
        found = []
    point = _nearby(found, itinerary)
    if point:
        place["coordinates"] = {"latitude": point["latitude"], "longitude": point["longitude"]}
        place["address"] = point.get("label")
    elif found:
        step.problems["appointment_place"] = (
            f"The place {text!r} was only found far away from {city}, so the appointment is stored "
            "without a place on the map. Ask for its address."
        )
    return place


def _center(itinerary: Itinerary, answers, city, planner, date, time, step: DayStep) -> dict | None:
    """Where to look for places: where the user says, else where they are on that day."""
    near = answers.get("suggest_near")
    hotel = itinerary.places.get(ACCOMMODATION)
    if near and not _HOTEL.search(near):
        # "In der Nähe vom Castelo": an entry of the plan is meant before a place of that name elsewhere.
        entry = _entry_named(itinerary, near, date)
        if entry is not None:
            place = entry["place"]
            return {"label": place.get("name") or entry["title"], **place["coordinates"]}
        return _geocoded(near, city, planner, step, itinerary)
    if near and not hotel:
        step.problems["suggest_near"] = (
            "The accommodation is not known yet. Ask for its address or for another place."
        )
        return None
    if not near:
        # The last entry of that day that has a place and starts before the wanted time.
        entries = [
            item for item in itinerary.items
            if item["date"] == date and (item.get("place") or {}).get("coordinates")
            and (not time or not item.get("start") or item["start"] <= time)
        ]
        if entries:
            place = entries[-1]["place"]
            return {"label": place.get("name") or entries[-1]["title"], **place["coordinates"]}
    if hotel:
        return {"label": hotel["label"], "latitude": hotel["latitude"], "longitude": hotel["longitude"]}
    return _geocoded(city, None, planner, step, itinerary)


def _entry_named(itinerary: Itinerary, text: str, date: str | None) -> dict | None:
    """The entry with a place on the map whose name the text names; one of that day first."""
    wanted = _plain(text)
    if len(wanted) < 3:
        return None
    found = [
        item for item in itinerary.items
        if (item.get("place") or {}).get("coordinates")
        and any(wanted in name or name in wanted
                for name in (_plain(item["title"]), _plain((item.get("place") or {}).get("name") or "")) if name)
    ]
    same_day = [item for item in found if item["date"] == date]
    chosen = same_day or found
    return chosen[0] if len(chosen) == 1 or same_day else None


def _geocoded(text, city, planner, step: DayStep, itinerary: Itinerary) -> dict | None:
    try:
        found = planner.geocode(text, city)
    except PlannerUnavailable:
        step.problems["suggest_near"] = "The address search cannot be reached right now."
        return None
    point = _nearby(found, itinerary)
    if point is None:
        where = f" near {city}" if found and city else ""
        step.problems["suggest_near"] = f"The place {text!r} was not found{where}. Ask for it again, more exactly."
        return None
    return {"label": point.get("label") or text, "latitude": point["latitude"], "longitude": point["longitude"]}
