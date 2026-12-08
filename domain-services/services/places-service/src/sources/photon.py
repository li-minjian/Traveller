"""Photon (https://photon.komoot.io): what is near a point?

Photon searches OpenStreetMap data. Its reverse search answers with the
places closest to a point that carry one of the given tags, nearest first, at
most 50 per request. It knows names and addresses, but no opening hours,
cuisine or web site: those come from the OpenStreetMap API (sources/osm.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import Source

URL = "https://photon.komoot.io/reverse"
#: Photon answers with at most this many places per request.
MAX_PER_REQUEST = 50


@dataclass(frozen=True)
class Nearby:
    osm_type: str  # "N" node, "W" way, "R" relation
    osm_id: int
    name: str
    latitude: float
    longitude: float
    #: OpenStreetMap tag the place was found by, e.g. ("tourism", "museum").
    tag: tuple[str, str]
    address: str | None

    @property
    def key(self) -> tuple[str, int]:
        return (self.osm_type, self.osm_id)


class PhotonSource(Source):
    source_id = "photon"

    async def nearby(
        self, latitude: float, longitude: float, tags: list[str], *, radius_km: float, language: str
    ) -> list[Nearby]:
        """Named places with one of `tags` ("key:value") around the point, nearest first."""
        params = [
            ("lat", f"{latitude:.6f}"), ("lon", f"{longitude:.6f}"),
            ("radius", f"{radius_km:g}"), ("limit", str(MAX_PER_REQUEST)),
            ("lang", language if language in ("de", "en", "fr") else "en"),
            *(("osm_tag", tag) for tag in tags),
        ]
        answer = await self._json(URL, params)
        try:
            found = []
            for feature in answer["features"]:
                properties = feature["properties"]
                name = properties.get("name")
                if not name:
                    continue
                longitude_, latitude_ = feature["geometry"]["coordinates"][:2]
                found.append(Nearby(
                    osm_type=str(properties["osm_type"]),
                    osm_id=int(properties["osm_id"]),
                    name=str(name),
                    latitude=float(latitude_),
                    longitude=float(longitude_),
                    tag=(str(properties.get("osm_key", "")), str(properties.get("osm_value", ""))),
                    address=_address(properties),
                ))
            return found
        except (KeyError, TypeError, ValueError) as exc:
            raise self._invalid(exc) from exc


def _address(properties: dict) -> str | None:
    street = " ".join(str(part) for part in (properties.get("street"), properties.get("housenumber")) if part)
    town = " ".join(str(part) for part in (properties.get("postcode"), properties.get("city")) if part)
    return ", ".join(part for part in (street, town) if part) or None
