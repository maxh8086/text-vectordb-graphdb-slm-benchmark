# V5 Extraction Improvement: Concepts Brief

Status: reviewed by Haiku Goldfish x6 + Sonnet synthesizer (Codex Luna/Sol unavailable: usage limit)
Date: 2026-12-16
Input: `docs/egm/v5_improvement_hypothesis.md`; reviews in `docs/egm/reviews/` (comprehension, design, zoom-out, implementation-readiness, structural, codebase-details).
Mode: BRAINSTORM. Not yet approved by the user; no task is dispatched.

## Overview

The hypothesis says most remaining V5 errors come from input structure (parser, tables, evidence order), not the model. It proposes a shared parser fix (P0a), a Schedule III reader with amount/duration candidates (P0b), then a best-practice form for each method (Text, Vector, typed Graph) and a Q4 quantization step.

The six reviews agree the diagnosis is sound and the order "parser first" is right. They also agree the plan is not ready to gate PRs. The reasons are: the baseline is not frozen, the targets are inside the noise band, the central "most errors are structural" claim has no cause tally, the changed code has no tests, and the typed graph and hybrid vector work are speculative until P0 is measured.

This brief keeps the hypothesis but puts a measurement stage (S0) first, splits P0a/P0b into tested steps, and gates the Vector hybrid and the typed graph on measured residual failures.

## Analysis

Lens codes: COMP comprehension, DES design, ZOOM zoom-out, IMPL implementation-readiness, STRUC structural, CODE codebase-details.

### A. Measurement and baseline (raised by all six)
- Gold can change before measurement (FX/empty-gold rows SUBEX, STLTECH, HLEGLAS), so baseline 47b841cb is stale. Freeze and hash gold, re-score the old run under it, and report deltas against that re-score (DES, ZOOM, IMPL, STRUC, COMP).
- The gold review must be its own PR, done per `data/corpora/README.txt`, merged before any code change is measured (DES, ZOOM, STRUC). The hypothesis buried it in the feat branch of P0b.
- Noise: the Text vs Graph gap is 3 filings; 1 filing = 0.67 percentage points (1/149); 19 filings are wrong in >=80% of runs. Targets finer than ~1-2 filings are noise. Need repeated runs, a noise band, and McNemar or bootstrap (DES, ZOOM, STRUC, IMPL).
- The ">=85%" Text target is 127/149, which equals the three-method oracle (127/149). It is a ceiling, not a target (DES, ZOOM, IMPL, STRUC).
- Missing baselines: sec/filing, prompt tokens per method, the derivation of "~72% deterministic" (likely the 105-111 Schedule III count), and the sources of "5.2k vs 4.6k chars", "57 cross-page tables", "8 GB GPU" (COMP, DES, CODE, ZOOM, STRUC).
- Overfitting: the same 149 filings tune the synonym map and candidate parser and then score them. Freeze a held-out 30-40 filing subset first (DES).
- Denominator: `evaluation_key.csv` has 150 rows, `evaluation_key_fields.csv` has 149 seq_ids, README says 49/50/50. Define the scored set (CODE).
- Vector query: `config.py:30` has `VECTOR_QUERY = None`, but the benchmark JSON has a non-null `vector_query`. Pin it in config and record its hash per run (CODE).
- The 18000 char budget is hardcoded at `graph_store.py:367`, `vector_store.py:141`, `classification.py:1259`, not using `config.MAX_EVIDENCE_CHARS_PER_CALL` (`config.py:22`). Unify before token comparisons (CODE).

### B. The central claim is untraced (STRUC, COMP)
- Evidence 6 lists 25 entries for 24 filings (SUBEX twice) against "30" errors. Several classes are not input problems: post-processing rejection (ATLANTAELE, POWERMECH, RVNL), event policy and gold ambiguity (ACMESOLAR, SEPC, ZAGGLE, IRB, DENTA, BCLIND, SUBEX, STLTECH, HLEGLAS).
- Need an error-cause table (filing, class, input / code / model / gold) summing to 30, so "most" becomes a number.
- Mark each evidence item as observed or derived, and cite the script that computed oracle 127 and majority vote 120.

### C. Parser (P0a) (IMPL, CODE, DES, ZOOM)
- Root cause confirmed: `_extract_pages` normalizes at `pdf_parsing_v4.py:145`, and `_normalized_text` (`:21-22`) removes newlines, so the `\n\s*\n` split at `:191` never fires.
- Header handling: `table[0]` is the header (`:206`); `zip(headers,row)` at `:208` truncates ragged rows and collapses duplicate headers. Add both to the tests.
- `tests/test_pdf_parsing_v4.py` has 4 tests, all OCR/image; nothing covers block splitting or header carry-over. Failing fixture tests come first.
- The cache reuses filings when sha256 and `parser_version` match (`graph_store.py:254`; `prediction_cache.py:18-30`). Without a version bump, old and new graphs mix. Add a cache-miss test and a benchmark assertion that all filings match.
- Legacy `graphdb_pipeline/pdf_parsing.py` has the same bugs but is unimported. Mark it legacy; fix v4 only.
- "Exactly 1 Section" is unverified; `:195` also creates a Section on "REGULATION 30". Cite a Cypher count.
- P0a bundles five independent changes. Prefer one benchmark run per sub-change (ZOOM).

### D. Schedule III reader (P0b) (CODE, ZOOM, DES, IMPL)
- Reuse, do not rebuild: `table_optimization.py` (repo root) has `extract_numeric_value` / `extract_duration` (`:33-50`) and `detect_regulatory_block_type` (`:91-105`), which already reads row content. Only per-field typing (`:126`, `:181`) is header-only. Hypothesis evidence 4 is partly wrong.
- Real bug: header "Particulars" is typed `value` because it contains "rs" (`:15-27`); "Details" gets None; the amount column is never typed. `graph_store.py:32` and `:136-144` run `extract_numeric_value` on the field-name column. The reader must key on label text.
- Candidates must feed `convert_amount_to_inr` (`classification.py:165-183`). Classifier field names are `order_amount`, `amount_qualifier`, `amount_unit`, `currency_code`; duration is aliased to `execution_months` (`:116`); quote is `verbatim_quote`.
- Structural rejection of tariff-as-amount and tenure-as-execution needs precision/recall on a labelled set before it is trusted (DES).
- Candidate JSON shape, canonical field enum and synonym-map location need one contract file (IMPL).

### E. Graph (DES, ZOOM, STRUC, IMPL, CODE)
- `retrieve_order_evidence` does no traversal. `content_nodes` (`graph_store.py:305-329`) is a fixed Filing->Section->Paragraph/TableRow query that excludes Section, PageImage and RegulatoryBlock. The 10 Graph-only failures are input problems (continuation tables, relevance order).
- Cheapest fix first: field nodes, reading-order section evidence and the section heading in the evidence, reusing `RegulatoryBlock` (created at ingest, `graph_store.py:228-239`). Build the typed Order graph only if Graph-only failures remain.
- If the typed graph is built: `create_enhanced_schema` (`graph_schema_improvements.py:14-63`) uses `CREATE ... IF NOT EXISTS`, has no callers, and will not migrate existing Kuzu DBs. Needs a full rebuild command and a rollback path (keep the old DB path). Edge direction "Field-VALUE_IN->TableRow" is ambiguous; put the schema in a block and an ADR.

### F. Vector and quantization (DES, IMPL, ZOOM, STRUC)
- bge-m3/e5 plus a cross-encoder next to a 9B model that already overflows the 8 GB GPU needs a VRAM budget. Q4 is a model change: decide it before accuracy comparisons or treat it as a re-baseline. Keep the model fixed through P0-P3 unless Q4 is moved up.
- P2 is speculative until P0 is measured. Gate it.

### G. Fairness of the reader (all)
- The reader feeds all three methods through the shared evidence path (`classification.py` ~535), so the comparison measures retrieval and presentation, not who has the reader. Run a 2x3 ablation and report reader standalone accuracy as its own row. Graph deterministic answers are a separate arm.

### H. Structure and clarity of the hypothesis (COMP, STRUC, IMPL)
- Mixed phase numbering; no non-goals, risks, kill criteria, glossary, dependency graph. Wrong paths: `table_optimization.py` and `graph_schema_improvements.py` are at the repo root. The scanned filing is handled by no phase. Name the benchmark command (likely `run_notebook_pipeline_benchmark.py`) and the version file per phase.

### Corrections to the evidence
| Hypothesis claim | Correction | Lens |
| --- | --- | --- |
| 30 Plain Text errors by class | list shows 25 entries/24 filings; several are code, policy or gold, not input | STRUC |
| `detect_field_type` useless for Particulars tables | block-type detection reads rows; only field typing is header-only, and "Particulars" mis-types as `value` | DES, CODE |
| Vector uses "one fixed query" | `VECTOR_QUERY = None` in git; the value lives only in result JSON | CODE |
| Graph "loads all nodes" | fixed two-hop query, excludes Section/PageImage/RegulatoryBlock | CODE |
| Every filing has exactly 1 Section | unverified; second Section trigger at `:195` | CODE |
| Candidate P0b is new work | extends existing `table_optimization.py` functions | ZOOM, CODE |
| Targets ">=85%" | equals the oracle ceiling 127/149 | DES, IMPL |
| 5.2k vs 4.6k chars, 57 cross-page tables, 8 GB GPU | no cited source | COMP, CODE |

## Goals vs Non-Goals

Goals
- Frozen, hashed gold and a re-scored baseline with a measured noise band.
- Fix parser structure (block split, header carry-over, letterhead, single table text) with fixture tests.
- Add a deterministic Schedule III reader and candidates that feed all three methods through one evidence path.
- Raise Graph evidence quality at low cost; report every gain as a delta in filings.
- Record sec/filing and prompt tokens per method.

Non-Goals
- No cloud inference; no change to gold from model output.
- No target of 85% or any absolute percentage; no claim finer than the noise band.
- No typed Order graph or hybrid vector work before the gates below.
- No multi-model changes in P0-P3; Q4 is decided up front or treated as a re-baseline.
- No scanned-document OCR work (1 filing); recorded as a known gap.
- No edits to legacy `graphdb_pipeline/pdf_parsing.py` beyond a legacy marker.

## Key Decisions & Staging

Order is serial: files overlap (`pdf_parsing_v4.py` in P0a and P0b). Each PR has its own version bump and CHANGELOG line naming the branch. Every result JSON records gold hash, parser_version, VECTOR_QUERY hash and model tag.

| ID | Branch | Depends on | Evidence refs | Exact files | Acceptance | Kill criterion |
| --- | --- | --- | --- | --- | --- | --- |
| S0a1 | `chore/v5.0.2-evidence-budget-vector-query` | none | A | `graphdb_pipeline/config.py:22,30`, `graphdb_pipeline/graph_store.py:367`, `graphdb_pipeline/vector_store.py:141`, `graphdb_pipeline/classification.py:1259`, `tests/` (one new test), `CHANGELOG.md` | failing test first: the three call sites read `config.MAX_EVIDENCE_CHARS_PER_CALL` (default 18000, unchanged behaviour); VECTOR_QUERY pinned in config with a sha256 recorded in the result JSON `configuration`; `.venv/Scripts/python.exe -m unittest discover -s tests -t . -q` passes | any change in default budget value or prompt text: revert |
| S0a2 | `docs/v5.0.3-measurement-docs` | S0a1 | A, B | `docs/egm/` only (cause table, scored-set note, held-out list, Q4 decision, benchmark-command note), `CHANGELOG.md` | cause table sums to 30; scored set (149 vs 150) written down; held-out 30-40 subset list frozen; Q4 decision recorded; no code touched | cause table shows <50% input-class errors: stop and re-plan before P0a |
| S0b | `data/v5.0.4-gold-fx-review` | S0a2 | A, B | `data/corpora/evaluation_key.csv`, `evaluation_key_fields.csv`, `data/corpora/README.txt` | HUMAN DECISION per row: Haiku may only prepare an evidence sheet (filing, row, current gold, source passage, FX rate from `data/corpora/fx_rates_inr.csv`) and must not edit gold labels; the user decides each row, then Haiku applies exactly the user's decisions; gold diff documented per README; new gold sha256 recorded; offline tests pass | review cannot be done from sources, not from model output: leave rows flagged, exclude from scored set |
| S0c | `chore/v5.0.5-baseline-rescore` | S0b | A | result JSON under `data/v5_local/results/`; runs are executed from the v5 notebooks (no CLI exists: `run_notebook_pipeline_benchmark.py` is stale, it needs the missing `neo4j_gemma4_quote_grounded_debugger-v2.ipynb`, Neo4j and `../Market-Scanner`; args `--model --run-name [--corpus]`). Re-score offline with `evaluation.py` against new gold. Runs are manual on the user's GPU, not Haiku-dispatchable. | 47b841cb re-scored under frozen gold; N>=3 repeat runs give noise band in filings; sec/filing and prompt tokens per method recorded | noise band wider than expected gain (> ~5 filings): fix variance (seed, temperature) before continuing |
| P0a | `fix/v5.0.6-parser-structure` (one sub-PR/run per change, bump patch each) | S0c | C, 1, 2 | `graphdb_pipeline/pdf_parsing_v4.py:145,191,206-208`, `graphdb_pipeline/graph_store.py:254`, `prediction_cache.py:18-30` (repo root), `graphdb_pipeline/pdf_parsing.py` (legacy marker), `tests/test_pdf_parsing_v4.py` | failing fixtures first (JYOTISTRUC p2 continuation, letterhead page: Section count >1, header carried, ragged/duplicate headers, table text once); parser_version bumped with cache-miss test; `.venv/Scripts/python.exe -m unittest discover -s tests -t . -q`; benchmark asserts all filings re-parsed | any sub-change drops Text by more than the noise band: revert that sub-change |
| P0b | `feat/v5.1.0-schedule3-candidates` | P0a | D, G, 5, 6 | `table_optimization.py` (repo root), `graphdb_pipeline/graph_store.py`, `classification.py` (feeds `convert_amount_to_inr`), new contract file for candidate JSON and field enum, `tests/` | failing tests first (Particulars typing, tariff flag, tenure vs execution); reader standalone accuracy row; 2x3 ablation (reader off/on x Text/Vector/Graph) on dev set and held-out subset; tariff/tenure rejection precision/recall reported | reader gain on held-out subset within noise: keep as evidence only, do not extend |
| G1 | `feat/v5.2.0-graph-light-evidence` | P0b | E, 3, 7 | `graphdb_pipeline/graph_store.py` (`retrieve_order_evidence`, content_nodes), reuse `RegulatoryBlock`, `tests/` | reading-order evidence, field nodes, section heading in evidence; delta vs P0b run in filings with McNemar/bootstrap; 10 Graph-only failures re-listed | no gain over P0b Graph beyond noise: stop; do not build typed graph without a named failure class |
| V1 | `feat/v5.3.0-hybrid-vector` (gated) | P0b and G1; VRAM budget; Q4 decided | F, 4, 9 | `graphdb_pipeline/vector_store.py`, `config.py` | gate: Vector still behind Text by more than the noise band after P0b; VRAM measured to fit; delta over P0b Vector reported | model/VRAM does not fit 8 GB or no gain beyond noise: drop |
| G2 | `feat/v5.4.0-disclosure-graph` (gated) | G1 | E, 7 | `graph_schema_improvements.py` (repo root), `graph_store.py`, ADR in `docs/egm/`, rebuild script | gate: residual Graph-only failures (named filings) need traversal; full rebuild command and rollback path (old DB kept); delta vs G1 | residual failures not traversal-related, or no gain beyond noise: do not merge |
| Q4 | `perf/v5.4.1-q4-gating` (optional) | decision in S0a | F, 9 | model config, classification output schema | if done before comparisons: re-baseline whole table; accuracy delta within noise band and sec/filing reported | accuracy drop beyond noise band: keep Q8 |

Targets (replace the hypothesis targets): stated as deltas in filings over the S0c re-score, with a minimum effect set after the noise band is known and a significance test (McNemar or bootstrap). Graph aim: no worse than Text with fewer prompt tokens, measured against the recorded token baseline. Not ">=85%": that equals the 127/149 oracle.

## Execution notes (pre-execution review, 2026-12-16)
- Tests: this worktree has no `.venv`; use `../GraphDB_UseCase/.venv/Scripts/python.exe -m unittest discover -s tests -t . -q` from the repo root.
- Run time: `47b841cb` recorded wall clock 8011 s (Text), 8441 s (Vector), 7770 s (Graph), about 6.7 h per full 3-method run (about 54 s/filing/method). N>=3 repeats for S0c is about 20 h; each P0a sub-change needs at least one full run. Consider a Text-only run (about 2.2 h) for P0a sub-changes.
- Must not change in every stage unless named: gold CSVs (except S0b by user decision), prompts, model tag, default 18000 budget.

## Open Risks
- Noise band may exceed the realistic gain; P0a/P0b effects could be invisible on 149 filings.
- Gold review without independent sources could bias results; keep it in its own PR and report scores with and without disputed rows.
- Tuning on the dev set inflates P0b gains; the held-out subset must not be inspected during design.
- Cached graphs mixing parser versions if the version bump is missed.
- Typed graph migration is destructive (`IF NOT EXISTS` will not migrate).
- 8 GB VRAM may block bge-m3/e5 plus reranker; Q4 changes the model under test.
- Unverified figures in the hypothesis (chars, cross-page tables) may shift priorities once cited.
- One scanned filing and 13 continuation filings (cross-filing context) are not covered by any phase.
- Sol and Luna were unavailable, so the review used Haiku Goldfish only and spot-checks were not repeated by a stronger reviewer.

## Glossary
- Row / filing: one scored filing; "row fully correct" means every scored field matches gold.
- Gold: `evaluation_key.csv` and `evaluation_key_fields.csv`, the human-reviewed answers.
- Oracle: per-filing best of the three methods (127/149). Majority vote: 120/149.
- Schedule III Para B: SEBI Reg 30 two-column Particulars/Details disclosure table.
- Candidate: deterministic amount or duration read from a filing with scale, currency, qualifier and kind.
- Noise band: spread in correct-filing counts across repeated runs of the same configuration.
- McNemar: paired test on filings one method gets right and the other wrong.
- Kuzu / Chroma: the graph database and the vector store used by Graph and Vector methods.
- BM25 / cross-encoder: keyword ranking and pairwise reranking model; bge-m3/e5: candidate embedding models.
- Q4_K_M: 4-bit quantization of the model to fit the 8 GB GPU.

## Answers to the four open questions
1. Reader fairness: feed the reader to all three methods through the shared evidence path, run a 2x3 ablation, and report reader standalone accuracy as its own row.
2. Typed graph: build the lighter field-node plus reading-order graph first; build the typed Order graph only if named Graph-only failures remain.
3. Phase order: parser first is right, but freeze gold, review FX rows in a separate PR and re-score the baseline before P0a.
4. Targets: not measurable as written; use deltas in filings over the re-scored baseline with a noise band, minimum effect and McNemar or bootstrap.

## EGM handoff options
- Publish RFC: turn this brief into an RFC for the user to approve (requires the user's approval before any task dispatch).
- egm-draft: draft the design document from this brief (S0 then P0a/P0b first).
- Refine: send specific items back for another review pass (for example the error-cause table or the contract file).
- Conclude: stop here and keep this brief as the record.
