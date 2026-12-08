"""The brief: what the traveller wants, collected over the turns of one conversation.

The model reads each message into a `BriefUpdate` that holds only what this
message says. The code merges it into the stored brief, checks it and decides
what is still missing. Everything missing is asked for in one message; the
next message continues from the stored brief. The model never decides that
the data is complete: `missing()` does.
"""

import datetime
from typing import Literal

from pydantic import BaseModel, Field

Task = Literal["trip", "local_way", "places"]
PlaceKind = Literal["sights", "restaurants", "accommodation"]


class BriefUpdate(BaseModel):
    """What this message says about the request. Leave a field null if the message does not say it."""

    task: Task | None = Field(None, description=(
        "trip: travel to a destination (flights, maybe a place to stay and the ways to and from the airports); "
        "local_way: getting from one place to another at one time, e.g. hotel to airport; "
        "places: sights, restaurants or accommodation around a place, without travelling there"))
    origin: str | None = Field(None, description="trip: city the trip starts in")
    destination: str | None = Field(None, description="trip: destination city")
    departure_date: str | None = Field(None, description="trip: day of the outbound flight, YYYY-MM-DD")
    departure_latest: str | None = Field(None, description="trip: last possible outbound day if a range is given, YYYY-MM-DD")
    return_date: str | None = Field(None, description="trip: day of the return flight, YYYY-MM-DD")
    one_way: bool | None = Field(None, description="trip: true only if the traveller says there is no return flight")
    travelers: int | None = Field(None, description="number of travellers")
    budget_eur: float | None = Field(None, description="budget in EUR")
    budget_per_person: bool | None = Field(None, description="true if the budget is per person")
    home_address: str | None = Field(None, description="trip: address the trip starts from and ends at")
    accommodation: Literal["wanted", "have", "not_needed"] | None = Field(None, description=(
        "trip: wanted = find a place to stay; have = already has one (then stay_address); not_needed"))
    stay_address: str | None = Field(None, description="address of a place to stay the traveller already has")
    accommodation_wishes: str | None = Field(None, description="wishes for the place to stay, e.g. 'Hotel, mindestens 3 Sterne, nahe Rua Augusta'")
    flight_wishes: str | None = Field(None, description="soft wishes for the flights, e.g. 'direkt', 'nicht vor 8 Uhr'")
    max_stops: int | None = Field(None, description="most changes per flight direction; 0 = direct only")
    local_from: str | None = Field(None, description="local_way: where the way starts")
    local_to: str | None = Field(None, description="local_way: where it ends")
    local_city: str | None = Field(None, description="local_way or places: the city it is in")
    local_time: str | None = Field(None, description="local_way: date and time, YYYY-MM-DDTHH:MM")
    local_time_is_arrival: bool | None = Field(None, description="local_way: true if the traveller must arrive by local_time")
    places_kind: PlaceKind | None = Field(None, description="places: what to look for")
    places_near: str | None = Field(None, description="places: around which place or address")
    places_wishes: str | None = Field(None, description="places: wishes, e.g. 'italienisch', 'Museum'")


FIELDS = tuple(BriefUpdate.model_fields)

#: The question for each required field, as the reply asks it.
QUESTIONS = {
    "task": "Worum geht es: eine Reise, ein Weg vor Ort oder Orte wie Hotels, Restaurants oder Sehenswürdigkeiten?",
    "origin": "Von welcher Stadt aus startest du?",
    "destination": "Wohin soll die Reise gehen?",
    "departure_date": "An welchem Tag soll es losgehen?",
    "return": "Wann geht es zurück – oder brauchst du nur den Hinflug?",
    "travelers": "Wie viele Personen reisen?",
    "local_from": "Wo startet der Weg?",
    "local_to": "Wohin soll es gehen?",
    "local_time": "Wann: zu welcher Uhrzeit (und an welchem Tag) willst du los oder ankommen?",
    "places_kind": "Was suchst du: Unterkünfte, Restaurants oder Sehenswürdigkeiten?",
    "places_near": "In welcher Gegend oder in der Nähe welcher Adresse?",
}


def merge(brief: dict, update: BriefUpdate) -> dict:
    """The brief with everything the message said; what it did not say stays."""
    merged = {name: brief.get(name) for name in FIELDS}
    for name, value in update.model_dump().items():
        if value is not None and value != "":
            merged[name] = value
    if update.return_date:
        merged["one_way"] = False
    elif update.one_way:
        merged["return_date"] = None
    if update.stay_address and not update.accommodation:
        merged["accommodation"] = "have"
    if not merged.get("task") and merged.get("destination"):
        merged["task"] = "trip"
    return merged


def check(brief: dict, today: datetime.date) -> tuple[dict, list[dict], list[str]]:
    """(the cleaned brief, the questions for missing data, notes on values that were dropped)."""
    brief = dict(brief)
    notes = []
    for name in ("departure_date", "departure_latest", "return_date"):
        value = brief.get(name)
        if not value:
            continue
        try:
            day = datetime.date.fromisoformat(str(value)[:10])
        except ValueError:
            brief[name] = None
            notes.append(f"Das Datum „{value}“ habe ich nicht verstanden.")
            continue
        if day < today:
            brief[name] = None
            notes.append(f"Der {day:%d.%m.%Y} liegt in der Vergangenheit.")
        else:
            brief[name] = day.isoformat()
    if brief.get("departure_date") and brief.get("return_date") and brief["return_date"] < brief["departure_date"]:
        notes.append("Der Rückflug lag vor dem Hinflug.")
        brief["return_date"] = None
    if brief.get("departure_latest") and brief.get("departure_date") and brief["departure_latest"] < brief["departure_date"]:
        brief["departure_latest"] = None
    travelers = brief.get("travelers")
    if travelers is not None and not 1 <= int(travelers) <= 9:
        notes.append("Ich plane für 1 bis 9 Personen.")
        brief["travelers"] = None
    if brief.get("local_time"):
        try:
            datetime.datetime.fromisoformat(str(brief["local_time"]))
        except ValueError:
            notes.append(f"Die Zeit „{brief['local_time']}“ habe ich nicht verstanden.")
            brief["local_time"] = None
    missing = [{"field": name, "question": QUESTIONS[name]} for name in missing_fields(brief)]
    return brief, missing, notes


def missing_fields(brief: dict) -> list[str]:
    task = brief.get("task")
    if task is None:
        return ["task"]
    if task == "trip":
        needed = [name for name in ("origin", "destination", "departure_date") if not brief.get(name)]
        if not brief.get("return_date") and not brief.get("one_way"):
            needed.append("return")
        if not brief.get("travelers"):
            needed.append("travelers")
        return needed
    if task == "local_way":
        return [name for name in ("local_from", "local_to", "local_time") if not brief.get(name)]
    return [name for name in ("places_kind", "places_near") if not brief.get(name)]


def questions_text(missing: list[dict], notes: list[str]) -> str:
    lines = [*notes]
    if len(missing) == 1:
        lines.append(missing[0]["question"])
    else:
        lines.append("Damit ich planen kann, fehlen mir noch ein paar Angaben:")
        lines.extend(f"- {item['question']}" for item in missing)
        lines.append("Du kannst alles in einer Nachricht beantworten.")
    return "\n".join(lines)


def budget(brief: dict) -> dict | None:
    """The budget as the route calculator takes it."""
    if not brief.get("budget_eur"):
        return None
    return {"amount": float(brief["budget_eur"]), "currency": "EUR",
            "basis": "per_person" if brief.get("budget_per_person") else "trip_total"}


def described(brief: dict) -> str:
    """The brief as the model reads it: only what is known."""
    known = {name: value for name, value in brief.items() if value not in (None, "", [])}
    return "\n".join(f"- {name}: {value}" for name, value in known.items())
