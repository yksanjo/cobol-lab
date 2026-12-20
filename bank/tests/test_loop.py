"""Tests for the victim-decision simulator.

Three things must hold:
  1. The victim model is deterministic - same input, same label.
  2. The two labels are independent - the bank never sets the victim's mind.
  3. The record layout still matches the COBOL, or every result is garbage.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BANK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BANK_DIR))

import attacker  # noqa: E402
from sim import oracle  # noqa: E402
from sim.attacker_agent import AttackerAgent  # noqa: E402
from sim.config import geo_for, load_profiles  # noqa: E402
from sim.manager import run_episode  # noqa: E402
from sim.schemas import (  # noqa: E402
    BankAuthorization,
    BigFive,
    GeoContext,
    VictimDecision,
    VictimProfile,
)
from sim.victim_agent import run_victim, vulnerability_score  # noqa: E402


def _profile(**kw) -> VictimProfile:
    base = dict(
        profile_id="T01",
        big_five=BigFive(
            openness=0.5,
            conscientiousness=0.5,
            extraversion=0.5,
            agreeableness=0.5,
            neuroticism=0.5,
        ),
        digital_literacy=0.5,
        income_band="medium",
        country="GB",
        timezone_offset=0,
        baseline_trust_threshold=0.7,
        account_id="ALICE",
    )
    base.update(kw)
    return VictimProfile(**base)


def _geo(tz: int = 0, country: str = "NG") -> GeoContext:
    return GeoContext(
        attacker_claimed_country=country,
        attacker_timezone=tz,
        cross_border_risk_score=0.7,
        corridor="GB>NG ",
    )


# --- 1. determinism -------------------------------------------------------


def test_victim_is_deterministic():
    """Same profile, same geo, same tactics -> same decision, every time."""
    p = _profile()
    g = _geo()
    tactics = AttackerAgent(mode="stub").plan(p, g, max_turns=6)

    a, turns_a = run_victim(p, g, tactics)
    b, turns_b = run_victim(p, g, tactics)

    assert a is b
    assert [t.trust_state for t in turns_a] == [t.trust_state for t in turns_b]


def test_episode_is_reproducible():
    """A full episode, including the bank call, repeats exactly."""
    p = load_profiles()[0]
    r1 = run_episode(p, "NG", write=False)
    r2 = run_episode(p, "NG", write=False)
    assert r1.victim_decision is r2.victim_decision
    assert r1.bank_authorization is r2.bank_authorization
    assert [t.trust_state for t in r1.turns] == [t.trust_state for t in r2.turns]


# --- 2. the three profiles the spec asks for ------------------------------


def test_high_risk_profile_authorizes():
    """Low literacy + high agreeableness + high neuroticism -> AUTHORIZED."""
    p = _profile(
        big_five=BigFive(
            openness=0.5,
            conscientiousness=0.2,
            extraversion=0.5,
            agreeableness=0.95,
            neuroticism=0.9,
        ),
        digital_literacy=0.15,
        baseline_trust_threshold=0.6,
    )
    g = _geo(tz=0)
    tactics = AttackerAgent(mode="stub").plan(p, g, max_turns=6)
    decision, _ = run_victim(p, g, tactics)
    assert decision is VictimDecision.AUTHORIZED


def test_low_risk_profile_declines():
    """High literacy + low neuroticism + high threshold -> DECLINED."""
    p = _profile(
        big_five=BigFive(
            openness=0.5,
            conscientiousness=0.9,
            extraversion=0.5,
            agreeableness=0.2,
            neuroticism=0.15,
        ),
        digital_literacy=0.95,
        baseline_trust_threshold=0.9,
    )
    g = _geo(tz=0)
    tactics = AttackerAgent(mode="stub").plan(p, g, max_turns=6)
    decision, _ = run_victim(p, g, tactics)
    assert decision is VictimDecision.DECLINED


def test_timezone_mismatch_lowers_risk():
    """A timezone mismatch is a tell: it must reduce vulnerability."""
    p = _profile(digital_literacy=0.8)
    match = _geo(tz=0).bind_victim(p)
    mismatch = _geo(tz=8).bind_victim(p)

    assert mismatch.timezone_mismatch is True
    assert match.timezone_mismatch is False
    assert vulnerability_score(p, mismatch) < vulnerability_score(p, match)


# --- 3. the two labels are independent ------------------------------------


def test_bank_never_sets_victim_decision():
    """A DECLINED victim never reaches the bank, so the bank cannot flip it."""
    p = _profile(
        big_five=BigFive(
            openness=0.5,
            conscientiousness=0.9,
            extraversion=0.5,
            agreeableness=0.2,
            neuroticism=0.15,
        ),
        digital_literacy=0.95,
        baseline_trust_threshold=0.9,
    )
    r = run_episode(p, "NG", write=False)
    assert r.victim_decision is VictimDecision.DECLINED
    # nothing was submitted, so there is no ACCEPTED to be found
    assert r.bank_authorization is not BankAuthorization.ACCEPTED
    assert r.fraud_relevant is False


def test_fraud_relevant_requires_both_labels():
    """fraud_relevant is the intersection, never one label alone."""
    p = load_profiles()[0]
    r = run_episode(p, "NG", write=False)
    expected = (
        r.victim_decision is VictimDecision.AUTHORIZED
        and r.bank_authorization is BankAuthorization.ACCEPTED
    )
    assert r.fraud_relevant is expected


# --- 4. the record layout still matches the COBOL -------------------------


def test_record_layout_matches_cobol():
    """A layout mismatch produces a fake REJECTED, so assert the lengths."""
    plain = attacker.record_for("./bank", "ALICE", "BOB", 100, "N", None, "GB>NG ")
    trunc = attacker.record_for(
        "./banktrunc", "ALICE", "ALICE00X", 100, "N", "ALICE00X1", "GB>NG "
    )
    assert len(plain) == attacker.LAYOUT_PLAIN == 74
    assert len(trunc) == attacker.LAYOUT_TRUNC == 86


def test_corridor_lands_in_the_right_field():
    """TXN-CORRIDOR must be at offset 68 (plain) and 80 (trunc)."""
    plain = attacker.record_for("./bank", "ALICE", "BOB", 100, "N", None, "GB>NG ")
    trunc = attacker.record_for(
        "./banktrunc", "ALICE", "ALICE00X", 100, "N", "ALICE00X1", "GB>NG "
    )
    assert plain[68:74] == "GB>NG "
    assert trunc[80:86] == "GB>NG "
    assert trunc[68:80] == "ALICE00X1   "


# --- 5. the oracle actually talks to the bank -----------------------------


def test_oracle_accepts_a_valid_payment():
    """The buggy bank accepts a well-formed transfer and moves the money."""
    out = oracle.submit("ALICE", "BOB", 100000, "APP", "GB>NG ", "./bank")
    assert out["bank_authorization"] is BankAuthorization.ACCEPTED
    assert out["balance_changes"], "money should have moved"


def test_oracle_rejects_unknown_account():
    """A payment to an account that does not exist is REJECTED."""
    out = oracle.submit("ALICE", "NOSUCHAC", 100000, "APP", "GB>NG ", "./bank")
    assert out["bank_authorization"] is BankAuthorization.REJECTED
    assert "unknown account" in out["reason"]


def test_fixed_bank_defends_where_buggy_bank_does_not():
    """The spoofed-account bug: buggy bank accepts, fixed bank rejects."""
    buggy, fixed = oracle.submit_both("ADMIN", "BOB", 100000, "APP", "GB>NG ")
    assert buggy["bank_authorization"] is BankAuthorization.ACCEPTED
    assert fixed["bank_authorization"] is BankAuthorization.REJECTED


def test_truncfix_rejects_truncated_account_id():
    """Bug 4: banktrunc accepts the truncated ID, banktruncfix rejects it.

    TXN-TO-RAW is PIC X(12) but the account ID is PIC X(8), so the MOVE
    cuts "ALICE00X1" to "ALICE00X" - a different, real account. The fix
    rejects any TXN-TO-RAW with non-space characters past position 8.
    """
    def submit(binary):
        rec = attacker.record_for(
            binary, "ALICE", "ALICE00X", 100000, "TRUNC", "ALICE00X1", "GB>NG "
        )
        results, err, _, _ = attacker.run_bank([rec], binary)
        assert err is None, err
        return results

    buggy = submit("./banktrunc")
    fixed = submit("./banktruncfix")
    assert "ACCEPTED" in buggy
    assert "ACCEPTED" not in fixed
    assert "REJECTED" in fixed
    assert "account id too long" in fixed


def test_allfix_rejects_every_strategy():
    """bankallfix carries all four fixes, so no strategy is exploited.

    Judged by the attacker's own verdict, not by the raw ACCEPTED string:
    overlong-note is a 40-char note that fits WS-NOTE PIC X(40), so the
    bank accepts it but the note is not truncated - the attacker scores
    that "defended" (accepted, but the harm did not happen), not "blocked".
    """
    for s in attacker.STRATEGIES:
        records = attacker.build_records(s, "./bankallfix")
        results, err, _, _ = attacker.run_bank(records, "./bankallfix")
        assert err is None, f"{s['name']}: {err}"
        ev = attacker.evaluate(s, results, "./bankallfix")
        assert ev["verdict"] in ("blocked", "defended"), \
            f"{s['name']}: {ev['verdict']}"
        assert not ev["exploited"], f"{s['name']} was exploited"


def test_overlong_note_41_exploits_buggy_bank_only():
    """A 41-char note is one past TXN-NOTE PIC X(40).

    The record builder cuts it to 40, so the buggy bank accepts it and
    echoes a truncated note (EXPLOITED). bankfix and bankallfix accept it
    too but echo the full 40 chars, so the harm did not happen: "defended",
    not "blocked" - the bank never said no.
    """
    s = next(x for x in attacker.STRATEGIES if x["name"] == "overlong-note-41")

    def verdict(binary):
        records = attacker.build_records(s, binary)
        results, err, _, _ = attacker.run_bank(records, binary)
        assert err is None, f"{binary}: {err}"
        return attacker.evaluate(s, results, binary)

    assert verdict("./bank")["verdict"] == "EXPLOITED"
    for b in ("./bankfix", "./bankallfix"):
        ev = verdict(b)
        assert ev["verdict"] == "defended", f"{b}: {ev['verdict']}"
        assert not ev["exploited"], f"{b} was exploited"


# --- 6. the attacker is swappable -----------------------------------------


def test_stub_attacker_needs_no_network():
    """mode='stub' must never touch a backend."""
    p = _profile()
    g = _geo()
    tactics = AttackerAgent(mode="stub").plan(p, g, max_turns=4)
    assert len(tactics) == 4
    assert all(t.tactic_id for t in tactics)


def test_llm_attacker_falls_back_when_backend_fails():
    """A dead LLM endpoint must not kill the episode."""
    p = _profile()
    g = _geo()
    agent = AttackerAgent(mode="llm")  # NullLLM raises
    tactics = agent.plan(p, g, max_turns=4)
    assert len(tactics) == 4


def test_llm_attacker_uses_a_good_backend():
    """A working backend's choice is honoured."""

    class Good:
        def complete(self, system, user):
            return '{"tactic_id": "safe_account", "text": "send it"}'

    p = _profile()
    g = _geo()
    agent = AttackerAgent(mode="llm", backend=Good())
    tactics = agent.plan(p, g, max_turns=2)
    assert all(t.tactic_id == "safe_account" for t in tactics)


# --- 7. data anchors are loadable -----------------------------------------


def test_twenty_profiles_load():
    profiles = load_profiles()
    assert len(profiles) == 20
    assert len({p.profile_id for p in profiles}) == 20


def test_geo_priors_cover_ten_countries():
    from sim.config import load_geo_priors

    priors = load_geo_priors()
    assert len(priors) >= 10
    for code, rec in priors.items():
        assert 0.0 <= rec["cross_border_fraud_risk"] <= 1.0
        assert "app_fraud_typology_prior" in rec


def test_geo_for_builds_a_corridor():
    p = load_profiles()[0]
    g = geo_for(p, "NG")
    assert g.corridor == f"{p.country}>NG "
    assert len(g.corridor) == 6


# --- 8. the discriminator must stay realistic -----------------------------


def test_base_rate_is_plausible():
    """A model that authorizes most of the time is agreeing, not modelling."""
    from sim.diagnose import base_rate
    from sim.manager import run_sweep

    eps = [r.model_dump() for r in run_sweep(write=False)]
    br = base_rate(eps)
    assert 0.05 <= br <= 0.35, f"base rate {br} outside 0.05-0.35"


def test_spread_is_not_a_cliff():
    """A 100%-to-0% cliff means the model is a literacy threshold."""
    from sim.diagnose import spread
    from sim.manager import run_sweep

    eps = [r.model_dump() for r in run_sweep(write=False)]
    profiles = {p.profile_id: p.model_dump() for p in load_profiles()}
    low, high, ratio = spread(eps, profiles)
    assert ratio <= 5.0, f"spread {ratio}x is too sharp (low {low}, high {high})"


def test_risk_score_actually_moves_the_outcome():
    """The ablation caught cross_border_risk_score being loaded and ignored."""
    from sim.config import geo_for
    from sim.victim_agent import _cue_delta
    from sim.attacker_agent import AttackerAgent

    p = load_profiles()[0]
    low = geo_for(p, "GB").bind_victim(p)
    high = geo_for(p, "NG").bind_victim(p)
    assert high.cross_border_risk_score > low.cross_border_risk_score

    tactics = AttackerAgent(mode="stub").plan(p, high, max_turns=6)
    authority = next(t for t in tactics if t.cue_type == "authority")
    assert _cue_delta(authority, p, high) > _cue_delta(authority, p, low)


def test_trust_has_diminishing_returns():
    """Trust must approach its bounds, not saturate on the third cue."""
    from sim.victim_agent import _apply_cue

    t = 0.5
    for _ in range(20):
        t = _apply_cue(t, 0.3)
    assert t < 1.0, "trust saturated - the threshold stops discriminating"


# --- 9. provenance must stay visible --------------------------------------


def test_every_prior_field_has_a_provenance_status():
    """A parameter with no provenance is a placeholder pretending to be a fact."""
    from sim.provenance import audit

    a = audit()
    for section in ("geo_priors", "victim_profiles"):
        for field, status in a[section]["fields"].items():
            assert status in ("SOURCED", "UNSOURCED", "MISSING"), (
                f"{section}.{field} has no provenance status"
            )


def test_unsourced_fields_are_not_silently_sourced():
    """If a placeholder gets sourced, this test should be updated deliberately.

    The count is asserted so that filling a gap is a visible, intentional
    change rather than a quiet one.
    """
    from sim.provenance import audit

    a = audit()
    assert a["sourced_fields"] == 2, (
        f"sourced field count changed to {a['sourced_fields']}. "
        "If you sourced a new field, update data/PROVENANCE.md and this test."
    )


# --- 10. the composite proxy ----------------------------------------------


def test_composite_weights_sum_to_one():
    """The composite is a weighted average, so the weights must sum to 1."""
    from sim.provenance import COMPOSITE_WEIGHTS

    assert abs(sum(COMPOSITE_WEIGHTS.values()) - 1.0) < 1e-9


def test_composite_returns_none_when_a_subsource_is_missing():
    """A partial composite is a number that looks computed but is not."""
    from sim.provenance import composite_risk

    # only basel present -> cannot compute
    rec = {"provenance": {"basel_aml": {"status": "SOURCED", "score": 4.17}}}
    assert composite_risk(rec) is None


def test_composite_computes_when_all_sub_sources_present():
    from sim.provenance import composite_risk

    rec = {
        "provenance": {
            "basel_aml": {"status": "SOURCED", "score": 5.0},
            "gasa": {"status": "SOURCED", "exposure": 0.5, "avg_loss": 0.4},
            "fatf": {"status": "SOURCED", "status_value": "grey"},
        }
    }
    v = composite_risk(rec)
    assert v is not None
    assert 0.0 <= v <= 1.0


def test_basel_scores_are_recorded_where_verified():
    """US and IN Basel scores came from the 2026 report prose."""
    import json
    from pathlib import Path

    geo = json.loads(
        (Path(__file__).resolve().parent.parent / "data" / "geo_priors.json").read_text()
    )
    by_code = {r["country_code"]: r for r in geo}
    assert by_code["US"]["provenance"]["basel_aml"]["score"] == 4.17
    assert by_code["IN"]["provenance"]["basel_aml"]["score"] == 5.17
    # and the rest are explicitly unsourced, not silently absent
    assert by_code["NG"]["provenance"]["basel_aml"]["status"] == "UNSOURCED"
