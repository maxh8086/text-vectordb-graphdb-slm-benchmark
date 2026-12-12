# Text, Vector DB, and Graph DB Benchmark for SLMs

Compare plain-text, vector-retrieval, and graph-retrieval approaches for classifying exchange filings and extracting order details. The benchmark uses Hugging Face Transformers for GPU-only generation and cached Sentence Transformers embeddings; Chroma and Kùzu provide the retrieval stores.

## Repository contents and data

The `data/corpora` benchmark corpus (PDFs, manifest, evaluation keys, and FX rates) is checked into this **public** repository so a Colab checkout gets the required source files directly. The Kùzu graph database and Chroma vector index are generated locally from the corpus and ignored by Git; each fresh clone builds a new graph database and vector index during execution. They are not transferred as a ZIP. Local virtual environments, extraction-test assets, run logs, and the `data.zip` workspace archive are excluded.

**Public-data notice:** The corpus and evaluation answer keys are public in this repository. Do not use these answer keys for a blind evaluation.

## Run in Google Colab

1. In Colab, choose **Runtime → Change runtime type → T4 GPU** (or another CUDA GPU). Generation requires a CUDA GPU; only embeddings may fall back to CPU.
2. Open `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v3.ipynb` in Colab and run from the top. Dependency setup installs only missing packages. The project bootstrap clones this public repository into the Colab runtime, where its corpus and graph store remain available for the session; there is no token or ZIP upload.
3. Hugging Face offline mode is enabled. Model weights must already be available in the configured Hugging Face cache before inference. Set `MODEL_CACHE_DIR` as needed; a Colab runtime's local cache is temporary and does not survive runtime deletion.
4. The public repository clone is cached only in the active Colab runtime. Colab downloads the repository and dataset for execution; make project changes and push them from your local checkout.

## Run locally

Use a Python environment with the dependencies listed by the notebook setup cell, open the notebook from this project directory, and select a CUDA-enabled kernel for generation. The notebook's setup checks the active kernel and installs only missing dependencies.

## Tests

```powershell
python -m unittest discover -s tests -v
```
