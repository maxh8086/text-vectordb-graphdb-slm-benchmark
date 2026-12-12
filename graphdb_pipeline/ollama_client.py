"""Local Ollama server checks, model pulls and startup."""

import json
import os
import shutil
import subprocess
import time
import urllib.request


OLLAMA_SERVE_TIMEOUT_SECONDS = 90

# Keep the embedding model (nomic-embed-text) and the chat model (gemma) resident between calls.
# Without this, Ollama unloads a model after its default idle timeout and reloads it on the next
# call, so the 8 GB GPU keeps swapping models and spilling into shared memory.
OLLAMA_KEEP_ALIVE = "30m"

# Server settings that let both models fit together on an 8 GB GPU. Ollama sizes the KV cache per
# parallel slot, so NUM_PARALLEL=1 avoids multiplying the 65,536-token context across slots.
OLLAMA_SERVER_ENV = {
    "OLLAMA_MAX_LOADED_MODELS": "2",
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_KEEP_ALIVE": OLLAMA_KEEP_ALIVE,
    "OLLAMA_FLASH_ATTENTION": "1",
}



def _ollama_up(base_url: str) -> bool:
    """Return True when the Ollama HTTP server answers on its version endpoint."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/version", timeout=3) as response:
            return response.status == 200
    except Exception:
        return False



def _ollama_model_names(base_url: str) -> set[str]:
    """List the model tags the local Ollama server already has."""
    with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=10) as response:
        return {entry["name"] for entry in json.load(response).get("models", [])}



def ensure_ollama_ready(base_url: str, models: list[str], in_colab: bool) -> None:
    """Start Ollama on Colab if needed, then pull any missing model; locally, only report a missing server."""
    if not _ollama_up(base_url):
        if not in_colab:
            raise RuntimeError(f"Ollama is not reachable at {base_url}. Start it with `ollama serve`.")
        if shutil.which("ollama") is None:
            subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True)
        subprocess.Popen(
            ["ollama", "serve"],
            env={**os.environ, **OLLAMA_SERVER_ENV, "OLLAMA_HOST": "127.0.0.1:11434"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + OLLAMA_SERVE_TIMEOUT_SECONDS
        while not _ollama_up(base_url):
            if time.time() > deadline:
                raise RuntimeError(f"Ollama did not start within {OLLAMA_SERVE_TIMEOUT_SECONDS} seconds")
            time.sleep(1)
    present = _ollama_model_names(base_url)
    for name in models:
        if name not in present and f"{name}:latest" not in present:
            print(f"Pulling {name} ...")
            subprocess.run(["ollama", "pull", name], check=True)
