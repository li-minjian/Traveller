"""Providers the planner queries, one or more per mode of transport."""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from planner.providers.base import ProviderError, TransportProvider
from planner.providers.dummy_flights import DummyFlightProvider
from planner.providers.flight_service import FallbackFlightProvider, FlightServiceProvider
from planner.providers.geocoding import DummyGeocoder, PhotonGeocoder
from planner.providers.local_routes import EstimateRoutes, TransitousRoutes
from planner.providers.place_search import DummyPlaces, PlacesServiceClient

__all__ = [
    "ProviderError", "TransportProvider", "get_geocoder", "get_local_routes", "get_places",
    "get_providers",
]


def get_providers() -> list[TransportProvider]:
    """Return the configured providers. Further services are added here."""
    choice = settings.FLIGHT_PROVIDER
    if choice == "dummy":
        return [DummyFlightProvider()]
    if choice in ("flight-service", "auto"):
        service = FlightServiceProvider(
            settings.FLIGHT_SERVICE_URL, settings.FLIGHT_SERVICE_TIMEOUT_SECONDS,
            use_cloud_run_iam=settings.FLIGHT_SERVICE_USE_CLOUD_RUN_IAM,
        )
        if choice == "auto":
            return [FallbackFlightProvider(service, DummyFlightProvider())]
        return [service]
    raise ImproperlyConfigured(
        f"Unknown FLIGHT_PROVIDER {choice!r}; use 'dummy', 'flight-service' or 'auto'."
    )


def get_geocoder():
    """Who turns an address into coordinates."""
    choice = settings.GEOCODER
    if choice == "dummy":
        return DummyGeocoder()
    if choice == "photon":
        return PhotonGeocoder(settings.HTTP_USER_AGENT)
    raise ImproperlyConfigured(f"Unknown GEOCODER {choice!r}; use 'dummy' or 'photon'.")


def get_local_routes():
    """Who plans the ways to the airport and to the accommodation."""
    choice = settings.LOCAL_ROUTES
    if choice == "estimate":
        return EstimateRoutes()
    if choice == "transitous":
        return TransitousRoutes(settings.HTTP_USER_AGENT)
    raise ImproperlyConfigured(f"Unknown LOCAL_ROUTES {choice!r}; use 'estimate' or 'transitous'.")


def get_places():
    """Who knows sights and restaurants around a point."""
    choice = settings.PLACES_PROVIDER
    if choice == "dummy":
        return DummyPlaces()
    if choice == "places-service":
        return PlacesServiceClient(
            settings.PLACES_SERVICE_URL, settings.PLACES_SERVICE_TIMEOUT_SECONDS,
            use_cloud_run_iam=settings.PLACES_SERVICE_USE_CLOUD_RUN_IAM,
        )
    raise ImproperlyConfigured(f"Unknown PLACES_PROVIDER {choice!r}; use 'dummy' or 'places-service'.")
