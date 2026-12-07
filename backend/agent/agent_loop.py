"""The Main-Agent as an agent: the LLM decides what is done.

In the other two modes (agent/main_agent.py) the code decides the next step:
it reads the message into fixed fields, asks the next fixed question and calls
the Journey Planner at fixed points. Here that order is gone. The LLM gets the
latest message, the state of the trip and a set of tools, and decides itself
which of them to call, in which order and how often, until it answers.

What stays with the code, and only that:

1. Facts. Every flight, way, place and address comes from a tool, and behind
   every tool stands the Journey Planner or a Domain Service. The LLM cannot
   put a fact into the plan that no service returned.
2. Arithmetic. Buffers at the airport, the time a way has to arrive, sums of
   prices, the order of a day: computed here, never by the LLM.
3. Memory. The trip state and the itinerary are stored by the backend and put
   before the LLM with every message (`Work.situation`).
4. Checks. Values are validated before they are stored (dates, places with
   flights, a day inside the stay, coordinates of a search), and the text of
   the LLM is checked: a clock time or an amount of money that the data of
   the turn does not contain is not sent (`harmless`).

One more thing is code because it is not a decision: what the plan already
contains is kept consistent. If the flight or an address changes, the ways to
the airport that were planned are planned again; if the entries of a day
change, so are the ways of that day, if it had any. Planning something for the
first time is always a tool call of the LLM.

A click in the interface (a connection, a place, a way, a time in the plan) is
the user's own action: the code carries it out before the LLM runs and tells
it what happened (`before_your_turn`).

The reply is put together as in the mode where the LLM leads the conversation:
the LLM writes a part before and a part after the facts; the facts in between
are the blocks the tools left, written by `agent/texts.py`.
"""

import datetime
import json
import logging
import re
import zoneinfo

from django.conf import settings

from agent import conversation, day_plan, day_ways, door_to_door, local_info, optimizer, places, prompts, texts
from agent.planner_client import PlannerUnavailable
from agent.toolbox import ToolError
from llm import LLMError, Message, Tool
from planning.itinerary import (
    ACCESS,
    ACCOMMODATION,
    DAY,
    DAY_ENDS,
    EGRESS,
    HOME,
    MAIN,
    RETURN,
    RETURN_ACCESS,
    WAYS,
    Itinerary,
    local_route,
)
from planning.trip_state import FIELDS, INFERRED

logger = logging.getLogger(__name__)

#: How many rounds of tool calls one message may take before the LLM must answer.
MAX_ROUNDS = 8
HISTORY_LENGTH = 12
#: Changes of these trip values make a chosen connection obsolete.
_FLIGHT_FIELDS = ("origin", "destination", "departure", "return", "trip_type")
_TRIP_ARGS = (
    "origin", "destination", "departure_earliest", "departure_latest", "return_earliest", "return_latest",
    "one_way", "travelers", "budget_amount", "budget_basis", "max_stops", "cleared",
)
_ROLE_WORDS = {
    "home": HOME, "start": HOME, "start_address": HOME, "zuhause": HOME,
    "accommodation": ACCOMMODATION, "hotel": ACCOMMODATION, "unterkunft": ACCOMMODATION,
}
_CENTRE_WORDS = ("city_centre", "city_center", "centre", "center", "zentrum", "innenstadt", "stadtmitte", "stadtzentrum")
#: Tools that look something up and leave the plan as it is.
_READ_ONLY = ("search_connections", "find_way", "read_plan", "find_location", "search_places")
_AIRPORT_WORDS = {"departure_airport": ACCESS, "destination_airport": EGRESS}
_NEEDS = {HOME: "the start address (set_start_address)", ACCOMMODATION: "the accommodation (set_accommodation)"}
_AMOUNT = re.compile(r"(\d[\d.,]*)\s*(?:€|EUR\b|Euro\b)|(?:€|EUR)\s*(\d[\d.,]*)", re.IGNORECASE)
_JSON_AMOUNT = re.compile(r'"amount":\s*(\d+(?:\.\d+)?)')
_CLOCK = re.compile(r"\b\d{1,2}[:.]\d{2}\b")
_UHR = re.compile(r"\s*(?:Uhr|h\b|o'clock|[ap]\.?m\b)", re.IGNORECASE)
_DAY_WORD = re.compile(r"\b(?:am|vom|bis|zum|den|dem|ab|seit|on|from|to|until)\s+(?:\w+,\s*)?$", re.IGNORECASE)
_SPLIT = re.compile(r"^\s*-{3,}\s*$", re.MULTILINE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])")
_ASK = re.compile(r"^\s*ASK:.*$", re.IGNORECASE | re.MULTILINE)


def enabled(llm) -> bool:
    """Whether the LLM decides what is done: it can call tools and the mode asks for it."""
    return bool(
        getattr(llm, "supports_tools", False) and settings.MCP_SERVER_URL and settings.AGENT_MODE == "agent"
    )


# -- the tools -------------------------------------------------------------------


def _tool(name: str, description: str, properties: dict, required=()) -> Tool:
    return Tool(name, description, {"type": "object", "properties": properties, "required": list(required)})


_DAY = {"type": "string", "description": "A day, YYYY-MM-DD."}
_TIME = {"type": "string", "description": "A clock time, HH:MM (24 hours)."}
_WAY = {
    "type": "string", "enum": list(WAYS),
    "description": (
        "access: from the start address to the departure airport. egress: from the arrival airport "
        "to the accommodation. return_access: from the accommodation to the airport for the flight "
        "home. return_egress: from the home airport back to the start address."
    ),
}
_TRIP = {
    "origin": {"type": "string", "description": "City the trip starts in."},
    "destination": {"type": "string", "description": "City the trip goes to."},
    "departure_earliest": {
        "type": "string",
        "description": "Day of the outbound flight, YYYY-MM-DD; the earliest one if the user is flexible.",
    },
    "departure_latest": {
        "type": "string", "description": "Latest day of the outbound flight, only if the user is flexible.",
    },
    "return_earliest": {
        "type": "string",
        "description": "Day of the flight home, YYYY-MM-DD; the earliest one if the user is flexible.",
    },
    "return_latest": {
        "type": "string", "description": "Latest day of the flight home, only if the user is flexible.",
    },
    "one_way": {"type": "boolean", "description": "True if the user wants no flight home."},
    "travelers": {"type": "integer", "description": "How many people travel."},
    "budget_amount": {"type": "number", "description": "Most the flights may cost, in EUR."},
    "budget_basis": {"type": "string", "enum": ["per_person", "trip_total"]},
    "max_stops": {"type": "integer", "description": "Most changes per direction; 0 for direct flights only."},
    "cleared": {
        "type": "array", "items": {"type": "string", "enum": ["budget", "max_stops", "return", "departure"]},
        "description": "Values the user takes back (\"Budget egal\", \"Umstiege egal\").",
    },
}

LOCAL_TOOLS = [
    _tool(
        "set_trip_details",
        "Store what the user said about the trip without searching. Pass only what they said. "
        "The answer says what is known now and what is still missing for a search.",
        _TRIP,
    ),
    _tool(
        "search_connections",
        "Search flights for the trip. Values you pass are stored first, like set_trip_details. "
        "Needs origin, destination, the day of the outbound flight, the day of the flight home (or "
        "one_way) and the number of travellers; if one is missing, the answer says which. The "
        "connections found are shown to the user as a numbered list.",
        _TRIP,
    ),
    _tool(
        "choose_connection",
        "Take one connection of the list on offer as the flight of the trip.",
        {"number": {"type": "integer", "description": "Its number in the list, from 1."}},
        ["number"],
    ),
    _tool(
        "set_start_address",
        "Store the address the user starts from (their home). It is looked up; the answer gives the match.",
        {"address": {"type": "string", "description": "Street, house number, district or city, as the user said it."}},
        ["address"],
    ),
    _tool(
        "set_accommodation",
        "Store where the user stays at the destination: an address or a name they gave, or a place "
        "of the current list of places to stay by its number.",
        {
            "address": {"type": "string", "description": "Address or name of the accommodation."},
            "list_number": {"type": "integer", "description": "Number in the current list of places to stay."},
        },
    ),
    _tool(
        "plan_airport_ways",
        "Plan ways between an address and an airport, in time for the chosen flight (be there two "
        "hours before departure; leave 30 minutes after landing). Also use it to plan a way again "
        "by another means of transport. The answer lists the ways to choose from; the first one by "
        "public transport is taken unless a mode is given.",
        {
            "ways": {"type": "array", "items": _WAY, "description": "Which ways to plan."},
            "mode": {
                "type": "string", "enum": ["transit", "taxi", "car", "walk"],
                "description": "Means of transport for these ways; default public transport. car only from or to the start address.",
            },
        },
        ["ways"],
    ),
    _tool(
        "choose_way_option",
        "Take another one of the listed ways by public transport for a way that is planned.",
        {"way": _WAY, "option": {"type": "integer", "description": "Its number in the list of that way, from 1."}},
        ["way", "option"],
    ),
    _tool(
        "remove_from_plan",
        "Take something out of the plan again: a way to or from the airport (the user is picked "
        "up, gets there on their own, does not want it planned), the start address or the "
        "accommodation (their ways to and from the airport go with them). This is the only way "
        "to remove these; entries of a day are removed with change_day. If the user wants no "
        "such ways at all, also note it with note_topic.",
        {
            "what": {
                "type": "array",
                "items": {"type": "string", "enum": [*WAYS, "start_address", "accommodation"]},
                "description": "access, egress, return_access, return_egress: that way (see plan_airport_ways). "
                               "start_address, accommodation: that address and its ways.",
            },
        },
        ["what"],
    ),
    _tool(
        "find_way",
        "How to get from one place to another at a given time. Nothing is stored. A place is: home, "
        "accommodation, departure_airport, destination_airport, city_centre (of the destination), "
        "the title of an entry of the plan, the name of a place of the current list, or any "
        "address or name of a place (it is looked up; no vague words like \"Innenstadt\"). Give "
        "exactly one of depart_after and arrive_by; if the user names no time, take a plausible one "
        "on the day in question and tell them which.",
        {
            "origin": {"type": "string"},
            "destination": {"type": "string"},
            "depart_after": {"type": "string", "description": "Local time, YYYY-MM-DDTHH:MM."},
            "arrive_by": {"type": "string", "description": "Local time, YYYY-MM-DDTHH:MM."},
            "mode": {"type": "string", "enum": ["auto", "transit", "taxi", "car", "walk"], "description": "Default auto: on foot if short, else public transport."},
            "city": {"type": "string", "description": "City the places lie in; default the destination of the trip."},
        },
        ["origin", "destination"],
    ),
    _tool(
        "add_to_day",
        "Put something into a day of the stay: a place of the current list of sights or restaurants "
        "by its number, or an appointment or visit the user names (title, and where it is if they "
        "said so). Without a start time it is stored as an open idea of the day; a visit or meal "
        "without an end is planned for 90 minutes.",
        {
            "date": _DAY, "start": _TIME, "end": _TIME,
            "list_number": {"type": "integer", "description": "Number of the place in the current list."},
            "title": {"type": "string", "description": "For an appointment or a place that is in no list."},
            "place": {"type": "string", "description": "Where it is: a name or an address, looked up at the destination."},
        },
        ["date"],
    ),
    _tool(
        "change_day",
        "Change what is planned on a day: move an entry to another time or day, remove an entry, or clear the whole day.",
        {
            "action": {"type": "string", "enum": ["move", "remove", "clear_day"]},
            "date": {**_DAY, "description": "The day the entry is on (or the day to clear), YYYY-MM-DD."},
            "entry": {"type": "string", "description": "Title of the entry, or its number in that day."},
            "new_date": {**_DAY, "description": "move: the day it goes to, YYYY-MM-DD, if it changes."},
            "start": {**_TIME, "description": "move: the new start, HH:MM, if it changes."},
            "end": {**_TIME, "description": "move: the new end, HH:MM."},
        },
        ["action", "date"],
    ),
    _tool(
        "set_day_ends",
        "Note whether a day starts at the accommodation and whether the user goes back there "
        "afterwards. Only then ways from and to the accommodation are part of that day. Set only "
        "the end the user spoke about; leave the other one out.",
        {
            "date": _DAY,
            "start": {"type": "string", "enum": ["stay", "open"], "description": "stay: the day starts at the accommodation."},
            "end": {"type": "string", "enum": ["stay", "open"], "description": "stay: the user goes back to the accommodation."},
        },
        ["date"],
    ),
    _tool(
        "plan_day_ways",
        "Plan the ways between the entries of a day that have a time and a place (and from and to "
        "the accommodation, if the day starts or ends there).",
        {"date": _DAY},
        ["date"],
    ),
    _tool(
        "read_plan",
        "Show the user the plan or a part of it, and get its details yourself: trip (flight, "
        "addresses, ways to and from the airport), day (one day, needs date), costs (what is "
        "planned so far costs), all.",
        {"show": {"type": "string", "enum": ["trip", "day", "costs", "all"]}, "date": _DAY},
        ["show"],
    ),
    conversation.NOTE_TOPIC,
]


# -- one turn ----------------------------------------------------------------------


def _text(args: dict, name: str, limit: int = 200) -> str | None:
    value = args.get(name)
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _whole(args: dict, name: str) -> int | None:
    """A whole number; models sometimes send 2.0 or "2"."""
    value = args.get(name)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _date(value) -> str | None:
    try:
        return datetime.date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        return None


def _invalid(message: str, **more) -> dict:
    return {"status": "invalid", "message": message, **more}


def _moment_brief(iso: str) -> str:
    return iso[:16].replace("T", " ")


def _way_brief(route: dict) -> dict:
    brief = {
        "mode": route["mode"], "departure": _moment_brief(route["departure"]),
        "arrival": _moment_brief(route["arrival"]), "duration_minutes": route["duration_minutes"],
    }
    if route["mode"] == "transit":
        brief.update(transfers=route["transfers"], walk_minutes=route["walk_minutes"], lines=texts._lines(route))
    if route.get("price"):
        brief["price"] = texts.money(route["price"])
    if route["is_estimate"]:
        brief["estimated_without_timetable"] = True
    return brief


def _journey_brief(number: int, journey: dict, review: dict) -> dict:
    def part(data: dict) -> dict:
        legs = data["legs"]
        return {
            "departure": _moment_brief(legs[0]["departure"]), "arrival": _moment_brief(legs[-1]["arrival"]),
            "stops": data["stops"], "duration_minutes": data["duration_minutes"],
            "airline": legs[0].get("carrier"),
        }

    brief = {"number": number, "outbound": part(journey)}
    if journey.get("inbound"):
        brief["flight_home"] = part(journey["inbound"])
    price = texts.total_price(journey)
    if price:
        brief["price"] = texts.money(price)
    tags = (review.get(journey["id"]) or {}).get("tags")
    if tags:
        brief["tags"] = tags
    return brief


class Work:
    """One turn of the agent: the tools the LLM can call, and what they leave for the reply."""

    def __init__(self, *, state, itinerary: Itinerary, planner, toolbox, journeys, suggestions, today, tab_day):
        self.state, self.itinerary, self.planner, self.toolbox = state, itinerary, planner, toolbox
        self.today, self.tab_day = today, tab_day
        #: The connections the user can choose from: of the last search, or of a search of this turn.
        self.journeys = list(journeys)
        self.review: dict = {}
        #: The last list of places shown before this turn.
        self.suggestions = suggestions
        #: The blocks of facts for the reply, in the order they came up; a later
        #: block with the same key replaces the earlier one.
        self.blocks: dict[str, str] = {}
        self.result: dict | None = None
        self.rejected: dict[str, str] = {}
        #: Airport ways planned freshly in this turn: the chat offers them as clickable choices.
        self.fresh_ways: list[str] = []
        #: Days whose entries or ways this turn touched.
        self.touched: list[str] = []
        #: Days whose ways are planned; they are kept up to date when the day changes.
        self.way_days = set(itinerary.day_ways)
        self.found: dict = {"search": None}
        self._built: tuple | None = None
        self.points = conversation.known_points(itinerary, suggestions)
        #: Every tool result of this turn: what the text of the LLM may refer to.
        self.facts: list[dict] = []
        self.calls: list[str] = []
        #: What the LLM passed to the tools: a time the user named ("um 15 Uhr") is in there.
        self.asked: list[dict] = []
        #: Whether a tool changed the trip or the plan in this turn.
        self.changed = False
        self._handlers = {
            "set_trip_details": self.set_trip_details, "search_connections": self.search_connections,
            "choose_connection": self.choose_connection, "set_start_address": self.set_start_address,
            "set_accommodation": self.set_accommodation, "plan_airport_ways": self.plan_airport_ways,
            "choose_way_option": self.choose_way_option, "remove_from_plan": self.remove_from_plan,
            "find_way": self.find_way,
            "add_to_day": self.add_to_day, "change_day": self.change_day, "set_day_ends": self.set_day_ends,
            "plan_day_ways": self.plan_day_ways, "read_plan": self.read_plan,
            "note_topic": self.note_topic, "search_places": self.search_places,
            "find_location": self.find_location,
        }

    # -- what the LLM gets -----------------------------------------------------

    def tools(self) -> list[Tool]:
        """The tools of this turn: those of the backend, and those of the tool server if it answers."""
        try:
            remote = conversation._with_day(self.toolbox.tools())
        except ToolError:
            logger.warning("The tool server does not answer; the agent runs without the search for places.")
            remote = []
        return [*LOCAL_TOOLS, *(tool for tool in remote if tool.name in ("search_places", "find_location"))]

    def execute(self, name: str, args: dict) -> dict:
        """Run one tool call of the LLM. Whatever happens, the LLM gets an answer it can act on."""
        handler = self._handlers.get(name)
        self.calls.append(name)
        self.asked.append(args if isinstance(args, dict) else {})
        if handler is None:
            result = _invalid(f"There is no tool {name}.")
        else:
            try:
                result = handler(args if isinstance(args, dict) else {})
            except PlannerUnavailable:
                result = {"status": "error", "message": "The Journey Planner cannot be reached right now. Nothing was changed by this call."}
            except ToolError:
                result = {"status": "error", "message": "The search for places cannot be reached right now."}
        self.facts.append(result)
        if name not in _READ_ONLY and result.get("status") == "ok":
            self.changed = True
        return result

    def situation(self, before: list) -> dict:
        """The state of the trip as plain data, put before the LLM with every message."""
        data = self.plan_data()
        data["connections_on_offer"] = [
            _journey_brief(number, journey, self.review)
            for number, journey in enumerate(self.journeys, start=1) if self._fits(journey)
        ]
        base = self._base()
        data.update(
            known_points=self.points, last_list=base["last_list"], topic_notes=base["topic_notes"],
            day_open_in_plan=self.tab_day, before_your_turn=before,
        )
        return data

    def _base(self) -> dict:
        return conversation.situation(
            self.state, self.itinerary, suggestions=self.suggestions, done=[], not_used={}, must_ask=None,
            tab_day=self.tab_day, talk_day=None, has_blocks=False,
        )

    def trip(self) -> dict:
        state = self.state
        return {
            **{name: state.value(name) for name in FIELDS},
            "assumed_not_said_by_the_user": [name for name in FIELDS if state.provenance(name) == INFERRED],
            "missing_for_a_search": state.missing_required_fields(),
        }

    def plan_data(self) -> dict:
        """The plan as the LLM sees it: everything that is stored, without the geometry."""
        itinerary = self.itinerary
        main, back = itinerary.routes.get(MAIN), itinerary.routes.get(RETURN)
        chosen = None
        if main:
            def flight(route: dict) -> dict:
                legs = route["legs"]
                return {
                    "from": texts._airport(legs[0]["origin"]), "to": texts._airport(legs[-1]["destination"]),
                    "departure": _moment_brief(route["departure"]), "arrival": _moment_brief(route["arrival"]),
                    "stops": len(legs) - 1,
                }

            chosen = {
                "outbound": flight(main),
                "be_at_the_departure_airport_by": _moment_brief(itinerary.deadline(ACCESS)),
            }
            if back:
                chosen["flight_home"] = flight(back)
                chosen["be_at_the_airport_for_the_flight_home_by"] = _moment_brief(itinerary.deadline(RETURN_ACCESS))
        ways = {}
        for kind, (role, flight_kind, _) in WAYS.items():
            if flight_kind not in itinerary.routes:
                continue
            route = itinerary.routes.get(kind)
            if route is not None and route["state"] == "chosen":
                ways[kind] = {"planned": True, **_way_brief(route),
                              "options_by_public_transport": len(itinerary.transit_options(kind))}
            elif role in itinerary.places:
                ways[kind] = {"planned": False, "can_be_planned": True}
            else:
                ways[kind] = {"planned": False, "needs": _NEEDS[role]}
        stay, home = itinerary.places.get(ACCOMMODATION), itinerary.places.get(HOME)
        days = self._base()["days_of_the_stay"]
        for day in days:
            day["ways_planned"] = day["date"] in itinerary.day_ways
        return {
            "trip": self.trip(),
            "chosen_connection": chosen,
            "start_address": home and home["label"],
            "accommodation": stay and {"name": (stay.get("info") or {}).get("name") or stay["address"], "found_as": stay["label"]},
            "ways_to_and_from_the_airport": ways,
            "days_of_the_stay": days,
        }

    # -- the trip and its connections ------------------------------------------

    def _apply_trip(self, args: dict) -> dict[str, str]:
        """Store the trip values of a tool call. Returns what was rejected, with the reason."""
        from agent.main_agent import _changes

        data = {name: args[name] for name in _TRIP_ARGS if args.get(name) is not None}
        for name in ("travelers", "max_stops"):
            if name in data:
                data[name] = _whole(data, name) if _whole(data, name) is not None else data[name]
        changes = _changes(data)
        if not changes:
            return {}
        before = self.state.to_dict()
        checked = dict(changes)
        catalog = places.catalog(self.planner)
        rejected = catalog.check(checked) if catalog else {}
        rejected.update(self.state.apply(checked, today=self.today))
        self.trip_changed(before)
        self.rejected.update(rejected)
        return rejected

    def trip_changed(self, before: dict) -> list[str]:
        """Keep the plan in line with new trip values. Returns the names of the values that changed."""
        after = self.state.to_dict()
        changed = [name for name in after if after[name]["value"] != (before.get(name) or {}).get("value")]
        itinerary = self.itinerary
        # Another city to fly from or to: the address given there no longer fits.
        if "origin" in changed:
            itinerary.drop_place(HOME)
        if "destination" in changed:
            itinerary.drop_place(ACCOMMODATION)
            itinerary.items.clear()
            itinerary.day_ends.clear()
            self.way_days.clear()
        if any(name in changed for name in _FLIGHT_FIELDS) and itinerary.routes:
            # The chosen connection belongs to the old trip.
            itinerary.clear_routes()
        return changed

    def _fits(self, journey: dict) -> bool:
        """Whether a connection of an earlier search still belongs to the trip as it is now."""
        state = self.state
        departure, back = state.value("departure"), state.value("return")
        legs = journey.get("legs") or []
        if not legs or not departure:
            return False
        for name, found in (("origin", legs[0].get("origin")), ("destination", legs[-1].get("destination"))):
            wanted = state.value(name)
            if not wanted or (isinstance(found, str) and places.fold(found) != places.fold(wanted)):
                return False
        if not departure["earliest"] <= legs[0]["departure"][:10] <= departure["latest"]:
            return False
        inbound = journey.get("inbound")
        if state.is_one_way():
            return inbound is None
        if not inbound or not back:
            return False
        return back["earliest"] <= inbound["legs"][0]["departure"][:10] <= back["latest"]

    def set_trip_details(self, args: dict) -> dict:
        rejected = self._apply_trip(args)
        answer = {"status": "invalid" if rejected else "ok", "trip": self.trip()}
        if rejected:
            answer["not_stored"] = rejected
        if not self.itinerary.routes.get(MAIN) and self.state.is_complete():
            answer["note"] = "Everything for a search is known. No connection is chosen."
        return answer

    def search_connections(self, args: dict) -> dict:
        from agent.main_agent import _result, build_search_request

        rejected = self._apply_trip(args)
        if rejected:
            return _invalid("Some values were not stored, so nothing was searched.", not_stored=rejected, trip=self.trip())
        state = self.state
        if not state.is_complete():
            return {
                "status": "incomplete", "missing": state.missing_required_fields(), "trip": self.trip(),
                "message": "Ask the user for what is missing; do not guess it.",
            }
        request = build_search_request(state)
        try:
            answer = self.planner.plan(request)
        except PlannerUnavailable:
            answer = {"status": "error"}
        if answer["status"] == "error":
            self.result = _result("error")
            self._put("journeys", texts.SEARCH_FAILED)
            return {"status": "error", "message": "The flight search cannot be reached right now. The user is told so below your text."}
        assumed = [name for name in FIELDS if state.provenance(name) == INFERRED]
        if answer["status"] == "ok":
            journeys = answer["journeys"]
            self.review = optimizer.review(journeys) if settings.OPTIMIZATION_AGENT_ENABLED else {}
            self.result = _result("ok", journeys=journeys, review=self.review)
            self.journeys = journeys
            chosen = self.itinerary.routes.get(MAIN)
            if chosen and not any(journey["id"] == chosen.get("journey_id") for journey in journeys):
                self.itinerary.clear_routes()
            self._put("journeys", texts.journey_list(journeys, self.review))
            return {
                "status": "ok", "searched_for": texts.summary(request),
                "connections": [_journey_brief(n, journey, self.review) for n, journey in enumerate(journeys, start=1)],
                "shown_to_the_user": "as a numbered list below your first part, with prices and times",
                "assumed_not_said_by_the_user": assumed,
                "connection_chosen": MAIN in self.itinerary.routes,
            }
        details = answer["no_results"]
        self.result = _result("no_results", no_results=details, alternative=None)
        self.journeys = []
        self._put("journeys", texts.no_results(request, details))
        closest = details.get("closest_journey")
        return {
            "status": "no_results", "searched_for": texts.summary(request), "reason": details.get("reason"),
            "direction": details.get("direction"),
            "closest_outside_the_criteria": closest and {
                "price": texts.money(texts.total_price(closest)), "stops": closest["stops"],
            },
            "shown_to_the_user": "the reason, as one sentence below your first part",
            "assumed_not_said_by_the_user": assumed,
        }

    def choose_connection(self, args: dict) -> dict:
        number = _whole(args, "number")
        offered = [journey for journey in self.journeys if self._fits(journey)]
        if not offered:
            return _invalid("There is no list of connections for the trip as it is now. Search first.")
        if number is None or not 1 <= number <= len(self.journeys) or not self._fits(self.journeys[number - 1]):
            return _invalid(f"The list has the numbers 1 to {len(self.journeys)}.")
        journey = self.journeys[number - 1]
        itinerary = self.itinerary
        if not itinerary.choose_main(journey):
            return _invalid("This connection has no airport data and cannot be planned further. Offer another one.")
        main, back = itinerary.routes[MAIN], itinerary.routes.get(RETURN)
        self._put("flight", texts.chosen_flight(
            main, back, itinerary.deadline(ACCESS), itinerary.deadline(RETURN_ACCESS) if back else None,
        ))
        answer = {"status": "ok", "chosen": number, **self._kept_up()}
        answer["plan"] = self.plan_data()
        return answer

    # -- addresses and the ways to and from the airport ------------------------

    def _kept_up(self) -> dict:
        """Plan again what was planned and no longer fits: airport ways and the ways of days."""
        problems: dict[str, str] = {}
        again = []
        for kind in WAYS:
            route = self.itinerary.routes.get(kind)
            if route is None or route["state"] != "stale" or not self.itinerary.needs_planning(kind):
                continue
            if door_to_door._plan(self.itinerary, kind, self.planner, problems):
                again.append(kind)
                self._show_way(kind, fresh=True)
        failed = []
        for date in sorted(self.way_days):
            if date in self.itinerary.day_ways:
                continue
            if not self.itinerary.day_items(date):
                self.way_days.discard(date)
            elif day_ways.plan(self.itinerary, date, self.planner):
                self._touch(date)
            else:
                failed.append(date)
        found = {}
        if again:
            found["ways_planned_again"] = again
        if problems:
            found["problems"] = problems
        if failed:
            found["ways_of_days_not_planned_again"] = failed
        return found

    def _show_way(self, kind: str, *, fresh: bool) -> None:
        route = self.itinerary.routes[kind]
        if fresh and route["mode"] in ("transit", "walk"):
            block = texts.way_choices(kind, self.itinerary.options.get(kind, []), route)
            if kind not in self.fresh_ways:
                self.fresh_ways.append(kind)
        else:
            block = texts.way(kind, route)
        if route["mode"] == "taxi":
            block += "\n" + local_info.taxi_hint(door_to_door.city_of(kind, self.state))
        self._put(f"way:{kind}", block)

    def _too_far(self, role: str, point: dict) -> str | None:
        """An address far away from its airport is a wrong match of the address search."""
        flight = MAIN if MAIN in self.itinerary.routes else None
        if flight is None:
            return None
        hub = self.itinerary.hub(ACCESS if role == HOME else EGRESS)
        distance = door_to_door._km(point, hub)
        if distance > door_to_door.MAX_KM_TO_AIRPORT:
            return (
                f"The address found ({point.get('label')}) is about {round(distance)} km away from "
                f"{hub['name']}. It was not stored. Ask for the address again, with the city."
            )
        return None

    def _place_answer(self, role: str) -> dict:
        place = self.itinerary.places[role]
        self._put(role, texts.place_line(role, place))
        open_ways = [
            kind for kind in door_to_door._WAYS_OF[role]
            if self.itinerary.needs_planning(kind) and kind not in self.itinerary.routes
        ]
        answer = {"status": "ok", "stored": place["label"], **self._kept_up()}
        if open_ways:
            answer["ways_that_can_be_planned_now"] = open_ways
        elif MAIN not in self.itinerary.routes:
            answer["note"] = "No connection is chosen yet, so no way to or from the airport can be planned."
        return answer

    def set_start_address(self, args: dict) -> dict:
        address = _text(args, "address")
        if not address:
            return _invalid("address is required.")
        found = self.planner.geocode(address, self.state.value("origin"))
        if not found:
            return {"status": "not_found", "message": "The address was not found. Ask for street, house number and city."}
        problem = self._too_far(HOME, found[0])
        if problem:
            return _invalid(problem)
        self.itinerary.set_place(HOME, address, found[0])
        return self._place_answer(HOME)

    def set_accommodation(self, args: dict) -> dict:
        number, address = _whole(args, "list_number"), _text(args, "address")
        itinerary = self.itinerary
        if number is not None:
            listed = self.current_list() or {}
            if listed.get("kind") != day_plan.STAYS:
                return _invalid("The current list does not show places to stay. Search for accommodation first, or pass an address.")
            offered = listed.get("places") or []
            if not 1 <= number <= len(offered):
                return _invalid(f"The list has the numbers 1 to {len(offered)}.")
            chosen = offered[number - 1]
            point = {"label": ", ".join(part for part in (chosen["name"], chosen.get("address")) if part),
                     **chosen["coordinates"], "source": "places"}
            problem = self._too_far(ACCOMMODATION, point)
            if problem:
                return _invalid(problem)
            itinerary.set_place(
                ACCOMMODATION, chosen["name"], point,
                info={name: chosen.get(name) for name in door_to_door._STAY_INFO if chosen.get(name) is not None},
            )
        elif address:
            found = self.planner.geocode(address, self.state.value("destination"))
            if not found:
                return {"status": "not_found", "message": "The accommodation was not found. Ask for its name with the street, or for the address."}
            problem = self._too_far(ACCOMMODATION, found[0])
            if problem:
                return _invalid(problem)
            itinerary.set_place(ACCOMMODATION, address, found[0])
        else:
            return _invalid("Give an address or a list_number.")
        return self._place_answer(ACCOMMODATION)

    def plan_airport_ways(self, args: dict) -> dict:
        kinds = args.get("ways")
        kinds = [kinds] if isinstance(kinds, str) else (kinds if isinstance(kinds, list) else [])
        mode = args.get("mode")
        if not kinds:
            return _invalid("ways is required.")
        itinerary, answers = self.itinerary, {}
        for kind in dict.fromkeys(kinds):
            if kind not in WAYS:
                answers[str(kind)] = _invalid("Unknown way.")
                continue
            role, flight, _ = WAYS[kind]
            if flight not in itinerary.routes:
                answers[kind] = _invalid(
                    "No connection is chosen yet." if MAIN not in itinerary.routes
                    else "The trip is one-way: there is no flight home."
                )
                continue
            if role not in itinerary.places:
                answers[kind] = _invalid(f"Not possible yet: it needs {_NEEDS[role]}.")
                continue
            if mode is not None and mode not in door_to_door._ALLOWED_MODES[kind]:
                answers[kind] = _invalid(f"{mode} is not possible for this way; possible: {', '.join(door_to_door._ALLOWED_MODES[kind])}.")
                continue
            # Without a wish the planner decides between public transport and a short walk.
            switched = itinerary.set_mode(kind, mode) if mode else False
            fresh = False
            if itinerary.needs_planning(kind):
                problems: dict[str, str] = {}
                if not door_to_door._plan(itinerary, kind, self.planner, problems):
                    answers[kind] = {"status": "error", "message": " ".join(problems.values())}
                    continue
                fresh = True
            route = itinerary.routes[kind]
            self._show_way(kind, fresh=fresh and not switched)
            answers[kind] = {
                "status": "ok", "planned": _way_brief(route),
                "to_choose_from": [
                    {"option": number, **_way_brief(option)}
                    for number, option in enumerate(itinerary.transit_options(kind), start=1)
                ] + [_way_brief(option) for option in itinerary.options.get(kind, []) if option["mode"] != "transit"],
                "advice": texts.taxi_advice(route),
            }
        return {"status": "ok" if any(a["status"] == "ok" for a in answers.values()) else "invalid",
                "ways": answers, "shown_to_the_user": "the ways with their times, below your first part"}

    def choose_way_option(self, args: dict) -> dict:
        kind, number = args.get("way"), _whole(args, "option")
        if kind not in WAYS or kind not in self.itinerary.routes:
            return _invalid("This way is not planned yet. Plan it first with plan_airport_ways.")
        count = len(self.itinerary.transit_options(kind))
        if number is None or not self.itinerary.choose_option(kind, number):
            return _invalid(
                f"There are {count} listed ways by public transport; take a number from 1 to {count}." if count
                else "There is no list of ways by public transport for this way. Plan it again with plan_airport_ways."
            )
        self._show_way(kind, fresh=False)
        return {"status": "ok", "planned": _way_brief(self.itinerary.routes[kind])}

    def remove_from_plan(self, args: dict) -> dict:
        what = args.get("what")
        what = [what] if isinstance(what, str) else (what if isinstance(what, list) else [])
        if not what:
            return _invalid("what is required.")
        itinerary, removed, missing = self.itinerary, [], []
        roles = {"start_address": HOME, "accommodation": ACCOMMODATION}
        # Addresses first: their ways go with them and are then not missing.
        gone = set()
        for name in sorted(dict.fromkeys(what), key=lambda name: name not in roles):
            if name in gone:
                continue
            if name in roles and roles[name] in itinerary.places:
                gone.update(door_to_door._WAYS_OF[roles[name]])
                kinds = door_to_door._WAYS_OF[roles[name]]
                itinerary.drop_place(roles[name])
                self.blocks.pop(roles[name], None)
            elif name in WAYS and name in itinerary.routes:
                kinds = [name]
                itinerary.routes.pop(name)
                itinerary.options.pop(name, None)
            else:
                missing.append(str(name))
                continue
            removed.append(name)
            for kind in kinds:
                self.blocks.pop(f"way:{kind}", None)
                if kind in self.fresh_ways:
                    self.fresh_ways.remove(kind)
        if not removed:
            return _invalid("None of this is in the plan, so nothing was removed.", not_in_the_plan=missing)
        self._put("removed", texts.plan_removed(removed))
        answer = {"status": "ok", "removed": removed, "shown_to_the_user": "what was removed, below your first part"}
        if missing:
            answer["not_in_the_plan"] = missing
        return answer

    # -- a way between any two places ---------------------------------------------

    def _point(self, text: str, city: str | None) -> tuple[dict | None, str | None, bool]:
        """A place the LLM names as a point: (point, problem, whether it lies at home)."""
        itinerary = self.itinerary
        key = places.fold(text).replace(" ", "_")
        if key in _ROLE_WORDS:
            role = _ROLE_WORDS[key]
            place = itinerary.places.get(role)
            if place is None:
                return None, f"Not known yet: {_NEEDS[role]}.", role == HOME
            name = (place.get("info") or {}).get("name") or place["label"]
            return {"label": name, "latitude": place["latitude"], "longitude": place["longitude"]}, None, role == HOME
        if key in _AIRPORT_WORDS:
            if MAIN not in itinerary.routes:
                return None, "No connection is chosen yet, so the airport is not known.", False
            hub = itinerary.hub(_AIRPORT_WORDS[key])
            return {"label": hub["name"], "latitude": hub["latitude"], "longitude": hub["longitude"],
                    "code": hub.get("code")}, None, key == "departure_airport"
        if key in _CENTRE_WORDS:
            # The middle of the destination, as the address search knows the city itself.
            town = city or self.state.value("destination")
            found = self.planner.geocode(town, None) if town else []
            if not found:
                return None, "The centre of the city was not found. Name a place there.", False
            return {"label": f"{town} Zentrum", "latitude": found[0]["latitude"],
                    "longitude": found[0]["longitude"]}, None, False
        entry = day_plan._entry_named(itinerary, text, None)
        if entry is not None:
            return day_ways.point_of(entry), None, False
        for place in (self.current_list() or {}).get("places") or []:
            if places.fold(place["name"]) == places.fold(text) and place.get("coordinates"):
                return {"label": place["name"], **place["coordinates"]}, None, False
        home_city = self.state.value("origin")
        near = city or self.state.value("destination")
        found = self.planner.geocode(text, near)
        if not found:
            return None, f"The place {text!r} was not found. Ask for it more exactly.", False
        at_home = bool(near and home_city and places.fold(near) == places.fold(home_city))
        point = found[0]
        return {"label": point.get("label") or text, "latitude": point["latitude"],
                "longitude": point["longitude"]}, None, at_home

    def _moment(self, value, at_home: bool) -> str | None:
        """A local time the LLM gives, with the UTC offset of the place it is meant for."""
        try:
            moment = datetime.datetime.fromisoformat(str(value).strip().replace(" ", "T"))
        except ValueError:
            return None
        if moment.tzinfo is not None:
            return moment.isoformat()
        main = self.itinerary.routes.get(MAIN)
        offset = None
        if main:
            offset = main["departure"][19:] if at_home else main["arrival"][19:]
        elif self.journeys:
            legs = self.journeys[0]["legs"]
            offset = legs[0]["departure"][19:] if at_home else legs[-1]["arrival"][19:]
        if not offset:
            # No flight to read the offset from: Central European Time, where most of the cities lie.
            offset = moment.replace(tzinfo=zoneinfo.ZoneInfo("Europe/Berlin")).strftime("%z")
            offset = f"{offset[:3]}:{offset[3:]}"
        return moment.strftime("%Y-%m-%dT%H:%M:00") + offset

    def find_way(self, args: dict) -> dict:
        origin, destination = _text(args, "origin"), _text(args, "destination")
        if not origin or not destination:
            return _invalid("origin and destination are required.")
        city = _text(args, "city")
        start, problem, start_home = self._point(origin, city)
        if start is None:
            return _invalid(problem)
        end, problem, end_home = self._point(destination, city)
        if end is None:
            return _invalid(problem)
        at_home = start_home or end_home
        depart, arrive = args.get("depart_after"), args.get("arrive_by")
        if bool(depart) == bool(arrive):
            return _invalid("Give exactly one of depart_after and arrive_by, as YYYY-MM-DDTHH:MM.")
        when = self._moment(depart or arrive, at_home)
        if when is None:
            return _invalid("The time must be YYYY-MM-DDTHH:MM.")
        mode = args.get("mode") if args.get("mode") in ("auto", "transit", "taxi", "car", "walk") else "auto"
        route, options = self.planner.local_routes(
            start, end, arrive_by=when if arrive else None, depart_after=when if depart else None, mode=mode,
        )
        way = local_route(DAY, route.get("mode") or ("transit" if mode == "auto" else mode), route)
        self._put(f"free:{len(self.blocks)}", texts.free_way(start["label"], end["label"], way))
        others = [local_route(DAY, option.get("mode") or "transit", option) for option in options[:4]]
        return {
            "status": "ok", "from": start["label"], "to": end["label"], "way": _way_brief(way),
            "other_ways": [_way_brief(other) for other in others if other["departure"] != way["departure"] or other["mode"] != way["mode"]],
            "stored": False, "shown_to_the_user": "this way with its times, below your first part",
        }

    # -- places ----------------------------------------------------------------------

    def find_location(self, args: dict) -> dict:
        answer = self.toolbox.call("find_location", {
            "query": str(args.get("query") or ""), "near": args.get("near") or self.state.value("destination"),
        })
        for point in answer.get("results") or []:
            self.points.append({"name": point["label"], "latitude": point["latitude"], "longitude": point["longitude"]})
        return answer

    def search_places(self, args: dict) -> dict:
        answer = conversation._search(self.toolbox, args, self.points, self.itinerary.stay() or (None, None), self.found)
        if answer.get("status") == "ok":
            answer["note"] = "These numbers are the current list for add_to_day and set_accommodation."
        return answer

    def current_list(self) -> dict | None:
        """The list of places the numbers of the LLM refer to: of this turn if it searched, else the last one."""
        search = self.found["search"]
        if search is None:
            return self.suggestions
        if self._built is None or self._built[0] is not search:
            suggestions, listing = conversation._suggestions(search, self.state, self.itinerary.stay() or (None, None))
            self._built = (search, suggestions, listing)
        return self._built[1]

    def note_topic(self, args: dict) -> dict:
        topic, status = args.get("topic"), args.get("status")
        if topic not in conversation.TOPICS or status not in ("declined", "later", "open"):
            return _invalid("Unknown topic or status.")
        if status == "open":
            self.itinerary.topic_notes.pop(topic, None)
        else:
            self.itinerary.topic_notes[topic] = status
        return {"status": "ok", "note": "Only noted for the conversation. Nothing in the plan was changed or removed by this."}

    # -- the days of the stay ----------------------------------------------------------

    def _touch(self, date: str) -> None:
        if date not in self.touched:
            self.touched.append(date)

    def _day_brief(self, date: str) -> dict:
        itinerary = self.itinerary
        return {
            "entries": [
                {"number": number, "title": item["title"], "kind": item["kind"], "start": item.get("start"),
                 "end": item.get("end"), "has_a_place_on_the_map": bool(day_ways.point_of(item))}
                for number, item in enumerate(itinerary.day_items(date), start=1)
            ],
            "starts_at_accommodation": itinerary.at_stay(date, "start"),
            "ends_at_accommodation": itinerary.at_stay(date, "end"),
            "ways_planned": date in itinerary.day_ways,
            "ways": [
                {"from": way["from"], "to": way["to"], "departure": way["departure"][11:16],
                 "arrival": way["arrival"][11:16], "mode": way["mode"],
                 "duration_minutes": way["duration_minutes"], "conflict_minutes": way.get("conflict_minutes")}
                for way in itinerary.day_ways.get(date, [])
            ],
        }

    def _day_step(self, answers: dict, suggestions: dict | None = None) -> dict:
        """Run one change of the days through the rules of agent/day_plan.py."""
        step = day_plan.advance(self.itinerary, answers, state=self.state, planner=self.planner, suggestions=suggestions)
        # Questions are the LLM's part here: nothing waits for a fixed answer.
        self.itinerary.awaiting_time = None
        if step is None:
            return _invalid("Nothing to do: the call names nothing to add or change.")
        for detail in step.details:
            self._put(f"day:{len(self.blocks)}", detail)
        for date in step.dates:
            self._touch(date)
        answer = {"status": "ok" if step.done else "invalid", "done": step.done}
        if step.problems:
            answer["problems"] = step.problems
            self.rejected.update(step.problems)
        answer.update(self._kept_up())
        if step.dates:
            answer["days"] = {date: self._day_brief(date) for date in step.dates}
            if any(not answer["days"][date]["ways_planned"] for date in step.dates) and step.done:
                answer["note"] = "The ways of a day are planned with plan_day_ways."
        return answer

    def _clock(self, args: dict, name: str) -> tuple[str | None, str | None]:
        value = args.get(name)
        if value is None or value == "":
            return None, None
        clock = day_plan._clock(str(value))
        return clock, None if clock else f"{name} must be HH:MM."

    def add_to_day(self, args: dict) -> dict:
        date = _date(args.get("date"))
        if not date:
            return _invalid("date must be YYYY-MM-DD.")
        answers = {"plan_date": date}
        for name, key in (("start", "plan_time"), ("end", "plan_end")):
            clock, problem = self._clock(args, name)
            if problem:
                return _invalid(problem)
            if clock:
                answers[key] = clock
        number, title = _whole(args, "list_number"), _text(args, "title")
        if number is not None:
            listed = self.current_list()
            if not listed or not listed.get("places"):
                return _invalid("There is no list of places yet. Search first, or pass a title.")
            if listed.get("kind") == day_plan.STAYS:
                return _invalid("The current list shows places to stay; use set_accommodation for them.")
            answers["picked_place"] = number
            # The day and the time come from this call, not from what the list was made for.
            return self._day_step(answers, {**listed, "date": None, "time": None})
        if not title:
            return _invalid("Give a list_number or a title.")
        answers["appointment"] = title
        place = _text(args, "place")
        if place:
            answers["appointment_place"] = place
        return self._day_step(answers)

    def change_day(self, args: dict) -> dict:
        action, date = args.get("action"), _date(args.get("date"))
        if action not in ("move", "remove", "clear_day"):
            return _invalid("action must be move, remove or clear_day.")
        if not date:
            return _invalid("date must be YYYY-MM-DD.")
        answers = {"edit_action": action, "plan_date": date}
        entry = args.get("entry")
        if entry is not None and str(entry).strip():
            answers["edit_target"] = str(_whole(args, "entry")) if _whole(args, "entry") is not None else str(entry).strip()[:200]
        if action == "move":
            if args.get("new_date"):
                target = _date(args.get("new_date"))
                if not target:
                    return _invalid("new_date must be YYYY-MM-DD.")
                answers["move_to_date"] = target
            for name, key in (("start", "plan_time"), ("end", "plan_end")):
                clock, problem = self._clock(args, name)
                if problem:
                    return _invalid(problem)
                if clock:
                    answers[key] = clock
        return self._day_step(answers)

    def set_day_ends(self, args: dict) -> dict:
        date = _date(args.get("date"))
        if not date:
            return _invalid("date must be YYYY-MM-DD.")
        answers = {"plan_date": date}
        for end in DAY_ENDS:
            if args.get(end) in ("stay", "open"):
                answers[f"day_{end}"] = args[end]
        if len(answers) == 1:
            return _invalid("Give start or end, each as stay or open.")
        return self._day_step(answers)

    def plan_day_ways(self, args: dict) -> dict:
        date = _date(args.get("date"))
        days = self.itinerary.stay()
        if not date:
            return _invalid("date must be YYYY-MM-DD.")
        if days is None:
            return _invalid("No connection is chosen yet. The days can be planned after that.")
        if date < days[0] or (days[1] and date > days[1]):
            return _invalid(f"The stay runs from {days[0]} to {days[1] or 'open end'}.")
        if not day_ways.plan(self.itinerary, date, self.planner):
            return {"status": "error", "message": "The ways could not be planned right now."}
        self.way_days.add(date)
        self._touch(date)
        answer = {"status": "ok", "day": self._day_brief(date)}
        if date not in self.itinerary.day_ways:
            answer["note"] = (
                "There is no way to plan on this day: a way needs two entries that both have a time and a "
                "place on the map, or a day that starts or ends at the accommodation (set_day_ends)."
            )
        return answer

    def read_plan(self, args: dict) -> dict:
        show = args.get("show") if args.get("show") in ("trip", "day", "costs", "all") else "all"
        itinerary = self.itinerary
        date = _date(args.get("date")) if args.get("date") else None
        if show == "day" and not date:
            return _invalid("show=day needs a date.")
        if show in ("trip", "all"):
            main, back = itinerary.routes.get(MAIN), itinerary.routes.get(RETURN)
            if main:
                self._put("flight", texts.chosen_flight(
                    main, back, itinerary.deadline(ACCESS), itinerary.deadline(RETURN_ACCESS) if back else None,
                ))
            for role in (HOME, ACCOMMODATION):
                if role in itinerary.places:
                    self._put(role, texts.place_line(role, itinerary.places[role]))
            for kind in WAYS:
                if kind in itinerary.routes and itinerary.routes[kind]["state"] == "chosen":
                    self._show_way(kind, fresh=False)
        dates = [date] if show == "day" else sorted({item["date"] for item in itinerary.items}) if show == "all" else []
        for day in dates:
            self._put(f"overview:{day}", texts.day_overview(day, itinerary.day_items(day)))
            self._touch(day)
        routes = [itinerary.routes[kind] for kind in itinerary.routes]
        total = itinerary.to_dict(self.state.value("travelers"))["total_price"]
        if show in ("costs", "all"):
            ordered = [itinerary.routes[kind] for kind in (ACCESS, MAIN, EGRESS, RETURN_ACCESS, RETURN, "return_egress") if kind in itinerary.routes]
            self._put("costs", texts.costs(ordered, total, self.state.value("travelers")))
        data = self.plan_data()
        data["status"] = "ok"
        data["costs_so_far"] = total and {
            "total": texts.money(total), "contains_estimates": total["is_estimate"],
            "without_a_price_in_the_data": total["unpriced"],
        }
        data["parts_with_a_price"] = len([route for route in routes if route.get("price")])
        if date:
            data["day"] = self._day_brief(date)
        data["shown_to_the_user"] = f"the part {show!r} of the plan, below your first part"
        return data

    # -- what the user did in the interface ----------------------------------------------

    def form(self, previous_state: dict | None) -> list:
        """Values the user set in the form: already stored by the caller, the plan follows here."""
        if previous_state is None:
            return []
        changed = self.trip_changed(previous_state)
        if not changed:
            return []
        return [{
            "the_user_changed_in_the_form": changed, "trip_now": self.trip(),
            "note": "These values are stored. If the trip is complete now, the user expects a search.",
        }]

    def clicks(self, *, selected_journey, picked_place, way_choices, clicked) -> list:
        """Carry out what the user clicked; the LLM is told what happened."""
        notes = []
        if selected_journey is not None:
            number = next(
                (n for n, journey in enumerate(self.journeys, start=1) if journey["id"] == selected_journey), None
            )
            notes.append({
                "the_user_clicked": f"connection {number} of the list",
                "result": self.execute("choose_connection", {"number": number}),
            })
        if picked_place is not None and self.suggestions:
            offered = self.suggestions.get("places") or []
            number = next((n for n, place in enumerate(offered, start=1) if place.get("id") == picked_place), None)
            name = offered[number - 1]["name"] if number else None
            if self.suggestions.get("kind") == day_plan.STAYS:
                result = self.execute("set_accommodation", {"list_number": number})
            elif self.suggestions.get("date"):
                result = self.execute("add_to_day", {
                    "date": self.suggestions["date"], "list_number": number, "start": self.suggestions.get("time"),
                })
            else:
                result = {
                    "status": "needs_a_day", "list_number": number,
                    "message": "Nothing is stored yet: the list belongs to no day. Ask on which day (and at "
                               "what time) they want to go there, then call add_to_day with this list_number.",
                }
            notes.append({"the_user_clicked": f"place {number} of the last list ({name})", "result": result})
        for kind, key in (way_choices or {}).items():
            what, _, value = str(key).partition(":")
            if what == "option":
                result = self.execute("choose_way_option", {"way": kind, "option": value})
            else:
                result = self.execute("plan_airport_ways", {"ways": [kind], "mode": value})
            notes.append({"the_user_clicked": f"{key} for the way {kind}", "result": result})
        if clicked:
            self.calls.append("plan_click")
            result = self._day_step(dict(clicked))
            self.facts.append(result)
            self.changed = self.changed or result.get("status") == "ok"
            notes.append({"the_user_clicked": "in the plan: " + day_plan.click_text(clicked), "result": result})
        return notes

    # -- the reply ---------------------------------------------------------------------------

    def _put(self, key: str, text: str) -> None:
        self.blocks.pop(key, None)
        self.blocks[key] = text

    def finish(self) -> tuple[list[str], dict | None]:
        """The blocks of the reply in their order, and the list of places for the chat, if any."""
        self._kept_up()
        itinerary = self.itinerary
        blocks = list(self.blocks.values())
        for date in sorted(self.touched):
            if date not in itinerary.day_ways or not itinerary.day_items(date):
                continue
            stops, left_out = day_ways.chain(itinerary, date)
            ways = texts.day_ways(
                date, itinerary.day_ways.get(date, []), left_out,
                stay_known=ACCOMMODATION in itinerary.places,
                open_start=not itinerary.at_stay(date, "start"), open_end=not itinerary.at_stay(date, "end"),
                timed=len(stops), next_door=day_ways.next_door(itinerary, date),
            )
            if ways:
                blocks.append(ways)
        suggestions = None
        if self.found["search"] is not None:
            suggestions = self.current_list()
            blocks.append(self._built[2])
        return blocks, suggestions


def _number(text: str) -> float | None:
    """ "1.234,50" and "1234.5" as the same number."""
    text = text.strip(".,")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") == 1 and len(text.split(".")[1]) == 3:
        text = text.replace(".", "")
    try:
        return float(text)
    except ValueError:
        return None


def _is_date(text: str, match: re.Match) -> bool:
    """ "13.12." and "am 13.12" are a day, not a clock time; "13.12 Uhr" is a clock time."""
    if ":" in match.group():
        return False
    day, month = (int(part) for part in match.group().split("."))
    if not (1 <= day <= 31 and 1 <= month <= 12) or _UHR.match(text, match.end()):
        return False
    return text[match.end():match.end() + 1] == "." or bool(_DAY_WORD.search(text[:match.start()]))


def unknown_values(text: str, allowed: str) -> list[str]:
    """The clock times and amounts of money in a text of the LLM that the turn does not know.

    `allowed` is everything the turn knows: the situation, the tool results,
    the blocks the code wrote and the user's message.
    """
    known = {_number(first or second) for first, second in _AMOUNT.findall(allowed)}
    known |= {float(amount) for amount in _JSON_AMOUNT.findall(allowed)}
    unknown = [first or second for first, second in _AMOUNT.findall(text) if _number(first or second) not in known]
    plain = allowed.replace(".", ":")
    for match in _CLOCK.finditer(text):
        if not _is_date(text, match) and match.group().replace(".", ":") not in plain:
            unknown.append(match.group())
    return unknown


def harmless(text: str, allowed: str) -> bool:
    """Whether a text of the LLM names no clock time and no amount of money of its own."""
    return not unknown_values(text, allowed)


def _parts(text: str, facts_between: bool = False) -> tuple[str, str]:
    """The part of the LLM's answer before the facts and the part after them.

    If the LLM wrote no dividing line although facts are shown, a question at
    the end of its text still belongs below them.
    """
    # With more than one dividing line the LLM wrote facts of its own in between: those are the
    # cards' job, so only the first and the last part count.
    parts = _SPLIT.split(_ASK.sub("", text))
    intro, closing = " ".join(parts[0].split()), " ".join(parts[-1].split()) if len(parts) > 1 else ""
    if facts_between and not closing and intro.endswith("?"):
        sentences = _SENTENCE.split(intro)
        if len(sentences) > 1:
            intro, closing = " ".join(sentences[:-1]), sentences[-1]
    return intro, closing


def run(
    *, state, text, history, llm, planner, toolbox, itinerary: Itinerary, journeys, suggestions,
    today, previous_state=None, selected_journey=None, picked_place=None, way_choices=None, clicked=None,
    tab_day=None,
):
    """One turn in which the LLM decides what is done. Returns a `main_agent.Turn`.

    Raises LLMError if the LLM fails before anything was done; the caller then
    saves nothing and the user can send the message again.
    """
    from agent.main_agent import Turn

    # Open questions of the other modes do not exist here: the LLM reads the conversation itself.
    itinerary.awaiting_time = itinerary.awaiting_pick = itinerary.asked_topic = itinerary.talk_day = None
    work = Work(
        state=state, itinerary=itinerary, planner=planner, toolbox=toolbox, journeys=journeys,
        suggestions=suggestions, today=today, tab_day=tab_day,
    )
    before = [
        *work.form(previous_state),
        *work.clicks(selected_journey=selected_journey, picked_place=picked_place, way_choices=way_choices, clicked=clicked),
    ]
    said = (
        text or (day_plan.click_text(clicked) if clicked else "") or door_to_door.click_text(way_choices)
        or "(Der Nutzer hat in der Oberfläche etwas angeklickt oder das Formular geändert, ohne etwas zu schreiben.)"
    )
    data = work.situation(before)
    system = prompts.agent_system(today=today, situation=data)
    drafted = False
    try:
        outcome = llm.run_tools(
            [*history[-HISTORY_LENGTH:], Message("user", said)], system=system, tools=work.tools(),
            execute=work.execute, max_rounds=MAX_ROUNDS,
        )
        answer = outcome.text
    except LLMError as error:
        if not work.blocks:
            raise
        # Something was done already: the user gets the facts with the code's own sentence.
        logger.warning("The LLM failed after it had acted; the facts are sent with a fixed sentence: %s", type(error).__name__)
        answer, drafted = "", True
    logger.info("Agent turn: tools=%s", ",".join(work.calls) or "-")

    blocks, suggestions_new = work.finish()
    intro, closing = _parts(answer, facts_between=bool(blocks))
    allowed = "\n".join([
        json.dumps(data, ensure_ascii=False), json.dumps(work.facts, ensure_ascii=False),
        json.dumps(work.asked, ensure_ascii=False), *blocks, said,
    ])
    not_sent = False
    for place, part in (("before", intro), ("after", closing)):
        unknown = unknown_values(part, allowed) if part else []
        if unknown:
            # Only the values are logged, never the text: they are what the data did not contain.
            logger.warning("The LLM named a time or a price of its own %s the facts (%s); that part is not sent.",
                           place, ", ".join(unknown))
            not_sent = drafted = True
            if place == "before":
                intro = ""
            else:
                closing = ""
    if not intro:
        if blocks:
            intro = texts.PROGRESS if work.changed else texts.FOUND
        else:
            # Nothing to show and the text was not usable: say so instead of a bare "Alles klar".
            intro = texts.NOT_SENT if not_sent else texts.TALK_DRAFT
    reply = "\n".join(part for part in (intro, *blocks, closing) if part)
    turn = Turn(reply, work.result, work.rejected, suggestions_new, drafted)
    turn.choices = door_to_door.choices_for(itinerary, work.fresh_ways)
    return turn
