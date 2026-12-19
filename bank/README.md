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

## Three-way comparison

Does cobolwork flag the bug, and does the attacker exploit it?

| Planted bug | cobolwork 0.9.0 | Attacker |
|---|---|---|
| negative amount accepted | not flagged | EXPLOITED |
| overlong note truncated | `file-record-to-text-truncation` low, BANK.cbl:84 | EXPLOITED |
| spoofed account trusted | not flagged | EXPLOITED |

The truncation row is the one where the scanner and the attacker agree.
The other two are scanner misses that the attacker exploits — the
evidence a reviewer would want.

## Coverage

`cobolwork scan .` reports `filesScanned: 1, filesUnreadable: 0,
coverageIncomplete: false, setsIncomplete: [recon]`. The recon set is
production-name/dataset rules, unrelated to these bugs, so the scan
result is trustworthy — but say that explicitly rather than assuming it.
