"""Django settings for the Journey Planner.

The planner has no database and no LLM. It only uses Django for HTTP,
validation and tests, so it shares the backend's dependencies and conventions.
"""

import os

_TRUE = {"1", "true", "yes", "on"}


def env(name: str, default: str) -> str:
    value = os.environ.get(name, "")
    return value if value.strip() else default


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-do-not-use-in-production")
DEBUG = env("DJANGO_DEBUG", "false").strip().lower() in _TRUE
ALLOWED_HOSTS = [
    host.strip()
    for host in env("PLANNER_ALLOWED_HOSTS", "localhost,127.0.0.1,journey-planner").split(",")
    if host.strip()
]

INSTALLED_APPS = ["rest_framework", "planner"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {}
TEST_RUNNER = "planner.testing.NoDatabaseTestRunner"

TIME_ZONE = "UTC"
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "planner.errors.exception_handler",
}

# Which provider answers flight searches.
#   dummy           fixed example flights
#   flight-service  the Flight Service over the Domain Service contract
#   auto            the Flight Service, and the example flights if it cannot answer
FLIGHT_PROVIDER = env("FLIGHT_PROVIDER", "dummy").strip().lower()
FLIGHT_SERVICE_URL = env("FLIGHT_SERVICE_URL", "http://localhost:8101").strip()
FLIGHT_SERVICE_TIMEOUT_SECONDS = float(env("FLIGHT_SERVICE_TIMEOUT_SECONDS", "12"))
FLIGHT_SERVICE_USE_CLOUD_RUN_IAM = env("FLIGHT_SERVICE_USE_CLOUD_RUN_IAM", "false").strip().lower() in _TRUE

# Address -> coordinates: "dummy" (fixed points, no network) or "photon"
# (OpenStreetMap search, no key).
GEOCODER = env("GEOCODER", "dummy").strip().lower()
# Ways to the airport and to the accommodation: "estimate" (from the distance,
# no network) or "transitous" (public-transport timetables, no key).
LOCAL_ROUTES = env("LOCAL_ROUTES", "estimate").strip().lower()
# Sent to Photon and Transitous. Their usage policies ask for an application
# name and a contact; set it in .env, the default names no person.
HTTP_USER_AGENT = env("HTTP_USER_AGENT", "traveller-prototype/0.1").strip()

# Sights and restaurants: "dummy" (invented places, no network) or
# "places-service" (domain-services/services/places-service).
PLACES_PROVIDER = env("PLACES_PROVIDER", "dummy").strip().lower()
PLACES_SERVICE_URL = env("PLACES_SERVICE_URL", "http://localhost:8102")
PLACES_SERVICE_TIMEOUT_SECONDS = float(env("PLACES_SERVICE_TIMEOUT_SECONDS", "12"))
PLACES_SERVICE_USE_CLOUD_RUN_IAM = env("PLACES_SERVICE_USE_CLOUD_RUN_IAM", "false").strip().lower() in _TRUE

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.request": {"level": "ERROR"}},
}
