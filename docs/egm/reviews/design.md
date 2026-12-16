## Design review (Haiku Goldfish; Luna unavailable)

Read: persona, target, pdf_parsing_v4.py:145,149-209; graph_store.py:254,353-394; table_optimization.py:91-137. Not read: graph_schema_improvements.py body, tests/, corpora README, result JSONs.

High
1. Text target >=85% (127 filings) equals the current three-method oracle (127/149). Set 82-84% (125-126); 127 as stretch.
2. Same 149 filings used to tune synonym map/candidate parser/gold review and to score -> overfitting. Freeze a held-out 30-40 filing subset before P0b; report both.
3. Gold review in P0b before measurement confounds gains. Re-score 47b841cb under revised gold as a labelled baseline; report deltas vs that; list gold diff per data/corpora/README.txt.
4. graph_store.py:254 reuses cached filings when sha256 + parser_version match; P0a must bump parser_version and the benchmark must assert all filings match, or old/new graphs mix.

Medium
5. GPU budget: P2 adds bge-m3/e5 + cross-encoder next to a 9B model that already overflows 8 GB; Q4 (P4) comes last. State VRAM budget per phase or move Q4 before P2.
6. 72%, 30% tokens, half sec/filing lack baselines; record 47b841cb sec/filing and prompt tokens.
7. Structural rejection rules need precision/recall on a labelled tariff/tenure set before use.
8. Evidence 4 partly wrong: detect_regulatory_block_type (table_optimization.py:91-105) reads row content ("particulars" -> RegulatoryDisclosure); only per-field mapping (:126, :181) is header-only. Restate.

Low
9. Q2: build lighter "field nodes + reading-order section" graph first; promote to typed graph only if residual failures show a traversal gap.
10. Q1: run ablation, each method with and without the reader; report reader gain separately.
11. Q3: parser first right; gold policy before measurement wrong (see 3).
12. Q4: targets finer than ~1 point are noise; report bootstrap or McNemar intervals.

Verdict: sound diagnosis and phase order; fix targets, dev/test split and gold sequencing before gating PRs.
