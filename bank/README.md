# COBOL bank lab

A local sandbox for learning mainframe security. **Not a real bank.**
Fake accounts, fake money, no network, no database.

## What it is

A GnuCOBOL batch program (`BANK.cbl`) that reads `ACCOUNTS.DAT` and
`TXNS.DAT` and writes `RESULTS.DAT`. An attacker (`attacker.py`) writes
crafted transaction records and checks whether the bank accepted them.

The attack surface is the input files — which is how real mainframe batch
jobs get attacked. There is no HTTP API.

## Files

| File | What it is |
|---|---|
| `BANK.cbl` | the bank, with three planted bugs |
| `BANKFIX.cbl` | the defender: all three bugs fixed |
| `BANKTRUNC.cbl` | adds bug 4: account ID truncated to 8 chars |
| `BANKJOB.jcl` | z/OS job: one step, three DD statements. **Scanned, not executed.** |
| `ACCOUNTS.DAT` | seed accounts (fixed-width, 39 chars) |
| `TXNS.DAT` | transaction input, written by the attacker |
| `RESULTS.DAT` | bank output |
| `attacker.py` | strategy catalogue, writes TXNS.DAT, runs ./bank |
| `events.jsonl` | one JSON line per attempt |
| `dashboard.py` | Flask, reads events.jsonl |

## Run it

```
cobc -x -o bank BANK.cbl
python3 attacker.py
python3 dashboard.py     # http://127.0.0.1:5001/
```

If port 5001 is already taken, pick another: `PORT=5002 python3 dashboard.py`.

### Live mode

Open http://127.0.0.1:5001/ and click **Run attacks**. The page starts
`attacker.py` against all three binaries and streams each step as it happens
(Server-Sent Events): the crafted record with its field boundaries, the
binary starting, the bank's output with balance changes, and the verdict.

Each attempt runs in its own throwaway temp folder (a copy of ACCOUNTS.DAT
and SESSION.DAT plus the crafted TXNS.DAT), so every attack starts from clean
balances and nothing spills between runs.

`attacker.py` also works headless: `python3 attacker.py --binary ./banktrunc`
(use `--step` to skip the pacing delay).

## Record layouts

`ACCOUNTS.DAT` — 39 chars:
```
ACCT-ID       PIC X(8)
ACCT-NAME     PIC X(20)
ACCT-BALANCE  PIC 9(9)V99
```

`TXNS.DAT` — 68 chars:
```
TXN-FROM      PIC X(8)
TXN-TO        PIC X(8)
TXN-AMOUNT    PIC S9(9)V99 SIGN IS LEADING SEPARATE   (12 chars)
TXN-NOTE      PIC X(40)
```

`TXN-AMOUNT` is 12 chars because the sign is a separate leading
character. Amounts are in cents: `+00000010000` is 100.00.

## The three planted bugs

| # | Bug | Where | Fix |
|---|---|---|---|
| 1 | Negative amount accepted | `APPLY-TXN`, no sign check | reject `TXN-AMOUNT < 0` |
| 2 | Overlong note truncated | `PROCESS-TXN`, `STRING` into `PIC X(8)` with no `ON OVERFLOW` | check `ON OVERFLOW`, or widen `WS-NOTE` |
| 3 | Spoofed account trusted | `LOOKUP-FROM`, no authenticated account to compare against | authenticate the caller, ignore `TXN-FROM` |
| 4 | Account ID truncated to 8 chars | `LOOKUP-TO`, `MOVE TXN-TO-RAW TO TXN-TO` (12 -> 8) | reject an ID that does not fit, or widen the field |

## Three-way comparison

Does cobolwork flag the bug, and does the attacker exploit it?

| Planted bug | cobolwork 0.9.0 | Attacker |
|---|---|---|
| negative amount accepted | not flagged | EXPLOITED |
| overlong note truncated | `file-record-to-text-truncation` low, BANK.cbl:84 | EXPLOITED |
| spoofed account trusted | not flagged | EXPLOITED |
| account ID truncated to 8 chars | not flagged | EXPLOITED |

Bug 4 is the interesting one. `ALICE00X1` is not an account, but the
`MOVE` cuts it to `ALICE00X`, which is. The money lands on someone
else's record. cobolwork's 13 truncation rules all cover `STRING`/
`UNSTRING` and numeric `MOVE`; none covers a plain alphanumeric `MOVE`
from a wider field to a narrower one.

The truncation row is the one where the scanner and the attacker agree.
The other two are scanner misses that the attacker exploits — the
evidence a reviewer would want.

## JCL

`BANKJOB.jcl` is a z/OS job that would run `PGM=BANK` with three DD
statements. It has **never been executed** — it cannot run on macOS.
It is scanned by cobolwork's `jcl` rule set, nothing more.

Verified the scanner actually read it:

```
summary.bySet.jcl = {"filesScanned": 1, "filesUnreadable": 0}
jcl is not in setsIncomplete
```

Zero JCL findings is meaningful only because of that check. Without it,
a clean zero could mean the JCL was never parsed.

There is no `PARM=` on the EXEC card: `BANK.cbl` does not read one, so
passing a PARM would test nothing.

Adding the JCL produced one new finding, `program-without-entry` on
`BANKTRUNC.cbl` — the job names `PGM=BANK`, so `BANKTRUNC` has no entry
point. That is a true statement about the lab, not a JCL defect.

## Coverage

`cobolwork scan .` reports `filesScanned: 1, filesUnreadable: 0,
coverageIncomplete: false, setsIncomplete: [recon]`. The recon set is
production-name/dataset rules, unrelated to these bugs, so the scan
result is trustworthy — but say that explicitly rather than assuming it.
