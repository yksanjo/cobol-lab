# Case study: the bank that passed every attack and still lost an account

**Target:** `BANKSAFE.cbl`, the version with every known ledger bug fixed
**Found by:** reading the file handling, then feeding it broken files
(with Claude Code, 2026-12-24)
**Toolchain:** GnuCOBOL 3.2.0, default build, macOS
**Everything here is a lab.** Fake accounts, fake money, planted and
accidental bugs in our own code.

## In short

`BANKSAFE` blocked all 31 attack batches from our attackers (an LLM and a
scripted playbook), and agreed with an independent reference ledger on every one. It also:

- **dropped account 501** from the new master file, with return code 0
- **ran a hidden second transfer** tucked behind the first on one input line
- **cut its output short on a full disk**, with return code 0

None of these is a mistake in the transfer rules. All of them are in how the
program reads and writes files, which no attack batch had tested.

## Why 31 passing attacks did not show it

Every attack was a list of transfers. The harness turned that list into
neat, 86-byte records, next to a valid four-account master, on a disk with
free space. The attacker could choose *what* the records said, but never what
a *file* looked like. "31 of 31 blocked" was true, and said nothing about
files.

## What broke

| Input | Before | After |
|---|---|---|
| a 501st account | missing from the new master, return code 0 | batch stops |
| no `ACCOUNTS.DAT` | empty new master, return code 0 | batch stops |
| balance `0000000A.00` | read as 24.00 | batch stops |
| duplicate account ID | the last copy got the money | batch stops |
| one overlong line holding two records | two transactions, the hidden one accepted | one rejection |
| a control character in a note | the batch crashed | one rejection |
| disk full on the last write | output cut short, return code 0 | batch stops |

### 1. Account 501 disappears

The master is loaded into a table of 500 entries:

```cobol
           IF WS-ACCT-COUNT < 500
               ADD 1 TO WS-ACCT-COUNT
               MOVE ACCT-REC TO WS-ACCT(WS-ACCT-COUNT)
           END-IF
```

The `IF` prevents a table overflow, and that is all it does. There is no
`ELSE`. The new master is written from the table, so the account and its
balance are gone, and the job reports success.

### 2. One line, two transactions

When a line is longer than the record, GnuCOBOL 3.2 by default hands the rest
to the *next* `READ`. A 172-byte line becomes two complete transactions. A
line that starts as Bob's rejected transfer can carry a valid one of Alice's
behind it. Any upstream check that works line by line approves something
different from what the bank runs.

The runtime does say so: file status `06` means "the rest of this line is
still coming". The program never looked at the status after a `READ`.

### 3. The disk fills up and `CLOSE` says "00"

The first version of the fix checked the file status after every `WRITE` and
after `CLOSE`. A test with a 100-byte file size limit still got return code 0
and a truncated `RESULTS.DAT`. The data sat in a buffer, the last flush
failed, and `CLOSE` returned status `00` anyway. Checking the status is
necessary, but here it was not enough.

## The fix

Three rules, now in `BANKSAFE.cbl`:

1. **Bad reference data stops the batch.** One bad *transaction* is one
   rejection. A bad *master* means no answer can be trusted.
2. **One input line, one outcome.** The tail of an overlong line is read and
   thrown away.
3. **A new master exists only if the batch completed.** Both output files are
   read back and compared before the job reports success. Any failure means
   return code 16 and no `ACCOUNTS.NEW`.

## Evidence

- 28 of the first 50 new tests failed on the old program. All 54 pass now.
- 20 of those are seeded random batches of 300 transfers each, compared with
  the reference ledger. They passed *before* the fix too, which supports the
  claim that the transfer rules were already right.
- The 31 saved attack batches are still blocked, on macOS and on a
  Raspberry Pi.

## What to take from it

- Ask what a test harness *cannot* send, not only what it did send.
- A bounds check without an `ELSE` turns a crash into silent data loss.
- For a batch job, return code 0 is a claim. Test it like any other output.
- In a migration, compare how the two programs treat damaged files, not just
  their output on good ones. A Java port that reads whole lines would process
  the 172-byte line differently from the COBOL original.

## What is not proven

- **z/OS.** These are GnuCOBOL `LINE SEQUENTIAL` files. z/OS batch files are
  normally fixed-length records, so the overlong-line and `CLOSE` behaviour
  should not be assumed there. The missing `ELSE` is plain program logic.
- **Completeness.** These are the file faults we thought of. The bank also
  still holds at most 500 accounts. It now refuses the 501st out loud.

## Reproduce

From the root of the repository, with GnuCOBOL 3.2:

```sh
D=$(mktemp -d)
git show 7e0c07b:bank/BANKSAFE.cbl > $D/old.cbl
cobc -x -o $D/old $D/old.cbl
cobc -x -o $D/new bank/BANKSAFE.cbl
cd $D
awk 'BEGIN { for (i = 1; i <= 501; i++) printf "A%-7d%-20s%011d\n", i, "Test", 1000 }' > ACCOUNTS.DAT
echo A1 > SESSION.DAT
: > TXNS.DAT
./old; echo "old: return code $?, $(wc -l < ACCOUNTS.NEW) of 501 accounts"
./new; echo "new: return code $?"; ls ACCOUNTS.NEW
```

The full suite is `bank/tests/test_banksafe_io.py`:
`cd bank && python3 -m pytest tests/test_banksafe_io.py`.

The earlier study, about an amount that reads 1.00 and moves 24.00, is
[`CASESTUDY-ledger.md`](CASESTUDY-ledger.md).
