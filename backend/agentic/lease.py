"""One turn per conversation at a time, without a lock held during the turn.

A turn of the agentic mode calls the model and the tools for up to a minute.
Holding a transaction or a row lock that long would block the connection and
the row (the guided chat does that, planning/views.py). Instead the turn takes
a lease: one UPDATE that succeeds only if no other lease is running, and one
UPDATE that gives it back. Both are single statements in autocommit. A lease
that was never given back (a crashed worker) expires after LEASE_SECONDS.
"""

import datetime
import uuid

from django.db.models import Q
from django.utils import timezone

from agentic.models import AgentConversation


def acquire(conversation_id, seconds: float) -> uuid.UUID | None:
    """The token of the new lease, or None if another turn holds one."""
    token = uuid.uuid4()
    now = timezone.now()
    taken = (
        AgentConversation.objects.filter(pk=conversation_id)
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lt=now))
        .update(lease_token=token, lease_until=now + datetime.timedelta(seconds=seconds))
    )
    return token if taken else None


def release(conversation_id, token: uuid.UUID) -> None:
    AgentConversation.objects.filter(pk=conversation_id, lease_token=token).update(lease_token=None, lease_until=None)
