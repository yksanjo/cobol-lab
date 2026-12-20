"""Load the data anchors: geo priors and victim profiles."""

from __future__ import annotations

import json
from pathlib import Path

from .schemas import GeoContext, VictimProfile

DATA = Path(__file__).resolve().parent.parent / "data"


def load_geo_priors() -> dict[str, dict]:
    """Country code -> prior record."""
    raw = json.loads((DATA / "geo_priors.json").read_text())
    return {r["country_code"]: r for r in raw}


def load_profiles() -> list[VictimProfile]:
    """The 20 synthetic victim profiles."""
    raw = json.loads((DATA / "victim_profiles.json").read_text())
    return [VictimProfile(**p) for p in raw]


def geo_for(profile: VictimProfile, attacker_country: str) -> GeoContext:
    """Build the geo context for a victim/attacker pair.

    The attacker's claimed timezone is taken from the geo priors for the
    country they claim to be in. A mismatch against the victim's own
    timezone is the tell the victim model reacts to.
    """
    priors = load_geo_priors()
    a = priors.get(attacker_country.upper(), {})
    return GeoContext(
        attacker_claimed_country=attacker_country.upper(),
        attacker_timezone=a.get("timezone_offset", 0),
        cross_border_risk_score=a.get("cross_border_fraud_risk", 0.5),
        corridor=f"{profile.country}>{attacker_country.upper()} ",
    ).bind_victim(profile)
