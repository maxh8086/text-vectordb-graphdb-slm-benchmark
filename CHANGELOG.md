# Changelog

## v5.0.11

- Native schema, stages X2-X5 and X9: new `graphdb_pipeline/order_schema.py` (schema constants and `native_amount`); the scorer now compares the predicted native amount (only when `amount_check` is `found`) and currency with gold `contract_value` and `currency`; `value_inr` dropped from the key (kept in `evaluation_key.before_x4.csv`); the four held rows (DEVIT, ARFIN, SOUTHWEST, RVNL) filled as INR; report and dashboard show native value and currency plus INR estimate fields; notebook passes `filing_dates`. Re-score of run 47b841cb (old schema, approximate): Plain Text 121 to 120, Vector 113 to 112, Graph 118 to 118 of 149 (after NEWGEN 106611968 execution_months 42 blanked as agreement tenure; range windows MARSONS, ABCOTS, MAHEPC stay blank; GPTINFRA and ASHOKA keep the whole-JV amount). Docs: `docs/egm/x3_validation.md`, native and held-out gold check sheets. Branch `feat/v5.0.11-native-schema-x2-x5`.

## v5.0.10

- Progress doc sync (docs/egm/progress.md): PRs #8, #9 and #10 recorded as merged, S0c gate recorded as closed, post-gate work and held stages (X2-X5) listed. Branch `docs/v5.0.10-progress-sync`.

## v5.0.9

- S0c gate, post-gate data work: D4 relabels on seven rows (contract_value and currency from the filings: POWERMECH, SAIPARENT, NEWGEN, HFCL x2, IONEXCHANG, RITES); SEAMEC 106471487 reverted to `other` (LoA issued to a subcontractor, not received); D9 held-out set decided (frozen 35 filings, labeller Sonnet); sidecar `evaluation_key_alt_amounts.csv` for six rows (not scored); pre-X4 snapshot kept local (git-ignored); X1 characterization tests (tests/test_characterization_schema.py); X6 regenerate_evaluation_key.py retired (refuses to run). Scoring unchanged on run 47b841cb (121/113/118). Branch `feat/v5.0.9-d4-gold-sidecar-x1-x6`.

## v5.0.8

- Run-history page: `{latest_headers}` and `{delta_headers}` were printed as literal text because two `<h2>` strings lacked the f-prefix (scripts/build_run_history.py). Regression asserts added to tests/test_run_history.py. Branch `fix/v5.0.8-run-history-fstring`.

## v5.0.7

- Gold four-row apply: native amounts for SUBEXLTD (1250000 USD), STLTECH (288000000 USD), HLEGLAS (20560000 EUR) and SEAMEC (new_order, 3250000 USD) in new non-gated `contract_value` and `currency` key columns; ISO `currency_iso` in the fields file; `value_inr` unchanged. Branch `fix/v5.0.7-gold-four-rows`.

## v5.0.6

- X0 schema decisions (docs only): design brief for replacing value_inr with native contract_value plus ISO currency, decision record D1-D10 (D4, D8a, D9, D10 open), README and hypothesis wording points at the target rule. No code or gold change. Branch `docs/v5.0.6-schema-decisions`.

## v5.0.5

- S0b gold: FX values for SUBEXLTD, STLTECH, HLEGLAS at the filing-date table rate; REPL fields row filled from the scanned PDF; README labelling rule against blank rows; completeness test for the gold key. Branch `fix/v5.0.5-s0b-gold`.

## v5.0.4

- Amount verification accepts multi-amount quotes, `+` before scale, scale in words and table-header scale (POWERMECH, ATLANTAELE, NEWGEN, KNRCON, BAJEL, VASCONEQ). Branch `fix/v5.0.4-post-processing`.

## Unreleased

- v5.0.3 measurement foundation docs (branch docs/v5.0.3-measurement-docs): scored set, 47b841cb baseline, Plain Text error-cause table, frozen held-out subset, Q4 decision.
- v5.0.2 evidence budget from config and pinned vector query (branch chore/v5.0.2-evidence-budget-vector-query): call sites read MAX_EVIDENCE_CHARS_PER_CALL; VECTOR_QUERY pinned from run 47b841cb (sha256 recording in the notebook result writer is a follow-up).
- v5.0.1 notebook pipeline reorganization and README update (branch chore/v5.0.1-notebook-pipelines): added V5_Notebook_Comparison.html and filled the 093ea01 results.

### V5 — resilient amount and role verification

- Normalize comma-decimal and OCR-corrupted amount quotes, and verify monetary amounts across line breaks. Prevent expanded rupee figures from being multiplied by an unsupported lakh/crore scale, and coerce buyer-side or unrelated roles away from `new_order`.
- Avoid redundant numeric adjudication when extracted values are already verified, and skip ReAct adjudication when retrieval adds no evidence and the existing candidate is otherwise valid.
- Fall back to PDFium page rendering and docTR OCR when native PDF parsing fails on truncated or malformed PDFs.

### V5 — cross-run benchmark history

- Add a standalone script that regenerates a cumulative HTML summary from saved V5 benchmark JSON files, grouping results by inference model and showing sequential same-model deltas with embedding model and retrieval-method context.

### V5 — amount and duration extraction hints

- Add bounded regex-located money and time-period passages to the model input as verification hints, not labels. The model must confirm the relevant order amount and distinguish delivery/execution time from contract tenure, warranty, or maintenance.
- Normalize amount punctuation and parse currency separately from denomination, allowing a numeric quote such as `3,26,88,550/-` to combine with a separately cited `Rs.` currency marker before optional INR conversion.
- Trigger the bounded ReAct search/adjudication when a new-order amount or delivery duration is missing despite relevant numeric hints, when multiple candidates need disambiguation, or when a structured value fails grounding. Save hints plus raw-model and post-processed numeric fields for every extraction attempt in the JSON and HTML reports.

### V5 — explain row-accuracy misses in dashboard

- Add a top-three common-issue breakdown with counts of affected rows (overlap is disclosed) and up to five largest real INR-value mismatch examples, including gold/predicted INR and extracted source amount details. Render these diagnostics only when scored rows fail.


### V5 — default inference regression mitigation

- Restored the `93aeb90` inference prompt, response schema, and event-citation behavior by default after a full-run dashboard showed lower legacy accuracy. The expanded prompt, binding-status fields, and event-quote recovery remain available via `V5_EXPERIMENTAL_AWARD_EXTRACTION=1`. No gold labels, scoring rules, or stored scores changed.
- Preserve the monetary scale when Indian filing notation puts `/-` between the amount and scale, e.g. `Rs. 1,369/- crore`. An exact event excerpt can corroborate the already-extracted number, scale, and currency without a separate amount citation.

### V5 — incoming-order use-case evaluation

- Added an optional use-case gold schema for listed-company role, award stage, binding status, material conditions, source amount, currency, scale, and qualifier. When these labels are present, the evaluator reports direction, stage/status/condition, source-amount, incoming-award precision/recall/F1, and use-case core-row accuracy without INR/FX conversion or an amount-citation gate.
- Updated the classifier instructions and structured output to treat A/B/C keywords as contextual cues, distinguish pending L1/tender stages from confirmed awards, emit binding status and material conditions, and make amount citations optional.
- Kept legacy INR-normalized scores available for historical runs and documented that the current gold key does not yet contain the reviewed use-case labels. Gold values are not inferred or backfilled from model output; the source-reviewed key must be extended before new-policy metrics are claimed.

### V5 — event citations

- Ask for a verbatim event citation first, including on non-order disclosures. Recover explicit label-specific excerpts from the supplied passages when possible without relabeling decision notes, changing predictions, or clearing unsupported review flags.

### V5 — order amount and execution evidence

- Check that extracted amounts appear beside a monetary marker rather than accepting a number anywhere in the filing. A single unambiguous amount quote can correct a conflicting structured number or scale. Generic order-category ranges are not exact values.
- Recover a missing execution duration from an unambiguous completion quote. An unresolved amount or duration quote can trigger the existing bounded evidence search and adjudication.
- Kept the gold key and scoring tolerances fixed for this code change. The pre-change rollback checkpoint is `daa1fc4`. Earlier gold duration corrections are recorded in the [corpus notes](data/corpora/README.txt).

See [Final results and observations](README.md#final-results-and-observations) for benchmark results and limitations.
