# Concepts Brief: replace value_inr with contract_value + ISO currency

Status: DRAFT for user approval. Date: 2026-12-16. Mode: BRAINSTORM, design only, no code changed.
Reviewers: six Haiku goldfish (design, codebase-details, zoom-out, comprehension, implementation-readiness, structural), standing in for Codex gpt-6-luna. Synthesis by Sonnet standing in for gpt-6-sol. Treat as reviewed by substitutes, not by the pinned models.
Coverage caveat: reviewers read parts of the repo; ensemble/ReAct code (classification.py 1144+), most of baselines/rendering/reporting, and the notebooks were checked by grep only. Line numbers below come from reviewers and need a quick re-check before a spec cites them.

## 1. Overview

Today the scored gold field is `value_inr` (data/corpora/evaluation_key.csv, 7 columns). It is partly FX-derived: for foreign-currency filings someone multiplied the native amount by a rate. The change replaces it with a native `contract_value` plus an ISO 4217 `currency`, with INR shown only as a report-time estimate.

Critique first: this is NOT a green-field schema change. Reviewers verified that most of it already exists in the code, and that the real cost sits in gold relabelling, scorer wiring, and a model-output change that needs GPU time.

What already exists (verified by reading code):
- The model already emits native amount and currency: `order_amount`, `amount_unit`, `currency_code`, `amount_qualifier` (classification.py:588-593, required at 617, validated 830-842). The prompt already says "do NOT convert" (651). FX conversion is deterministic code afterwards (`convert_amount_to_inr`, 951-957, 165).
- The scorer already has a native path: `source_amount`, `source_currency`, `source_scale`, `source_qualifier` (evaluation.py:213-228, 252-287), gated behind optional `use_case_*` gold columns, inactive for the shipped key.
- So `contract_value` would be a FOURTH amount representation next to `value_inr`, `source_amount` and `order_amount`. That is the main design smell. Prefer mapping onto the existing use-case fields over inventing new names.

What is genuinely new: the list-of-entries output with a primary flag, the basis field, ISO validation beyond the 14-value enum, per-currency totals, and the FX report fields.

## 2. Analysis

### 2.1 Blockers and majors found (deduplicated, by severity)

BLOCKER B1. Gold cannot be renamed into the new schema; it must be relabelled.
- `value_inr` is not consistently the printed amount. HFCL and IONEXCHANG reproduce from fx_rates_inr.csv within 0.01%. POWERMECH 106849534 (USD 52,119,109, gold 4.92bn = the filing's own INR equivalent, implied 94.39) and SAIPARENT 106646041 (implied 95.0) match no table row. Some rows are source-quoted INR, others converted, with no recorded rule.
- evaluation_key_fields.csv holds native amount and currency as free text (`Rs`, `Euro`, `Rupees`, `none`, `OMR`), not ISO and not scored.
- Consequence: about 149 rows need a human check against `source_quote`. Haiku may not edit gold labels (concepts_brief.md S0b rule), so this is user-owned effort. Nothing in the plan sizes it.

BLOCKER B2. "Primary" is undefined, and the failure is silent.
- POWERMECH literally says USD 52.1M "equivalent to ~INR 492 Crores". If the model flags INR as primary, the USD total loses the order and the INR total gains an equivalent. Gold and model can both be "right" about the amount and still corrupt totals.
- Undefined: who sets the flag, zero primaries, two primaries, primary being a converted value, two entries in the same currency (digits plus words, e.g. UNIDT 3,26,88,550 and "Three Crores Twenty Six Lakh"), base-plus-option amounts in one currency, gold has 1 entry vs model 2 (and the reverse).
- Proposed definition: primary = the currency of the operative contract-price clause. Anything stated as "equivalent/approx INR" is non-primary. Code rejects more than one primary; zero primaries with a non-null amount becomes `needs_review`, excluded from totals, never a silent null.

BLOCKER B3. Per-currency totals have no predicate and no dedupe key.
- Totals must be restricted to `event=new_order`, `role=receives_work`, primary entries. Not defined: aggregates (KEC 106583971 "new orders of Rs 2,518 Cr"), order-book updates (SEPC 106542042), reductions/cancellations (CEINSYS 106753571, INDOTECH 106555051), LOA then signing filings for one order, lower-bound/approximate qualifiers.
- Without a dedupe key, "totals per currency" is a number nobody should trust. This is a reporting feature no settled decision acts on yet (see zoom-out view in 2.3).

BLOCKER B4 (sequencing). This collides with the measurement freeze.
- progress.md has S0b waiting on user decisions (A4-A10, B1-B8), then S0c frozen re-score, then P0b. concepts_brief.md:118 says prompts and gold must not change outside a named stage. Doing the schema change before S0c resets the baseline S0c freezes.
- Resolution: scorer-side work first (offline), prompt/schema after S0c as its own named stage. Gold changes here must be added to the allowed-change list explicitly.

MAJOR M1. PR #5 verifier can null the very value we now want scored.
- classification.py:905-937 sets `amount_check=unverified_monetary_amount`; 951-957 then passes None to conversion; `value_inr` becomes null with `fx_status=no_amount`. Live case: POWERMECH in run 47b841cb has `order_amount` 492, check `unverified_monetary_amount`, `value_inr` null, gold 4.92bn. The extraction was right and the headline lost.
- Primary selection must run before the verifier gate, and the new scorer should read the native fields, not the INR field. Add a counter for verifier-nulled amounts. Also split `fx_status` so "nulled by verifier" differs from "model gave none".

MAJOR M2. Scoring loopholes.
- Basis (stated|inferred) is reported, not scored, and non-primary entries are not required. A unsure model can label a guess `inferred` and escape. The prompt forbids inference (669, 677), so the label has no legitimate use today.
- Fix without changing the settled rule: report inferred-basis amounts as their own metric; require a verbatim quote for `stated`; forbid model-emitted INR/converted entries.
- A second scoring path already uses exact Decimal equality (evaluation.py:263) not 0.5%, and fails when gold qualifier is null and model says `exact` (285-286, likely bug). Two paths on one amount will diverge. Retire one.

MAJOR M3. Currency handling conflicts with the settled rules.
- `_currency_from_quote` maps `$` to USD unconditionally (classification.py:259-265), scoped to the quote not the filing, and overwrites the model answer (888-889, 917-919). The settled rule needs filing-wide CAD/AUD/SGD evidence. The `(?!\w)` lookahead matches `$ 11` but not `$11 million`.
- Word forms (Euro, Dirham, Yen, Pound) are not matched. Evaluation aliases `us$`, `rupee(s)` that classification lacks.
- CURRENCY_CODES (classification.py:93) is 13 codes plus non-ISO `other`. GBP, JPY, AED, SGD are already in it and in the FX table, so the held-out set does not test enum generalization. It tests recall and the quote overrides. NEWGEN 106611968 (GBP) is already in the corpus: needs a leakage check against dev filings.

MAJOR M4. Name and unit collisions.
- `currency` (free text) vs `currency_code` (enum) already coexist (rendering.py:479 falls back between them). A new ISO `currency` would be a third. Retire or rename the free-text one in the same change.
- `estimated` already means an amount qualifier mapped to `approximate` (README:202, classification.py:670). The FX flag needs another name (`fx_estimated`). fx_rates_inr.csv already has a `carried_forward` column the concept ignores. `fx_date` today is the table row date by nearest-earlier lookup (classification.py:146-161), not filing date, and a filing before the first row returns no rate.
- Scale: prompt Example B emits 32688550 with unit `unit`, Example C emits 11 with `million`. Forced reset at 892-904 can turn a lakh/crore amount into `unit`. Comma heuristic at 230-231 reads `2,50` as 2.5. The brief must fix ONE canonical form: model emits printed number plus scale word; code computes absolute `contract_value` in one place; 0.5% runs on the absolute number. Gold 0 is exact-match only (evaluation.py:297).

MAJOR M5. FX runs inside inference.
- Conversion happens during extraction and is written into predictions (classification.py:951-957, 1001, 1009-1011); the result JSON does not record which FX table row or file hash applied. Offline re-scoring then depends on a table state nobody saved. Also, with FX path None, a non-INR code with a date can hit `None.open()` (config.py:7).
- Target: predictions store source amounts only; INR estimate is computed at report time by a function that records the FX file hash and matched row date.

MAJOR M6. Schema vocabulary is hand-copied at 15+ sites and nothing tests agreement.
- classification.py:33, 116, 617, 753, 877, 1063, 1092; evaluation.py:21-24, 158; regenerate_evaluation_key.py:24-32; five literal `value_inr: None` dicts in baselines.py (72, 250, 267, 345, 362); reporting.py:112, 22; rendering.py:187-212, 340, 479; tests/test_reporting.py:51-52, 77; tests/test_rendering.py:59-65, 75, 90-91 (assert literal prose).
- `_CITATION_ALIASES` maps `order_amount` to `value_inr` (116) and `valid_fields` depends on it (944). Renaming the gold column without updating it silently changes which citations count as valid.
- evaluation.py imports ORDER_* enums from classification.py (10-16): scorer depends on inference. Wrong direction.

MAJOR M7. regenerate_evaluation_key.py is stale and dangerous.
- Hard-codes the 7-column `value_inr` schema (24-32), one numeric token per line (18-21), default output overwrites the committed CSV (280). EXPECTED_SCORED_ROWS 49 vs message "48/50/50" (17 vs 243). Its source part*_key.txt files are not in the repo, so it cannot regenerate here anyway. Running it where they exist would erase the v5.0.5 S0b fills. It has no tests.
- Recommend: retire it for v5, or make it refuse to write on a schema mismatch. Do not extend it.

MAJOR M8. Token budget under list output.
- num_predict default 2400 (classification.py:517). A list with basis and reason can truncate; truncation raises ValueError (800) and the row is lost. Strict key-set check (811) and required list (617) must change together. Pilot on a small subset and count truncations before any full run.

MINOR
- data/corpora/README.txt:10 still instructs "value_inr = stated x fx rate", the opposite of the new rule. Update with the migration. docs/egm/v5_improvement_hypothesis.md:11 also names value_inr.
- scripts/build_run_history.py:180,182 are missing the `f` prefix (placeholders print literally). Unrelated bug; fix separately, do not bundle.
- build_run_history.py reads summary keys such as `new_order_value_accuracy_pct` from every benchmark JSON (17-23, 41-46). Additive fields are safe; renaming blanks the table silently.
- SEAMEC 106471487 other -> new_order is an event change, not an amount change. It moves new_order precision and recall. Log it as its own gold change.
- Verified: gold for SUBEXLTD (113175000 = 1,250,000 x 90.54), STLTECH (27,472,320,000 = 288,000,000 x 95.39) and HLEGLAS (2,264,386,600 = 20,560,000 x 110.135535) reproduces the FX table, so the three reverts are consistent with the old method. Note PR #6 fills for STLTECH/HLEGLAS exist (progress.md:15); SUBEX status was reported inconsistently, check progress.md.
- Untracked notebook copy and `.page_images/` must stay out of every PR.
- Observability gaps: no run-level record of FX file hash, matched row date, chosen primary and the rule that chose it.

### 2.2 Old results and notebooks
- Benchmark JSON is `schema_version: 1`; no module in graphdb_pipeline reads that field (build_run_history reads other keys). rendering.py:187-212 and reporting.py:127, 200 read `value_inr` directly. rendering.py:340 already labels a "Legacy INR value" metric: use as precedent.
- Run 47b841cb stores no raw model output, only postprocessed predictions with currency, order_amount, amount_unit, fx_rate, fx_date, value_inr. Native re-score is therefore approximate: no primary flag, and verifier-nulled rows keep order_amount (POWERMECH). Mark as old schema; never use for headline comparison; never overwrite or edit the file.
- Notebooks: about 10 carry 40 `value_inr` occurrences in committed outputs. They are run artifacts. Freeze; change only the notebook used for the next named run.

### 2.3 Zoom-out challenge (dissent on settled items, for the user to accept or reject)
The reviewer argued these are costlier than their value: list-of-entries (needs GPU, 6.7 h per 3-method run, about 20 h for noise band N>=3), the basis field (no consumer), per-currency totals and FX report fields (no one acts on them), the held-out currency set (4 currencies, a few filings, inside the roughly 3-filing noise band), notebooks. The user settled most of these; they are kept in scope below, but the staging defers the expensive ones behind cheap, offline stages so each can be dropped without rework. My view: the held-out set is useful only as a recall check with a few filings, and cannot support accuracy claims.

## 3. Goals vs Non-Goals

Goals
1. One canonical stored amount (absolute native `contract_value`) and one ISO `currency`, mapped onto the existing use-case source_* fields where possible.
2. Scorer: primary amount within 0.5% relative, currency exact; non-primary checked, not required; basis reported, not scored. One scoring path.
3. INR becomes a derived, report-only estimate (`fx_rate`, `fx_date`, `fx_source`, `fx_estimated`), empty and flagged when no rate, never an extraction failure.
4. Totals per currency, primary entries only, with a written predicate and dedupe key.
5. Works on currencies outside the 149 rows; ISO 4217 is the validity check, FX table is not.
6. Old JSONs still load; old schema runs are labelled, not compared.
7. Offline re-scoring reproducible: FX file hash and matched row recorded.

Non-Goals
- No change to the model tag, token budget (18000), or retrieval in the same PRs as the schema rename.
- No gold change outside the user-decided rows listed here; no bulk "relabel everything" without the S0b protocol.
- No v3/draft notebook migration; no editing of old benchmark JSON.
- No FX forecasting or historical-rate service; table lookup only.
- No new dependency for ISO unless the user wants it (a small checked-in CSV of codes plus minor units is enough).
- No fix of build_run_history `f`-string bug inside these PRs.

## 4. Key Decisions & Staging

### 4.1 Decisions needed from the user (these block the spec)
- D1. Canonical field names. Recommended: reuse use-case names (`source_amount`/`source_currency`) in gold and scorer, expose `contract_value`/`currency` only as presentation labels. Alternative: new columns. Say which. Rename free-text `currency` away (`currency_text`) either way.
- D2. Scale: absolute base units (recommended; `UNIT_MULTIPLIER` already exists, classification.py:101) vs printed number plus scale column.
- D3. Gold encoding of mixed-currency rows. Flat CSV cannot take duplicate seq_id (evaluation.py:177-178) and row counts are enforced (237-238). Recommended: primary amount and currency in the main row; non-primary entries in a sidecar `evaluation_key_alt_amounts.csv` keyed (seq_id, ordinal), or a JSON-encoded `alt_entries` column if you want one file. Sidecar preferred: grep-able, diffable, no CSV-in-CSV quoting. Affects POWERMECH, HFCL, IONEXCHANG, SAIPARENT.
- D4. Who relabels the ~149 rows against source_quote, and the acceptance rule. Recommended: user-confirmed per row via the S0b review-sheet protocol; start with the 4 named corrections plus the 4 mixed-currency rows; the rest only after the new scorer shows which rows differ.
- D5. Is `value_inr` kept as an optional legacy gold column (recommended, dual-column during transition) or dropped?
- D6. Currency scope for the emitted enum: widen to full ISO 4217, or keep 13 codes and replace `other` with null plus a raw-text field. Recommended: null plus raw text; validate against a checked-in ISO list.
- D7. Primary definition (B2) and the totals predicate (B3), as written above, or your alternative.
- D8. Confirm timing relative to S0c: scorer-only stages before S0c, schema/prompt stage after (B4). Also confirm 47b841cb remains the frozen reference for the old schema, and whether the 6.7 h figure is per model or per 3-method total (reviewers could not tell).
- D9. Held-out set: which filings, how many, who labels, and leakage check. Treat as recall evidence only.
- D10. SEAMEC A5 remains undecided. List it, do not guess.

### 4.2 Staging (each its own branch, tests first, one acceptance command)
Default acceptance for all offline stages: `.venv/Scripts/python.exe -m unittest discover -s tests -t . -q`. Version numbers are placeholders; bump patch on the highest existing version per repo rules. Each stage needs a tool-call limit in its spec.

| ID | Branch (placeholder) | Scope | Tests first | GPU |
|---|---|---|---|---|
| X0 | docs/v5.0.6-schema-decisions | Record D1-D10, primary and totals definitions, glossary. Update README.txt FX rule and v5_improvement_hypothesis.md wording. Docs only. | none | no |
| X1 | test/v5.0.7-characterization | Characterization tests for what has none: `load_gold_rows` on current key, v1 benchmark JSON load via small fixture, regenerate script row-count message, vocabulary-agreement test (fails today by design on literal field names). | new test files | no |
| X2 | refactor/v5.0.8-schema-module | Pure data module for field names, enums, ISO table, unit/scale aliases, currency symbols (no I/O, no inference imports); separate fx module. No behaviour change: scored output identical on frozen predictions. Scorer stops importing classification. | X1 plus identical-output test | no |
| X3 | feat/v5.0.9-native-scorer | New scorer path: primary amount 0.5% relative, currency exact, non-primary checked, basis reported; one scoring path (retire exact-Decimal duplicate, fix null-qualifier bug). Offline re-score of 47b841cb marked "old schema, approximate". INR becomes legacy metric label. Accepts schema_version 1 and 2. | tmp-CSV pattern (test_evaluation_metrics around 106-120); rewrite the 17 value_inr tests | no |
| X4 | fix/v5.0.10-gold-native | Optional gold columns added (dual-column). Corrections: SUBEXLTD 106528782 = 1250000 USD; STLTECH 106761659 = 288000000 USD; HLEGLAS 106773997 = 20560000 EUR; SEAMEC 106471487 new_order 3250000 USD (event change logged separately). Normalized ISO column in fields file, checked against source_quote. Sidecar for 4 mixed rows. Add these to the allowed-gold-change list. Gold changes need your per-row approval. | assert every non-null currency in ISO list; sidecar keys exist in main key | no |
| X5 | feat/v5.0.11-report-native | rendering/reporting/baselines: per-currency totals (predicate and dedupe key from X0), native value + currency per row, INR estimate with fx fields and `fx_estimated`, labels from one table, tests assert keys not prose. Predictions carry source amounts; FX applied at report time with file hash recorded. | rewrite test_rendering (4), test_reporting (3) fixtures | no |
| X6 | chore/v5.0.12-regenerate-script | Retire regenerate_evaluation_key.py for v5 or make it refuse mismatched schema. Fix 48/49 message. Optional. | refusal test | no |
| X7 | feat/v5.1.0-model-schema | Prompt + JSON schema: list of entries, primary flag, basis, ISO currency; quote/symbol overrides fixed per M3; verifier runs after primary selection (M1); num_predict budget (M8); `fx_status` split. Needs a named stage, a pilot on a small subset for truncation rate, then a full run. | test_inference rewrite (6 value_inr refs, around 273-282, 383-465); `$11`/`$ 11` parity; `2,50 million`; `3,26,88,550`; JPY no decimals; word forms | YES, 6.7 h per run, N>=3 for noise |
| X8 | eval/v5.1.1-heldout | Held-out GBP/JPY/AED/SGD set, run once, reported as recall only; leakage check. | fixture schema check | yes (small) |
| X9 | docs/v5.1.2-notebooks | Update only the notebook used for the next named run; freeze the rest. | none | no |

Order and kill criteria
- X0 to X6 are CPU-only and can each be reverted by a single PR revert. Stop after X3 or X5 if you decide the model-side list output (X7) is not worth the GPU cost: the native scorer and report already deliver most of the value, since the model already emits native amount and currency.
- X7 is the only stage that changes model output. Do not merge X7 without X3-X5 in place; do not compare its numbers to 47b841cb headline.
- Kill X7 if the pilot shows list output raises truncation or lowers primary-amount accuracy against the single-value baseline on the same rows.
- If X4 turns up more than a handful of rows where gold INR and native amount disagree beyond the FX-table rate, stop and re-plan the gold effort (B1).

### 4.3 Scope creep to watch
- Totals dedupe (LOA vs signing, order-book updates) can grow into an entity-resolution project. Limit v1 to new_order primary entries with an explicit exclusion list; report excluded counts.
- ISO validation can drift into a currency-library dependency. Keep a checked-in list.
- Notebook regeneration and the run-history f-string bug are separate work.
- Held-out set grows into a labelling campaign. Cap it.

### 4.4 Glossary (proposed)
- contract_value: absolute native amount of the primary entry, after applying the scale word, before any FX.
- currency: ISO 4217 code of the primary entry; null with a reason if conflicting evidence.
- primary: the entry whose currency is the one the operative contract-price clause is written in; equivalents are non-primary.
- basis: `stated` (currency symbol or code appears in the quote) or `inferred` (bare crore/lakh to INR; bare `$` to USD with no other dollar evidence). Reported, not scored.
- fx_estimated: INR figure came from a table lookup (rate date differs from filing date, carried_forward, or pegged source), as opposed to a stated INR amount. Not the same as the existing `estimated` amount qualifier.
- legacy INR metric: old `value_inr` accuracy, kept for old runs only.

### 4.5 Open risks
- Reviewers are Haiku stand-ins; some line refs were read partially. Re-verify before specs.
- Gold effort is unsized (B1) and is the real critical path.
- The 6.7 h GPU figure is unverified (per model vs total).
- Primary-flag semantics are the single point most likely to produce confidently wrong totals.
