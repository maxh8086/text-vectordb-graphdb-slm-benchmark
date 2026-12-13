# Text, Vector DB, and Graph DB Benchmark for SLMs

Compare plain-text, vector-retrieval, and graph-retrieval approaches for classifying exchange filings and extracting order details. Ollama runs the selected Q4_K_M GGUF generation model; cached Sentence Transformers provide embeddings, while Chroma and Kùzu provide the retrieval stores.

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

## V5 local smoke test

Open [the V5 local notebook](./Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v5_local.ipynb) from this checkout in VS Code, select the `GraphDB venv` Python kernel, and start Ollama. The notebook defaults to the installed `gemma-4-E4B-it-draft:Q4_K_M` tag; set `OLLAMA_MODEL` to another installed tag if needed. It runs plain text, vector retrieval, and graph retrieval on two filings, with CPU OCR and embeddings, one model request at a time, and a shared 32,768-token context by default (`V5_NUM_CTX` overrides it for all three methods). Every method runs an independent extraction and verification prompt; disagreements or invalid evidence trigger one bounded ReAct search and adjudication pass. Per-filing and aggregate results report response time, prompt/generation tokens and throughput, model-call counts, evidence volume/citations, retrieval timings, and quality metrics. Per-method Python/Ollama process RAM and CPU, plus system GPU utilization/memory, are sampled when supported; unavailable metrics are reported explicitly. Run the final notebook cell to save predictions, citations, evaluation, telemetry, run configuration, and preprocessing/index timings to a timestamped JSON file under `data/v5_local/results/` and an independent HTML comparison under `data/v5_local/reports/`. The HTML filename identifies the Text/Vector/Graph comparison, notebook version, UTC timestamp, and run ID; it is written as a file, not embedded into notebook output. Data generated by the run stays in `data/v5_local/`, separate from V4.

After **Run All** succeeds on two filings, set `SAMPLE_SIZE = None` and keep `MAX_FILINGS_TO_RUN = None` to try the full corpus. Check ingestion errors and `context_overflow` before comparing scores. `V5_NUM_CTX` overrides the context for all methods; raising it increases memory use.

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
