"""Verified tool results of one turn, under short ids the model can refer to.

Every result a tool returns is stored here with its source before the model
sees it; the model gets an id (F1, P2, L1, …) and a compact view. When the
model chooses, it names ids, and the proposal is built from what is stored
under them (agentic/proposal.py). A price, time or place the model writes
itself never gets into the proposal.
"""

import threading
from collections import Counter
from dataclasses import dataclass, field

PREFIXES = {"location": "L", "flight": "F", "place": "P", "transit": "T", "taxi": "X", "trip": "R"}


@dataclass
class Entry:
    id: str
    kind: str
    data: dict
    source: str | list | None = None
    is_estimate: bool = False
    demo: bool = False


@dataclass
class Registry:
    entries: dict[str, Entry] = field(default_factory=dict)
    #: Services that did not answer: [{"tool", "message"}].
    failures: list[dict] = field(default_factory=list)
    #: Searches that answered "nothing found": [{"tool", "detail"}].
    empty: list[dict] = field(default_factory=list)
    _count: Counter = field(default_factory=Counter)
    # The model may call several tools at once; LangGraph runs them in threads.
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, kind: str, data: dict, *, source=None, is_estimate: bool = False, demo: bool = False) -> str:
        with self._lock:
            self._count[kind] += 1
            entry_id = f"{PREFIXES[kind]}{self._count[kind]}"
            self.entries[entry_id] = Entry(entry_id, kind, data, source, is_estimate, demo)
        return entry_id

    def get(self, entry_id: str | None, *kinds: str) -> Entry | None:
        entry = self.entries.get(str(entry_id or "").strip().upper())
        if entry is None or (kinds and entry.kind not in kinds):
            return None
        return entry

    def of_kind(self, *kinds: str) -> list[Entry]:
        with self._lock:
            return [entry for entry in self.entries.values() if entry.kind in kinds]

    def point(self, entry_id: str | None) -> dict | None:
        """The coordinates of a location or a place, as the planner takes them."""
        entry = self.get(entry_id, "location", "place")
        if entry is None:
            return None
        if entry.kind == "place":
            coordinates = entry.data.get("coordinates") or {}
            return {"latitude": coordinates.get("latitude"), "longitude": coordinates.get("longitude"),
                    "label": entry.data.get("address") or entry.data.get("name")}
        return {"latitude": entry.data["latitude"], "longitude": entry.data["longitude"], "label": entry.data["label"]}

    def failed(self, tool: str, message: str | None) -> None:
        self.failures.append({"tool": tool, "message": message or "Der Dienst hat nicht geantwortet."})
