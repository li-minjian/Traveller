"""Limits of one turn: time budget, timeouts, number of model and tool calls.

LangChain limits calls per agent (ModelCallLimitMiddleware,
ToolCallLimitMiddleware) but has no limit on wall-clock time. `RunBudget`
counts across the orchestrator and both specialists and holds the deadline:
`DeadlineMiddleware` ends an agent before its next model call once the time is
up, and the tools (agentic/toolkit.py) refuse further calls. A single model
call can still run up to its own timeout past the deadline; the hard ceiling of
a turn is AGENTIC_DEADLINE_SECONDS + AGENTIC_MODEL_TIMEOUT_SECONDS.

A model call the provider refuses for its rate limit (HTTP 429) or fails on
its own side (HTTP 5xx, such as Gemini's 504 DEADLINE_EXCEEDED) is repeated
twice at most (LangChain's ModelRetryMiddleware), and only while the wait and
a whole call still fit into the time budget, so the ceiling stays the same.

The model may ask for several tools at once; LangGraph then runs them in
threads. The counters here change under a lock.
"""

import logging
import threading
import time
from dataclasses import dataclass, field

from django.conf import settings
from langchain.agents.middleware import AgentMiddleware, ModelRetryMiddleware, hook_config
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage


@dataclass(frozen=True)
class Limits:
    deadline_seconds: float = 90.0
    model_timeout_seconds: float = 30.0
    tool_timeout_seconds: float = 20.0
    #: Model calls of the orchestrator; each specialist has its own, smaller limit.
    max_model_calls: int = 10
    #: Tool calls of the whole turn (MCP calls, the specialists' included).
    max_tool_calls: int = 16
    specialist_model_calls: int = 4
    specialist_tool_calls: int = 3
    #: First wait before repeating a model call after a rate limit (then doubled, at most RETRY_MAX_DELAY).
    retry_delay_seconds: float = 2.0

    @classmethod
    def from_settings(cls) -> "Limits":
        return cls(
            deadline_seconds=settings.AGENTIC_DEADLINE_SECONDS,
            model_timeout_seconds=settings.AGENTIC_MODEL_TIMEOUT_SECONDS,
            tool_timeout_seconds=settings.AGENTIC_TOOL_TIMEOUT_SECONDS,
            max_model_calls=settings.AGENTIC_MAX_MODEL_CALLS,
            max_tool_calls=settings.AGENTIC_MAX_TOOL_CALLS,
            specialist_model_calls=settings.AGENTIC_SPECIALIST_MAX_MODEL_CALLS,
            specialist_tool_calls=settings.AGENTIC_SPECIALIST_MAX_TOOL_CALLS,
        )

    def recursion_limit(self, model_calls: int) -> int:
        """LangGraph steps for an agent, only as a safety net: ModelCallLimitMiddleware is the limit.

        Each model call takes a step for every `before_model` hook (deadline, call limit), the model
        and the tools; the structured answer and the end take a few more.
        """
        return 5 * model_calls + 10


@dataclass
class RunBudget:
    limits: Limits
    clock: object = time.monotonic
    started: float = field(init=False)
    model_calls: int = 0
    tool_calls: int = 0
    specialist_calls: int = 0
    #: Model calls repeated after a rate limit (HTTP 429) or a server error; each also counts in model_calls.
    model_retries: int = 0
    #: Tokens of all model calls, as the provider reports them (usage_metadata).
    input_tokens: int = 0
    output_tokens: int = 0
    #: Called with a short German sentence whenever the turn starts a step (agentic/turns.py).
    on_progress: object = None
    #: What hit a limit: "deadline", "tool_calls", "model_calls:<agent>".
    stops: list[str] = field(default_factory=list)
    #: Every tool call: {"tool", "status", "ms"}.
    log: list[dict] = field(default_factory=list)
    # Parallel tool calls run in threads: the counters change under this lock.
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.started = self.clock()

    def take_tool_call(self) -> str | None:
        """Counts a tool call, or says why it may not run: "deadline" or "tool_calls"."""
        with self._lock:
            if self.expired():
                self.stop("deadline")
                return "deadline"
            if self.tool_calls >= self.limits.max_tool_calls:
                self.stop("tool_calls")
                return "tool_calls"
            self.tool_calls += 1
            return None

    def count(self, name: str, amount: int = 1) -> None:
        with self._lock:
            setattr(self, name, getattr(self, name) + amount)

    def report(self, step: str) -> None:
        """Tells the interface what the turn is doing now; a failing listener never stops the turn."""
        if self.on_progress is None:
            return
        try:
            self.on_progress(step)
        except Exception:  # noqa: BLE001 - progress is a courtesy
            logging.getLogger(__name__).warning("Progress listener failed", exc_info=True)

    def elapsed(self) -> float:
        return self.clock() - self.started

    def expired(self) -> bool:
        return self.elapsed() >= self.limits.deadline_seconds

    def stop(self, reason: str) -> None:
        if reason not in self.stops:
            self.stops.append(reason)

    def stats(self) -> dict:
        return {
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "specialist_calls": self.specialist_calls,
            "model_retries": self.model_retries,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "duration_ms": round(self.elapsed() * 1000),
            "stops": list(self.stops),
            "tools": list(self.log),
            "limits": {
                "deadline_seconds": self.limits.deadline_seconds,
                "max_model_calls": self.limits.max_model_calls,
                "max_tool_calls": self.limits.max_tool_calls,
            },
        }


class CountModelCalls(BaseCallbackHandler):
    """Counts every model call of the turn and its tokens: orchestrator, specialists and reading the message."""

    def __init__(self, budget: RunBudget):
        self.budget = budget

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.budget.count("model_calls")

    def on_llm_end(self, response, **kwargs):
        for generations in getattr(response, "generations", None) or []:
            for generation in generations:
                usage = getattr(getattr(generation, "message", None), "usage_metadata", None) or {}
                self.budget.count("input_tokens", int(usage.get("input_tokens") or 0))
                self.budget.count("output_tokens", int(usage.get("output_tokens") or 0))


class DeadlineMiddleware(AgentMiddleware):
    """Ends the agent before its next model call once the time budget of the turn is used up."""

    def __init__(self, budget: RunBudget):
        super().__init__()
        self.budget = budget

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        if not self.budget.expired():
            return None
        self.budget.stop("deadline")
        return {"jump_to": "end", "messages": [AIMessage("Das Zeitbudget dieser Anfrage ist aufgebraucht.")]}


def describe_error(error: Exception) -> str:
    """Type and start of an error's message for the log, with the API key masked."""
    text = " ".join(str(error).split())[:240]
    if settings.LLM_API_KEY:
        text = text.replace(settings.LLM_API_KEY, "***")
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


#: Waits between attempts: 2 s, then 4 s (Limits.retry_delay_seconds), never more than this.
RETRY_MAX_DELAY = 8.0
MODEL_RETRIES = 2
#: Errors where another attempt can succeed: the provider's rate limit (429) and its own failures (5xx).
#: LangChain classifies the provider's errors this way (langchain_core.exceptions). Not repeated: a
#: timeout of our client (it already took its full time) and a rejected request (it would be rejected again).
RETRYABLE = (ModelRateLimitError, ModelAPIError)


def room_for_a_retry(budget: RunBudget) -> bool:
    """A retry may start only if the wait and a whole model call still fit into the time budget.

    So the ceiling of the turn stays AGENTIC_DEADLINE_SECONDS + AGENTIC_MODEL_TIMEOUT_SECONDS.
    """
    left = budget.limits.deadline_seconds - budget.elapsed()
    return left > budget.limits.model_timeout_seconds + RETRY_MAX_DELAY


class _ModelRetry(ModelRetryMiddleware):
    """LangChain's retry that counts only the retries it makes.

    LangChain asks `retry_on` also after the last attempt, so the failures are
    counted per model call. One agent calls its model one call after the other,
    and every agent gets its own instance (see `model_retry`).
    """

    def __init__(self, budget: RunBudget):
        self._failures = 0

        def retry_on(error: Exception) -> bool:
            if not (isinstance(error, RETRYABLE) and room_for_a_retry(budget)):
                return False
            self._failures += 1
            if self._failures <= MODEL_RETRIES:
                budget.count("model_retries")
            return True

        super().__init__(max_retries=MODEL_RETRIES, retry_on=retry_on, on_failure="error",
                         initial_delay=budget.limits.retry_delay_seconds, max_delay=RETRY_MAX_DELAY,
                         jitter=budget.limits.retry_delay_seconds > 0)

    def wrap_model_call(self, request, handler):
        self._failures = 0
        return super().wrap_model_call(request, handler)


def model_retry(budget: RunBudget) -> ModelRetryMiddleware:
    """Retries a model call that failed with a RETRYABLE error, within the time budget."""
    return _ModelRetry(budget)
