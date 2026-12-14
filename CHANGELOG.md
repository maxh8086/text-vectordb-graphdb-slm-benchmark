# Changelog

## Unreleased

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
