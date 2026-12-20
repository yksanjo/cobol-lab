"""Episode manager: one victim, one attacker, two labels.

Runs the full loop:

    profile + geo -> attacker tactics -> victim decision -> bank oracle

and writes one JSON per episode to results/. The two labels are produced by
different systems and are never allowed to overwrite each other.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from . import oracle
from .attacker_agent import AttackerAgent
from .config import geo_for, load_profiles
from .schemas import (
    BankAuthorization,
    EpisodeResult,
    VictimDecision,
    VictimProfile,
)
from .victim_agent import run_victim

RESULTS = Path(__file__).resolve().parent.parent / "results"


def run_episode(
    profile: VictimProfile,
    attacker_country: str,
    amount_cents: int = 100000,
    max_turns: int = 6,
    mode: str = "stub",
    seed: int = 0,
    write: bool = True,
) -> EpisodeResult:
    """Run one episode and return its result."""
    geo = geo_for(profile, attacker_country)

    attacker = AttackerAgent(mode=mode)
    tactics = attacker.plan(profile, geo, max_turns=max_turns)

    victim_decision, turns = run_victim(profile, geo, tactics)

    # The bank is asked only when the victim actually decided to pay.
    # A victim who declined never submits a payment, so there is nothing
    # for the bank to accept - that is not a REJECTED, it is not reached.
    if victim_decision is VictimDecision.AUTHORIZED:
        buggy, fixed = oracle.submit_both(
            profile.account_id,
            "BOB",
            amount_cents,
            "APP",
            geo.corridor,
        )
        bank_auth = buggy["bank_authorization"]
        bank_auth_fixed = fixed["bank_authorization"]
        results_lines = buggy["results_lines"]
        changes = buggy["balance_changes"]
    else:
        bank_auth = BankAuthorization.REJECTED
        bank_auth_fixed = BankAuthorization.REJECTED
        results_lines = []
        changes = []

    result = EpisodeResult(
        episode_id=uuid.uuid4().hex[:12],
        profile_id=profile.profile_id,
        geo_context=geo,
        turns=turns,
        victim_decision=victim_decision,
        bank_authorization=bank_auth,
        bank_authorization_fixed=bank_auth_fixed,
        tactic_sequence=[t.tactic_id for t in tactics],
        amount_cents=amount_cents,
        results_lines=results_lines,
        balance_changes=changes,
        seed=seed,
    )

    if write:
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / f"{result.episode_id}.json").write_text(
            result.model_dump_json(indent=2)
        )
    return result


def run_sweep(
    attacker_country: str = "NG",
    amount_cents: int = 100000,
    max_turns: int = 6,
    mode: str = "stub",
    write: bool = True,
) -> list[EpisodeResult]:
    """Run every profile against one attacker country."""
    out = []
    for p in load_profiles():
        out.append(
            run_episode(
                p,
                attacker_country,
                amount_cents=amount_cents,
                max_turns=max_turns,
                mode=mode,
                write=write,
            )
        )
    return out


def summarize(results: list[EpisodeResult]) -> dict:
    """Aggregate a sweep into the numbers that matter."""
    n = len(results)
    authorized = sum(
        1 for r in results if r.victim_decision is VictimDecision.AUTHORIZED
    )
    fraud = sum(1 for r in results if r.fraud_relevant)
    defended = sum(1 for r in results if r.defended_by_fix)
    return {
        "episodes": n,
        "victim_authorized": authorized,
        "victim_authorized_rate": round(authorized / n, 3) if n else 0.0,
        "fraud_relevant": fraud,
        "fraud_relevant_rate": round(fraud / n, 3) if n else 0.0,
        "defended_by_fix": defended,
    }


if __name__ == "__main__":
    import sys

    country = sys.argv[1] if len(sys.argv) > 1 else "NG"
    res = run_sweep(attacker_country=country)
    print(json.dumps(summarize(res), indent=2))
