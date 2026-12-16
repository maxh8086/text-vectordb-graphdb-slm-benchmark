# V5 measurement foundation (S0a2)

Branch: docs/v5.0.3-measurement-docs. Facts computed from `data/corpora/evaluation_key.csv`,
`evaluation_key_fields.csv`, `data/corpora/README.txt`, and `data/v5_local/results/benchmark_47b841cb5e1e47c6919f94b59d80c47c.json`.
No code or data files changed.

## 1. Scored set

- `evaluation_key.csv` has 150 rows (50 each in finding27d/e/f). `evaluation_key_fields.csv` has 149 seq_ids (49/50/50).
- The one missing seq_id is **106727847 MCLOUD** (`score_eligible=false`, event `UNREADABLE`). Its PDF is a truncated
  NSE download that could not be fetched whole (README line 7: "MCLOUD 106727847 could not be fetched whole: NSE returned
  only partial copies"; README line 6: "Two PDFs are truncated downloads ... keyed UNREADABLE"). The field key has no row for it.
- **Scored N = 149.** One filing = 100/149 = **0.671 percentage points**.
- Benchmark denominator: each method's `evaluation.rows` has 149 rows (`summary.rows = 149`, the `new_order_rows` denominator for value and months is 133). The `predictions` lists hold 150 entries; MCLOUD's ingestion failed (`Unexpected EOF`) and it is not scored.
- The 47b841cb run (2026-12-14) used the post-2026-12-10 key, so it scores the same 149 rows (SEPC 106542042 added as `results_or_order_book` per README line 8; the pre-change key is kept as evaluation_key.before_sepc.csv).

## 2. Baseline 47b841cb (Qwen3.5-9B Q8 draft, 2026-12-14)

| Method | Row correct | Event | Amount (new_order, N=133) | Months (N=133) | Wall-clock s | s/filing (N=149) | Prompt tokens | Evidence chars (initial + ReAct) |
|---|---|---|---|---|---|---|---|---|
| Plain Text | 119/149 (79.9%) | 142/149 (95.3%) | 120 (90.2%) | 118 (88.7%) | 8010.9 | 53.8 | 824,662 | 588,831 + 302,836 = 891,667 |
| Vector DB | 111/149 (74.5%) | 140/149 (94.0%) | 118 (88.7%) | 114 (85.7%) | 8440.8 | 56.6 | 991,183 | 774,314 + 427,379 = 1,201,693 |
| Graph DB | 116/149 (77.9%) | 140/149 (94.0%) | 119 (89.5%) | 119 (89.5%) | 7770.2 | 52.1 | 1,022,173 | 776,837 + 464,264 = 1,241,101 |

Notes: model calls 283 (Plain Text), 290 (Vector), 305 (Graph). Wall-clock is per method run (`runtime.wall_clock_seconds`).
Evidence chars are the `total_*_evidence_chars` summary fields; they are recorded, not "not recorded".

## 3. Plain Text error-cause table (47b841cb)

Plain Text rows not fully correct: **30 of 149** (matches the hypothesis count of 30). Classes follow the
hypothesis Evidence 6 groupings where the filing is listed there. Unlisted filings (PTCIL, NEWGEN, EMSLIMITED, KNRCON,
WAAREERTL) are classed from the prediction record (quote, `amount_check`, `decision_note`).

| # | seq_id / ticker | Wrong fields | Gold > predicted (short) | Class | Basis |
|---|---|---|---|---|---|
| 1 | 106557831 ADANIPOWER | amount | None > 5.3 | model | tariff Rs 5.30/kWh read as amount (Evidence 6) |
| 2 | 106610533 OSWALPUMPS | months | 12 > 2 | model | "60 days" duration read as 2 months; gold 12 (Evidence 6, missed months) |
| 3 | 106652883 EPACKPEB | months | 4 > None | model | months missed (Evidence 6) |
| 4 | 106654223 ATLANTAELE | amount | 285.15 cr > None | post-processing | amount flagged `unverified_monetary_amount` and rejected (Evidence 6) |
| 5 | 106660102 3IINFOLTD | months | None > 36 | model | "3 years" tenure read as execution months (Evidence 6) |
| 6 | 106701254 PTCIL | months | 24 > None | model | months missed; value correctly None (not listed in Evidence 6) |
| 7 | 106746556 BCLIND | event, amount, months | results_or_order_book > new_order | event-policy | ethanol allocations, not an order (Evidence 6) |
| 8 | 106849534 POWERMECH | amount | 4,920,000,000 > None | post-processing | 492 cr flagged `unverified_monetary_amount` (Evidence 6) |
| 9 | 106862970 ACMESOLAR (d) | event | new_order > other | event-policy | PPA (Evidence 6) |
| 10 | 106869375 RVNL | amount, months | 865.8M / 14 > None / None | model | amount not extracted, `amount_check` None; Evidence 6 says post-processing, record does not show rejection (discrepancy) |
| 11 | 106489266 IRB | event, amount, months | other > new_order (3,087 cr) | event-policy | LoA on toll road, gold other (Evidence 6) |
| 12 | 106508100 HECPROJECT | months | 12 > None | model | months missed (Evidence 6) |
| 13 | 106525138 SEPC | event | new_order > other | event-policy | LOI, no value (Evidence 6) |
| 14 | 106536501 TEXRAIL | months | None > 24 | model | tenure read as months (Evidence 6) |
| 15 | 106539918 RPPINFRA | months | 12 > None | model | months missed (Evidence 6) |
| 16 | 106592501 ZAGGLE | event, months | new_order > other; 36 > None | event-policy | agreement type (Evidence 6) |
| 17 | 106603818 BAJEL | amount | None > 400 | post-processing | "Rs. 400 Crores" stored as 400 INR, scale lost (Evidence 6; gold value also blank) |
| 18 | 106611968 NEWGEN | amount | 144.7M > None | post-processing | 1,125,608 flagged `unverified_monetary_amount`, rejected (not in Evidence 6; from record) |
| 19 | 106644023 INNOVISION | amount, months | 365,729,635 > 635 | input-structure | Indian digit grouping "36,57,29,635" parsed to 635 (Evidence 6 scale group; parse cause) |
| 20 | 106833479 ACMESOLAR (e) | event | new_order > other | event-policy | PPA (Evidence 6) |
| 21 | 106851925 DENTA | event, amount, months | results_or_order_book > other | event-policy | results and order-book press release (Evidence 6) |
| 22 | 106872008 EMSLIMITED | months | 12 > None | model | months missed; amount correct (not in Evidence 6; from record) |
| 23 | 106471613 GPTINFRA | months | 36 > 6 | gold-ambiguity | text says "executed in 6 months", gold 36; prediction follows text (Evidence 6 listed as missed months) |
| 24 | 106528782 SUBEXLTD | amount, months | None > 113,175,000; None > 36 | gold-ambiguity | USD 1.25M, 3-year engagement; gold blank for both fields (FX gold group; also tenure) |
| 25 | 106537892 KNRCON | amount | 21,630,700,000 > None | post-processing | 2,163.07 cr flagged `unverified_monetary_amount` (not in Evidence 6; from record) |
| 26 | 106646041 SAIPARENT | amount, months | 1,045,000,000 > 1,052,700,000; None > 120 | model | 10-year tenure read as months (Evidence 6); amount gap is FX rate |
| 27 | 106761659 STLTECH | amount | None > 27,472,320,000 | gold-ambiguity | USD 288M, gold blank (Evidence 6 FX gold group) |
| 28 | 106773997 HLEGLAS | amount | None > 2,264,386,600 | gold-ambiguity | EUR 20.56M, gold blank (Evidence 6 FX gold group) |
| 29 | 106792568 VASCONEQ | amount | 6,607,900,000 > 660.79 | post-processing | "Rs. 660.79 crore" stored as 660.79 INR, scale lost (Evidence 6) |
| 30 | 106830135 WAAREERTL | months | None > 12 | gold-ambiguity | gold blank; "completed in FY 2027-28" gives a 12-month guess (not in Evidence 6; from record) |

Per-class counts (sum = 30):

| Class | Count | Share |
|---|---|---|
| input-structure (table/parse/continuation) | 1 | 3.3% |
| post-processing (code rejected/altered value) | 6 | 20.0% |
| model (misread present clear text) | 11 | 36.7% |
| event-policy (PPA/LOI/L1/order-book) | 7 | 23.3% |
| gold-ambiguity | 5 | 16.7% |
| **Total** | **30** | 100% |

**Input-structure share = 1/30 = 3.3%, below 50%.**

STOP: re-plan before P0a. Input-structure is only 3.3% of Plain Text errors, so the hypothesis claim that most errors come
from input structure is not supported for this method. Re-plan before P0a.

Other notes:
- Evidence 6 lists 24 names covering 25 rows (ACMESOLAR counts twice). The 5 rows not in Evidence 6 are PTCIL, NEWGEN, EMSLIMITED, KNRCON and WAAREERTL; the hypothesis count of 30 is correct but its group list is incomplete.
- Evidence 6 places SUBEX and GPTINFRA in more than one group; they are classed here by where the gold field is blank or disputed.
- Plain Text feeds whole-filing text, so table-continuation failures (hypothesis Evidence 2) are rare for it; they affect Graph and Vector more.

## 4. Held-out subset (frozen)

Method: sort the 149 scored seq_ids, compute `hashlib.sha256(f"v5-heldout-{seq_id}".encode()).hexdigest()`, sort by that
digest ascending, take the first 35. The dev set is the other 114 scored filings.

Held-out 35 (seq_id : ticker):
106870365 REFEX, 106592735 MARSONS, 106530063 KERNEX, 106611968 NEWGEN, 106528782 SUBEXLTD, 106610533 OSWALPUMPS,
106656141 BCPL, 106749272 ABCOTS, 106779613 KRYSTAL, 106862055 CAPACITE, 106714865 CPEDU, 106538367 BHEL,
106471613 GPTINFRA, 106792568 VASCONEQ, 106829538 RAILTEL, 106542690 SIGNPOST, 106466115 ASTRAMICRO, 106872008 EMSLIMITED,
106485155 DEVIT, 106761659 STLTECH, 106465322 ASHOKA, 106462445 HFCL, 106698975 CSM, 106480300 LT, 106525138 SEPC,
106511594 HAL, 106550687 MCLOUD, 106643050 HFCL, 106874717 AGASTYAEN, 106763604 MARINE, 106471697 REFEX,
106869659 VASCONEQ, 106556031 MAHEPC, 106833479 ACMESOLAR, 106646041 SAIPARENT

Frozen rule: no tuning (synonym maps, rules, prompts) may inspect these 35 filings. Report dev and held-out accuracy separately
from P0b on.

Baseline 47b841cb row accuracy on the two splits (for reference only):

| Method | Held-out (35) | Dev (114) |
|---|---|---|
| Plain Text | 25/35 | 94/114 |
| Vector DB | 23/35 | 88/114 |
| Graph DB | 25/35 | 91/114 |

Note: 106550687 MCLOUD is a different filing from the excluded 106727847 MCLOUD.

## 5. Q4 decision

"Keep the Q8 model fixed for S0-G1 comparisons; Q4 is evaluated later as its own re-baseline (all methods re-run) — pending user confirmation."

## 6. Benchmark command note

- V5 runs come from the v5 notebooks in the repo root, not `run_notebook_pipeline_benchmark.py` (stale).
- The notebook that produced 47b841cb is `Text_vs_VectorDB_vs_GraphDB_Pipeline_Qwen35-9b-Draft(Speculative Decoding)_v5.ipynb`
  (its `notebook_version` is `v5-qwen-draft`). Other v5 notebooks: `..._Gemma4-E4B_v5.ipynb`, `..._Gemma4-E4B-FineTuned_v5.ipynb`,
  `..._LFM3-Omni2B_v5.ipynb`, `..._LFM3_1.7b_v5.ipynb`, `..._Qwen3.5-9B_v5.ipynb`.
- Results: the notebook calls `write_benchmark_report(run_dir / "results", BENCHMARK_RUN_ID, ...)` with
  `run_dir = data/v5_local`, which writes `data/v5_local/results/benchmark_<run_id>.json`; the HTML goes to `data/v5_local/reports`.
- Env vars: `V5_ENSEMBLE_EXTRACTION_PASSES` (default 1), `V5_EXPERIMENTAL_AWARD_EXTRACTION` (must be "1" to enable),
  `V5_MAX_EVIDENCE_CHARS_PER_CALL` (default 18000), `V5_MAX_GENERATION_TOKENS` (default 2400) in `graphdb_pipeline/config.py`;
  `V5_NUM_CTX` (default 32768) is read in the notebook. The 47b841cb run used context 32768, temperature 0, max 1200 generated tokens per call.
