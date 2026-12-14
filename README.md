# Text, Vector DB, and Graph DB Benchmark for SLMs

## Executive summary

**Did the listed company win work, how much was it worth, and when must it finish?** We tested three ways to give a small language model the information it needs to answer those questions. Plain text gives it the whole filing. Vector search selects passages with similar meaning. Graph search uses keywords and the filing’s structure to find relevant sections and table rows.

**Graph search got four more filings fully right than either alternative** in the saved 25-filing Gemma run. The clearest difference was delivery time. Graph and plain text tied on identifying the event and matching the amount, but graph matched all 21 execution periods in the answer key, compared with 17 for plain text. Graph also made more follow-up searches.

### Which models are we comparing, and why?

We plan to run **three model families in four configurations**. Each configuration answers the same business questions three ways: reading the whole filing, searching by meaning (Vector DB), and searching by keyword and document structure (Graph DB). That gives us **12 comparisons**. The Gemma figures below are preliminary; the [final results table](#final-results-and-observations) is reserved for full runs.

| Model configuration | What we want to learn |
|---|---|
| Gemma 4 E4B with drafting | Our starting point. Does the advantage we saw for graph search on a small sample hold across the full corpus? |
| Qwen 3.5 9B without drafting | How accurately does Qwen identify incoming orders, amounts and delivery periods with each source of evidence? |
| Qwen 3.5 9B with drafting | Can the same Qwen model finish faster without losing accuracy or increasing the need for human review? |
| LFM3-Omni 2B | Can a smaller model meet the same quality targets with less memory? Does selecting passages help it more than reading the full filing? |

With **drafting**, a smaller model proposes text that the main model checks before accepting it. This is a speed experiment, not a second opinion on the filing. Compare the two Qwen runs with the same main model and settings to isolate drafting. All four configurations receive text, including text read from scanned pages, not the original page images.

### What changed in the results?

| Saved Gemma run, 13 Dec 2026 | Plain text | Vector search | Graph search |
|---|---:|---:|---:|
| Fully correct filings | 18/25 (72%) | 18/25 (72%) | 22/25 (88%) |
| Correct event | 24/25 | 22/25 | 24/25 |
| Amount matched the answer key | 19/21 | 18/21 | 19/21 |
| Execution time matched the answer key | 17/21 | 19/21 | 21/21 |
| Follow-up searches | 10 | 7 | 16 |

The answer key identifies 21 of the 25 filings as new orders. For those 21, a fully correct answer must match the event, amount and execution time, including when a value is absent. For the other four, only the event counts.

An earlier 25-filing check recorded **64%** fully correct for plain text and **88%** for graph. In the saved run, plain text scored **72%** (up 8 percentage points) and graph stayed at **88%**. Plain-text execution-time accuracy went from 76.2% to 81.0%. These are observations from small runs, not a controlled test of individual prompt changes. To measure the effect of any one change, rerun the same filings with the same model and settings, switching only that change on and off. The full benchmark has 150 filings, 149 eligible for scoring.

### Why a correct number could look wrong

One important numeric mismatch was a representation problem, not a difference in amount. `87.10` in the filing or gold key and `87.1` in model output are the same numeric value; likewise, `07.49` and `7.49` are equal. The earlier text-oriented number check treated some spellings as different and could reject evidence or leave INR conversion empty. The fix compares values with decimal arithmetic, treats whole amounts as integers, keeps fractional amounts numeric, and uses two decimal places only for display. This must not erase the original quote, currency, unit, or qualifier. A different issue remains when the model fails to fill an amount even though the filing evidence contains it; this was observed in REPL, DIFFNKG, and SAATVIKGL examples. Numeric normalization fixes the comparison bug, but field-specific extraction and regression tests are needed to prevent omissions.

We also found answer-quality issues beyond numbers: event direction can be reversed when a company buys from a supplier or awards work to a contractor. In the examples reviewed, GLOBAL was buying from a supplier and SEAMECLTD was awarding work to a contractor—neither should be labeled as the listed company receiving a new order. A prediction could also be marked `needs_review` because its supporting quote was attached to the wrong field. Some gold labels need source review too: TEXRAIL's maintenance term may have been confused with execution duration, and JASH's order-book value may not be the value of a newly awarded order. Check these cases against the original filing before changing the prompt or blaming the model.

## How we changed the prompts

### 1. Chain-of-thought prompting: make the decision easier to check

Chain-of-thought prompting breaks a difficult question into smaller decisions. In V5, we made those decisions visible as separate answers rather than asking for a longer explanation. We also ask the model to read the same evidence a second time independently. The second prompt highlights three common mistakes: confusing the buyer with the supplier, losing a qualification on the amount, and treating a maintenance term as a delivery deadline.

**Example:** Compare “Nivara placed an order with Orion” with “Nivara received an order from Orion.” Both contain the word *order*. The revised prompt asks which company will do the work. In the first sentence Nivara is buying; only the second reports a win for Nivara. Recording the company’s role separately makes a reversed decision easier to spot. The short explanation in the report is not a transcript of the model’s private reasoning.

### 2. Grounding: show where the answer came from

Grounding means tying a claim to evidence in the filing. We ask for an exact quote supporting the event and check it against the cited passage. Previously, a useful quote could appear only beside the general explanation. The revised prompt tells the model to attach it directly to the event. If that evidence is missing, the report flags the answer for review and still scores the fields it returned.

**Example:** “Estimated contract value exceeding ₹240 crore” supports a **lower bound**, not an exact price. The revised prompt separates the number (`240`), currency (`INR`), scale (`crore`) and meaning (`more than`). A reviewer can now see whether the model dropped “exceeding.” Matching a quote proves the words are there; it does not prove the model understood them.

### 3. ReAct: look again when the answers disagree

ReAct stands for **reason and act**. Here the action is a targeted search within the same filing. If the two readings disagree, the event lacks a supporting quote, or a citation fails validation, the model identifies what needs checking and suggests search terms. The system searches once, then asks the model to resolve disputed facts using the original and newly found passages. It compares the candidate answers rather than automatically accepting the last one.

**Example:** One reading reports 18 months and another reports five years. A search for “completion” and “maintenance” might find “complete within 18 months and maintain for five years after completion.” The follow-up prompt asks for **18 months to finish** and **five years of maintenance**. If the filing only mentions maintenance, the model should leave execution time blank. This gives it a chance to recover missing context, at the cost of extra calls. The search counts above measure that work, not how many answers it fixed.

### Other rules we added to the prompts

- **Decide who is acting before labeling an order.** The prompt separates `role` (`receives_work`, `awards_work`, or `neither`) from `event`. It tells the model not to rely on words such as “order,” “purchase order,” or “LOA”: a listed company buying from a supplier or awarding work to a contractor is not receiving a new order. A result/order-book update, an incoming award, and an earlier award's progress are also distinguished. Contrasting examples teach the direction-of-work rule.
- **Extract an explicitly reported amount independently of event classification.** An amount can still be recorded for a buyer-side contract or earlier award, but must not be replaced by revenue, capacity, budget, aggregate order-book value, or another unrelated figure. The model is instructed not to convert currencies, multiply units, round, or invent a total; conversion is code-side.
- **Separate the numeric value from how the filing qualifies it.** The prompt requests the printed number, scale/unit, currency, and qualifier as distinct fields. It defines `estimated` as `approximate`, `exceeding`/`at least` as a lower bound, `up to` as an upper bound, and a range without a single stated amount as a null numeric amount with a range qualifier. Trailing zeroes are explicitly formatting, not extra precision. Example prompts cover grouped digits, decimals, currencies, and approximate/bounded values.
- **Require evidence for the event itself.** The answer must include an exact source quote tagged to the `event` field; a quote attached only to `decision_note` does not satisfy this requirement. Role, amount, currency, unit, qualifier, and duration are returned as separate structured fields, and numeric evidence is checked against the supplied passages instead of trusting a general explanation.
- **Keep execution time separate from contract tenure.** Only delivery or completion periods populate execution duration. PPA, O&M, maintenance, warranty, and contract tenure go in a separate field; a calendar date is not converted into a duration. Examples contrast a delivery deadline with later maintenance and with a PPA that has no construction deadline.
- **Express uncertainty instead of guessing.** When the supplied filing text does not establish the event or a field value, the model should use the appropriate null/other value and explain what remains unclear. The `decision_note` is a short, evidence-linked explanation, not a trusted record of hidden chain-of-thought.

**How to review a gold-versus-output number mismatch:** first compare the exact filing quote with the model's raw numeric field; then check the same value after decimal normalization; then verify currency and scale before checking the INR conversion. If the quote contains the amount but the field is missing, that is an extraction miss. If the normalized values match but the old score did not, that was a validation/formatting defect. If the source itself does not support the gold value or its meaning is ambiguous, correct or adjudicate the gold key rather than teaching the model to reproduce it. The current gold key scores INR-normalized value but does not fully encode source currency or amount qualifier, so those dimensions need explicit labels if they are to be scored.

## Repository contents and data

The `data/corpora` benchmark corpus (PDFs, manifest, evaluation keys, and FX rates) is checked into this **public** repository so a Colab checkout gets the required source files directly. The Kùzu graph database and Chroma vector index are generated locally from the corpus and ignored by Git; each fresh clone builds a new graph database and vector index during execution. They are not transferred as a ZIP. Local virtual environments, extraction-test assets, run logs, and the `data.zip` workspace archive are excluded.

**Public-data notice:** The corpus and evaluation answer keys are public in this repository. Do not use these answer keys for a blind evaluation.

## Run in Google Colab

1. In Colab, choose **Runtime → Change runtime type → T4 GPU** (or another CUDA GPU). Generation requires a CUDA GPU; only embeddings may fall back to CPU.
2. Open `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v3.ipynb` in Colab and run from the top. Dependency setup installs only missing packages. The project bootstrap clones this public repository into the Colab runtime, where its corpus and graph store remain available for the session; there is no token or ZIP upload.
3. By default the notebook uses `gemma4-q4km` through Ollama. Before evaluation it checks that the server responds, confirms the selected model is downloaded (pulling it if needed), and sends a short chat smoke test. Ollama is launched with a 32K context, Flash Attention, and Ollama's default F16 KV cache. Set `MODEL_PRESET=qwen35-q4km` to switch to Qwen 3.5 9B Q4_K_M. For the custom Gemma 4 GGUF, classification uses basic JSON mode plus Python-side validation rather than Ollama's full JSON-schema grammar, and caps the request context at 32K. Ollama keeps model files in its own cache; the first pull downloads several gigabytes. Requests allow up to 600 seconds by default; override with `OLLAMA_REQUEST_TIMEOUT_SECONDS` if needed.
4. Each full Colab run clones GitHub `main` into a fresh directory under `/content`, prints the commit ID, and imports the pipeline from that clone. Previous directories and their databases are left untouched; clones use additional disk space until the runtime is reset. Ollama's model cache is separate and is reused. To switch to a new checkout, run from the top rather than rerunning just an evaluation cell.

The Qwen 3.5 preset disables thinking for both preflight and filing classification so the model can return a visible answer. Preflight allows up to 128 generated tokens; classification uses a separate output budget for structured JSON. Empty or malformed classification responses report the model, stop reason, and token counts when available.

The Vector DB path uses `sentence-transformers/all-MiniLM-L6-v2` by default. To override it, set `TRANSFORMERS_EMBEDDING_MODEL_ID` to a full Hugging Face Sentence Transformers model ID before running model setup. Changing the embedding model selects a separate Chroma collection.

All three paths label the reported order value as `exact` (stated without qualification), `approximate`, `lower_bound`, `upper_bound`, `range`, or `other`. “Estimated” is explicitly classified as `approximate`. This label describes the filing's wording, not independent verification of the amount. A range has no single numeric amount; an undisclosed amount has no qualifier. Numeric order amounts keep their parsed value for conversion and scoring; prediction traces and HTML reports display the amount to two decimal places (for example, `87.1` as `87.10`) without changing the verbatim source quote. The current gold key scores INR-normalized value with a 0.5% relative tolerance, but does not label source currency or qualifier, so it cannot independently measure whether qualifiers such as `approximate` or `lower_bound` were extracted correctly.

## V5 local benchmark

Four V5 local notebooks use the same shared extraction, evaluation, and reporting code: [Gemma 4 E4B draft](./Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v5_local.ipynb), [Qwen 3.5 9B Q4_K_M without draft](./Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v5_qwen.ipynb), [Qwen 3.5 with draft](./Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v5_qwen_draft.ipynb), and [LFM3-Omni-2B Q4_K_M](./Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v5_lfm3_omni.ipynb). All four use Ollama; each notebook has a model-specific default tag and supports `OLLAMA_MODEL` override. The installed Qwen draft tag `qwen35-9b-q8-draft-f27n50:latest` already includes a `DRAFT` directive in its Modelfile (`ollama show --modelfile qwen35-9b-q8-draft-f27n50:latest`), so no separate Modelfile creation is needed for this installation. Open the selected notebook from this checkout in VS Code, use the `GraphDB venv` Python kernel, and ensure Ollama is running. All four use CPU OCR and embeddings, one model request at a time, and a shared 32,768-token context by default (`V5_NUM_CTX` overrides it). Both `SAMPLE_SIZE` and `MAX_FILINGS_TO_RUN` default to `None` in each notebook, which selects the full loaded corpus. For a safe initial smoke test, set both run limits to a small value such as `2`; restore both to `None` for the full run. Each filing defaults to one extraction pass; set `V5_ENSEMBLE_EXTRACTION_PASSES=2` before starting the kernel to add a second independent verification pass. Evidence sent to each model call is capped at 18,000 characters by default and spread across up to 32 passages; set `V5_MAX_EVIDENCE_CHARS_PER_CALL` before starting the kernel to adjust the budget or `0` to disable it. Ollama generation is capped at 2,400 tokens by default (`V5_MAX_GENERATION_TOKENS` overrides it); concise decision notes and a small citation limit help avoid truncated JSON. Conflicts or invalid evidence can still trigger one bounded ReAct search and adjudication pass, so the default is at most three model calls per filing instead of four. The character budget is an approximation of tokens; increasing generation tokens addresses output truncation, not an oversized input prompt. Per-filing and aggregate results report response time, prompt/generation tokens and throughput, model-call counts, evidence volume/citations, retrieval timings, and quality metrics. Per-method Python/inference-server RAM and CPU, plus system GPU utilization/memory, are sampled when supported; unavailable metrics are reported explicitly. Run the final notebook cell to save predictions, citations, evaluation, telemetry, run configuration, and preprocessing/index timings to a timestamped JSON file under `data/v5_local/results/` and an independent HTML comparison under `data/v5_local/reports/`. The HTML filename identifies the Text/Vector/Graph comparison, notebook version, UTC timestamp, and run ID; it is written as a file, not embedded into notebook output. Data generated by the run stays in `data/v5_local/`, separate from V4.

Check ingestion errors and `context_overflow` before comparing scores. `V5_NUM_CTX` overrides the context for all methods; raising it increases memory use.

## V5 evaluation best practices and lessons from small samples

Treat small-sample runs as diagnostic evidence for improving the pipeline, not as proof of full-corpus accuracy. A 25-filing run is still partial against the 150-manifest / 149-scored-row benchmark. Report accuracy, evidence-review rate, citations, and performance separately; a valid exact quote proves textual grounding, not correct interpretation. Keep model-written decision notes short and evidence-linked. They are generated explanations, not a faithful record of hidden chain-of-thought, and must not override structured fields, source quotes, or reviewed labels.

Recommended implementation and review practices:

- **Define event direction from the listed company's perspective.** First extract the actor/role (`receives_work`, `awards_work`, `neither`), then derive the event. `new_order` means the listed company receives or is awarded work. A company placing a purchase order with a supplier or awarding an LOA to a contractor is not receiving that order. Treat a general order-book/results update as its own event. Keep contrasting buyer-side, recipient-side, partner-award, and order-book examples in prompt tests.
- **Ground every critical field independently.** Require exact source evidence for event, role, amount, currency, unit, qualifier, and time fields. Validate the quote against the filing. A `decision_note` citation is not a substitute for an `event` citation. Keep review/citation status separate from extraction correctness so a review flag does not erase an otherwise structured prediction from scoring.
- **Represent money as numeric data plus preserved source wording.** Keep the model's amount numeric (integer when whole, decimal number when fractional), with currency, scale, and qualifier as separate fields; retain the verbatim quote for audit. Normalize numeric values with decimal arithmetic for evidence checks so `87.1` matches `87.10` and `7.49` matches `07.49`, while `87.1` does not match `87.11`. Remove grouping separators safely, retain leading/trailing-zero equivalence, and convert to INR only with an explicit dated FX rate. The two-decimal trace format is display-only and must not change the value used for scoring.
- **Separate execution duration, contract tenure, and calendar deadline.** “Execute within 24 months” is an execution duration; “maintenance for two years” may describe tenure; “by March 2026” is a calendar deadline, not a duration. Keep separate fields and have a human review gold labels when the filing does not clearly identify which kind of time period it states.
- **Make the gold key match the actual task.** Review labels against the original filing before treating the key as truth, especially event direction, order-book figures, approximate/bounded values, currencies, and execution-versus-tenure distinctions. Score source currency and amount qualifier if those matter to the use case; the existing INR-value score alone does not verify either. Distinguish unlabelled fields from gold nulls.
- **Compare retrieval methods on equal footing.** Use the same filings, model/version, prompt, context, and scoring rules. Record retrieval evidence and model-call budgets: graph retrieval may improve evidence coverage or duration extraction while costing more inference time. Repeat on representative and edge-case samples, inspect per-field mismatches, then run the full benchmark before making broad performance claims.
- **Add focused regression examples from observed failures.** Include numeric formatting/leading-zero cases, buyer-versus-recipient events, order-book updates, ambiguous deadlines/tenure, no-amount disclosures, and exact/approximate/bound qualifiers. Test both extraction and scoring so evidence that contains a value cannot silently yield a missing numeric result.

For a small smoke test, set `SAMPLE_SIZE = 2` and `MAX_FILINGS_TO_RUN = 2` before setup and classification. Set both to `None` for the full corpus; ensure the active kernel has reloaded the latest shared pipeline before rerunning inference.

## V4 text + image notebooks

Two separate V4 notebooks are provided: `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_gemma.ipynb` (Gemma draft preset) and `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_qwen.ipynb` (Qwen 3.5 preset). Both use pypdfium2 to render and retain page images, pdfplumber for native text and tables, and docTR OCR for pages with little native text. OCR output is retained as evidence even when noisy. Page images are linked to filings in Kùzu; the model receives OCR/native text rather than image pixels. OCR runs on CPU in batches of up to two pages, and PDF page resources are released as each page finishes. V4 uses a 256 MiB Kùzu buffer pool and keeps graph data in Kùzu rather than duplicating it in Python. Filing classification uses `BATCH_SIZE = 5`.

The V4 notebooks default to the full corpus (`SAMPLE_SIZE = None` and `MAX_FILINGS_TO_RUN = None`). For a two-filing smoke test, set `SAMPLE_SIZE = 2` before corpus setup. They retain evidence-backed contract amounts independently of event classification. The Gemma and Qwen variants retry transient Ollama model-list failures up to three attempts.

`Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_lfm3_omni.ipynb` adds a third model comparison using LiquidAI LFM3-Omni-2B Q4_K_M and a separately started llama.cpp server (b11960 or newer). Follow its setup cell for the server command. It uses the same native/OCR text as the other variants, not image inputs, and checks structured chat before corpus processing.

For Kaggle, the `v4-text-image` branch must be available on the public GitHub repository because the notebooks clone that branch at runtime. Select a GPU accelerator and Internet, then choose **Save Version → Save & Run All**. The Gemma notebook configures the Gemma draft model; the Qwen notebook defaults to Qwen 3.5. The first run installs any missing PDF/OCR dependencies and downloads model assets. No private Hugging Face pipeline token is required.

If a full Gemma run restarts the kernel, pull the latest Gemma notebook from `v4-text-image` before retrying. Older Kaggle copies that embed the pipeline do not pick up the fixes by rerunning setup. The ingestion cell logs the filename before processing it and reuses completed filings when rerun against the same database. If it restarts again, check the run log for the last cell and filename printed.

If `kaggle kernels push -p .` returns `401 Unauthorized`, the upload was rejected before the notebook ran. Check that `kaggle kernels list --mine` shows the notebook under the intended account and that the owner in `kernel-metadata.json` matches that account. If authentication fails, refresh your credentials through Kaggle Settings and use the credential format supported by your CLI version. On Windows, keep the legacy `kaggle.json` in `%USERPROFILE%\.kaggle` (unless `KAGGLE_CONFIG_DIR` overrides it); the Linux `chmod 600` command is not required. Do not paste or commit the key. If listing works but pushing still returns 401, use the Kaggle web editor while signed into the owner account.

## Run locally

Use a Python environment with the dependencies listed by the notebook setup cell, install Ollama and start its service, then open the notebook from this project directory. Select a CUDA-enabled runtime for GPU-backed Ollama inference. The notebook's setup checks the active kernel and installs only missing Python dependencies.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Final results and observations

See the [changelog](CHANGELOG.md) for the rollback checkpoint and changes to evidence validation.

### Gemma extraction audit

The saved full Gemma run `d69befcab0554b558c4479af4acc143b`, rescored on the current gold key, had these mutually exclusive failures. A new-order row must match event, INR value, and execution months to pass.

| Method | Correct / 149 | Duration only | Value only | Both details | Event only |
|---|---:|---:|---:|---:|---:|
| Plain text | 92 (61.7%) | 25 | 18 | 7 | 7 |
| Vector DB | 97 (65.1%) | 17 | 17 | 6 | 12 |
| Graph DB | 96 (64.4%) | 22 | 19 | 4 | 8 |

- **L&T (106870219):** All methods treated `300 MW` as ₹300. No exact price was stated; the generic order-category table is not a project quote. This was not specific to vector retrieval.
- **JKIL (106576875):** The amount citation contained ₹23.60 billion, but the structured value was ₹2.36 billion. A valid, unambiguous monetary quote can now repair such mismatches.
- **JYOTISTRUC (106871209):** A valid quote stated 18 months from the letter of intent while the duration field was empty. Unambiguous completion quotes can now supply the duration.
- **3IINFOLTD (106660102):** All methods treated three years of ongoing services as completion time. The corrected gold duration is blank. Wrong-but-populated durations without a decisive citation still need separate review.

**Status: Full results pending.** A dash means not yet reported, not zero. Keep partial runs in the executive summary. Fill in a row only after accounting for all 150 filings and scoring the 149 eligible cases against the same answer key.

**Run record:** Dates and report IDs: — · Hardware: — · Model tags and drafting settings: — · Prompt/code version: — · Context limit: — · Corpus and answer-key versions: — · Exceptions or failed filings: —

### Which combinations met the quality targets?

The targets are **at least 95% fully correct filings** and **at least 98% of real orders retained**. Report percentages for accuracy, retention and review. Score amount and execution time only on orders in the answer key. Use the same timing and memory measurement for every row.

| Model | Evidence | Fully correct | Orders retained | Event correct | Amount correct | Execution time correct | Needs review | Seconds/filing | Peak GPU memory (GiB) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Gemma 4 E4B draft | Plain text | — | — | — | — | — | — | — | — |
| Gemma 4 E4B draft | Vector DB | — | — | — | — | — | — | — | — |
| Gemma 4 E4B draft | Graph DB | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B | Plain text | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B | Vector DB | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B | Graph DB | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B draft | Plain text | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B draft | Vector DB | — | — | — | — | — | — | — | — |
| Qwen 3.5 9B draft | Graph DB | — | — | — | — | — | — | — | — |
| LFM3-Omni 2B | Plain text | — | — | — | — | — | — | — | — |
| LFM3-Omni 2B | Vector DB | — | — | — | — | — | — | — | — |
| LFM3-Omni 2B | Graph DB | — | — | — | — | — | — | — | — |

### What explained the differences?

| Question | Observation to record | Finding and supporting filing or report ID |
|---|---|---|
| Did retrieval help? | For each model, compare Vector DB and Graph DB with plain text. Count filings corrected and newly missed, and show which passage made the difference. | — |
| Did drafting help? | For each evidence method, compare Qwen time per filing, accuracy and review rate with and without drafting. | — |
| Did grounding and follow-up searches help? | Give an example of a supported correction and an unresolved case. Separate search counts from verified corrections; note whether a controlled comparison was run. | — |
| Why did answers disagree with the key? | Separate missing evidence, misread roles or dates, numeric formatting, currency or scale errors, and disputed answer-key entries. | — |
| What did the extra accuracy cost? | Compare elapsed time, memory and human reviews among configurations that met both targets. | — |

### Final recommendation

- **Decision:** Recommend [model + evidence method] for [use case], or explain why none met both targets.
- **Evidence:** Compared with [baseline], it got [count] more filings fully right, missed [count] real orders and required [count] human reviews at [seconds] per filing.
- **Remaining risks:** [Cases requiring human review, unresolved answer-key questions and limits of the comparison.]
- **Next step:** [One change to test, the comparison to run and the result that would change the decision.]
