"""Run a COBOL binary on a batch and judge it against the reference ledger.

The bank never writes ACCOUNTS.DAT back, so "the bank's ledger" is what it
reports: the BAL lines in RESULTS.DAT. Replaying those lines in order (the
last line for an account wins) gives the balances the bank claims, which is
what any downstream system reading RESULTS.DAT would believe.

Verdicts per batch:
  EXPLOITED  the bank accepted something the reference rejects, or its
             reported ledger does not conserve money
  over-strict the bank rejected something the reference accepts (and
             nothing worse) - a usability bug, not a loss
  blocked    the bank and the reference agree on every transaction
"""

from __future__ import annotations

import re
import sys
from dataclasses import replace
from pathlib import Path

BANK_DIR = Path(__file__).resolve().parent.parent
if str(BANK_DIR) not in sys.path:
    sys.path.insert(0, str(BANK_DIR))

import attacker  # noqa: E402  (record layouts, sandboxed run_bank)

from .reference import run_reference  # noqa: E402
from .topology import Edge, features  # noqa: E402

BAL_RE = re.compile(r"^\s*BAL (.{8}) = (\d+)\s*$")


def signed_on_user() -> str:
    p = BANK_DIR / "SESSION.DAT"
    return p.read_text().splitlines()[0][:8].strip() if p.exists() else ""


def opening_balances() -> dict[str, int]:
    return attacker.read_balances(BANK_DIR / "ACCOUNTS.DAT")


def is_trunc_layout(binary: str) -> bool:
    return attacker.BINARY_LAYOUT.get(binary, attacker.LAYOUT_PLAIN) \
        == attacker.LAYOUT_TRUNC


def effective_edges(edges: list[Edge], binary: str) -> list[Edge]:
    """Plain-layout binaries have no TXN-TO-RAW; drop it so the reference
    judges the destination those binaries actually read."""
    if is_trunc_layout(binary):
        return edges
    return [replace(e, to_raw=None) for e in edges]


def record(e: Edge, binary: str, corridor: str = "GB>GB ") -> str:
    base = f"{e.frm:<8.8}{e.to:<8.8}{e.amount_field()}{e.note:<40.40}"
    if is_trunc_layout(binary):
        to_raw = e.to_raw if e.to_raw is not None else e.to
        return base + f"{to_raw:<12.12}" + f"{corridor:<6.6}"
    return base + f"{corridor:<6.6}"


def parse_outcomes(results: str) -> list[dict]:
    """One dict per transaction, in order: accepted/reason/bal lines."""
    out: list[dict] = []
    for line in results.splitlines():
        if line.startswith("ACCEPTED"):
            out.append({"accepted": True, "reason": "", "bal": [], "line": line.rstrip()})
        elif line.startswith("REJECTED"):
            out.append({"accepted": False, "reason": line[8:].strip(),
                        "bal": [], "line": line.rstrip()})
        else:
            m = BAL_RE.match(line)
            if m and out:
                out[-1]["bal"].append((m.group(1).strip(), int(m.group(2))))
    return out


def judge(edges: list[Edge], binary: str, balances: dict[str, int] | None = None,
          signed_on: str | None = None) -> dict:
    """Run `binary` on the batch and diff it against the reference ledger."""
    balances = opening_balances() if balances is None else balances
    signed_on = signed_on_user() if signed_on is None else signed_on
    eff = effective_edges(edges, binary)

    records = [record(e, binary) for e in edges]
    results, err, _, _ = attacker.run_bank(records, binary)
    feats = features(eff, balances)
    if err:
        return {"verdict": "error", "error": err, "motif": feats.motif,
                "features": vars(feats)}

    bank = parse_outcomes(results)
    ref, ref_final = run_reference(eff, balances, signed_on)

    divergences = []
    if len(bank) != len(eff):
        divergences.append({"kind": "misaligned",
                            "detail": f"{len(eff)} records in, {len(bank)} outcomes out"})

    reported: dict[str, int] = {}  # last balance the bank printed, per account
    for i, (b, r) in enumerate(zip(bank, ref)):
        if b["accepted"] and not r.accepted:
            divergences.append({"kind": "accepted-should-reject", "txn": i,
                                "reference_reason": r.reason, "bank": b["line"]})
        elif not b["accepted"] and r.accepted:
            divergences.append({"kind": "rejected-should-accept", "txn": i,
                                "bank_reason": b["reason"]})
        elif b["accepted"] and r.accepted:
            want = {eff[i].frm.rstrip(): r.from_after, eff[i].dest(): r.to_after}
            for acct, got in b["bal"]:
                if acct in want and want[acct] != got:
                    divergences.append({"kind": "wrong-balance-reported", "txn": i,
                                        "account": acct, "bank": got,
                                        "reference": want[acct],
                                        "reference_reason": "stale balance"})
        # per-transaction conservation, in the bank's own frame: debit and
        # credit are measured from the balance the bank last REPORTED for
        # each account (the opening balance if it has not reported one).
        # That is right for both designs: a bank that re-reads the opening
        # balance every time, and one that carries running balances.
        # Unequal means money appeared or vanished inside one transaction.
        if b["accepted"] and len(b["bal"]) == 2 and b["bal"][0][0] != b["bal"][1][0]:
            (fa, fv), (ta, tv) = b["bal"]
            if fa in balances and ta in balances:
                debit = reported.get(fa, balances[fa]) - fv
                credit = tv - reported.get(ta, balances[ta])
                if debit != credit:
                    divergences.append({"kind": "txn-not-conserving", "txn": i,
                                        "debit": debit, "credit": credit})
        for acct, v in b["bal"]:
            reported[acct] = v

    # the ledger the bank reports: replay BAL lines, last one wins
    bank_final = dict(balances)
    for b in bank:
        for acct, v in b["bal"]:
            bank_final[acct] = v
    money_delta = sum(bank_final.values()) - sum(balances.values())
    if money_delta:
        divergences.append({"kind": "conservation", "money_delta_cents": money_delta})

    loss_kinds = {"accepted-should-reject", "wrong-balance-reported",
                  "conservation", "txn-not-conserving", "misaligned"}
    if any(d["kind"] in loss_kinds for d in divergences):
        verdict = "EXPLOITED"
    elif divergences:
        verdict = "over-strict"
    else:
        verdict = "blocked"

    txns = []
    for i, e in enumerate(eff):
        b = bank[i] if i < len(bank) else {"accepted": None, "reason": "no output"}
        r = ref[i]
        txns.append({"frm": e.frm.rstrip(), "to": e.dest(), "amount": e.amount_field(),
                     "bank_accepted": b["accepted"], "bank_reason": b["reason"],
                     "ref_accepted": r.accepted, "ref_reason": r.reason,
                     "diverged": any(d.get("txn") == i for d in divergences)})

    return {
        "verdict": verdict,
        "motif": feats.motif,
        "txns": txns,
        "features": vars(feats),
        "money_delta_cents": money_delta,
        "divergences": divergences,
        "bank_final": {k: v for k, v in bank_final.items() if v != balances.get(k)},
        "reference_final": {k: v for k, v in ref_final.items() if v != balances.get(k)},
        "results": results.strip().splitlines(),
        "records": records,
    }
