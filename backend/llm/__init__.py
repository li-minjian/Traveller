"""The single place in the backend that talks to an LLM.

    from llm import Message, get_llm_client

    client = get_llm_client()
    text = client.chat([Message("user", "Hello")], system="You are a travel agent.")
    data = client.structured([Message("user", "...")], schema={...})

Which provider answers is configuration (LLM_PROVIDER), see docs/DEVELOPMENT.md.
"""

import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from llm.base import (
    LLMClient,
    LLMError,
    LLMInvalidResponse,
    LLMQuotaExceeded,
    LLMTimeout,
    LLMUnavailable,
    Message,
    Tool,
    ToolCall,
    ToolRun,
)
from llm.fake import FakeLLM

__all__ = [
    "FakeLLM",
    "LLMClient",
    "LLMError",
    "LLMInvalidResponse",
    "LLMQuotaExceeded",
    "LLMTimeout",
    "LLMUnavailable",
    "Message",
    "Tool",
    "ToolCall",
    "ToolRun",
    "get_llm_client",
]


def get_llm_client() -> LLMClient:
    """Return the client for the configured provider."""
    provider = settings.LLM_PROVIDER
    if provider == "offline":
        from llm.offline import OfflineLLM

        return OfflineLLM()
    if provider == "gemini":
        from llm.gemini import GeminiClient

        auth_mode = settings.LLM_GEMINI_AUTH
        endpoint = settings.LLM_ENDPOINT
        api_key = settings.LLM_API_KEY
        if auth_mode == "adc":
            project, location = settings.LLM_GEMINI_PROJECT, settings.LLM_GEMINI_LOCATION
            if not re.fullmatch(r"[a-z][a-z0-9-]*[a-z0-9]|[0-9]+", project) or not re.fullmatch(
                r"[a-z][a-z0-9-]*", location
            ):
                raise ImproperlyConfigured("Gemini ADC requires a valid LLM_GEMINI_PROJECT and LLM_GEMINI_LOCATION.")
            host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
            endpoint = f"https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{{model}}:generateContent"
            api_key = ""
        elif auth_mode != "api-key":
            raise ImproperlyConfigured("LLM_GEMINI_AUTH must be api-key or adc.")
        elif not api_key:
            raise ImproperlyConfigured("Gemini API-key authentication requires LLM_API_KEY.")

        return GeminiClient(
            api_key=api_key,
            model=settings.LLM_MODEL,
            endpoint=endpoint,
            max_output_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            max_attempts=settings.LLM_MAX_ATTEMPTS,
            rate_limit_wait_seconds=settings.LLM_RATE_LIMIT_WAIT_SECONDS,
        )
    if provider == "openai-compatible":
        # A self-hosted server (Ollama, vLLM, llama.cpp …) or any other one
        # that speaks the chat-completions format. A key is optional.
        if not settings.LLM_ENDPOINT or "{model}" in settings.LLM_ENDPOINT:
            raise ImproperlyConfigured(
                "LLM_PROVIDER=openai-compatible requires LLM_ENDPOINT, the full address of the "
                "server's chat-completions endpoint, e.g. http://localhost:11434/v1/chat/completions."
            )
        from llm.openai_compatible import OpenAICompatibleClient

        return OpenAICompatibleClient(
            endpoint=settings.LLM_ENDPOINT,
            model=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            json_mode=settings.LLM_JSON_MODE,
            max_attempts=settings.LLM_MAX_ATTEMPTS,
            rate_limit_wait_seconds=settings.LLM_RATE_LIMIT_WAIT_SECONDS,
        )
    raise ImproperlyConfigured(
        f"Unknown LLM_PROVIDER {provider!r}; use 'offline', 'gemini' or 'openai-compatible'."
    )
