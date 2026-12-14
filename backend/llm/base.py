"""Shared interface for every LLM call in the backend.

Providers implement `_generate`; retries, logging and the check of structured
output live here so that the real client and the fake behave the same.

A third kind of call lets the model use tools (`run_tools`): the model asks
for a tool, the caller runs it, the model sees the result, and so on until it
answers with text. Providers that can do this set `supports_tools` and
implement `_tool_start`, `_tool_step` and `_tool_results`.
"""

import json
import logging
import time
from dataclasses import dataclass
from itertools import count
from typing import Literal

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Base class; also raised directly for errors that retrying cannot fix."""


class LLMTimeout(LLMError):
    """The provider did not answer within the configured timeout."""


class LLMQuotaExceeded(LLMError):
    """The provider rejected the call because of quota or rate limits."""


class LLMUnavailable(LLMError):
    """The provider could not be reached or answered with a server error."""


class LLMInvalidResponse(LLMError):
    """The provider answered, but not with usable content."""


_RETRYABLE = (LLMTimeout, LLMUnavailable, LLMInvalidResponse)
# A rate limit is usually over after a moment: one more try after a short
# wait, on top of the attempts above. Not more, because every call counts
# against the quota that was just exceeded.
RATE_LIMIT_RETRIES = 1


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Tool:
    """A tool the model may call. `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict


@dataclass
class ToolCall:
    """One call of a tool by the model, with what came back."""

    name: str
    args: dict
    result: dict | None = None
    provider_id: str | None = None


@dataclass
class ToolRun:
    """The outcome of a conversation with tools: the final text and the calls on the way."""

    text: str
    calls: list


@dataclass(frozen=True)
class Generation:
    """Raw provider result. Token counts are None when the provider omits them."""

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None


class LLMClient:
    """Base class of all LLM clients. Use `chat` and `structured`."""

    model = "unknown"
    #: True if `run_tools` works with this client.
    supports_tools = False

    def __init__(
        self,
        *,
        max_attempts: int = 2,
        retry_delay_seconds: float = 0.5,
        rate_limit_wait_seconds: float = 2.0,
    ):
        self.max_attempts = max(1, max_attempts)
        self.retry_delay_seconds = retry_delay_seconds
        #: How long to wait before the one retry after a rate limit; 0 or less: no retry.
        self.rate_limit_wait_seconds = rate_limit_wait_seconds

    def chat(
        self, messages: list[Message], *, system: str | None = None, fallback: str | None = None
    ) -> str:
        """Return the model's text answer to the conversation.

        `fallback` is the answer the caller would give without an LLM. Real
        clients ignore it; the offline stand-in returns it unchanged.
        """
        return self._call(messages, system, schema=None, parse=_parse_text)

    def structured(
        self, messages: list[Message], *, schema: dict, system: str | None = None
    ) -> dict:
        """Return a JSON object that follows `schema` (a JSON Schema object).

        Only the shape is checked here: the answer is a JSON object and holds
        every key the schema requires. Callers validate the values themselves.
        """
        return self._call(
            messages, system, schema=schema, parse=lambda text: _parse_object(text, schema)
        )

    def run_tools(
        self,
        messages: list[Message],
        *,
        system: str | None,
        tools: list[Tool],
        execute,
        max_rounds: int = 4,
        max_calls: int = 0,
    ) -> ToolRun:
        """Let the model answer the conversation, calling tools on the way.

        `execute(name, args) -> dict` runs one tool call; what it returns is
        shown to the model. Positive `max_rounds` forces a final answer after
        that many tool rounds. Zero disables the round-count limit; zero
        `max_calls` disables the call-count limit. Hosted turns retain their
        independent request time budget.
        """
        if not self.supports_tools:
            raise LLMError("This LLM client cannot call tools.")
        state = self._tool_start(messages, system, tools)
        calls: list[ToolCall] = []
        for round_number in count():
            final = max_rounds > 0 and round_number >= max_rounds
            text, wanted = self._attempt("tools", lambda: self._tool_step(state, final=final))
            if not wanted or final:
                return ToolRun(_parse_text(text), calls)
            if max_calls and len(calls) + len(wanted) > max_calls:
                raise LLMError("The model requested more tools than the turn allows.")
            results = []
            for call in wanted:
                call.result = execute(call.name, call.args)
                calls.append(call)
                results.append(call.result)
            self._tool_results(state, wanted, results)

    def _tool_start(self, messages: list[Message], system: str | None, tools: list[Tool]):
        """The provider's own state of a conversation with tools."""
        raise NotImplementedError

    def _tool_step(self, state, *, final: bool) -> tuple[Generation, tuple[str, list[ToolCall]]]:
        """One answer of the model: (generation, (text, tool calls)). `final`: no more tools."""
        raise NotImplementedError

    def _tool_results(self, state, calls: list[ToolCall], results: list[dict]) -> None:
        """Add the results of the calls to the state."""
        raise NotImplementedError

    def _generate(
        self, messages: list[Message], system: str | None, schema: dict | None
    ) -> Generation:
        raise NotImplementedError

    def _call(self, messages, system, *, schema, parse):
        kind = "structured" if schema is not None else "chat"

        def produce():
            generation = self._generate(messages, system, schema)
            return generation, parse(generation.text)

        return self._attempt(kind, produce)

    def _attempt(self, kind, produce):
        """Run one model call with the retries; `produce() -> (generation, result)`."""
        attempt, failures, rate_limits = 0, 0, 0
        while True:
            attempt += 1
            started = time.monotonic()
            try:
                generation, result = produce()
            except LLMQuotaExceeded as error:
                self._log(kind, attempt, started, error=error)
                rate_limits += 1
                if rate_limits > RATE_LIMIT_RETRIES or self.rate_limit_wait_seconds <= 0:
                    raise
                time.sleep(self.rate_limit_wait_seconds)
            except LLMError as error:
                self._log(kind, attempt, started, error=error)
                failures += 1
                if not isinstance(error, _RETRYABLE) or failures >= self.max_attempts:
                    raise
                time.sleep(self.retry_delay_seconds)
            else:
                self._log(kind, attempt, started, generation=generation)
                return result

    def _log(self, kind, attempt, started, *, generation=None, error=None):
        # Never log prompts, answers or credentials: only metadata.
        duration_ms = round((time.monotonic() - started) * 1000)
        if error is not None:
            logger.warning(
                "LLM call failed: model=%s kind=%s attempt=%d duration_ms=%d error=%s",
                self.model, kind, attempt, duration_ms, type(error).__name__,
            )
        else:
            logger.info(
                "LLM call: model=%s kind=%s attempt=%d duration_ms=%d "
                "input_tokens=%s output_tokens=%s reasoning_tokens=%s",
                self.model, kind, attempt, duration_ms,
                generation.input_tokens, generation.output_tokens, generation.reasoning_tokens,
            )


def _parse_text(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise LLMInvalidResponse("The model returned no text.")
    return text.strip()


def _parse_object(text: str, schema: dict) -> dict:
    try:
        value = json.loads(_parse_text(text))
    except json.JSONDecodeError as error:
        raise LLMInvalidResponse("The model did not return valid JSON.") from error
    if not isinstance(value, dict):
        raise LLMInvalidResponse("The model did not return a JSON object.")
    missing = [key for key in schema.get("required", []) if key not in value]
    if missing:
        raise LLMInvalidResponse(f"The model's answer lacks required keys: {missing}.")
    return value
