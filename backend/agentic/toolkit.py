"""The tools of the agentic mode, as LangChain tools over the MCP server.

Each tool calls one tool of the MCP server (mcp-server/src/server.py) through
the backend's MCP client (agent/toolbox.py), stores what comes back in the
registry and gives the model a compact view with ids. Places and flights are
named by id when the model passes them on: coordinates, flight data, the
number of travellers and the budget come from the registry and the brief,
never from what the model writes into the arguments.

Why the own MCP client and not langchain-mcp-adapters: the adapters are
archived (0.3.2, mcp<2) and `langchain[mcp]` needs mcp>=2.3, while the MCP
server runs mcp 1.x; the backend's client is a few lines of stdlib and already
tested against this server.
"""

import logging
import time
from typing import Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from agent.toolbox import ToolError
from agentic import brief as briefs
from agentic.limits import RunBudget
from agentic.registry import Registry

logger = logging.getLogger(__name__)

WayMode = Literal["auto", "transit", "taxi"]


class FindLocation(BaseModel):
    query: str = Field(description="Address or name of the place, e.g. 'Florastraße 10, Berlin' or 'Flughafen Lissabon'.")
    near: str | None = Field(None, description="City the place is in, if known.")


class LocalWay(BaseModel):
    origin_id: str = Field(description="id of the start: a location (L…) or a place (P…).")
    destination_id: str = Field(description="id of the end: a location (L…) or a place (P…).")
    arrive_by: str | None = Field(None, description="Arrive at the latest then, ISO 8601 with offset. Exactly one of arrive_by and depart_after.")
    depart_after: str | None = Field(None, description="Leave at the earliest then, ISO 8601 with offset.")


class SearchFlights(BaseModel):
    origin: str = Field(description="City of departure.")
    destination: str = Field(description="City of arrival.")
    departure_earliest: str = Field(description="First possible outbound day, YYYY-MM-DD.")
    departure_latest: str | None = Field(None, description="Last possible outbound day, YYYY-MM-DD.")
    return_earliest: str | None = Field(None, description="First possible return day, YYYY-MM-DD; omit for one-way.")
    return_latest: str | None = Field(None, description="Last possible return day, YYYY-MM-DD.")
    max_stops: int | None = Field(None, description="Most changes per direction; 0 = direct only.")


class SearchPlaces(BaseModel):
    kind: Literal["sights", "restaurants", "accommodation"]
    near_id: str = Field(description="id of the location (L…) or place (P…) to search around.")
    radius_km: float | None = Field(None, description="How far around, 0.1 to 20 km.")
    category: Literal["hotel", "hostel", "guest_house", "apartment"] | None = Field(None, description="Accommodation only.")
    min_stars: float | None = Field(None, description="Accommodation only: at least this many stars.")
    cuisine: str | None = Field(None, description="Restaurants only: one English word, e.g. italian.")


class DoorToDoor(BaseModel):
    flight_id: str = Field(description="id of the flight option (F…).")
    home_id: str | None = Field(None, description="id of the home location (L…), if known.")
    stay_id: str | None = Field(None, description="id of the place to stay (P… or L…), if known.")
    access_mode: WayMode | None = Field(None, description="Way to the departure airport; default auto.")
    egress_mode: WayMode | None = Field(None, description="Way from the arrival airport to the stay.")
    return_access_mode: WayMode | None = Field(None, description="Way from the stay to the airport.")
    return_egress_mode: WayMode | None = Field(None, description="Way from the airport home.")


class Toolkit:
    def __init__(self, box, registry: Registry, budget: RunBudget, brief: dict):
        self.box = box
        self.registry = registry
        self.budget = budget
        self.brief = brief
        #: Ids this toolkit added; a specialist works with a fork and reads only its own results.
        self.added: list[str] = []
        #: MCP calls made through this toolkit.
        self.calls = 0

    def fork(self) -> "Toolkit":
        """The same registry and limits, with its own list of added ids.

        The model may start several specialists at once; each one must only
        see what its own searches found.
        """
        return Toolkit(self.box, self.registry, self.budget, self.brief)

    def _add(self, kind: str, data: dict, **details) -> str:
        entry_id = self.registry.add(kind, data, **details)
        self.added.append(entry_id)
        return entry_id

    # -- calling the MCP server ----------------------------------------------------------

    def call(self, tool: str, args: dict) -> dict:
        """One MCP call within the limits of the turn; never raises."""
        if any(failure["tool"] == tool for failure in self.registry.failures):
            # Unreachable once in this turn: asking again only costs time (the next turn tries again).
            return {"status": "unavailable", "message": "Schon in dieser Anfrage nicht erreichbar; nicht erneut versucht."}
        refused = self.budget.take_tool_call()
        if refused == "deadline":
            return {"status": "skipped", "message": "Das Zeitbudget ist aufgebraucht; kein weiterer Aufruf."}
        if refused:
            return {"status": "skipped", "message": "Die Zahl der Toolaufrufe ist ausgeschöpft."}
        self.calls += 1
        self.budget.report(step_text(tool, args))
        started = time.monotonic()
        try:
            answer = self.box.call(tool, args)
        except ToolError as error:
            logger.warning("MCP tool %s failed: %s", tool, error)
            answer = {"status": "unavailable", "message": "Der Tool-Server hat nicht geantwortet."}
        if not isinstance(answer, dict):
            answer = {"status": "unavailable", "message": "Der Tool-Server hat keine verwertbare Antwort geschickt."}
        status = answer.get("status")
        self.budget.log.append({"tool": tool, "status": status, "ms": round((time.monotonic() - started) * 1000)})
        if status == "unavailable":
            self.registry.failed(tool, answer.get("message"))
        return answer

    # -- the tools ---------------------------------------------------------------------

    def find_location(self, query: str, near: str | None = None) -> dict:
        answer = self.call("find_location", {"query": query, "near": near})
        if answer.get("status") != "ok":
            return _plain(answer, "results")
        # The stand-in geocoder only guesses a point near the city; ways from there are approximate.
        demo = bool(answer.get("demo_data"))
        results = []
        for item in answer["results"]:
            entry_id = self._add("location", {**item, "query": query}, source="geocoding", demo=demo)
            results.append({"id": entry_id, "label": item["label"], "latitude": item["latitude"],
                            "longitude": item["longitude"]})
        reply = {"status": "ok", "results": results}
        if demo:
            reply.update({"demo_data": True, "notes": "Ersatz-Adresssuche: Koordinaten nur ungefähr (Demo)."})
        return reply

    def transit_connections(self, origin_id: str, destination_id: str, arrive_by: str | None = None,
                            depart_after: str | None = None) -> dict:
        ends = self._ends(origin_id, destination_id)
        if "status" in ends:
            return ends
        answer = self.call("transit_connections", {**ends, "arrive_by": arrive_by, "depart_after": depart_after})
        if answer.get("status") != "ok":
            if answer.get("status") == "no_results":
                self.registry.empty.append({"tool": "transit_connections", "detail": f"{origin_id} → {destination_id}"})
            return _plain(answer, "connections")
        rides = [(ride, False) for ride in answer.get("connections") or []]
        if answer.get("walk"):
            rides.append((answer["walk"], True))
        views = []
        for route, walk in rides:
            entry_id = self._add("transit", {**route, "between": [origin_id, destination_id]},
                                         source=route.get("source"), is_estimate=bool(route.get("is_estimate")))
            views.append(_route_view(entry_id, route, walk=walk))
        return {"status": "ok", "connections": views, "notes": "Fahrpreise sind nicht bekannt."}

    def taxi_estimate(self, origin_id: str, destination_id: str, arrive_by: str | None = None,
                      depart_after: str | None = None) -> dict:
        ends = self._ends(origin_id, destination_id)
        if "status" in ends:
            return ends
        answer = self.call("taxi_estimate", {**ends, "arrive_by": arrive_by, "depart_after": depart_after})
        if answer.get("status") != "ok" or not answer.get("estimate"):
            return _plain(answer)
        estimate = answer["estimate"]
        route = estimate["route"]
        entry_id = self._add("taxi", {**estimate, "between": [origin_id, destination_id]},
                                     source="estimate", is_estimate=True)
        return {**_route_view(entry_id, route), "price_eur": estimate["price"]["amount"], "is_estimate": True,
                "method": estimate.get("method")}

    def search_flights(self, origin: str, destination: str, departure_earliest: str,
                       departure_latest: str | None = None, return_earliest: str | None = None,
                       return_latest: str | None = None, max_stops: int | None = None) -> dict:
        travelers = int(self.brief.get("travelers") or 1)
        answer = self.call("search_flights", {
            "origin": origin, "destination": destination, "departure_earliest": departure_earliest,
            "departure_latest": departure_latest, "return_earliest": return_earliest, "return_latest": return_latest,
            "travelers": travelers, "max_stops": max_stops,
        })
        if answer.get("status") != "ok":
            if answer.get("status") == "no_results":
                self.registry.empty.append({"tool": "search_flights", "detail": answer.get("no_results")})
            return {**_plain(answer, "options"), "no_results": answer.get("no_results")}
        options = []
        for journey in answer["journeys"]:
            demo = _demo_flight(journey)
            entry_id = self._add("flight", journey, source=_providers(journey), demo=demo,
                                         is_estimate=_estimated_flight(journey))
            options.append(_flight_view(entry_id, journey, travelers))
        return {"status": "ok", "options": options, "travelers": travelers,
                "notes": "Beste Option zuerst (Preis, dann Dauer). demo_data = erfundene Demo-Flüge."}

    def search_places(self, kind: str, near_id: str, radius_km: float | None = None, category: str | None = None,
                      min_stars: float | None = None, cuisine: str | None = None) -> dict:
        point = self.registry.point(near_id)
        if point is None:
            return {"status": "invalid", "message": f"{near_id} ist keine bekannte id; erst find_location aufrufen."}
        answer = self.call("search_places", {
            "kind": kind, "latitude": point["latitude"], "longitude": point["longitude"], "radius_km": radius_km,
            "category": category, "min_stars": min_stars, "cuisine": cuisine, "limit": 6,
        })
        if answer.get("status") != "ok":
            if answer.get("status") == "no_results":
                self.registry.empty.append({"tool": "search_places", "detail": kind})
            return _plain(answer, "places")
        views = []
        for place in answer["places"]:
            # "dummy": the planner's demo places; "sample": invented places of the Places Service.
            demo = bool({"dummy", "sample"} & set(place.get("sources") or []))
            entry_id = self._add("place", {**place, "near": near_id}, source=place.get("sources"), demo=demo)
            views.append({
                "id": entry_id, "name": place.get("name"), "category": place.get("category"),
                "stars": place.get("stars"), "distance_m": place.get("distance_m"), "address": place.get("address"),
                "cuisine": place.get("cuisine"), **({"demo_data": True} if demo else {}),
            })
        return {"status": "ok", "places": views, "total": answer.get("total"), "notes": answer.get("notes")}

    def plan_door_to_door(self, flight_id: str, home_id: str | None = None, stay_id: str | None = None,
                          access_mode: str | None = None, egress_mode: str | None = None,
                          return_access_mode: str | None = None, return_egress_mode: str | None = None) -> dict:
        flight = self.registry.get(flight_id, "flight")
        if flight is None:
            return {"status": "invalid", "message": f"{flight_id} ist keine Flugoption aus search_flights."}
        ignored = None
        if home_id and not self.brief.get("home_address"):
            # The start of the trip is the traveller's address; a city centre would be a guess.
            home_id, ignored = None, "home_id ignoriert: die Anfrage nennt keine Startadresse."
        home, stay = self.registry.point(home_id), self.registry.point(stay_id)
        for given, point in ((home_id, home), (stay_id, stay)):
            if given and point is None:
                return {"status": "invalid", "message": f"{given} ist keine bekannte id."}
        ways = {kind: mode for kind, mode in (("access", access_mode), ("egress", egress_mode),
                                              ("return_access", return_access_mode),
                                              ("return_egress", return_egress_mode)) if mode}
        answer = self.call("plan_door_to_door", {
            "journey": flight.data, "travelers": int(self.brief.get("travelers") or 1), "home": home, "stay": stay,
            "budget": briefs.budget(self.brief), "ways": ways or None,
        })
        if answer.get("status") != "ok" or not answer.get("trip"):
            return _plain(answer)
        trip = answer["trip"]
        entry_id = self._add(
            "trip", {**trip, "flight_id": flight.id, "home_id": home_id, "stay_id": stay_id}, source="route-calculator",
            is_estimate=bool(trip["flags"]["estimates"]), demo=bool(trip["flags"]["demo_data"]),
        )
        view = _trip_view(entry_id, trip)
        return {**view, "note": ignored} if ignored else view

    # -- as LangChain tools --------------------------------------------------------------

    def tools(self, *names: str) -> list[StructuredTool]:
        return [TOOLS[name](self) for name in names]

    def _ends(self, origin_id: str, destination_id: str) -> dict:
        origin, destination = self.registry.point(origin_id), self.registry.point(destination_id)
        if origin is None or destination is None:
            unknown = origin_id if origin is None else destination_id
            return {"status": "invalid", "message": f"{unknown} ist keine bekannte id; erst find_location aufrufen."}
        return {
            "origin_latitude": origin["latitude"], "origin_longitude": origin["longitude"],
            "origin_label": origin["label"], "destination_latitude": destination["latitude"],
            "destination_longitude": destination["longitude"], "destination_label": destination["label"],
        }


def _tool(name: str, schema, description: str):
    def make(kit: Toolkit) -> StructuredTool:
        return StructuredTool.from_function(func=getattr(kit, name), name=name, description=description,
                                            args_schema=schema)
    return make


TOOLS = {
    "find_location": _tool("find_location", FindLocation,
                           "Coordinates of an address or a named place. Returns ids (L…) for the other tools."),
    "transit_connections": _tool("transit_connections", LocalWay,
                                 "Local public transport between two ids from the timetable. No estimates, no fares."),
    "taxi_estimate": _tool("taxi_estimate", LocalWay,
                           "A taxi between two ids: time and price estimated from the distance, marked as estimate."),
    "search_flights": _tool("search_flights", SearchFlights,
                            "Flights between two cities, one-way or with return, ranked by the route calculator. "
                            "The number of travellers is taken from the request. Returns ids (F…)."),
    "search_places": _tool("search_places", SearchPlaces,
                           "Accommodation, restaurants or sights around an id (no prices, no free rooms). Returns ids (P…)."),
    "plan_door_to_door": _tool("plan_door_to_door", DoorToDoor,
                               "The route calculator: a flight option (F…) from door to door with the ways to and from "
                               "the airports, the known costs, the budget check and what is missing."),
}


PLACE_KINDS = {"accommodation": "Unterkünfte", "restaurants": "Restaurants", "sights": "Sehenswürdigkeiten"}


def step_text(tool: str, args: dict) -> str:
    """What a tool call does, as one line of the progress in the interface."""
    if tool == "find_location":
        return f"Ort suchen: {str(args.get('query') or '')[:60]}"
    if tool == "search_flights":
        return f"Flüge suchen: {args.get('origin')} → {args.get('destination')}"
    if tool == "search_places":
        return f"{PLACE_KINDS.get(args.get('kind'), 'Orte')} suchen"
    if tool == "transit_connections":
        return "Verbindungen im Nahverkehr suchen"
    if tool == "taxi_estimate":
        return "Taxifahrt schätzen"
    if tool == "plan_door_to_door":
        return "Routenrechner: Reise von Tür zu Tür"
    return tool


def _plain(answer: dict, empty_list: str | None = None) -> dict:
    """A tool answer without data: its status and message, as the model reads it."""
    plain = {"status": answer.get("status") or "unavailable", "message": answer.get("message")}
    if empty_list:
        plain[empty_list] = []
    return plain


def _route_view(entry_id: str, route: dict, *, walk: bool = False) -> dict:
    lines = [leg.get("line") or leg.get("vehicle") for leg in route["legs"] if leg["mode"] not in ("walk",)]
    return {
        "id": entry_id, "mode": "walk" if walk else route["mode"], "departure": route["departure"],
        "arrival": route["arrival"], "duration_minutes": route["duration_minutes"],
        "transfers": route.get("transfers", 0), "walk_minutes": route.get("walk_minutes", 0),
        "lines": [line for line in lines if line], "is_estimate": bool(route.get("is_estimate")),
    }


def _flight_view(entry_id: str, journey: dict, travelers: int) -> dict:
    def part(flight):
        legs = flight["legs"]
        return {
            "departure": legs[0]["departure"], "arrival": legs[-1]["arrival"],
            "from": (legs[0].get("origin_stop") or {}).get("code") or legs[0].get("origin"),
            "to": (legs[-1].get("destination_stop") or {}).get("code") or legs[-1].get("destination"),
            "stops": len(legs) - 1,
            "carriers": sorted({leg.get("carrier") for leg in legs if leg.get("carrier")}),
        }

    price = journey.get("total_price") or journey.get("price")
    view = {"id": entry_id, "outbound": part(journey), "return": part(journey["inbound"]) if journey.get("inbound") else None}
    if price:
        per_person = price.get("basis") == "per_person"
        view["price_per_person_eur"] = price["amount"] if per_person else None
        view["price_all_travellers_eur"] = round(price["amount"] * travelers, 2) if per_person else price["amount"]
    else:
        view["price_all_travellers_eur"] = None
    if _demo_flight(journey):
        view["demo_data"] = True
    return view


def _trip_view(entry_id: str, trip: dict) -> dict:
    parts = []
    for part in trip["parts"]:
        moving = part.get("route") or part.get("flight") or {}
        parts.append({
            "kind": part["kind"], "label": part["label"], "departure": moving.get("departure"),
            "arrival": moving.get("arrival"), "mode": (part.get("route") or {}).get("mode"),
            "price_eur": (part.get("price") or {}).get("amount"), "is_estimate": part["is_estimate"],
            **({"demo_data": True} if part.get("demo_data") else {}),
            **({"nights": part.get("nights")} if part["kind"] == "stay" else {}),
        })
    budget = trip.get("budget")
    return {
        "id": entry_id, "status": trip["status"], "departure": trip["departure"], "arrival": trip["arrival"],
        "parts": parts, "missing": [item["label"] for item in trip["missing"]],
        "known_cost_eur": trip["costs"]["known_total"], "unpriced": trip["costs"]["unpriced"],
        "budget": {"status": budget["status"], "limit_eur": budget["limit"], "remaining_eur": budget["remaining"]}
        if budget else None,
    }


def _offers(journey: dict) -> list[dict]:
    return [offer for flight in (journey, journey.get("inbound") or {}) for offer in flight.get("offers") or []]


def _demo_flight(journey: dict) -> bool:
    return any(offer.get("provider") == "dummy" for offer in _offers(journey))


def _estimated_flight(journey: dict) -> bool:
    return any(offer.get("is_price_estimate") for offer in _offers(journey))


def _providers(journey: dict) -> list[str]:
    return sorted({offer.get("provider") for offer in _offers(journey) if offer.get("provider")})
