# X3 validation: native amount scorer vs legacy value_inr scorer

Status: J5 (v5.0.11, branch `feat/v5.0.11-native-schema-x2-x5`). 47b841cb is old schema, approximate.

Update after the four held rows were filled as INR (same day): the held-row differences below no longer exist. Native-basis numbers on 47b841cb after the held-row fills: Plain Text 120/149, Vector 113/149, Graph 119/149 (then NEWGEN 106611968 execution_months was blanked as tenure: Vector 112, Graph 118); the only differing rows are IONEXCHANG (Plain Text, Vector) and SAIPARENT (all three).

Source: `data/v5_local/results/benchmark_47b841cb5e1e47c6919f94b59d80c47c.json`, rescored with `scripts/rescore_run.py --compare-legacy`.

- Old basis: predicted `value_inr` within 0.5% of gold `value_inr` (`data/corpora/evaluation_key.before_x4.csv`).
- New basis: predicted native amount within 0.5% of gold `contract_value`, and predicted `currency_code` equal to gold `currency` (`data/corpora/evaluation_key.csv`). Only `value_correct` changes; event and months checks are unchanged.
- Predicted native amount = `order_amount` x `amount_unit` only when `amount_check` is `found` (or the key is absent). When `amount_check` is present and not `found`, the predicted amount is None. `fx_status` and `value_inr` are not used for this.

## Changes behind the new numbers

1. The first X3 version scored any `order_amount` x `amount_unit`. That counted 17 unverified amounts (`amount_check` = `unverified_monetary_amount`; Plain Text 7, Vector 6, Graph 4) as amounts, while the old scorer saw no amount. They now count as no amount.
2. Tests added first: an unverified amount counts as no amount (gold absent: correct; gold present: wrong), and a verified amount with `fx_status` `no_fx_rate` is still scored natively.

## Row accuracy per method (149 scored rows)

| Method | Old (value_inr) | New (native, found-only) | value_correct differs |
| :--- | :--- | :--- | :--- |
| Plain Text | 121/149 (81.2%) | 117/149 (78.5%) | 6 (2 without the 4 held rows) |
| Vector | 113/149 (75.8%) | 110/149 (73.8%) | 6 (2 without the 4 held rows) |
| Graph | 118/149 (79.2%) | 116/149 (77.9%) | 5 (1 without the 4 held rows) |

Stop rule (more than 10 differing rows for any method): not triggered. Maximum is 6.

## Differing rows: held rows (listed separately)

These 4 rows have `value_inr` but blank `contract_value` and `currency` (J4 held list), so the native check cannot score them. The new scorer counts them as wrong, or, for RVNL, as correct because both amounts are absent.

| seq_id | symbol | Plain Text old -> new | Vector old -> new | Graph old -> new | Cause |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 106485155 | DEVIT | T -> F | T -> F | T -> F | Held row: gold contract_value blank; gold value_inr 19,000,000. |
| 106667850 | ARFIN | T -> F | T -> F | T -> F | Held row: gold contract_value blank; gold value_inr 3bn. |
| 106735931 | SOUTHWEST | T -> F | T -> F | T -> F | Held row: gold contract_value blank; gold value_inr 66.4m. |
| 106869375 | RVNL | F -> T | F -> T | F -> T | Held row: gold contract_value blank and prediction has no usable amount, so both-absent counts correct. |

Held rows: 4 per method, in every method's differing count.

## Differing rows: not held

| seq_id | symbol | Plain Text old -> new | Vector old -> new | Graph old -> new | Cause |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 106528761 | IONEXCHANG | T -> F | T -> F | - | Currency: gold contract is 73.46m OMR; prediction is 17.3bn INR, which only matched the old INR figure. |
| 106646041 | SAIPARENT | F -> T | F -> T | F -> T | FX: old INR figure (1,052.7m) is 0.74% off gold INR 1,045m; native 11m USD matches the gold USD contract. |

Counts per method: with the 4 held rows, Plain Text 6, Vector 6, Graph 5. Without them, Plain Text 2, Vector 2, Graph 1.

## Rows that differed before the found-only rule and now agree

The unverified-amount rule restored the old value_correct for these rows (old and new now agree, both wrong or both right as before): WABAG, WAAREEENER, NEWGEN, KNRCON, ATLANTAELE (Plain Text); REFEX, VIKRAMSOLR (Vector); WABAG, ATLANTAELE (Graph). In each case the amount was unverified by the classifier. ATLANTAELE, KNRCON, NEWGEN and REFEX have amounts that match gold, but since `amount_check` is not `found`, they are not credited. That is a classifier-verification outcome, not a scorer error.
