"""Turns of the agentic mode, answered in the background.

A turn can take a minute and more (AGENTIC_DEADLINE_SECONDS plus one model
call). Inside the request that would tie up one of the server's few threads
and run into the request timeout of a proxy or of Cloud Run. So the request
that sends the message only starts the turn and answers 202 with it; the turn
runs in a thread of this process, and the client asks for it until it is done:

    POST .../messages/            202  {"id", "status": "running", "steps": [...]}
    GET  .../turns/{turn_id}/     200  {"status": "done", "result": {"user_message", "reply", "brief"}}

What stays as before (agentic/views.py, agentic/lease.py): the lease keeps two
turns of one conversation apart, no transaction or row lock is held while the
model or a tool runs, and the messages are stored only when the turn succeeds.

At most AGENTIC_MAX_PARALLEL_TURNS turns run in this process at once; another
one is refused with 503 agent_busy. The thread writes its progress about once
a second; that is also its sign of life. A turn whose thread went away (a
restarted server) is marked failed (turn_lost) when someone asks for it, and
its lease is given back.

The thread lives in the server process: on Cloud Run the backend then needs
CPU outside of requests (--no-cpu-throttling), see docs/AGENTIC_MODE.md.
"""

import datetime
import logging
import threading
import time
from dataclasses import dataclass

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from agent.toolbox import McpToolBox
from agentic import lease
from agentic.limits import Limits
from agentic.models import AgentConversation, AgentMessage, AgentTurn
from agentic.orchestrator import AgentUnavailable, run_turn

logger = logging.getLogger(__name__)

#: How often the thread writes its progress and its sign of life.
FLUSH_SECONDS = 1.0
#: A running turn without a sign of life for this long was lost.
SILENCE_SECONDS = 20.0
#: Steps kept per turn; a turn has a few dozen at most within its limits.
MAX_STEPS = 60
HISTORY_LENGTH = 6

BUSY = "Der agentische Modus ist gerade ausgelastet. Bitte versuch es in einer Minute noch einmal."
FAILED = "Bei der Planung ist ein Fehler aufgetreten. Bitte versuch es noch einmal."
LOST = "Die Planung wurde unterbrochen (der Server wurde neu gestartet). Bitte schick die Nachricht noch einmal."


@dataclass
class Refused(Exception):
    code: str
    message: str
    http_status: int


class _Slots:
    """How many turns run in this process; the limit is read each time (tests change it)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.running = 0

    def take(self) -> bool:
        with self._lock:
            if self.running >= settings.AGENTIC_MAX_PARALLEL_TURNS:
                return False
            self.running += 1
            return True

    def give_back(self) -> None:
        with self._lock:
            self.running = max(0, self.running - 1)


slots = _Slots()


def lease_seconds(limits: Limits) -> float:
    """Longer than any turn can run: the deadline plus one model and one tool timeout, and a margin."""
    return limits.deadline_seconds + limits.model_timeout_seconds + limits.tool_timeout_seconds + 30


def start(conversation: AgentConversation, text: str, *, make_model, limits: Limits) -> AgentTurn:
    """Starts a turn; raises Refused if the conversation or the agentic mode is busy.

    With AGENTIC_RUN_INLINE the turn runs here, and the returned turn is finished.
    """
    token = lease.acquire(conversation.pk, lease_seconds(limits))
    if token is None:
        raise Refused("conversation_busy", "Diese Unterhaltung beantwortet gerade eine andere Nachricht.", 409)
    if not slots.take():
        lease.release(conversation.pk, token)
        raise Refused("agent_busy", BUSY, 503)
    try:
        turn = AgentTurn.objects.create(conversation=conversation, text=text, lease_token=token,
                                        alive_at=timezone.now())
        job = _Job(turn, conversation, make_model, limits, inline=settings.AGENTIC_RUN_INLINE)
        if not job.inline:
            threading.Thread(target=job.run, name=f"agentic-turn-{turn.pk}", daemon=True).start()
    except BaseException:
        # Nothing runs: give everything back. A turn row already written is marked failed.
        slots.give_back()
        lease.release(conversation.pk, token)
        AgentTurn.objects.filter(conversation=conversation, lease_token=token, status=AgentTurn.Status.RUNNING) \
            .update(status=AgentTurn.Status.FAILED, error={"code": "internal_error", "message": FAILED},
                    finished_at=timezone.now())
        raise
    if job.inline:
        job.run()  # gives the lease and the slot back itself
        turn.refresh_from_db()
    return turn


def check(turn: AgentTurn) -> AgentTurn:
    """The turn, marked failed (turn_lost) if it is running but its thread went away."""
    if turn.status != AgentTurn.Status.RUNNING:
        return turn
    now = timezone.now()
    conversation = AgentConversation.objects.filter(pk=turn.conversation_id).values(
        "lease_token", "lease_until").first() or {}
    silent = turn.alive_at is None or turn.alive_at < now - datetime.timedelta(seconds=SILENCE_SECONDS)
    lease_lost = conversation.get("lease_token") != turn.lease_token or (
        conversation.get("lease_until") is not None and conversation["lease_until"] < now)
    if not (silent or lease_lost):
        return turn
    logger.warning("Agentic turn %s lost (silent=%s, lease lost=%s)", turn.pk, silent, lease_lost)
    marked = AgentTurn.objects.filter(pk=turn.pk, status=AgentTurn.Status.RUNNING).update(
        status=AgentTurn.Status.FAILED, error={"code": "turn_lost", "message": LOST}, finished_at=now)
    if marked and turn.lease_token:
        lease.release(turn.conversation_id, turn.lease_token)
    turn.refresh_from_db()
    return turn


def running(conversation: AgentConversation) -> AgentTurn | None:
    """The turn this conversation is answering now, if any."""
    turn = conversation.turns.filter(status=AgentTurn.Status.RUNNING).order_by("-created_at").first()
    if turn is None:
        return None
    turn = check(turn)
    return turn if turn.status == AgentTurn.Status.RUNNING else None


class _Progress:
    """The steps of a running turn; written to the database by its own thread, about once a second."""

    def __init__(self, turn_id, *, write: bool):
        self.turn_id = turn_id
        self.started = time.monotonic()
        self.steps: list[dict] = []
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._writer = threading.Thread(target=self._write_loop, name=f"agentic-progress-{turn_id}",
                                        daemon=True) if write else None

    def add(self, text: str) -> None:
        with self._lock:
            if len(self.steps) < MAX_STEPS:
                self.steps.append({"ms": round((time.monotonic() - self.started) * 1000), "text": text[:120]})

    def snapshot(self) -> list[dict]:
        with self._lock:
            return list(self.steps)

    def __enter__(self):
        if self._writer:
            self._writer.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        if self._writer:
            self._writer.join(timeout=5)

    def _write_loop(self) -> None:
        try:
            while not self._done.wait(FLUSH_SECONDS):
                AgentTurn.objects.filter(pk=self.turn_id, status=AgentTurn.Status.RUNNING).update(
                    steps=self.snapshot(), alive_at=timezone.now())
        except Exception:  # noqa: BLE001 - progress is a courtesy; the turn goes on
            logger.warning("Writing the progress of turn %s failed", self.turn_id, exc_info=True)
        finally:
            connection.close()


class _Job:
    def __init__(self, turn: AgentTurn, conversation: AgentConversation, make_model, limits: Limits, *,
                 inline: bool):
        self.turn_id = turn.pk
        self.conversation_id = conversation.pk
        self.text = turn.text
        self.token = turn.lease_token
        self.make_model = make_model
        self.limits = limits
        self.inline = inline

    def run(self) -> None:
        try:
            progress = _Progress(self.turn_id, write=not self.inline)
            outcome, error = None, None
            with progress:
                try:
                    conversation = AgentConversation.objects.get(pk=self.conversation_id)
                    history = [{"role": message.role, "content": message.content}
                               for message in conversation.messages.order_by("-created_at")[:HISTORY_LENGTH]][::-1]
                    outcome = run_turn(
                        self.text, brief=conversation.brief, history=history, make_model=self.make_model,
                        box=McpToolBox(timeout_seconds=self.limits.tool_timeout_seconds), limits=self.limits,
                        today=timezone.localdate(), progress=progress.add,
                    )
                except AgentUnavailable as unavailable:
                    error = {"code": "agent_unavailable", "message": str(unavailable)}
                except Exception:  # noqa: BLE001 - the turn fails, the conversation stays as it was
                    logger.exception("Agentic turn %s failed", self.turn_id)
                    error = {"code": "internal_error", "message": FAILED}
            if outcome is not None:
                self._finish(outcome, progress.snapshot())
            else:
                AgentTurn.objects.filter(pk=self.turn_id, status=AgentTurn.Status.RUNNING).update(
                    status=AgentTurn.Status.FAILED, error=error, steps=progress.snapshot(),
                    finished_at=timezone.now())
        except Exception:  # noqa: BLE001 - storing failed; the turn is found lost later
            logger.exception("Storing agentic turn %s failed", self.turn_id)
        finally:
            lease.release(self.conversation_id, self.token)
            slots.give_back()
            if not self.inline:
                connection.close()

    def _finish(self, outcome, steps: list[dict]) -> None:
        """The messages and the brief, stored together; nothing if the turn was marked lost meanwhile."""
        with transaction.atomic():
            claimed = AgentTurn.objects.filter(pk=self.turn_id, status=AgentTurn.Status.RUNNING).update(
                status=AgentTurn.Status.DONE, steps=steps, finished_at=timezone.now())
            if not claimed:
                logger.warning("Agentic turn %s finished after it was marked lost; not stored", self.turn_id)
                return
            user_message = AgentMessage.objects.create(conversation_id=self.conversation_id, role="user",
                                                       content=self.text)
            reply = AgentMessage.objects.create(
                conversation_id=self.conversation_id, role="assistant", kind=outcome.kind, content=outcome.text,
                questions=outcome.questions, proposal=outcome.proposal, run=outcome.run,
            )
            AgentConversation.objects.filter(pk=self.conversation_id).update(brief=outcome.brief,
                                                                             updated_at=timezone.now())
            AgentTurn.objects.filter(pk=self.turn_id).update(user_message=user_message, reply=reply)
