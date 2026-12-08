import uuid

from django.db import models


class AgentConversation(models.Model):
    """A conversation of the agentic mode; separate from the guided chat's PlanningSession."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    browser_owner = models.UUIDField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # What the traveller wants, collected over the turns (agentic/brief.py).
    brief = models.JSONField(default=dict, blank=True)
    # While a turn runs: who runs it and until when (agentic/lease.py).
    lease_token = models.UUIDField(null=True, blank=True, editable=False)
    lease_until = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]


class AgentMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    class Kind(models.TextChoices):
        TEXT = "text"
        QUESTIONS = "questions"
        PROPOSAL = "proposal"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(AgentConversation, related_name="messages", on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=Role.choices)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)
    content = models.TextField()
    # The questions of a "questions" reply: [{"field", "question"}].
    questions = models.JSONField(null=True, blank=True)
    # The trip proposal of a "proposal" reply (agentic/proposal.py).
    proposal = models.JSONField(null=True, blank=True)
    # How the turn ran: model and tool calls, time, limits hit (agentic/limits.py).
    run = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
