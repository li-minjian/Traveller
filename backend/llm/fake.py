"""Fake LLM with scripted answers, for tests. Without LLM access the app uses llm/offline.py."""

import json

from llm.base import Generation, LLMClient, LLMError, Message, ToolCall


class FakeLLM(LLMClient):
    """Answers from a script instead of calling a provider.

    `responses` are consumed in order, one per provider call. A string is
    returned as text, a dict as JSON text, an exception is raised. Every call
    is recorded in `calls` so tests can check what the agent sent.
    """

    model = "fake"
    #: With `tools=True` the fake can call tools: a scripted response
    #: `{"tool_calls": [{"name", "args"}]}` asks for calls, a string is the final text.
    supports_tools = False

    def __init__(
        self, responses=(), *, max_attempts: int = 2, rate_limit_wait_seconds: float = 0, tools: bool = False,
    ):
        self.supports_tools = tools
        # No retry after a rate limit unless a test asks for it: tests must not wait.
        super().__init__(
            max_attempts=max_attempts, retry_delay_seconds=0,
            rate_limit_wait_seconds=rate_limit_wait_seconds,
        )
        self._responses = list(responses)
        self.calls: list[dict] = []
        self._fallback = None

    # -- tools ---------------------------------------------------------------

    def _tool_start(self, messages, system, tools):
        return {"messages": list(messages), "system": system, "tools": list(tools), "results": []}

    def _tool_step(self, state, *, final: bool):
        self.calls.append({
            "messages": list(state["messages"]), "system": state["system"], "schema": None, "fallback": None,
            "tools": [tool.name for tool in state["tools"]], "tool_results": list(state["results"]),
            "final": final,
        })
        if not self._responses:
            raise LLMError("FakeLLM has no scripted response left for this call.")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        generation = Generation(text="", input_tokens=0, output_tokens=0)
        if isinstance(response, dict) and "tool_calls" in response:
            calls = [ToolCall(name=call["name"], args=dict(call.get("args") or {})) for call in response["tool_calls"]]
            return generation, (response.get("text", ""), calls)
        return Generation(text=response, input_tokens=0, output_tokens=0), (response, [])

    def _tool_results(self, state, calls, results) -> None:
        state["results"].extend({"name": call.name, "result": result} for call, result in zip(calls, results))

    def chat(self, messages, *, system=None, fallback=None):
        # Recorded with the call, so tests can check what the agent would say on its own.
        self._fallback = fallback
        try:
            return super().chat(messages, system=system)
        finally:
            self._fallback = None

    def _generate(
        self, messages: list[Message], system: str | None, schema: dict | None
    ) -> Generation:
        self.calls.append({
            "messages": list(messages), "system": system, "schema": schema,
            "fallback": self._fallback,
        })
        if not self._responses:
            # Not retryable: a missing script entry is a mistake in the test setup.
            raise LLMError("FakeLLM has no scripted response left for this call.")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, dict):
            response = json.dumps(response)
        return Generation(text=response, input_tokens=0, output_tokens=0)
