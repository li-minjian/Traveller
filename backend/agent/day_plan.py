"""Planning the days of the stay: own appointments, sights, restaurants.

Once a connection is chosen, the user can fill the days at the destination:

    "Am 14.12. habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum"
        -> an appointment on that day
    "Welche Restaurants gibt es danach in der Nähe?"
        -> a list of restaurants near the last entry of the day
    "Nummer 2 um 19 Uhr"  (or a click on a card)
        -> that restaurant becomes an entry of the day

The code decides what is searched, where and for which day, and writes every
name, distance and opening hour into the answer. The LLM only reads what the
user wants (`extras`) and writes one sentence around it. Places come from the
Journey Planner (POST /place-search) and are never invented: there are no
ratings in the data, so the agent never calls a place "good" or "the best".
"""

import datetime
import re
from dataclasses import dataclass, field

from agent import texts
from agent.planner_client import PlannerUnavailable
from planning.itinerary import ACCOMMODATION, MAIN, RETURN, Itinerary

KINDS = ("sights", "restaurants")
#: How many places one list offers.
LIST_LENGTH = 6
#: A visit or a meal is planned for this long unless the user says otherwise.
DEFAULT_MINUTES = 90
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_HOTEL = re.compile(r"\b(hotel|unterkunft|hostel|ferienwohnung|apartment|accommodation)\b", re.IGNORECASE)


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


def extras(data: dict) -> dict:
    """The day-plan answers in the LLM's reading of a message, cleaned."""
    found: dict = {}
    if data.get("suggest_kind") in KINDS:
        found["suggest_kind"] = data["suggest_kind"]
    try:
        found["plan_date"] = datetime.date.fromisoformat(str(data.get("plan_date"))).isoformat()
    except ValueError:
        pass
    for name in ("plan_time", "plan_end"):
        clock = _clock(data.get(name))
        if clock:
            found[name] = clock
    for name in ("suggest_near", "suggest_cuisine", "appointment", "appointment_place"):
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            found[name] = value.strip()[:120]
    number = data.get("picked_place")
    if isinstance(number, int) and not isinstance(number, bool):
        found["picked_place"] = number
    return found


def _clock(value) -> str | None:
    match = _TIME.match(value.strip()) if isinstance(value, str) else None
    return f"{int(match.group(1)):02d}:{match.group(2)}" if match else None


def _later(clock: str, minutes: int) -> str:
    moment = datetime.datetime.combine(datetime.date.min, datetime.time.fromisoformat(clock))
    return (moment + datetime.timedelta(minutes=minutes)).strftime("%H:%M")


def stay(itinerary: Itinerary) -> tuple[str, str | None] | None:
    """First and last day at the destination (the last is None for a one-way trip)."""
    main = itinerary.routes.get(MAIN)
    if main is None:
        return None
    back = itinerary.routes.get(RETURN)
    return main["arrival"][:10], back["departure"][:10] if back else None


def advance(
    itinerary: Itinerary,
    answers: dict,
    *,
    state,
    planner,
    suggestions: dict | None = None,
    picked_id: str | None = None,
) -> DayStep | None:
    """Apply what the user said about the days. None if the message is about something else."""
    wants = (
        "appointment" in answers or "suggest_kind" in answers or "picked_place" in answers
        or picked_id is not None
    )
    if not wants:
        return None
    step = DayStep()
    days = stay(itinerary)
    if days is None:
        step.problems["day_plan"] = "No connection is chosen yet. The days can be planned after that."
        return step
    city = state.value("destination")

    # 1. An appointment of the user's own.
    appointment_end = None
    if "appointment" in answers:
        date = _day(answers.get("plan_date"), days, step, required=True)
        if date:
            place = _appointment_place(answers.get("appointment_place"), city, planner)
            start, end = answers.get("plan_time"), answers.get("plan_end")
            item = itinerary.add_item({
                "date": date, "start": start, "end": end, "kind": "appointment",
                "title": answers["appointment"], "place": place,
            })
            appointment_end = end
            step.done.append("appointment stored")
            step.details.append(texts.day_item(item))

    # 2. A place picked from the last list.
    place = _picked(answers, suggestions, picked_id, step)
    if place is not None:
        date = _day(answers.get("plan_date") or suggestions.get("date"), days, step, required=True)
        if date:
            start = answers.get("plan_time") or suggestions.get("time")
            end = answers.get("plan_end") or (_later(start, DEFAULT_MINUTES) if start else None)
            item = itinerary.add_item({
                "date": date, "start": start, "end": end,
                "kind": "restaurant" if place.get("kind") == "restaurant" else "sight",
                "title": place["name"], "place": place,
            })
            step.done.append("place added to the day")
            step.details.append(texts.day_item(item))
            if not start:
                step.closing = texts.DAY_ASK_TIME

    # 3. A list of sights or restaurants.
    if "suggest_kind" in answers:
        kind = answers["suggest_kind"]
        date = _day(
            answers.get("plan_date") or (suggestions or {}).get("date") or days[0], days, step, required=False
        )
        # "Danach": after the appointment of the same message.
        time = appointment_end or answers.get("plan_time")
        center = _center(itinerary, answers, city, planner, date, time, step) if date else None
        if center:
            try:
                places = planner.place_search(
                    kind, center, limit=LIST_LENGTH, cuisine=answers.get("suggest_cuisine")
                )
            except PlannerUnavailable:
                places = None
                step.problems["suggestions"] = (
                    "The search for places cannot be reached right now. Ask to try again in a moment."
                )
            if places == []:
                step.problems["suggestions"] = (
                    f"Nothing was found near {center['label']}. Suggest another place or another kind of food."
                )
            elif places:
                step.suggestions = {
                    "kind": kind, "date": date, "time": time, "near": center, "places": places,
                }
                step.done.append(f"list of {kind}")
                step.details.append(texts.place_list(kind, places, date, center["label"]))
                step.closing = texts.PLACE_LIST_CLOSING[kind]
    return step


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


def _appointment_place(text, city, planner) -> dict:
    """Where an appointment is; without coordinates if the place is not found."""
    if not text:
        return {}
    place = {"name": text}
    try:
        found = planner.geocode(text, city)
    except PlannerUnavailable:
        found = []
    if found:
        place["coordinates"] = {"latitude": found[0]["latitude"], "longitude": found[0]["longitude"]}
        place["address"] = found[0].get("label")
    return place


def _center(itinerary: Itinerary, answers, city, planner, date, time, step: DayStep) -> dict | None:
    """Where to look for places: where the user says, else where they are on that day."""
    near = answers.get("suggest_near")
    hotel = itinerary.places.get(ACCOMMODATION)
    if near and not _HOTEL.search(near):
        return _geocoded(near, city, planner, step)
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
    return _geocoded(city, None, planner, step)


def _geocoded(text, city, planner, step: DayStep) -> dict | None:
    try:
        found = planner.geocode(text, city)
    except PlannerUnavailable:
        step.problems["suggest_near"] = "The address search cannot be reached right now."
        return None
    if not found:
        step.problems["suggest_near"] = f"The place {text!r} was not found. Ask for it again, more exactly."
        return None
    return {"label": found[0].get("label") or text, "latitude": found[0]["latitude"],
            "longitude": found[0]["longitude"]}
