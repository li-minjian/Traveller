"""Share a turn's remaining time across its outbound requests."""

import time
from contextlib import contextmanager
from contextvars import ContextVar

_deadline = ContextVar("agent_turn_deadline", default=None)


@contextmanager
def turn_budget(seconds: float):
    token = _deadline.set(time.monotonic() + seconds if seconds > 0 else None)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining_timeout(configured: float) -> float:
    deadline = _deadline.get()
    if deadline is None:
        return configured
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("The travel planning turn ran out of time.")
    return min(configured, remaining)
