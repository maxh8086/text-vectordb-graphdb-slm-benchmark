# Text, Vector DB, and Graph DB Benchmark for SLMs

## Executive summary

**Did the listed company receive a commercial order or award, what amount and currency did the filing disclose, and what delivery or contract timeline was stated?** This is an extraction and rough order-book sizing use case—not a forecast of realized revenue, margin, execution success, or final collected value. We compare three ways to provide filing evidence to a small language model: plain text reads the whole filing, vector search selects semantically similar passages, and graph search uses keywords and filing structure.

**Bottom line:** The most accurate configuration is Qwen 3.5 9B Q8 draft with plain text (79.9% fully correct, 97.0% retention), but it takes about 54 seconds per filing. The best balance of speed and accuracy is Gemma 4 E4B draft with graph search (69.1% fully correct, 100.0% retention, 8.3 seconds per filing). No configuration meets the 95% fully-correct target, so none is ready for production; see the [V5 notebook comparison](data/v5_local/reports/V5_Notebook_Comparison.html).

```mermaid
flowchart TD
    A["Same source filing"] --> T["Plain text: read all extracted pages"]
    A --> V["Vector DB: select passages by meaning"]
    A --> G["Graph DB: select passages by keywords and filing structure"]
    T --> P["Extract direction, milestone, disclosed amount, and timelines"]
    V --> P
    G --> P
    P --> S["Compare with the same source-reviewed gold labels"]
```

### Problem statement and expected outcome: incoming order-award disclosures

The target is to identify **commercial work coming to the listed company**, not every filing containing the word “order.” First establish who is buying and who will perform the work. Keep orders **received/awarded to the listed company**; exclude orders the listed company places with suppliers and contracts it awards to another party. Court, tax, regulatory, and other non-commercial orders are negative examples. An order-book total or update is not a newly received individual order and must be labeled separately.

Use the following keyword tiers to prioritize and label the gold set. Keywords are retrieval/review cues, not sufficient proof on their own; the filing must establish the listed company’s role and the actual milestone.

| Priority | Documented keywords | Gold-label treatment |
|---|---|---|
| **A — highest precision** | Letter of Award (LoA), award/receipt of order, work order, purchase order, bagged order, bagged contract, order win | Prioritize as confirmed incoming commercial awards when the listed company is the recipient. Add look-alike court and tax orders as contextual negatives. |
| **B — tender and agreement stages** | LOI, L1/lowest bidder, concession agreement, Power Purchase Agreement (PPA) | Label the actual stage separately: tender/bid, L1 selection, LOI, agreement signed, or confirmed award. Record binding status and explicit conditions. Do not count a tender or L1 result as a confirmed order without evidence that it was awarded/secured/signed as applicable. |
| **C — optional sector terms** | EPC contract, commercial operations, Ministry of Defence (MoD), procurement order, supply contract, multi-year deal, digital-transformation contract, managed-services agreement | Include varied sectors and contextual negatives. Count as an incoming award only when the source explicitly describes an award, receipt, securing, or signing event and the listed company is the recipient. |

**Gold-set and scoring conditions**

- Assign each filing a direction/role (listed company receives work, buys work, awards work to another party, or neither), a commercial/non-commercial label, and an event milestone/status. Preserve B-stage distinctions rather than collapsing a bid, L1 selection, conditional LOI, signed agreement, and confirmed award into one `new_order` label. Keep order-book updates distinct from new awards.
- For a disclosed amount, capture the **source-stated numeric value, currency, and scale/unit** (for example, `1,369`, `INR`, `crore`) and preserve its qualifier (`approximate`, `at least`, `exceeding`, or range). Normalize formatting for numeric comparison only; do not convert everything to INR as the primary gold value. A missing amount is missing, not zero. Currency conversion is a separate optional aggregation step; do not add unlike currencies without an explicit FX basis.
- Amount evidence citations are **not an acceptance criterion for this use case**. The value should be available for audit, but amount scoring checks the captured number/currency/scale/qualifier against the gold label. Event evidence can still be retained for traceability and error diagnosis; it must not substitute for correct direction or milestone classification.
- Capture delivery/execution timeline separately from contract tenure. Delivery timing is medium priority; contract period is low priority. Do not treat warranty, maintenance, defect-liability, or contract tenure as delivery time. Capture physical units/quantity/capacity when disclosed, especially when no contract amount is stated; when an amount is stated, units are supplementary and lowest priority.
- Report priority-A incoming-award precision/recall and direction errors prominently. Report B-stage milestones separately, then amount/currency/scale/qualifier accuracy, delivery-timeline accuracy, contract-period accuracy, and optional physical-unit coverage. Combined-row accuracy should be defined against these use-case fields and their priorities, not as an opaque all-fields-equal score.

**Expected output:** a source-grounded, reviewable table of incoming commercial awards with recipient/direction, milestone and status, disclosed amount in its original currency and scale (plus qualifier), delivery timeline, contract period, and optional physical units. This is for a rough disclosed-order-quantum estimate across filings. It is not an assertion that the full amount will be recognized as revenue or realized after execution.

**Inference profiles:** V5 defaults to the pre-`53d237d` prompt and response schema. To test the expanded award-stage prompt, binding status, material conditions, and event-quote recovery, set `V5_EXPERIMENTAL_AWARD_EXTRACTION=1` before starting the notebook kernel (or set `config.EXPERIMENTAL_AWARD_EXTRACTION = True` after setup). Rerun inference, not just the score cell, when changing profiles. Keep the model, filing set, method, and gold key fixed when comparing them. Use the experimental profile to evaluate binding status and material conditions against a source-reviewed key.

**Alignment note:** the existing V5 `evaluation_key.csv` and saved INR-value/combined-row scores were built for an earlier scoring contract (including INR-normalized amount comparison). They are useful historical results but do **not** fully measure this revised objective. The evaluator now supports optional `use_case_role`, `use_case_stage`, `use_case_binding_status`, `use_case_conditions`, `source_amount`, `source_currency`, `source_scale`, and `source_qualifier` gold columns and reports direction, milestone, binding-status, conditions, source-amount, incoming-award precision/recall/F1, and core-row metrics when those labels are present. Before claiming the benchmark answers this problem statement, review the gold set for direction and B-stage milestones, populate those source-verified labels, and rerun the benchmark. Do not infer labels from model output or interpret a prior INR-accuracy score as source-amount capture.

### Which models are we comparing, and why?

We plan to run **three model families in six configurations**. Each configuration answers the same business questions three ways: reading the whole filing, searching by meaning (Vector DB), and searching by keyword and document structure (Graph DB). That gives us **18 comparisons**. The full-corpus results (150 filings, 149 scored) are recorded for five of the six configurations at git 093ea01 (Qwen 3.5 9B without drafting has no completed run) in the results table under "Final results and observations" and in data/v5_local/reports/V5_Notebook_Comparison.html.

| Model configuration | What we want to learn |
|---|---|
| Gemma 4 E4B with drafting | Our starting point. Does the advantage we saw for graph search on a small sample hold across the full corpus? |
| Qwen 3.5 9B without drafting | How accurately does Qwen identify incoming orders, amounts and delivery periods with each source of evidence? |
| Qwen 3.5 9B with drafting | Can the same Qwen model finish faster without losing accuracy or increasing the need for human review? |
| LFM3-Omni 2B | Can a smaller model meet the same quality targets with less memory? Does selecting passages help it more than reading the full filing? |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Does a fine-tuned Gemma do better than the base Gemma draft? |
| LFM3 1.7B (HF) | How does a small non-Omni LFM3 compare on runtime and accuracy? |

With **drafting**, a smaller model proposes text that the main model checks before accepting it. This is a speed experiment, not a second opinion on the filing. Compare the two Qwen runs with the same main model and settings to isolate drafting. All six configurations receive text, including text read from scanned pages, not the original page images.

### What changed in the results?

**Full-corpus results (093ea01, 149 scored filings)**

| Configuration | Best method | Fully correct | Orders retained | Seconds per filing |
|---|---|---:|---:|---:|
| Qwen 3.5 9B Q8 draft | Plain text | 79.9% | 97.0% | 53.8 |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Plain text | 75.2% | 96.2% | 48.2 |
| Gemma 4 E4B draft | Graph DB | 69.1% | 100.0% | 8.3 |
| LFM3 1.7B (HF) | Vector DB | 50.3% | 98.5% | 8.3 |
| LFM3-Omni 2B Q4_K_M | Plain text | 33.6% | 97.7% | 11.7 |

No configuration reaches the 95% fully-correct target; only Gemma 4 E4B draft (Plain and Graph) and LFM3 HF/Omni Vector reach the 98% retention target.

#### Historical 25-filing check (git dee9b45, not comparable to the full run)

| Saved Gemma run, 13 Dec 2026 | Plain text | Vector search | Graph search |
|---|---:|---:|---:|
| Fully correct filings | 18/25 (72%) | 18/25 (72%) | 22/25 (88%) |
| Correct event | 24/25 | 22/25 | 24/25 |
| Amount matched the answer key | 19/21 | 18/21 | 19/21 |
| Execution time matched the answer key | 17/21 | 19/21 | 21/21 |
| Follow-up searches | 10 | 7 | 16 |

The answer key identifies 21 of the 25 filings as new orders. For those 21, a fully correct answer must match the event, amount and execution time, including when a value is absent. For the other four, only the event counts.

```mermaid
flowchart TD
    A{"Does the event match the gold label?"} -->|No| F["Row does not pass"]
    A -->|Yes| B{"Is the gold event a new order?"}
    B -->|No| P["Row passes"]
    B -->|Yes| C{"Do both INR amount and execution months match?"}
    C -->|Yes| P
    C -->|No| F
```

For example, a correct new-order label and amount still do not pass the row if the filing gives a completion duration and the prediction leaves it blank. Contract tenure is scored separately.

An earlier 25-filing check recorded **64%** fully correct for plain text and **88%** for graph. In the saved run, plain text scored **72%** (up 8 percentage points) and graph stayed at **88%**. Plain-text execution-time accuracy went from 76.2% to 81.0%. These are observations from small runs, not a controlled test of individual prompt changes. To measure the effect of any one change, rerun the same filings with the same model and settings, switching only that change on and off. The full benchmark has 150 filings, 149 eligible for scoring.

**Graph search got four more filings fully right than either alternative** in the saved 25-filing Gemma run. The clearest difference was delivery time. Graph and plain text tied on identifying the event and matching the amount, but graph matched all 21 execution periods in the answer key, compared with 17 for plain text. Graph also made more follow-up searches.

### Why a correct number could look wrong

One important numeric mismatch was a representation problem, not a difference in amount. `87.10` in the filing or gold key and `87.1` in model output are the same numeric value; likewise, `07.49` and `7.49` are equal. The earlier text-oriented number check treated some spellings as different and could reject evidence or leave INR conversion empty. The fix compares values with decimal arithmetic, treats whole amounts as integers, keeps fractional amounts numeric, and uses two decimal places only for display. This must not erase the original quote, currency, unit, or qualifier. A different issue remains when the model fails to fill an amount even though the filing evidence contains it; this was observed in REPL, DIFFNKG, and SAATVIKGL examples. Numeric normalization fixes the comparison bug, but field-specific extraction and regression tests are needed to prevent omissions.

We also found answer-quality issues beyond numbers: event direction can be reversed when a company buys from a supplier or awards work to a contractor. In the examples reviewed, GLOBAL was buying from a supplier and SEAMECLTD was awarding work to a contractor—neither should be labeled as the listed company receiving a new order. A prediction could also be marked `needs_review` because its supporting quote was attached to the wrong field. Some gold labels need source review too: TEXRAIL's maintenance term may have been confused with execution duration, and JASH's order-book value may not be the value of a newly awarded order. Check these cases against the original filing before changing the prompt or blaming the model.

## How we changed the prompts

### 1. Chain-of-thought prompting: make the decision easier to check

Chain-of-thought prompting breaks a difficult question into smaller decisions. In V5, we made those decisions visible as separate answers rather than asking for a longer explanation. An optional second pass asks the model to read the same evidence independently. The second prompt highlights three common mistakes: confusing the buyer with the supplier, losing a qualification on the amount, and treating a maintenance term as a delivery deadline.

**Example:** Compare “Nivara placed an order with Orion” with “Nivara received an order from Orion.” Both contain the word *order*. The revised prompt asks which company will do the work. In the first sentence Nivara is buying; only the second reports a win for Nivara. Recording the company’s role separately makes a reversed decision easier to spot. The short explanation in the report is not a transcript of the model’s private reasoning.

```mermaid
flowchart TD
    A{"Which direction does the order go?"}
    A -->|"Nivara placed an order with Orion"| B["Orion does the work; Nivara is buying"]
    A -->|"Nivara received an order from Orion"| C["Nivara does the work; Nivara received the order"]
    B --> D["Not an incoming order for Nivara"]
    C --> E["Check whether the award stage qualifies as a new order"]
```

### 2. Grounding: show where the answer came from

Grounding means tying a claim to evidence in the filing. The model must cite a short source excerpt under `event` for every label, including non-order disclosures. For example, an appointment notice should cite the filing’s appointment wording, not the model’s explanation that it is not an order. If no valid `event` citation is returned, the default profile marks the answer for review. The experimental profile can first recover a literal excerpt for a narrow set of explicit source patterns, such as a received work order or a consolidated order-book update, without changing the event label. Review status does not replace accuracy scoring.

**Example:** “Estimated contract value exceeding ₹240 crore” supports a **lower bound**, not an exact price. The revised prompt separates the number (`240`), currency (`INR`), scale (`crore`) and meaning (`more than`). A reviewer can now see whether the model dropped “exceeding.” Matching a quote proves the words are there; it does not prove the model understood them.

```mermaid
flowchart TD
    A["Source: Estimated contract value exceeding ₹240 crore"] --> B["Extract 240, INR, crore, and lower bound"]
    B --> C["Code converts the stated lower bound to ₹2.4 billion"]
    C --> D["Keep the source quote and qualifier; do not report an exact price"]
```

### 3. ReAct: plan a follow-up search when evidence is uncertain

The planner proposes **what to search for, not what to predict**. Its structured output contains search phrases and field names, not a model thinking trace. The follow-up stays within the same filing:

1. **Trigger.** After the first extraction (and optional independent second pass), the pipeline checks for conflicting answers, a missing event quote, invalid citations, or unresolved numeric evidence such as an unverified amount or a duration quote that could not be reconciled.
2. **Plan and search.** The model sees the candidate fields and short decision notes and suggests up to four literal phrases. The pipeline adds field-specific terms, deduplicates them, and uses at most 12 terms for one search. Vector and graph runs use their filing-scoped retrievers; plain text ranks the filing passages it already has.
3. **Recheck.** The pipeline merges the retrieved and original passages and, when there is evidence to review, asks the model once to resolve the disputed facts. It ranks the resulting answer alongside the earlier candidates using evidence checks; the last answer does not automatically win.

```mermaid
flowchart TD
    A["Extract fields and check citations"] --> B{"Conflict or evidence issue?"}
    B -->|No| G["Rank available candidates"]
    B -->|Yes| C["Plan search phrases for disputed fields"]
    C --> D["Search once within the same filing"]
    D --> E{"Merged evidence available?"}
    E -->|Yes| F["Recheck fields using original and retrieved passages"]
    F --> G
    E -->|No| G
    C -.->|Planning fails| G
    D -.->|Search fails| G
    F -.->|Recheck fails| G
    G --> H["Return the best candidate and record diagnostics"]
```

**Worked example (illustrative, not a measured result):**

| Step | What happens |
|---|---|
| Extract and check | With the optional second pass enabled, one candidate reports **60 execution months** from a five-year maintenance clause; the other leaves execution time blank. The conflict triggers a follow-up. |
| Plan | The planner flags `duration_value` and `contract_period` and proposes phrases such as “time period by which the order is to be executed” and “maintenance after completion.” It does not choose a duration. |
| Search | The filing-local search finds a table row: “Complete within 18 months and maintain for five years after completion.” |
| Recheck | With both clauses visible, the model can cite the row and return `execution_months = 18` and `contract_period = "5 years"`. The rechecked answer is ranked against the earlier candidates. If no completion period is stated, execution time should remain blank. |

**Trade-off:** The planner can find wording that fixed keywords miss, but a triggered follow-up can add two model calls (planning and adjudication), plus retrieval and a larger evidence prompt. Search can return irrelevant passages, and a recheck can still disagree with a correct first answer. In the saved Gemma run `d69befcab0554b558c4479af4acc143b`, planning alone took about **91 seconds of 39 minutes** across the three methods (about **4%** of processing time). Search counts and timings show cost, not how many rows planning fixed. To measure its contribution, compare model-generated planning against field-specific search terms with the same model, corpus, gold key, and retry budget; report corrected rows, regressions, and elapsed time. Skipping the planner for known fields is a proposed test, not current behavior.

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
2. Open the historical V3 notebook `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v3.ipynb` (on branch `v4-text-image`, not in `v5-local`) in Colab and run from the top. Dependency setup installs only missing packages. The project bootstrap clones this public repository into the Colab runtime, where its corpus and graph store remain available for the session; there is no token or ZIP upload.
3. By default the V3 notebook uses `gemma4-q4km` through Ollama. The current V5 notebooks use the tags listed in the V5 local benchmark section. Before evaluation it checks that the server responds, confirms the selected model is downloaded (pulling it if needed), and sends a short chat smoke test. Ollama is launched with a 32K context, Flash Attention, and Ollama's default F16 KV cache. Set `MODEL_PRESET=qwen35-q4km` to switch to Qwen 3.5 9B Q4_K_M. For the custom Gemma 4 GGUF, classification uses basic JSON mode plus Python-side validation rather than Ollama's full JSON-schema grammar, and caps the request context at 32K. Ollama keeps model files in its own cache; the first pull downloads several gigabytes. Requests allow up to 600 seconds by default; override with `OLLAMA_REQUEST_TIMEOUT_SECONDS` if needed.
4. Each full Colab run clones GitHub `main` into a fresh directory under `/content`, prints the commit ID, and imports the pipeline from that clone. Previous directories and their databases are left untouched; clones use additional disk space until the runtime is reset. Ollama's model cache is separate and is reused. To switch to a new checkout, run from the top rather than rerunning just an evaluation cell.

The Qwen 3.5 preset disables thinking for both preflight and filing classification so the model can return a visible answer. Preflight allows up to 128 generated tokens; classification uses a separate output budget for structured JSON. Empty or malformed classification responses report the model, stop reason, and token counts when available.

The Vector DB path uses `sentence-transformers/all-MiniLM-L6-v2` by default. To override it, set `TRANSFORMERS_EMBEDDING_MODEL_ID` to a full Hugging Face Sentence Transformers model ID before running model setup. Changing the embedding model selects a separate Chroma collection.

All three paths label the reported order value as `exact` (stated without qualification), `approximate`, `lower_bound`, `upper_bound`, `range`, or `other`. “Estimated” is explicitly classified as `approximate`. This label describes the filing's wording, not independent verification of the amount. A range has no single numeric amount; an undisclosed amount has no qualifier. Numeric order amounts keep their parsed value for conversion and scoring; prediction traces and HTML reports display the amount to two decimal places (for example, `87.1` as `87.10`) without changing the verbatim source quote. The current gold key scores INR-normalized value with a 0.5% relative tolerance, but does not label source currency or qualifier, so it cannot independently measure whether qualifiers such as `approximate` or `lower_bound` were extracted correctly.

## V5 solution design and workflow

### Solution architecture: what each component does

```mermaid
flowchart LR
    PDF["Filing PDFs and manifest"] --> Pages["Page text with OCR fallback"]
    Pages --> Plain["Plain Text evidence: pages in order"]
    Pages --> Parse["Structured parsing: sections, paragraphs, table rows"]
    Parse --> Kuzu["Kùzu: filing structure and source passages"]
    Kuzu --> Graph["Graph DB evidence: keyword-ranked passages"]
    Kuzu --> Embed["Sentence Transformers: embed source passages"]
    Embed --> Chroma["Chroma: search passage embeddings"]
    Chroma --> Vector["Vector DB evidence: similarity-ranked passages"]
    Plain --> Extract["Shared Ollama extraction and evidence checks"]
    Graph --> Extract
    Vector --> Extract
    Extract --> Score["Score each method separately"]
    Gold["Independent gold key"] --> Score
    Score --> Reports["JSON diagnostics and HTML comparison"]
```

1. **Input and parsing.** Validate the manifest and PDF hashes. Extract page text, using OCR when needed. The structured path also identifies sections, paragraphs, and table rows and keeps page provenance so results can be traced to the filing.
2. **Evidence selection.** Plain Text supplies page text in order. Graph DB ranks candidate passages from the current filing in Kùzu. Vector DB embeds those same graph passages and uses Chroma to retrieve similar passages within that filing. Chroma is not a separate source of filing facts.
3. **Extraction and validation.** Each method calls the same Ollama model independently. The model returns structured fields and source quotes. The pipeline checks citations, applies numeric checks and conversions, and can run the bounded [ReAct follow-up](#3-react-plan-a-follow-up-search-when-evidence-is-uncertain) when evidence is disputed or unresolved.
4. **Scoring and reporting.** Compare predictions with the independent gold key, which is not given to the model. New-order rows need the correct event, INR amount, and execution months; for other events, only the event is required. The final report preserves per-filing predictions, citations, scores, and timing so each difference can be investigated.

### Run workflow: what happens in order

```mermaid
flowchart TD
    A["Validate manifest and prepare evidence stores"] --> B["For each method and filing, select evidence"]
    B --> C["Extract fields and check citations and numbers"]
    C --> D{"Follow-up needed?"}
    D -->|Yes| E["Plan, search within the filing, and recheck if possible"]
    D -->|No| F["Save the selected prediction and diagnostics"]
    E --> F
    F --> G["Score each completed method against the same gold key"]
    G --> H["Compare accuracy and cost; export JSON and HTML"]
```

### Evidence methods: what differs and what to compare

| Method | What the model sees before any follow-up | Strength | Trade-off |
|---|---|---|---|
| **Plain Text** | Page text in order, subject to the shared evidence budget | No search ranking can filter out a passage before prompt budgeting | Longer filings can consume more context; flattening a table can obscure which label belongs to which value |
| **Vector DB** | Passages ranked by similarity to the query | Can find relevant wording even when it does not match the query literally | Requires an embedding index; a similar-looking passage can outrank the row with the exact answer |
| **Graph DB** | Keyword-ranked paragraphs and table rows from the filing's graph | Preserves source structure and can find explicit labels such as “time period by which the order is to be executed” | Requires graph ingestion; unusual wording can rank poorly if it does not match the search terms |

**Example:** A filing mentions a **five-year maintenance term** in its opening paragraph and an **18-month completion deadline** in a table. Plain Text has no initial search step, but the table relationship may be less clear in page text. Vector DB can find a paraphrase of the deadline, but might rank the maintenance paragraph higher. Graph DB can surface the labeled table row if the search terms match. In all three cases, the correct extraction is **18 execution months** and **five years of contract tenure**. These are possible behaviors, not claims that one method always wins.

For a fair comparison, hold the model, prompt, gold key, and run settings fixed. Compare combined row accuracy, field errors, and order retention first; then compare tokens, elapsed time, and memory. If methods disagree, check whether the decisive passage reached each model call before attributing the error to retrieval.

### Which method is best suited to this use case?

**For this use case, Plain Text or Graph DB is the better choice, and Vector DB was the lowest of the three methods in four of the five completed configurations at git 093ea01.** The task is to identify incoming orders and extract their value and completion time from stock-exchange filings. Graph DB stayed within 4.0 points of Plain Text in every configuration. The working configuration is Gemma 4 E4B draft with Graph DB (69.1% fully correct, 100.0% real-order retention). This is a working recommendation, not a production sign-off.

- **Gemma 4 E4B draft with Graph DB** is the working configuration: 69.1% fully correct, 100.0% retention, 20.6 minutes, and no invalid structured responses. Plain Text with the same model had 65.1% and 100.0%, so the 4.0-point gap is within noise.
- **Qwen 3.5 9B Q8 draft** is the most accurate configuration (79.9% with Plain Text, 97.0% retention), but its runs took 129.5 to 140.7 minutes, about 6 to 7 times the Gemma draft runs.
- **Vector DB** was lower than Plain Text in four of five configurations (by 2.1 to 6.1 points). It was the best method only for LFM3 1.7B via HF (50.3% against 47.0%, with 98.5% retention).

**Production recommendation:** None of the configurations met the 95% fully-correct target in this run. Keep Gemma 4 E4B draft with Graph DB as the working configuration for the next controlled comparison. Before deploying, confirm it on the same gold key and add the Qwen 3.5 9B run without draft.

## V5 local benchmark

### Solution design: PDF-to-output responsibilities (code, prompt, model)

This is an end-to-end pipeline: **code prepares and selects evidence, prompt instructions define the task and output contract, the model interprets source wording, and code validates, normalizes, scores, and reports the result.** The three benchmark paths share the same source PDFs, parser, classifier, and evaluation key. They differ only in how evidence is assembled: Plain Text passes page text directly, Vector DB retrieves semantically similar passages, and Graph DB retrieves keyword-ranked paragraphs and table rows.

```mermaid
flowchart TD
    A[CODE: manifest and exchange filing PDFs] --> B[CODE: validate filing identity and metadata]
    B --> C[CODE: pdfplumber extracts native text/tables; pypdfium2 renders pages]
    C --> D{CODE: enough native text on page?}
    D -- No --> E[CODE: docTR OCR scanned page]
    D -- Yes --> F[CODE: retain native page text]
    E --> G[CODE: normalize text and attach page provenance]
    F --> G
    G --> H[CODE: shared parsed filing content]

    H --> P[CODE: Plain Text passes page text]
    H --> V[CODE: create section, paragraph and table-row passages]
    V --> V1[EMBEDDING MODEL + CODE: embed passages and build Chroma index]
    V1 --> V2[CODE: semantic top-passage retrieval within filing]
    H --> K[CODE: store filing nodes and relationships in Kuzu]
    K --> K1[CODE: lexical keyword ranking within filing]

    P --> A1
    V2 --> A1
    K1 --> A1
    A1[PROMPT-BUILDING CODE: rules + JSON schema + evidence + regex hints] --> A2[INFERENCE MODEL: initial structured extraction]
    A2 --> A3{CODE: second independent pass enabled?}
    A3 -- Yes --> A4[PROMPT + INFERENCE MODEL: independently extract from source]
    A3 -- No --> A5[CODE: assess candidates and evidence]
    A4 --> A5
    A5 --> L{CODE: conflict, missing hinted value, ambiguity or failed grounding?}
    L -- Yes --> M[REACT PLANNER PROMPT + MODEL: propose bounded search terms and fields]
    M --> M1[RETRIEVAL CODE: search same filing for additional passages]
    M1 --> N[ADJUDICATION PROMPT: candidates + hints + merged source evidence]
    N --> N1[INFERENCE MODEL: re-check disputed fields and cite source]
    N1 --> J[VALIDATION CODE: schema, exact quotes and numeric grounding]
    L -- No --> J
    J --> Q[POST-PROCESSING CODE: currency/scale conversion and duration normalization]
    Q --> R[EVALUATION CODE: score against independent gold key]
    R --> S[REPORTING CODE: predictions, citations, diagnostics and metrics]
    S --> T[REPORTING CODE: timestamped JSON and standalone HTML]
    T --> U[REPORTING CODE: cumulative model-aware run history]
```

| Stage | What is performed | Responsible component |
|---|---|---|
| PDF parsing | Extract native text/tables; render pages and OCR low-text pages; preserve page provenance. | Python parsing code: [`pdf_parsing_v4.py`](./graphdb_pipeline/pdf_parsing_v4.py), using pdfplumber, pypdfium2, and docTR. |
| Evidence assembly | Pass page text, embed and retrieve vector passages, or keyword-rank graph passages. | Python retrieval code: [`baselines.py`](./graphdb_pipeline/baselines.py), [`vector_store.py`](./graphdb_pipeline/vector_store.py), and [`graph_store.py`](./graphdb_pipeline/graph_store.py); the embedding model only creates vectors. |
| Instructions and hints | Add business rules, examples, JSON schema, evidence, and regex-located numeric snippets to each model request. | Prompt-building code and prompt text in [`classification.py`](./graphdb_pipeline/classification.py). Regex is deterministic candidate-finding code; it does not decide which candidate is correct. |
| Extraction and interpretation | Determine event/role/stage and choose source-supported amount, currency, scale, qualifier, and delivery duration; return structured fields and quotes. | Configured inference model, constrained by the prompt and JSON schema. |
| Follow-up | Decide whether another pass/search is needed; propose search phrases; retrieve within the filing; adjudicate with the source passages. | Trigger and bounded retrieval are Python code; planner and adjudicator are model calls with separate prompts. |
| Validation and normalization | Parse/validate output, verify quotes and numeric evidence, preserve source values, convert with dated FX where possible, and normalize durations. | Deterministic Python code in [`classification.py`](./graphdb_pipeline/classification.py). |
| Scoring and reports | Compare predictions with reviewed gold labels; aggregate metrics; save run JSON, HTML, and cross-run history. | [`evaluation.py`](./graphdb_pipeline/evaluation.py), [`reporting.py`](./graphdb_pipeline/reporting.py), and [`build_run_history.py`](./scripts/build_run_history.py). |

#### Processing stages

1. **Identify and parse filings.** The manifest supplies each filing's identity and source PDF. Native PDF text and tables are extracted page by page; scanned pages with insufficient native text are OCRed. Page number and source-node provenance are retained so later citations can be checked against the right filing.
2. **Prepare the three evidence paths.** Plain Text sends page-level text directly to classification. Vector DB indexes paragraph and table-row text as local embeddings and retrieves relevant passages within the current filing. Graph DB stores filing/section/paragraph/table-row nodes and their relationships, then keyword-ranks passages within that filing. These are retrieval alternatives, not three different extraction models.
3. **Extract with the shared classifier.** The configured model identifies event direction and award milestone, and returns amount, currency, denomination/scale, qualifier, delivery/execution duration, and field-specific verbatim citations. Regex-detected monetary and time passages are supplied as bounded hints, not accepted as answers by themselves.
4. **Verify and recover selectively.** The pipeline checks that quotes occur in the cited source and validates the numeric fields. A new-order filing with missing or competing amount/duration candidates, or an ungrounded numeric value, can trigger one bounded ReAct search and adjudication pass. This follow-up retrieves additional filing-local evidence and asks the model to resolve the specific fields; it does not invent a total or treat warranty/contract tenure as delivery time.
5. **Normalize, score, and preserve the run.** Explicit amount, currency, and scale remain separate source fields; currency/scale conversion to INR uses the existing dated FX table when possible. Durations are normalized to months for the legacy score while the source value/unit remain available. Predictions are scored against the independent gold key, with extraction diagnostics, citations, and telemetry saved in the run JSON and HTML. The separate run-history page compares saved runs by inference model and retrieval method.

#### Prompt, hints, ReAct, and reasoning strategy

- **Task prompt and output contract:** Each extraction call combines system instructions with a strict JSON schema and the filing-local evidence passages. The system prompt defines event direction, milestone/stage, amount/currency/scale/qualifier, delivery duration versus tenure, and citation rules. It also supplies positive and negative examples. The output must be structured fields plus short verbatim citations; `decision_note` is limited to one concise factual sentence.
- **Numeric hints:** Before each model call, deterministic regexes collect up to eight short money-related snippets and up to eight snippets containing day/week/month/year periods. They are placed in the user prompt alongside—not instead of—the full retrieved evidence. Hints direct attention to likely candidates; the model must still select the relevant order value or delivery period from context, and citations must quote the original evidence. A currency marker and denomination/scale are separate fields.
- **Independent pass (optional):** With `V5_ENSEMBLE_EXTRACTION_PASSES=2`, a second call extracts independently from the filing rather than simply copying the first answer. The default is one extraction pass. The pipeline compares candidate fields and evidence quality; it does not assume that a second answer is automatically correct.
- **ReAct recovery:** When fields conflict, numeric values are missing despite relevant hints, multiple candidates need resolution, or evidence checks fail, a planner call receives the candidate outputs and hints and returns a bounded set of search terms and fields to resolve. The selected retrieval method searches only within that filing. If passages are found, an adjudication call receives the candidates, disputed fields, hints, and retrieved passages and is asked to re-check them against exact source wording. The result then passes through the same validators. This is a targeted observe → search → verify loop, not unrestricted browsing or an instruction to invent arithmetic.
- **CoT is not exposed or requested:** The prompts explicitly prohibit returning chain-of-thought. The model may perform internal reasoning, but it is not part of the interface, cannot be audited from the logs, and is not used as evidence. We rely instead on explicit decision rules, examples, structured fields, concise factual notes, exact citations, independent extraction when enabled, and source-grounded adjudication.

#### Prompt and recovery workflow

```mermaid
flowchart TD
    A[Retrieved filing passages with page/node provenance] --> B[Build regex hints: up to 8 amount and 8 time snippets]
    B --> C[Compose prompt]
    C --> C1[System: task rules, examples, JSON schema, citation requirements]
    C --> C2[User: filing identity, evidence passages, hints as clues]
    C1 --> D[Initial model extraction]
    C2 --> D
    D --> E[Structured fields + concise decision note + verbatim citations]
    E --> F{Independent pass configured?}
    F -- Yes --> G[Second model extraction from source, independently]
    F -- No --> H[Compare/assess candidates]
    G --> H
    H --> I[Validate schema, source quotes, amounts and durations]
    I --> J{Conflict, missing hinted value, multiple candidates, or failed grounding?}
    J -- No --> K[Select best-supported candidate]
    J -- Yes --> L[Planner prompt receives candidates + hints + disputed fields]
    L --> M[Planner returns search phrases and fields, not an answer]
    M --> N[Run one bounded search within the same filing]
    N --> O[Adjudication prompt receives candidates + hints + merged source evidence]
    O --> P[Model re-checks disputed fields and cites exact source text]
    P --> I
    K --> Q[Convert/normalize supported values and return result]
    R[CoT: explicitly not requested or stored] -. prompt constraint .-> C
    R -. output constraint .-> E
```

In short, **hints help decide where to look; they do not supply a value.** The model extracts and cites a candidate, deterministic code verifies it, and ReAct is used only when the candidates or evidence leave a material numeric field unresolved. CoT is not an output stage: the auditable trail is the source passage, structured value, validation result, and any bounded follow-up search.

#### What drives accuracy beyond model choice?

The reported score is an **end-to-end pipeline result**, not a model-only score. A stronger model cannot extract a fact that was missing from, corrupted in, or truncated out of the evidence it received; conversely, better evidence selection and deterministic validation can improve results without changing the model.

- **PDF text and OCR quality:** Native text extraction can scramble reading order or table columns. Scanned pages are OCRed only when native text is short; OCR can misread digits, punctuation, currency marks, or unit words. An amount such as `1,64,99,97,420/-` can therefore be distorted before prompting.
- **Evidence coverage and ranking:** Plain Text starts from page-level text, while Vector and Graph retrieve at most 24 passages within an 18,000-character budget. Relevant evidence may be omitted or ranked below unrelated passages. The shared classifier also applies its own evidence-character limit (18,000 by default, up to 32 passages), so the supplied context—not the full PDF—is the model's actual view.
- **Hint quality and ambiguity:** Regex hints are generated from the evidence that survived those limits. They can draw attention to candidate amounts and periods, but several amounts may refer to a base contract, optional work, aggregate, tax, capacity, or unit price. Several time periods may refer to delivery, service, maintenance, or warranty. Correct selection depends on the surrounding wording and the benchmark's definition of the target field.
- **Prompt and inference configuration:** Direction-of-work rules, examples, JSON constraints, context size, generation limits, optional independent extraction, and the ReAct/adjudication budget all affect the answer. A truncated or invalid structured response can become a missing prediction even when the evidence was present.
- **Validation and normalization:** Quote matching proves that wording occurs in a cited passage, not that the model assigned it to the correct field. Numeric parsing, scale/currency interpretation, dated FX conversion, duration-unit conversion, and the policy for competing candidates can each change the scored value after generation.
- **Gold labels and metric definition:** Incorrect, ambiguous, or outdated gold labels cap apparent accuracy. The legacy combined-row metric also requires event plus INR value and execution months for new orders; a row can fail because one required field is wrong even when event detection is correct. INR accuracy does not independently score preservation of source currency, scale, or qualifier.

For diagnosis, compare the same filings and gold-key version, then inspect stages in order: PDF/OCR text → retrieved passages and hint snippets → raw model fields and citations → post-processed values → field-level and row-level scores. Keep the model, prompt, context/generation limits, extraction-pass count, and gold key fixed when testing a retrieval change. To test a model change, hold retrieval and the remaining settings fixed. Report retrieval coverage/relevance, quote validity, event/amount/month accuracy, row accuracy, and technical-error counts separately; do not attribute an end-to-end score movement to the model alone.

Six V5 local notebooks use the same shared extraction, evaluation, and reporting code. All six use Ollama, and each supports an `OLLAMA_MODEL` override.

| Notebook | Default Ollama tag | Full run at 093ea01 |
|---|---|---|
| [Gemma 4 E4B draft](./Text_vs_VectorDB_vs_GraphDB_Pipeline_Gemma4-E4B_v5.ipynb) | `gemma-4-E4B-it-draft:Q4_K_M` | Yes |
| [Gemma 4 E4B fine-tuned](./Text_vs_VectorDB_vs_GraphDB_Pipeline_Gemma4-E4B-FineTuned_v5.ipynb) | `hf.co/maxh8086/gemma-stock-market-expert:IQ4_XS` | Yes |
| [Qwen 3.5 9B without draft](./Text_vs_VectorDB_vs_GraphDB_Pipeline_Qwen3.5-9B_v5.ipynb) | `hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M` | No (outputs stop before the final report cell) |
| [Qwen 3.5 9B with draft](./Text_vs_VectorDB_vs_GraphDB_Pipeline_Qwen35-9b-Draft%28Speculative%20Decoding%29_v5.ipynb) | `qwen35-9b-q8-draft-f27n50:latest` | Yes |
| [LFM3 1.7B via HF](./Text_vs_VectorDB_vs_GraphDB_Pipeline_LFM3_1.7b_v5.ipynb) | `lfm3-hf` | Yes |
| [LFM3-Omni-2B Q4_K_M](./Text_vs_VectorDB_vs_GraphDB_Pipeline_LFM3-Omni2B_v5.ipynb) | `hf.co/LiquidAI/LFM3-Omni-2B-GGUF:Q4_K_M` | Yes |

The installed Qwen draft tag `qwen35-9b-q8-draft-f27n50:latest` already includes a `DRAFT` directive in its Modelfile (`ollama show --modelfile qwen35-9b-q8-draft-f27n50:latest`), so no separate Modelfile creation is needed for this installation. Open the selected notebook from this checkout in VS Code, use the `GraphDB venv` Python kernel, and ensure Ollama is running. All six use CPU OCR and embeddings, one model request at a time, and a shared 32,768-token context by default (`V5_NUM_CTX` overrides it). Both `SAMPLE_SIZE` and `MAX_FILINGS_TO_RUN` default to `None` in each notebook, which selects the full loaded corpus. For a safe initial smoke test, set both run limits to a small value such as `2`; restore both to `None` for the full run. Each filing defaults to one extraction pass; set `V5_ENSEMBLE_EXTRACTION_PASSES=2` before starting the kernel to add a second independent verification pass. Evidence sent to each model call is capped at 18,000 characters by default and spread across up to 32 passages; set `V5_MAX_EVIDENCE_CHARS_PER_CALL` before starting the kernel to adjust the budget or `0` to disable it. Ollama generation is capped at 2,400 tokens by default (`V5_MAX_GENERATION_TOKENS` overrides it); concise decision notes and a small citation limit help avoid truncated JSON. Conflicts or invalid evidence can still trigger one bounded ReAct search and adjudication pass, so the default is at most three model calls per filing instead of four. The character budget is an approximation of tokens; increasing generation tokens addresses output truncation, not an oversized input prompt. Per-filing and aggregate results report response time, prompt/generation tokens and throughput, model-call counts, evidence volume/citations, retrieval timings, and quality metrics. Per-method Python/inference-server RAM and CPU, plus system GPU utilization/memory, are sampled when supported; unavailable metrics are reported explicitly. Run the final notebook cell to save predictions, citations, evaluation, telemetry, run configuration, and preprocessing/index timings to a timestamped JSON file under `data/v5_local/results/` and an independent HTML comparison under `data/v5_local/reports/`. The HTML filename identifies the Text/Vector/Graph comparison, notebook version, UTC timestamp, and run ID; it is written as a file, not embedded into notebook output. Data generated by the run stays in `data/v5_local/`, separate from V4. To build a cumulative, model-aware history from all saved JSON reports, run `python scripts/build_run_history.py`; this regenerates `data/v5_local/reports/Run_History_Comparison.html` with the latest run per model, sequential same-model metric deltas, and per-run/per-retrieval-method summaries. It is safe to rerun: the page is rebuilt from run IDs rather than appending duplicate rows. The inference model and embedding model are both shown so retrieval changes are visible when interpreting cross-run deltas. Each saved prediction also retains its bounded regex amount/duration hints, raw model numeric fields, post-processed values, and the same diagnostics for extraction, independent-verification, and adjudication attempts. Missing order amounts or execution durations with relevant hints, and multiple competing numeric hints, trigger the existing single bounded ReAct search and adjudication pass; unrelated periods such as warranty or tenure still require source-context verification.

Check ingestion errors and `context_overflow` before comparing scores. `V5_NUM_CTX` overrides the context for all methods; raising it increases memory use.

## Evaluation metrics and how to interpret them

The run JSON and HTML reports expose the following quality metrics. They are calculated for each evidence method using the same filings and scoring key. Retrieval-ranking metrics are logged as `null` and shown as **Not measured** until relevant-passage labels and a shared `k` are supplied; model-generated citations are not used as retrieval ground truth.

| Metric | How it is retrieved/calculated | Example |
|---|---|---|
| **Retrieval Recall@k** | For each filing, compare the top `k` retrieved passages with a human-reviewed set of relevant passage/node IDs. Divide relevant hits in the top `k` by all relevant labels, then aggregate. | Gold `{A, C}`, top 3 `[A, B, C]`: Recall@3 = 2/2 = **100%**. **Not measured yet:** no reviewed passage labels or common `k`. |
| **Retrieval Precision@k** | Relevant hits in the top `k` divided by `k`; an unfilled result slot counts as non-relevant. Use the same gold labels and `k` as Recall@k. | Gold `{A, C}`, top 3 `[A, B, C]`: Precision@3 = 2/3 = **66.7%**. **Not measured yet** for the same reason. |
| **Retrieval MRR / rank** | For each filing, use the rank of the first relevant passage: reciprocal rank = `1 / rank`. MRR is the mean across filings; a filing with no relevant result contributes zero. | If the first relevant passage is rank 2, its reciprocal rank is **0.5**. **Not measured yet:** candidates are ranked, but there are no gold relevance judgments to score the ranks against. |
| **Generation answer correctness** | `answer_correctness_pct` is the task's fully-correct row score: legacy event + required INR amount + execution duration, or the source-amount use-case row score when those gold labels are present. | For an incoming order, a correct event, amount within tolerance, and duration within tolerance make the row correct; one incorrect required field makes it incorrect. |
| **Groundedness** | `groundedness_proxy_pct` is the percentage of citations whose exact quote matches text in the cited source. This checks source grounding at the string level, not semantic entailment. | A quote `"Rs. 300 crore"` found in its cited passage passes even if it refers to a generic category rather than this project's value. |
| **Citation correctness** | `citation_correctness_pct` applies the same deterministic quote/source check. Cited-field coverage and uncited-claim counts are also reported; the percentage does not verify that a quote supports its assigned field. | The same quote can pass source matching but be attached to the wrong field; semantic field support is not evaluated. |

### Confusion matrices in both HTML reports

The internal notebook dashboard and saved external HTML report show two count matrices per retrieval method. **Rows are gold labels; columns are model predictions.** The event matrix uses `new_order`, `results_or_order_book`, and `other`; model/extraction failures are shown as `unclassified`. The execution-duration matrix is restricted to gold `new_order` rows and compares **duration present vs absent**, with technical failures again marked `unclassified`.

The report now includes **three separate identification and presence matrices** instead of a single event confusion matrix:
1. **Order identification matrix:** Compares gold `new_order` vs non-order (`results_or_order_book` or `other`) predictions.
2. **Order-value presence matrix:** Restricted to gold new-order rows, showing whether a monetary amount was extracted (`present` vs `absent`).
3. **Execution-duration presence matrix:** Restricted to gold new-order rows, showing whether an execution duration was extracted (`present` vs `absent`).

For example, a 3IINFOLTD-style case with no gold execution duration where the model extracts 36 months from service tenure increments **gold absent → predicted present** in the duration matrix. An OSWALPUMPS-style 12-vs-2 mismatch appears as **present → present** here, with the numeric difference caught by the separate execution-month accuracy percentage.

The current event precision/recall/F1 metrics measure **answer classification**, not retrieval. See [evaluation scoring](./graphdb_pipeline/evaluation.py), the [notebook comparison renderer](./graphdb_pipeline/rendering.py), and the [saved HTML report](./graphdb_pipeline/reporting.py) for the corresponding outputs and caveats.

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

The V4 notebooks are on branch `v4-text-image` and are not in `v5-local`. Two separate V4 notebooks are provided: `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_gemma.ipynb` (Gemma draft preset) and `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_qwen.ipynb` (Qwen 3.5 preset). Both use pypdfium2 to render and retain page images, pdfplumber for native text and tables, and docTR OCR for pages with little native text. OCR output is retained as evidence even when noisy. Page images are linked to filings in Kùzu; the model receives OCR/native text rather than image pixels. OCR runs on CPU in batches of up to two pages, and PDF page resources are released as each page finishes. V4 uses a 256 MiB Kùzu buffer pool and keeps graph data in Kùzu rather than duplicating it in Python. Filing classification uses `BATCH_SIZE = 5`.

The V4 notebooks default to the full corpus (`SAMPLE_SIZE = None` and `MAX_FILINGS_TO_RUN = None`). For a two-filing smoke test, set `SAMPLE_SIZE = 2` before corpus setup. They retain evidence-backed contract amounts independently of event classification. The Gemma and Qwen variants retry transient Ollama model-list failures up to three attempts.

`Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v4_lfm3_omni.ipynb` adds a third model comparison using LiquidAI LFM3-Omni-2B Q4_K_M and a separately started llama.cpp server (b11960 or newer). Follow its setup cell for the server command. It uses the same native/OCR text as the other variants, not image inputs, and checks structured chat before corpus processing.

For Kaggle, the `v4-text-image` branch must be available on the public GitHub repository because the notebooks clone that branch at runtime. Select a GPU accelerator and Internet, then choose **Save Version → Save & Run All**. The Gemma notebook configures the Gemma draft model; the Qwen notebook defaults to Qwen 3.5. The first run installs any missing PDF/OCR dependencies and downloads model assets. No private Hugging Face pipeline token is required.

If a full Gemma run restarts the kernel, pull the latest Gemma notebook from `v4-text-image` before retrying. Older Kaggle copies that embed the pipeline do not pick up the fixes by rerunning setup. The ingestion cell logs the filename before processing it and reuses completed filings when rerun against the same database. If it restarts again, check the run log for the last cell and filename printed.


All three paths extract an explicitly stated order or contract amount independently of the event label and event citation. This includes earlier awards and buyer-side contracts, not aggregate order-book or unrelated figures. The trace separates the numeric amount from its qualifier (`exact`, `approximate`, `lower_bound`, `upper_bound`, `range`, or `other`); a qualified single figure stays numeric without being treated as exact. INR conversion requires the number to be present in the evidence. A range without a single stated figure and an undisclosed amount stay blank.

## Run on Kaggle

Open or import the v3 notebook into a private Kaggle notebook. Enable a GPU accelerator and Internet in the notebook settings, then select **Save Version → Save & Run All**. The setup clones the public project (including the corpus) into temporary storage and starts Ollama. Review the run logs on Kaggle if the version fails.

The Gemma and Qwen draft notebooks retry transient Ollama `/api/tags` failures up to three attempts total. If setup still fails in an interactive session, check the Ollama log in the error output, then rerun only the setup cell rather than restarting the session. A per-filing `extraction_error` is different: the filing is recorded without an inference call, and the other filings continue.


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

**Historical note:** run `d69befcab0554b558c4479af4acc143b` was recorded at git revision `e68036d`. It is not one of the 093ea01 runs and is not part of the comparison in [Which combinations met the quality targets?](#which-combinations-met-the-quality-targets).

| Method | Correct / 149 | Duration only | Value only | Both details | Event only |
|---|---:|---:|---:|---:|---:|
| Plain text | 92 (61.7%) | 25 | 18 | 7 | 7 |
| Vector DB | 97 (65.1%) | 17 | 17 | 6 | 12 |
| Graph DB | 96 (64.4%) | 22 | 19 | 4 | 8 |

- **L&T (106870219):** All methods treated `300 MW` as ₹300. No exact price was stated; the generic order-category table is not a project quote. This was not specific to vector retrieval.
- **JKIL (106576875):** The amount citation contained ₹23.60 billion, but the structured value was ₹2.36 billion. A valid, unambiguous monetary quote can now repair such mismatches.
- **JYOTISTRUC (106871209):** A valid quote stated 18 months from the letter of intent while the duration field was empty. Unambiguous completion quotes can now supply the duration.
- **3IINFOLTD (106660102):** All methods treated three years of ongoing services as completion time. The corrected gold duration is blank. Wrong-but-populated durations without a decisive citation still need separate review.

#### Expected impact of the recent fixes

The [changelog](CHANGELOG.md) records targeted fixes for failure modes visible in numeric extraction and ingestion. Their expected impact is specific rather than a blanket accuracy increase:

| Enhancement | How it can improve results |
|---|---|
| Comma-decimal/OCR amount parsing and amount verification across normalized line breaks | Preserves values such as `386,87` and allows a currency marker split from its amount by PDF line wrapping to verify correctly, reducing numeric false negatives. |
| Unsupported-scale guard for expanded rupee amounts | Prevents a full rupee figure from being multiplied again as lakh/crore, avoiding a large erroneous INR value. |
| Role-first schema and role/event consistency check | Reduces direction errors by preventing buyer-side `awards_work` or unrelated `neither` rows from remaining `new_order`; this may correctly reduce false-positive order counts. |
| Numeric resolution and ReAct short-circuit | Avoids treating already-verified values as unresolved just because multiple hints exist, and avoids an adjudication call when retrieval added no evidence and the candidate is otherwise valid. This primarily reduces redundant calls and protects grounded values; it is not itself proof of higher accuracy. |
| PDFium rendering and docTR fallback after native PDF parse errors | Can restore usable page evidence for truncated or malformed PDFs, improving downstream retrieval and extraction when OCR recovers the relevant text. |

The supplied execution output is only a progress snapshot: filing **16/150**, CESC (`106870566`), marked `needs_review`. It contains no completed aggregate metrics or before/after comparison, so it does not establish a measured score improvement. The full-run scores above remain the historical baseline; attribute any improvement to these fixes only after a comparable rerun on the same corpus, model/settings, and gold key, with all 150 filings processed and 149 eligible rows scored.

**Status: Partial full results at git 093ea01.** Five of the six notebook configurations have completed full runs with Plain Text, Vector DB, and Graph DB. Qwen 3.5 9B without draft has no completed run. A dash means not yet reported, not zero. Keep partial runs in the executive summary. Fill in a row only after accounting for all 150 filings and scoring the 149 eligible cases against the same answer key.

### Sections to update after all full runs

Once all six model configurations have completed Plain Text, Vector DB, and Graph DB (18 comparisons), review the saved JSON and HTML reports. Confirm that each run accounts for all 150 filings and scores the 149 eligible cases against the same gold key. Check for differences in model settings, code version, and hardware before comparing runs.

- [x] **Run record and [quality targets](#which-combinations-met-the-quality-targets):** Record report IDs, model settings, code and gold-key versions, and exceptions. Fill the results table and mark which combinations met both quality targets.
- [ ] **[Executive summary](#executive-summary):** Lead with the full-run findings. Keep small-sample results clearly labeled as historical rather than mixing them with full-run scores.
- [ ] **[Gemma extraction audit](#gemma-extraction-audit) and [observations](#what-explained-the-differences):** Compare the extraction fix with the pre-change baseline on the same gold key. Record corrected and regressed rows, accuracy and runtime changes, and unresolved cases. Attribute a change to the fix only when other relevant settings were held constant.
- [x] **[Method choice](#which-method-is-best-suited-to-this-use-case) and [final recommendation](#final-recommendation):** Revisit the provisional Vector DB recommendation using all full runs. Explain the accuracy, retention, and runtime trade-offs, and state explicitly if no combination is ready for production.
- [ ] **Status:** Replace the pending status only after the reports, tables, and recommendations have been reviewed.

**Run record (git 093ea01):** Dates and report IDs: runs dated 2026-12-14 to 2026-12-15 UTC. Qwen 3.5 9B Q8 draft `47b841cb5e1e47c6919f94b59d80c47c`; Gemma 4 E4B draft `9358277f55c24728aa1be10a3dbcc9ea`; Gemma 4 E4B fine-tuned `186863a7fa134d5db6e67b46cc681baf`; LFM3 1.7B via HF `1629b84e929443b3a5967e941f91067b`; LFM3-Omni 2B `371e33b4be244230b9a3092074feea00`. · Hardware: Windows 10 (10.0.26300), AMD64 CPU with 16 logical processors, RTX 4060 Laptop GPU; Python 3.11.9; Ollama 0.40.22. · Model tags and drafting settings: `qwen35-9b-q8-draft-f27n50:latest`, `gemma-4-E4B-it-draft:Q4_K_M`, `hf.co/maxh8086/gemma-stock-market-expert:IQ4_XS`, `lfm3-hf`, `hf.co/LiquidAI/LFM3-Omni-2B-GGUF:Q4_K_M`; draft settings beyond the tag are not recorded. · Prompt/code version: git 093ea01; prompt version not recorded. · Context limit: 32,768 tokens; temperature 0; 1,200 generated tokens per call; batch size 1; embedding model `sentence-transformers/all-MiniLM-L6-v2`. · Corpus and answer-key versions: 149 scored rows per method; gold-key version not recorded (the run records `gold_key_available: true` only). · Exceptions or failed filings: one extraction error per method; model errors in fine-tuned Gemma (5, 6, 7 for Plain Text, Vector DB, Graph DB) and LFM3-Omni (2, 3, 3); invalid structured responses in fine-tuned Gemma (41, 52, 53) and LFM3-Omni (8, 6, 6).

### Which combinations met the quality targets?

The targets are **at least 95% fully correct filings** and **at least 98% of real orders retained**. Report percentages for accuracy, retention and review. Score amount and execution time only on orders in the answer key. Use the same timing and memory measurement for every row.

Results are for git 093ea01 on 149 scored rows per method. Status counts sum to 150 per method, including one extraction error. Gemma 4 E4B fine-tuned and LFM3-Omni also had model errors (5 to 7 and 2 to 3 per method; see the run record above).

| Model | Evidence | Fully correct | Orders retained | Event correct | Amount correct | Execution time correct | Needs review | Seconds/filing | Peak GPU memory (MiB) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Gemma 4 E4B draft | Plain text | 65.1% | 100.0% | 96.0% | 82.0% | 77.4% | 6.0% | 8.9 | 6,389 |
| Gemma 4 E4B draft | Vector DB | 60.4% | 97.7% | 94.0% | 82.7% | 75.9% | 10.0% | 8.5 | 7,517 |
| Gemma 4 E4B draft | Graph DB | 69.1% | 100.0% | 96.0% | 85.7% | 82.0% | 10.7% | 8.3 | 7,510 |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Plain text | 75.2% | 96.2% | 94.0% | 82.7% | 91.0% | 19.3% | 48.2 | 4,782 |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Vector DB | 69.1% | 94.0% | 89.9% | 85.0% | 82.7% | 24.7% | 46.8 | 4,422 |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Graph DB | 71.8% | 92.5% | 88.6% | 84.2% | 85.0% | 20.7% | 43.8 | 4,434 |
| Qwen 3.5 9B (no draft) | All methods | No completed run at 093ea01 | — | — | — | — | — | — | — |
| Qwen 3.5 9B Q8 draft | Plain text | 79.9% | 97.0% | 95.3% | 90.2% | 88.7% | 18.0% | 53.8 | 6,624 |
| Qwen 3.5 9B Q8 draft | Vector DB | 74.5% | 97.0% | 94.0% | 88.7% | 85.7% | 17.3% | 56.7 | 5,646 |
| Qwen 3.5 9B Q8 draft | Graph DB | 77.9% | 96.2% | 94.0% | 89.5% | 89.5% | 23.3% | 52.1 | 5,399 |
| LFM3 1.7B (HF) | Plain text | 47.0% | 96.2% | 85.9% | 77.4% | 69.2% | 22.0% | 7.1 | 1,885 |
| LFM3 1.7B (HF) | Vector DB | 50.3% | 98.5% | 87.9% | 78.2% | 69.9% | 26.0% | 8.3 | 1,974 |
| LFM3 1.7B (HF) | Graph DB | 45.6% | 97.0% | 86.6% | 70.7% | 70.7% | 30.7% | 8.0 | 1,760 |
| LFM3-Omni 2B Q4_K_M | Plain text | 33.6% | 97.7% | 87.2% | 63.2% | 55.6% | 12.0% | 11.7 | 7,542 |
| LFM3-Omni 2B Q4_K_M | Vector DB | 31.5% | 98.5% | 87.9% | 59.4% | 54.1% | 10.0% | 8.9 | 7,510 |
| LFM3-Omni 2B Q4_K_M | Graph DB | 32.2% | 97.7% | 87.2% | 61.7% | 54.1% | 16.0% | 6.8 | 7,510 |

### Model review and recommendation for this use case

**No configuration met both targets at git 093ea01, so no production choice is ready. Gemma 4 E4B draft with Graph DB is the working configuration for the next controlled pilot.** It scored 69.1% fully correct, 100.0% real-order retention, 8.3 seconds per filing, and 0 invalid structured responses. Qwen 3.5 9B Q8 draft has the highest accuracy (79.9% with Plain Text), but its runs took 129.5 to 140.7 minutes, about 6 to 7 times the Gemma draft runs. Four runs met the 98% retention target (Gemma draft Plain Text and Graph DB at 100.0%, LFM3 1.7B Vector DB and LFM3-Omni Vector DB at 98.5%), but none met the 95% fully correct target. This review applies only to this benchmark: identifying incoming orders in stock-exchange filings and extracting their INR value and execution duration. It is not a general model ranking.

| Model configuration | Available full-corpus evidence (093ea01) | Recommendation |
|---|---|---|
| Gemma 4 E4B draft | Graph DB: 69.1% fully correct, 100.0% retained, 20.6 minutes. Plain Text: 65.1% and 100.0%. Vector DB: 60.4% and 97.7%. | Working configuration with Graph DB. Plain Text has the same retention and is 4.0 points lower, within noise. Fails the 95% fully correct target. |
| Gemma 4 E4B fine-tuned (IQ4_XS) | Plain Text: 75.2% and 96.2%. Vector DB: 69.1% and 94.0%. Graph DB: 71.8% and 92.5%. 41 to 53 invalid structured responses. | Not recommended as measured: retention is below 98% for all three methods, and invalid responses are frequent. |
| Qwen 3.5 9B (no draft) | No completed run at 093ea01. | Run next for a like-for-like comparison with the Qwen draft run, after confirming the model tag. |
| Qwen 3.5 9B Q8 draft | Plain Text: 79.9% and 97.0%. Graph DB: 77.9% and 96.2%. Vector DB: 74.5% and 97.0%. Runs took 129.5 to 140.7 minutes and 5,399 to 6,624 MiB. | Highest measured accuracy, but about 6 to 7 times the runtime of the Gemma draft runs. Fails both targets. |
| LFM3 1.7B (HF) | Vector DB: 50.3% and 98.5%. Plain Text: 47.0% and 96.2%. Graph DB: 45.6% and 97.0%. 7.1 to 8.3 seconds per filing. | Low runtime, but 45.6% to 50.3% fully correct is not competitive on accuracy. |
| LFM3-Omni 2B Q4_K_M | Plain Text: 33.6%. Vector DB: 31.5%. Graph DB: 32.2%. Graph DB was the fastest 093ea01 run (17.0 minutes). | Lowest accuracy of the six. Not recommended as measured. |

To name a winner, compare all six configurations on the same 149 eligible rows, with the same gold key, evidence method, and extraction settings. Compare combined row accuracy and real-order retention first, then review rate, elapsed time, and memory. Keep the historical Gemma run separate from any rerun with the new evidence-validation code.

### What explained the differences?

| Question | Observation to record | Finding and supporting filing or report ID |
|---|---|---|
| Did retrieval help? | For each model, compare Vector DB and Graph DB with plain text. Count filings corrected and newly missed, and show which passage made the difference. | Graph DB was within 4.0 points of Plain Text in all five completed configurations (-3.4 to +4.0). Vector DB was lower than Plain Text in four (-2.1 to -6.1) and higher only for LFM3 1.7B (+3.3). Corrected and newly missed filings are not recorded. Runs: 47b841cb, 9358277f, 186863a7, 1629b84e, 371e33b4. |
| Did drafting help? | For each evidence method, compare Qwen time per filing, accuracy and review rate with and without drafting. | Not testable at 093ea01: there is no completed Qwen run without draft. The Q8 draft runs took 52.1 to 56.6 seconds per filing. |
| Did grounding and follow-up searches help? | Give an example of a supported correction and an unresolved case. Separate search counts from verified corrections; note whether a controlled comparison was run. | Quote validity was 94.4% to 97.6% for Gemma draft. The Gemma draft Graph DB run made 76 ReAct searches and 0 adjudication calls. No controlled comparison with search disabled was run, and no supported correction example is recorded here. |
| Why did answers disagree with the key? | Separate missing evidence, misread roles or dates, numeric formatting, currency or scale errors, and disputed answer-key entries. | Not recorded: the saved results do not split disagreements by cause. The needs-review count gives a starting list, for example 16 of 149 for Gemma draft Graph DB. |
| Did structured output fail? | Count invalid structured responses for each run. | Invalid structured responses: Gemma 4 E4B fine-tuned 41, 52 and 53 (Plain Text, Vector DB, Graph DB); LFM3-Omni 8, 6 and 6. All other 093ea01 runs had 0. |
| What did the extra accuracy cost? | Compare elapsed time, memory and human reviews among configurations that met both targets. | No configuration met both targets, so there is no set to compare. Qwen Q8 draft Plain Text (79.9%) took 53.8 seconds per filing and 6,624 MiB; Gemma draft Graph DB (69.1%) took 8.3 seconds per filing and 7,510 MiB. |

### Final recommendation

- **Decision:** No configuration met both targets at git 093ea01. Use Gemma 4 E4B draft with Graph DB as the working configuration for the next controlled pilot, not as a production choice.
- **Evidence:** Compared with Gemma 4 E4B draft with Plain Text, Graph DB got 6 more filings fully right (103 against 97 of 149; 69.1% against 65.1%, within noise). Real-order retention was 100.0% for both; the missed-order count is not recorded. It had 16 needs-review filings against 9, at 8.3 seconds per filing against 8.9.
- **Remaining risks:** No configuration reaches 95% fully correct, and the working configuration leaves 16 of 149 filings for human review. The answer-key version is not recorded. Qwen without draft has not run at this revision. Run d69befca at e68036d is not comparable with the 093ea01 runs.
- **Next step:** Run Qwen 3.5 9B without draft at git 093ea01 on the same gold key and evidence methods. Change the decision if any configuration reaches 95% fully correct, or if a configuration matches Qwen Q8 draft accuracy (79.9%) at about 8 seconds per filing.
