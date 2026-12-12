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
