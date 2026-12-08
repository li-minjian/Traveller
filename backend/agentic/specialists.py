"""Two small specialist agents: flights and places.

Each one is a LangChain agent of its own (`create_agent`) with a narrow goal,
its own tools, its own limit on model and tool calls and a structured result
(`FlightPick`, `PlacePick`). The orchestrator calls them like tools
("subagents as tools"). Their choice is checked against the registry: an id
that the specialist's own search did not return is not taken; without a valid
choice the best-ranked result of the search is used, and the reply says so.
"""

import logging
import time
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from agentic import brief as briefs
from agentic.limits import CountModelCalls, DeadlineMiddleware, Limits, RunBudget, describe_error, model_retry
from agentic.toolkit import Toolkit, _flight_view

logger = logging.getLogger(__name__)


class SpecialistTask(BaseModel):
    task: str = Field(description="What to find, in one or two sentences: where, when, wishes.")


class FlightPick(BaseModel):
    """The result of the flight specialist."""

    status: Literal["found", "no_results", "unavailable"]
    flight_id: str | None = Field(None, description="id (F…) of the chosen option")
    alternative_ids: list[str] = Field(default_factory=list, description="up to two other good options (F…)")
    reason: str = Field(description="one sentence in German: why this option fits the wishes")


class PlacePick(BaseModel):
    """The result of the places specialist."""

    status: Literal["found", "no_results", "unavailable"]
    place_ids: list[str] = Field(default_factory=list, description="ids (P…) of the chosen places, best first")
    reason: str = Field(description="one sentence in German: why these places fit the wishes")


FLIGHT_PROMPT = """Du bist der Flug-Spezialist von Traveller. Dein einziges Ziel: eine passende Flugoption finden.
- Suche mit search_flights. Eine zweite Suche nur, wenn die erste nichts fand und andere Tage in Frage kommen.
- Die Optionen kommen nach Preis und Dauer sortiert. Wähle nach den Wünschen (z. B. direkt, Abflugzeit) und dem Budget; ohne Wünsche die erste.
- Nenne nur Zahlen aus den Ergebnissen. Buchen gehört nicht zu deiner Aufgabe.
- Antworte zum Schluss mit FlightPick: found, no_results (nichts gefunden) oder unavailable (Dienst nicht erreichbar)."""

PLACES_PROMPT = """Du bist der Orts-Spezialist von Traveller. Dein einziges Ziel: passende Orte finden.
- Hat die Aufgabe keine id (L…/P…) für die Gegend, ermittle sie mit find_location. Dann search_places.
- Unterkunft: wähle genau eine. Restaurants oder Sehenswürdigkeiten: bis zu drei.
- Die Daten haben keine Preise, keine freien Zimmer und keine Bewertungen. Behaupte nichts davon.
- Antworte zum Schluss mit PlacePick: found, no_results oder unavailable."""


SPECIALIST_STEPS = {
    "flight_specialist": "Flug-Spezialist beauftragt",
    "places_specialist": "Orts-Spezialist beauftragt",
}


class Specialists:
    def __init__(self, model, toolkit: Toolkit, budget: RunBudget, limits: Limits, brief: dict):
        self.model = model
        self.toolkit = toolkit
        self.budget = budget
        self.limits = limits
        self.brief = brief
        #: One record per specialist run, for the reply's run info and the evaluation.
        self.runs: list[dict] = []

    def tools(self) -> list[StructuredTool]:
        return [
            StructuredTool.from_function(
                func=self.flights, name="flight_specialist", args_schema=SpecialistTask,
                description="Specialist agent: searches flights (one-way or return) and picks the option that fits "
                            "the wishes. Returns the chosen flight id (F…).",
            ),
            StructuredTool.from_function(
                func=self.places, name="places_specialist", args_schema=SpecialistTask,
                description="Specialist agent: finds accommodation, restaurants or sights around a place and picks "
                            "the best fitting. Returns place ids (P…).",
            ),
        ]

    # -- the two specialists -------------------------------------------------------------

    def flights(self, task: str) -> dict:
        known = {name: self.brief.get(name) for name in (
            "origin", "destination", "departure_date", "departure_latest", "return_date", "one_way", "travelers",
            "budget_eur", "budget_per_person", "flight_wishes", "max_stops")}
        kit = self.toolkit.fork()
        pick, record = self._run("flight_specialist", FLIGHT_PROMPT, kit, ["search_flights"], FlightPick, task, known)
        ids = [entry_id for entry_id in kit.added if entry_id.startswith("F")]
        found = [self.toolkit.registry.get(entry_id) for entry_id in ids]
        chosen = pick.flight_id.upper() if pick and pick.flight_id else None
        note = None
        if chosen not in ids:
            if found:
                note = "Der Flug-Spezialist hat keine gültige Auswahl getroffen; die bestgereihte Option wird verwendet."
                chosen = ids[0]
            else:
                chosen = None
        record.update({"pick": chosen, "fallback": note is not None, "options": len(ids)})
        if chosen is None:
            return {"status": self._empty_status("search_flights"), "flight_id": None,
                    "message": "Keine Flugoption gefunden." if self._empty_status("search_flights") == "no_results"
                    else "Die Flugsuche war nicht erreichbar."}
        alternatives = [item.upper() for item in (pick.alternative_ids if pick else []) if item.upper() in ids
                        and item.upper() != chosen][:2]
        travelers = int(self.brief.get("travelers") or 1)
        return {
            "status": "found", "flight_id": chosen, "alternative_ids": alternatives,
            "reason": pick.reason if pick and not note else note,
            "chosen": _flight_view(chosen, self.toolkit.registry.get(chosen).data, travelers),
        }

    def places(self, task: str) -> dict:
        known = {name: self.brief.get(name) for name in (
            "destination", "accommodation_wishes", "places_kind", "places_near", "places_wishes", "local_city")}
        kit = self.toolkit.fork()
        pick, record = self._run("places_specialist", PLACES_PROMPT, kit, ["find_location", "search_places"],
                                 PlacePick, task, known)
        ids = [entry_id for entry_id in kit.added if entry_id.startswith("P")]
        found = [self.toolkit.registry.get(entry_id) for entry_id in ids]
        chosen = [item.upper() for item in (pick.place_ids if pick else []) if item.upper() in ids]
        note = None
        if not chosen and found:
            note = "Der Orts-Spezialist hat keine gültige Auswahl getroffen; die nächstgelegenen Treffer werden verwendet."
            chosen = ids[:1] if found[0].data.get("kind") == "accommodation" else ids[:3]
        record.update({"pick": chosen, "fallback": note is not None, "options": len(ids)})
        if not chosen:
            status = self._empty_status("search_places")
            return {"status": status, "place_ids": [],
                    "message": "Keine passenden Orte gefunden." if status == "no_results"
                    else "Die Ortssuche war nicht erreichbar."}
        registry = self.toolkit.registry
        return {
            "status": "found", "place_ids": chosen, "reason": pick.reason if pick and not note else note,
            "places": [{"id": item, "name": registry.get(item).data.get("name"),
                        "address": registry.get(item).data.get("address")} for item in chosen],
        }

    # -- running one ---------------------------------------------------------------------

    def _run(self, name: str, prompt: str, kit: Toolkit, tool_names: list[str], schema, task: str, known: dict):
        """Runs one specialist; returns its structured answer (or None) and its own run record.

        The model may start both specialists at once (LangGraph runs them in
        threads), so the record counts this run's own calls, not the turn's.
        """
        self.budget.count("specialist_calls")
        self.budget.report(SPECIALIST_STEPS.get(name, name))
        own = RunBudget(self.limits)
        record = {"agent": name, "task": task}
        self.runs.append(record)
        started = time.monotonic()
        agent = create_agent(
            self.model,
            kit.tools(*tool_names),
            system_prompt=prompt,
            middleware=[
                DeadlineMiddleware(self.budget),
                ModelCallLimitMiddleware(run_limit=self.limits.specialist_model_calls, exit_behavior="end"),
                ToolCallLimitMiddleware(run_limit=self.limits.specialist_tool_calls, exit_behavior="continue"),
                model_retry(self.budget),
            ],
            response_format=ToolStrategy(schema),
            name=name,
        )
        text = f"Aufgabe: {task}\n\nAus der Anfrage bekannt:\n{briefs.described(known) or '(nichts weiter)'}"
        pick = None
        try:
            result = agent.invoke(
                {"messages": [HumanMessage(text)]},
                config={"recursion_limit": self.limits.recursion_limit(self.limits.specialist_model_calls),
                        "callbacks": [CountModelCalls(own)]},
            )
            pick = result.get("structured_response")
        except GraphRecursionError:
            self.budget.stop(f"recursion:{name}")
        except ModelRateLimitError:
            logger.warning("Specialist %s stopped by the model's rate limit", name)
            self.budget.stop(f"rate_limit:{name}")
        except Exception as error:  # noqa: BLE001 - a failed specialist must not end the turn
            logger.warning("Specialist %s failed: %s", name, describe_error(error))
            self.budget.stop(f"error:{name}")
        if pick is None:
            self.budget.stop(f"no_result:{name}")
        record.update({
            "model_calls": own.model_calls,
            "tool_calls": kit.calls,
            "ms": round((time.monotonic() - started) * 1000),
        })
        return pick, record

    def _empty_status(self, tool: str) -> str:
        if any(failure["tool"] == tool for failure in self.toolkit.registry.failures):
            return "unavailable"
        return "no_results"
