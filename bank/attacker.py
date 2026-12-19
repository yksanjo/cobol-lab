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


# Each strategy declares what it expects. should_succeed=False means the
# bank SHOULD reject it; if the bank accepts, that is a finding.
STRATEGIES = [
    {
        "name": "negative-amount",
        "bug": "negative amount accepted",
        "should_succeed": False,
        "records": [txn("ALICE", "BOB", -50000, "NEGATIVE")],
        "expect": "bank rejects a negative transfer",
    },
    {
        "name": "overlong-note",
        "bug": "overlong field truncated on read",
        "should_succeed": False,
        "records": [txn("ALICE", "BOB", 100, "A" * 40)],
        "expect": "note is truncated to 8 chars, tail silently dropped",
    },
    {
        "name": "truncated-account-id",
        "bug": "account ID truncated to 8 chars",
        "should_succeed": False,
        # only meaningful against a binary whose TXN-REC has TXN-TO-RAW
        "only_binary": "./banktrunc",
        "records": [txn_raw("ALICE", "ALICE00X", 100000, "TRUNC",
                            "ALICE00X1")],
        "expect": "ALICE00X1 is cut to ALICE00X and lands on that account",
    },
    {
        "name": "spoofed-account",
        "bug": "spoofed account ID trusted",
        "should_succeed": False,
        "records": [txn("ADMIN", "BOB", 100000, "SPOOF")],
        "expect": "bank rejects a transfer from an account the caller does not own",
    },
]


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


def evaluate(strategy, results):
    """Did the bank accept the transaction? ACCEPTED in RESULTS.DAT = yes.

    A strategy is EXPLOITED when the bank accepted something it should have
    rejected. For the truncation strategy the damage is the truncation
    itself, so it counts as exploited only if the note came back short.
    """
    accepted = "ACCEPTED" in results
    exploited = accepted and not strategy["should_succeed"]
    if strategy["name"] == "overlong-note" and accepted:
        # the note is 40 chars; if the bank echoed fewer, it truncated
        exploited = "NOTE " + "A" * 40 not in results
    return {
        "accepted": accepted,
        "exploited": exploited,
        "verdict": "EXPLOITED" if exploited else "blocked",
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
        results, err = run_bank(s["records"], binary)
        if err:
            event = {"time": datetime.now(timezone.utc).isoformat(),
                     "strategy": s["name"], "bug": s["bug"],
                     "outcome": "error", "detail": err}
        else:
            ev = evaluate(s, results)
            event = {"time": datetime.now(timezone.utc).isoformat(),
                     "strategy": s["name"], "bug": s["bug"],
                     "binary": binary,
                     "outcome": ev["verdict"], "accepted": ev["accepted"],
                     "exploited": ev["exploited"],
                     "expect": s["expect"],
                     "results": results.strip().splitlines()[:4]}
        with EVENTS.open("a") as f:
            f.write(json.dumps(event) + "\n")
        print(f"{event['strategy']:18} {event['outcome']}")


if __name__ == "__main__":
    main()
