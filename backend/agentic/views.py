"""The API of the agentic mode (agentic/__init__.py).

Sending a message starts a turn in the background and answers 202 at once;
the client asks for the turn until it is done (agentic/turns.py). A turn holds
no database transaction and no row lock while the model and the tools run: it
takes a lease on the conversation (agentic/lease.py), runs, and stores the
user message and the reply together in one short transaction. A turn that
fails stores nothing; the conversation stays as it was.
"""

import logging
import uuid

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from agentic import turns
from agentic.chat_model import model_factory
from agentic.limits import Limits
from agentic.models import AgentConversation
from agentic.orchestrator import AgentUnavailable
from agentic.serializers import AgentConversationSerializer, AgentInputSerializer, AgentTurnSerializer

logger = logging.getLogger(__name__)


def _error(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def owned(request):
    """The conversations of this browser, as for the guided chat's sessions (planning/views.py)."""
    conversations = AgentConversation.objects.all()
    if settings.ISOLATE_PLANNING_SESSIONS:
        owner = request.session.get("planning_owner")
        return conversations.filter(browser_owner=owner) if owner else conversations.none()
    return conversations


class AgentConversationCreateView(APIView):
    """POST /api/v1/agent-conversations/"""

    def post(self, request):
        owner = None
        if settings.ISOLATE_PLANNING_SESSIONS:
            owner = request.session.get("planning_owner")
            if owner is None:
                owner = str(uuid.uuid4())
                request.session["planning_owner"] = owner
        conversation = AgentConversation.objects.create(browser_owner=owner)
        return Response(AgentConversationSerializer(conversation).data, status=status.HTTP_201_CREATED)


class AgentConversationDetailView(APIView):
    """GET /api/v1/agent-conversations/{id}/"""

    def get(self, request, pk):
        conversation = get_object_or_404(owned(request), pk=pk)
        context = {"running_turn": turns.running(conversation)}
        return Response(AgentConversationSerializer(conversation, context=context).data)


class AgentMessageCreateView(APIView):
    """POST /api/v1/agent-conversations/{id}/messages/ – starts one turn; 202 with the turn (agentic/turns.py)."""

    def post(self, request, pk):
        body = AgentInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        conversation = get_object_or_404(owned(request), pk=pk)
        try:
            make_model = model_factory()
        except AgentUnavailable as error:
            return _error("agent_unavailable", str(error), status.HTTP_503_SERVICE_UNAVAILABLE)
        if not settings.MCP_SERVER_URL:
            return _error("agent_unavailable", "Der agentische Modus braucht den Tool-Server (MCP_SERVER_URL).",
                          status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            turn = turns.start(conversation, body.validated_data["text"], make_model=make_model,
                               limits=Limits.from_settings())
        except turns.Refused as refused:
            return _error(refused.code, refused.message, refused.http_status)
        return Response(AgentTurnSerializer(turn).data, status=status.HTTP_202_ACCEPTED)


class AgentTurnDetailView(APIView):
    """GET /api/v1/agent-conversations/{id}/turns/{turn_id}/ – asked for until the turn is done or failed."""

    def get(self, request, pk, turn_id):
        conversation = get_object_or_404(owned(request), pk=pk)
        turn = get_object_or_404(conversation.turns.select_related("user_message", "reply", "conversation"),
                                 pk=turn_id)
        return Response(AgentTurnSerializer(turns.check(turn)).data)
