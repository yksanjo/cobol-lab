# migsem: migration-semantics corpus

Small COBOL programs, each showing **one** behaviour that a translation to
Java, Python or another language plausibly gets wrong. Each case contains:

| File | What it is |
|---|---|
| `*.cbl` | the program: one hazard, under 30 lines, output by `DISPLAY` |
| `expected_output.txt` | what GnuCOBOL actually printed, blessed after reading it |
| `naive.py` | a plausible line-by-line translation, which prints something else |
| `meta.yaml` | the hazard, the translator failure, flag variants, what is not verified |

```sh
sh migsem/check.sh                     # build, run, compare; naive must differ
python3 bank/migsem_run.py             # same, streamed to the live console
python3 migsem/score_translators.py --model sonnet --samples 3   # real models
python3 migsem/new_case.py new  <case-id> <PROGID>
python3 migsem/new_case.py show <case-id>
python3 migsem/new_case.py bless <case-id>
```

## Rules for a case

1. **One hazard per program.** If it needs two `DISPLAY` lines to show the
   contrast (with and without `ROUNDED`), fine; if it shows two hazards,
   split it.
2. **Expected output comes from the compiler, never from memory.** `show`
   prints it; you read it; `bless` writes it. Drop the case if the output
   does not really show the hazard.
3. **Prove the translator failure.** `naive.py` is how a translator,
   human or model, would plausibly write it, not a straw man. `bless` and
   `check.sh` refuse a case whose naive version prints the same output.
4. **Deterministic.** No current date, no uninitialised memory unless that
   is the hazard.
5. **Record the flags.** Run `-std=ibm`, `-debug` and any flag that
   matters, and write down what changes in `flag_variants`. Do not guess.
6. **Say what is not verified.** Everything here is GnuCOBOL 3.2.0 on
   ASCII machines. `zos_verified` stays empty until the case has run on
   IBM Enterprise COBOL.

## Do real models get these wrong? Mostly not.

`score_translators.py` gives a model only the COBOL source (never the
expected output, notes or `naive.py`), asks for a Python 3 translation of
the logic, runs it, and compares stdout with the compiler's. The prompt
names the target, GnuCOBOL 3.2 with default options. 3 samples per case,
run 2026-12-23:

| | Sonnet | Haiku |
|---|---|---|
| correct translations | 39 / 48 | 41 / 48 |
| cases right in all 3 samples | 12 / 16 | 13 / 16 |
| answer printed as literals, not translated (scored not correct) | 2 | 0 |

What failed, read translation by translation:

- **redefines-value-ignored: 0 of 6.** Every translation prints `1234`;
  GnuCOBOL prints `0000`. A consistent, silent mistranslation.
- **fixed-width-record-truncation: 0 of 6.** For an overlong record the
  models report file status `00` (Haiku twice `04`); GnuCOBOL reports
  `06`. Weaker evidence: `06` is GnuCOBOL's code, and IBM's may differ.
- **intermediate-precision-order: Sonnet 2 of 3.** One translation printed
  `A * C / B` as `1.00` instead of `100.00`: a real money bug, introduced
  by the translation.
- **overpunch-trailing-sign: Sonnet 1 of 3.** One translation displayed the
  value as `12s` (the stored bytes) where COBOL displays `-123`; another
  printed precomputed literals.
- **ebcdic-collating-sequence: Haiku 2 of 3.** One translation was not
  valid Python.

Everything else, including rounding, binary truncation, padding, the stray
period, the debugging line, column 72 and the 1.00 -> 24.00 decoding, was
translated correctly every time. So `naive.py` shows that a hazard exists,
**not** that current models fall for it: for most cases they do not.
Short, single-hazard programs with the compiler named are textbook
questions.

**A harness lesson, kept on record.** The first run asked only for a
program that prints the same output. Sonnet then worked out the answer and
printed literals in 44 of 48 cases (`print("BYTES: 12s")`): right output,
no translation. That run is kept in `results/v1-prompt/`. It shows Sonnet
knows the semantics, but it is not a translation score. The prompt now
asks for the logic, and the scorer marks literal-only answers as
`precomputed`.

Not tested: hazards buried in long, realistic programs; prompts that do
not name the dialect; vendor translation tools; IBM Enterprise COBOL as
the reference. Every translation is kept in `results/` for audit.

## Progress: 16 of 50

★ = highest migration impact. Done cases are linked.

**Numbers and arithmetic**
- [x] [comp3-truncation-default](corpus/comp3-truncation-default)
- [x] [sign-loss-unsigned-move](corpus/sign-loss-unsigned-move)
- [x] [nondigit-display-numeric](corpus/nondigit-display-numeric) (found by the ledger attacker)
- [x] ★ [rounded-negative-half](corpus/rounded-negative-half): `ROUNDED` −2.5 → −3; Python `round` → −2
- [x] ★ [binary-comp-truncation](corpus/binary-comp-truncation): `PIC 9(4) COMP` 9999 + 1 → 0000
- [x] ★ [intermediate-precision-order](corpus/intermediate-precision-order): 100 / 3 × 3 = 99.99, 100 × 3 / 3 = 100.00
- [x] ★ [overpunch-trailing-sign](corpus/overpunch-trailing-sign): −123 stored as `12s`
- [ ] integer target without `ROUNDED`
- [ ] high-order loss without `ON SIZE ERROR`
- [ ] `MOVE` to a shorter numeric field
- [ ] leading vs trailing separate sign bytes
- [ ] packed-decimal sign nibble
- [ ] `DIVIDE ... REMAINDER` with negatives
- [ ] numeric editing (`CR`/`DB`, `BLANK WHEN ZERO`, floating `$`)
- [ ] `COMP-2` vs decimal: 0.1 + 0.2
- [ ] `FUNCTION NUMVAL` on odd input

**Text**
- [x] ★ [space-padded-compare](corpus/space-padded-compare): `"ABC   " = "ABC"` is TRUE
- [x] ★ [ebcdic-collating-sequence](corpus/ebcdic-collating-sequence): `"9" > "Z"` in EBCDIC
- [ ] space padding and right truncation on `MOVE`
- [ ] `JUSTIFIED RIGHT`
- [ ] `STRING DELIMITED BY SPACE`
- [ ] `UNSTRING` with several delimiters, `COUNT`, `TALLYING`
- [ ] `INSPECT TALLYING` `LEADING` vs `ALL`
- [ ] `HIGH-VALUES` / `LOW-VALUES`
- [ ] reference modification out of range
- [ ] numeric vs alphanumeric comparison

**Data layout**
- [x] [fixed-width-record-truncation](corpus/fixed-width-record-truncation)
- [x] ★ [redefines-value-ignored](corpus/redefines-value-ignored): `VALUE` on `REDEFINES` silently wiped
- [x] ★ [subscript-out-of-bounds](corpus/subscript-out-of-bounds): writes into the next field
- [ ] `OCCURS DEPENDING ON` group move
- [ ] group `MOVE` skips numeric conversion
- [ ] `INITIALIZE` and `FILLER`
- [ ] 88-level `THRU` ranges
- [ ] `66 RENAMES`
- [ ] uninitialised `WORKING-STORAGE`
- [ ] `REDEFINES`: one set of bytes, two readings

**Control flow**
- [x] ★ [stray-period-ends-if](corpus/stray-period-ends-if): indentation lies
- [ ] `PERFORM THRU` fall-through
- [ ] `PERFORM VARYING` variable after the loop
- [ ] `NEXT SENTENCE` vs `CONTINUE`
- [ ] `WORKING-STORAGE` persists across `CALL`s
- [ ] `BY REFERENCE` vs `BY CONTENT`
- [ ] `EVALUATE ... ALSO` and `WHEN` order

**Files and dates**
- [x] ★ [two-digit-year-compare](corpus/two-digit-year-compare): `"000101" < "991231"`
- [ ] line-sequential write strips trailing spaces
- [ ] `INTEGER-OF-DATE` and leap years

**Source format**
- [x] [column-72-source-limit](corpus/column-72-source-limit)
- [x] ★ [debugging-line-column-7](corpus/debugging-line-column-7): `D` lines are comments by default
- [ ] literal continuation, `COPY REPLACING`

The five original cases do not have `naive.py` yet.
