"""The tools of the Main-Agent, read from an MCP server (mcp-server/).

The backend is the MCP client: it asks the server which tools exist
(`tools/list`), hands them to the LLM, and runs the calls the LLM asks for
(`tools/call`). The server speaks MCP over streamable HTTP in its stateless
form: every request is a JSON-RPC message in a POST, the answer is JSON.

Only that small part of the protocol is implemented here, with the standard
library, so the backend needs no further dependency. The server itself uses
the official MCP SDK; any other MCP client can talk to it as well.
"""

import json
import logging
import threading
import urllib.error
import urllib.request

from django.conf import settings

from llm import Tool

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"


class ToolError(Exception):
    """The tool server did not answer, or not in the agreed format."""


class McpToolBox:
    def __init__(self, url: str | None = None, timeout_seconds: float | None = None, opener=None):
        self._url = url or settings.MCP_SERVER_URL
        self._timeout = timeout_seconds or settings.MCP_TIMEOUT_SECONDS
        # `opener(request, timeout) -> response`; tests pass a fake.
        self._open = opener or urllib.request.urlopen
        self._session: str | None = None
        self._ready = False
        self._next_id = 0
        # The agentic mode calls tools from several threads at once (parallel tool calls):
        # the handshake runs once and every request gets its own id. The requests themselves run in parallel.
        self._lock = threading.Lock()
        self._id_lock = threading.Lock()

    def tools(self) -> list[Tool]:
        """The tools the server offers, with the schema of their arguments."""
        listed = self._rpc("tools/list").get("tools")
        if not isinstance(listed, list):
            raise ToolError("The tool server sent no list of tools.")
        return [
            Tool(
                name=str(item["name"]),
                description=str(item.get("description") or ""),
                parameters=item.get("inputSchema") or {"type": "object", "properties": {}},
            )
            for item in listed if isinstance(item, dict) and item.get("name")
        ]

    def call(self, name: str, args: dict) -> dict:
        """Run one tool; its answer as a dict."""
        answer = self._rpc("tools/call", {"name": name, "arguments": args})
        structured = answer.get("structuredContent")
        if isinstance(structured, dict):
            # Some servers wrap a plain return value as {"result": …}.
            inner = structured.get("result")
            return inner if isinstance(inner, dict) and len(structured) == 1 else structured
        for part in answer.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                try:
                    value = json.loads(part.get("text") or "")
                except ValueError:
                    value = None
                if isinstance(value, dict):
                    return value
                if answer.get("isError"):
                    return {"status": "error", "message": str(part.get("text"))[:300]}
        raise ToolError(f"The tool {name} answered without usable content.")

    # -- the protocol ----------------------------------------------------------

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            if not self._ready:
                self._ready = True
                self._send("initialize", {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "traveller-backend", "version": "0.1"},
                })
                self._send("notifications/initialized", None, notification=True)
        return self._send(method, params)

    def _send(self, method: str, params: dict | None, *, notification: bool = False) -> dict:
        message: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            with self._id_lock:
                self._next_id += 1
                message["id"] = self._next_id
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        request = urllib.request.Request(
            self._url, data=json.dumps(message).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with self._open(request, timeout=self._timeout) as response:
                session = response.headers.get("Mcp-Session-Id") if hasattr(response, "headers") else None
                kind = (response.headers.get("Content-Type") or "") if hasattr(response, "headers") else ""
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            logger.warning("Tool server rejected %s with %s", method, error.code)
            raise ToolError(f"The tool server answered with {error.code}.") from None
        except OSError as error:
            logger.warning("Tool server unreachable (%s): %s", method, type(error).__name__)
            raise ToolError("The tool server could not be reached.") from None
        if session:
            self._session = session
        if notification:
            return {}
        answer = _message(payload, "text/event-stream" in kind)
        if not isinstance(answer, dict):
            raise ToolError("The tool server did not answer with a JSON-RPC message.")
        if answer.get("error"):
            logger.warning("Tool server error for %s: %s", method, str(answer["error"])[:200])
            raise ToolError("The tool server reported an error.")
        result = answer.get("result")
        if not isinstance(result, dict):
            raise ToolError("The tool server answered without a result.")
        return result


def _message(payload: str, event_stream: bool):
    """The JSON-RPC message of an answer: plain JSON, or the last `data:` line of an event stream."""
    if event_stream:
        lines = [line[5:].strip() for line in payload.splitlines() if line.startswith("data:")]
        payload = lines[-1] if lines else ""
    try:
        return json.loads(payload)
    except ValueError:
        return None
