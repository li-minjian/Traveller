"""The LLM leads the conversation, with tools.

Once a connection is chosen, the reply is no longer one fixed sentence plus a
fixed question. The LLM gets the situation of the trip, what the code did
with the latest message, and tools; it decides what to say, whether to search
for places, and what to ask next.

What stays with the code:

* Everything that can be computed: flights, ways, times, storing. The code
  has done that before this step runs (`this_turn`).
* Every fact the user sees. Places come from a tool and are shown as cards by
  the code; the LLM writes two short parts of text around them and never
  repeats names, times or prices.
* The checks: coordinates for a search must be known points, a day must lie
  in the stay, and a text that names a price or a time the data does not
  contain is replaced by the code's own sentence.

The tools come from the MCP server (agent/toolbox.py): `search_places` and
`find_location`. One more tool is local, because it changes the session:
`note_topic` remembers that the user does not want to be asked about
something again.

If the LLM or the tool server fails, the caller falls back to the fixed
questions of agent/door_to_door.py and agent/day_plan.py.
"""

import datetime
import json
import logging
import math
import re
from dataclasses import dataclass

from django.conf import settings

from agent import local_info, prompts, texts
from agent.toolbox import ToolError
from llm import Message, Tool
from planning.itinerary import ACCOMMODATION, EGRESS, HOME, MAIN, RETURN, WAYS, Itinerary

logger = logging.getLogger(__name__)

#: What the form-reading step hands over to this step instead of acting on it.
SEARCH_KEYS = ("suggest_kind", "suggest_near", "suggest_cuisine", "stay_type")
#: What the closing question can be about, and the field a bare answer then belongs to.
ASK_FIELDS = {
    "accommodation": "accommodation_address", "home": "home_address", "time": "plan_time",
    "day": "plan_date", "pick": "picked_place", "day_ends": "day_start",
}
#: The headings of the parts of a trip. A question about what is shown right
#: above it (which of these places, at what time) needs none.
HEADINGS = {"accommodation": "Unterkunft", "home": "Anreise", "day": "Deine Tage"}
TOPICS = ("accommodation", "home", "airport_ways", "day_plans", "sights", "restaurants", "day_ends", "entry_times")
#: How many places one list shows.
LIST_LENGTH = 6
#: Coordinates of a search must lie this close to a point the code knows.
KNOWN_POINT_METRES = 400
HISTORY_LENGTH = 10
#: The tools of the MCP server this conversation hands to the LLM.
GUIDED_TOOLS = ("search_places", "find_location")
_ASK = re.compile(r"^\s*ASK:\s*([a-z_]+)\s*$", re.IGNORECASE | re.MULTILINE)
_SPLIT = re.compile(r"^\s*-{3,}\s*$", re.MULTILINE)
_CLOCK = re.compile(r"\b\d{1,2}[:.]\d{2}\b")
_MONEY = re.compile(r"€|\bEUR\b|\bEuro\b", re.IGNORECASE)

NOTE_TOPIC = Tool(
    name="note_topic",
    description=(
        "Remember how the user feels about a topic, so that you do not ask about it again: "
        "\"declined\" if they do not want it or do not need help with it, \"later\" if they want "
        "to deal with it later, \"open\" to forget an earlier note."
    ),
    parameters={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "enum": list(TOPICS)},
            "status": {"type": "string", "enum": ["declined", "later", "open"]},
        },
        "required": ["topic", "status"],
    },
)


@dataclass
class Talk:
    """What the LLM said in a turn, and what it found."""

    intro: str
    closing: str
    #: What the closing asks for: a key of ASK_FIELDS, or None.
    asked: str | None
    #: A list of places for the chat (cards), or None.
    suggestions: dict | None
    #: The block the code appends for that list.
    listing: str | None


def enabled(llm) -> bool:
    """Whether the LLM leads: it can call tools, a tool server is configured, and nobody switched it off."""
    return bool(
        getattr(llm, "supports_tools", False) and settings.MCP_SERVER_URL and settings.AGENT_MODE != "form"
    )


def _metres(first: dict, second: dict) -> float:
    lat1, lon1, lat2, lon2 = (
        math.radians(value)
        for value in (first["latitude"], first["longitude"], second["latitude"], second["longitude"])
    )
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def known_points(itinerary: Itinerary, suggestions: dict | None) -> list[dict]:
    """The points a search may be centred on: what the trip already has on the map."""
    points = []
    stay = itinerary.places.get(ACCOMMODATION)
    if stay:
        name = (stay.get("info") or {}).get("name") or stay["label"]
        points.append({"name": f"Unterkunft: {name}", "latitude": stay["latitude"], "longitude": stay["longitude"]})
    if MAIN in itinerary.routes:
        hub = itinerary.hub(EGRESS)
        code = f" ({hub['code']})" if hub.get("code") else ""
        points.append({"name": f"Flughafen am Ziel: {hub['name']}{code}",
                       "latitude": hub["latitude"], "longitude": hub["longitude"]})
    for item in itinerary.items:
        coordinates = (item.get("place") or {}).get("coordinates")
        if coordinates:
            points.append({"name": f"Eintrag am {item['date']}: {item['title']}", **coordinates})
    near = (suggestions or {}).get("near")
    if near:
        points.append({"name": f"Mitte der letzten Liste: {near['label']}",
                       "latitude": near["latitude"], "longitude": near["longitude"]})
    return points


def situation(
    state, itinerary: Itinerary, *, suggestions, done, not_used, must_ask, tab_day, talk_day, has_blocks,
) -> dict:
    """What the LLM needs to know to lead the conversation, as plain data."""
    main, back = itinerary.routes.get(MAIN), itinerary.routes.get(RETURN)
    first, last = itinerary.stay() or (None, None)
    days = []
    if first:
        day = datetime.date.fromisoformat(first)
        end = datetime.date.fromisoformat(last) if last else day
        while day <= end and len(days) < 31:
            iso = day.isoformat()
            entry = {
                "date": iso, "weekday": texts.WEEKDAYS[day.weekday()],
                "entries": [
                    {"title": item["title"], "kind": item["kind"], "start": item.get("start"), "end": item.get("end")}
                    for item in itinerary.day_items(iso)
                ],
            }
            if any(item.get("start") for item in itinerary.day_items(iso)):
                entry["starts_at_accommodation"] = itinerary.at_stay(iso, "start")
                entry["ends_at_accommodation"] = itinerary.at_stay(iso, "end")
            if main and iso == first:
                entry["note"] = f"arrival day, the flight lands at {main['arrival'][11:16]}"
            if back and iso == last:
                entry["note"] = f"day of the flight home, it leaves at {back['departure'][11:16]}"
            days.append(entry)
            day += datetime.timedelta(days=1)

    stay, home = itinerary.places.get(ACCOMMODATION), itinerary.places.get(HOME)
    notes = dict(itinerary.topic_notes)
    open_points = []
    if not stay and notes.get("accommodation") != "declined":
        open_points.append({
            "topic": "accommodation",
            "what": "Where the user stays is not known. Ask whether they already have a place and offer to search for one.",
        })
    untimed = [f"{item['title']} ({item['date']})" for item in itinerary.items if not item.get("start")]
    if untimed and notes.get("entry_times") != "declined":
        open_points.append({
            "topic": "time", "optional": True,
            "what": "Open ideas without a time (shown apart from the timeline, no way is planned for them): "
                    + "; ".join(untimed) + ". Offer to set a time; do not insist.",
        })
    loose = [
        day["date"] for day in days
        if "starts_at_accommodation" in day and not (day["starts_at_accommodation"] and day["ends_at_accommodation"])
    ]
    if stay and loose and notes.get("day_ends") != "declined":
        open_points.append({
            "topic": "day_ends", "optional": True,
            "what": "On " + ", ".join(loose) + " it is not known whether the user starts at the accommodation "
                    "and goes back there afterwards, so those ways are not planned. Ask once; do not insist.",
        })
    empty = [day["date"] for day in days if not day["entries"]]
    if empty and notes.get("day_plans") != "declined":
        open_points.append({
            "topic": "day_plans", "optional": True,
            "what": f"{len(empty)} of {len(days)} days have no plans. Offer sights or restaurants; do not insist.",
        })
    if not home and notes.get("home") != "declined":
        open_points.append({
            "topic": "home", "optional": True,
            "what": "The address the user starts from is not known. Only needed to plan the way to the airport.",
        })

    last_list = None
    if suggestions:
        shown = suggestions.get("places") or []
        last_list = {
            "kind": suggestions.get("kind"),
            "day": suggestions.get("date"),
            "near": (suggestions.get("near") or {}).get("label"),
            "places_shown": [f"{number}. {place['name']}" for number, place in enumerate(shown, start=1)],
            "query": suggestions.get("query"),
            "next_offset": (suggestions.get("offset") or 0) + len(shown),
            "has_more": suggestions.get("has_more"),
        }

    return {
        "trip": {
            "from": state.value("origin"), "to": state.value("destination"),
            "travelers": state.value("travelers"),
            "outbound_flight": main and {"departure": main["departure"][:16], "arrival": main["arrival"][:16]},
            "flight_home": back and {"departure": back["departure"][:16], "arrival": back["arrival"][:16]},
        },
        "accommodation": stay and {"name": (stay.get("info") or {}).get("name") or stay["label"]},
        "start_address": home and home["label"],
        "ways_planned": [kind for kind in WAYS if kind in itinerary.routes],
        "days_of_the_stay": days,
        "known_points": known_points(itinerary, suggestions),
        "last_list": last_list,
        "day_in_conversation": talk_day,
        "day_open_in_plan": tab_day,
        "topic_notes": notes,
        "open_points": open_points,
        "must_ask": must_ask,
        "this_turn": {
            "done_by_the_code": done,
            "not_used": not_used,
            "facts_are_shown_below_your_first_part": has_blocks,
        },
    }


def run(
    *,
    llm,
    toolbox,
    state,
    itinerary: Itinerary,
    history: list,
    text: str,
    suggestions: dict | None,
    done: list[str],
    not_used: dict[str, str],
    blocks: list[str],
    must_ask: dict | None,
    tab_day: str | None,
    talk_day: str | None,
    intro_draft: str,
    closing_draft: str,
) -> Talk:
    """One turn led by the LLM. Raises LLMError or ToolError; the caller then uses the fixed texts."""
    points = known_points(itinerary, suggestions)
    found: dict = {"search": None}
    stay = itinerary.stay() or (None, None)

    def execute(name: str, args: dict) -> dict:
        if name == NOTE_TOPIC.name:
            topic, status = args.get("topic"), args.get("status")
            if topic not in TOPICS or status not in ("declined", "later", "open"):
                return {"status": "invalid", "message": "Unknown topic or status."}
            if status == "open":
                itinerary.topic_notes.pop(topic, None)
            else:
                itinerary.topic_notes[topic] = status
            return {"status": "ok"}
        if name == "find_location":
            answer = toolbox.call(name, {"query": str(args.get("query") or ""), "near": args.get("near") or state.value("destination")})
            for point in answer.get("results") or []:
                points.append({"name": point["label"], "latitude": point["latitude"], "longitude": point["longitude"]})
            return answer
        if name == "search_places":
            return _search(toolbox, args, points, stay, found)
        return {"status": "invalid", "message": f"There is no tool {name}."}

    data = situation(
        state, itinerary, suggestions=suggestions, done=done, not_used=not_used, must_ask=must_ask,
        tab_day=tab_day, talk_day=talk_day, has_blocks=bool(blocks),
    )
    # The MCP server also offers the planner's tools for the agentic mode (backend/agentic/);
    # the guided chat keeps to its two.
    tools = [*_with_day([tool for tool in toolbox.tools() if tool.name in GUIDED_TOOLS]), NOTE_TOPIC]
    outcome = llm.run_tools(
        [*history[-HISTORY_LENGTH:], Message("user", text or "(Der Nutzer hat in der Oberfläche etwas angeklickt.)")],
        system=prompts.conversation_system(situation=data),
        tools=tools,
        execute=execute,
    )

    intro, closing, asked = parse(outcome.text)
    suggestions_new, listing = None, None
    if found["search"]:
        suggestions_new, listing = _suggestions(found["search"], state, stay)
    # Whatever the LLM writes must not carry facts of its own: a price or a time
    # that the data of this turn does not contain is replaced by the code's sentence.
    allowed = json.dumps(data, ensure_ascii=False) + "\n".join(blocks) + (listing or "") + (text or "")
    if not _harmless(intro, allowed):
        logger.warning("The LLM named a fact of its own in the reply; the code's sentence is used.")
        intro = intro_draft
    if not _harmless(closing, allowed):
        closing, asked = closing_draft, (must_ask or {}).get("topic")
    if must_ask and asked != must_ask["topic"]:
        # The code needs this answer next; the LLM's question would lead elsewhere.
        closing, asked = closing_draft, must_ask["topic"]
    if suggestions_new and asked is None:
        asked = "pick"
    return Talk(intro=intro or intro_draft, closing=closing, asked=asked, suggestions=suggestions_new, listing=listing)


def parse(text: str) -> tuple[str, str, str | None]:
    """The two parts of the LLM's answer and what its question asks for."""
    asked = None
    tag = _ASK.search(text)
    if tag:
        asked = tag.group(1).lower() if tag.group(1).lower() in ASK_FIELDS else None
        text = _ASK.sub("", text)
    parts = _SPLIT.split(text, maxsplit=1)
    intro = " ".join(parts[0].split())
    closing = " ".join(parts[1].split()) if len(parts) > 1 else ""
    return intro, closing, asked


def _harmless(text: str, allowed: str) -> bool:
    if _MONEY.search(text):
        return False
    return all(clock.replace(".", ":") in allowed.replace(".", ":") for clock in _CLOCK.findall(text))


def _with_day(tools: list[Tool]) -> list[Tool]:
    """The search tool with one more argument that only the backend reads: the day a list is for."""
    result = []
    for tool in tools:
        if tool.name == "search_places":
            parameters = json.loads(json.dumps(tool.parameters))
            parameters.setdefault("properties", {})["day"] = {
                "type": ["string", "null"],
                "description": (
                    "The day of the stay the list is for, YYYY-MM-DD. Omit it for accommodation "
                    "and when no day is clear yet."
                ),
            }
            tool = Tool(tool.name, tool.description, parameters)
        result.append(tool)
    return result


def _search(toolbox, args: dict, points: list[dict], stay, found: dict) -> dict:
    args = dict(args)
    day = args.pop("day", None)
    try:
        center = {"latitude": float(args["latitude"]), "longitude": float(args["longitude"])}
    except (KeyError, TypeError, ValueError):
        return {"status": "invalid", "message": "latitude and longitude are required."}
    near = min(points, key=lambda point: _metres(point, center), default=None)
    if near is None or _metres(near, center) > KNOWN_POINT_METRES:
        return {
            "status": "invalid",
            "message": "These coordinates are not a known point. Use a point of known_points or call find_location first.",
        }
    args["limit"] = LIST_LENGTH
    answer = toolbox.call("search_places", args)
    if answer.get("status") != "ok":
        return {name: answer.get(name) for name in ("status", "message", "total", "has_more")}
    first, last = stay
    try:
        day = datetime.date.fromisoformat(str(day)).isoformat() if day else None
    except ValueError:
        day = None
    if day and first and (day < first or (last and day > last)):
        day = None
    if args.get("kind") == "accommodation":
        day = None
    found["search"] = {"args": args, "answer": answer, "day": day, "near": {**center, "label": _label(near["name"])}}
    # The model gets the names and what it may talk about, not the whole cards.
    return {
        "status": "ok",
        "shown_to_the_user_as_cards": [
            {"number": number, "name": place["name"], "category": place.get("category"),
             "stars": place.get("stars"), "distance_m": place.get("distance_m")}
            for number, place in enumerate(answer["places"], start=1)
        ],
        "total": answer.get("total"),
        "has_more": answer.get("has_more"),
        "notes": answer.get("notes"),
        "day": day,
    }


def _label(name: str) -> str:
    """ "Unterkunft: Hotel X" -> "Hotel X": the name without what kind of point it is."""
    return name.split(": ", 1)[1] if ": " in name else name


def _suggestions(search: dict, state, stay) -> tuple[dict, str]:
    args, answer = search["args"], search["answer"]
    kind, places = args["kind"], answer["places"]
    category = args.get("category") if kind == "accommodation" else None
    if kind == "accommodation":
        for place in places:
            place["price_url"] = local_info.price_check_url(
                place["name"], state.value("destination"), check_in=stay[0], check_out=stay[1],
                travelers=state.value("travelers"),
            )
        listing = texts.stay_list(places, search["near"]["label"], category)
    else:
        listing = texts.place_list(kind, places, search["day"], search["near"]["label"])
    suggestions = {
        "kind": kind, "date": search["day"], "time": None, "near": search["near"], "places": places,
        # How far around `near` was searched: the chat shows that area on the map.
        "category": category, "radius_km": answer.get("radius_km") or args.get("radius_km"),
        # To continue the same search: what was asked, where it stands, whether there is more.
        "query": {name: value for name, value in args.items() if name not in ("limit", "offset", "exclude_ids")},
        "offset": answer.get("offset") or 0,
        "total": answer.get("total"),
        "has_more": bool(answer.get("has_more")),
    }
    return suggestions, listing


__all__ = ["ASK_FIELDS", "HEADINGS", "SEARCH_KEYS", "Talk", "ToolError", "enabled", "parse", "run", "situation"]
