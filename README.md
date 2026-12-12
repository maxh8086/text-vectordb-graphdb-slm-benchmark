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

## Run locally

Use a Python environment with the dependencies listed by the notebook setup cell, install Ollama and start its service, then open the notebook from this project directory. Select a CUDA-enabled runtime for GPU-backed Ollama inference. The notebook's setup checks the active kernel and installs only missing Python dependencies.

## Tests

```powershell
python -m unittest discover -s tests -v
```
