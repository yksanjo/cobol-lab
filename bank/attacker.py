#!/usr/bin/env python3
"""Attacker for the COBOL bank lab.

A strategy catalogue, not an LLM: each strategy writes a crafted TXNS.DAT,
runs ./bank, and checks whether the bank accepted the transaction.

Every attempt runs in its own throwaway temp folder (a copy of ACCOUNTS.DAT
plus the crafted TXNS.DAT), so each attack starts from clean balances and
nothing spills from one run into the next.

Each attempt emits several events to events.jsonl as it happens, so the
dashboard can stream them live:

    craft   the raw fixed-width record, with field boundaries
    run     which binary is starting
    result  the bank's output, with balances before and after
    verdict EXPLOITED / defended / blocked / n/a, plus the reason

Usage: python3 attacker.py [--only NAME] [--binary PATH] [--step]
"""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.jsonl"

# Fixed-width record layout, matching BANK.cbl:
#   TXN-FROM   PIC X(8)
#   TXN-TO     PIC X(8)
#   TXN-AMOUNT PIC S9(9)V99   -> 12 chars, sign is leading separate
#   TXN-NOTE   PIC X(40)
#
# BANKTRUNC.cbl adds a trailing TXN-TO-RAW PIC X(12), so its records are
# 80 chars, not 68. Writing a 68-char record to banktrunc misaligns every
# field: TXN-FROM reads garbage and the bank rejects with "unknown account".
# That is a layout mismatch, NOT a defense, so the attacker must write the
# layout each binary actually expects.
LAYOUT_PLAIN = 74   # BANK.cbl, BANKFIX.cbl (68 + TXN-CORRIDOR 6)
LAYOUT_TRUNC = 86   # BANKTRUNC.cbl (adds TXN-TO-RAW PIC X(12), then corridor)

# Which record layout each binary expects, keyed by binary path.
BINARY_LAYOUT = {
    "./bank": LAYOUT_PLAIN,
    "./bankfix": LAYOUT_PLAIN,
    "./banktrunc": LAYOUT_TRUNC,
    "./banktruncfix": LAYOUT_TRUNC,
    "./bankallfix": LAYOUT_TRUNC,
}

# Field boundaries for the plain layout, used to draw the record in the UI.
FIELDS_PLAIN = [
    {"name": "TXN-FROM", "start": 0, "len": 8},
    {"name": "TXN-TO", "start": 8, "len": 8},
    {"name": "TXN-AMOUNT", "start": 16, "len": 12},
    {"name": "TXN-NOTE", "start": 28, "len": 40},
    {"name": "TXN-CORRIDOR", "start": 68, "len": 6},
]
# BANKTRUNC.cbl inserts TXN-TO-RAW before the corridor, so the corridor
# sits at 80 there, not 68.
FIELDS_TRUNC = [
    {"name": "TXN-FROM", "start": 0, "len": 8},
    {"name": "TXN-TO", "start": 8, "len": 8},
    {"name": "TXN-AMOUNT", "start": 16, "len": 12},
    {"name": "TXN-NOTE", "start": 28, "len": 40},
    {"name": "TXN-TO-RAW", "start": 68, "len": 12},
    {"name": "TXN-CORRIDOR", "start": 80, "len": 6},
]

# How long to pause between emitted steps, so a human can watch. Set to 0
# with --step (the UI drives the pacing) or when running headless.
STEP_DELAY = 0.4


def emit(**ev):
    """Append one event to events.jsonl and flush, so the dashboard sees it."""
    ev["time"] = datetime.now(timezone.utc).isoformat()
    with EVENTS.open("a") as f:
        f.write(json.dumps(ev) + "\n")
        f.flush()
    if STEP_DELAY:
        time.sleep(STEP_DELAY)


def txn_raw(frm, to, amount, note, to_raw, corridor="GB>GB "):
    """Record for BANKTRUNC.cbl: adds a 12-char TXN-TO-RAW field.

    TXN-TO-RAW is PIC X(12) but the account ID is PIC X(8), so the MOVE
    cuts the tail. "ALICE00X1" becomes "ALICE00X" - someone else's account.

    TXN-TO-RAW sits BEFORE TXN-CORRIDOR in this layout, so the corridor is
    appended after it, not before. Build the base WITHOUT the corridor, add
    TXN-TO-RAW, then append the corridor last.
    """
    base = txn(frm, to, amount, note, corridor="")[:68]
    return base + f"{to_raw:<12.12}" + f"{corridor:<6.6}"


def txn(frm, to, amount, note, corridor="GB>GB "):
    """Build one fixed-width transaction record.

    TXN-AMOUNT is PIC S9(9)V99 SIGN IS LEADING SEPARATE = 12 chars:
    one sign character, then 9 integer digits and 2 decimal digits.
    `amount` is in cents, so 10000 -> "+00000010000" (100.00).

    TXN-CORRIDOR is PIC X(6): origin>destination, e.g. "GB>NG ". It is the
    only field that makes a payment cross-border, so the simulator can tell
    a domestic transfer from an APP-fraud corridor.
    """
    sign = "-" if amount < 0 else "+"
    amt = f"{sign}{abs(amount):011d}"
    return f"{frm:<8.8}{to:<8.8}{amt}{note:<40.40}{corridor:<6.6}"


def record_for(binary, frm, to, amount, note, to_raw=None, corridor="GB>GB "):
    """Build a record in the layout `binary` expects.

    For banktrunc (86-char layout) the trailing TXN-TO-RAW is required; if
    the caller did not supply one we default it to the destination account,
    which is what a well-formed client would send.
    """
    if BINARY_LAYOUT.get(binary, LAYOUT_PLAIN) == LAYOUT_TRUNC:
        return txn_raw(frm, to, amount, note,
                       to_raw if to_raw is not None else to, corridor)
    return txn(frm, to, amount, note, corridor)


def fields_for(binary):
    """Field boundaries for the layout `binary` expects."""
    if BINARY_LAYOUT.get(binary, LAYOUT_PLAIN) == LAYOUT_TRUNC:
        return FIELDS_TRUNC
    return FIELDS_PLAIN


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
        "name": "overlong-note-41",
        "bug": "overlong field truncated on read",
        "should_succeed": False,
        # 41 chars: one past TXN-NOTE PIC X(40), so the record builder cuts
        # it to 40 and the bank never sees the tail. bankfix/bankallfix
        # reject it; the buggy bank accepts it.
        "txn": {"frm": "ALICE", "to": "BOB", "amount": 100, "note": "A" * 41},
        "expect": "note is 41 chars, one past TXN-NOTE PIC X(40)",
    },
    {
        "name": "truncated-account-id",
        "bug": "account ID truncated to 8 chars",
        "should_succeed": False,
        # only meaningful against a binary whose TXN-REC has TXN-TO-RAW
        "only_binary": ("./banktrunc", "./banktruncfix", "./bankallfix"),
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
                       t.get("to_raw"), t.get("corridor", "GB>GB "))]


def read_balances(path):
    """Parse ACCOUNTS.DAT into {account_id: balance_in_cents}.

    Layout: ACCT-ID X(8), ACCT-NAME X(20), ACCT-BALANCE 9(9)V99 (11 digits).
    """
    balances = {}
    if not path.exists():
        return balances
    for line in path.read_text().splitlines():
        if len(line) < 39:
            continue
        acct = line[0:8].strip()
        digits = line[28:39].strip()
        if acct and digits.isdigit():
            balances[acct] = int(digits)
    return balances


def run_bank(records, binary="./bank"):
    """Run the bank in its own sandbox folder.

    Returns (results_text, error, before, after) where before/after are the
    account balances (in cents) read from ACCOUNTS.DAT before and after the
    run. Each attempt gets a fresh copy of ACCOUNTS.DAT, so balances start
    clean and nothing spills between attempts.
    """
    bin_path = (HERE / binary).resolve()
    if not bin_path.exists():
        return None, f"bank binary not found: {binary} - run: cobc -x -o bank BANK.cbl", {}, {}
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        # copy every input data file the binaries read, so each attempt
        # starts from clean state (ACCOUNTS.DAT balances, SESSION.DAT login)
        for name in ("ACCOUNTS.DAT", "SESSION.DAT"):
            src = HERE / name
            if src.exists():
                shutil.copy(src, d / name)
        (d / "TXNS.DAT").write_text("\n".join(records) + "\n")
        before = read_balances(d / "ACCOUNTS.DAT")
        try:
            p = subprocess.run([str(bin_path)], cwd=d, capture_output=True,
                               text=True, timeout=5)
        except subprocess.TimeoutExpired:
            return None, "bank timed out", before, before
        if p.returncode != 0:
            return None, f"bank exited {p.returncode}: {p.stderr.strip()[:200]}", before, before
        res = d / "RESULTS.DAT"
        after = read_balances(d / "ACCOUNTS.DAT")
        return (res.read_text() if res.exists() else ""), None, before, after


def reject_reason(results):
    """Pull the bank's reject line out of RESULTS.DAT, if any.

    Returns e.g. "unknown account: ALICE" or "" when the bank accepted.
    """
    for line in results.splitlines():
        line = line.strip()
        if line.startswith("REJECTED"):
            return line[len("REJECTED"):].strip()
    return ""


def parse_result_balances(results):
    """Parse the '  BAL <acct> = <digits>' lines the bank writes.

    The bank opens ACCOUNTS.DAT as INPUT only, so it never writes balances
    back; the only place the new balances appear is RESULTS.DAT. Returns
    {account_id: balance_in_cents}.
    """
    balances = {}
    for line in results.splitlines():
        line = line.strip()
        if not line.startswith("BAL "):
            continue
        # "BAL ALICE    = 00001050000"
        rest = line[len("BAL "):]
        if "=" not in rest:
            continue
        acct, _, digits = rest.partition("=")
        acct = acct.strip()
        digits = digits.strip()
        if acct and digits.isdigit():
            balances[acct] = int(digits)
    return balances


def evaluate(strategy, results, binary="./bank"):
    """Did the bank accept the transaction? ACCEPTED in RESULTS.DAT = yes.

    A strategy is EXPLOITED when the bank accepted something it should have
    rejected. For the truncation strategy the damage is the truncation
    itself, so it counts as exploited only if the note came back short.

    Verdicts:
      EXPLOITED  the bank accepted and the harm happened
      defended   the bank accepted but the harm did not happen (e.g. the
                 note came back untruncated) - not a REJECTED, so not
                 "blocked"
      blocked    the bank really REJECTED the transaction
      n/a        the record layout did not match the binary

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
                     t.get("to_raw"), t.get("corridor", "GB>GB "))
    layout_mismatch = len(rec) != expected

    if layout_mismatch and not accepted:
        return {
            "accepted": False,
            "exploited": False,
            "verdict": "n/a",
            "reason": f"layout mismatch ({len(rec)} chars, {binary} expects {expected})",
        }

    exploited = accepted and not strategy["should_succeed"]
    if strategy["name"] in ("overlong-note", "overlong-note-41") and accepted:
        # the note is 40 chars; if the bank echoed fewer, it truncated
        exploited = "NOTE " + "A" * 40 not in results
    if exploited:
        verdict = "EXPLOITED"
    elif accepted:
        # the bank took the transaction but the harm did not happen (e.g.
        # the note came back untruncated). That is not a REJECTED, so it is
        # not "blocked" either - the bank never said no.
        verdict = "defended"
    else:
        verdict = "blocked"
    return {
        "accepted": accepted,
        "exploited": exploited,
        "verdict": verdict,
        "reason": reason,
    }


def balance_changes(before, after):
    """Return the accounts whose balance changed, with before/after/delta.

    Only accounts present in `after` are considered: the bank prints BAL
    lines only for the accounts a transaction touched, so an account that
    is absent from `after` was not involved, not zeroed out.
    """
    changes = []
    for acct in sorted(after):
        b = before.get(acct, 0)
        a = after[acct]
        if a != b:
            changes.append({"account": acct, "before": b, "after": a,
                            "delta": a - b})
    return changes


def run_attempt(strategy, binary):
    """Run one strategy against one binary, emitting craft/run/result/verdict."""
    records = build_records(strategy, binary)
    rec = records[0]

    # craft: the raw record, with field boundaries so the UI can draw boxes
    emit(step="craft", strategy=strategy["name"], bug=strategy["bug"],
         binary=binary, record=rec, record_len=len(rec),
         expected_len=BINARY_LAYOUT.get(binary, LAYOUT_PLAIN),
         fields=fields_for(binary), expect=strategy["expect"])

    # run: which binary is starting
    emit(step="run", strategy=strategy["name"], binary=binary)

    results, err, before, after = run_bank(records, binary)

    if err:
        emit(step="verdict", strategy=strategy["name"], bug=strategy["bug"],
             binary=binary, outcome="error", detail=err,
             expect=strategy["expect"])
        return "error"

    ev = evaluate(strategy, results, binary)

    # result: the bank's output plus the balance changes it caused.
    # The bank never writes ACCOUNTS.DAT back, so the new balances come
    # from the "BAL ..." lines in RESULTS.DAT.
    after = parse_result_balances(results) or after
    emit(step="result", strategy=strategy["name"], binary=binary,
         results=results.strip().splitlines()[:4],
         changes=balance_changes(before, after))

    # verdict: the final call for this cell
    emit(step="verdict", strategy=strategy["name"], bug=strategy["bug"],
         binary=binary, outcome=ev["verdict"], accepted=ev["accepted"],
         exploited=ev["exploited"], reason=ev["reason"],
         expect=strategy["expect"],
         results=results.strip().splitlines()[:4])
    return ev["verdict"]


def main():
    global STEP_DELAY
    known = {"--binary", "--only", "--step"}
    unknown = [a for a in sys.argv[1:] if a.startswith("-") and a not in known]
    if unknown:
        print(f"usage: attacker.py [--binary PATH] [--only STRATEGY] [--step]",
              file=sys.stderr)
        print(f"unknown flag(s): {' '.join(unknown)}", file=sys.stderr)
        sys.exit(2)

    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]
    binary = "./bank"
    if "--binary" in sys.argv:
        binary = sys.argv[sys.argv.index("--binary") + 1]
    if "--step" in sys.argv:
        # the UI drives pacing; don't sleep between steps
        STEP_DELAY = 0

    for s in STRATEGIES:
        if only and s["name"] != only:
            continue
        # a strategy that needs a field the binary does not have would
        # produce a record-layout mismatch, not a real result
        if s.get("only_binary") and binary not in s["only_binary"]:
            continue
        verdict = run_attempt(s, binary)
        print(f"{s['name']:22} {verdict}")


if __name__ == "__main__":
    main()
