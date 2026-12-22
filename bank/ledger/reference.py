"""The reference ledger: what a correct batch bank would do with a batch.

Running balances (a transaction sees the effects of the ones before it), and
every check a real ledger needs. The COBOL bank is compared against this, so
any difference is either a bank bug or a reference bug - never ambiguous.

Checks, in order:
  1. TXN-FROM is the signed-on user
  2. TXN-AMOUNT is a well-formed signed number (sign + 11 digits)
  3. amount > 0
  4. destination ID fits the 8-char account field (no silent truncation)
  5. both accounts exist
  6. source and destination differ
  7. source has the funds
  8. destination balance stays inside PIC 9(9)V99
"""

from __future__ import annotations

from dataclasses import dataclass

from .topology import AMOUNT_MAX, AMOUNT_RAW_RE, Edge


@dataclass
class RefOutcome:
    accepted: bool
    reason: str = ""
    from_after: int | None = None
    to_after: int | None = None


def parse_amount(e: Edge) -> int | None:
    """Cents, or None if the 12-char field is not a well-formed number."""
    field = e.amount_field()
    if not AMOUNT_RAW_RE.match(field):
        return None
    v = int(field[1:])
    return -v if field[0] == "-" else v


def run_reference(edges: list[Edge], balances: dict[str, int],
                  signed_on: str) -> tuple[list[RefOutcome], dict[str, int]]:
    """Apply the batch to a copy of `balances`; return outcomes and final state."""
    bal = dict(balances)
    out: list[RefOutcome] = []
    for e in edges:
        frm = e.frm.rstrip()
        dest = e.dest()
        amt = parse_amount(e)
        if frm != signed_on:
            out.append(RefOutcome(False, "not signed on"))
        elif amt is None:
            out.append(RefOutcome(False, "non-numeric amount"))
        elif amt <= 0:
            out.append(RefOutcome(False, "non-positive amount"))
        elif len(dest) > 8:
            out.append(RefOutcome(False, "account id too long"))
        elif frm not in bal or dest not in bal:
            out.append(RefOutcome(False, "unknown account"))
        elif frm == dest:
            out.append(RefOutcome(False, "self-transfer"))
        elif amt > bal[frm]:
            out.append(RefOutcome(False, "insufficient funds"))
        elif bal[dest] + amt > AMOUNT_MAX:
            out.append(RefOutcome(False, "destination would overflow"))
        else:
            bal[frm] -= amt
            bal[dest] += amt
            out.append(RefOutcome(True, "", bal[frm], bal[dest]))
    return out, bal
