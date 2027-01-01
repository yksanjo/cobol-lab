# Pilot: an independent behaviour check for COBOL conversions in Japan

**For:** companies that convert or verify COBOL systems and want to work
with Japanese banks, insurers and system integrators.

## The problem

Converted code is not the same as working code. NTT Data wrote in August
2026 that tools proving a conversion compiles, or reporting a conversion
rate, say little about whether it behaves correctly
([NTT Data, Aug 20, 2026](https://www.nttdata.com/jp/ja/trends/data-insight/2026/082001)).
In Factory's Legacy-Bench, AI agents believed they had succeeded in 97% of
the tasks they failed ([Factory, Apr 1, 2026](https://factory.com/news/legacy-bench)).

This lab shows the same pattern at small scale. A bank with every planted
bug fixed still ends with a wrong ledger on 26 of 31 attack batches, and a
record reading 1.00 moves 24.00 with no warning from a static scanner.

## What the pilot delivers, in 4 weeks

1. **Behaviour check on your programs.** `equivcheck` runs 5 to 10 of your
   COBOL programs and their conversions on the same inputs and reports
   every difference in output and files.
2. **Hard inputs.** Test cases drawn from the migsem corpus (16 hidden
   COBOL behaviours so far) and the ledger attacker, fitted to your
   programs.
3. **A bilingual report.** Findings in English and Japanese, written for a
   Japanese client's review, plus a 30-minute walkthrough.
4. **Introductions.** A short list of Japanese teams facing the same
   problem, and a first conversation with one, if the results support it.

## What is needed from you

Sample programs with their conversions and representative input files, or
a sandbox where both run. Nothing from production.

## Limits, stated up front

Results hold for the inputs tested; no tool proves two programs equal on
every input. The lab runs GnuCOBOL 3.2.0, not IBM z/OS. The code was built
with AI assistance and checked by running it; every claim here is
reproducible from the repository.

**Contact:** Yoshi Kondo, yoshi@musicailab.com. Fee and scope to agree.
