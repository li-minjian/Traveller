"""Compatibility: the search for places with its old call `search(kind, center, …) -> [dict]`.

The component is components/places (typed: PlaceQuery -> PlaceResults).
"""

from components import places
from components.geo import Point

KINDS = places.KINDS
SEARCH_PATH = "/api/v1/place-searches/"


class _ListAnswers:
    def search(self, kind: str, center: dict, *, limit: int = 6, radius_km=None, cuisine=None,
               category=None, language: str = "de") -> list[dict]:
        query = places.PlaceQuery(
            kind=kind, center=Point.of(center), limit=limit, radius_km=radius_km, cuisine=cuisine,
            category=category, language=language,
        )
        return self.find(query).places


class DummyPlaces(_ListAnswers, places.DummyPlaces):
    pass


class PlacesServiceClient(_ListAnswers, places.PlacesServiceClient):
    pass


__all__ = ["KINDS", "SEARCH_PATH", "DummyPlaces", "PlacesServiceClient"]
