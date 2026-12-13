import datetime

from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from planner.contract import (
    GeocodeRequestSerializer,
    LocalRouteRequestSerializer,
    PlaceSearchRequestSerializer,
    SearchRequestSerializer,
)
from planner.errors import error_body
from planner.providers import (
    ProviderError,
    get_geocoder,
    get_local_routes,
    get_places,
    get_providers,
)
from planner.providers.hubs import TERMINALS
from planner.providers.local_routes import default_option
from planner.service import plan


def health(request):
    return JsonResponse({"status": "ok"})


def places(request):
    """GET /places – every place the providers serve, by country and name."""
    if request.method != "GET":
        return JsonResponse(
            error_body("method_not_allowed", f'Method "{request.method}" not allowed.'), status=405
        )
    found: dict[str, dict] = {}
    for provider in get_providers():
        listing = getattr(provider, "places", None)
        for place in listing() if callable(listing) else []:
            known = found.setdefault(place["name"], {**place, "aliases": []})
            known["aliases"] = sorted({*known["aliases"], *place["aliases"]})
    ordered = sorted(found.values(), key=lambda place: (place["country"], place["name"]))
    return JsonResponse({"places": ordered}, json_dumps_params={"ensure_ascii": False})


class PlanView(APIView):
    """POST /plan – see docs/SEARCH_CONTRACT.md"""

    def post(self, request):
        serializer = SearchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(plan(serializer.validated_data, get_providers()))


_UNAVAILABLE = {"code": "provider_unavailable", "message": "A data source could not be reached."}


class GeocodeView(APIView):
    """POST /geocode – address to coordinates (docs/DOOR_TO_DOOR.md)."""

    def post(self, request):
        serializer = GeocodeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            results = get_geocoder().geocode(data["query"], data.get("near") or None)
        except ProviderError:
            return Response({"status": "error", "results": [], "error": _UNAVAILABLE})
        status = "ok" if results else "no_results"
        return Response({"status": status, "results": results, "error": None})


class PlaceSearchView(APIView):
    """POST /place-search – sights, restaurants or accommodation around a point."""

    def post(self, request):
        serializer = PlaceSearchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            places = get_places().search(
                data["kind"], dict(data["center"]), limit=data["limit"],
                radius_km=data.get("radius_km"), cuisine=data.get("cuisine") or None,
                category=data.get("category") or None, language=data["language"],
            )
        except ProviderError:
            return Response({"status": "error", "places": [], "error": _UNAVAILABLE})
        status = "ok" if places else "no_results"
        return Response({"status": status, "places": places, "error": None})


class LocalRouteView(APIView):
    """POST /local-route – a way to or from the airport, or between two places of a day."""

    def post(self, request):
        serializer = LocalRouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        origin, destination = _terminal(data["origin"]), _terminal(data["destination"])
        times = {
            "arrive_by": _local(data.get("arrive_by"), request.data.get("arrive_by")),
            "depart_after": _local(data.get("depart_after"), request.data.get("depart_after")),
        }
        router = get_local_routes()
        try:
            # `options`: what the traveller can choose from. `route`: the best
            # one for the means of transport that was asked for.
            if data["mode"] in ("walk", "auto"):
                # A short way of a day: one answer, nothing to choose from.
                route = router.route(origin, destination, mode=data["mode"], **times)
                options = [route]
            else:
                options = router.options(origin, destination, **times)
                if data["mode"] == "transit":
                    # Nothing chosen: public transport, or the walk if it is short.
                    route = default_option(options)
                else:
                    route = next((option for option in options if option["mode"] == data["mode"]), None)
                if route is None:
                    route = router.route(origin, destination, mode=data["mode"], **times)
        except ProviderError:
            return Response({"status": "error", "route": None, "options": [], "error": _UNAVAILABLE})
        return Response({"status": "ok", "route": route, "options": options, "error": None})


def _terminal(point) -> dict:
    """An airport is routed to its terminal, if that is known; the name stays."""
    point = dict(point)
    known = TERMINALS.get((point.get("code") or "").upper())
    if known:
        point["latitude"], point["longitude"] = known
    return point


def _local(parsed, raw):
    """Keep the UTC offset the caller sent; DRF converts datetimes to UTC."""
    if parsed is None:
        return None
    try:
        return datetime.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return parsed


def not_found(request, exception=None):
    return JsonResponse(
        error_body("not_found", "The requested resource was not found."), status=404
    )


def server_error(request):
    return JsonResponse(error_body("internal_error", "An unexpected error occurred."), status=500)
