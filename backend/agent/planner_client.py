"""HTTP client for the Journey Planner (docs/SEARCH_CONTRACT.md)."""

import json
import logging
import urllib.error
import urllib.request
from urllib.parse import urlencode

from django.conf import settings

logger = logging.getLogger(__name__)

_STATUSES = {"ok", "no_results", "error"}


class PlannerUnavailable(Exception):
    """The planner did not answer, or not in the agreed format."""


class PlannerClient:
    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None):
        self._base = (base_url or settings.JOURNEY_PLANNER_URL).rstrip("/")
        self._url = self._base + "/plan"
        self._timeout = timeout_seconds or settings.JOURNEY_PLANNER_TIMEOUT_SECONDS

    def _open(self, request):
        if settings.JOURNEY_PLANNER_USE_CLOUD_RUN_IAM:
            query = urlencode({"audience": self._base})
            identity = urllib.request.Request(
                "http://metadata.google.internal/computeMetadata/v1/"
                f"instance/service-accounts/default/identity?{query}",
                headers={"Metadata-Flavor": "Google"},
            )
            with urllib.request.urlopen(identity, timeout=3) as response:
                token = response.read().decode("ascii")
            # Never forward the identity token if the planner redirects.
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        return urllib.request.urlopen(request, timeout=self._timeout)

    def places(self) -> list[dict]:
        """GET /places: the places the planner has flights for."""
        request = urllib.request.Request(
            self._base + "/places", headers={"Accept": "application/json"}, method="GET"
        )
        try:
            with self._open(request) as response:
                answer = json.loads(response.read())
        except (OSError, ValueError) as error:
            logger.warning("Journey Planner places unavailable: %s", type(error).__name__)
            raise PlannerUnavailable("Planner places could not be loaded.") from None
        places = answer.get("places") if isinstance(answer, dict) else None
        if not isinstance(places, list) or not all(
            isinstance(place, dict) and isinstance(place.get("name"), str) for place in places
        ):
            raise PlannerUnavailable("Planner places do not follow the contract.")
        return [
            {
                "name": place["name"],
                "country": place.get("country") or "",
                "aliases": [alias for alias in place.get("aliases", []) if isinstance(alias, str)],
            }
            for place in places
        ]

    def _post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(
            self._base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with self._open(request) as response:
                answer = json.loads(response.read())
        except urllib.error.HTTPError as error:
            logger.error("Journey Planner rejected %s with %s", path, error.code)
            raise PlannerUnavailable(f"Planner answered with {error.code}.") from None
        except (OSError, ValueError) as error:
            logger.warning("Journey Planner unreachable (%s): %s", path, type(error).__name__)
            raise PlannerUnavailable("Planner could not be reached.") from None
        if not isinstance(answer, dict) or answer.get("status") not in _STATUSES:
            logger.error("Journey Planner sent an answer outside the contract (%s)", path)
            raise PlannerUnavailable("Planner answer does not follow the contract.")
        if answer["status"] == "error":
            raise PlannerUnavailable("A data source of the planner could not be reached.")
        return answer

    def geocode(self, query: str, near: str | None = None) -> list[dict]:
        """POST /geocode: an address as coordinates; an empty list if nothing was found."""
        results = self._post("/geocode", {"query": query, "near": near}).get("results")
        if not isinstance(results, list):
            raise PlannerUnavailable("Planner answer does not follow the contract.")
        return results

    def place_search(
        self, kind: str, center: dict, *, limit: int = 6, cuisine: str | None = None,
        category: str | None = None,
    ) -> list[dict]:
        """POST /place-search: sights, restaurants or accommodation around a point; an empty list if none.

        `category` limits accommodation to one kind ("hotel", "hostel", "guest_house", "apartment").
        """
        places = self._post("/place-search", {
            "kind": kind,
            "center": {"latitude": center["latitude"], "longitude": center["longitude"]},
            "limit": limit,
            "cuisine": cuisine,
            "category": category,
        }).get("places")
        if not isinstance(places, list):
            raise PlannerUnavailable("Planner answer does not follow the contract.")
        return [place for place in places if isinstance(place, dict) and place.get("name")]

    def local_routes(
        self,
        origin: dict,
        destination: dict,
        *,
        arrive_by: str | None = None,
        depart_after: str | None = None,
        mode: str = "transit",
    ) -> tuple[dict, list[dict]]:
        """POST /local-route: the way between two points, tied to one time.

        Returns the route for `mode` and all ways the traveller can choose
        from (by public transport, the best first, and a taxi).
        """
        body = {
            "origin": _point(origin),
            "destination": _point(destination),
            "arrive_by": arrive_by,
            "depart_after": depart_after,
            "mode": mode,
        }
        answer = self._post("/local-route", body)
        route, options = answer.get("route"), answer.get("options")
        if not isinstance(route, dict) or not route.get("legs"):
            raise PlannerUnavailable("Planner answer does not follow the contract.")
        if not isinstance(options, list) or not all(
            isinstance(option, dict) and option.get("legs") for option in options
        ):
            options = [route]
        return route, options

    def plan(self, search_request: dict) -> dict:
        request = urllib.request.Request(
            self._url,
            data=json.dumps(search_request).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with self._open(request) as response:
                answer = json.loads(response.read())
        except urllib.error.HTTPError as error:
            # 400 here means the agent built an invalid request: a bug, not user input.
            logger.error("Journey Planner rejected the search request with %s", error.code)
            raise PlannerUnavailable(f"Planner answered with {error.code}.") from None
        except (OSError, ValueError) as error:
            # URLError, timeouts and connection errors are OSErrors; bad JSON is a ValueError.
            logger.warning("Journey Planner unreachable: %s", type(error).__name__)
            raise PlannerUnavailable("Planner could not be reached.") from None
        if (
            not isinstance(answer, dict)
            or answer.get("status") not in _STATUSES
            or not isinstance(answer.get("journeys"), list)
        ):
            logger.error("Journey Planner sent an answer outside the contract")
            raise PlannerUnavailable("Planner answer does not follow the contract.")
        return answer


def _point(place: dict) -> dict:
    return {
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "label": (place.get("label") or place.get("name") or "")[:200],
        # An airport: the planner routes to its terminal.
        "code": place.get("code"),
    }
