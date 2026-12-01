"""OpenStreetMap API: the tags of known places.

Photon tells which places are near; the tags tell what they are: cuisine,
opening hours, web site, entrance fee, and the Wikidata ID that links a sight
to its Wikipedia articles.

    GET https://api.openstreetmap.org/api/0.6/nodes.json?nodes=1,2,3
"""

from __future__ import annotations

from .base import Source

URL = "https://api.openstreetmap.org/api/0.6/"
_KINDS = {"N": "nodes", "W": "ways", "R": "relations"}
#: IDs per request; the API limits the length of the URL.
BATCH = 80


class OsmSource(Source):
    source_id = "openstreetmap"

    async def tags(self, keys: list[tuple[str, int]]) -> dict[tuple[str, int], dict[str, str]]:
        """The tags of the given elements, by (type letter, ID). Deleted elements are missing."""
        found: dict[tuple[str, int], dict[str, str]] = {}
        for letter, kind in _KINDS.items():
            ids = [number for kind_letter, number in keys if kind_letter == letter]
            for start in range(0, len(ids), BATCH):
                chunk = ",".join(str(number) for number in ids[start:start + BATCH])
                answer = await self._json(f"{URL}{kind}.json", [(kind, chunk)])
                try:
                    for element in answer["elements"]:
                        found[(letter, int(element["id"]))] = dict(element.get("tags") or {})
                except (KeyError, TypeError, ValueError) as exc:
                    raise self._invalid(exc) from exc
        return found
