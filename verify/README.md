# equivcheck: does the converted program behave like the COBOL one?

A migration team converts a COBOL program to Java or Python. `equivcheck`
runs the original and the conversion on the same inputs and compares
everything each produces: standard output, exit code, and every file it
writes. The verdict comes from running both programs, not from reading
them or from a model.

```sh
# your program and its conversion; one test case per folder in cases/
python3 verify/equivcheck.py --cobol PAYROLL.cbl \
    --candidate "java -jar payroll.jar" --inputs cases/ --out report

# a prebuilt original (another compiler, or a build you already trust)
python3 verify/equivcheck.py --cobol-binary ./payroll \
    --candidate "python3 payroll.py" --inputs cases/ --out report

# demo: every migsem corpus case against its naive translation
python3 verify/equivcheck.py --corpus --out report
```

Each case folder holds the files the program reads, at the paths it reads
them, plus an optional `stdin`. Both programs start from a fresh copy of
the same folder. The report (`report.md` and `report.json`) records the
source hashes, the compiler version and, for every case, the first
difference in output or in each file written.

## What it is and is not

- It compares behaviour on the inputs you give it. It cannot prove two
  programs equal on every input, which is undecidable. Better inputs find
  more: the migsem corpus and the ledger attacker are sources of hard ones.
- It runs on GnuCOBOL. The original's behaviour on IBM Enterprise COBOL can
  differ (see each corpus case's `not_verified`), so for a real migration
  the original should be a build or a recorded run that matches production.
- The candidate command runs as given, with a 60-second timeout, in a
  scratch folder. Only point it at code you are prepared to run.

`python3 -m pytest verify/tests` runs its tests without a COBOL compiler.
