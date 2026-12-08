"""Test doubles for the agentic mode: a scripted chat model and a fake MCP server.

Used by agentic/tests/ and by `manage.py agent_eval --model scripted`, so the
evaluation runs reproducibly without a network.
"""

import copy
import itertools
import threading
from typing import Any

from django.db import connection
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

_ids = itertools.count(1)


class ScriptedModel(GenericFakeChatModel):
    """Answers with the next message of its script; tools are "bound" by ignoring them.

    No fake model of LangChain supports `bind_tools`; the documentation's advice
    for unit tests is to subclass one and return itself.
    """

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        content = result.generations[0].message.content
        if content == RATE_LIMITED:
            raise ModelRateLimitError("429 RESOURCE_EXHAUSTED (scripted)")
        if content == SERVER_ERROR:
            raise ModelAPIError("504 DEADLINE_EXCEEDED (scripted)")
        return result


#: A script entry: this model call is refused with HTTP 429, as the provider does at its rate limit.
RATE_LIMITED = "<rate limited>"
#: A script entry: this model call fails on the provider's side, as Gemini's 504 DEADLINE_EXCEEDED does.
SERVER_ERROR = "<server error>"


class RoutedModel(BaseChatModel):
    """One script per agent, picked by the system prompt: for runs where agents work in parallel.

    With the specialists in threads a single script would be read in no fixed
    order; here each agent reads only its own.
    """

    scripts: dict[str, Any]

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        system = next((message.content for message in messages if message.type == "system"), "")
        role = "flights" if "Flug-Spezialist" in system else "places" if "Orts-Spezialist" in system else "main"
        return ChatResult(generations=[ChatGeneration(message=next(self.scripts[role]))])

    @property
    def _llm_type(self) -> str:
        return "routed-fake"


def routed(*, main, flights=(), places=()):
    """A model factory like `scripted`, with a script per agent."""
    scripts = {"main": iter(main), "flights": iter(flights), "places": iter(places)}
    return lambda callbacks: RoutedModel(scripts=scripts, callbacks=callbacks)


def call(name: str, **args) -> AIMessage:
    """A model message that calls one tool."""
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"call-{next(_ids)}", "type": "tool_call"}])


def with_usage(message: AIMessage, input_tokens: int, output_tokens: int) -> AIMessage:
    """The message with the token counts a provider reports (usage_metadata)."""
    return message.model_copy(update={"usage_metadata": {
        "input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": input_tokens + output_tokens}})


def calls(*items: tuple[str, dict]) -> AIMessage:
    """A model message that calls several tools at once (parallel tool calls)."""
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"call-{next(_ids)}", "type": "tool_call"}
                                     for name, args in items])


def scripted(*messages):
    """A model factory as the orchestrator takes it: callbacks -> model."""
    script = iter(messages)
    return lambda callbacks: ScriptedModel(messages=script, callbacks=callbacks)


def _stop(code, name, lat, lon):
    return {"name": name, "code": code, "coordinates": {"latitude": lat, "longitude": lon}}


BER, LIS = _stop("BER", "Flughafen Berlin Brandenburg", 52.3667, 13.5033), _stop("LIS", "Aeroporto de Lisboa", 38.7742, -9.1342)


def flight(flight_id, origin, destination, departure, arrival, price, *, stops=0, provider="dummy"):
    legs = [{"mode": "flight", "origin": origin["name"], "destination": destination["name"], "departure": departure,
             "arrival": arrival, "carrier": "Example Air", "number": "EX 1", "origin_stop": origin,
             "destination_stop": destination}]
    offer_price = {"amount": price, "currency": "EUR", "basis": "per_person"}
    return {"id": flight_id, "legs": legs, "stops": stops, "duration_minutes": 235, "price": offer_price,
            "offers": [{"id": f"{flight_id}-a", "provider": provider, "price": offer_price,
                        "is_price_estimate": False, "booking_url": None}]}


def pair(out, back):
    total = {"amount": round(out["price"]["amount"] + back["price"]["amount"], 2), "currency": "EUR",
             "basis": "per_person"}
    return {**out, "id": f"{out['id']}+{back['id']}", "inbound": back, "total_price": total}


EARLY = pair(flight("out-early", BER, LIS, "2027-05-20T06:40:00+02:00", "2027-05-20T09:35:00+01:00", 120.0),
             flight("back-1", LIS, BER, "2027-05-24T10:30:00+01:00", "2027-05-24T15:20:00+02:00", 130.0))
LATER = pair(flight("out-later", BER, LIS, "2027-05-20T11:05:00+02:00", "2027-05-20T14:00:00+01:00", 150.0),
             flight("back-1", LIS, BER, "2027-05-24T10:30:00+01:00", "2027-05-24T15:20:00+02:00", 130.0))

HOTEL = {"id": "osm-N1", "kind": "accommodation", "name": "Hotel do Chiado", "category": "hotel", "stars": 4.0,
         "address": "Rua Nova do Almada 114, Lisboa", "coordinates": {"latitude": 38.7105, "longitude": -9.1406},
         "distance_m": 210, "sources": ["openstreetmap"]}
HOSTEL = {"id": "osm-N2", "kind": "accommodation", "name": "Lisbon Destination Hostel", "category": "hostel",
          "address": "Praça Dom Pedro IV", "coordinates": {"latitude": 38.7139, "longitude": -9.1394},
          "distance_m": 480, "sources": ["openstreetmap"]}


def route(mode, departure, arrival, *, minutes, estimate, price=None, line=None):
    leg = {"mode": mode, "departure": departure, "arrival": arrival, "line": line,
           "origin": {"name": "A"}, "destination": {"name": "B"}}
    if price is not None:
        leg["price"] = {"amount": price, "currency": "EUR", "basis": "trip_total"}
        leg["is_price_estimate"] = True
    return {"mode": mode, "legs": [leg], "departure": departure, "arrival": arrival, "duration_minutes": minutes,
            "transfers": 0, "walk_minutes": 0, "is_estimate": estimate, "source": "estimate" if estimate else "transitous"}


def door_to_door(args: dict) -> dict:
    """What the route calculator answers, for the flight it is given (shape of planner/trip.py)."""
    journey, travelers = args["journey"], args.get("travelers", 1)
    inbound = journey.get("inbound")
    flights = [("outbound", "Hinflug", journey)] + ([("inbound", "Rückflug", inbound)] if inbound else [])
    parts, missing = [], []

    def way(kind, label, departure, arrival, present):
        if present:
            parts.append({"kind": kind, "label": label, "route": route(
                "taxi", departure, arrival, minutes=40, estimate=True, price=48.0),
                "price": {"amount": 48.0, "currency": "EUR"}, "is_estimate": True, "source": "estimate"})
        else:
            missing.append({"kind": kind, "label": label, "reason": "no_home" if kind in (
                "access", "return_egress") else "no_stay"})

    def flight_part(kind, label, part):
        legs = part["legs"]
        amount = part["price"]["amount"] * travelers
        parts.append({"kind": kind, "label": label, "flight": {
            "id": part["id"], "departure": legs[0]["departure"], "arrival": legs[-1]["arrival"],
            "origin": {"code": legs[0]["origin_stop"]["code"]}, "destination": {"code": legs[-1]["destination_stop"]["code"]},
            "stops": 0, "carriers": ["Example Air"], "price": part["price"]},
            "price": {"amount": amount, "currency": "EUR"}, "is_estimate": False, "demo_data": True,
            "source": ["dummy"]})

    home, stay = args.get("home"), args.get("stay")
    way("access", "Weg zum Flughafen", "2027-05-20T03:50:00+02:00", "2027-05-20T04:30:00+02:00", home)
    flight_part("outbound", "Hinflug", journey)
    way("egress", "Weg vom Flughafen zur Unterkunft", "2027-05-20T10:05:00+01:00", "2027-05-20T10:45:00+01:00", stay)
    if stay:
        parts.append({"kind": "stay", "label": "Unterkunft", "place": stay, "nights": 4, "price": None,
                      "is_estimate": False, "source": None})
    else:
        missing.append({"kind": "stay", "label": "Unterkunft", "reason": "no_stay"})
    if inbound:
        way("return_access", "Weg von der Unterkunft zum Flughafen", "2027-05-24T07:50:00+01:00",
            "2027-05-24T08:30:00+01:00", stay)
        flight_part("inbound", "Rückflug", inbound)
        way("return_egress", "Weg vom Flughafen nach Hause", "2027-05-24T15:50:00+02:00",
            "2027-05-24T16:30:00+02:00", home)
    priced = [part for part in parts if part.get("price")]
    known = round(sum(part["price"]["amount"] for part in priced), 2)
    budget = args.get("budget")
    unpriced = [part["kind"] for part in parts if not part.get("price")]
    moving = [part.get("route") or part["flight"] for part in parts if part["kind"] != "stay"]
    return {
        "status": "complete" if not missing else "incomplete", "parts": parts, "missing": missing,
        "costs": {"currency": "EUR", "known_total": known, "unpriced": unpriced,
                  "estimated_share": sum(part["price"]["amount"] for part in priced if part["is_estimate"]),
                  "items": [{"kind": part["kind"], "label": part["label"], "amount": part["price"]["amount"],
                             "currency": "EUR", "is_estimate": part["is_estimate"]} for part in priced]},
        "budget": {"limit": budget["amount"], "currency": "EUR", "known_total": known,
                   "status": "unknown" if unpriced else ("within" if known <= budget["amount"] else "over"),
                   "remaining": round(budget["amount"] - known, 2), "unpriced": unpriced} if budget else None,
        "flags": {"estimates": [part["kind"] for part in parts if part["is_estimate"]],
                  "demo_data": [part["kind"] for part in parts if part.get("demo_data")], "unpriced": unpriced},
        "departure": moving[0]["departure"], "arrival": moving[-1]["arrival"],
    }


class FakeMcp:
    """Plays the MCP server with fixed data; records every call and whether a transaction was open."""

    TOOLS = ("search_places", "find_location", "search_flights", "transit_connections", "taxi_estimate",
             "plan_door_to_door")

    def __init__(self, *, down=(), empty=(), flights=(EARLY, LATER), places=(HOTEL, HOSTEL), stand_in=False,
                 together=()):
        self.down, self.empty = set(down), set(empty)
        self.flights, self.places = list(flights), list(places)
        #: find_location answers like the planner's stand-in geocoder (GEOCODER=dummy).
        self.stand_in = stand_in
        #: Tools whose first calls must run at the same time: each waits until all have started.
        self.together = set(together)
        self._barrier = threading.Barrier(len(self.together), timeout=5) if self.together else None
        self.calls = []

    def tools(self):
        return list(self.TOOLS)

    def call(self, name, args):
        self.calls.append({"name": name, "args": copy.deepcopy(args), "in_transaction": connection.in_atomic_block})
        if name in self.together:
            self.together.discard(name)
            self._barrier.wait()
        if name in self.down:
            return {"status": "unavailable", "message": f"{name} cannot be reached right now."}
        if name in self.empty:
            return {"status": "no_results", "message": None, "journeys": [], "places": [], "results": [],
                    "connections": [], "no_results": {"reason": "no_connection", "direction": None}}
        if name == "find_location":
            answer = {"status": "ok", "results": [{"label": args["query"], "latitude": 38.71, "longitude": -9.14}]}
            return {**answer, "demo_data": True, "notes": "Stand-in address search."} if self.stand_in else answer
        if name == "search_flights":
            return {"status": "ok", "journeys": copy.deepcopy(self.flights), "demo_data": True}
        if name == "search_places":
            return {"status": "ok", "places": copy.deepcopy(self.places), "total": len(self.places),
                    "notes": "Ordered by distance. No room prices."}
        if name == "transit_connections":
            ride = route("transit", "2027-06-12T11:12:00+01:00", "2027-06-12T11:48:00+01:00", minutes=36,
                         estimate=False, line="Metro Vermelha")
            return {"status": "ok", "connections": [ride], "walk": None, "source": "transitous"}
        if name == "taxi_estimate":
            taxi = route("taxi", "2027-06-12T11:25:00+01:00", "2027-06-12T11:50:00+01:00", minutes=25,
                         estimate=True, price=21.0)
            return {"status": "ok", "estimate": {"route": taxi, "price": {"amount": 21.0, "currency": "EUR",
                                                                         "basis": "trip_total"},
                                                 "distance_km": 7.4, "duration_minutes": 25, "is_estimate": True,
                                                 "method": "Schätzung"}}
        if name == "plan_door_to_door":
            return {"status": "ok", "trip": door_to_door(args)}
        raise AssertionError(f"unexpected tool {name}")

    def names(self):
        return [item["name"] for item in self.calls]
