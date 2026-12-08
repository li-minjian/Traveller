"""One turn of the agentic mode.

    message ──read──▶ brief ──missing?──▶ questions (all at once)
                              └─complete─▶ orchestrator ──▶ proposal

The orchestrator is a LangChain agent (`create_agent`) with the specialists
for flights and places (agentic/specialists.py) and the tools geocoding,
public transport, taxi estimate and route calculation (agentic/toolkit.py).
It decides which of them the request needs and ends with `PlanChoice`, the
ids of what it chose. The proposal is then built by code (agentic/proposal.py).

Continuing after questions needs no LangGraph checkpointer: the brief is
stored with the conversation, and the orchestrator only starts once it is
complete. A turn never stops half-way through the tools to wait for the user.
"""

import datetime
import logging
import time
from dataclasses import dataclass, field

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers.openai_tools import PydanticToolsParser
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from agentic import brief as briefs
from agentic import proposal as proposals
from agentic.limits import (
    MODEL_RETRIES, RETRYABLE, CountModelCalls, DeadlineMiddleware, Limits, RunBudget, describe_error, model_retry,
    room_for_a_retry,
)
from agentic.registry import Registry
from agentic.specialists import Specialists
from agentic.toolkit import Toolkit

logger = logging.getLogger(__name__)

HISTORY_LENGTH = 6
WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
UNANSWERED = "Das Sprachmodell hat nicht geantwortet. Bitte versuch es gleich noch einmal."


class AgentUnavailable(Exception):
    """The model cannot be used: not configured, or it did not answer."""


class PlanChoice(BaseModel):
    """The orchestrator's choice: ids of tool results, and a short summary."""

    summary: str = Field(description=(
        "2 to 4 sentences in German for the traveller: what the proposal contains and why it fits. "
        "In words only, without any digit: prices, times, dates and durations are shown next to it."))
    flight_id: str | None = Field(None, description="F… of the chosen flight option")
    stay_id: str | None = Field(None, description="P… of the chosen place to stay")
    trip_id: str | None = Field(None, description="R… from plan_door_to_door")
    way_ids: list[str] = Field(default_factory=list, description="T…/X… of the local ways to show")
    place_ids: list[str] = Field(default_factory=list, description="P… of the places to show")
    open_points: list[str] = Field(default_factory=list, description="what is missing or uncertain, short, in German")


READ_PROMPT = """Du liest Nachrichten an den Reiseplaner Traveller und trägst ein, was sie über die Anfrage sagen.
Heute ist {weekday}, der {today}. Rechne relative Angaben („nächsten Freitag“, „vom 20. bis 24. Mai“) in Daten um; ohne Jahr das nächste passende.
Trage nur ein, was die neue Nachricht sagt oder eindeutig bestätigt. Was sie nicht sagt, bleibt leer (null). Erfinde nichts."""

ORCHESTRATOR_PROMPT = """Du bist der Orchestrator des Reiseplaners Traveller. Heute ist {today}.
Erstelle einen Reisevorschlag für die Anfrage. Nutze nur die Werkzeuge, die sie braucht:
- flight_specialist: Flüge suchen und eine passende Option wählen (Spezialagent).
- places_specialist: Unterkunft, Restaurants oder Sehenswürdigkeiten finden (Spezialagent).
- find_location: Koordinaten einer Adresse oder eines Orts; liefert ids (L…).
- transit_connections, taxi_estimate: Wege vor Ort zwischen zwei ids.
- plan_door_to_door: der Routenrechner – Flugoption mit den Wegen zu und von den Flughäfen, Kosten und Budgetprüfung.

Vorgehen nach Art der Anfrage (task):
- trip: flight_specialist. Eine Unterkunft nur suchen, wenn accommodation = wanted ist oder Wünsche dazu genannt sind
  (places_specialist, in der Gegend des Wunsches, sonst im Zentrum des Ziels); bei accommodation = have die stay_address mit find_location.
  Die home_address mit find_location, wenn sie genannt ist. Dann plan_door_to_door mit flight_id, home_id und stay_id.
  plan_door_to_door rechnet alle Wege selbst (Fahrplan, sonst Taxi-Schätzung). Bei einer Reise kein transit_connections
  und kein taxi_estimate. Einen anderen Weg (z. B. Taxi statt Nahverkehr) nur über plan_door_to_door mit den *_mode-Feldern,
  und nur wenn die Anfrage es verlangt.
- local_way: find_location für Start und Ziel, dann transit_connections und taxi_estimate.
- places: places_specialist.

Regeln:
- Preise, Zeiten und Verfügbarkeit nur aus Werkzeugergebnissen. Nichts erfinden.
- Was nicht gefunden wurde oder nicht erreichbar war, nicht wiederholt versuchen; es kommt in open_points.
- Buchen, reservieren und bezahlen gehören nicht dazu.
- Ende: PlanChoice mit den ids deiner Auswahl und einer kurzen Zusammenfassung auf Deutsch.
  Die Zusammenfassung beschreibt nur, was in der gewählten Auswahl (trip_id, way_ids, place_ids) steht,
  in Worten und ohne Ziffern: Preise, Zeiten, Daten und Dauern zeigt der Vorschlag selbst.
  Ob das Budget eingehalten wird, sagt die Budgetprüfung von plan_door_to_door; fehlen Preise, ist es noch nicht sicher."""


@dataclass
class TurnOutcome:
    kind: str
    brief: dict
    text: str
    questions: list[dict] | None = None
    proposal: dict | None = None
    run: dict = field(default_factory=dict)


def run_turn(text: str, *, brief: dict, history: list[dict], make_model, box, limits: Limits,
             today: datetime.date, progress=None) -> TurnOutcome:
    """One turn: the brief, then questions or a proposal. Raises AgentUnavailable if the model fails.

    `progress` is called with a short German line whenever a step starts (agentic/turns.py).
    """
    budget = RunBudget(limits, on_progress=progress)
    model = make_model([CountModelCalls(budget)])

    budget.report("Nachricht lesen")
    update = read_message(model, brief, history, text, today, budget)
    brief = briefs.merge(brief, update)
    brief, missing, notes = briefs.check(brief, today)
    if missing:
        return TurnOutcome("questions", brief, briefs.questions_text(missing, notes), questions=missing,
                           run={**budget.stats(), "agents": []})

    budget.report("Orchestrator plant die Anfrage")
    registry = Registry()
    toolkit = Toolkit(box, registry, budget, brief)
    specialists = Specialists(model, toolkit, budget, limits, brief)
    agent = create_agent(
        model,
        [*specialists.tools(), *toolkit.tools("find_location", "transit_connections", "taxi_estimate",
                                              "plan_door_to_door")],
        system_prompt=ORCHESTRATOR_PROMPT.format(today=today.isoformat()),
        middleware=[
            DeadlineMiddleware(budget),
            ModelCallLimitMiddleware(run_limit=limits.max_model_calls, exit_behavior="end"),
            ToolCallLimitMiddleware(run_limit=limits.max_tool_calls, exit_behavior="continue"),
            model_retry(budget),
        ],
        response_format=ToolStrategy(PlanChoice),
        name="orchestrator",
    )
    choice, interrupted = None, None
    try:
        result = agent.invoke(
            {"messages": [HumanMessage(f"Anfrage:\n{briefs.described(brief)}")]},
            config={"recursion_limit": limits.recursion_limit(limits.max_model_calls)},
        )
        choice = result.get("structured_response")
    except GraphRecursionError:
        budget.stop("recursion:orchestrator")
    except ModelRateLimitError:
        logger.warning("Orchestrator stopped by the model's rate limit")
        budget.stop("rate_limit:orchestrator")
        interrupted = "Planung unterbrochen: Das Sprachmodell nimmt gerade keine weiteren Anfragen an (Rate-Limit)."
    except Exception as error:  # noqa: BLE001 - what was found so far is still shown
        logger.warning("Orchestrator failed: %s", describe_error(error))
        budget.stop("error:orchestrator")
        interrupted = "Planung unterbrochen: Das Sprachmodell hat nicht mehr geantwortet."
    if choice is None and interrupted is None:
        interrupted = "Planung nicht abgeschlossen: " + (
            "Zeitbudget aufgebraucht." if "deadline" in budget.stops else "Limit der Modell- oder Toolaufrufe erreicht.")

    completed = _complete_trip(brief, registry, toolkit, choice)
    budget.report("Vorschlag aus den geprüften Ergebnissen zusammenstellen")
    proposal = proposals.assemble(brief, registry, choice, completed_by_code=completed, interrupted=interrupted)
    run = {**budget.stats(), "agents": specialists.runs}
    proposal["run"] = {key: run[key] for key in ("model_calls", "tool_calls", "specialist_calls", "duration_ms",
                                                 "input_tokens", "output_tokens", "stops")}
    return TurnOutcome("proposal", brief, proposals.as_text(proposal), proposal=proposal, run=run)


def read_message(model, brief: dict, history: list[dict], text: str, today: datetime.date,
                 budget: RunBudget) -> briefs.BriefUpdate:
    """What the message says, as a BriefUpdate (one model call with the schema as its only tool).

    Not an agent, so no middleware: a rate limit (429) or a failure on the
    provider's side (5xx) is retried here, like `model_retry` does for the agents.
    """
    messages = [SystemMessage(READ_PROMPT.format(weekday=WEEKDAYS[today.weekday()], today=today.isoformat()))]
    for item in history[-HISTORY_LENGTH:]:
        messages.append(HumanMessage(item["content"]) if item["role"] == "user" else AIMessage(item["content"]))
    known = briefs.described(brief) or "(noch nichts)"
    messages.append(HumanMessage(f"Bisher bekannt:\n{known}\n\nNeue Nachricht:\n{text}"))
    reader = model.bind_tools([briefs.BriefUpdate], tool_choice="any") | PydanticToolsParser(
        tools=[briefs.BriefUpdate], first_tool_only=True)
    for attempt in range(MODEL_RETRIES + 1):
        try:
            return reader.invoke(messages) or briefs.BriefUpdate()
        except RETRYABLE as error:
            if attempt == MODEL_RETRIES or not room_for_a_retry(budget):
                logger.warning("Reading the message failed: %s", describe_error(error))
                if isinstance(error, ModelRateLimitError):
                    raise AgentUnavailable("Das Sprachmodell nimmt gerade keine weiteren Anfragen an (Rate-Limit). "
                                           "Bitte versuch es in einer Minute noch einmal.") from None
                raise AgentUnavailable(UNANSWERED) from None
            budget.count("model_retries")
            time.sleep(budget.limits.retry_delay_seconds * 2 ** attempt)
        except Exception as error:  # noqa: BLE001 - any failure of the provider
            logger.warning("Reading the message failed: %s", describe_error(error))
            raise AgentUnavailable(UNANSWERED) from None


def _complete_trip(brief: dict, registry: Registry, toolkit: Toolkit, choice) -> list[str]:
    """If a flight was chosen but never planned from door to door, the code does that step itself."""
    if brief.get("task") != "trip" or registry.of_kind("trip") or toolkit.budget.expired():
        return []
    flight = registry.get(getattr(choice, "flight_id", None), "flight")
    if flight is None:
        flights = registry.of_kind("flight")
        flight = flights[0] if flights else None
    if flight is None:
        return []
    home = next((entry.id for entry in registry.of_kind("location")
                 if brief.get("home_address") and entry.data.get("query") == brief["home_address"]), None)
    stay = getattr(choice, "stay_id", None)
    if registry.point(stay) is None:
        places = [entry.id for entry in registry.of_kind("place") if entry.data.get("kind") == "accommodation"]
        stay = places[0] if places else None
    answer = toolkit.plan_door_to_door(flight.id, home_id=home, stay_id=stay)
    return ["plan_door_to_door"] if answer.get("status") in ("complete", "incomplete") else []
