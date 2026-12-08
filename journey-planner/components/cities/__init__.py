"""Reference data: the known cities with time zone, centre, country and main airport.

    resolve_place("lisbon")        -> "lissabon"      (the key of a city, or None)
    city("lissabon")               -> City(…)
    place_listing()                -> [{"name", "country", "aliases"}, …]   (GET /places)
    airports_near("koeln", 80)     -> the known airports within 80 km, nearest first
    terminal("BER")                -> the station at the terminal, or None

No network. The address search, the sample flights, the Flight Service client
and the list of places in the form all use the same table, so a city has one
spelling everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass

from components.cities.airports import AIRPORTS, TERMINALS
from components.cities.data import COORDINATES, COUNTRIES, PLACES
from components.geo import Point, distance_km

_ALIASES = {
    alias: key
    for key, (name, _, aliases) in PLACES.items()
    for alias in (key, name.lower(), *aliases)
}


@dataclass(frozen=True)
class Airport:
    name: str
    code: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class City:
    key: str
    name: str
    country: str
    timezone: str
    centre: Point
    airport: Airport
    aliases: tuple[str, ...]


def resolve_place(name: str) -> str | None:
    """The key of the city a name stands for ("Lisbon", "LIS", "lissabon" -> "lissabon"), or None."""
    return _ALIASES.get(name.strip().lower())


def city(key_or_name: str) -> City | None:
    key = key_or_name if key_or_name in PLACES else resolve_place(key_or_name)
    if key is None:
        return None
    name, zone, aliases = PLACES[key]
    airport_name, code, latitude, longitude = AIRPORTS[key]
    return City(
        key=key, name=name, country=COUNTRIES[key], timezone=zone,
        centre=Point(*COORDINATES[key], label=name),
        airport=Airport(airport_name, code, latitude, longitude),
        aliases=tuple(aliases),
    )


def place_listing() -> list[dict]:
    """Every known city as GET /places lists it."""
    return [
        {
            "name": name,
            "country": COUNTRIES[key],
            "aliases": sorted({key, *aliases} - {name.lower()}),
        }
        for key, (name, _, aliases) in PLACES.items()
    ]


def airports_near(key_or_name: str, max_km: float) -> list[dict]:
    """The main airports of known cities within `max_km` of a city's centre, nearest first.

    The city itself comes first. This is what "fly from Cologne or a nearby
    airport" can choose from; nothing outside the table is invented.
    """
    home = city(key_or_name)
    if home is None:
        return []
    found = []
    for key in PLACES:
        other = city(key)
        km = distance_km(home.centre, Point(other.airport.latitude, other.airport.longitude))
        if km <= max_km:
            found.append({
                "city": other.name, "airport": other.airport.name, "code": other.airport.code,
                "distance_km": round(km, 1),
            })
    found.sort(key=lambda item: (item["city"] != home.name, item["distance_km"]))
    return found


def terminal(code: str | None) -> tuple[float, float] | None:
    """Where passengers arrive by train or bus at an airport, if it was looked up."""
    return TERMINALS.get((code or "").upper())


__all__ = [
    "AIRPORTS", "COORDINATES", "COUNTRIES", "PLACES", "TERMINALS", "Airport", "City",
    "airports_near", "city", "place_listing", "resolve_place", "terminal",
]
