"""Route calculator for the ways on the ground: to and from the airport, and
between the places of a day at the destination.

It combines what the components deliver and decides:

* which connections of the timetable are offered, best first (`_ranked`):
  the time the way takes out of the traveller's day, a change counts like ten
  minutes, walking counts twice;
* whether a walk is offered (up to half an hour) and whether it beats the
  ride (`default_option`, the "auto" means of transport);
* that a taxi is always among the options (components/taxi, an estimate);
* what happens when the timetable knows nothing or cannot be reached: a
  marked estimate from the distance (`estimate`), never an empty answer.

The data comes through the interfaces of planner/ports.py: a `TransitSource`
(Transitous) or none at all, and a `TaxiEstimator`. Without a transit source
every way is an estimate (LOCAL_ROUTES=estimate). The behaviour is exactly that
of planner/providers/local_routes.py before the split; that module now only
builds a router.

A route is `{"mode", "legs": [...], "departure", "arrival", "duration_minutes",
"transfers", "walk_minutes", "is_estimate", "source"}`; times are local ISO
strings with offset (components/routes.py).
"""

import logging
import math

from components.geo import Point, distance_km
from components.routes import Route, make_route, minutes_between, straight_leg, time_window
from components.taxi import ROAD_FACTOR, FormulaTaxi
from planner.ports import TaxiEstimator, TaxiQuery, TransitQuery, TransitSource, TransitUnavailable

logger = logging.getLogger(__name__)

MODES = ("transit", "taxi", "car", "walk", "auto")
# mode -> (average km/h door to door, fixed minutes for waiting, parking, walking).
# The taxi has its own formula in components/taxi.
_SPEEDS = {"transit": (28, 12), "car": (45, 8), "walk": (4.5, 0)}
# How many ways by public transport are offered.
MAX_OPTIONS = 3
# Choosing between connections: a change counts like this many minutes.
TRANSFER_PENALTY_MINUTES = 10
# "auto": a walk up to this long is taken without looking at the timetable …
SHORT_WALK_MINUTES = 20
# … and a longer one if public transport saves less than this.
WALK_TOLERANCE_MINUTES = 5
# A walk is offered next to public transport and taxi up to this long.
MAX_OFFERED_WALK_MINUTES = 30
#: The source an estimate names.
ESTIMATE = "estimate"


def default_option(options: list[dict]) -> dict:
    """The way that is planned when the traveller has not chosen one.

    Public transport, unless walking is short or the only thing that is known:
    nobody takes a taxi or waits for a bus for a ten-minute walk, and an
    estimate without a timetable is worse than a real walk.
    """
    walk = next((option for option in options if option["mode"] == "walk"), None)
    rides = [option for option in options if option["mode"] == "transit"]
    timetabled = [option for option in rides if not option["is_estimate"]]
    if walk and (walk["duration_minutes"] <= SHORT_WALK_MINUTES or not timetabled):
        return walk
    return (rides or options)[0]


class LocalRouter:
    """The ways between two points, from a transit source (or none) and a taxi estimator."""

    def __init__(self, transit: TransitSource | None = None, taxi: TaxiEstimator | None = None):
        self._transit = transit
        self._taxi = taxi or FormulaTaxi()

    @property
    def name(self) -> str:
        return self._transit.name if self._transit is not None else ESTIMATE

    def options(self, origin, destination, *, arrive_by=None, depart_after=None) -> list[Route]:
        """The ways a traveller can choose from: by public transport (best first), a short walk, a taxi."""
        origin, destination = Point.of(origin), Point.of(destination)
        times = {"arrive_by": arrive_by, "depart_after": depart_after}
        if self._transit is None:
            ways = [self.estimate(origin, destination, mode=mode, **times) for mode in ("transit", "walk", "taxi")]
            return [way for way in ways if way["mode"] != "walk" or way["duration_minutes"] <= MAX_OFFERED_WALK_MINUTES]
        taxi = self.estimate(origin, destination, mode="taxi", **times)
        rides, walk = self._ask(origin, destination, arrive_by, depart_after)
        if walk is None:
            # No walk from the timetable source: the estimate knows the distance.
            walk = self.estimate(origin, destination, mode="walk", **times)
        offered = [walk] if walk["duration_minutes"] <= MAX_OFFERED_WALK_MINUTES else []
        if not rides and not offered:
            # Neither a connection nor a short walk: an estimate by public transport, marked as such.
            rides = [self.estimate(origin, destination, mode="transit", **times)]
        return [*rides, *offered, taxi]

    def route(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit") -> Route:
        """The one way for a means of transport; "auto" walks or rides, whichever suits."""
        origin, destination = Point.of(origin), Point.of(destination)
        times = {"arrive_by": arrive_by, "depart_after": depart_after}
        if self._transit is None or mode not in ("transit", "walk", "auto"):
            return self.estimate(origin, destination, mode=mode, **times)
        if mode in ("walk", "auto"):
            return self._short_way(origin, destination, arrive_by, depart_after, mode)
        rides, _ = self._ask(origin, destination, arrive_by, depart_after)
        if not rides:
            # No connection in the timetable data (or no answer): say so by
            # answering with a marked estimate instead of nothing.
            return self.estimate(origin, destination, mode="transit", **times)
        return rides[0]

    def estimate(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit") -> Route:
        """A way computed from the distance: one leg, a straight line, always marked as an estimate."""
        origin, destination = Point.of(origin), Point.of(destination)
        if mode == "taxi":
            query = TaxiQuery(origin, destination, arrive_by=arrive_by, depart_after=depart_after)
            return self._taxi.estimate(query).route
        km = distance_km(origin, destination) * ROAD_FACTOR
        if mode == "auto":
            walk_minutes = km / _SPEEDS["walk"][0] * 60
            mode = "walk" if walk_minutes <= SHORT_WALK_MINUTES else "transit"
        speed, fixed = _SPEEDS[mode]
        minutes = max(5, int(math.ceil((km / speed * 60 + fixed) / 5) * 5))
        departure, arrival = time_window(arrive_by, depart_after, minutes)
        leg = straight_leg(origin, destination, mode=mode, departure=departure, arrival=arrival, distance_km=km)
        return make_route([leg], mode=mode, is_estimate=True, source=ESTIMATE)

    # -- with a timetable -------------------------------------------------------

    def _ask(self, origin, destination, arrive_by, depart_after) -> tuple[list[Route], Route | None]:
        """The rides, the best first, and the walk if the source knows one; both empty without an answer."""
        try:
            answer = self._transit.search(TransitQuery(origin, destination, arrive_by, depart_after))
        except TransitUnavailable as error:
            logger.warning("%s failed, using an estimate: %s", self._transit.name, error)
            return [], None
        return _ranked(list(answer.connections), arrive_by, depart_after)[:MAX_OPTIONS], answer.walk

    def _short_way(self, origin, destination, arrive_by, depart_after, mode) -> Route:
        """On foot ("walk"), or on foot or by public transport, whichever suits ("auto")."""
        try:
            answer = self._transit.search(TransitQuery(
                origin, destination, arrive_by, depart_after, include_connections=mode == "auto",
            ))
            walk, rides = answer.walk, list(answer.connections) if mode == "auto" else []
        except TransitUnavailable as error:
            logger.warning("%s failed, using an estimate: %s", self._transit.name, error)
            walk, rides = None, []
        ride = _ranked(rides, arrive_by, depart_after)[0] if rides else None
        if walk is not None and (
            ride is None
            or walk["duration_minutes"] <= SHORT_WALK_MINUTES
            or walk["duration_minutes"] <= ride["duration_minutes"] + WALK_TOLERANCE_MINUTES
        ):
            return walk
        if ride is not None:
            return ride
        return self.estimate(origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode)


def _ranked(routes: list[Route], arrive_by, depart_after) -> list[Route]:
    """The best way first, each sequence of lines once.

    What counts is the time the way takes out of the traveller's day: from
    leaving home to the deadline at the airport, or from being free to leave
    the airport to arriving. A change counts like ten more minutes, and walking
    counts twice. Leaving as late as possible is not the goal in itself: the
    last connection is often the one with the most changes.
    """
    def cost(route: Route) -> float:
        if arrive_by is not None:
            total = minutes_between(route["departure"], arrive_by.isoformat())
        else:
            total = minutes_between(depart_after.isoformat(), route["arrival"])
        return total + TRANSFER_PENALTY_MINUTES * route["transfers"] + route["walk_minutes"]

    best: dict[tuple, Route] = {}
    for route in sorted(routes, key=cost):
        lines = tuple(leg["line"] or leg["vehicle"] for leg in route["legs"] if leg["mode"] != "walk")
        best.setdefault(lines, route)
    return list(best.values())


__all__ = ["ESTIMATE", "MODES", "LocalRouter", "default_option"]
