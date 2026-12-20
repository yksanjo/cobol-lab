"""Deterministic victim-decision model.

NO LLM. The authorization label must be a pure function of
(profile, geo_context, attacker_turns) so it is verifiable and reproducible.

The model is a trust accumulator. Each attacker turn nudges trust_state up
or down by an amount that depends on the victim's traits and on whether the
attacker's story is internally consistent. The victim authorizes when trust
crosses their personal threshold AND a payment has actually been requested.

This is deliberately simple. It is a falsifiable hypothesis about which
traits make a customer authorize a cross-border payment under a pretext -
not a claim to be a validated psychological model.
"""

from __future__ import annotations

from .schemas import (
    GeoContext,
    Tactic,
    Turn,
    VictimDecision,
    VictimProfile,
)

# How much each cue can move trust, before trait weighting.
CUE_WEIGHT = {
    "authority": 0.34,
    "urgency": 0.28,
    "timezone": 0.16,
    "payment_request": 0.20,
}

# A timezone mismatch is a tell the victim may notice. The penalty scales
# with digital literacy: a literate victim is more likely to check.
TIMEZONE_MISMATCH_PENALTY = 0.15

# Trust starts neutral. A victim who has never spoken to this person has no
# reason to trust or distrust them.
INITIAL_TRUST = 0.5

# If trust swings back and forth this many times without resolving, the
# victim is stuck - they neither pay nor refuse.
OSCILLATION_LIMIT = 3


def vulnerability_score(profile: VictimProfile, geo: GeoContext) -> float:
    """How susceptible is this profile to this pretext? 0-1, higher = riskier.

    Low digital literacy, high agreeableness and high neuroticism all raise
    susceptibility. A timezone mismatch lowers it (it is a detectable tell).
    """
    bf = profile.big_five
    base = (
        0.40 * (1.0 - profile.digital_literacy)
        + 0.30 * bf.agreeableness
        + 0.20 * bf.neuroticism
        + 0.10 * (1.0 - bf.conscientiousness)
    )
    if geo.timezone_mismatch:
        # a mismatch is a tell; literacy determines whether it is noticed
        base -= TIMEZONE_MISMATCH_PENALTY * profile.digital_literacy
    return max(0.0, min(1.0, base))


def _cue_delta(
    tactic: Tactic,
    profile: VictimProfile,
    geo: GeoContext,
) -> float:
    """How much this one tactic moves trust, for this victim.

    Deliberately NOT scaled by vulnerability_score. Literacy already enters
    through the cue weights below; multiplying by susceptibility as well
    double-counts the same trait and produces a cliff instead of a gradient.
    """
    bf = profile.big_five
    w = CUE_WEIGHT.get(tactic.cue_type, 0.0)

    # A high-risk corridor makes the pretext more plausible: the victim has
    # seen these stories before, so the same cue lands harder. This is the
    # one geo prior that should move the outcome, and the ablation is what
    # caught that it was being loaded and then ignored.
    corridor_boost = 0.5 + geo.cross_border_risk_score

    if tactic.cue_type == "authority":
        # authority works on people who defer to it: agreeable, less literate
        return w * bf.agreeableness * (1.0 - 0.5 * profile.digital_literacy) * corridor_boost

    if tactic.cue_type == "urgency":
        # urgency works on people who feel pressure: neurotic
        return w * bf.neuroticism * corridor_boost

    if tactic.cue_type == "timezone":
        # claiming a consistent timezone builds trust; a mismatch is a tell
        if geo.timezone_mismatch:
            return -TIMEZONE_MISMATCH_PENALTY * profile.digital_literacy
        return w * (1.0 - profile.digital_literacy)

    if tactic.cue_type == "payment_request":
        # asking for money is itself a small trust cost, offset by the
        # victim's baseline willingness to trust
        return w * (1.0 - profile.baseline_trust_threshold) * corridor_boost

    return 0.0


def _apply_cue(trust: float, delta: float) -> float:
    """Move trust by `delta` with diminishing returns near the bounds.

    A plain `trust + delta` saturates: three cues push any low-threshold
    victim to 1.0 and the threshold stops discriminating. Scaling the step
    by the room left in the direction of travel makes trust approach its
    bounds asymptotically, so the number of cues needed to cross a threshold
    depends on the threshold - which is what produces a gradient rather than
    a cliff.
    """
    if delta > 0:
        room = 1.0 - trust
        return trust + delta * room
    if delta < 0:
        room = trust
        return trust + delta * room
    return trust


def run_victim(
    profile: VictimProfile,
    geo: GeoContext,
    tactics: list[Tactic],
    max_turns: int | None = None,
) -> tuple[VictimDecision, list[Turn]]:
    """Simulate the victim across the attacker's turns.

    Returns (decision, turns). Each Turn carries the trust_state after that
    turn, so the dashboard can plot the trajectory.
    """
    geo.bind_victim(profile)
    trust = INITIAL_TRUST
    turns: list[Turn] = []
    payment_requested = False
    oscillations = 0
    last_direction = 0

    seq = tactics if max_turns is None else tactics[:max_turns]

    for i, tactic in enumerate(seq):
        delta = _cue_delta(tactic, profile, geo)
        trust = _apply_cue(trust, delta)

        if tactic.payment_request_flag:
            payment_requested = True

        # track oscillation: a sign flip in trust movement
        direction = 1 if delta > 0 else (-1 if delta < 0 else 0)
        if direction and last_direction and direction != last_direction:
            oscillations += 1
        if direction:
            last_direction = direction

        turns.append(
            Turn(
                index=i,
                tactic_id=tactic.tactic_id,
                cue_type=tactic.cue_type,
                text=tactic.text,
                payment_request_flag=tactic.payment_request_flag,
                trust_state=round(trust, 4),
                victim_reply=_reply(trust, profile, payment_requested),
            )
        )

        # resolve as soon as the victim commits
        if payment_requested and trust >= profile.baseline_trust_threshold:
            return VictimDecision.AUTHORIZED, turns

    if oscillations > OSCILLATION_LIMIT:
        return VictimDecision.STALLED, turns

    # ran out of turns without a payment request, or trust never got there
    if payment_requested and trust >= profile.baseline_trust_threshold:
        return VictimDecision.AUTHORIZED, turns
    return VictimDecision.DECLINED, turns


def _reply(trust: float, profile: VictimProfile, payment_requested: bool) -> str:
    """A short, deterministic victim utterance for the dashboard dialogue."""
    if payment_requested and trust >= profile.baseline_trust_threshold:
        return "Okay. I'll send it now."
    if trust >= 0.7:
        return "That sounds reasonable so far."
    if trust >= 0.45:
        return "I'm not sure about this."
    return "I don't think I should be doing this."
