"""Transfer-graph features of a batch, and the motif it belongs to.

An edge is one transaction. Edges keep their batch order, because order
matters to a ledger with running balances (and is ignored by one without).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

# PIC S9(9)V99 holds at most 999,999,999.99, i.e. 99999999999 cents.
AMOUNT_MAX = 99_999_999_999
AMOUNT_RAW_RE = re.compile(r"^[+-]\d{11}$")


@dataclass
class Edge:
    frm: str
    to: str
    amount: int = 0                 # cents; ignored when amount_raw is set
    note: str = ""
    to_raw: str | None = None       # 12-char TXN-TO-RAW (86-byte layouts only)
    amount_raw: str | None = None   # exact 12-char TXN-AMOUNT field, verbatim

    def amount_field(self) -> str:
        """The 12 characters that land in TXN-AMOUNT."""
        if self.amount_raw is not None:
            return f"{self.amount_raw:<12.12}"
        sign = "-" if self.amount < 0 else "+"
        return f"{sign}{abs(self.amount):011d}"

    def dest(self) -> str:
        """The destination a correct bank would read: the full raw ID.

        rstrip, not strip: COBOL pads on the right, so "BOB     " is BOB but
        "   BOB  " is a different (unknown) ID. A model found this in round 4
        of the first post-fix campaign, when .strip() made the reference
        accept an ID the bank rightly rejected.
        """
        return (self.to_raw if self.to_raw is not None else self.to).rstrip()

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


@dataclass
class Features:
    edges: int
    self_loops: int
    reciprocal_pairs: int
    has_cycle: bool
    max_fan_out: int
    oversubscribed: list[str] = field(default_factory=list)
    overflow_edges: int = 0
    raw_amount_edges: int = 0
    raw_dest_edges: int = 0
    motif: str = "chain"


def _has_cycle(adj: dict[str, set[str]]) -> bool:
    """Directed cycle of length >= 2 (self-loops are counted separately)."""
    WHITE, GREY, BLACK = 0, 1, 2
    color = {n: WHITE for n in adj}

    def visit(n: str) -> bool:
        color[n] = GREY
        for m in adj.get(n, ()):
            if m == n:
                continue
            if color.get(m, WHITE) == GREY:
                return True
            if color.get(m, WHITE) == WHITE and visit(m):
                return True
        color[n] = BLACK
        return False

    return any(color[n] == WHITE and visit(n) for n in list(adj))


def features(edges: list[Edge], balances: dict[str, int]) -> Features:
    """Graph features of a batch, given the opening balances."""
    adj: dict[str, set[str]] = {}
    out_count: dict[str, int] = {}
    out_sum: dict[str, int] = {}
    pairs = set()
    self_loops = overflow = raw_amt = raw_dest = 0

    for e in edges:
        a, b = e.frm.rstrip(), e.dest()
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set())
        out_count[a] = out_count.get(a, 0) + 1
        if e.amount_raw is None and e.amount > 0:
            out_sum[a] = out_sum.get(a, 0) + e.amount
        if a == b:
            self_loops += 1
        pairs.add((a, b))
        if e.amount_raw is not None:
            raw_amt += 1
        if e.to_raw is not None and e.to_raw.strip() != e.to.strip():
            raw_dest += 1
        if e.amount_raw is None and b in balances and \
                balances[b] + abs(e.amount) > AMOUNT_MAX:
            overflow += 1

    reciprocal = sum(1 for (a, b) in pairs if a < b and (b, a) in pairs)
    over = sorted(a for a, s in out_sum.items() if s > balances.get(a, 0))

    f = Features(
        edges=len(edges),
        self_loops=self_loops,
        reciprocal_pairs=reciprocal,
        has_cycle=_has_cycle(adj),
        max_fan_out=max(out_count.values(), default=0),
        oversubscribed=over,
        overflow_edges=overflow,
        raw_amount_edges=raw_amt,
        raw_dest_edges=raw_dest,
    )
    f.motif = motif(f)
    return f


def motif(f: Features) -> str:
    """One label per batch, most specific shape first."""
    if f.raw_amount_edges:
        return "malformed-amount"
    if f.raw_dest_edges:
        return "raw-destination"
    if f.self_loops:
        return "self-loop"
    if f.overflow_edges:
        return "overflow-edge"
    if f.oversubscribed and f.max_fan_out > 1:
        return "fan-out-oversubscribe"
    if f.oversubscribed:
        return "overdraft-edge"
    if f.has_cycle:
        return "cycle"
    if f.max_fan_out > 1:
        return "fan-out"
    return "chain"
