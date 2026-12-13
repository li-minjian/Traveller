"""Any server that speaks the chat-completions format of OpenAI.

That format is what self-hosted model servers offer: Ollama, vLLM, the
llama.cpp server, LM Studio, LocalAI and others. Switching Traveller to such a
server is configuration only (see docs/DEVELOPMENT.md):

    LLM_PROVIDER=openai-compatible
    LLM_ENDPOINT=http://host.docker.internal:11434/v1/chat/completions   # Ollama
    LLM_MODEL=llama3.1
    LLM_API_KEY=            # only if the server wants one

Structured answers are asked for with `response_format`. Servers differ in
what they support, so LLM_JSON_MODE chooses:

    json_schema   the server enforces the schema (default)
    json_object   the server only promises JSON; the schema is put into the
                  system prompt and the answer is checked here as always

Uses only the standard library, so no extra dependency is needed.
"""

import json
import socket
import urllib.error
import urllib.request

from llm.base import (
    Generation,
    LLMClient,
    LLMError,
    LLMInvalidResponse,
    LLMQuotaExceeded,
    LLMTimeout,
    LLMUnavailable,
    Message,
)

JSON_MODES = ("json_schema", "json_object")


class OpenAICompatibleClient(LLMClient):
    def __init__(
        self,
        *,
        endpoint: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float,
        json_mode: str = "json_schema",
        max_attempts: int = 2,
        rate_limit_wait_seconds: float = 2.0,
        opener=None,
    ):
        super().__init__(max_attempts=max_attempts, rate_limit_wait_seconds=rate_limit_wait_seconds)
        self.model = model
        self._url = endpoint
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._json_mode = json_mode if json_mode in JSON_MODES else "json_schema"
        # `opener(request, timeout) -> response`; tests pass a fake.
        self._open = opener or urllib.request.urlopen

    def _generate(
        self, messages: list[Message], system: str | None, schema: dict | None
    ) -> Generation:
        if schema is not None and self._json_mode == "json_object":
            hint = (
                "Answer with one JSON object and nothing else. It must follow this JSON Schema:\n"
                + json.dumps(schema, ensure_ascii=False)
            )
            system = f"{system}\n\n{hint}" if system else hint
        body: dict = {
            "model": self.model,
            "messages": [
                *([{"role": "system", "content": system}] if system else []),
                *({"role": message.role, "content": message.content} for message in messages),
            ],
        }
        if schema is not None:
            # Reading data should give the same result every time.
            body["temperature"] = 0
            if self._json_mode == "json_schema":
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "schema": schema},
                }
            else:
                body["response_format"] = {"type": "json_object"}
        return _read_generation(self._post(body))

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(
            self._url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with self._open(request, timeout=self._timeout) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            # The error body is not passed on: it may echo parts of the request.
            if error.code == 429:
                raise LLMQuotaExceeded("The LLM server reported a rate limit.") from None
            if error.code in (408, 504):
                raise LLMTimeout("The LLM server timed out.") from None
            if error.code >= 500:
                raise LLMUnavailable(f"The LLM server answered with {error.code}.") from None
            raise LLMError(
                f"The LLM server rejected the request with {error.code}. "
                "Check LLM_ENDPOINT, LLM_MODEL, LLM_API_KEY and LLM_JSON_MODE."
            ) from None
        except (TimeoutError, socket.timeout):
            raise LLMTimeout("The LLM server did not answer in time.") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                raise LLMTimeout("The LLM server did not answer in time.") from None
            raise LLMUnavailable("The LLM server could not be reached.") from None
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            raise LLMInvalidResponse("The LLM server did not answer with JSON.") from None


def _read_generation(payload: dict) -> Generation:
    try:
        text = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise LLMInvalidResponse("The LLM server returned no message.") from None
    if not isinstance(text, str):
        raise LLMInvalidResponse("The LLM server returned no text.")
    usage = payload.get("usage") or {}
    return Generation(
        # Some models wrap JSON in a Markdown fence although asked not to.
        text=_unfenced(text),
        input_tokens=usage.get("prompt_tokens"),
        output_tokens=usage.get("completion_tokens"),
    )


def _unfenced(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        inner = stripped[3:-3]
        # "```json\n{…}\n```": drop the language name on the first line.
        first, _, rest = inner.partition("\n")
        return rest.strip() if rest and not first.strip().startswith(("{", "[")) else inner.strip()
    return text
