# Case study: the amount you read is not the amount that moves

**Found by:** the ledger-realm LLM attacker (`ledger_attack.py`, Claude
Sonnet through `claude -p`, plus the offline virtual playbook)
**Target:** `BANKALLFIX.cbl`, the version with all four planted bugs fixed
**Toolchain:** GnuCOBOL 3.2.0, default build, macOS
**Scanner:** cobolwork 0.9.0 reports 0 findings, before and after the fix

## The finding

`TXN-AMOUNT` is `PIC S9(9)V99 SIGN IS LEADING SEPARATE`, a 12-byte DISPLAY
numeric. No line in `BANKALLFIX` checks `TXN-AMOUNT IS NUMERIC`. A default
GnuCOBOL build does not check it either: arithmetic takes the **low nibble
of each byte** as the digit, and any byte other than `-` in the sign
position counts as `+`.

The bank echoes the raw field into `RESULTS.DAT`, so its audit line says one
thing while its balances say another:

```
ACCEPTED ALICE    -> BOB      AMT 000000001.00 NOTE NOTE
  BAL ALICE    = 00000997600     <- 24.00 left ALICE
  BAL BOB      = 00000502400     <- 24.00 reached BOB
```

The record says `1.00`. The bank moved `24.00`. `.` is `0x2E`, low nibble
14, in the hundreds place: `1×1000 + 14×100 = 2400` hundredths.

### Decoding table (single transaction, BANKALLFIX, opening ALICE 10,000.00)

| TXN-AMOUNT bytes | A human / Python reads | Bank moved (cents) | Why |
|---|---|---|---|
| `000000001.00` | 1.00 | 2400 | `.` = 14 |
| `0000001-0000` | ? | 230000 | `-` mid-field = 13, not a sign |
| `+0000001000A` | invalid | 10001 | `A` = 0x41 → 1 |
| `+0000001000}` | invalid | 10013 | `}` = 0x7D → 13 |
| `+0000001000J` | invalid | 10010 | `J` = 0x4A → 10 |
| `+00000 10000` | invalid | 10000 | space = 0x20 → 0 |
| ` 00000010000` | invalid | 10000 | space in sign position → `+` |
| `00000000001-` | −0.01 (trailing sign) | 23 | sign ignored; `-` = 13 |
| `ABCDEFGHIJKL` | invalid | 23456790122 | every letter is a digit |
| `-0000001000A` | invalid | rejected | `-` sign → non-positive check |
| `            ` | invalid | rejected | all zeros → non-positive check |

Every row except the last two was **ACCEPTED** by the "fully fixed" bank.

## Why it matters

1. **The audit trail lies.** RESULTS.DAT shows the raw bytes, not the
   decoded value. A reviewer, a reconciliation job or a Python port
   (`float("000000001.00") == 1.0`) all see 1.00 where 24.00 moved. This
   is a migration hazard as much as a security one, so it is now migsem
   case `nondigit-display-numeric`.
2. **The positive-amount fix gets bypassed.** `IF TXN-AMOUNT NOT > 0`
   compares the *decoded* value, so `00000000001-`, which reads as −0.01,
   passes as +0.23.
3. **Turning runtime checks on just moves the problem.** With `cobc -debug`
   or `-fec=EC-DATA-INCOMPATIBLE`, the `COMPUTE` at line 213 aborts with
   *"'TXN-AMOUNT' (Type: NUMERIC DISPLAY) not numeric"* and exits 1. One
   bad record kills the whole batch, and RESULTS.DAT is empty. Silent
   corruption becomes denial of service. The `IF ... NOT > 0` at line 125
   ran first and did not trap.

## The fix (applied in BANKSAFE.cbl)

Validate before using the field:

```cobol
             IF TXN-AMOUNT IS NOT NUMERIC
               ... "REJECTED non-numeric amount" ...
             ELSE
               IF TXN-AMOUNT NOT > 0
```

On a scratch copy of BANKALLFIX with this check, all five malformed
amounts are rejected and the well-formed control transaction is still
accepted. GnuCOBOL's class test also rejects a space in the sign position.
cobolwork 0.9.0 reports nothing on either version, so the scanner neither
flags the gap nor notices the fix.

`BANKSAFE.cbl` applies this check and fixes the other ledger classes the
attacker exploited:
- running balances in a table loaded once (fixes double spend)
- a self-transfer check
- a funds check (fixes the overdraft and the sign loss it caused)
- a destination-overflow check
- file status on every input

It agrees with the reference ledger on all 31 frozen attack batches
(`ledger/regression.json`), where BANKALLFIX fails 21 of the first 25. A
6-round Sonnet campaign against it, told that malformed amounts were
already known, exploited nothing. It tried:
- an account ID sharing its first 8 characters with a real one
- trailing and overpunch signs
- chained overdrafts with a cycle
- case and leading-space account IDs

## How it was found

The **ledger realm** is a new axis for the lab's map of attacks. A batch is
a directed graph of transfers. Its shape is the attack: self-loops, cycles,
fan-out past a balance, edges that overflow a PIC field, malformed fields.
Each batch is judged against a reference ledger that keeps running balances
and performs every check. Verdicts appear in the dashboard as
`ledger:<motif>` rows.

| Run | Rounds | EXPLOITED | Flagged new | Notes |
|---|---|---|---|---|
| virtual playbook | 7 | 4 | 1 | a space in the sign position, `malformed-amount` |
| Sonnet #1 | 8 | 7 | 4 | proposed `000000001.00`, `0000001-0000`; 4 turns fell back to the playbook because it miscounted the 12-char field (the harness now pads instead) |
| Sonnet #2, `--known "non-numeric amount"` | 8 | 7 | 1 | the "new" one was a **bug in the reference ledger**, not the bank (below) |

The second campaign was told the malformed-amount case was known and
pushed past it. It found nothing new in the bank. It did find a bug in the
judge: the reference used `.strip()` on account IDs, so it accepted
`"   BOB  "`, which the bank correctly rejects. COBOL pads on the right, so
leading spaces make a different ID. The reference now uses `rstrip()`,
with a regression test. A model trying to win will also attack the
referee, which is a good reason to keep the reference small and tested.

### Known classes it confirmed on BANKALLFIX (from the code review)

| Motif | Example | Effect |
|---|---|---|
| self-loop | ALICE → ALICE 1,000.00 | +1,000.00 created: both legs use one stale balance |
| fan-out-oversubscribe | 3 × 6,000.00 from a 10,000.00 balance | all accepted: no running balance |
| overdraft / overflow edge | ALICE → BOB 999,999,999.99 | ALICE prints as +999,989,999.99 (sign loss); BOB loses a digit and ends up poorer |

## What is not proven

- **z/OS.** EBCDIC `.` is `0x4B`. Packing it should give an invalid digit
  nibble and a data exception (S0C7) instead of a silent 24.00. Expected,
  not tested.
- **LLM runs are not reproducible.** The transcripts are saved under
  `results/ledger/`, but that folder is gitignored output. The decoding
  table above is reproducible without a model:
  `pytest tests/test_ledger.py -k case_study` and `sh ../migsem/check.sh`.

## Reproduce

```
cd bank
cobc -x -o bankallfix BANKALLFIX.cbl
cobc -x -o banksafe BANKSAFE.cbl
python3 ledger_replay.py --binary ./banksafe   # the fix, no model needed
python3 ledger_attack.py                       # virtual, offline
python3 ledger_attack.py --backend claude      # claude -p --model sonnet
python3 -m pytest tests                        # 68 tests, no network
sh ../migsem/check.sh                          # 5 corpus cases
```
