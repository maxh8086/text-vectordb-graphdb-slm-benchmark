## Codebase details review (Haiku Goldfish; Luna unavailable)

Checked: pdf_parsing_v4.py, pdf_parsing.py, graph_store.py, vector_store.py, baselines.py, classification.py, config.py, table_optimization.py, graph_schema_improvements.py, tests/, evaluation_key*.csv, benchmark_47b841cb*.json.

High
1. Field typing worse than stated: header "Particulars" typed `value` because it contains "rs" (table_optimization.py:15-27); "Details" -> None. graph_store.py:32, :136-144 run extract_numeric_value on the field-name column; the Details column holding the amount is never typed. Schedule III reader must key on label text.
2. Vector "one fixed query" not in git: config.py:30 VECTOR_QUERY = None; vector_store.py:151 embeds it; baselines.py:232 passes no query; yet benchmark_47b841cb*.json has a non-null vector_query. Pin it (config/env) and record query hash per run before P2.
3. No tests cover changed code: nothing in tests/ references retrieve_order_evidence, retrieve_vector_order_evidence, table_optimization, graph_schema_improvements. First task of P0a/P0b: failing tests for header carry-over, block splitting, field typing.

Medium
4. Evidence 3 reword: content_nodes (graph_store.py:305-329) is a fixed two-hop Filing->Section->Paragraph/TableRow query excluding Section, PageImage, RegulatoryBlock.
5. "Exactly 1 Section" unverified; new Section also created on "REGULATION 30" (pdf_parsing_v4.py:195). Cite a Cypher count.
6. Classifier schema names wrong: order_amount, amount_qualifier, amount_unit, currency_code (classification.py:555, :584); duration aliased to execution_months (:116); value_inr from convert_amount_to_inr (:165-183); quote field verbatim_quote (:624). P0b candidates should feed convert_amount_to_inr.
7. pdf_parsing_v4.py:206 table[0] header confirmed; also zip(headers,row) at :208 truncates ragged rows and duplicate headers collapse. Add to P0a tests.
8. Legacy graphdb_pipeline/pdf_parsing.py has same bugs, unimported. Target v4 only; delete or mark legacy.
9. Denominator: evaluation_key.csv 150 rows vs evaluation_key_fields.csv 149 seq_ids; README.txt:9 49/50/50. Define the scored set.

Low
10. Reuse: extract_numeric_value / extract_duration (table_optimization.py:33-50); convert_amount_to_inr (classification.py:165); RegulatoryBlock created at ingest (graph_store.py:228-239); create_enhanced_schema (graph_schema_improvements.py:14) has no callers.
11. 18000 char budget hardcoded in graph_store.py:367, vector_store.py:141, classification.py:1259; not using config.MAX_EVIDENCE_CHARS_PER_CALL (config.py:22). Unify before token comparisons.
12. Unverifiable: 5.2k vs 4.6k chars, 57 cross-page tables, 8 GB GPU; cite source.

Answers: Q1 feed reader to all three via shared evidence path (classification.py ~535); Q2 lighter graph fits existing schema; Q3 parser first, gold before measurement; Q4 anchor to fixed denominator.

Verdict: parser/retrieval evidence mostly accurate; fix field-typing and vector-query claims; no tests for changed code -> not ready.
