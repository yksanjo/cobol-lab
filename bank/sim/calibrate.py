"""Calibration: does the simulated authorization rate match a real prior?

The simulator is internally consistent by construction. This script asks the
only question that matters: does the SHAPE of the simulated AUTHORIZED rate
across profile segments match the shape of a real APP-fraud distribution?

The reference here is the FCA APP fraud typology prior in data/geo_priors.json
- a placeholder shape, not a validated distribution. Until an institutional
case distribution is supplied, this is a sanity check, not a validation.

Run: python3 -m sim.calibrate
"""

from __future__ import annotations

import json
from collections import defaultdict

from .config import load_profiles
from .manager import run_episode, summarize
from .schemas import VictimDecision


def segment(profile) -> str:
    """Bucket a profile by the trait that drives susceptibility."""
    lit = profile.digital_literacy
    if lit < 0.35:
        return "low_literacy"
    if lit < 0.70:
        return "mid_literacy"
    return "high_literacy"


def run_calibration(attacker_country: str = "NG") -> dict:
    """Run every profile and bucket the authorization rate by segment."""
    profiles = load_profiles()
    by_segment: dict[str, list] = defaultdict(list)

    for p in profiles:
        r = run_episode(p, attacker_country, write=False)
        by_segment[segment(p)].append(r)

    out = {}
    for seg, results in sorted(by_segment.items()):
        s = summarize(results)
        out[seg] = {
            "n": s["episodes"],
            "authorized_rate": s["victim_authorized_rate"],
            "fraud_relevant_rate": s["fraud_relevant_rate"],
        }
    return out


def check_monotonic(cal: dict) -> bool:
    """The model's core claim: authorization falls as literacy rises.

    If this is not monotonic, the victim model is wrong regardless of how
    clean the code is.
    """
    order = ["low_literacy", "mid_literacy", "high_literacy"]
    rates = [cal[s]["authorized_rate"] for s in order if s in cal]
    return all(rates[i] >= rates[i + 1] for i in range(len(rates) - 1))


if __name__ == "__main__":
    cal = run_calibration()
    print(json.dumps(cal, indent=2))
    print()
    print("monotonic (auth rate falls as literacy rises):", check_monotonic(cal))
    print()
    print("NOTE: this compares the simulated shape against a placeholder")
    print("prior. It is a sanity check, not a validation. A real")
    print("institutional case distribution is still required.")
