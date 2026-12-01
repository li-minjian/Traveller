"""Tests for the client of self-hosted and other OpenAI-compatible servers.

No network: the HTTP call is a function that records the request and returns
a prepared answer. The shapes are those of the chat-completions format.
"""

import io
import json
import urllib.error

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from llm import (
    LLMError,
    LLMInvalidResponse,
    LLMQuotaExceeded,
    LLMTimeout,
    LLMUnavailable,
    Message,
    get_llm_client,
)
from llm.openai_compatible import OpenAICompatibleClient

ENDPOINT = "http://llm.test:11434/v1/chat/completions"
SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
HELLO = [Message("user", "Hallo"), Message("assistant", "Hi"), Message("user", "Nach Lissabon")]


def answer(text, **usage):
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": usage or {"prompt_tokens": 12, "completion_tokens": 5}}


class Server:
    """Records the requests and answers with the prepared values, one per call."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append({
            "url": request.full_url, "headers": dict(request.header_items()),
            "body": json.loads(request.data), "timeout": timeout,
        })
        value = self.answers.pop(0)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(value if isinstance(value, bytes) else json.dumps(value).encode("utf-8"))


def error(code):
    return urllib.error.HTTPError(ENDPOINT, code, "error", {}, io.BytesIO(b'{"error": "secret prompt echoed"}'))


def client(server, **options):
    options.setdefault("timeout_seconds", 7)
    options.setdefault("rate_limit_wait_seconds", 0)
    return OpenAICompatibleClient(endpoint=ENDPOINT, model="llama3.1", opener=server, **options)


class RequestTests(SimpleTestCase):
    def test_chat_sends_the_conversation_with_the_system_prompt_first(self):
        server = Server(answer("  Gern!  "))
        with self.assertLogs("llm.base", level="INFO") as logs:
            text = client(server).chat(HELLO, system="Du bist ein Reiseassistent.")
        self.assertEqual(text, "Gern!")
        [request] = server.requests
        self.assertEqual((request["url"], request["timeout"]), (ENDPOINT, 7))
        self.assertEqual(request["body"], {
            "model": "llama3.1",
            "messages": [
                {"role": "system", "content": "Du bist ein Reiseassistent."},
                {"role": "user", "content": "Hallo"},
                {"role": "assistant", "content": "Hi"},
                {"role": "user", "content": "Nach Lissabon"},
            ],
        })
        # Plain chat asks for no format and sets no temperature.
        self.assertNotIn("response_format", request["body"])
        self.assertIn("model=llama3.1 kind=chat attempt=1", logs.output[0])
        self.assertIn("input_tokens=12 output_tokens=5", logs.output[0])

    def test_without_a_key_no_authorization_is_sent(self):
        server = Server(answer("ok"))
        with self.assertLogs("llm.base", level="INFO"):
            client(server).chat(HELLO)
        self.assertNotIn("Authorization", server.requests[0]["headers"])

    def test_a_key_is_sent_as_a_bearer_token_and_never_logged(self):
        server = Server(answer("ok"))
        with self.assertLogs("llm.base", level="INFO") as logs:
            client(server, api_key="sk-test-secret").chat(HELLO)
        self.assertEqual(server.requests[0]["headers"]["Authorization"], "Bearer sk-test-secret")
        self.assertNotIn("sk-test-secret", "\n".join(logs.output))

    def test_structured_asks_the_server_to_enforce_the_schema(self):
        server = Server(answer('{"city": "Lisbon"}'))
        with self.assertLogs("llm.base", level="INFO"):
            data = client(server).structured(HELLO, schema=SCHEMA, system="Lies die Reisedaten.")
        self.assertEqual(data, {"city": "Lisbon"})
        body = server.requests[0]["body"]
        self.assertEqual(body["response_format"],
                         {"type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA}})
        self.assertEqual(body["temperature"], 0)
        # The schema is not repeated in the prompt when the server enforces it.
        self.assertEqual(body["messages"][0], {"role": "system", "content": "Lies die Reisedaten."})

    def test_json_object_mode_puts_the_schema_into_the_system_prompt(self):
        server = Server(answer('{"city": "Lisbon"}'), answer('{"city": "Porto"}'))
        with self.assertLogs("llm.base", level="INFO"):
            llm = client(server, json_mode="json_object")
            self.assertEqual(llm.structured(HELLO, schema=SCHEMA, system="Lies die Reisedaten."), {"city": "Lisbon"})
            self.assertEqual(llm.structured(HELLO, schema=SCHEMA), {"city": "Porto"})
        first, second = (request["body"] for request in server.requests)
        self.assertEqual(first["response_format"], {"type": "json_object"})
        system = first["messages"][0]["content"]
        self.assertTrue(system.startswith("Lies die Reisedaten.\n\nAnswer with one JSON object"))
        self.assertIn(json.dumps(SCHEMA), system)
        # Without a system prompt the hint is the system prompt.
        self.assertTrue(second["messages"][0]["content"].startswith("Answer with one JSON object"))

    def test_an_unknown_json_mode_falls_back_to_the_strict_one(self):
        server = Server(answer('{"city": "Lisbon"}'))
        with self.assertLogs("llm.base", level="INFO"):
            client(server, json_mode="whatever").structured(HELLO, schema=SCHEMA)
        self.assertEqual(server.requests[0]["body"]["response_format"]["type"], "json_schema")


class AnswerTests(SimpleTestCase):
    def test_json_in_a_markdown_fence_is_read(self):
        for text in ('```json\n{"city": "Lisbon"}\n```', '```\n{"city": "Lisbon"}\n```', '```{"city": "Lisbon"}```'):
            with self.subTest(text=text), self.assertLogs("llm.base", level="INFO"):
                self.assertEqual(client(Server(answer(text))).structured(HELLO, schema=SCHEMA), {"city": "Lisbon"})

    def test_an_answer_that_is_not_the_schema_is_retried_then_fails(self):
        server = Server(answer("Lissabon ist schön."), answer('{"town": "Lisbon"}'))
        with self.assertLogs("llm.base", level="WARNING"), self.assertRaises(LLMInvalidResponse):
            client(server).structured(HELLO, schema=SCHEMA)
        self.assertEqual(len(server.requests), 2)

    def test_answers_without_a_message_are_invalid(self):
        for payload in ({}, {"choices": []}, {"choices": [{"message": {"content": None}}]}, b"<html>busy</html>"):
            with self.subTest(payload=payload), self.assertLogs("llm.base", level="WARNING"):
                with self.assertRaises(LLMInvalidResponse):
                    client(Server(payload, payload)).chat(HELLO)

    def test_missing_token_counts_are_none(self):
        server = Server({"choices": [{"message": {"content": "ok"}}]})
        with self.assertLogs("llm.base", level="INFO") as logs:
            client(server).chat(HELLO)
        self.assertIn("input_tokens=None output_tokens=None", logs.output[0])


class FailureTests(SimpleTestCase):
    def test_http_failures_become_defined_errors(self):
        cases = ((429, LLMQuotaExceeded), (408, LLMTimeout), (504, LLMTimeout), (500, LLMUnavailable),
                 (503, LLMUnavailable))
        for code, expected in cases:
            with self.subTest(code=code), self.assertLogs("llm.base", level="WARNING"):
                with self.assertRaises(expected):
                    client(Server(error(code), error(code))).chat(HELLO)

    def test_a_rejected_request_is_not_retried_and_names_the_settings(self):
        server = Server(error(404), answer("never used"))
        with self.assertLogs("llm.base", level="WARNING"), self.assertRaises(LLMError) as raised:
            client(server).chat(HELLO)
        self.assertEqual(len(server.requests), 1)
        message = str(raised.exception)
        self.assertIn("LLM_ENDPOINT, LLM_MODEL, LLM_API_KEY and LLM_JSON_MODE", message)
        # The error body may echo the prompt: it is not passed on.
        self.assertNotIn("secret", message)

    def test_a_server_that_is_off_or_slow(self):
        cases = (
            (urllib.error.URLError(ConnectionRefusedError("refused")), LLMUnavailable),
            (urllib.error.URLError(TimeoutError("slow")), LLMTimeout),
            (TimeoutError("slow"), LLMTimeout),
        )
        for failure, expected in cases:
            with self.subTest(failure=failure), self.assertLogs("llm.base", level="WARNING"):
                with self.assertRaises(expected):
                    client(Server(failure, failure)).chat(HELLO)

    def test_a_server_that_comes_back_is_used(self):
        server = Server(urllib.error.URLError(ConnectionRefusedError("refused")), answer("ok"))
        with self.assertLogs("llm.base", level="WARNING"):
            self.assertEqual(client(server).chat(HELLO), "ok")

    def test_a_rate_limit_is_retried_once(self):
        from unittest.mock import patch

        server = Server(error(429), answer("ok"))
        with patch("llm.base.time.sleep") as sleep, self.assertLogs("llm.base", level="WARNING"):
            self.assertEqual(client(server, rate_limit_wait_seconds=4).chat(HELLO), "ok")
        sleep.assert_called_once_with(4)


class FactoryTests(SimpleTestCase):
    """Switching to a self-hosted model is configuration only."""

    @override_settings(LLM_PROVIDER="openai-compatible", LLM_ENDPOINT=ENDPOINT, LLM_MODEL="llama3.1",
                       LLM_API_KEY="", LLM_JSON_MODE="json_object", LLM_TIMEOUT_SECONDS=30,
                       LLM_RATE_LIMIT_WAIT_SECONDS=1.5)
    def test_no_key_is_needed(self):
        llm = get_llm_client()
        self.assertIsInstance(llm, OpenAICompatibleClient)
        self.assertEqual((llm.model, llm._url, llm._timeout, llm._json_mode, llm.rate_limit_wait_seconds),
                         ("llama3.1", ENDPOINT, 30, "json_object", 1.5))

    @override_settings(LLM_PROVIDER="openai-compatible", LLM_API_KEY="")
    def test_the_default_gemini_address_is_refused(self):
        # LLM_ENDPOINT still holds the Gemini default with its {model} placeholder.
        with self.assertRaisesMessage(ImproperlyConfigured, "requires LLM_ENDPOINT"):
            get_llm_client()

    @override_settings(LLM_PROVIDER="openai-compatible", LLM_ENDPOINT="")
    def test_an_empty_address_is_refused(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "requires LLM_ENDPOINT"):
            get_llm_client()

    @override_settings(LLM_PROVIDER="mistral")
    def test_the_error_for_an_unknown_provider_names_all_three(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "'offline', 'gemini' or 'openai-compatible'"):
            get_llm_client()
