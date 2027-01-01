# COBOL security lab

[![tests](https://github.com/yksanjo/cobol-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/yksanjo/cobol-lab/actions/workflows/tests.yml)

**What broke:** a bank with every planted bug fixed reads the amount
`000000001.00` and moves **24.00**. Nothing checks that the field is a number,
and the static scanner tested here reports nothing.
[Case study](bank/CASESTUDY-ledger.md) · [Live dashboard](https://cobol-lab.musicailab.com)

![The lab dashboard after an offline run](bank/dashboard.png)

| Frozen attack batches that end in a wrong ledger | Result |
|---|---|
| `BANKALLFIX.cbl` (every planted bug fixed) | 26 of 31 |
| `BANKSAFE.cbl` (the fix) | 0 of 31 |

**This is a learning lab.** I am learning COBOL and mainframe security, and AI
coding assistants wrote most of the code. It is not a real bank: fake
accounts, fake money, nothing connected to a real system.

**Compiler:** GnuCOBOL **3.2.0**, on macOS and on Linux in GitHub Actions. Some
tests fail on 3.1.2, the version several Linux distributions package. None of
this has run on IBM z/OS.

Three parts:

- **`bank/`** — a GnuCOBOL batch bank with planted bugs, an attacker that
  exploits them, and a defender that fixes them.
- **`benchmark/`** — a benchmark of what `cobolwork` 0.9.0 detects and misses.
- **`migsem/`** — a migration-semantics corpus: 16 small programs (goal:
  50), each showing one COBOL behaviour that a translation to Java or
  Python plausibly gets wrong. Each output was printed by the compiler and
  each case has a naive translation that prints something else. Real
  models do better: Claude Sonnet translated 39 of 48 samples correctly
  and Haiku 41 of 48. Both failed every time on only two cases: `VALUE` on
  a `REDEFINES` item, and a GnuCOBOL file status. See
  [`migsem/README.md`](migsem/README.md).

## What this is for

Learning where a static scanner's rules are narrow, and why. Every claim
here was produced by running the tool, not by reading its documentation.

## The benchmark: what cobolwork 0.9.0 catches

| Program | Planted bug | cobolwork 0.9.0 | Reproducible |
|---|---|---|---|
| `benchmark/login.cbl` | Hardcoded password, `WS-PASSWORD` | ✅ `credential-in-source` high CWE-798 | yes |
| `benchmark/login.cbl` | `ACCEPT` (no FROM) into `PIC X(8)` | ❌ missed — console not a modeled source | yes |
| `benchmark/argvtest.cbl` | `ACCEPT FROM COMMAND-LINE` → `STRING` | ✅ `argv-or-env-to-text-truncation` low | yes |
| `benchmark/envtest.cbl` | `ACCEPT FROM ENVIRONMENT` → `STRING` | ✅ `argv-or-env-to-text-truncation` low | yes |
| `benchmark/trunc3.cbl` | file record → `STRING` no `ON OVERFLOW` | ✅ `file-record-to-text-truncation` low CWE-222 | yes |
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

## What the compiler itself catches

A reviewer's first question: would GnuCOBOL's own checks have found these
bugs without any scanner? `benchmark/compiler_checks.sh` answers it, and CI
runs it as a report on every push (GnuCOBOL 3.2.0, Ubuntu 24.04, run of
2027-01-01).

- **Warnings:** `cobc -Wall` reports **0 warnings** on every benchmark and
  bank program, including the account ID truncated from 12 to 8 characters.
- **Runtime checks (`-debug`):** built this way, BANKALLFIX stops with a
  runtime error on 19 of the 31 frozen batches instead of moving the wrong
  money. Wrong ledgers drop from 26 to 7, and the non-numeric amount class
  (1.00 moving 24.00) disappears.
- **What they do not catch:** the 7 batches that still go wrong are logic
  bugs (stale balances, overdrafts, self-transfers), and the single-record
  attacks (negative amount, spoofed sender, truncated account ID) give the
  same results with and without `-debug`.

| Binary | Wrong ledger, normal build | Wrong ledger, `-debug` | Stopped by a runtime check |
|---|---|---|---|
| `bank` | 29 of 31 | 9 of 31 | 20 |
| `bankfix` | 27 of 31 | 8 of 31 | 19 |
| `banktrunc` | 30 of 31 | 10 of 31 | 20 |
| `banktruncfix` | 28 of 31 | 8 of 31 | 20 |
| `bankallfix` | 26 of 31 | 7 of 31 | 19 |
| `banksafe` | 0 of 31 | 0 of 31 | 0 |

A stopped run moves no wrong money, but it also stops the whole batch, not
just the bad record. Production builds often leave these checks off for
speed; IBM Enterprise COBOL raises a data exception (S0C7) on some invalid
numeric data by default, which has not been tested here.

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

| Motif | BANKALLFIX | cobolwork 0.9.0 on BANKALLFIX | BANKSAFE |
|---|---|---|---|
| self-loop (money created) | EXPLOITED | not flagged | blocked |
| fan-out past the balance (no running balance) | EXPLOITED | not flagged | blocked |
| overdraft / overflow edge (sign loss, digit loss) | EXPLOITED | not flagged | blocked |
| **malformed amount: `000000001.00` moves 24.00** | **EXPLOITED** | **not flagged** | blocked |

`bank/BANKSAFE.cbl` is the fix: a `NUMERIC` check first, running balances
in a table loaded once, and checks for self-transfer, funds and destination
overflow. It also checks file status on every file, and writes a new master
(`ACCOUNTS.NEW`) instead of overwriting the old one. Every batch the
attackers ever proposed is frozen in `bank/ledger/regression.json`:
BANKALLFIX gets 26 of the 31 wrong, and BANKSAFE agrees with the reference
ledger on all 31. A fresh 6-round Sonnet campaign against BANKSAFE exploited
nothing. Replay without a model: `python3 ledger_replay.py --binary ./banksafe`.

Those batches are all well-formed files, so they missed a second set of bugs
in BANKSAFE's file handling, found on 2026-12-24 by feeding it broken files:

| Input | Before | Now |
|---|---|---|
| a 501st account | silently missing from the new master, return code 0 | batch aborts |
| no `ACCOUNTS.DAT` | empty new master, return code 0 | batch aborts |
| balance `0000000A.00` | read as 24.00 | batch aborts |
| duplicate account ID | the last one got the money | batch aborts |
| one overlong line holding two records | **two transactions, the hidden one accepted** | one rejection |
| a control character in a note | crash, results lost | one rejection |
| the disk fills up on the last write | output cut short, return code 0 | batch aborts |

An abort is return code 16, the reason on stderr and in `RESULTS.DAT`, and no
`ACCOUNTS.NEW`: the new master exists only if the batch completed. The bank
holds at most 500 accounts. `bank/tests/test_banksafe_io.py` covers all of
this, plus 20 seeded random batches of 300 transfers compared with the
reference ledger. The full story is in
[`bank/CASESTUDY-files.md`](bank/CASESTUDY-files.md).

The scanner raises three flags on BANKSAFE. Two are `io-status-unchecked`,
explained in the comments beside each statement. The third is one that
BANKALLFIX did not trigger:
`file-record-to-text-truncation` on the first `BAL` output line,
because the account ID came from a file record and that `STRING` has no
`ON OVERFLOW`. That `STRING` writes at most 28 bytes into a 120-byte field,
so it cannot truncate. It is left as is, not silenced with an empty
`ON OVERFLOW`. So the scanner was silent on the bank that moves the wrong
money, and raises three harmless flags on the one that does not.

The last row is new, found by the attacker. See
[`bank/CASESTUDY-ledger.md`](bank/CASESTUDY-ledger.md) and migsem case
`nondigit-display-numeric`.

## What is not proven

- **`bank/BANKJOB.jcl` is scanned, not executed.** It has never run on
  z/OS and cannot run on macOS. It is scanned by cobolwork's `jcl` rule
  set, nothing more.
- The bank runs under GnuCOBOL 3.2.0 on macOS, not on z/OS.
- The migsem corpus is verified on GnuCOBOL 3.2.0 only. Several cases
  depend on build options (`-fnotrunc`, `-fsign=EBCDIC`,
  `-fdebugging-line`), and each case's `not_verified` field says what IBM
  Enterprise COBOL is expected to do. None has run on z/OS yet.
- The single-record attacker is a strategy catalogue, not an LLM. That is
  deliberate: results you can rerun and diff matter more than cleverness.
  The ledger realm adds an LLM proposer, but its verdicts come from the
  reference ledger, never from the model, and its runs are not reproducible.

## Live experiment console

`python3 dashboard.py` serves http://127.0.0.1:5001/ (localhost only). One
page launches every engine and follows `events.jsonl` live:

- **Experiments:** single-record attacks, ledger realm (virtual or Claude),
  migsem corpus, or a full offline sweep. The browser can only pick a
  preset and, for ledger presets, a target binary from a whitelist. One
  experiment runs at a time, and Stop ends only that experiment. Missing or
  stale bank binaries are compiled first.
- **Live feed:** records drawn field by field, each ledger batch drawn as a
  transfer graph (green = accepted and correct, red = diverged, dashed =
  rejected), and migsem cases as they pass or fail.
- **Attack surface:** strategy or ledger motif × binary, where the last verdict wins.
- **Ledger rounds, new findings, migsem corpus** below the matrix.

The Claude preset calls `claude -p --model sonnet` and uses Claude credits.
Everything else is offline. The old APP-fraud view is at `/sim`.

### Exposing it safely

Behind a tunnel (Cloudflare Tunnel, Tailscale Funnel) every visitor arrives
from `127.0.0.1`, so listening on localhost is not access control there.
Lock it before exposing it:

```
cd bank
umask 077; python3 -c "import secrets;print('LAB_ADMIN_TOKEN='+secrets.token_urlsafe(32));print('LAB_SECRET_KEY='+secrets.token_hex(32))" > .env
set -a; . ./.env; set +a; python3 dashboard.py     # control: token
```

| Setting | Effect |
|---|---|
| `LAB_ADMIN_TOKEN` | Run and Stop need a login with this token (session cookie: HttpOnly, SameSite=Strict, 8 h) |
| `LAB_PUBLIC=1` | Secure cookies and HSTS; with no token of 24+ chars, the console is view-only |
| `LAB_SECRET_KEY` | signs sessions; random per start if unset, which logs everyone out on restart |
| `LAB_CLAUDE_DAILY` | Claude runs per UTC day (default 5) |
| `LAB_STEP_TIMEOUT` | kill an experiment step after this many seconds (default 900) |
| `LAB_MAX_STREAMS` | concurrent live viewers (default 25) |
| `LAB_TRUST_PROXY=1` | rate-limit by `CF-Connecting-IP` / `X-Forwarded-For`; set only behind a proxy you control |
| `LAB_HOST` | bind address; refuses anything but localhost while control is open |

Always on:
- Every control call needs the page's `X-Lab-Request` header and a matching `Origin`, so other sites can't make requests on your behalf (CSRF).
- Logins: 5 tries per 5 minutes. Runs: 6 per minute.
- A per-request script nonce in the CSP, plus `frame-ancestors 'none'`, `nosniff` and `no-referrer`.
- The home path is replaced by `~` in everything served.
- `DEBUG` is refused outside plain localhost.

The rate limits live in memory, so a restart resets them.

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
cobc -x -o banksafe BANKSAFE.cbl
python3 ledger_replay.py --binary ./banksafe   # every frozen attack batch
python3 ledger_attack.py                       # ledger realm, virtual
python3 ledger_attack.py --backend claude      # ledger realm, claude -p
python3 -m pytest tests                        # needs pytest, pydantic, flask
sh ../migsem/check.sh                          # migsem corpus
```

## Check your own conversion

`verify/equivcheck.py` runs an original COBOL program and its Java, Python
or other conversion on the same inputs and reports every difference in
output, exit code and files written. See [`verify/README.md`](verify/README.md).
The pilot offer built on it is in [`docs/PILOT.md`](docs/PILOT.md), and in
Japanese in [`docs/PILOT.ja.md`](docs/PILOT.ja.md).

## Versions tested

- cobolwork 0.9.0 (commit 5751291, tag v0.9.0)
- GnuCOBOL 3.2.0
- macOS (zsh), and Ubuntu 24.04 in GitHub Actions

## License

MIT. See `LICENSE`.

## Sandbox notice

Everything here is fake. The accounts, the balances, the dataset names
(`LAB.BANK.*`) and the job name (`LABBANK`) are invented. Nothing here
should be pointed at a real system.
