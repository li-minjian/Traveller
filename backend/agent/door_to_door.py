"""Door to door: what happens after the flight search.

The search finds connections between two cities. This module takes the trip
further, one question at a time:

    which connection?  →  where do you start?  →  way to the airport
                       →  where do you stay?   →  way to the accommodation

For a round trip the same two addresses also give the way back: from the
accommodation to the airport in time for the flight home, and from the home
airport back home. Instead of an address the user can pick an accommodation
from a list the agent offered (agent/day_plan.py).

The code decides which step is next and plans the ways; the LLM only reads
the answers (`extras`) and writes one sentence around the result. Times,
prices and addresses in the reply come from `texts`, i.e. straight from the
data.

The functions work on an `Itinerary` in memory (planning/itinerary.py);
loading and saving it is the caller's job, as with the trip state.
"""

import math
from dataclasses import dataclass, field

from agent import local_info, prompts, texts
from agent.planner_client import PlannerUnavailable
from planning.itinerary import (
    ACCESS,
    ACCOMMODATION,
    EGRESS,
    HOME,
    MAIN,
    MODES,
    RETURN,
    RETURN_ACCESS,
    RETURN_EGRESS,
    WAYS,
    Itinerary,
    local_route,
)

# An address further away than this from its airport is a wrong match of the
# address search (or a misunderstanding), not a way to plan.
MAX_KM_TO_AIRPORT = 150

SELECTED, HOME_ADDRESS, ACCOMMODATION_ADDRESS = (
    "selected_option", "home_address", "accommodation_address",
)
_ADDRESS_OF = {HOME: HOME_ADDRESS, ACCOMMODATION: ACCOMMODATION_ADDRESS}
# One's own car is only at home, not at the destination.
_ALLOWED_MODES = {
    ACCESS: MODES, EGRESS: ("transit", "taxi", "walk"), RETURN_ACCESS: ("transit", "taxi", "walk"),
    RETURN_EGRESS: MODES,
}
# The ways each address gives, in the order they are reported.
_WAYS_OF = {HOME: (ACCESS, RETURN_EGRESS), ACCOMMODATION: (EGRESS, RETURN_ACCESS)}
# What is kept of an accommodation picked from a list.
_STAY_INFO = ("id", "name", "category", "stars", "website", "phone", "address", "price_url")


def city_of(kind: str, state) -> str | None:
    """The city a way lies in: where a taxi for it would be ordered."""
    return state.value("origin" if WAYS[kind][0] == HOME else "destination")


@dataclass
class Step:
    """What the agent says in a door-to-door turn."""

    #: Instruction for the LLM, and the facts it may use.
    task: str
    facts: dict
    #: The sentence without an LLM.
    draft: str
    #: Blocks the code appends: flight, addresses, ways.
    details: list[str] = field(default_factory=list)
    #: The next question (or the closing line), appended after the details.
    closing: str | None = None
    #: What could not be used, with the reason the user is told.
    problems: dict[str, str] = field(default_factory=dict)
    #: The ways the user can choose from, as data for clickable answers in
    #: the chat: [{"kind", "title", "options": [{"key", "label", "chosen"}]}].
    choices: list[dict] = field(default_factory=list)


def way_answers(chosen) -> dict:
    """Clicks on ways ({"access": "option:2", "egress": "mode:taxi"}) as door-to-door answers."""
    found = {}
    if not isinstance(chosen, dict):
        return found
    for kind, key in chosen.items():
        what, _, value = str(key).partition(":")
        if kind not in WAYS:
            continue
        if what == "option" and value.isdigit():
            found[f"{kind}_option"] = int(value)
        elif what == "mode" and value in _ALLOWED_MODES[kind]:
            found[f"{kind}_mode"] = value
    return found


_CLICKED_WAY = {
    ACCESS: "Zum Flughafen", EGRESS: "Zur Unterkunft",
    RETURN_ACCESS: "Für den Rückweg zum Flughafen", RETURN_EGRESS: "Für den Rückweg nach Hause",
}
_CLICKED_MODE = {
    "taxi": "nehme ich ein Taxi", "walk": "gehe ich zu Fuß",
    "car": "fahre ich mit dem Auto", "transit": "fahre ich mit Bahn und Bus",
}


def click_text(chosen) -> str:
    """What clicked ways say, in the user's words: the chat shows it as their message."""
    answers = way_answers(chosen)
    parts = []
    for kind in WAYS:
        if f"{kind}_mode" in answers:
            parts.append(f"{_CLICKED_WAY[kind]} {_CLICKED_MODE[answers[f'{kind}_mode']]}.")
        elif f"{kind}_option" in answers:
            parts.append(f"{_CLICKED_WAY[kind]} nehme ich Möglichkeit {answers[f'{kind}_option']}.")
    return " ".join(parts)


def choices_for(itinerary: Itinerary, kinds) -> list[dict]:
    """The ways on offer for these kinds, with the one that is planned marked."""
    found = []
    for kind in kinds:
        offered = itinerary.options.get(kind) or []
        route = itinerary.routes.get(kind)
        if route is None or len(offered) < 2:
            continue
        options, number = [], 0
        for option in offered:
            if option["mode"] == "transit":
                number += 1
                key = f"option:{number}"
            else:
                key = f"mode:{option['mode']}"
            options.append({
                "key": key,
                "mode": option["mode"],
                "label": texts.option_label(option),
                "chosen": option["mode"] == route["mode"] and option["departure"] == route["departure"]
                and option["arrival"] == route["arrival"],
            })
        found.append({
            "kind": kind,
            "title": texts.choice_question(kind, route),
            "advice": texts.taxi_advice(route) if any(o["mode"] == "taxi" for o in offered) else None,
            "options": options,
        })
    return found


def extras(data: dict) -> dict:
    """The door-to-door answers in the LLM's reading of a message, cleaned."""
    found = {}
    number = data.get(SELECTED)
    if isinstance(number, int) and not isinstance(number, bool):
        found[SELECTED] = number
    for name in (HOME_ADDRESS, ACCOMMODATION_ADDRESS):
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            found[name] = value.strip()[:200]
    for kind in WAYS:
        if data.get(f"{kind}_mode") in _ALLOWED_MODES[kind]:
            found[f"{kind}_mode"] = data[f"{kind}_mode"]
        option = data.get(f"{kind}_option")
        if isinstance(option, int) and not isinstance(option, bool):
            found[f"{kind}_option"] = option
    return found


def describe(itinerary: Itinerary, state) -> dict:
    """The trip for the API, with what the agent knows about getting a taxi."""
    data = itinerary.to_dict(state.value("travelers"))
    for route in data["routes"]:
        if route["mode"] == "taxi":
            route["contacts"] = local_info.taxi_contacts(city_of(route["kind"], state))
    # Every way that has more than one answer, as it is planned right now: the
    # plan can ask about a way again at any time, not only in the reply that planned it.
    data["way_choices"] = choices_for(itinerary, WAYS)
    return data


def pending(itinerary: Itinerary, journeys: list[dict]) -> str | None:
    """The question that is open, so a bare answer can be read against it."""
    if MAIN not in itinerary.routes:
        return SELECTED if journeys else None
    if HOME not in itinerary.places:
        return HOME_ADDRESS
    if ACCOMMODATION not in itinerary.places:
        return ACCOMMODATION_ADDRESS
    return None


def advance(
    itinerary: Itinerary,
    answers: dict,
    *,
    journeys: list[dict],
    state,
    planner,
    selected_id: str | None = None,
    chosen_stay: dict | None = None,
) -> Step | None:
    """Apply what the user said and plan what can be planned now.

    `chosen_stay` is an accommodation the user picked from a list of the
    agent: a place of the Places Service, taken with its coordinates.

    None if this turn has nothing to do with the way from door to door: no
    flight is chosen and the message chose none and gave no address.
    """
    problems: dict[str, str] = {}
    done: list[str] = []
    details: list[str] = []

    journey = _selection(answers, journeys, selected_id, problems)
    if journey is not None:
        if itinerary.choose_main(journey):
            done.append("flight")
        else:
            problems[SELECTED] = "This connection has no airport data and cannot be planned further."

    # Another means of transport or another of the listed ways. Both use
    # what the planner already offered, if it did.
    switched = []
    for kind in WAYS:
        if itinerary.set_mode(kind, answers.get(f"{kind}_mode")) and not itinerary.needs_planning(kind):
            if kind in itinerary.routes:
                switched.append(kind)
        number = answers.get(f"{kind}_option")
        if number is None:
            continue
        if itinerary.choose_option(kind, number):
            switched.append(kind)
        else:
            count = len(itinerary.transit_options(kind))
            problems[f"{kind}_option"] = (
                f"There are {count} listed ways by public transport; ask for a number from 1 to "
                f"{count} or for a taxi." if count else "There is no list of ways to choose from yet."
            )

    cities = {HOME: state.value("origin"), ACCOMMODATION: state.value("destination")}
    if chosen_stay is not None:
        label = ", ".join(part for part in (chosen_stay["name"], chosen_stay.get("address")) if part)
        itinerary.set_place(
            ACCOMMODATION, chosen_stay["name"],
            {"label": label, **chosen_stay["coordinates"], "source": "places"},
            info={name: chosen_stay.get(name) for name in _STAY_INFO if chosen_stay.get(name) is not None},
        )
        done.append(ACCOMMODATION)
    for role, name in _ADDRESS_OF.items():
        address = answers.get(name)
        if not address or (role == ACCOMMODATION and chosen_stay is not None):
            continue
        try:
            found = planner.geocode(address, cities[role])
        except PlannerUnavailable:
            problems[name] = "The address search cannot be reached right now. Ask to try again in a moment."
            continue
        if not found:
            problems[name] = "The address was not found. Ask for street, house number and city."
            continue
        itinerary.set_place(role, address, found[0])
        done.append(role)

    planned = []
    for kind in WAYS:
        if itinerary.needs_planning(kind) and _plan(itinerary, kind, planner, problems):
            planned.append(kind)

    if not done and not planned and not switched and not problems and MAIN not in itinerary.routes:
        return None

    main = itinerary.routes.get(MAIN)
    if "flight" in done:
        back = itinerary.routes.get(RETURN)
        details.append(texts.chosen_flight(
            main, back, itinerary.deadline(ACCESS),
            itinerary.deadline(RETURN_ACCESS) if back else None,
        ))
    for role, kinds in _WAYS_OF.items():
        if role in done and role in itinerary.places:
            details.append(texts.place_line(role, itinerary.places[role]))
        for kind in kinds:
            if kind not in planned and kind not in switched:
                continue
            route = itinerary.routes[kind]
            if kind in planned and route["mode"] in ("transit", "walk"):
                # Fresh from the planner: show what there is to choose from.
                details.append(texts.way_choices(kind, itinerary.options.get(kind, []), route))
            else:
                details.append(texts.way(kind, route))
            if route["mode"] == "taxi":
                details.append(local_info.taxi_hint(city_of(kind, state)))

    ask = pending(itinerary, journeys)
    question = None
    if ask:
        question = texts.DOOR_QUESTIONS[ask].format(
            origin=state.value("origin"), destination=state.value("destination")
        )
    if details:
        return Step(
            task=prompts.TASK_PROGRESS,
            facts={"stored_or_planned": [*done, *(f"way: {kind}" for kind in [*planned, *switched])]},
            draft=texts.PROGRESS,
            details=details,
            closing=question or texts.PLAN_DONE,
            problems=problems,
            # Only fresh ways are a choice; a way the user just switched is the answer to one.
            choices=choices_for(itinerary, [kind for kinds in _WAYS_OF.values() for kind in kinds if kind in planned]),
        )
    if ask:
        facts = {"origin": state.value("origin"), "destination": state.value("destination")}
        return Step(task=prompts.DOOR_TASKS[ask], facts=facts, draft=question, problems=problems)
    return Step(task=prompts.TASK_PLAN_DONE, facts={}, draft=texts.PLAN_DONE_TALK, problems=problems)


def _selection(answers: dict, journeys: list[dict], selected_id, problems: dict) -> dict | None:
    """The connection the user picked: by its ID (a click) or by its number (the chat)."""
    if selected_id is not None:
        return next((journey for journey in journeys if journey["id"] == selected_id), None)
    number = answers.get(SELECTED)
    if number is None:
        return None
    if not journeys:
        problems[SELECTED] = "There is no list of connections to choose from at the moment."
        return None
    if not 1 <= number <= len(journeys):
        problems[SELECTED] = (
            f"The list has {len(journeys)} connections; ask for a number from 1 to {len(journeys)}."
        )
        return None
    return journeys[number - 1]


def _plan(itinerary: Itinerary, kind: str, planner, problems: dict) -> bool:
    """Plan a way to or from an airport; True if it worked."""
    role, _, to_airport = WAYS[kind]
    place, hub = itinerary.places[role], itinerary.hub(kind)
    distance = _km(place, hub)
    if distance > MAX_KM_TO_AIRPORT:
        itinerary.drop_place(role)
        problems[_ADDRESS_OF[role]] = (
            f"The address found ({place['label']}) is about {round(distance)} km away from "
            f"{hub['name']}. Ask for the address again, with the city."
        )
        return False
    here = {"label": place["label"], "latitude": place["latitude"], "longitude": place["longitude"]}
    there = {
        "label": hub["name"], "latitude": hub["latitude"], "longitude": hub["longitude"],
        "code": hub.get("code"),
    }
    mode = itinerary.modes[kind]
    try:
        if to_airport:
            route, options = planner.local_routes(
                here, there, arrive_by=itinerary.deadline(kind), mode=mode
            )
        else:
            route, options = planner.local_routes(
                there, here, depart_after=itinerary.deadline(kind), mode=mode
            )
    except PlannerUnavailable:
        problems[kind] = "This way could not be planned right now. It is tried again with the next message."
        return False
    itinerary.set_route(
        kind,
        # The planner may answer with a walk although public transport was asked for.
        local_route(kind, route.get("mode") or mode, route),
        [local_route(kind, option.get("mode") or mode, option) for option in options],
    )
    return True


def _km(first: dict, second: dict) -> float:
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (first["latitude"], first["longitude"], second["latitude"], second["longitude"])
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))
