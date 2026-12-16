# V5 extraction improvement plan: anchored hypothesis (EGM brainstorm input)

* **Author:** Vaibhav Pavtekar (orchestrated by Claude)
* **Date:** 2026-12-16
* **Status:** anchored hypothesis, confirmed by the user for Goldfish review

## Problem

The V5 benchmark sends 149 scored NSE/BSE order filings (PDFs in `data/corpora/pdf_files/`)
through three retrieval methods that all feed the same local Ollama classifier
(`graphdb_pipeline/classification.py`, structured JSON: event, value_inr (to become native contract_value plus ISO currency, see `docs/egm/specs/v5.0.6_schema_decisions.md`), execution_months, stage, quotes):

- **Plain Text** (`graphdb_pipeline/baselines.py`): whole filing text, page by page.
- **Vector** (`graphdb_pipeline/vector_store.py`): Chroma + all-MiniLM-L6-v2 over the graph's content nodes, one fixed query, top-24.
- **Graph** (`graphdb_pipeline/graph_store.py`, Kuzu): Filing->Section->Paragraph/TableRow + PageImage + RegulatoryBlock (`graph_schema_improvements.py`).

Best run so far (`data/v5_local/results/benchmark_47b841cb*.json`, Qwen3.5-9B Q8 draft): rows fully correct
Plain Text 79.9%, Graph 77.9%, Vector 74.5%. Gold: `data/corpora/evaluation_key.csv`, `evaluation_key_fields.csv`;
gold-change notes in `data/corpora/README.txt`. Reports: `data/v5_local/reports/*.html`.

The user believes the Graph method is not implemented to its full potential. Evidence agrees.

## Evidence

1. Parser defect (all methods), `graphdb_pipeline/pdf_parsing_v4.py`: `parse_pdf` collapses whitespace
   (`_normalized_text`) before splitting on blank lines, so every page becomes one Paragraph and no headings are
   found. Every filing has exactly 1 Section; paragraphs per filing = pages.
2. Tables use `table[0]` as header; a table continued on the next page loses its header and the first data row
   becomes the header (57 filings have tables across pages; e.g. JYOTISTRUC p2 "Date of execution... | 18 Months from LOI").
   Exchange letterhead address tables are stored as TableRows. Table text is stored twice (page paragraph + rows), so
   Graph/Vector send ~5.2k chars/filing vs 4.6k for Plain Text (MCLOUD 13.9k vs 4.6k).
3. `graph_store.retrieve_order_evidence` does no graph traversal: it loads all nodes of the filing, scores by substring
   counts of `ORDER_EVIDENCE_TERMS` (includes "order", "l1", "inr", "days", "months"), keeps 24 nodes / 18,000 chars in
   relevance order (not reading order), no section context, no RegulatoryBlock or cross-filing use.
4. Vector embeds the same degenerate nodes; `table_optimization.detect_field_type` reads field types from the header,
   useless for Particulars/Details tables where the field name is in column 1. No BM25, no reranker.
5. Corpus: 105-111 of 149 filings follow the SEBI Reg 30 Schedule III Para B two-column Particulars/Details table
   (awarding entity, nature, domestic/international, period, consideration/size, related party). 13 continue an earlier
   disclosure; LOA 38, LOI 7, PPA 7, L1 6; USD/EUR 16; tenure/O&M/warranty 16; 1 scanned.
6. Plain Text error classes (30): scale lost or tariff taken as amount (BAJEL, VASCONEQ, INNOVISION, ADANIPOWER);
   valid amount rejected by post-processing (ATLANTAELE, POWERMECH, RVNL); tenure read as execution months (3IINFOLTD,
   TEXRAIL, SUBEX, SAIPARENT); execution months missed (HECPROJECT, RPPINFRA, EPACKPEB, GPTINFRA, OSWALPUMPS); unclear
   event policy for PPA/LOI/LoA/L1/order-book (ACMESOLAR, SEPC, ZAGGLE, IRB, DENTA, BCLIND); gold ambiguity on FX
   orders with empty gold value (SUBEX, STLTECH, HLEGLAS).
7. Graph-only failures (Text right): WAAREEENER, AGASTYAEN, MCLOUD, CESC, REFEX, VIKRAMSOLR, HILINFRA, ROSSTECH, JASH,
   JYOTISTRUC - mostly mangled continuation tables and relevance-ordered evidence.
8. Across 42 saved method-runs: RVNL, INNOVISION, DENTA, SAIPARENT never correct; 19 filings wrong in >=80% of runs.
   Per-filing oracle of the three methods: 127/149; majority vote 120; review flag catches 14 of 30 errors.
9. Speed: generation is 91-93% of wall time at ~13 tok/s; Q8 9B does not fit the 8 GB GPU.

## Hypothesis

Most remaining errors come from input structure, not the model. Fix the shared parser and add a deterministic
Schedule III field reader plus amount/duration candidate parser; then give each method its best-practice form, with
Graph rebuilt as a typed disclosure graph queried by traversal.

### Phase 0 - shared fixes
- P0a `fix/v5.0.2-parser-structure`: split into blocks before normalizing; layout/font-based headings; join
  continuation tables and carry the header; drop letterhead tables; store table text once.
- P0b `feat/v5.1.0-schedule3-candidates`: Schedule III key-value reader with a label synonym map to canonical fields;
  deterministic amount candidates {number, scale, currency, qualifier} and duration candidates tagged
  execution/tenure/warranty/O&M, tariff flagged; one written policy for PPA/LOI/LoA/L1/order-book; review FX gold rows.

### Per method
- Text, P1 `feat/v5.2.0-text-fields-header`: prepend a normalized "Schedule III fields" block and candidate list to
  the reading-order full text; model verifies/chooses. Target >=85% rows fully correct.
- Vector, P2 `feat/v5.3.0-hybrid-vector`: chunk per key-value row/paragraph with `filing | section | field` header;
  bge-m3 or e5 + BM25 hybrid; per-field queries + cross-encoder rerank; neighbour expansion; reading order. Target
  within 2 points of Text.
- Graph, P3 `feat/v5.4.0-disclosure-graph`: typed graph
  `Company-FILED->Filing-DISCLOSES->Order; Order-AWARDED_BY->Counterparty; Order-HAS_VALUE->Amount;
  Order-HAS_PERIOD->Duration{kind}; Order-AT_STAGE->Stage; Filing-CONTINUES/AMENDS->Filing;
  Section-HAS_FIELD->Field-VALUE_IN->TableRow`. Deterministic answers for ~72% of filings; LLM verifies or
  adjudicates. Cypher retrieval: Order fields -> neighbour rows/section -> linked prior filings -> section text fallback.
  Structural rejection of tariff-as-amount and tenure-as-execution. Target Graph >= Text with >=30% fewer prompt tokens.
- P4 `perf/v5.4.1-q4-gating`: Q4_K_M quantization to fit GPU; shorter output schema; second ensemble pass only on
  conflict. Target ~half seconds/filing, accuracy within 1 point.

### Measurement
Full 149-filing benchmark per phase vs run `47b841cb`: row accuracy, numeric (amount, months) accuracy, seconds/filing,
prompt tokens. Offline tests: `.venv/Scripts/python.exe -m unittest discover -s tests -t . -q`.

### Constraints
- Local only (Ollama, 8 GB GPU); no cloud inference in the pipeline.
- Gold labels change only through the documented review in `data/corpora/README.txt`, never from model output.
- Each phase: own branch, version bump, CHANGELOG line, one PR.

## Open questions for reviewers
1. Does a deterministic Schedule III reader make the LLM comparison unfair or meaningless across methods
   (should it feed all three methods equally)?
2. Is the full typed graph worth it vs a lighter "field nodes + reading-order section" graph?
3. Is the phase order right (parser first, gold policy before measuring)?
4. Are the targets measurable and realistic on 149 filings (1 filing = 0.67 points)?
