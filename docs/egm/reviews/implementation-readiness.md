## Implementation readiness review (Haiku Goldfish; Luna unavailable)

Checked: pdf_parsing_v4.py, graph_store.py, prediction_cache.py, graph_schema_improvements.py, tests/test_pdf_parsing_v4.py (names).

High
1. P0a has no acceptance test: tests/test_pdf_parsing_v4.py has 4 tests, all OCR fallback / image provenance. Add fixture tests first (JYOTISTRUC p2 continued table, one letterhead page): node counts, Section count > 1, header carry-over; name the command.
2. Gold changes make baseline stale. Freeze versioned gold (hash), re-score baseline before P0a, record gold hash in every result.
3. Root cause confirmed: _extract_pages normalizes at pdf_parsing_v4.py:145; _normalized_text (:21-22) collapses newlines, so split on \n\s*\n at :191 never fires. Name :145 and :191.
4. Dependencies/file ownership unstated: P0a and P0b both edit pdf_parsing_v4.py; P1 needs P0b; P2/P3 need P0a carried headers. Serialize.
5. P3 schema migration missing: create_enhanced_schema uses CREATE ... IF NOT EXISTS (graph_schema_improvements.py:14-63); existing Kuzu DBs won't gain tables. State full rebuild command and rollback (keep old DB path).

Medium
6. prediction_cache.py:18-30 keys on parser_version; P0a must bump it; add a cache-miss test.
7. Data contracts undefined: candidate JSON shape, canonical field enum, synonym map location, typed node/rel properties; "Field-VALUE_IN->TableRow" direction ambiguous. One contract file.
8. Wrong paths: table_optimization.py and graph_schema_improvements.py are at repo root (imported by graph_store.py:13-20, vector_store.py:11-12).
9. Target >=85% = 127/149 = oracle ceiling; measure variance; targets as deltas.
10. P4 changes the model; keep model fixed for P0-P3 or re-baseline at P4.

Answers: Q1 feed reader to all three + no-reader control each; Q2 lighter graph first; Q3 gold re-score before P0a; Q4 not measurable without variance.

Minor: scanned filing not handled by any phase; name the benchmark command (likely run_notebook_pipeline_benchmark.py) per phase.

Verdict: not ready for P0a; add parser fixture tests, gold freeze + re-score, cache bump, P3 rebuild step.
