"""Compatibility: the address search with its old call `geocode(text, near) -> [dict]`.

The component is components/geocoding (typed: GeocodeQuery -> GeocodeResult).
"""

from components import geocoding


class _DictAnswers:
    def geocode(self, query: str, near: str | None = None) -> list[dict]:
        return [result.to_dict() for result in self.search(geocoding.GeocodeQuery(query, near))]


class DummyGeocoder(_DictAnswers, geocoding.DummyGeocoder):
    pass


class PhotonGeocoder(_DictAnswers, geocoding.PhotonGeocoder):
    pass


__all__ = ["DummyGeocoder", "PhotonGeocoder"]
