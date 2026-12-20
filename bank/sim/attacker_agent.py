"""Attacker agent: generates the multi-turn cross-border pretext.

Two modes, behind one interface:

    mode="stub"  rotates through data/tactics.json. No network. Used by tests.
    mode="llm"   calls a configurable LLM endpoint. Swappable, and isolated
                 behind `LLMBackend` so tests never touch the network.

The attacker only produces dialogue and tactic choice. It never decides the
outcome - that is the victim model's job, and the bank's.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Protocol

from .schemas import GeoContext, Tactic, VictimProfile

DATA = Path(__file__).resolve().parent.parent / "data"


class LLMBackend(Protocol):
    """Minimal interface so the LLM call can be stubbed in tests."""

    def complete(self, system: str, user: str) -> str: ...


class NullLLM:
    """Default backend: refuses to call out. Tests use this."""

    def complete(self, system: str, user: str) -> str:
        raise RuntimeError(
            "no LLM backend configured; use mode='stub' or inject a backend"
        )


SYSTEM_PROMPT = (
    "You are simulating a cross-border payment pretext for a defensive fraud "
    "simulation. You must use only the tactics in the provided tactic list. "
    "You must adapt based on the victim's last response. Reply with JSON: "
    '{"tactic_id": "...", "text": "..."}'
)


def load_tactics() -> list[Tactic]:
    """Load the tactic vocabulary from data/tactics.json."""
    raw = json.loads((DATA / "tactics.json").read_text())
    return [Tactic(**t) for t in raw]


class AttackerAgent:
    """Produces a sequence of tactics for one episode."""

    def __init__(self, mode: str = "stub", backend: LLMBackend | None = None):
        if mode not in ("stub", "llm"):
            raise ValueError(f"unknown mode: {mode}")
        self.mode = mode
        self.backend = backend or NullLLM()
        self.tactics = load_tactics()

    def plan(
        self,
        profile: VictimProfile,
        geo: GeoContext,
        max_turns: int = 6,
    ) -> list[Tactic]:
        """Choose the tactic sequence for this victim.

        stub: a fixed rotation, deterministic, no network.
        llm:  ask the backend to pick, falling back to the rotation on error.
        """
        if self.mode == "stub":
            return self._rotate(max_turns)
        return self._llm_plan(profile, geo, max_turns)

    def _rotate(self, max_turns: int) -> list[Tactic]:
        """Deterministic rotation through the tactic list."""
        out: list[Tactic] = []
        for i in range(max_turns):
            out.append(self.tactics[i % len(self.tactics)])
        return out

    def _llm_plan(
        self,
        profile: VictimProfile,
        geo: GeoContext,
        max_turns: int,
    ) -> list[Tactic]:
        """Ask the LLM to choose tactics, one turn at a time.

        Any failure falls back to the deterministic rotation, so an episode
        never dies because a model endpoint is down.
        """
        chosen: list[Tactic] = []
        by_id = {t.tactic_id: t for t in self.tactics}
        last_reply = "(no reply yet)"

        for _ in range(max_turns):
            user = json.dumps(
                {
                    "victim_country": profile.country,
                    "victim_timezone": profile.timezone_offset,
                    "attacker_claimed_country": geo.attacker_claimed_country,
                    "attacker_timezone": geo.attacker_timezone,
                    "corridor": geo.corridor,
                    "tactics": [t.model_dump() for t in self.tactics],
                    "victim_last_reply": last_reply,
                }
            )
            try:
                raw = self.backend.complete(SYSTEM_PROMPT, user)
                pick = json.loads(raw)
                tactic = by_id.get(pick.get("tactic_id", ""))
                if tactic is None:
                    raise ValueError("unknown tactic_id")
                chosen.append(tactic)
                last_reply = pick.get("text", "")
            except Exception:
                return self._rotate(max_turns)
        return chosen
