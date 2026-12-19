#!/usr/bin/env python3
"""Attacker for the COBOL bank lab.

A strategy catalogue, not an LLM: each strategy writes a crafted TXNS.DAT,
runs ./bank, and checks whether the bank accepted the transaction. Results
append to events.jsonl so two runs can be diffed.

Usage: python3 attacker.py [--only NAME]
"""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"

# Fixed-width record layout, matching BANK.cbl:
#   TXN-FROM   PIC X(8)
#   TXN-TO     PIC X(8)
#   TXN-AMOUNT PIC S9(9)V99   -> 11 chars, sign is overpunched/leading
#   TXN-NOTE   PIC X(40)
#
# BANKTRUNC.cbl adds a trailing TXN-TO-RAW PIC X(12), so its records are
# 80 chars, not 68. Writing a 68-char record to banktrunc misaligns every
# field: TXN-FROM reads garbage and the bank rejects with "unknown account".
# That is a layout mismatch, NOT a defense, so the attacker must write the
# layout each binary actually expects.
LAYOUT_PLAIN = 68   # BANK.cbl, BANKFIX.cbl
LAYOUT_TRUNC = 80   # BANKTRUNC.cbl (adds TXN-TO-RAW PIC X(12))

# Which record layout each binary expects, keyed by binary path.
BINARY_LAYOUT = {
    "./bank": LAYOUT_PLAIN,
    "./bankfix": LAYOUT_PLAIN,
    "./banktrunc": LAYOUT_TRUNC,
}


def txn_raw(frm, to, amount, note, to_raw):
    """Record for BANKTRUNC.cbl: adds a 12-char TXN-TO-RAW field.

    TXN-TO-RAW is PIC X(12) but the account ID is PIC X(8), so the MOVE
    cuts the tail. "ALICE00X1" becomes "ALICE00X" - someone else's account.
    """
    base = txn(frm, to, amount, note)
    return base + f"{to_raw:<12.12}"


def txn(frm, to, amount, note):
    """Build one fixed-width transaction record.

    TXN-AMOUNT is PIC S9(9)V99 SIGN IS LEADING SEPARATE = 12 chars:
    one sign character, then 9 integer digits and 2 decimal digits.
    `amount` is in cents, so 10000 -> "+00000010000" (100.00).
    """
    sign = "-" if amount < 0 else "+"
    amt = f"{sign}{abs(amount):011d}"
    return f"{frm:<8.8}{to:<8.8}{amt}{note:<40.40}"


def record_for(binary, frm, to, amount, note, to_raw=None):
    """Build a record in the layout `binary` expects.

    For banktrunc (80-char layout) the trailing TXN-TO-RAW is required; if
    the caller did not supply one we default it to the destination account,
    which is what a well-formed client would send.
    """
    if BINARY_LAYOUT.get(binary, LAYOUT_PLAIN) == LAYOUT_TRUNC:
        return txn_raw(frm, to, amount, note, to_raw if to_raw is not None else to)
    return txn(frm, to, amount, note)


# Each strategy declares what it expects. should_succeed=False means the
# bank SHOULD reject it; if the bank accepts, that is a finding.
#
# A strategy describes the transaction (frm/to/amount/note, plus an optional
# to_raw for the truncation bug) rather than a pre-built record, so the
# record can be built in whatever layout the target binary expects.
STRATEGIES = [
    {
        "name": "negative-amount",
        "bug": "negative amount accepted",
        "should_succeed": False,
        "txn": {"frm": "ALICE", "to": "BOB", "amount": -50000, "note": "NEGATIVE"},
        "expect": "bank rejects a negative transfer",
    },
    {
        "name": "overlong-note",
        "bug": "overlong field truncated on read",
        "should_succeed": False,
        "txn": {"frm": "ALICE", "to": "BOB", "amount": 100, "note": "A" * 40},
        "expect": "note is truncated to 8 chars, tail silently dropped",
    },
    {
        "name": "truncated-account-id",
        "bug": "account ID truncated to 8 chars",
        "should_succeed": False,
        # only meaningful against a binary whose TXN-REC has TXN-TO-RAW
        "only_binary": "./banktrunc",
        "txn": {"frm": "ALICE", "to": "ALICE00X", "amount": 100000,
                "note": "TRUNC", "to_raw": "ALICE00X1"},
        "expect": "ALICE00X1 is cut to ALICE00X and lands on that account",
    },
    {
        "name": "spoofed-account",
        "bug": "spoofed account ID trusted",
        "should_succeed": False,
        "txn": {"frm": "ADMIN", "to": "BOB", "amount": 100000, "note": "SPOOF"},
        "expect": "bank rejects a transfer from an account the caller does not own",
    },
]


def build_records(strategy, binary):
    """Build the strategy's records in the layout `binary` expects."""
    t = strategy["txn"]
    return [record_for(binary, t["frm"], t["to"], t["amount"], t["note"],
                       t.get("to_raw"))]


def run_bank(records, binary="./bank"):
    """Write TXNS.DAT, run the bank binary, return (results_text, error)."""
    (HERE / "TXNS.DAT").write_text("\n".join(records) + "\n")
    try:
        p = subprocess.run([binary], cwd=HERE, capture_output=True,
                           text=True, timeout=60)
    except FileNotFoundError:
        return None, "bank binary not found - run: cobc -x -o bank BANK.cbl"
    except subprocess.TimeoutExpired:
        return None, "bank timed out"
    if p.returncode != 0:
        return None, f"bank exited {p.returncode}: {p.stderr.strip()[:200]}"
    res = HERE / "RESULTS.DAT"
    return (res.read_text() if res.exists() else ""), None


def reject_reason(results):
    """Pull the bank's reject line out of RESULTS.DAT, if any.

    Returns e.g. "unknown account: ALICE" or "" when the bank accepted.
    """
    for line in results.splitlines():
        line = line.strip()
        if line.startswith("REJECTED"):
            return line[len("REJECTED"):].strip()
    return ""


def evaluate(strategy, results, binary="./bank"):
    """Did the bank accept the transaction? ACCEPTED in RESULTS.DAT = yes.

    A strategy is EXPLOITED when the bank accepted something it should have
    rejected. For the truncation strategy the damage is the truncation
    itself, so it counts as exploited only if the note came back short.

    A "REJECTED unknown account" is only a real defense if the record was
    well-formed for this binary. If the record layout does not match the
    binary, the reject is a layout mismatch, not a defense, and the verdict
    is "n/a" rather than "blocked".
    """
    accepted = "ACCEPTED" in results
    reason = reject_reason(results)

    # A layout mismatch shows up as the bank failing to find an account it
    # should have found. We detect it by checking the record length against
    # the layout the binary expects.
    expected = BINARY_LAYOUT.get(binary, LAYOUT_PLAIN)
    t = strategy["txn"]
    rec = record_for(binary, t["frm"], t["to"], t["amount"], t["note"],
                     t.get("to_raw"))
    layout_mismatch = len(rec) != expected

    if layout_mismatch and not accepted:
        return {
            "accepted": False,
            "exploited": False,
            "verdict": "n/a",
            "reason": f"layout mismatch ({len(rec)} chars, {binary} expects {expected})",
        }

    exploited = accepted and not strategy["should_succeed"]
    if strategy["name"] == "overlong-note" and accepted:
        # the note is 40 chars; if the bank echoed fewer, it truncated
        exploited = "NOTE " + "A" * 40 not in results
    return {
        "accepted": accepted,
        "exploited": exploited,
        "verdict": "EXPLOITED" if exploited else "blocked",
        "reason": reason,
    }


def main():
    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]
    binary = "./bank"
    if "--binary" in sys.argv:
        binary = sys.argv[sys.argv.index("--binary") + 1]

    for s in STRATEGIES:
        if only and s["name"] != only:
            continue
        # a strategy that needs a field the binary does not have would
        # produce a record-layout mismatch, not a real result
        if s.get("only_binary") and s["only_binary"] != binary:
            continue
        records = build_records(s, binary)
        results, err = run_bank(records, binary)
        if err:
            event = {"time": datetime.now(timezone.utc).isoformat(),
                     "strategy": s["name"], "bug": s["bug"],
                     "binary": binary,
                     "outcome": "error", "detail": err}
        else:
            ev = evaluate(s, results, binary)
            event = {"time": datetime.now(timezone.utc).isoformat(),
                     "strategy": s["name"], "bug": s["bug"],
                     "binary": binary,
                     "outcome": ev["verdict"], "accepted": ev["accepted"],
                     "exploited": ev["exploited"],
                     "reason": ev["reason"],
                     "expect": s["expect"],
                     "results": results.strip().splitlines()[:4]}
        with EVENTS.open("a") as f:
            f.write(json.dumps(event) + "\n")
        print(f"{event['strategy']:18} {event['outcome']:10} {event.get('reason','')}")


if __name__ == "__main__":
    main()
