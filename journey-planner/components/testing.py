"""Fakes shared by the component tests. No network, no Django."""

import datetime

BERLIN_TZ = datetime.timezone(datetime.timedelta(hours=1))


def answers(value):
    """A fake HTTP GET `opener(url, headers, timeout)` that returns `value` (or raises it) and records the URL."""
    calls = []

    def opener(url, headers, timeout):
        calls.append({"url": url, "headers": headers, "timeout": timeout})
        if isinstance(value, Exception):
            raise value
        return value

    opener.calls = calls
    return opener


def posts(status, body):
    """A fake HTTP POST `opener(url, payload, timeout) -> (status, body)` that records what was sent."""
    calls = []

    def opener(url, payload, timeout):
        calls.append({"url": url, "payload": payload, "timeout": timeout})
        return status, body

    opener.calls = calls
    return opener
