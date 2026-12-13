"""Recorded answers of the four sources, cut down to a few places, and a transport that serves them.

The shapes are those of the real answers (taken on 2026-11-30 for the centre
of Lisbon); only the number of places and of fields is reduced.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

LISBON = {"latitude": 38.7103, "longitude": -9.1369}


def feature(osm_type, osm_id, name, lat, lon, key, value, **extra):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {"osm_type": osm_type, "osm_id": osm_id, "name": name, "osm_key": key,
                       "osm_value": value, "city": "Lisboa", "country": "Portugal", **extra},
    }


PHOTON_ATTRACTIONS = {"features": [
    feature("W", 101, "Arco da Rua Augusta", 38.7084, -9.1368, "tourism", "attraction"),
    feature("W", 102, "Castelo de São Jorge", 38.7139, -9.1335, "tourism", "attraction"),
    feature("N", 103, "Miradouro ohne Artikel", 38.7110, -9.1300, "tourism", "viewpoint"),
    feature("N", 199, None, 38.7100, -9.1360, "tourism", "attraction"),  # no name: skipped
]}
PHOTON_MUSEUMS = {"features": [
    feature("N", 104, "Museu do Fado", 38.7111, -9.1277, "tourism", "museum"),
    # The same castle again, as a museum: one place, not two.
    feature("W", 102, "Castelo de São Jorge", 38.7139, -9.1335, "tourism", "museum"),
]}
PHOTON_RESTAURANTS = {"features": [
    feature("N", 201, "O Cadete", 38.7104, -9.1369, "amenity", "restaurant", street="Rua Augusta", housenumber="12"),
    feature("N", 202, "la vita e bella", 38.7110, -9.1380, "amenity", "restaurant"),
    feature("N", 203, "Aqui há Peixe", 38.7120, -9.1420, "amenity", "restaurant"),
]}
PHOTON_HOTELS = {"features": [
    feature("N", 301, "Hotel do Chiado", 38.7108, -9.1392, "tourism", "hotel", street="Rua Nova do Almada", housenumber="114"),
    feature("W", 302, "Pestana Rua Augusta", 38.7102, -9.1370, "tourism", "hotel"),
]}
PHOTON_OTHER_STAYS = {"features": [
    feature("N", 303, "Lisbon Lounge Hostel", 38.7105, -9.1375, "tourism", "hostel"),
    feature("N", 304, "Artbeat Rooms", 38.7130, -9.1400, "tourism", "guest_house"),
]}
OSM_NODES = {"elements": [
    {"type": "node", "id": 301, "tags": {"tourism": "hotel", "stars": "4", "phone": "+351 213 256 100"}},
    {"type": "node", "id": 303, "tags": {"tourism": "hostel", "website": "https://example.org/lounge"}},
    {"type": "node", "id": 304, "tags": {"tourism": "guest_house", "stars": "viele"}},
    {"type": "node", "id": 103, "tags": {"tourism": "viewpoint"}},
    {"type": "node", "id": 104, "tags": {"tourism": "museum", "wikidata": "Q3", "fee": "yes", "charge": "5 EUR",
                                         "opening_hours": "Tu-Su 10:00-18:00", "website": "https://www.museudofado.pt/"}},
    {"type": "node", "id": 201, "tags": {"amenity": "restaurant", "cuisine": "portuguese"}},
    {"type": "node", "id": 202, "tags": {"amenity": "restaurant", "cuisine": "italian;pizza",
                                         "contact:website": "https://example.org/vita"}},
    {"type": "node", "id": 203, "tags": {"amenity": "restaurant", "cuisine": "seafood", "phone": "+351 910 161 444",
                                         "opening_hours": "Tu-Sa 12:00-22:30", "addr:street": "Rua da Trindade",
                                         "addr:housenumber": "18A", "addr:city": "Lisboa"}},
]}
OSM_WAYS = {"elements": [
    {"type": "way", "id": 302, "tags": {"tourism": "hotel", "stars": "4S", "website": "https://example.org/pestana"}},
    {"type": "way", "id": 101, "tags": {"tourism": "attraction", "wikidata": "Q1"}},
    {"type": "way", "id": 102, "tags": {"tourism": "attraction", "wikidata": "Q2", "fee": "yes",
                                        "opening_hours": "Mo-Su 09:00-21:00"}},
]}


def links(count, **titles):
    sites = {f"x{index}wiki": {"title": "x"} for index in range(count - len(titles))}
    sites.update({f"{code}wiki": {"title": title} for code, title in titles.items()})
    # Not Wikipedias: must not count.
    sites["commonswiki"] = {"title": "Category:x"}
    sites["dewikivoyage"] = {"title": "x"}
    return sites


WIKIDATA = {"entities": {
    "Q1": {"labels": {"de": {"value": "Arco da Rua Augusta"}}, "descriptions": {"de": {"value": "Triumphbogen in Lissabon"}},
           "sitelinks": links(17, de="Arco da Rua Augusta")},
    "Q2": {"labels": {"de": {"value": "Castelo de São Jorge"}}, "descriptions": {"de": {"value": "Burg in Portugal"}},
           "sitelinks": links(30, de="Castelo de São Jorge")},
    "Q3": {"labels": {"en": {"value": "Fado Museum"}}, "descriptions": {}, "sitelinks": links(8, en="Fado Museum")},
}}
WIKIPEDIA_DE = {"query": {
    "normalized": [{"from": "Arco da Rua Augusta", "to": "Arco da Rua Augusta (Lissabon)"}],
    "pages": {
        "1": {"title": "Castelo de São Jorge", "extract": "Das Castelo de São Jorge ist eine Festungsanlage.",
              "thumbnail": {"source": "https://upload.wikimedia.org/castelo.jpg"},
              "fullurl": "https://de.wikipedia.org/wiki/Castelo_de_S%C3%A3o_Jorge"},
        "2": {"title": "Arco da Rua Augusta (Lissabon)", "extract": "Der Arco da Rua Augusta ist ein Triumphbogen."},
    },
}}
WIKIPEDIA_EN = {"query": {"pages": {
    "3": {"title": "Fado Museum", "extract": "The Fado Museum is a museum in Lisbon.",
          "fullurl": "https://en.wikipedia.org/wiki/Fado_Museum"},
}}}


class FakeTransport:
    """Serves the recorded answers and records every request; `down` names sources that fail."""

    def __init__(self, down=()):
        self.down = set(down)
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, url, params, headers, timeout):
        query: dict = {}
        for key, value in params:
            query.setdefault(key, []).append(value)
        self.calls.append((url, query))
        self.agent = headers.get("User-Agent")
        if "photon" in url:
            self._check("photon", url)
            tags = query["osm_tag"]
            if "amenity:restaurant" in tags:
                return PHOTON_RESTAURANTS
            if "tourism:hotel" in tags:
                return PHOTON_HOTELS
            if "tourism:hostel" in tags:
                return PHOTON_OTHER_STAYS
            if "tourism:apartment" in tags:
                return {"features": []}
            return PHOTON_MUSEUMS if "tourism:museum" in tags else PHOTON_ATTRACTIONS
        if "openstreetmap.org" in url:
            self._check("openstreetmap", url)
            return OSM_NODES if url.endswith("nodes.json") else OSM_WAYS if url.endswith("ways.json") else {"elements": []}
        if "wikidata.org" in url:
            self._check("wikidata", url)
            wanted = query["ids"][0].split("|")
            return {"entities": {key: WIKIDATA["entities"][key] for key in wanted}}
        if "de.wikipedia.org" in url:
            self._check("wikipedia", url)
            return WIKIPEDIA_DE
        if "en.wikipedia.org" in url:
            self._check("wikipedia", url)
            return WIKIPEDIA_EN
        raise AssertionError(f"unexpected request: {url}")

    def _check(self, source, url):
        if source in self.down:
            raise HTTPError(url, 503, "down", {}, None)

    def count(self, part: str) -> int:
        return sum(1 for url, _ in self.calls if part in url)
