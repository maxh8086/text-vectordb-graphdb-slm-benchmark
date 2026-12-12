# Text, Vector DB, and Graph DB Benchmark for SLMs

Compare plain-text, vector-retrieval, and graph-retrieval approaches for classifying exchange filings and extracting order details. The benchmark uses Hugging Face Transformers for GPU-only generation and cached Sentence Transformers embeddings; Chroma and Kùzu provide the retrieval stores.

## Repository contents and data

The `data/corpora` benchmark corpus (PDFs, manifest, evaluation keys, and FX rates) and the prepared Kùzu store are checked into this **private** repository so a Colab checkout gets the required files directly. They are not transferred as a ZIP. Local virtual environments, Chroma indexes, extraction-test assets, run logs, and the `data.zip` workspace archive are excluded. The vector index can be regenerated from the Kùzu corpus passages.

## Run in Google Colab

1. In Colab, choose **Runtime → Change runtime type → T4 GPU** (or another CUDA GPU). Generation requires a CUDA GPU; only embeddings may fall back to CPU.
2. Add a GitHub fine-grained personal access token as a Colab secret named `GH_TOKEN`. Grant it read and write access to this private repository (read for cloning; write only if you use the opt-in push cell). Enable notebook access to the secret when prompted. Never paste the token into a notebook cell or commit it.
3. Open `Text_vs_VectorDB_vsGraphDB_processing_using_SLM_v3.ipynb` in Colab and run from the top. Dependency setup installs only missing packages. The project bootstrap clones this repository into the Colab runtime, where its corpus and graph store remain available for the session; there is no project or corpus ZIP upload.
4. Hugging Face offline mode is enabled. Model weights must already be available in the configured Hugging Face cache before inference. Set `MODEL_CACHE_DIR` as needed; a Colab runtime's local cache is temporary and does not survive runtime deletion.
5. Run the notebook's optional final **Publish Colab changes** cell only when you want to commit and push edits back. It displays pending changes and requires explicit confirmation. The GitHub token is read from the Colab secret, not written into the repository.

## Run locally

Use a Python environment with the dependencies listed by the notebook setup cell, open the notebook from this project directory, and select a CUDA-enabled kernel for generation. The notebook's setup checks the active kernel and installs only missing dependencies.

## Tests

```powershell
python -m unittest discover -s tests -v
```
