"""Gemini REST client using an API key locally or ADC on the standard endpoint."""

import json
import socket
import urllib.error
import urllib.request
from functools import lru_cache

from config.request_budget import remaining_timeout
from llm.base import (
    Generation,
    LLMClient,
    LLMError,
    LLMInvalidResponse,
    LLMQuotaExceeded,
    LLMTimeout,
    LLMUnavailable,
    Message,
    Tool,
    ToolCall,
)

_ROLES = {"user": "user", "assistant": "model"}


@lru_cache(maxsize=1)
def _adc_credentials():
    from google.auth import default
    from google.auth.transport.urllib3 import Request
    from urllib3 import PoolManager

    transport = Request(PoolManager())

    def request(*args, timeout=5, **kwargs):
        return transport(*args, timeout=remaining_timeout(min(timeout or 5, 5)), **kwargs)

    credentials, _ = default(scopes=("https://www.googleapis.com/auth/cloud-platform",), request=request)
    return credentials, request


class GeminiClient(LLMClient):
    supports_tools = True

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        endpoint: str,
        timeout_seconds: float,
        max_attempts: int = 2,
        rate_limit_wait_seconds: float = 2.0,
        max_output_tokens: int = 0,
    ):
        super().__init__(max_attempts=max_attempts, rate_limit_wait_seconds=rate_limit_wait_seconds)
        self.model = model
        self._api_key = api_key
        # `endpoint` is a URL with the placeholder {model}.
        self._url = endpoint.replace("{model}", model)
        self._timeout = timeout_seconds
        self._max_output_tokens = max_output_tokens

    def _generate(
        self, messages: list[Message], system: str | None, schema: dict | None
    ) -> Generation:
        body: dict = {
            "contents": [
                {"role": _ROLES[message.role], "parts": [{"text": message.content}]}
                for message in messages
            ]
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if schema is not None:
            body["generationConfig"] = {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                # Reading data should give the same result every time.
                "temperature": 0,
            }
        return _read_generation(self._post(body))

    # -- tools (function calling) -------------------------------------------

    def _tool_start(self, messages: list[Message], system: str | None, tools: list[Tool]):
        return {
            "contents": [
                {"role": _ROLES[message.role], "parts": [{"text": message.content}]}
                for message in messages
            ],
            "system": system,
            "tools": [{
                "functionDeclarations": [
                    {"name": tool.name, "description": tool.description,
                     "parametersJsonSchema": tool.parameters}
                    for tool in tools
                ],
            }],
        }

    def _tool_step(self, state, *, final: bool):
        body: dict = {"contents": state["contents"], "tools": state["tools"]}
        if state["system"]:
            body["systemInstruction"] = {"parts": [{"text": state["system"]}]}
        if final:
            # Enough rounds: the model must answer with text now.
            body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
        payload = self._post(body)
        try:
            content = payload["candidates"][0]["content"]
            parts = content.get("parts") or []
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMInvalidResponse("The LLM provider returned no candidate.") from None
        calls = [
            ToolCall(
                name=str(part["functionCall"].get("name")),
                args=dict(part["functionCall"].get("args") or {}),
                provider_id=part["functionCall"].get("id"),
            )
            for part in parts if isinstance(part, dict) and isinstance(part.get("functionCall"), dict)
        ]
        # Thoughts of the model are not part of the answer.
        text = "".join(
            part.get("text", "") for part in parts if isinstance(part, dict) and not part.get("thought")
        )
        if not calls and not text.strip():
            raise LLMInvalidResponse("The LLM provider returned neither text nor a tool call.")
        # The model's turn goes back unchanged: it may carry signatures the
        # provider wants to see again together with the results of the calls.
        state["contents"].append(content)
        usage = payload.get("usageMetadata") or {}
        generation = Generation(
            text=text, input_tokens=usage.get("promptTokenCount"), output_tokens=usage.get("candidatesTokenCount"),
            reasoning_tokens=usage.get("thoughtsTokenCount"),
        )
        return generation, (text, calls)

    def _tool_results(self, state, calls, results) -> None:
        state["contents"].append({
            "role": "user",
            "parts": [
                    {"functionResponse": {
                        "name": call.name, "response": result, **({"id": call.provider_id} if call.provider_id else {}),
                    }}
                for call, result in zip(calls, results)
            ],
        })

    def _post(self, body: dict) -> dict:
        if self._max_output_tokens:
            body.setdefault("generationConfig", {})["maxOutputTokens"] = self._max_output_tokens
        if self.model == "gemini-3.8-flash":
            body.setdefault("generationConfig", {})["thinkingConfig"] = {"thinkingLevel": "LOW"}
        auth_headers = {}
        if self._api_key:
            auth_headers["x-goog-api-key"] = self._api_key
        else:
            from google.auth.exceptions import GoogleAuthError

            try:
                credentials, auth_request = _adc_credentials()
                credentials.before_request(auth_request, "POST", self._url, auth_headers)
            except TimeoutError:
                raise LLMTimeout("The model request deadline expired during ADC.") from None
            except GoogleAuthError:
                raise LLMUnavailable("Gemini could not obtain Application Default Credentials.") from None
        request = urllib.request.Request(
            self._url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        for name, value in auth_headers.items():
            request.add_unredirected_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=remaining_timeout(self._timeout)) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            # The error body is not passed on: it may echo parts of the request.
            if error.code == 429:
                raise LLMQuotaExceeded("The LLM provider reported exhausted quota.") from None
            if error.code in (408, 504):
                raise LLMTimeout("The LLM provider timed out.") from None
            if error.code >= 500:
                raise LLMUnavailable(f"The LLM provider answered with {error.code}.") from None
            raise LLMError(
                f"The LLM provider rejected the request with {error.code}. "
                "Check Gemini credentials, project permissions, and LLM_MODEL."
            ) from None
        except (TimeoutError, socket.timeout):
            raise LLMTimeout("The LLM provider did not answer in time.") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                raise LLMTimeout("The LLM provider did not answer in time.") from None
            raise LLMUnavailable("The LLM provider could not be reached.") from None
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            raise LLMInvalidResponse("The LLM provider did not answer with JSON.") from None


def _read_generation(payload: dict) -> Generation:
    try:
        parts = payload["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    except (KeyError, IndexError, TypeError, AttributeError):
        # Also the case when the prompt or the answer was blocked.
        raise LLMInvalidResponse("The LLM provider returned no candidate text.") from None
    usage = payload.get("usageMetadata") or {}
    return Generation(
        text=text,
        input_tokens=usage.get("promptTokenCount"),
        output_tokens=usage.get("candidatesTokenCount"),
        reasoning_tokens=usage.get("thoughtsTokenCount"),
    )
