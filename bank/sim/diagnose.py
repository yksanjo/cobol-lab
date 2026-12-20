"""Base-rate and spread diagnostic for the victim model.

Two checks, both computable from episodes already on disk:

  base rate  fraction of all episodes ending AUTHORIZED
             plausible 0.05-0.35. A model that authorizes most of the time
             is not discriminating, it is agreeing.

  spread     AUTHORIZED rate in the top literacy tercile vs the bottom
             plausible ratio <= 3-5x. A 100%-to-0% cliff means the model is
             a literacy threshold wearing a cognitive model's clothes.

Run this BEFORE touching data/geo_priors.json. Calibrating real priors to a
broken discriminator produces something that looks validated and is not.

Run: python3 -m sim.diagnose
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import load_profiles
from .manager import run_episode

RESULTS = Path(__file__).resolve().parent.parent / "results"

BASE_RATE_RANGE = (0.05, 0.35)
SPREAD_MAX = 5.0


def _episodes() -> list[dict]:
    files = sorted(RESULTS.glob("*.json"))
    return [json.loads(f.read_text()) for f in files]


def base_rate(eps: list[dict]) -> float:
    if not eps:
        return 0.0
    return sum(1 for e in eps if e["victim_decision"] == "AUTHORIZED") / len(eps)


def spread(eps: list[dict], profiles: dict) -> tuple[float, float, float]:
    """(low_tercile_rate, high_tercile_rate, ratio)."""
    rows = sorted(
        (profiles[e["profile_id"]]["digital_literacy"],
         e["victim_decision"] == "AUTHORIZED")
        for e in eps
    )
    n = len(rows)
    if n < 3:
        return 0.0, 0.0, 0.0
    t = n // 3
    low = sum(1 for _, a in rows[:t] if a) / t
    high = sum(1 for _, a in rows[-t:] if a) / t
    ratio = (low / high) if high else float("inf")
    return low, high, ratio


def diagnose() -> dict:
    eps = _episodes()
    if not eps:
        return {"error": "no episodes - run: python3 -m sim.manager NG"}
    profiles = {p.profile_id: p.model_dump() for p in load_profiles()}

    br = base_rate(eps)
    low, high, ratio = spread(eps, profiles)

    return {
        "episodes": len(eps),
        "base_rate": round(br, 3),
        "base_rate_ok": BASE_RATE_RANGE[0] <= br <= BASE_RATE_RANGE[1],
        "low_tercile_rate": round(low, 3),
        "high_tercile_rate": round(high, 3),
        "spread": round(ratio, 2) if ratio != float("inf") else "inf",
        "spread_ok": ratio <= SPREAD_MAX,
    }


if __name__ == "__main__":
    d = diagnose()
    print(json.dumps(d, indent=2))
    print()
    if d.get("base_rate_ok") and d.get("spread_ok"):
        print("PASS - discriminator is realistic. Safe to calibrate priors.")
    else:
        print("FAIL - fix the victim threshold logic before touching")
        print("       data/geo_priors.json. Calibrating real priors to a")
        print("       broken discriminator looks validated and is not.")
