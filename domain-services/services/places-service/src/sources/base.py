"""What all sources share: the HTTP call and the errors.

Every source is asked over plain HTTPS with a GET and answers with JSON. No
source needs a key or an account. `Transport` is the one function that talks
to the network; tests replace it with recorded answers.
"""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class SourceError(Exception):
    """A source did not answer, or not in the form it documents."""

    code = "source_unavailable"

    def __init__(self, source: str, message: str):
        super().__init__(message)
        self.source = source
        self.message = message


class SourceTimeout(SourceError):
    code = "timeout"


class SourceRateLimited(SourceError):
    code = "rate_limited"


class InvalidSourceResponse(SourceError):
    code = "invalid_source_response"


#: (url, params, headers, timeout_seconds) -> parsed JSON; replaced in tests.
Transport = Callable[[str, Sequence[tuple[str, str]], Mapping[str, str], float], Awaitable[Any]]


async def urllib_transport(
    url: str, params: Sequence[tuple[str, str]], headers: Mapping[str, str], timeout: float
) -> Any:
    return await asyncio.to_thread(_get, url, params, headers, timeout)


def _get(url: str, params: Sequence[tuple[str, str]], headers: Mapping[str, str], timeout: float) -> Any:
    request = Request(f"{url}?{urlencode(list(params))}", headers={"Accept": "application/json", **headers})
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URLs
        return json.loads(response.read().decode("utf-8"))


class Source:
    """Base of the four sources: one guarded request."""

    source_id = "source"

    def __init__(self, user_agent: str, *, transport: Transport = urllib_transport, timeout_seconds: float = 6.0):
        self._headers = {"User-Agent": user_agent}
        self._transport = transport
        self._timeout = timeout_seconds

    async def _json(self, url: str, params: Sequence[tuple[str, str]]) -> Any:
        try:
            return await self._transport(url, params, self._headers, self._timeout)
        except HTTPError as exc:
            if exc.code == 429:
                raise SourceRateLimited(self.source_id, f"{self.source_id}: rate limit reached.") from exc
            raise SourceError(self.source_id, f"{self.source_id}: answered with HTTP {exc.code}.") from exc
        except (TimeoutError, socket.timeout) as exc:
            raise SourceTimeout(self.source_id, f"{self.source_id}: no answer in time.") from exc
        except (URLError, OSError) as exc:
            raise SourceError(self.source_id, f"{self.source_id}: could not be reached.") from exc
        except ValueError as exc:
            raise InvalidSourceResponse(self.source_id, f"{self.source_id}: the answer is not JSON.") from exc

    def _invalid(self, error: Exception) -> InvalidSourceResponse:
        return InvalidSourceResponse(
            self.source_id, f"{self.source_id}: unexpected answer ({type(error).__name__})."
        )
