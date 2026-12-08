"""Which component answers, from the settings: the composition root of the planner.

The components live in components/, the route calculator's interfaces in
planner/ports.py. The classes returned here are the components with the call
signatures the planner has always offered (planner/providers/*.py), so code
and tests that use the old names keep working.

    FLIGHT_PROVIDER   dummy | flight-service | auto     components/flights
    GEOCODER          dummy | photon                    components/geocoding
    LOCAL_ROUTES      estimate | transitous             components/transit + taxi, planner/local_ways.py
    PLACES_PROVIDER   dummy | places-service            components/places
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from components.flights import flight_sources
from components.taxi import FormulaTaxi
from components.transit import TransitousClient
from planner.providers.base import ProviderError, TransportProvider
from planner.providers.geocoding import DummyGeocoder, PhotonGeocoder
from planner.providers.local_routes import EstimateRoutes, TransitousRoutes
from planner.providers.place_search import DummyPlaces, PlacesServiceClient

__all__ = [
    "ProviderError", "TransportProvider", "get_geocoder", "get_local_routes", "get_places",
    "get_providers", "get_taxi", "get_transit",
]


def get_providers() -> list[TransportProvider]:
    """The flight sources. Further modes of transport are added here."""
    try:
        return flight_sources(
            settings.FLIGHT_PROVIDER,
            service_url=settings.FLIGHT_SERVICE_URL,
            timeout_seconds=settings.FLIGHT_SERVICE_TIMEOUT_SECONDS,
        )
    except ValueError as error:
        raise ImproperlyConfigured(str(error)) from None


def get_geocoder():
    """Who turns an address into coordinates."""
    choice = settings.GEOCODER
    if choice == "dummy":
        return DummyGeocoder()
    if choice == "photon":
        return PhotonGeocoder(settings.HTTP_USER_AGENT)
    raise ImproperlyConfigured(f"Unknown GEOCODER {choice!r}; use 'dummy' or 'photon'.")


def get_transit():
    """The timetable source, or None if every way is estimated."""
    choice = settings.LOCAL_ROUTES
    if choice == "estimate":
        return None
    if choice == "transitous":
        return TransitousClient(settings.HTTP_USER_AGENT)
    raise ImproperlyConfigured(f"Unknown LOCAL_ROUTES {choice!r}; use 'estimate' or 'transitous'.")


def get_taxi():
    """Who estimates a taxi ride: always the formula."""
    return FormulaTaxi()


def get_local_routes():
    """The route calculator for the ways to the airport, to the accommodation and within a day."""
    choice = settings.LOCAL_ROUTES
    if choice == "estimate":
        return EstimateRoutes()
    if choice == "transitous":
        return TransitousRoutes(settings.HTTP_USER_AGENT)
    raise ImproperlyConfigured(f"Unknown LOCAL_ROUTES {choice!r}; use 'estimate' or 'transitous'.")


def get_places():
    """Who knows sights, restaurants and accommodation around a point."""
    choice = settings.PLACES_PROVIDER
    if choice == "dummy":
        return DummyPlaces()
    if choice == "places-service":
        return PlacesServiceClient(settings.PLACES_SERVICE_URL, settings.PLACES_SERVICE_TIMEOUT_SECONDS)
    raise ImproperlyConfigured(f"Unknown PLACES_PROVIDER {choice!r}; use 'dummy' or 'places-service'.")
