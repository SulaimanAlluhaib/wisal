"""Per-call state and the event log. Every decision is an event, so every behaviour can be checked afterwards."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field


@dataclass
class CallState:
    ctx: dict
    turns: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    closing: bool = False
    hanging_up: bool = False
    closing_attempts: int = 0
    placeholder_rescues: int = 0
    stall_nudges: int = 0
    offer_updates: int = 0
    last_activity: float = field(default_factory=time.monotonic)
    _sent_turns: int = 0
    _sent_events: int = 0

    @property
    def call_id(self) -> str:
        return self.ctx["call_id"]

    def event(self, kind: str, **data) -> None:
        self.events.append({"type": kind, "t": round(time.time(), 2), **data})

    def add_turn(self, who: str, text: str) -> int | None:
        text = (text or "").strip()
        if not text:
            return None
        self.turns.append({"who": who, "text": text, "t": round(time.time(), 2)})
        self.last_activity = time.monotonic()
        return len(self.turns) - 1

    def mark_active(self) -> None:
        self.last_activity = time.monotonic()

    def unsent(self) -> tuple[list[dict], list[dict]]:
        turns, events = self.turns[self._sent_turns:], self.events[self._sent_events:]
        self._sent_turns, self._sent_events = len(self.turns), len(self.events)
        return turns, events

    def put_back(self, turns: int, events: int) -> None:
        self._sent_turns -= turns
        self._sent_events -= events
