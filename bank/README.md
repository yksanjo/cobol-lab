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

## Cross-border APP fraud simulator (`sim/`)

A victim-decision simulator that uses the COBOL bank as its authorization
oracle. It answers two separate questions and never conflates them:

| Label | Source | Question |
|---|---|---|
| `victim_decision` | `sim/victim_agent.py` (deterministic, no LLM) | would the customer authorize this payment? |
| `bank_authorization` | `RESULTS.DAT` via `sim/oracle.py` | would the bank's legacy rules accept it? |

`fraud_relevant` is the intersection: a customer who decides to pay **and** a
bank that fails to stop it. That gap is the product.

### Run it

```
python3.11 -m sim.manager NG      # sweep all 20 profiles, write results/
python3.11 -m sim.diagnose        # base rate + spread - run BEFORE calibrating
python3.11 -m sim.provenance      # which parameters are sourced, which are not
python3.11 -m sim.ablation        # which geo dimension moves the outcome
python3.11 -m sim.calibrate       # authorization rate by literacy segment
python3.11 -m pytest tests/ -q    # 22 tests
python3.11 dashboard.py           # /sim for the simulator view
```

### The diagnostic gate

`sim.diagnose` must PASS before `data/geo_priors.json` is touched:

| Check | Plausible | Current |
|---|---|---|
| base rate (fraction AUTHORIZED) | 0.05-0.35 | 0.35 |
| spread (top vs bottom literacy tercile) | <= 3-5x | 3.0x |

Calibrating real priors to a broken discriminator produces something that
looks validated and is not. The first version of this model scored 0.65 base
rate and an infinite spread - a literacy threshold wearing a cognitive
model's clothes. Three things were wrong and are now fixed:

1. **Additive unbounded cues** - trust hit 1.0 by turn 3. Now `_apply_cue`
   scales each step by the room left, so trust approaches its bounds
   asymptotically and the threshold stays a real decision boundary.
2. **Double-counted literacy** - susceptibility multiplied the cue delta
   *and* literacy entered the cue weights. Removed the multiplier.
3. **Correlated profiles** - the generator made low literacy always co-occur
   with high agreeableness and high neuroticism, so literacy was a perfect
   proxy for the whole risk profile. Traits are now drawn independently.

The ablation also caught `cross_border_risk_score` being loaded into
`GeoContext` and never used. It now scales the cue delta.

Requires Python 3.11+ (Pydantic v2). The system `python3` is 3.9 and will not
work.

### The record layout change

`TXN-CORRIDOR PIC X(6)` was added to `TXN-REC` in all three COBOL programs, so
the bank can see the payment corridor. `LAYOUT_PLAIN` is now 74 and
`LAYOUT_TRUNC` 86. In `BANKTRUNC.cbl` the corridor sits **after** `TXN-TO-RAW`,
so `txn_raw()` builds the base without a corridor, appends `TXN-TO-RAW`, then
appends the corridor last. Getting this order wrong silently misaligns every
field and produces a fake `REJECTED unknown account` that looks like a defense.

### Provenance

`data/PROVENANCE.md` records a source for every parameter, or marks it
`UNSOURCED`. Current state: **2 of 9 fields sourced**.

| Field | Status |
|---|---|
| `timezone_offset` (both files) | SOURCED - IANA tzdata |
| `cross_border_fraud_risk` | UNSOURCED - placeholder |
| `app_fraud_typology_prior` | UNSOURCED - typology *list* sourced, weights not |
| `big_five`, `digital_literacy`, `income_band`, `baseline_trust_threshold` | UNSOURCED - independent uniform draws |
| `age_band` | MISSING - not modelled |

`cross_border_fraud_risk` is a **documented composite proxy**, not a sourced
field - no public dataset gives a direct cross-border fraud rate by country.
The composite is defined in `sim/provenance.py`:

```
0.40 * normalize(Basel_AML) + 0.30 * GASA_exposure
+ 0.20 * GASA_avg_loss + 0.10 * FATF_status
```

The weights are a judgment, not a measurement, and are recorded with their
rationale in `data/PROVENANCE.md`. Sub-source coverage so far: Basel 2 of 10
countries (US 4.17, IN 5.17), GASA 1 of 10 (GB), FATF 0 of 10 (Cloudflare),
OC Index 0 of 10 (JS-rendered). **0 of 10 countries can be computed** - the
composite returns `None` rather than a partial number.

Two claims are recorded as **rejected** in `PROVENANCE.md` so they do not
re-enter: the "7x domestic / 17x non-EEA" figures (unverifiable from memory)
and "ECB is the source for cross-border risk" (a scoping error - ECB is a
euro-area dataflow and none of the ten countries were ever going to appear
in it).

`sim.provenance` prints the audit; a test asserts the sourced count so that
filling a gap is a deliberate change, not a quiet one.

### What this is not

The victim model is a falsifiable hypothesis about which traits make a customer
authorize a cross-border payment under a pretext — not a validated
psychological model. `data/geo_priors.json` weights are marked `CALIBRATE`:
they are a shape, not a distribution. Validating the simulated authorization
rate against a real institutional APP-fraud case distribution is still
outstanding, and no amount of code closes that gap.

### Fixed-width records as implicit validation

Fixed-width records truncate input before business logic runs. This is implicit
validation that a Java translation using variable-length input would lose.
Candidate MIGSEM corpus case.
