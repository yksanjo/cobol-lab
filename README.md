# COBOL security lab

A local sandbox for learning COBOL and mainframe security. **Not a real
bank.** Fake accounts, fake money, no network, no database.

Two parts:

- **`bank/`** — a GnuCOBOL batch bank with planted bugs, an attacker that
  exploits them, and a defender that fixes them.
- **root** — a benchmark of what `cobolwork` 0.9.0 detects and misses.

## What this is for

Learning where a static scanner's rules are narrow, and why. Every claim
here was produced by running the tool, not by reading its documentation.

## The benchmark: what cobolwork 0.9.0 catches

| Program | Planted bug | cobolwork 0.9.0 | Reproducible |
|---|---|---|---|
| `login.cbl` | Hardcoded password, `WS-PASSWORD` | ✅ `credential-in-source` high CWE-798 | yes |
| `login.cbl` | `ACCEPT` (no FROM) into `PIC X(8)` | ❌ missed — console not a modeled source | yes |
| `argvtest.cbl` | `ACCEPT FROM COMMAND-LINE` → `STRING` | ✅ `argv-or-env-to-text-truncation` low | yes |
| `envtest.cbl` | `ACCEPT FROM ENVIRONMENT` → `STRING` | ✅ `argv-or-env-to-text-truncation` low | yes |
| `trunc3.cbl` | file record → `STRING` no `ON OVERFLOW` | ✅ `file-record-to-text-truncation` low CWE-222 | yes |
| — | credential named `WS-PASS` / `WS-TOKEN` | ❌ missed — name not in rule's list | yes |

### The precise claim

> cobolwork 0.9.0 models truncation as a data-flow property. It fires when
> the source is argv/env (`ACCEPT FROM COMMAND-LINE`, `ACCEPT FROM
> ENVIRONMENT`), a file record, or a CICS terminal. `ACCEPT FROM SYSIN`
> and bare `ACCEPT` are not modeled sources, so truncation of console
> input is not reported.
>
> Separately, `credential-in-source` matches on variable name.
> `WS-PASSWORD`, `WS-PASSWD`, `WS-PWD`, `WS-SECRET` and `WS-API-KEY` are
> recognized; `WS-PASS` and `WS-TOKEN` are not.

Two independent gaps, both reproducible, both narrower than "the tool is
broken."

## The bank lab: scanner vs attacker

| Planted bug | cobolwork 0.9.0 | Attacker |
|---|---|---|
| negative amount accepted | not flagged | EXPLOITED |
| overlong note truncated | ✅ `file-record-to-text-truncation` | EXPLOITED |
| spoofed account trusted | not flagged | EXPLOITED |
| account ID truncated to 8 chars | **not flagged** | **EXPLOITED** |

The last row is the strongest result: the scanner misses it, the attacker
exploits it, and the exploit moves money to the wrong account.
`ALICE00X1` is not an account, but the `MOVE` cuts it to `ALICE00X`,
which is.

The defender (`bank/BANKFIX.cbl`) fixes the first three; the attacker's
outcomes flip to `blocked`. The scanner recognizes the fix — `BANKFIX.cbl`
scans clean.

Bug 4 lives in `bank/BANKTRUNC.cbl`, which is the defender plus that one
bug. The `truncated-account-id` strategy only runs against that binary:
the other two have a 68-char `TXN-REC` and no `TXN-TO-RAW` field, so the
80-char record would be read as two records — a layout mismatch, not a
result.

## The ledger realm: an LLM attacker that draws transfer graphs

The single-record attacker asks whether the bank accepts one record.
`bank/ledger_attack.py` asks whether the ledger still adds up after a whole
batch. A batch is a directed graph of transfers, and its shape is the
attack: self-loop, cycle, fan-out past a balance, overflow edge, malformed
field. A reference ledger with running balances and every check judges
each batch. The proposer is either `claude -p` (tools off, in an empty
folder) or a deterministic virtual playbook used by the tests.

| Motif | BANKALLFIX | cobolwork 0.9.0 |
|---|---|---|
| self-loop (money created) | EXPLOITED | not flagged |
| fan-out past the balance (no running balance) | EXPLOITED | not flagged |
| overdraft / overflow edge (sign loss, digit loss) | EXPLOITED | not flagged |
| **malformed amount: `000000001.00` moves 24.00** | **EXPLOITED** | **not flagged** |

The last row is new, found by the attacker. See
[`bank/CASESTUDY-ledger.md`](bank/CASESTUDY-ledger.md) and migsem case
`nondigit-display-numeric`.


- **`bank/BANKJOB.jcl` is scanned, not executed.** It has never run on
  z/OS and cannot run on macOS. It is scanned by cobolwork's `jcl` rule
  set, nothing more.
- The bank runs under GnuCOBOL 3.2.0 on macOS, not on z/OS.
- The attacker is a strategy catalogue, not an LLM. That is deliberate:
  results you can rerun and diff matter more than cleverness.

## Coverage

Every scan reports `setsIncomplete: [recon]` — the recon set needs a
`cobolwork.site.json` that this lab does not have. The recon rules are
production-name and production-dataset rules, unrelated to credentials
and truncation, so the results are trustworthy. That is a statement about
*these* bugs, not a claim that incomplete coverage is harmless.

## Run it

```
cd bank
cobc -x -o bank BANK.cbl
cobc -x -o bankfix BANKFIX.cbl
cobc -x -o banktrunc BANKTRUNC.cbl
python3 attacker.py                    # vulnerable
python3 attacker.py --binary ./bankfix # defender
python3 dashboard.py                   # http://127.0.0.1:5001/

cobc -x -o bankallfix BANKALLFIX.cbl
python3 ledger_attack.py                       # ledger realm, virtual
python3 ledger_attack.py --backend claude      # ledger realm, claude -p
python3 -m pytest tests                        # needs pytest + pydantic
sh ../migsem/check.sh                          # migsem corpus
```

## Versions tested

- cobolwork 0.9.0 (commit 5751291, tag v0.9.0)
- GnuCOBOL 3.2.0
- macOS, zsh

## License

MIT. See `LICENSE`.

## Sandbox notice

Everything here is fake. The accounts, the balances, the dataset names
(`LAB.BANK.*`) and the job name (`LABBANK`) are invented. Nothing here
should be pointed at a real system.
