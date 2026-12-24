# LedgerDiff: build plan

**One sentence:** an independent, adversarial check that a changed COBOL
batch program (patched, recompiled, or translated to Java) still moves money
exactly like the original, with evidence an auditor can verify.

This plan builds on the LedgerDiff draft (differential testing, the old
program as the judge, no model in the verdict). It changes four things: it
validates before building, sizes the work for one person, closes the
migration gaps (a non-COBOL candidate, compiler differences), and takes a
position the big vendors do not occupy: **independent** verification.

---

## 1. Evidence that the problem has value

### Failed changes to core banking systems are expensive and regulated

- **TSB, UK, 2018.** A migration to a new banking platform disrupted a
  "significant proportion" of 5.2 million customers, some until December
  2018. In December 2022 the FCA and PRA fined TSB **£48.65m** for failing
  to organise and control the migration and manage its operational risks,
  on top of £32.7m already paid to customers.
  ([FCA](https://www.fca.org.uk/news/press-releases/tsb-fined-ps4865m-operational-resilience-failings),
  [Bank of England](https://www.bankofengland.co.uk/news/2022/december/tsb-fined-for-operational-resilience-failings))
  Not a COBOL translation failure, but the clearest public price of a
  failed core-banking change.
- **Commonwealth Bank of Australia.** Its core banking replacement was
  announced at A$580m over four years and reported at **A$1.1bn** after a
  one-year extension, replacing systems over 45 years old.
  ([Finextra](https://www.finextra.com/newsarticle/22257/cba-extends-core-banking-deadline-by-one-year-as-costs-skyrocket),
  [CBA 2008 release](https://www.commbank.com.au/about-us/shareholders/pdfs/2008-asx/Core_banking_modernisation_media_release_28april2008.pdf))
- **EU regulation now requires verified change.** DORA (Regulation (EU)
  2022/2554) requires ICT change-management procedures (Art. 9(4)(e)); the
  supporting RTS, Delegated Regulation (EU) 2024/1774, Art. 17, details
  them, including verification of changes to software and systems.
  Malta's regulator stresses governance, segregation of duties and
  "comprehensive record-keeping".
  ([EUR-Lex RTS](https://eur-lex.europa.eu/eli/reg_del/2024/1774/2024-06-25/eng/pdf),
  [MFSA](https://www.mfsa.mt/publication/ict-change-management-under-the-digital-operational-resilience-act-dora/))
  Check the article wording in the official text before quoting it.
- **Public sector too.** GAO keeps finding critical federal legacy systems
  in need of modernisation (11 of 69 in GAO-25-107795), several in COBOL
  (GAO-19-471). ([GAO-25-107795](https://www.gao.gov/products/GAO-25-107795),
  [GAO-19-471](https://www.gao.gov/assets/gao-19-471.pdf))

### COBOL is still where the money runs

The widely repeated figures (about 43% of banking systems, 95% of ATM
swipes, 220 billion lines) trace to a Reuters graphic of uncertain date and
scope; a Micro Focus survey put lines in production at 775–850 billion.
They are estimates, not measurements: use them as context, never as proof.
([BMC summary](https://www.bmc.com/blogs/cobol-trends/))

### AI translation is making changes faster than they can be checked

- **AWS Transform for mainframe** went GA in May 2025: agentic COBOL/JCL to
  Java, "millions of lines" refactored.
  ([AWS](https://aws.amazon.com/about-aws/whats-new/2025/05/aws-transform-mainframe-generally-available))
- **IBM watsonx Code Assistant for Z** translates COBOL to Java on IBM Z.
  ([TechRepublic](https://www.techrepublic.com/article/ibm-watsonx-code-assistant/))
- IBM's own researchers note that proving two programs equivalent is
  **undecidable**, so translation quality needs a set of checks, not one
  proof. ([arXiv 2507.23356](https://arxiv.org/html/2507.23356v1))

### The demand is proven: vendors are building equivalence testing themselves

- **Google Cloud Dual Run** runs the mainframe and the cloud replacement in
  parallel and compares online and batch outcomes, replaying live
  production events. Santander is a named user.
  ([Google docs](https://docs.cloud.google.com/mainframe-dual-run/docs/dual-run-overview),
  [Network World](https://www.networkworld.com/article/3676281/google-cloud-service-aims-to-ease-mainframe-migration.html))
- **IBM** says WCA for Z generates tests comparing the new Java with the
  original COBOL, and IBM Research published a symbolic-execution method
  that generates COBOL unit tests and runs them as JUnit against the Java.
  ([IBM](https://www.ibm.com/products/watsonx-code-assistant-z/pricing),
  [arXiv 2504.10548](https://arxiv.org/abs/2504.10548v1))
- **AWS Transform** has added automated testing.
  ([AWS News Blog](https://aws.amazon.com/jp/blogs/aws/aws-transform-for-mainframe-introduces-reimagine-capabilities-and-automated-testing-functionality/))

### What this lab has shown (small, but ours and reproducible)

- A record that reads `1.00` moves **24.00** in a default GnuCOBOL build,
  and cobolwork 0.9.0 reports nothing (`bank/CASESTUDY-ledger.md`).
- "Fixed" code still failed 21 of 25 adversarial batches; the fix
  (`BANKSAFE`) now agrees with the reference on all 31.
- Real models (Sonnet, Haiku) translated most textbook hazards correctly
  (39–41 of 48), but both failed **every time** on `VALUE` with `REDEFINES`,
  and one Sonnet translation turned **100.00 into 1.00**
  (`migsem/README.md`).

### What the evidence does NOT show

- No bank, vendor or auditor has said they would use or pay for this.
- Google, IBM and AWS already offer equivalence testing, and they own the
  migration relationship.
- Nothing here has run on z/OS or on a real bank's code.

**Conclusion:** the problem is real, regulated and expensive, and money is
being spent on it. Whether an independent tool has a place next to the
vendors is the open question, and the plan is built to answer it cheaply.

---

## 2. Position: independent and adversarial

The vendors check their own output, mostly by **replaying** recorded
traffic or tests. Two gaps follow:

1. **Independence.** The translator should not be the only one checking
   the translation. Banks under DORA need segregation of duties, and
   auditors and second-line risk teams need evidence that does not come
   from the vendor being checked. LedgerDiff is vendor-neutral: any
   baseline, any candidate.
2. **Adversarial inputs.** Replay tests what production already sent.
   Translation bugs hide in what it has not sent yet: boundary amounts,
   malformed fields, sign and overflow edges, batch shapes such as
   fan-out and self-transfer. Generating those is what this lab already
   does.

Target users, in order: (1) independent QA / verification firms on
migration projects, (2) bank second-line risk and internal audit, (3)
mid-size banks and processors migrating without a hyperscaler.

---

## 3. Architecture

The draft's architecture, with these changes:

| Draft | Change | Why |
|---|---|---|
| Both runners are sandboxed GnuCOBOL | The candidate runner runs **any command** (Java, Python, COBOL) | Migrations produce Java, not COBOL |
| Normalizer for formats and timestamps | Normalizer also bridges **encodings**: EBCDIC vs ASCII, packed decimal vs text numbers, sign conventions | The hardest part of comparing across languages |
| — | **Compiler-difference registry**, seeded from the migsem corpus | GnuCOBOL is not IBM Enterprise COBOL; known differences must be labelled, not reported as findings |
| Severity by financial impact | Severity also by **reachability**: could this input pass upstream validation? | Garbage-in divergences nobody can trigger are noise |
| No LLM | LLM as an **input generator only**, never the judge | Reuses the ledger attacker; verdicts stay deterministic |
| Build a copybook parser | **Evaluate existing parsers first** (Cobrix, JRecord); build a small Python subset parser only if they don't fit | Don't rebuild what exists |

```
copybooks / FDs ─► record schema ─► generators ─────────────► input corpus (seeded)
                                     ├ schema: random, boundary, sign, overflow
                                     ├ migsem hazards: one generator per case
                                     └ ledger graphs: chain, fan-out, self-loop...
                                                                  │
                         ┌────────────────────────────────────────┴───────┐
                  baseline runner (COBOL)                    candidate runner (any command)
                         └──────────────► artifacts ◄─────────────────────┘
                              files, balances, reports, exit codes, abends
                                              │
                             normalizer (encodings, policy) + compiler-difference registry
                                              │
                             comparator ─► divergence ─► severity (impact × reachability)
                                              │
                                    evidence pack (JSON) ─► CI exit code
```

### What carries over from this lab

| Lab piece | Becomes |
|---|---|
| `ledger/runner.py` judge, conservation checks | Comparator's financial checks (balance, conservation, lost or duplicate posting) |
| `ledger/regression.json` + `ledger_replay.py` | Regression corpus per program pair |
| `ledger/agent.py` attacker | Graph-shaped input generator |
| migsem corpus (16 cases) | Compiler-difference registry and hazard generators |
| `migsem/score_translators.py` | Source of candidate translations for benchmarks |
| Experiment console | Demo and pilot view |

---

## 4. Phases (one person)

### Phase 0: spike and discovery, weeks 1–3 (in parallel)

**Spike:** find one real, explained divergence in real code.
1. Clone AWS CardDemo; try to build its batch programs (`CB*`) on GnuCOBOL.
   Record every build gap. Timebox: 3 days. If it won't build, use one
   that does, or fall back to the bank.
2. Pick one batch program. Write its record layout by hand and a schema
   generator for its input file.
3. Run it as baseline against (a) planted mutations and (b) a Java or
   Python translation made by a model.
4. Write up every divergence: input, both outputs, cause, financial effect.

**Discovery:** 10 conversations with people who test COBOL changes or
migrations (QA firms, migration consultants, bank risk teams). Ask:
- How do you show a migrated or patched batch job is equivalent today?
- What do Dual Run / vendor tests leave you unsure about?
- Who signs off, and what evidence do they want?
- Would an independent check change a decision or a timeline?

**Decision at week 3–4:**

| Spike | Discovery | Decision |
|---|---|---|
| Real divergence found | ≥ 3 people want independent evidence | Build the MVP |
| Real divergence found | Little interest | Publish the case study, stop |
| Nothing found | Interest | Harder targets (bigger programs, real translator output) for 2 weeks, then decide again |
| Nothing found | Little interest | Stop; keep the lab as a portfolio piece |

### Phase 1: schema and generators, weeks 4–6

- Copybook / FD parser (existing library or a small subset): PIC X / 9 /
  S9, COMP, COMP-3, SIGN clauses, OCCURS, simple REDEFINES; an explicit
  report of what is unsupported.
- Generators: schema-random, boundary, the migsem hazards, ledger graphs.
  Same seed, same corpus.

### Phase 2: runners, comparator, evidence, weeks 7–9

- Baseline and candidate runners (any command), no network, time and
  memory limits, temp working directory per run.
- Normalizer with an encoding bridge and a policy file; the
  compiler-difference registry.
- Comparator and severity:

  | Severity | Examples |
  |---|---|
  | Critical | balance mismatch, lost or duplicate posting, sign error, money created |
  | High | record count or return-code mismatch, abend on one side only |
  | Medium | report total or rounding difference |
  | Low | formatting only |

  Downgraded one level when the input could not pass upstream validation.
- Evidence pack: seed, inputs, binary and source hashes, tool versions,
  both outputs, the diff, severity. `ledgerdiff verify` re-runs it.
- CLI: `ledgerdiff run` exits non-zero on critical or high, so it works in
  any CI.

### Phase 3: proof, weeks 10–12

- CardDemo batch suite end to end (or the programs that build).
- Benchmark: planted mutations (detection rate) and model translations
  (divergences found, false positives on identical binaries = 0).
- Public case study: what it found, what it missed, what is not verified.
- Two design partners from Phase 0, on non-production code.

### Later, only if pilots ask for it

Coverage-guided generation (GnuCOBOL tracing), SARIF / JUnit output,
signed manifests and an audit log, on-prem packaging, DB2 / VSAM stand-ins,
a z/OS baseline via IBM Z Xplore, and control mapping (DORA change
management) for the evidence pack.

---

## 5. Metrics and stop rules

| Metric | Target by week 12 |
|---|---|
| Real divergences found in code we did not write | ≥ 1, explained |
| False positives on identical binaries | 0 |
| Planted-mutation detection | ≥ 90% |
| Findings reproducible from the evidence pack | 100% |
| Time to first result on a new batch program | < 1 day |
| People who asked to try it | ≥ 2 |

**Stop** if, at week 4, there is no real divergence and no interest, or if,
at week 12, no one has asked to try it.

---

## 6. Risks

| Risk | Mitigation |
|---|---|
| Vendors already cover it | Position as independent and adversarial; ask in discovery whether that gap is real |
| CardDemo won't build on GnuCOBOL | 3-day timebox; document gaps; use programs that do build |
| GnuCOBOL vs IBM differences produce false findings | Compiler-difference registry; label, don't report; z/OS baseline later |
| Encoding bridge is harder than expected | Start with ASCII Java candidates; add EBCDIC and packed decimal per pilot need |
| Noise from impossible inputs | Reachability-aware severity |
| One person, limited time | Phase 0 decides before any product work |
| Running untrusted candidate code | No network, limits, temp dirs; containers before any partner code |

---

## Sources

- FCA: [TSB fined £48.65m](https://www.fca.org.uk/news/press-releases/tsb-fined-ps4865m-operational-resilience-failings); Bank of England: [news release](https://www.bankofengland.co.uk/news/2022/december/tsb-fined-for-operational-resilience-failings)
- Finextra: [CBA core banking costs](https://www.finextra.com/newsarticle/22257/cba-extends-core-banking-deadline-by-one-year-as-costs-skyrocket); CBA: [2008 release](https://www.commbank.com.au/about-us/shareholders/pdfs/2008-asx/Core_banking_modernisation_media_release_28april2008.pdf)
- EUR-Lex: [Delegated Regulation (EU) 2024/1774](https://eur-lex.europa.eu/eli/reg_del/2024/1774/2024-06-25/eng/pdf); MFSA: [ICT change management under DORA](https://www.mfsa.mt/publication/ict-change-management-under-the-digital-operational-resilience-act-dora/)
- GAO: [GAO-25-107795](https://www.gao.gov/products/GAO-25-107795), [GAO-19-471](https://www.gao.gov/assets/gao-19-471.pdf)
- BMC: [COBOL trends](https://www.bmc.com/blogs/cobol-trends/)
- AWS: [Transform for mainframe GA](https://aws.amazon.com/about-aws/whats-new/2025/05/aws-transform-mainframe-generally-available), [automated testing](https://aws.amazon.com/jp/blogs/aws/aws-transform-for-mainframe-introduces-reimagine-capabilities-and-automated-testing-functionality/), [CardDemo](https://aws.amazon.com/blogs/opensource/introducing-open-source-aws-carddemo-for-mainframe-modernization)
- IBM: [WCA for Z](https://www.ibm.com/products/watsonx-code-assistant-z/pricing); TechRepublic: [COBOL-to-Java](https://www.techrepublic.com/article/ibm-watsonx-code-assistant/); arXiv: [2504.10548](https://arxiv.org/abs/2504.10548v1), [2507.23356](https://arxiv.org/html/2507.23356v1)
- Google Cloud: [Dual Run overview](https://docs.cloud.google.com/mainframe-dual-run/docs/dual-run-overview); Network World: [Dual Run](https://www.networkworld.com/article/3676281/google-cloud-service-aims-to-ease-mainframe-migration.html)
