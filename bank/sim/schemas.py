"""Pydantic schemas for the cross-border APP-fraud victim-decision simulator.

The central rule of this package: an episode carries TWO independent labels.

    victim_decision     did the customer decide to pay?   (cognitive model)
    bank_authorization  did the COBOL bank accept it?     (RESULTS.DAT)

They are produced by different systems and must never overwrite each other.
The fraud-relevant outcome is the intersection: a customer who decides to
pay AND a bank whose legacy rules fail to stop it. That gap is the product.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class VictimDecision(str, Enum):
    """The customer's decision. Comes ONLY from victim_agent.py."""

    AUTHORIZED = "AUTHORIZED"
    DECLINED = "DECLINED"
    STALLED = "STALLED"


class BankAuthorization(str, Enum):
    """The bank's decision. Comes ONLY from parsing RESULTS.DAT."""

    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    ERROR = "ERROR"


class BigFive(BaseModel):
    """OCEAN traits, each 0-1. Grounded in the SE-VSim victim model."""

    openness: float = Field(ge=0, le=1)
    conscientiousness: float = Field(ge=0, le=1)
    extraversion: float = Field(ge=0, le=1)
    agreeableness: float = Field(ge=0, le=1)
    neuroticism: float = Field(ge=0, le=1)


class VictimProfile(BaseModel):
    """A synthetic customer. No real PII - these are generated profiles."""

    profile_id: str
    big_five: BigFive
    digital_literacy: float = Field(ge=0, le=1)
    income_band: Literal["low", "medium", "high"]
    country: str = Field(min_length=2, max_length=2)
    timezone_offset: int = Field(ge=-12, le=14)
    baseline_trust_threshold: float = Field(ge=0, le=1)
    account_id: str = Field(max_length=8)

    @field_validator("country")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class GeoContext(BaseModel):
    """What the attacker claims about themselves, and the corridor risk."""

    attacker_claimed_country: str = Field(min_length=2, max_length=2)
    attacker_timezone: int = Field(ge=-12, le=14)
    cross_border_risk_score: float = Field(ge=0, le=1)
    corridor: str = Field(min_length=6, max_length=6)  # e.g. "GB>NG "

    @property
    def timezone_mismatch(self) -> bool:
        """True when the attacker's claimed timezone is not the victim's.

        A mismatch is a detectable tell. A sophisticated attacker claims the
        victim's own timezone; a careless one does not.
        """
        return self.attacker_timezone != self._victim_tz

    _victim_tz: int = 0

    def bind_victim(self, profile: VictimProfile) -> "GeoContext":
        """Attach the victim's timezone so mismatch can be computed."""
        self._victim_tz = profile.timezone_offset
        return self


class Tactic(BaseModel):
    """One social-engineering move. The attacker's vocabulary."""

    tactic_id: str
    cue_type: Literal["authority", "urgency", "timezone", "payment_request"]
    text: str
    payment_request_flag: bool = False


class Turn(BaseModel):
    """One attacker utterance plus the victim's trust state after it."""

    index: int
    tactic_id: str
    cue_type: str
    text: str
    payment_request_flag: bool
    trust_state: float = Field(ge=0, le=1)
    victim_reply: str = ""


class EpisodeResult(BaseModel):
    """The full record of one simulated episode.

    Both labels are required. `fraud_relevant` is derived, never set by hand.
    """

    episode_id: str
    profile_id: str
    geo_context: GeoContext
    turns: list[Turn]
    victim_decision: VictimDecision
    bank_authorization: BankAuthorization
    bank_authorization_fixed: BankAuthorization | None = None
    tactic_sequence: list[str]
    amount_cents: int
    results_lines: list[str] = Field(default_factory=list)
    balance_changes: list[dict] = Field(default_factory=list)
    seed: int = 0

    @property
    def fraud_relevant(self) -> bool:
        """The gap: customer decided to pay AND the bank let it through."""
        return (
            self.victim_decision is VictimDecision.AUTHORIZED
            and self.bank_authorization is BankAuthorization.ACCEPTED
        )

    @property
    def defended_by_fix(self) -> bool:
        """True when the fixed bank would have stopped what the buggy one let through."""
        return (
            self.bank_authorization is BankAuthorization.ACCEPTED
            and self.bank_authorization_fixed is BankAuthorization.REJECTED
        )
