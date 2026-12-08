"""HTTP access to each component on its own (docs/PLANNER_COMPONENTS.md).

    GET  /components              which component answers with which source
    POST /components/geocoding    address -> coordinates           components/geocoding
    POST /components/transit      timetable connections, no estimate components/transit
    POST /components/taxi         a taxi ride as an estimate       components/taxi
    POST /components/places       places through the Places Service components/places
    POST /components/flights      single flights of one direction  components/flights

Each answers with `status`: "ok", "no_results" or "unavailable" (the source
could not answer) and never turns a failure into "nothing found". Invalid
input is a 400 in the uniform error format. These endpoints are what the MCP
server offers as tools; the older endpoints (/geocode, /local-route,
/place-search, /plan) answer from the same components.
"""

import logging

from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from components.errors import SourceUnavailable
from components.flights import FlightQuery, is_demo
from components.geo import Point
from components.geocoding import GeocodeQuery
from components.places import PlaceQuery
from components.taxi import TaxiQuery
from components.transit import TransitQuery
from planner.contract import (
    ComponentPlaceRequestSerializer,
    FlightComponentRequestSerializer,
    GeocodeRequestSerializer,
    TimedRouteRequestSerializer,
)
from planner.providers import get_geocoder, get_places, get_providers, get_taxi, get_transit
from planner.views import _local

logger = logging.getLogger(__name__)


def _unavailable(message: str, code: str = "provider_unavailable") -> dict:
    return {"code": code, "message": message}


def _times(data: dict, raw: dict) -> dict:
    return {
        "arrive_by": _local(data.get("arrive_by"), raw.get("arrive_by")),
        "depart_after": _local(data.get("depart_after"), raw.get("depart_after")),
    }


def overview(request):
    """GET /components"""
    transit = get_transit()
    return JsonResponse({
        "components": [
            {"name": "geocoding", "source": get_geocoder().name, "path": "/components/geocoding"},
            {"name": "transit", "source": transit.name if transit else None, "path": "/components/transit"},
            {"name": "taxi", "source": get_taxi().name, "path": "/components/taxi", "is_estimate": True},
            {"name": "places", "source": get_places().name, "path": "/components/places"},
            {"name": "flights", "source": [source.name for source in get_providers()], "path": "/components/flights"},
        ],
    })


class GeocodingView(APIView):
    """POST /components/geocoding"""

    def post(self, request):
        serializer = GeocodeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        geocoder = get_geocoder()
        try:
            results = geocoder.search(GeocodeQuery(data["query"], data.get("near") or None))
        except SourceUnavailable:
            return Response({"status": "unavailable", "results": [], "source": geocoder.name,
                             "error": _unavailable("The address search could not be reached.")})
        return Response({
            "status": "ok" if results else "no_results",
            "results": [result.to_dict() for result in results],
            "source": geocoder.name, "error": None,
        })


class TransitView(APIView):
    """POST /components/transit – only what the timetable knows: no ranking, no estimate."""

    def post(self, request):
        serializer = TimedRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        transit = get_transit()
        if transit is None:
            return Response({"status": "unavailable", "connections": [], "walk": None, "source": None,
                             "error": _unavailable("No timetable is configured (LOCAL_ROUTES=estimate).",
                                                   code="not_configured")})
        query = TransitQuery(Point.of(data["origin"]), Point.of(data["destination"]), **_times(data, request.data))
        try:
            answer = transit.search(query)
        except SourceUnavailable as error:
            logger.warning("Transit component: %s", error)
            return Response({"status": "unavailable", "connections": [], "walk": None, "source": transit.name,
                             "error": _unavailable("The timetable could not be reached.")})
        found = bool(answer.connections or answer.walk)
        return Response({
            "status": "ok" if found else "no_results",
            "connections": list(answer.connections), "walk": answer.walk, "source": answer.source, "error": None,
        })


class TaxiView(APIView):
    """POST /components/taxi – always an estimate."""

    def post(self, request):
        serializer = TimedRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        query = TaxiQuery(Point.of(data["origin"]), Point.of(data["destination"]), **_times(data, request.data))
        return Response({"status": "ok", "estimate": get_taxi().estimate(query).to_dict(), "error": None})


class PlacesView(APIView):
    """POST /components/places"""

    def post(self, request):
        serializer = ComponentPlaceRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        finder = get_places()
        query = PlaceQuery(
            kind=data["kind"], center=Point.of(data["center"]), limit=data["limit"],
            radius_km=data.get("radius_km"), cuisine=data.get("cuisine") or None,
            category=data.get("category") or None, min_stars=data.get("min_stars"),
            offset=data["offset"], exclude_ids=tuple(data.get("exclude_ids") or ()), language=data["language"],
        )
        try:
            found = finder.find(query)
        except SourceUnavailable:
            return Response({"status": "unavailable", "places": [], "total": 0, "offset": query.offset,
                             "has_more": False, "radius_km": query.radius_km, "source": finder.name,
                             "error": _unavailable("The search for places could not be reached.")})
        return Response({"status": "ok" if found.places else "no_results", **found.to_dict(), "error": None})


class FlightsView(APIView):
    """POST /components/flights – single flights of one direction, as the sources deliver them."""

    def post(self, request):
        serializer = FlightComponentRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        query = FlightQuery(
            data["origin"], data["destination"], data["departure"]["earliest"], data["departure"]["latest"],
            travelers=data["travelers"],
        )
        flights, failed, used = [], [], []
        for source in get_providers():
            try:
                found = source.search(query.request())
            except SourceUnavailable:
                failed.append(source.name)
                continue
            used.append(source.name)
            flights.extend(found)
        if failed and not flights:
            return Response({"status": "unavailable", "flights": [], "sources": failed, "demo_data": False,
                             "error": _unavailable("A flight source could not be reached.")})
        return Response({
            "status": "ok" if flights else "no_results",
            "flights": flights,
            "sources": used,
            "demo_data": any(is_demo(flight) for flight in flights),
            "error": None,
        })
