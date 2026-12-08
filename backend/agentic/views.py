"""The API of the agentic mode (agentic/__init__.py).

A turn holds no database transaction and no row lock while the model and the
tools run: it takes a lease on the conversation (agentic/lease.py), runs, and
stores the user message and the reply together in one short transaction. A
turn that fails stores nothing; the conversation stays as it was.
"""

import logging
import uuid

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from agent.toolbox import McpToolBox
from agentic import lease
from agentic.chat_model import model_factory
from agentic.limits import Limits
from agentic.models import AgentConversation, AgentMessage
from agentic.orchestrator import AgentUnavailable, run_turn
from agentic.serializers import AgentConversationSerializer, AgentInputSerializer, AgentMessageSerializer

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
        return Response(AgentConversationSerializer(conversation).data)


class AgentMessageCreateView(APIView):
    """POST /api/v1/agent-conversations/{id}/messages/ – one turn."""

    def post(self, request, pk):
        body = AgentInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        text = body.validated_data["text"]
        conversation = get_object_or_404(owned(request), pk=pk)
        limits = Limits.from_settings()
        try:
            make_model = model_factory()
        except AgentUnavailable as error:
            return _error("agent_unavailable", str(error), status.HTTP_503_SERVICE_UNAVAILABLE)
        if not settings.MCP_SERVER_URL:
            return _error("agent_unavailable", "Der agentische Modus braucht den Tool-Server (MCP_SERVER_URL).",
                          status.HTTP_503_SERVICE_UNAVAILABLE)

        # Longer than any turn can run: the deadline plus one model and one tool timeout.
        token = lease.acquire(conversation.pk, limits.deadline_seconds + limits.model_timeout_seconds
                              + limits.tool_timeout_seconds + 30)
        if token is None:
            return _error("conversation_busy", "Diese Unterhaltung beantwortet gerade eine andere Nachricht.",
                          status.HTTP_409_CONFLICT)
        try:
            history = [{"role": message.role, "content": message.content}
                       for message in conversation.messages.order_by("-created_at")[:6]][::-1]
            try:
                outcome = run_turn(
                    text, brief=conversation.brief, history=history, make_model=make_model,
                    box=McpToolBox(timeout_seconds=limits.tool_timeout_seconds), limits=limits,
                    today=timezone.localdate(),
                )
            except AgentUnavailable as error:
                return _error("agent_unavailable", str(error), status.HTTP_503_SERVICE_UNAVAILABLE)
            with transaction.atomic():
                user_message = AgentMessage.objects.create(conversation=conversation, role="user", content=text)
                reply = AgentMessage.objects.create(
                    conversation=conversation, role="assistant", kind=outcome.kind, content=outcome.text,
                    questions=outcome.questions, proposal=outcome.proposal, run=outcome.run,
                )
                AgentConversation.objects.filter(pk=conversation.pk).update(brief=outcome.brief,
                                                                            updated_at=timezone.now())
        finally:
            lease.release(conversation.pk, token)
        return Response({
            "user_message": AgentMessageSerializer(user_message).data,
            "reply": AgentMessageSerializer(reply).data,
            "brief": outcome.brief,
        }, status=status.HTTP_201_CREATED)
