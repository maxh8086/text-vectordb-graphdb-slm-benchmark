# V5 improvement plan: progress

Plan: [concepts_brief.md](concepts_brief.md) (stage table lines 100-110). Updated at every step. Last update: 2026-12-16, S0a1 merged; S0a2 done, stop rule hit (model 11, post-processing 6, event-policy 7, gold 5, input 1); S0a2 PR #4 merged; re-plan approved (post-processing first); R1 v5.0.4 merged (PR #5); S0b sheet awaits your decisions.

`Sonnet review (done) -> S0a1 (done, PR #3 merged) -> S0a2 (done; STOP rule hit) -> RE-PLAN (approved) -> R1 post-processing fix (done, PR #5) -> S0b (awaiting your per-row decisions) -> S0c (queued) -> P0b (queued) -> P0a+G1 (queued, Graph-only failures) -> V1 (gated) -> G2 (gated) -> Q4 (optional)`

| Stage | Status | Branch / PR | Notes |
| --- | --- | --- | --- |
| EGM planning | done | - | 6 Haiku Goldfish + Sonnet synthesizer (Codex limit) |
| Sonnet review | done | - | approved with edits; S0a split into S0a1/S0a2; S0b = your per-row decisions; S0c = manual GPU runs (~6.7 h per 3-method run) |
| S0a1 evidence budget + vector query | done, merged 7053b36, branch deleted | [#3](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/3) | Haiku; 77 tests OK; sha256 writer is a notebook follow-up |
| S0a2 scored set, held-out list, cause table (docs) | done (Haiku); STOP: input-structure only 1/30 Text errors | [#4](https://github.com/maxh8086/text-vectordb-graphdb-slm-benchmark/pull/4) merged | output: docs/egm/measurement_foundation.md |
| R1 amount post-processing fixes (6 filings) | done (Haiku; 85 tests OK; review fix: words-scale thousand guard) | PR #5 | spec: docs/egm/specs/v5.0.4_post_processing.md |
| S0b gold FX + event-policy review | sheet ready (Haiku): 10 FX rows + 8 event-policy rows, decision lines blank | PR #4 | output: docs/egm/s0b_gold_review_sheet.md; then your per-row decisions |
| S0c baseline re-score + noise band | queued | | |
| P0a parser structure | queued | | |
| P0b Schedule III reader | queued | | |
| G1 light graph evidence | queued | | |
| V1 hybrid vector | gated | | |
| G2 typed disclosure graph | gated | | |
| Q4 quantization | optional | | |
