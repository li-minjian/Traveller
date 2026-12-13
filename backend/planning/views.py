import datetime
import logging
import uuid

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.response import Response

from agent import day_plan, door_to_door, places
from agent.main_agent import handle_message
from agent.planner_client import PlannerClient
from agent.toolbox import ToolError
from config.exceptions import ServiceUnavailable
from config.request_budget import turn_budget
from llm import LLMError, get_llm_client
from llm import Message as LLMMessage
from planning.itinerary import load_itinerary, save_itinerary
from planning.models import Message, PlanningSession
from planning.public_limits import check_public_write
from planning.serializers import (
    MessageInputSerializer,
    MessageSerializer,
    PlanningSessionSerializer,
)
from planning.trip_state import INFERRED, TripState, load_trip_state, save_trip_state

logger = logging.getLogger(__name__)


def browser_sessions(request):
    sessions = PlanningSession.objects.all()
    if settings.ISOLATE_PLANNING_SESSIONS:
        owner = request.session.get("planning_owner")
        return sessions.filter(browser_owner=owner) if owner else sessions.none()
    return sessions


class PlanningSessionCreateView(generics.CreateAPIView):
    """POST /api/v1/planning-sessions/"""

    queryset = PlanningSession.objects.all()
    serializer_class = PlanningSessionSerializer

    def create(self, request, *args, **kwargs):
        check_public_write(request)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        # A new trip starts with one traveller, marked as assumed: the form
        # shows 1 instead of an empty field, and the agent asks the user to
        # confirm it before the first search.
        state = TripState()
        state.apply({"travelers": 1}, provenance=INFERRED)
        owner = None
        if settings.ISOLATE_PLANNING_SESSIONS:
            owner = self.request.session.get("planning_owner")
            if owner is None:
                owner = str(uuid.uuid4())
                self.request.session["planning_owner"] = owner
        serializer.save(trip_state=state.to_dict(), browser_owner=owner)


class PlanningSessionDetailView(generics.RetrieveAPIView):
    """GET /api/v1/planning-sessions/{id}/"""

    serializer_class = PlanningSessionSerializer

    def get_queryset(self):
        return browser_sessions(self.request)


class PlaceListView(generics.GenericAPIView):
    """GET /api/v1/places/ – the places with flight data, for suggestions in the form."""

    def get(self, request):
        listing = places.load(PlannerClient())
        if listing is None:
            raise ServiceUnavailable("The list of places is temporarily unavailable.")
        return Response({"count": len(listing), "next": None, "previous": None, "results": listing})


class TripStateView(generics.GenericAPIView):
    """GET /api/v1/planning-sessions/{id}/trip-state/ – what is known about the trip."""

    def get_queryset(self):
        return browser_sessions(self.request)

    def get(self, request, pk):
        state = load_trip_state(self.get_object())
        return Response(
            {"trip_state": state.to_dict(), "missing_fields": state.missing_required_fields()}
        )


class ItineraryView(generics.GenericAPIView):
    """GET /api/v1/planning-sessions/{id}/itinerary/ – the trip from door to door."""

    def get_queryset(self):
        return browser_sessions(self.request)

    def get(self, request, pk):
        session = self.get_object()
        return Response(door_to_door.describe(load_itinerary(session), load_trip_state(session)))


_PLAN_CLICKS = {
    "day_ends": 'Must be {"date": "YYYY-MM-DD", "start": "stay" | "open", "end": "stay" | "open"} '
                "with at least one of start and end, and nothing else in the same request.",
    "entry": 'Must be {"date": "YYYY-MM-DD", "title": "…", "start": "HH:MM"} (optionally "end") '
             'or {"date", "title", "remove": true}, and nothing else in the same request.',
}


def latest_journeys(session) -> list[dict]:
    """The connections the user can pick from: those of the last search."""
    message = (
        session.messages.filter(result__isnull=False).exclude(result__status="error").last()
    )
    if message is None:
        return []
    if message.result.get("status") == "ok":
        return message.result.get("journeys") or []
    return (message.result.get("alternative") or {}).get("journeys") or []


class MessageListCreateView(generics.ListAPIView):
    """GET and POST /api/v1/planning-sessions/{id}/messages/ – the chat with the Main-Agent."""

    serializer_class = MessageSerializer

    def get_queryset(self):
        session = get_object_or_404(browser_sessions(self.request), pk=self.kwargs["pk"])
        return session.messages.all()

    def post(self, request, pk):
        body = MessageInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        sessions = browser_sessions(self.request)
        if settings.PUBLIC_GUEST_LIMITS:
            get_object_or_404(sessions.only("pk"), pk=pk)
        check_public_write(request, chat=True)
        # One message of a session at a time: a second one sent meanwhile waits
        # here until the first is stored, so neither overwrites what the other
        # one learned about the trip.
        with transaction.atomic():
            session = get_object_or_404(sessions.select_for_update(), pk=pk)
            with turn_budget(settings.AGENT_TURN_TIMEOUT_SECONDS):
                return self._turn(session, body.validated_data)

    def _turn(self, session, data):
        text = data.get("text", "").strip()
        fields = data.get("fields") or {}

        state = load_trip_state(session)
        previous_state = state.to_dict()
        planner = PlannerClient()
        # Form fields come straight from the user and count as confirmed.
        # Places are matched against the planner's list first.
        fields = dict(fields)
        # A click on a connection in the list: not a trip-state field.
        selected = fields.pop("selected_journey", None)
        journeys = latest_journeys(session)
        if selected is not None and not any(
            journey.get("id") == selected for journey in journeys
        ):
            raise serializers.ValidationError(
                {"fields": {"selected_journey": ["This connection is not in the last search result."]}}
            )
        # A click on "add to the day" in a list of places: not a trip-state field either.
        picked = fields.pop("picked_place", None)
        offered = session.messages.filter(suggestions__isnull=False).last()
        suggestions = offered.suggestions if offered else None
        if picked is not None and not any(
            place.get("id") == picked for place in (suggestions or {}).get("places", [])
        ):
            raise serializers.ValidationError(
                {"fields": {"picked_place": ["This place is not in the last list."]}}
            )
        # Clicks on ways offered in the chat: {"access": "option:2", "egress": "mode:taxi"}.
        clicked = fields.pop("way_choices", None)
        if clicked is not None and (
            not isinstance(clicked, dict) or not clicked
            or len(door_to_door.way_answers(clicked)) != len(clicked)
        ):
            raise serializers.ValidationError(
                {"fields": {"way_choices": ["Must map ways to \"option:<number>\" or \"mode:<name>\"."]}}
            )
        # Clicks in the plan: where a day starts and ends, a time for an entry, an entry to remove.
        plan_click = None
        for name, read in (("day_ends", day_plan.end_answers), ("entry", day_plan.entry_answers)):
            value = fields.pop(name, None)
            if value is None:
                continue
            answers = read(value)
            if answers is None or plan_click is not None:
                raise serializers.ValidationError({"fields": {name: [_PLAN_CLICKS[name]]}})
            plan_click = answers
        if plan_click is not None and text:
            raise serializers.ValidationError(
                {"fields": {"text": ["A click in the plan is sent without a text."]}}
            )
        # The day the user has open in the plan: a message without a day is about it.
        focus = fields.pop("selected_day", None)
        if focus is not None:
            try:
                focus = datetime.date.fromisoformat(str(focus)).isoformat()
            except ValueError:
                raise serializers.ValidationError(
                    {"fields": {"selected_day": ["Must be a date, YYYY-MM-DD."]}}
                ) from None
        last = session.messages.last()
        itinerary = load_itinerary(session)
        catalog = places.catalog(planner)
        rejected = catalog.check(fields) if catalog else {}
        rejected.update(state.apply(fields))
        if rejected:
            raise serializers.ValidationError(
                {"fields": {name: [reason] for name, reason in rejected.items()}}
            )
        latest = session.messages.order_by("-pk")[:10]
        history = [LLMMessage(message.role, message.content[:2000]) for message in reversed(list(latest))]
        try:
            turn = handle_message(
                state,
                text,
                history=history,
                llm=get_llm_client(),
                planner=planner,
                previous_state=previous_state,
                # A failed search does not count: the next message tries again.
                searched_before=session.messages.filter(result__isnull=False)
                .exclude(result__status="error")
                .exists(),
                itinerary=itinerary,
                journeys=journeys,
                selected_journey=selected,
                suggestions=suggestions,
                suggestions_fresh=offered is not None and last is not None and offered.pk == last.pk,
                picked_place=picked,
                focus_date=focus,
                way_choices=clicked,
                clicked=plan_click,
            )
        except LLMError as error:
            # Nothing is saved; the client can send the same message again.
            logger.warning("Chat turn failed: %s", type(error).__name__)
            raise ServiceUnavailable("The language model is temporarily unavailable.") from None
        except ToolError as error:
            logger.warning("Chat tool request failed: %s", type(error).__name__)
            raise ServiceUnavailable("The travel Agent's tools are temporarily unavailable.") from None

        save_trip_state(session, state)
        save_itinerary(session, itinerary)
        user_message = None
        # A click in the plan or on a way appears in the chat as what it says in words.
        said = (
            text
            or (day_plan.click_text(plan_click) if plan_click else "")
            or door_to_door.click_text(clicked)
        )
        if said:
            user_message = Message.objects.create(
                session=session, role=Message.Role.USER, content=said
            )
        reply = Message.objects.create(
            session=session,
            role=Message.Role.ASSISTANT,
            content=turn.reply,
            result=turn.result,
            suggestions=turn.suggestions,
            choices=turn.choices or None,
        )
        return Response(
            {
                "user_message": MessageSerializer(user_message).data if user_message else None,
                "reply": MessageSerializer(reply).data,
                "trip_state": state.to_dict(),
                "missing_fields": state.missing_required_fields(),
            },
            status=status.HTTP_201_CREATED,
        )
