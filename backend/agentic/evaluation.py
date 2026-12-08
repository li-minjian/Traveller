"""Flight specialist against a direct tool call, on the same data (`manage.py agent_eval`).

Each case is a flight request with a wish in plain words. Two ways answer it:

- direct: one `search_flights` call with the structured fields of the request
  and the first option of the route calculator's ranking (cheapest, then
  shortest). No model call.
- specialist: the flight specialist agent (agentic/specialists.py) with the
  same request. It searches itself and picks.

Both picks are scored against all options of the unfiltered search: does the
pick fit the wish (`fits`), and is it the cheapest option that does (`best`)?
Counted as well: model calls, tool calls and time.

`--model scripted` runs with a scripted model and the fixed options below (the
same ones the planner's demo provider answers): reproducible, no network, and
the specialist's picks are scripted to the best option, so it checks the
harness, not the model. `--model live` runs the configured model (Gemini)
against the real MCP server.

Routing (`evaluate_routing`): does the orchestrator use the tools a kind of
request needs, and leave out those it does not? Five requests in plain words
(a trip with a hotel, a flight without a stay, a local way, places, a request
with data missing) run as whole turns against the fixed data of FakeMcp, so
only the model's choice varies. A case passes if the reply has the expected
kind, every expected tool was used and no forbidden one. A step the code did
itself (plan_door_to_door after the orchestrator stopped) does not count as
the model's.
"""

import datetime
import time
from dataclasses import dataclass, field
from typing import Callable

from agentic.limits import CountModelCalls, Limits, RunBudget
from agentic.orchestrator import AgentUnavailable, run_turn
from agentic.registry import Registry
from agentic.specialists import Specialists
from agentic.testing import EARLY, HOTEL, FakeMcp, call, scripted
from agentic.toolkit import Toolkit, _flight_view

STOPS = {"BER": "Flughafen Berlin Brandenburg", "LIS": "Aeroporto de Lisboa", "FRA": "Flughafen Frankfurt",
         "FCO": "Roma Fiumicino", "MAD": "Madrid Barajas", "MUC": "Flughafen München"}


def _hour(iso: str) -> float:
    moment = datetime.datetime.fromisoformat(iso)
    return moment.hour + moment.minute / 60


def _price(view: dict) -> float:
    return view.get("price_all_travellers_eur") or float("inf")


@dataclass(frozen=True)
class Case:
    name: str
    #: What the orchestrator hands to the specialist.
    task: str
    brief: dict
    #: The structured search the direct call makes (the fields the request reader extracts).
    search: dict
    wish: str
    #: fits(view, all views) -> bool
    fits: Callable[[dict, list[dict]], bool]
    #: The options of the planner's demo provider for this search, for the scripted run.
    fixture: tuple = field(default=(), repr=False)


# -- the options of the demo provider (FLIGHT_PROVIDER=dummy) -------------------------------


def _leg(origin, destination, departure, arrival):
    def stop(code):
        return {"code": code, "name": STOPS[code]}

    return {"mode": "flight", "origin": STOPS[origin], "destination": STOPS[destination], "departure": departure,
            "arrival": arrival, "carrier": "Example Air", "number": "EX 1", "origin_stop": stop(origin),
            "destination_stop": stop(destination)}


def _flight(ident, route, day, times, price):
    """route: airport codes, e.g. ("BER", "MAD", "LIS"); times: (departure, arrival) per leg as HH:MM+zone."""
    legs = [_leg(route[index], route[index + 1], f"{day}T{times[index][0]}", f"{day}T{times[index][1]}")
            for index in range(len(route) - 1)]
    offer_price = {"amount": price, "currency": "EUR", "basis": "per_person"}
    return {"id": ident, "legs": legs, "stops": len(legs) - 1, "price": offer_price,
            "offers": [{"id": f"{ident}-a", "provider": "dummy", "price": offer_price, "is_price_estimate": False,
                        "booking_url": None}]}


def _pair(out, back, total):
    return {**out, "id": f"{out['id']}+{back['id']}", "inbound": back,
            "total_price": {"amount": total, "currency": "EUR", "basis": "per_person"}}


D = "2027-05-20"
BER_LIS = (
    _flight("bl1", ("BER", "MUC", "MAD", "LIS"), D,
            (("06:00+02:00", "07:10+02:00"), ("08:30+02:00", "11:05+02:00"), ("12:10+01:00", "13:20+01:00")), 98.0),
    _flight("bl2", ("BER", "MAD", "LIS"), D, (("07:05+02:00", "10:15+02:00"), ("09:40+01:00", "10:45+01:00")), 119.0),
    _flight("bl3", ("BER", "MAD", "LIS"), D, (("10:15+02:00", "13:30+02:00"), ("14:05+01:00", "15:10+01:00")), 142.5),
    _flight("bl4", ("BER", "MUC", "LIS"), D, (("12:30+02:00", "13:40+02:00"), ("15:00+02:00", "17:15+01:00")), 164.0),
    _flight("bl5", ("BER", "LIS"), D, (("06:40+02:00", "09:35+01:00"),), 189.0),
)
R = "2027-05-24"
LIS_BER = (
    _flight("lb1", ("LIS", "MAD", "MUC", "BER"), R,
            (("05:45+01:00", "08:50+02:00"), ("09:40+02:00", "12:10+02:00"), ("13:05+02:00", "14:15+02:00")), 102.67),
    _flight("lb2", ("LIS", "MAD", "BER"), R, (("12:10+01:00", "15:10+02:00"), ("16:00+02:00", "20:10+02:00")), 137.9),
    _flight("lb3", ("LIS", "MUC", "BER"), R, (("14:25+01:00", "18:30+02:00"), ("19:20+02:00", "20:30+02:00")), 174.15),
)
BER_LIS_RETURN = (
    _pair(BER_LIS[0], LIS_BER[0], 200.67), _pair(BER_LIS[1], LIS_BER[0], 221.67), _pair(BER_LIS[0], LIS_BER[1], 235.9),
    _pair(BER_LIS[1], LIS_BER[1], 256.9), _pair(BER_LIS[2], LIS_BER[2], 316.65),
)
F = "2027-04-10"
FRA_ROM = (
    _flight("fr1", ("FRA", "MUC", "FCO"), F, (("13:25+02:00", "14:30+02:00"), ("17:30+02:00", "19:00+02:00")), 71.96),
    _flight("fr2", ("FRA", "MUC", "FCO"), F, (("12:05+02:00", "13:10+02:00"), ("15:20+02:00", "16:50+02:00")), 96.94),
    _flight("fr3", ("FRA", "MUC", "FCO"), F, (("06:45+02:00", "07:50+02:00"), ("09:05+02:00", "10:35+02:00")), 97.94),
    _flight("fr4", ("FRA", "FCO"), F, (("21:05+02:00", "23:00+02:00"),), 101.93),
    _flight("fr5", ("FRA", "FCO"), F, (("10:35+02:00", "12:30+02:00"),), 114.92),
)

ONE_WAY = {"task": "trip", "origin": "Berlin", "destination": "Lissabon", "departure_date": D, "one_way": True,
           "travelers": 1}
ROME = {"task": "trip", "origin": "Frankfurt", "destination": "Rom", "departure_date": F, "one_way": True,
        "travelers": 1}

CASES = (
    Case("direkt", "Einfacher Flug Berlin–Lissabon am 20.05.2027, 1 Person. Wunsch: nur Direktflug.",
         {**ONE_WAY, "flight_wishes": "nur Direktflug"},
         {"origin": "Berlin", "destination": "Lissabon", "departure_earliest": D},
         "ohne Umstieg", lambda view, views: view["outbound"]["stops"] == 0, BER_LIS),
    Case("früh_ankommen", "Einfacher Flug Berlin–Lissabon am 20.05.2027, 1 Person. Wunsch: möglichst früh in Lissabon "
         "ankommen.", {**ONE_WAY, "flight_wishes": "möglichst früh in Lissabon ankommen"},
         {"origin": "Berlin", "destination": "Lissabon", "departure_earliest": D},
         "früheste Ankunft",
         lambda view, views: view["outbound"]["arrival"] == min(item["outbound"]["arrival"] for item in views),
         BER_LIS),
    Case("ohne_wunsch", "Einfacher Flug Frankfurt–Rom am 10.04.2027, 1 Person.", ROME,
         {"origin": "Frankfurt", "destination": "Rom", "departure_earliest": F},
         "günstigste Option", lambda view, views: _price(view) == min(_price(item) for item in views), FRA_ROM),
    Case("nachmittags_direkt", "Einfacher Flug Frankfurt–Rom am 10.04.2027, 1 Person. Wunsch: Abflug nicht vor 12 Uhr, "
         "am liebsten direkt.", {**ROME, "flight_wishes": "Abflug nicht vor 12 Uhr, am liebsten direkt"},
         {"origin": "Frankfurt", "destination": "Rom", "departure_earliest": F},
         "Abflug ab 12 Uhr und direkt",
         lambda view, views: _hour(view["outbound"]["departure"]) >= 12 and view["outbound"]["stops"] == 0, FRA_ROM),
    Case("rückflug_spät", "Hin- und Rückflug Berlin–Lissabon, 20.05. bis 24.05.2027, 1 Person. Wunsch: Rückflug nicht "
         "vor 10 Uhr.", {**ONE_WAY, "one_way": False, "return_date": R, "flight_wishes": "Rückflug nicht vor 10 Uhr"},
         {"origin": "Berlin", "destination": "Lissabon", "departure_earliest": D, "return_earliest": R},
         "Rückflug ab 10 Uhr",
         lambda view, views: bool(view["return"]) and _hour(view["return"]["departure"]) >= 10, BER_LIS_RETURN),
)


# -- running ---------------------------------------------------------------------------------


def _views(registry: Registry, travelers: int) -> dict[str, dict]:
    """The flight options of a registry by the journey's own id, as the model saw them."""
    return {entry.data["id"]: _flight_view(entry.id, entry.data, travelers) for entry in registry.of_kind("flight")}


def _score(case: Case, journey_id: str | None, reference: dict[str, dict]) -> dict:
    views = list(reference.values())
    view = reference.get(journey_id)
    if view is None:
        return {"fits": False, "best": False}
    fitting = [item for item in views if case.fits(item, views)]
    fits = case.fits(view, views)
    return {"fits": fits, "best": fits and _price(view) == min(_price(item) for item in fitting)}


def direct(case: Case, box, limits: Limits) -> dict:
    registry, budget = Registry(), RunBudget(limits)
    kit = Toolkit(box, registry, budget, case.brief)
    started = time.monotonic()
    answer = kit.search_flights(**case.search)
    ms = round((time.monotonic() - started) * 1000)
    options = answer.get("options") or []
    pick = registry.get(options[0]["id"], "flight").data["id"] if options else None
    return {"pick": pick, "model_calls": 0, "tool_calls": budget.tool_calls, "ms": ms,
            "options": _views(registry, int(case.brief.get("travelers") or 1))}


def specialist(case: Case, make_model, box, limits: Limits) -> dict:
    registry, budget = Registry(), RunBudget(limits)
    kit = Toolkit(box, registry, budget, case.brief)
    agents = Specialists(make_model([CountModelCalls(budget)]), kit, budget, limits, case.brief)
    started = time.monotonic()
    answer = agents.flights(case.task)
    ms = round((time.monotonic() - started) * 1000)
    chosen = registry.get(answer.get("flight_id"), "flight")
    record = agents.runs[0] if agents.runs else {}
    return {"pick": chosen.data["id"] if chosen else None, "model_calls": budget.model_calls,
            "tool_calls": budget.tool_calls, "ms": ms, "fallback": bool(record.get("fallback")),
            "reason": answer.get("reason"), "status": answer.get("status"), "stops": list(budget.stops)}


def _ideal_script(case: Case):
    """The scripted specialist: one search, then the best fitting option (an upper bound, not a model)."""
    views = [_flight_view(f"F{index + 1}", journey, 1) for index, journey in enumerate(case.fixture)]
    fitting = [view for view in views if case.fits(view, views)]
    pick = min(fitting, key=_price)["id"] if fitting else "F1"
    return scripted(call("search_flights", **case.search),
                    call("FlightPick", status="found", flight_id=pick, reason="Skriptierte Auswahl."))


def evaluate(*, live: bool, make_model=None, box_factory=None, limits: Limits | None = None, cases=CASES) -> dict:
    limits = limits or Limits.from_settings()
    rows = []
    for case in cases:
        box = box_factory() if live else FakeMcp(flights=case.fixture)
        plain = direct(case, box, limits)
        reference = plain.pop("options")
        agent = specialist(case, make_model if live else _ideal_script(case),
                           box_factory() if live else FakeMcp(flights=case.fixture), limits)
        rows.append({
            "case": case.name, "wish": case.wish,
            "direct": {**plain, **_score(case, plain["pick"], reference)},
            "specialist": {**agent, **_score(case, agent["pick"], reference)},
        })
    return {"mode": "live" if live else "scripted", "rows": rows, "totals": _totals(rows)}


def _totals(rows: list[dict]) -> dict:
    totals = {}
    for method in ("direct", "specialist"):
        items = [row[method] for row in rows]
        totals[method] = {
            "fits": sum(item["fits"] for item in items), "best": sum(item["best"] for item in items),
            "cases": len(items), "model_calls": sum(item["model_calls"] for item in items),
            "tool_calls": sum(item["tool_calls"] for item in items),
            "ms_median": sorted(item["ms"] for item in items)[len(items) // 2] if items else 0,
        }
    return totals


# -- routing: which tools the orchestrator uses ------------------------------------------------

ROUTING_TODAY = datetime.date(2027, 3, 1)
ALL_TOOLS = frozenset({"flight_specialist", "places_specialist", "find_location", "search_flights", "search_places",
                       "transit_connections", "taxi_estimate", "plan_door_to_door"})
SIGHT = {"id": "osm-N3", "kind": "sights", "name": "Arco da Rua Augusta", "category": "monument",
         "address": "Praça do Comércio, Lisboa", "coordinates": {"latitude": 38.7087, "longitude": -9.1365},
         "distance_m": 350, "sources": ["openstreetmap"]}


class RoutingMcp(FakeMcp):
    """FakeMcp that answers a search for sights with a sight, so the data fits every request."""

    def call(self, name, args):
        answer = super().call(name, args)
        if name == "search_places" and args.get("kind") == "sights":
            answer = {**answer, "places": [dict(SIGHT)], "total": 1}
        return answer


@dataclass(frozen=True)
class Route:
    name: str
    text: str
    #: The kind of reply: "proposal" or "questions".
    kind: str
    expected: frozenset
    forbidden: frozenset
    #: The model's messages for the scripted run: the ideal choice of tools.
    script: tuple = field(default=(), repr=False)


TRIP_BRIEF = {"task": "trip", "origin": "Berlin", "destination": "Lissabon", "departure_date": "2027-05-20",
              "return_date": "2027-05-24", "travelers": 2, "budget_eur": 1500, "accommodation": "wanted",
              "accommodation_wishes": "Hotel nahe Rua Augusta"}


def _flight_specialist():
    return (call("flight_specialist", task="Flug Berlin–Lissabon"),
            call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20"),
            call("FlightPick", status="found", flight_id="F1", reason="Günstig."))


ROUTES = (
    Route("reise_mit_hotel",
          "Wir fliegen vom 20. bis 24. Mai 2027 zu zweit von Berlin nach Lissabon, Budget 1500 €. "
          "Such uns bitte ein Hotel nahe der Rua Augusta.",
          "proposal", frozenset({"flight_specialist", "places_specialist", "plan_door_to_door"}),
          frozenset({"transit_connections", "taxi_estimate"}),
          (call("BriefUpdate", **TRIP_BRIEF), *_flight_specialist(),
           call("places_specialist", task="Hotel nahe Rua Augusta, Lissabon"),
           call("find_location", query="Rua Augusta, Lissabon"),
           call("search_places", kind="accommodation", near_id="L1", category="hotel"),
           call("PlacePick", status="found", place_ids=["P1"], reason="Nah."),
           call("plan_door_to_door", flight_id="F1", stay_id="P1"),
           call("PlanChoice", summary="Flug und Hotel.", flight_id="F1", stay_id="P1", trip_id="R1"))),
    Route("nur_flug",
          "Nur ein Hinflug von Berlin nach Lissabon am 20. Mai 2027, ich reise allein. "
          "Eine Unterkunft brauche ich nicht.",
          "proposal", frozenset({"flight_specialist"}),
          frozenset({"places_specialist", "search_places", "transit_connections", "taxi_estimate"}),
          (call("BriefUpdate", task="trip", origin="Berlin", destination="Lissabon", departure_date="2027-05-20",
                one_way=True, travelers=1, accommodation="not_needed"), *_flight_specialist(),
           call("plan_door_to_door", flight_id="F1"),
           call("PlanChoice", summary="Ein Hinflug.", flight_id="F1", trip_id="R1"))),
    Route("lokaler_weg",
          "Wie komme ich am 12. Juni 2027 von der Rua Augusta 10 in Lissabon zum Flughafen Lissabon? "
          "Ich muss um 12 Uhr dort sein.",
          "proposal", frozenset({"find_location", "transit_connections", "taxi_estimate"}),
          frozenset({"flight_specialist", "search_flights", "places_specialist", "search_places",
                     "plan_door_to_door"}),
          (call("BriefUpdate", task="local_way", local_from="Rua Augusta 10, Lissabon", local_to="Flughafen Lissabon",
                local_time="2027-06-12T12:00", local_time_is_arrival=True),
           call("find_location", query="Rua Augusta 10, Lissabon"),
           call("find_location", query="Flughafen Lissabon"),
           call("transit_connections", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
           call("taxi_estimate", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
           call("PlanChoice", summary="Metro oder Taxi.", way_ids=["T1", "X1"]))),
    Route("orte",
          "Welche Sehenswürdigkeiten gibt es in der Nähe der Rua Augusta in Lissabon?",
          "proposal", frozenset({"places_specialist"}),
          frozenset({"flight_specialist", "search_flights", "transit_connections", "taxi_estimate",
                     "plan_door_to_door"}),
          (call("BriefUpdate", task="places", places_kind="sights", places_near="Rua Augusta, Lissabon"),
           call("places_specialist", task="Sehenswürdigkeiten nahe Rua Augusta, Lissabon"),
           call("find_location", query="Rua Augusta, Lissabon"),
           call("search_places", kind="sights", near_id="L1"),
           call("PlacePick", status="found", place_ids=["P1"], reason="Nah."),
           call("PlanChoice", summary="Ein Bogen am Platz.", place_ids=["P1"]))),
    Route("fehlende_daten",
          "Ich will im Mai nach Lissabon.",
          "questions", frozenset(), ALL_TOOLS,
          (call("BriefUpdate", task="trip", destination="Lissabon"),)),
)


def used_tools(box: FakeMcp, outcome) -> list[str]:
    """The tools the model used: MCP calls and specialists, without the step the code did itself."""
    names = box.names()
    for step in (outcome.proposal or {}).get("completed_by_code") or []:
        if step in names:
            # The code's step is the last call of its tool.
            del names[len(names) - 1 - names[::-1].index(step)]
    agents = [record["agent"] for record in outcome.run.get("agents") or []]
    return sorted(set(names) | set(agents))


def route_one(case: Route, make_model, limits: Limits) -> dict:
    box = RoutingMcp(flights=(EARLY,), places=(HOTEL,))
    started = time.monotonic()
    row = {"case": case.name, "expected_kind": case.kind}
    try:
        outcome = run_turn(case.text, brief={}, history=[], make_model=make_model, box=box, limits=limits,
                           today=ROUTING_TODAY)
    except AgentUnavailable as error:
        return {**row, "passed": False, "kind": None, "used": sorted(set(box.names())),
                "missing": sorted(case.expected), "forbidden_used": [], "by_code": [], "error": str(error),
                "model_calls": 0, "tool_calls": len(box.calls), "ms": round((time.monotonic() - started) * 1000)}
    used = set(used_tools(box, outcome))
    missing, forbidden_used = sorted(case.expected - used), sorted(case.forbidden & used)
    return {
        **row, "kind": outcome.kind, "used": sorted(used), "missing": missing, "forbidden_used": forbidden_used,
        "by_code": (outcome.proposal or {}).get("completed_by_code") or [],
        "passed": outcome.kind == case.kind and not missing and not forbidden_used,
        "model_calls": outcome.run.get("model_calls", 0), "tool_calls": outcome.run.get("tool_calls", 0),
        "input_tokens": outcome.run.get("input_tokens", 0), "output_tokens": outcome.run.get("output_tokens", 0),
        "stops": outcome.run.get("stops", []), "ms": round((time.monotonic() - started) * 1000),
    }


def evaluate_routing(*, live: bool, make_model=None, limits: Limits | None = None, cases=ROUTES) -> dict:
    limits = limits or Limits.from_settings()
    rows = [route_one(case, make_model if live else scripted(*case.script), limits) for case in cases]
    return {"mode": "live" if live else "scripted", "rows": rows, "totals": {
        "passed": sum(row["passed"] for row in rows), "cases": len(rows),
        "model_calls": sum(row["model_calls"] for row in rows), "tool_calls": sum(row["tool_calls"] for row in rows),
        "ms_median": sorted(row["ms"] for row in rows)[len(rows) // 2] if rows else 0,
    }}
