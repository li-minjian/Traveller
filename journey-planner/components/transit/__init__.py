"""Public transport: connections from a timetable, normalised to routes.

    from components.transit import TransitQuery, TransitousClient
    from components.geo import Point

    answer = TransitousClient("traveller/0.1").search(TransitQuery(
        Point(52.5216, 13.4113, "Alexanderplatz 1"), Point(52.3647, 13.5096, "BER"),
        arrive_by=datetime(2026, 12, 13, 9, 20, tzinfo=…),
    ))
    answer.connections   # routes by local public transport that keep the time
    answer.walk          # the walk, if the source knows one

Only facts from the timetable: no ranking, no estimate. If the source finds
nothing, the answer is empty; if it cannot answer, `TransitUnavailable`.
The route calculator (planner/local_ways.py) ranks the connections, offers a
walk and a taxi next to them and falls back to a marked estimate.

Why Transitous and not the Google Routes Transit Service of the domain
services: the ways to an airport must arrive *by* a time, and the Domain
Service contract (v1.1) only knows `departure_after`/`departure_before`; it
also has no field for the kind of vehicle (tram, subway, bus) that the map and
the chat show. The Google service needs an API key as well. Its structure
(request check, adapter with its own timeout, contract JSON) stays the model
for a later contract version with `arrive_by`; until then this component keeps
the interface the planner actually uses. See docs/PLANNER_COMPONENTS.md.

HTTP: POST /components/transit.
"""

from components.transit.polyline import decode_polyline
from components.transit.transitous import TransitousClient
from components.transit.types import TransitAnswer, TransitQuery, TransitSource, TransitUnavailable

__all__ = ["TransitAnswer", "TransitQuery", "TransitSource", "TransitUnavailable", "TransitousClient", "decode_polyline"]
