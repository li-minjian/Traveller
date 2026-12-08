"""The chat model of the agentic mode, from the same settings as the guided chat (llm/).

Only Gemini is wired up (langchain-google-genai): the agentic mode needs a
model that calls tools reliably and honours `tool_choice`. With
LLM_PROVIDER=offline (the default, CI and Shared DEV) the mode answers 503
`agent_unavailable` and the guided chat works as before.
"""

from django.conf import settings

from agentic.orchestrator import AgentUnavailable


def model_factory():
    """A function callbacks -> chat model, or AgentUnavailable if no usable model is configured."""
    if settings.LLM_PROVIDER != "gemini" or not settings.LLM_API_KEY:
        raise AgentUnavailable(
            "Der agentische Modus braucht ein Sprachmodell mit Tool-Aufrufen; hier ist keins eingerichtet "
            "(LLM_PROVIDER=gemini und LLM_API_KEY). Der geführte Modus funktioniert weiter."
        )
    from langchain_google_genai import ChatGoogleGenerativeAI

    # The Agent Platform (Vertex AI) endpoint takes the same API key as the guided chat's client.
    vertexai = "aiplatform.googleapis.com" in settings.LLM_ENDPOINT

    def make(callbacks):
        return ChatGoogleGenerativeAI(
            model=settings.AGENTIC_MODEL or settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            vertexai=vertexai,
            temperature=0,
            timeout=settings.AGENTIC_MODEL_TIMEOUT_SECONDS,
            # One attempt in the client: a rate limit (429) or a server error (5xx) is retried by
            # agentic/limits.py within the time budget of the turn; a timeout or another error is not retried.
            max_retries=1,
            callbacks=callbacks,
        )

    return make
