# Provenance table

Every parameter in `geo_priors.json` and `victim_profiles.json` should have a
source: `{dataset, report, year, table_or_page}`. This file records what is
verified, what is not, and exactly where the gaps are.

**Status: 1 of 5 fields sourced. 4 open.**

A gap marked `UNSOURCED` is an open item, not a fact. Do not fill it from
memory — that is how a placeholder becomes a claim.

---

## Verified

### `timezone_offset` — SOURCED

| | |
|---|---|
| Source | IANA Time Zone Database (tzdata) |
| Year | current release |
| Table | zone offsets, standard time |
| Note | Factual, no calibration needed. Offsets are the standard-time value; DST is not modelled. |

### APP fraud typology *list* — SOURCED

| | |
|---|---|
| Source | FCA / Whitecap Consulting, *Authorised Push Payment (APP) Fraud Dataset Evaluation* |
| Year | 31 December 2024 |
| Page | 6 |
| URL | https://www.fca.org.uk/publication/external-research/app-fraud-dataset-evaluation-report.pdf |
| Extracted | Typologies: bank impersonation, police impersonation, family impersonation, advance fee, purchase scam. Later updates added romance scam and investment scam. |
| Note | This sources the **list of typology keys**, not their weights. |

### Dataset scale (context, not a parameter) — SOURCED

| | |
|---|---|
| Source | same report |
| Page | 6 |
| Extracted | 15 million transactions, 58 million data points, 61,000 fraud attempts over two years, 20,000 synthetic individuals |
| Also | APP fraud losses reached £485 million in 2022 (p.4) |

### ECB payment fraud rates — SOURCED, but does not cover our countries

| | |
|---|---|
| Source | ECB Statistical Data Warehouse, dataflow `PAY` |
| Series key | `PAY.{FREQ}.{REF_AREA}.{COUNT_AREA}.{TYP_TRNSCTN}.{RL_TRNSCTN}.F.N.{UNIT_MEASURE}` |
| Query | `https://data-api.ecb.europa.eu/service/data/PAY?format=csvdata&FRD_TYP=F` |
| Year | latest period 2025-S2 |
| Unit | `PN` with `UNIT_MULT=6` — fraud rate per million transactions |
| Extracted | 252 fraud observations, 18 reporting areas |

Latest fraud rate per million, by instrument (`CT0` = credit transfer,
`CP0` = card payments):

| Area | Instrument | Period | Rate per million |
|---|---|---|---|
| BE | CT0 | 2025-S2 | 0.0812 |
| ES | CT0 | 2025-S2 | 0.0625 |
| IT | CT0 | 2025-S2 | 0.0329 |
| SI | CT0 | 2025-S2 | 0.0028 |
| CY | CT0 | 2025-S2 | 0.0003 |
| IE | CP0 | 2025-S2 | 4.0417 |
| CZ | CP0 | 2025-S2 | 0.1920 |
| FI | CP0 | 2024-S2 | 0.0320 |
| GR | CP0 | 2025-S2 | 0.0230 |
| LV | CP0 | 2025-S2 | 0.0152 |
| MT | CP0 | 2025-S2 | 0.0093 |
| HR | CP0 | 2025-S2 | 0.0012 |

**Critical limitation:** the reporting areas are euro-area countries only
(AT BE BG CY CZ DE EE ES FI GR HR IE IT LV MT PT SI) plus aggregate `U2`.
**None of the ten countries in `geo_priors.json` (GB US DE IN NG PH BR AE ZA JP)
appear in the fraud series.** DE is in the dataflow but has no fraud
observation. So this cannot populate `cross_border_fraud_risk` for our prior
without a mapping we do not have.

---

## Open items

### `cross_border_fraud_risk` — UNSOURCED

| | |
|---|---|
| Wanted | Domestic vs cross-border fraud rate ratio by instrument; non-EEA counterparty ratio |
| Attempted | ECB `PAY` dataflow, `FRD_TYP=F` |
| Result | **Not available.** All 252 fraud observations have `COUNT_AREA=W0` (world aggregate). There is no domestic/cross-border split in the fraud series. |
| Also attempted | ECB card fraud report page — JS-rendered, no PDF located |
| Also attempted | Deriving cross-border share from `W1`/`W0` denominators — **rejected**: the W0/W1 relationship is inconsistent (shares >1, negative values), so they are different reporting bases, not a clean total/rest-of-world split |
| **Do not use** | The "7× domestic, 17× non-EEA" figures. These were stated from memory in an earlier draft and could not be verified. They are not citable. |
| Next step | ECB *Card payment fraud in SEPA* annual report PDF, or the ECB card fraud statistics page, read directly |

### `app_fraud_typology_prior` (the weights) — UNSOURCED

| | |
|---|---|
| Wanted | Loss and reimbursement share by scam type |
| Attempted | FCA/Whitecap report — sources the typology *list* only, no per-typology weights |
| Attempted | PSR APP fraud reimbursement dashboard — JS-rendered, no static data endpoint found |
| Attempted | UK Finance Annual Fraud Report — page is a portal, no extractable table |
| Next step | PSR quarterly APP fraud reimbursement data (CSV/XLSX download), UK Finance Annual Fraud Report PDF |

### Victim age-band / income distribution — UNSOURCED

| | |
|---|---|
| Wanted | Age band × scam type × outcome distribution, to replace uniform draws |
| Attempted | PSR reimbursement data — not accessible |
| Current state | `victim_profiles.json` draws traits independently and uniformly. This is a deliberate choice (see README, defect #3) but it is **not** a reference distribution. |
| Next step | PSR reimbursement data by age band |

### Regional loss scale (sanity check only) — UNSOURCED

| | |
|---|---|
| Wanted | Regional loss estimates, exposure rate, avg loss per incident |
| Sources named | UNODC SE Asia scam report; GASA Global State of Scams |
| Attempted | Not yet retrieved |
| Next step | Retrieve both; use only as a sanity check on level, not as a prior |

---

## What this means for the claim

The simulator is a **mechanism demo, not a predictor**. That claim does not
depend on the priors being sourced — it depends on the mechanism being
correct, which the diagnostic gate checks.

What the gaps do mean:

- `cross_border_fraud_risk` values in `geo_priors.json` are **placeholders**.
  They are a shape, not a distribution.
- The typology weights are **placeholders**.
- Any statement of the form "we predict X% of your customers fall for pretext
  Y" is **not defensible** and must not be made.

The calibration is what a partner provides in exchange for a pilot. The ask:

> We need your anonymized APP fraud case distribution — by customer geography
> segment, time zone, pretext type, payment corridor, amount band, and
> reimbursement outcome — to calibrate level, not structure.

---

## Rejected claims

Recorded so they do not re-enter. A rejection is a deliverable.

### "Cross-border fraud is 7x domestic; non-EEA is 17x"

| | |
|---|---|
| Status | **REJECTED** |
| Origin | stated from memory in an early draft of this project |
| Why rejected | could not be verified. The ECB `PAY` dataflow has no domestic/cross-border split in its fraud series (all 252 fraud observations are `COUNT_AREA=W0`). The ECB card-fraud report page is JS-rendered and no PDF was located. |
| Do not | reintroduce without a citation to a specific table or page |
| Where to look if needed | ECB *Card payment fraud in SEPA* annual report; ECB SDW card-fraud dataflow. **Only relevant if euro-area countries are added to the country list** — it cannot cover GB/US/IN/NG/PH/BR/AE/ZA/JP. |

### "ECB is the source for `cross_border_fraud_risk`"

| | |
|---|---|
| Status | **REJECTED as a scoping error** |
| Why | ECB is a euro-area dataflow. None of the ten countries in `geo_priors.json` were ever going to appear in it. The ECB fraud series covers AT BE BG CY CZ DE EE ES FI GR HR IE IT LV MT PT SI plus aggregate `U2` — and DE has no fraud observation. |
| Correction | ECB was never the right source for a global country list. It is the right source only if the country list switches to euro-area. |
| Consequence | `cross_border_fraud_risk` must be a **documented composite proxy**, not a single sourced field. See below. |

---

## The composite: `cross_border_fraud_risk`

No public dataset gives a direct "cross-border fraud rate by country". That
construct does not exist as a published series. So the field is decomposed
and re-derived as a documented composite:

```
cross_border_fraud_risk[c] =
    0.40 * normalize(Basel_AML[c])      # 0-10 -> 0-1
  + 0.30 * normalize(GASA_exposure[c])
  + 0.20 * normalize(GASA_avg_loss[c])
  + 0.10 * FATF_status[c]               # black=1, grey=0.5, none=0
```

**The weighting is a judgment, not a measurement.** It is recorded here with
its rationale so a reviewer can disagree with it explicitly rather than
discover it by accident.

Rationale for the weights:

- **0.40 Basel AML** — the only one of the four that is a per-country,
  annually-updated, methodologically documented risk score covering ~200
  jurisdictions. It measures ML/TF risk, not APP fraud, so it is a proxy for
  the *jurisdiction's* financial-crime risk, not the *victim's* exposure.
- **0.30 GASA exposure** — the closest thing to a direct measure: share of
  adults who encountered a scam. Survey-based, so noisy, but it is about
  scams rather than money laundering.
- **0.20 GASA avg loss** — severity, not frequency. Weighted lower because
  average loss is heavily skewed by a small number of large investment scams.
- **0.10 FATF status** — binary and coarse. It is a real signal but it
  collapses to three values, so it cannot carry much weight.

**Label: proxy, not direct measure.** This is defensible for a mechanism
demo. It is not a predictor claim and does not need to be.

### Sub-source status

| Sub-source | Countries covered | Status |
|---|---|---|
| Basel AML Index 2026 | 2 of 10 (US 4.17, IN 5.17) | **partial** — report PDF has prose + regional charts only; the full 247-jurisdiction table is in the JS-rendered online tool with no accessible API. Needs the Excel download. |
| GASA Global State of Scams 2026 | 1 of 10 (GB) | **partial** — per-country reports exist for UK, Malaysia, Indonesia, Thailand, Vietnam, Hong Kong, South Korea, Mexico, New Zealand. Not for the other 9 of our countries. Global headline: 75% encountered, 35% interacted, 9% lost money (58,900 adults, 42 markets). |
| FATF grey/black list | 0 of 10 | **blocked** — fatf-gafi.org is behind Cloudflare. |
| Global Organized Crime Index | 0 of 10 | **blocked** — api.ocindex.net is JS-rendered, no documented endpoint found. |

**The composite cannot be computed yet.** 2 of 10 countries have one of the
four sub-sources. The weights are defined so that each sub-source can land
independently, but no country currently has enough to produce a value.

### What would unblock it

1. Basel AML Index Excel download (free, requires the online tool) — gives
   all 10 countries in one file. **This is the single biggest unblock.**
2. GASA Global State of Scams 2026 full report PDF — may contain a
   per-market table for all 42 markets.
3. FATF list via a non-Cloudflare mirror, or manual transcription of the
   current grey/black list (it is short and changes slowly).

Until then `cross_border_fraud_risk` stays a placeholder and the claim stays
"mechanism demo, not predictor".
