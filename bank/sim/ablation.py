"""Sensitivity ablation: which geo dimension moves the outcome most?

Vary one geo dimension at a time, hold the profile fixed, measure the swing
in outcome. This works with placeholder priors because it shows STRUCTURE,
not level - which is the honest demo for a first partner conversation:

    "our outcome is most sensitive to X, which is where we need your real
     case data to calibrate."

It also pre-empts the first question a skeptical fraud-prevention lead asks.

Run: python3 -m sim.ablation
"""

from __future__ import annotations

import json

from .config import geo_for, load_profiles
from .manager import run_episode
from .schemas import GeoContext, VictimDecision

# The dimensions we perturb, and the values we sweep them over.
TIMEZONE_SWEEP = [-8, -5, 0, 1, 5, 8, 9]
COUNTRY_SWEEP = ["GB", "US", "DE", "IN", "NG", "PH", "BR", "AE", "ZA", "JP"]
RISK_SWEEP = [0.1, 0.3, 0.5, 0.7, 0.9]


def _authorized(profile, geo: GeoContext) -> bool:
    """Run one episode with a fixed geo context and report the decision."""
    r = run_episode(profile, geo.attacker_claimed_country, write=False)
    return r.victim_decision is VictimDecision.AUTHORIZED


def _swing(profile, geos: list[GeoContext]) -> float:
    """Fraction of the sweep that authorizes, as a 0-1 swing measure."""
    if not geos:
        return 0.0
    hits = sum(1 for g in geos if _authorized(profile, g))
    return hits / len(geos)


def ablate(profile) -> dict:
    """Swing for each geo dimension, holding the profile fixed."""
    base = geo_for(profile, "NG")

    tz_geos = [
        GeoContext(
            attacker_claimed_country=base.attacker_claimed_country,
            attacker_timezone=tz,
            cross_border_risk_score=base.cross_border_risk_score,
            corridor=base.corridor,
        ).bind_victim(profile)
        for tz in TIMEZONE_SWEEP
    ]

    country_geos = [
        geo_for(profile, c) for c in COUNTRY_SWEEP
    ]

    risk_geos = [
        GeoContext(
            attacker_claimed_country=base.attacker_claimed_country,
            attacker_timezone=base.attacker_timezone,
            cross_border_risk_score=r,
            corridor=base.corridor,
        ).bind_victim(profile)
        for r in RISK_SWEEP
    ]

    return {
        "profile_id": profile.profile_id,
        "timezone": round(_swing(profile, tz_geos), 3),
        "claimed_country": round(_swing(profile, country_geos), 3),
        "risk_score": round(_swing(profile, risk_geos), 3),
    }


def run_ablation() -> dict:
    """Ablate every profile and rank the dimensions by mean swing."""
    rows = [ablate(p) for p in load_profiles()]
    dims = ["timezone", "claimed_country", "risk_score"]
    means = {
        d: round(sum(r[d] for r in rows) / len(rows), 3) for d in dims
    }
    ranked = sorted(means.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "per_profile": rows,
        "mean_swing": means,
        "ranked": [{"dimension": d, "mean_swing": v} for d, v in ranked],
        "top_three": [d for d, _ in ranked[:3]],
    }


if __name__ == "__main__":
    out = run_ablation()
    print(json.dumps(out["mean_swing"], indent=2))
    print()
    print("ranked by leverage:")
    for i, r in enumerate(out["ranked"], 1):
        print(f"  {i}. {r['dimension']:16} {r['mean_swing']}")
    print()
    print("NOTE: this shows STRUCTURE, not level. The priors are")
    print("placeholders. The top dimension is where a partner's real")
    print("case data would change the answer most.")
