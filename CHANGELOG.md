# Changelog

## Unreleased

### V5 — order amount and execution evidence

- Check that extracted amounts appear beside a monetary marker rather than accepting a number anywhere in the filing. A single unambiguous amount quote can correct a conflicting structured number or scale. Generic order-category ranges are not exact values.
- Recover a missing execution duration from an unambiguous completion quote. An unresolved amount or duration quote can trigger the existing bounded evidence search and adjudication.
- Kept the gold key and scoring tolerances fixed for this code change. The pre-change rollback checkpoint is `daa1fc4`. Earlier gold duration corrections are recorded in the [corpus notes](data/corpora/README.txt).

See [Final results and observations](README.md#final-results-and-observations) for benchmark results and limitations.
