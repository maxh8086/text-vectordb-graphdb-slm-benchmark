"""Local Ollama server checks, model pulls and startup."""

import json
import os
import shutil
import subprocess
import time
import urllib.request


OLLAMA_SERVE_TIMEOUT_SECONDS = 90

# Keep the selected GGUF model resident between calls.
OLLAMA_KEEP_ALIVE = "30m"

# One parallel slot limits peak memory for the 9B Q4_K_M model.
OLLAMA_SERVER_ENV = {
    "OLLAMA_MAX_LOADED_MODELS": "1",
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
    """Verify Ollama and required models before the notebook starts inference."""
    if not _ollama_up(base_url):
        if not in_colab:
            raise RuntimeError(f"Ollama is not reachable at {base_url}. Start it with `ollama serve`.")
        if shutil.which("ollama") is None:
            if shutil.which("zstd") is None:
                print("Installing Ollama's zstd archive dependency through apt...")
                subprocess.run(["apt-get", "update", "-qq"], check=True)
                subprocess.run(["apt-get", "install", "-y", "zstd"], check=True)
            install = subprocess.run(
                ["bash", "-o", "pipefail", "-c", "curl -fsSL https://ollama.com/install.sh | sh"],
                capture_output=True,
                text=True,
            )
            if install.returncode:
                details = (install.stderr or install.stdout).strip()
                raise RuntimeError(
                    f"Ollama installation failed with exit code {install.returncode}: {details[-4000:]}"
                )
            if install.stdout.strip():
                print(install.stdout.strip())
            if install.stderr.strip():
                print(install.stderr.strip())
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
    print(f"[Preflight] Ollama server status: UP ({base_url})")
    present = _ollama_model_names(base_url)
    for name in models:
        if name not in present and f"{name}:latest" not in present:
            print(f"Model {name} is not downloaded; pulling it now ...")
            subprocess.run(["ollama", "pull", name], check=True)
            present = _ollama_model_names(base_url)
        if name not in present and f"{name}:latest" not in present:
            raise RuntimeError(f"Ollama model {name!r} is still unavailable after pull")
        print(f"[Preflight] Ollama model status: DOWNLOADED ({name})")
