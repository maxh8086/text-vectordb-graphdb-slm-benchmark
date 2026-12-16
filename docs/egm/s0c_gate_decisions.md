# S0c gate: decisions to close before the baseline GPU re-run

Date: 2026-12-16. Status: open, for user decision. Gold stays frozen until D4, D10 and D9 are answered.

## 1. Offline effect of the merged gold (run 47b841cb, no GPU)

| Method | Before (88ea76c key) | After (169eb4c key) |
|---|---|---|
| Plain Text | 121/149 (81.2%) | 120/149 (80.5%) |
| Vector | 113/149 (75.8%) | 112/149 (75.2%) |
| Graph | 118/149 (79.2%) | 117/149 (78.5%) |

- The only flipped row was SEAMEC 106471487, correct to wrong in all three methods, caused by the gold change `other` to `new_order`. Reverted on 2026-12-16 (D10). Re-scored offline: Plain Text 121/149, Vector 113/149, Graph 118/149, the same as before the v5.0.7 change. The table above shows the state before the revert.
- SUBEXLTD, STLTECH and HLEGLAS do not change. The scorer still reads `value_inr`. The new `contract_value` and `currency` columns are not scored yet (X4 onward).

## 2. Decisions needed from you

| ID | Item | Recommendation | Your answer |
|---|---|---|---|
| D4 | Row-by-row relabel rule: a row changes only when you confirm `source_quote` shows the primary native amount, currency and scale as printed | Adopt the proposed rule (see X0 spec, D4) and confirm each row | **Agreed (2026-12-16).** Rule adopted. No row changes yet: each row still needs your per-row OK |
| D10 | SEAMEC 106862702 (A5): LoA, "USD 3.7 million", gold event `other`, value blank | Keep `other`, blank value. The filing says SEAMEC awards the LoA to Adsun (a subcontractor); it does not say SEAMEC received it, so it is not a new order for SEAMEC. Same for 106471487 | **Decided 2026-12-16: keep `other`.** 106471487 reverted to `other`, blank value (key and README updated; scores back to 121/113/118) |
| D9 | Held-out set: which filings, how many, who labels | Decide the size and labeller; the recall evidence stays capped | **Decided 2026-12-16: labeller Sonnet.** Set: the frozen 35-filing held-out list in `docs/egm/measurement_foundation.md` section 4 (hash rule, already frozen at S0a2). Sonnet drafts and checks labels; every gold change still needs your per-row OK (D4). Six held-out rows are D4 candidates: SUBEXLTD 106528782, STLTECH 106761659, NEWGEN 106611968, HFCL 106462445 and 106643050, SAIPARENT 106646041 |
| Sidecar | `data/corpora/evaluation_key_alt_amounts.csv`: the non-primary amounts for the four mixed-currency rows below | Build after D4 is confirmed, one row at a time. Not scored, so it does not gate S0c | |
| Snapshot | Pre-X4 snapshot of the key (precedent `evaluation_key.before_sepc.csv`) | Yes, take it before X4 removes `value_inr`. Does not gate S0c | |
| X6 | `regenerate_evaluation_key.py` (stale; would overwrite the S0b fills) | Retire it, or make it refuse to run on the current schema. Do not run it before S0c | |

## 3. Mixed-currency rows for the sidecar (facts only, no edits made)

| seq_id | Symbol | Key `value_inr` | Source quote (fields file) | Implied rate (not checked against `fx_rates_inr.csv`) | Issue |
|---|---|---|---|---|---|
| 106849534 | POWERMECH | 4920000000 | "Aggregating to USD 52,119,109 equivalent to ~ INR 492 Crores" | 94.4 INR/USD | Primary is ambiguous: the quoted amount is USD, INR is the equivalent. Fields `currency_iso` says USD while the key value is INR. Conflict to resolve |
| 106462445 | HFCL | 6561000000 | "worth ~USD 72.96 million" | 89.9 INR/USD | Key value looks FX-derived; no INR in the quote |
| 106528761 | IONEXCHANG | 17300000000 | "aggregating to OMR 73.46 Million" | 235.5 INR/OMR | Same as above |
| 106646041 | SAIPARENT | 1045000000 | "has received a Purchase order valued at USD 11 million" | 95.0 INR/USD | Same as above |

HFCL 106643050 and 106537120 are INR primary and are not in the sidecar list.

## 4. What gates S0c

- Gate: D4, D10 and D9 answered, and the key frozen. D4 and D10 change scored values, so a run before them would have to be repeated.
- **Gate closed 2026-12-16.** D10 keeps `other` for both SEAMEC rows. D9 is the frozen 35-filing set, labeller Sonnet. The user chose "freeze now": the key is frozen as of this date (the four approved rows, SEAMEC reverted). The remaining D4 per-row candidates are not part of S0c; any later relabel needs its own per-row approval and a re-run.
- Not gating: the sidecar, the pre-X4 snapshot and X6.
- P0a, P0b, G1, V1, G2 and Q4 come after S0c in the progress chain and stay queued. They do not change the baseline.

## 5. Other open items

- PR #7 (`docs/v5.0.6-schema-decisions`, closed) has a stale X0 spec. The amended spec on main supersedes it. Branch deletion needs your go-ahead.
- `scripts/build_run_history.py` `f`-prefix bug (lines 180, 182): fixed locally with a test assertion; uncommitted. Needs version bump, branch and PR, which need your go-ahead.
