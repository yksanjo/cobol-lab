"""Provenance check: which parameters are sourced, which are placeholders?

The point of this module is to keep the gaps VISIBLE. A placeholder that
quietly becomes a claim is the failure mode this guards against.

Run: python3 -m sim.provenance
"""

from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

SOURCED = "SOURCED"
UNSOURCED = "UNSOURCED"
MISSING = "MISSING"


def _load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def audit() -> dict:
    """Summarise provenance status across both data files."""
    geo = _load("geo_priors.json")
    prof = _load("victim_profiles.json")

    def tally(records: list[dict]) -> dict:
        counts: dict[str, int] = {}
        for rec in records:
            for field, meta in rec.get("provenance", {}).items():
                status = meta.get("status", UNSOURCED)
                counts[status] = counts.get(status, 0) + 1
        return counts

    geo_counts = tally(geo)
    prof_counts = tally(prof)

    # a field is only sourced if EVERY record says so
    def field_status(records: list[dict], field: str) -> str:
        statuses = {
            rec.get("provenance", {}).get(field, {}).get("status", UNSOURCED)
            for rec in records
        }
        if statuses == {SOURCED}:
            return SOURCED
        if MISSING in statuses:
            return MISSING
        return UNSOURCED

    geo_fields = ["timezone_offset", "cross_border_fraud_risk",
                  "app_fraud_typology_prior"]
    prof_fields = ["timezone_offset", "big_five", "digital_literacy",
                   "income_band", "baseline_trust_threshold", "age_band"]

    return {
        "geo_priors": {
            "records": len(geo),
            "counts": geo_counts,
            "fields": {f: field_status(geo, f) for f in geo_fields},
        },
        "victim_profiles": {
            "records": len(prof),
            "counts": prof_counts,
            "fields": {f: field_status(prof, f) for f in prof_fields},
        },
        "sourced_fields": sum(
            1 for f in geo_fields if field_status(geo, f) == SOURCED
        ) + sum(
            1 for f in prof_fields if field_status(prof, f) == SOURCED
        ),
        "total_fields": len(geo_fields) + len(prof_fields),
    }


if __name__ == "__main__":
    a = audit()
    print(json.dumps(a, indent=2))
    print()
    print(f"sourced: {a['sourced_fields']} of {a['total_fields']} fields")
    print()
    print("UNSOURCED fields are placeholders, not facts. Do not state a")
    print("prediction from them. See data/PROVENANCE.md for the open items.")


# --- the composite --------------------------------------------------------
#
# No public dataset gives a direct "cross-border fraud rate by country".
# The field is decomposed into four sub-sources and re-derived. The weights
# are a JUDGMENT, not a measurement - recorded here so a reviewer can
# disagree explicitly. See data/PROVENANCE.md.

COMPOSITE_WEIGHTS = {
    "basel_aml": 0.40,      # 0-10 -> 0-1, per-country, ~200 jurisdictions
    "gasa_exposure": 0.30,  # share of adults who encountered a scam
    "gasa_avg_loss": 0.20,  # severity, skewed by large investment scams
    "fatf_status": 0.10,    # black=1, grey=0.5, none=0
}

FATF_SCORE = {"black": 1.0, "grey": 0.5, "none": 0.0}


def normalize_basel(score: float) -> float:
    """Basel AML score 0-10 -> 0-1. Higher score = higher risk."""
    return max(0.0, min(1.0, score / 10.0))


def composite_risk(record: dict) -> float | None:
    """Compute cross_border_fraud_risk from its sub-sources.

    Returns None if any sub-source is missing - a partial composite would be
    a number that looks computed but is not comparable across countries.
    """
    prov = record.get("provenance", {})
    basel = prov.get("basel_aml", {})
    gasa = prov.get("gasa", {})
    fatf = prov.get("fatf", {})

    if basel.get("status") != SOURCED:
        return None
    if gasa.get("status") != SOURCED:
        return None
    if fatf.get("status") != SOURCED:
        return None

    return (
        COMPOSITE_WEIGHTS["basel_aml"] * normalize_basel(basel["score"])
        + COMPOSITE_WEIGHTS["gasa_exposure"] * gasa["exposure"]
        + COMPOSITE_WEIGHTS["gasa_avg_loss"] * gasa["avg_loss"]
        + COMPOSITE_WEIGHTS["fatf_status"] * FATF_SCORE.get(fatf["status_value"], 0.0)
    )


def composite_status() -> dict:
    """How many countries can actually be computed?"""
    geo = _load("geo_priors.json")
    computable = [r["country_code"] for r in geo if composite_risk(r) is not None]
    return {
        "countries": len(geo),
        "computable": len(computable),
        "computable_codes": computable,
        "weights": COMPOSITE_WEIGHTS,
        "note": ("composite is a proxy, not a direct measure. "
                 "cross_border_fraud_risk stays a placeholder until all "
                 "four sub-sources land for a country."),
    }
