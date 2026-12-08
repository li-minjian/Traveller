"""Places: sights, restaurants and accommodation around a point, through the Places Service.

    from components.places import PlaceQuery, PlacesServiceClient
    from components.geo import Point

    found = PlacesServiceClient("http://places-service:8000").find(
        PlaceQuery("accommodation", Point(38.7139, -9.1334), category="hotel", min_stars=3)
    )
    found.places, found.total, found.has_more

The Places Service (domain-services/services/places-service) owns the data
and its sources; this component is the planner's typed client for its
interface, with demo data (`DummyPlaces`) for tests. The route calculator does
not use it at all. HTTP: POST /components/places; the older POST /place-search
of the planner answers from the same component.
"""

from components.places.client import DummyPlaces, PlacesServiceClient
from components.places.types import CATEGORIES, KINDS, PlaceFinder, PlaceQuery, PlaceResults, PlacesUnavailable

__all__ = [
    "CATEGORIES", "KINDS", "DummyPlaces", "PlaceFinder", "PlaceQuery", "PlaceResults", "PlacesServiceClient",
    "PlacesUnavailable",
]
