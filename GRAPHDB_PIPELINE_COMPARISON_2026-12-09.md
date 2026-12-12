# GraphDB pipeline comparison — 2026-12-09

## What changed

The review pipeline now follows the notebook's structural ingestion path and can run against either the 12-PDF pilot manifest or the full 150-PDF evaluation manifest. The notebook validates each source hash and keeps prose paragraphs separate from detected table rows. Keyword search retrieves evidence from Neo4j and caps selection at two matched nodes per filing. The runner executes the notebook's own code cells, prompts, and quote validator; it does not fork a second implementation of those rules.

Batch ingestion now records a per-file failure and continues. The graph audit reconciles nodes against successfully parsed filings, and the runner removes the run's filing nodes after completion. Each Ollama request writes a token/latency/status event using Market-Scanner's existing telemetry schema.

Files added or updated:

- `run_notebook_pipeline_benchmark.py` — repeatable runner and per-request telemetry capture.
- `neo4j_gemma4_quote_grounded_debugger-v2.ipynb` — dual manifest support; per-file ingestion error handling; graph counts based on successful ingestions.
- `data/benchmark_runs/` — model answers, quote audits, execution logs, and telemetry JSONL for the runs below.

## Corpus audit

The full evaluation manifest has 150 PDFs. `pdfplumber` parsed 147 of them: 326 pages, 211 sections, 361 paragraphs, 1,337 table rows, and 625,617 extracted characters.

Three PDFs did not enter the graph:

| Split | Symbol | Seq ID | Outcome |
| --- | --- | ---: | --- |
| finding27d | SEPC | 106542042 | `pdfplumber` reports `Unexpected EOF`; a fresh download from the recorded NSE URL has the same defect. PyMuPDF also recovers zero pages. |
| finding27d | MCLOUD | 106727847 | `pdfplumber` reports `Unexpected EOF`; a fresh download from the recorded NSE URL has the same defect. PyMuPDF also recovers zero pages. |
| finding27f | REPL | 106739630 | Image-only/scanned PDF; no extractable text. OCR is required. |

These are explicit ingestion failures in each result artifact, not silent omissions. The two NSE source files appear malformed; the scanned PDF needs a deterministic OCR stage before graph insertion.

## Full 150-PDF run: tuned v1.0 vs. stock Gemma Q4_K_M

Both models used the same 147 successfully ingested filings, Neo4j evidence, three questions, temperature 0, and exact-substring citation check.

| Question | Tuned v1.0 exact quotes | Stock Q4_K_M exact quotes |
| --- | ---: | ---: |
| Order values | 4 valid / 1 invalid | 5 valid / 0 invalid |
| Execution timelines | 3 valid / 2 invalid | 5 valid / 0 invalid |
| Related-party checks | 3 valid / 0 invalid | 5 valid / 0 invalid |
| **Total** | **10 / 13 (76.9%)** | **15 / 15 (100%)** |

| Model | Prompt tokens | Generated tokens | Model-call time | Calls |
| --- | ---: | ---: | ---: | ---: |
| Tuned v1.0 IQ4_XS | 54,809 | 1,610 | 88.3 s | 3 |
| Stock Gemma Q4_K_M | 55,286 | 1,353 | 86.4 s | 3 |

On the 12-file pilot with the same notebook questions, tuned v1.0 produced 10/14 exact quotes (71.4%) and stock Q4_K_M produced 13/13 (100%). This is a citation-grounding result, not a fact-accuracy score.

The stock model's full-corpus answers were more consistently tied to exact source nodes. The tuned model returned plausible order and duration summaries, but two timeline citations and one order-value citation failed the exact-quote check. Both models still need review for answer completeness, unit interpretation, false negatives, and retrieval recall.

## Difference from the earlier GraphDB pilot

The previous matched pilot used PyMuPDF page text blocks plus `Page.find_tables()` table rows, retrieved in page/kind/index order, and scored 12 filing-level `new_order` answers against the task key. It produced 525 graph nodes from 12 PDFs/28 pages. Its saved scores were:

| Earlier pilot arm | Tuned v1.0 | Stock Q4_K_M |
| --- | ---: | ---: |
| Flat text + quote gate | 5/12 | 5/12 |
| PyMuPDF Neo4j graph + quote gate | 6/12 | 3/12 |

The notebook path differs in three ways: it uses `pdfplumber` table geometry and keeps table rows intact; it ranks evidence by query terms and balances selection per filing; and its three questions ask for multi-filing summaries. The new 10/13 and 15/15 figures therefore **cannot be directly compared** with the prior 6/12 and 3/12 task-key scores. The question set and scoring unit changed. A strict parser/retrieval ablation needs the 12 filing-level prompts and `score_first.py` run unchanged on both parsers.

## Interpretation and next fixes

1. The notebook method parses and retrieves table evidence at scale more cleanly than the original pilot's page-order context, but the current notebook dashboard only measures quote validity. It does not establish semantic correctness or recall.
2. On the same notebook questions and evidence, stock Gemma Q4_K_M had higher exact-quote validity than tuned v1.0 (100% vs. 76.9%). Do not conclude that the stock model is more factually accurate until answers are checked against independently reviewed expected facts.
3. Add OCR for image-only PDFs and classify malformed source files before ingestion. For this corpus, that means enabling a deterministic OCR stage for REPL and obtaining corrected source copies for SEPC and MCLOUD.
4. For a decision between the old and notebook graph paths, rerun the 12 filing-level `new_order` cases with identical prompts, models, answer keys, and `score_first.py` scoring. Keep image inputs disabled for that parser/retrieval-only comparison.

## Reproduction

From `GraphDB_UseCase`, with the notebook Neo4j service on `localhost:27687` and Ollama on `localhost:11434`:

```powershell
.\.venv\Scripts\python.exe .\run_notebook_pipeline_benchmark.py `
  --model gemma-4-e4b-it-market-expert:v1.0-iq4_xs `
  --run-name all150-v1-tuned `
  --corpus .\data\corpora

.\.venv\Scripts\python.exe .\run_notebook_pipeline_benchmark.py `
  --model hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M `
  --run-name all150-stock-q4 `
  --corpus .\data\corpora
```

The two telemetry sidecars were validated and submitted through Market-Scanner's safe importer. The importer acknowledged all six full-corpus events as already present (three duplicate acknowledgements per model, zero failures); the earlier 12-file run imported six events successfully.
