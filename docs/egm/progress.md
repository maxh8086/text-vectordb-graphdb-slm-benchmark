# V5 improvement plan: progress

Plan: [concepts_brief.md](concepts_brief.md) (stage table lines 100-110). Updated at every step. Last update: 2026-12-16, gold four rows applied (v5.0.7, branch fix/v5.0.7-gold-four-rows, 88 tests OK, not re-scored, not merged); earlier: S0a1 merged; S0a2 done, stop rule hit (model 11, post-processing 6, event-policy 7, gold 5, input 1); S0a2 PR #4 merged; re-plan approved (post-processing first); R1 v5.0.4 merged (PR #5); R1 simulated re-score done (Text ~124/149 projected, not a run); S0b sheet awaits your decisions.

`Sonnet review (done) -> S0a1 (done, PR #3 merged) -> S0a2 (done; STOP rule hit) -> RE-PLAN (approved) -> R1 post-processing fix (done, PR #5) -> S0b (part 1 done: FX fills A1-A3 + REPL row, v5.0.5; rest awaiting decisions) -> Schema change brief (done, reviewed by substitutes) -> X0 schema decisions (PR #7 closed 2026-12-16, not merged; D4 rule proposed, D9/D10 open) -> gold four-row apply (v5.0.7, fix/v5.0.7-gold-four-rows) -> S0c (queued) -> P0b (queued) -> P0a+G1 (queued, Graph-only failures) -> V1 (gated) -> G2 (gated) -> Q4 (optional)`

| Stage | Status | Branch / PR | Notes |
| --- | --- | --- | --- |
| EGM planning | done | - | 6 Haiku Goldfish + Sonnet synthesizer (Codex limit) |
| Sonnet review | done | - | approved with edits; S0a split into S0a1/S0a2; S0b = your per-row decisions; S0c = manual GPU runs (~6.7 h per 3-method run) |
| S0a1 evidence budget + vector query | done, merged 7053b36, branch deleted | [#3](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/3) | Haiku; 77 tests OK; sha256 writer is a notebook follow-up |
| S0a2 scored set, held-out list, cause table (docs) | done (Haiku); STOP: input-structure only 1/30 Text errors | [#4](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/4) merged | output: docs/egm/measurement_foundation.md |
| R1 amount post-processing fixes (6 filings) | done (Haiku; 85 tests OK; review fix: words-scale thousand guard) | PR #5 | spec: docs/egm/specs/v5.0.4_post_processing.md |
| R1 simulated re-score (offline, no GPU) | done | - | vs run 47b841cb gold: ATLANTAELE, POWERMECH, KNRCON, VASCONEQ exact; NEWGEN 145.04M vs 144.7M (0.24%, GBP 128.86 on 2026-05-06, within 0.5%); BAJEL has no gold value (S0b). Text 119 -> ~124/149 (83.2%) projected; raw outputs not stored, so a real re-run is needed to confirm |
| S0b part 1: FX fills A1-A3, REPL blank fields row, no-blank-row rule + test | done (gold edits by orchestrator; test/README/CHANGELOG by Haiku, 1 diff correction: coverage test scoped to score_eligible); 88 tests OK | branch fix/v5.0.5-s0b-gold | offline re-score of run 47b841cb: Text 119->121, Vector 111->113, Graph 116->118 (STLTECH, HLEGLAS now correct; SUBEX still wrong: model gives 36 months from 3-year tenure). Remaining S0b rows A4-A10, B1-B8 await decisions |
| S0b gold FX + event-policy review | sheet ready (Haiku): 10 FX rows + 8 event-policy rows, decision lines blank | PR #4 | output: docs/egm/s0b_gold_review_sheet.md; then your per-row decisions |
| Schema change brief (replace value_inr with contract_value + ISO currency) | done (Sonnet synthesis, six Haiku reviewers; substitutes for Codex) | - | docs/egm/concepts_brief_schema_change.md; reviewers read parts of the repo, re-check line refs before specs |
| X0 schema decisions | done (approved by user); D1-D3, D5-D8 applied as recommended; D5 decided by user: drop value_inr (at X4); D8a resolved from run JSON (per 3-method run); D4 rule proposed, user to confirm; D9, D10 open; 88 tests OK | docs/v5.0.6-schema-decisions, pushed; [PR #7](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/7) closed 2026-12-16, not merged; later D8a/D4 edits uncommitted | docs/egm/specs/v5.0.6_schema_decisions.md; README and hypothesis wording edited; CHANGELOG v5.0.6 |
| Gold four-row apply: SUBEXLTD, STLTECH, HLEGLAS native amounts; SEAMEC new_order + 3250000 USD; contract_value, currency, currency_iso columns | done (orchestrator edit, no agent); 88 tests OK; scoring impact not run | [PR #8](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/8) merged; branch fix/v5.0.7-gold-four-rows deleted | D1 amended to non-gated names, so PR #7 spec is stale until merged; value_inr unchanged; SEAMEC event change moves all three methods; sidecar not built; PR #7 branch left at 88ea76c |
| S0c baseline re-score + noise band | queued | | |
| P0a parser structure | queued | | |
| P0b Schedule III reader | queued | | |
| G1 light graph evidence | queued | | |
| V1 hybrid vector | gated | | |
| G2 typed disclosure graph | gated | | |
| Q4 quantization | optional | | |
