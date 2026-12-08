"""Django settings for the Traveller backend.

Every environment-specific value is read from environment variables.
See backend/README.md for the full list.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development: read the repository's .env if it exists.
# Real environment variables always take precedence.
load_dotenv(BASE_DIR.parent / ".env", override=False)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def env(name: str, default: str | None = None) -> str:
    """Return an environment variable; empty values count as unset.

    Without a default the variable is required and a missing value fails
    with a clear message.
    """
    value = os.environ.get(name, "")
    if value.strip():
        return value
    if default is not None:
        return default
    raise ImproperlyConfigured(f"Environment variable {name} is not set.")


def env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if value == "":
        return default
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ImproperlyConfigured(f"Environment variable {name} must be true or false.")


def env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "rest_framework",
    "planning",
    "reference_data",
    "agentic",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Shared DEV binds trip data to a signed browser session. Compose keeps its
# existing API behavior for scripts and local clients.
ISOLATE_PLANNING_SESSIONS = env_bool("ISOLATE_PLANNING_SESSIONS", default=False)
if ISOLATE_PLANNING_SESSIONS:
    MIDDLEWARE.append("django.contrib.sessions.middleware.SessionMiddleware")
    SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    SESSION_COOKIE_NAME = "__Host-traveller"
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = "Strict"

POSTGRES_SSLMODE = env("POSTGRES_SSLMODE", "prefer")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB"),
        "USER": env("POSTGRES_USER"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "DISABLE_SERVER_SIDE_CURSORS": env_bool("POSTGRES_POOLED", default=False),
        "OPTIONS": {"connect_timeout": 5, "sslmode": POSTGRES_SSLMODE},
    }
}

if POSTGRES_SSLMODE == "verify-full":
    DATABASES["default"]["OPTIONS"]["sslrootcert"] = env(
        "POSTGRES_SSLROOTCERT", "/etc/ssl/certs/ca-certificates.crt"
    )

# LLM access (package `llm`). "offline" needs no credentials and no network.
LLM_PROVIDER = env("LLM_PROVIDER", "offline").strip().lower()
LLM_MODEL = env("LLM_MODEL", "gemini-3.6-flash")
LLM_API_KEY = env("LLM_API_KEY", "")
LLM_ENDPOINT = env(
    "LLM_ENDPOINT",
    "https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent",
)
LLM_TIMEOUT_SECONDS = float(env("LLM_TIMEOUT_SECONDS", "20"))
LLM_MAX_ATTEMPTS = int(env("LLM_MAX_ATTEMPTS", "2"))
# After a rate limit (HTTP 429) the call is repeated once after this many seconds; 0: never.
LLM_RATE_LIMIT_WAIT_SECONDS = float(env("LLM_RATE_LIMIT_WAIT_SECONDS", "2"))
# LLM_PROVIDER=openai-compatible only: "json_schema" or "json_object", see llm/openai_compatible.py.
LLM_JSON_MODE = env("LLM_JSON_MODE", "json_schema").strip().lower()

# Tools for the Main-Agent, offered by an MCP server (mcp-server/). Empty: no tools.
MCP_SERVER_URL = env("MCP_SERVER_URL", "").strip()
MCP_TIMEOUT_SECONDS = float(env("MCP_TIMEOUT_SECONDS", "20"))
# How the agent leads the conversation once a connection is chosen:
#   auto   the LLM leads and uses the tools, if it can call tools and MCP_SERVER_URL is set
#   form   the code leads with fixed questions (always the case with LLM_PROVIDER=offline)
AGENT_MODE = env("AGENT_MODE", "auto").strip().lower()

# Agentic mode (agentic/, #188): LangChain orchestrator with specialist agents.
# It uses LLM_PROVIDER=gemini with LLM_API_KEY and the tools of MCP_SERVER_URL;
# otherwise it answers 503 and only the guided chat is available.
AGENTIC_MODEL = env("AGENTIC_MODEL", "").strip()  # empty: LLM_MODEL
AGENTIC_DEADLINE_SECONDS = float(env("AGENTIC_DEADLINE_SECONDS", "90"))
AGENTIC_MODEL_TIMEOUT_SECONDS = float(env("AGENTIC_MODEL_TIMEOUT_SECONDS", "30"))
AGENTIC_TOOL_TIMEOUT_SECONDS = float(env("AGENTIC_TOOL_TIMEOUT_SECONDS", "20"))
AGENTIC_MAX_MODEL_CALLS = int(env("AGENTIC_MAX_MODEL_CALLS", "10"))
AGENTIC_MAX_TOOL_CALLS = int(env("AGENTIC_MAX_TOOL_CALLS", "16"))
AGENTIC_SPECIALIST_MAX_MODEL_CALLS = int(env("AGENTIC_SPECIALIST_MAX_MODEL_CALLS", "4"))
AGENTIC_SPECIALIST_MAX_TOOL_CALLS = int(env("AGENTIC_SPECIALIST_MAX_TOOL_CALLS", "3"))
# A turn runs in a background thread of this process (agentic/turns.py); at most this many at once.
AGENTIC_MAX_PARALLEL_TURNS = int(env("AGENTIC_MAX_PARALLEL_TURNS", "2"))
# Run the turn inside the request instead (tests): the answer of POST is then already the finished turn.
AGENTIC_RUN_INLINE = env_bool("AGENTIC_RUN_INLINE", default=False)

# Journey Planner (own service, see docs/SEARCH_CONTRACT.md).
JOURNEY_PLANNER_USE_CLOUD_RUN_IAM = env_bool("JOURNEY_PLANNER_USE_CLOUD_RUN_IAM", default=False)
JOURNEY_PLANNER_URL = env("JOURNEY_PLANNER_URL", "http://localhost:8001")
JOURNEY_PLANNER_TIMEOUT_SECONDS = float(env("JOURNEY_PLANNER_TIMEOUT_SECONDS", "10"))

# The Optimization Agent reviews results and searches again when nothing was found.
OPTIMIZATION_AGENT_ENABLED = env_bool("OPTIMIZATION_AGENT_ENABLED", default=True)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # Cloud Run authenticates callers before routing to Django in shared DEV.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
    # Lists: {"count", "next", "previous", "results"}, 20 entries per page.
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    # Client errors (4xx) are part of normal API use; log server errors only.
    "loggers": {"django.request": {"level": "ERROR"}},
}
