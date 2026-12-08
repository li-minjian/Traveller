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


class AgentTurn(models.Model):
    """One message being answered in the background (agentic/turns.py).

    The request that sends the message returns at once; the client asks for
    the turn until it is done. The messages are stored only when the turn
    succeeds, so a failed turn leaves the conversation as it was.
    """

    class Status(models.TextChoices):
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(AgentConversation, related_name="turns", on_delete=models.CASCADE)
    text = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    # What the turn has done so far, for the progress in the interface: [{"ms", "text"}].
    steps = models.JSONField(default=list, blank=True)
    # Why a failed turn failed: {"code", "message"}.
    error = models.JSONField(null=True, blank=True)
    # The lease of the conversation this turn runs under; a running turn without it was lost.
    lease_token = models.UUIDField(null=True, blank=True, editable=False)
    # Last sign of life of the thread that runs the turn; a running turn that stays silent was lost.
    alive_at = models.DateTimeField(null=True, blank=True)
    user_message = models.ForeignKey(AgentMessage, null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    reply = models.ForeignKey(AgentMessage, null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
