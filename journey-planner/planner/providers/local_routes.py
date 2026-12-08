"""Compatibility: the ways on the ground under their old names.

* `EstimateRoutes()`: the route calculator without a timetable (every way an estimate).
* `TransitousRoutes(user_agent, …)`: the route calculator with Transitous.

The logic is in planner/local_ways.py (combine, rank, fall back), the
timetable in components/transit, the taxi formula in components/taxi.
"""

from components.geo import distance_km
from components.transit import TransitousClient, decode_polyline
from planner.local_ways import (
    MAX_OFFERED_WALK_MINUTES,
    MAX_OPTIONS,
    MODES,
    SHORT_WALK_MINUTES,
    TRANSFER_PENALTY_MINUTES,
    WALK_TOLERANCE_MINUTES,
    LocalRouter,
    default_option,
)


class EstimateRoutes(LocalRouter):
    def __init__(self):
        super().__init__(transit=None)


class TransitousRoutes(LocalRouter):
    URL = TransitousClient.URL

    def __init__(self, user_agent: str, timeout_seconds: float = 12.0, opener=None):
        super().__init__(transit=TransitousClient(user_agent, timeout_seconds, opener))


__all__ = [
    "MAX_OFFERED_WALK_MINUTES", "MAX_OPTIONS", "MODES", "SHORT_WALK_MINUTES", "TRANSFER_PENALTY_MINUTES",
    "WALK_TOLERANCE_MINUTES", "EstimateRoutes", "TransitousRoutes", "decode_polyline", "default_option",
    "distance_km",
]
