# Held-out gold check sheet (J3, decision D9)

Spec: [v5.0.11_native_schema_x2_x5.md](specs/v5.0.11_native_schema_x2_x5.md), job J3. Filings: the 35 frozen held-out seq_ids in [measurement_foundation.md](measurement_foundation.md) section 4.
Method: each PDF was read with pypdf (all 35 have a text layer, 1 to 4 pages) and labelled BEFORE the key row was opened. The label was then compared with `data/corpora/evaluation_key.csv` (event, value, execution_months) and `evaluation_key_fields.csv` (currency_iso, source_quote). No gold, code or prompt was changed; no rule, prompt or synonym was written.

Value is compared as native amount and currency as printed against the key (`value_inr`, plus `contract_value`/`currency` where filled). Execution is the completion window, not the contract tenure. "Key" columns show what the key holds today.

## Result

- Event: 35 of 35 agree (all `new_order`; ACMESOLAR 106833479 is a PPA and the only event I held with doubt).
- Value: 34 of 35 agree. One basis disagreement (GPTINFRA 106471613, JV share vs whole-JV headline).
- Execution months: 30 of 35 agree. Four are range windows where the key is blank (MARSONS, ABCOTS, MAHEPC) or a tenure-like window the key fills (NEWGEN).
- Overall verdict: 30 agree, 5 disagree. All 5 are judgement calls, none is an arithmetic or scale error.

## Per filing

| seq_id | ticker | my label (event / value as printed / execution) | key label (event / value_inr, native / months) | verdict | reason for disagreement |
|---|---|---|---|---|---|
| 106870365 | REFEX | new_order / no amount / 24 | new_order / blank / 24 | agrees | |
| 106592735 | MARSONS | new_order / INR 15,38,34,500 incl GST / 3 to 6 months (range) | new_order / 153,834,500 / blank | disagrees | Filing gives a 3 to 6 month range; key leaves it blank (judgement on range windows). |
| 106530063 | KERNEX | new_order / INR 411.17 Cr / 12 | new_order / 4,111,700,000 / 12 | agrees | |
| 106611968 | NEWGEN | new_order / GBP 1,125,608 (INR 14.47 Cr printed) / blank (3.5 years is the agreement term) | new_order / 144,700,000, GBP 1,125,608 / 42 | disagrees | Key takes 3.5 years (42) from the "time period" field, which reads as agreement tenure; README does not list this row among the removed tenure labels. Value and currency agree. |
| 106528782 | SUBEXLTD | new_order / USD 1.25M / blank (3-year contract) | new_order / 113,175,000, USD 1,250,000 / blank | agrees | |
| 106610533 | OSWALPUMPS | new_order / INR 162.06 Cr incl GST / 12 | new_order / 1,620,600,000 / 12 | agrees | |
| 106656141 | BCPL | new_order / INR 4.72 Cr (47,230,000) incl GST / 18 | new_order / 47,230,000 / 18 | agrees | |
| 106749272 | ABCOTS | new_order / INR 10.17 Cr / 2 to 3 months (range) | new_order / 101,700,000 / blank | disagrees | Filing gives a 2 to 3 month range; key leaves it blank (judgement on range windows). |
| 106779613 | KRYSTAL | new_order / INR 65,835,987 incl GST / blank (1-year contract period) | new_order / 65,835,987 / blank | agrees | |
| 106862055 | CAPACITE | new_order / INR 670.43 Cr excl GST / 42 | new_order / 6,704,300,000 / 42 | agrees | |
| 106714865 | CPEDU | new_order / INR 35.75 Cr / blank (2-year term) | new_order / 357,500,000 / blank | agrees | |
| 106538367 | BHEL | new_order / range Rs 1200 to 1500 Cr, no point value / 39 | new_order / blank / 39 | agrees | |
| 106471613 | GPTINFRA | new_order / JV: company share 26% = INR 469.16 Cr (total 1,804.48 Cr) / 36 | new_order / 18,044,800,000 (whole-JV headline) / 36 | disagrees | Basis: key uses the whole-JV headline (1,804.48 Cr); I labelled the company's 26% share. Same policy question as ASHOKA, where I also took the whole bid price. Needs a user rule: whole JV or company share. |
| 106792568 | VASCONEQ | new_order / INR 660.79 Cr incl taxes / 30 | new_order / 6,607,900,000 / 30 | agrees | |
| 106829538 | RAILTEL | new_order / INR 273,805,705 excl tax / blank (end date only) | new_order / 273,805,705 / blank | agrees | |
| 106542690 | SIGNPOST | new_order / PPP concession; size field says gross ad revenue approx Rs 450 Cr (also 16.38 Cr annual fee, over 250 Cr to Authority) / blank (10-year concession) | new_order / 4,500,000,000 / blank | agrees | Value follows the "broad consideration or size" field (450 Cr). Note: the fields-file source_quote carries the 16.38 Cr annual-fee line, not the 450 Cr line. |
| 106466115 | ASTRAMICRO | new_order / INR 171.38 Cr incl taxes / 18 | new_order / 1,713,800,000 / 18 | agrees | |
| 106872008 | EMSLIMITED | new_order / INR 2,595.55 lakh excl TCS / 12 (1-year operating contract, ambiguous) | new_order / 259,555,000 / 12 | agrees | Execution is borderline between window and tenure. |
| 106485155 | DEVIT | new_order / INR approx 1.90 Cr / 2 | new_order / 19,000,000 / 2 | agrees | Note: `currency_iso` is none in the fields file though the filing prints "Cr" (INR). |
| 106761659 | STLTECH | new_order / USD 288M / blank (CY27 to CY29 supply term) | new_order / 27,472,320,000, USD 288,000,000 / blank | agrees | |
| 106465322 | ASHOKA | new_order / JV (Ashoka 26%); bid price INR 1,815.79 Cr excl GST / 48 (design-build; plus 10-year O&M) | new_order / 18,157,900,000 / 48 | agrees | Whole-JV basis, see GPTINFRA. |
| 106462445 | HFCL | new_order / USD 72.96M (INR 656.10 Cr printed) / blank (November 2026 is a date) | new_order / 6,561,000,000, USD 72,960,000 / blank | agrees | |
| 106698975 | CSM | new_order / INR 32.08M = 32,080,000 / 12 | new_order / 32,080,000 / 12 | agrees | |
| 106480300 | LT | new_order / no amount (only "Significant" class) / blank | new_order / blank / blank | agrees | |
| 106525138 | SEPC | new_order (LOI) / no amount / blank | new_order / blank / blank | agrees | |
| 106511594 | HAL | new_order / "exceeding Rs 1800 Cr" = 18,000,000,000 (floor) / blank ("by 2027" is a date) | new_order / 18,000,000,000 / blank | agrees | Floor value, not an exact amount. |
| 106550687 | MCLOUD | new_order / INR 49,921,345 / 3 months (cover letter) vs 8 weeks (annexure) | new_order / 49,921,345 / 3 | agrees | The filing is internally inconsistent on the window; key follows the cover letter. |
| 106643050 | HFCL | new_order / INR approx 135.09 Cr incl GST / blank (5-year AMC) | new_order / 1,350,900,000, INR 1,350,900,000 / blank | agrees | |
| 106874717 | AGASTYAEN | new_order / INR 800,921,739 incl taxes / approx 5 months (150 days from land allotment) | new_order / 800,921,739 / 5 | agrees | Customer is a step-down subsidiary of the listed entity (related party); not a labelling issue. |
| 106763604 | MARINE | new_order / INR 229.73 Cr excl taxes / 15 | new_order / 2,297,300,000 / 15 | agrees | |
| 106471697 | REFEX | new_order / no amount (148 MW WTG supply by subsidiary) / blank ("by September 2026" is a date) | new_order / blank / blank | agrees | |
| 106869659 | VASCONEQ | new_order / INR 195 Cr excl taxes / 24 | new_order / 1,950,000,000 / 24 | agrees | |
| 106556031 | MAHEPC | new_order / INR 2.22 Cr approx excl taxes / 6 to 12 months from site handover (range) | new_order / 22,200,000 / blank | disagrees | Filing gives a 6 to 12 month range; key leaves it blank (judgement on range windows). |
| 106833479 | ACMESOLAR | new_order (PPA with NTPC, voluntary; event is my least certain label) / no amount (400 MW at Rs 4.37 per unit) / blank (SCSD date, 25-year tenure) | new_order / blank / blank | agrees | Note: fields file shows `currency_iso` INR with no contract amount. |
| 106646041 | SAIPARENT | new_order / USD 11,000,000 (INR 104.50 Cr printed at Rs 95) / blank (10-year contract term) | new_order / 1,045,000,000, USD 11,000,000 / blank | agrees | |

## Decisions for the user

The three range rows (MARSONS 106592735, ABCOTS 106749272, MAHEPC 106556031) share one question: should a range window stay blank, or take a bound? Decision: stay blank (2026-12-16, "go ahead" on recommendation)

NEWGEN 106611968: keep 42 or blank it as tenure? Decision: blanked as tenure (done in evaluation_key.csv)

GPTINFRA 106471613 (and ASHOKA 106465322): whole-JV amount or company share? Decision: keep whole-JV amount

Optional follow-ups (not disagreements): DEVIT `currency_iso` none should be INR; ACMESOLAR PPA event class; SIGNPOST source_quote does not carry the 450 Cr line. Decision: ____
