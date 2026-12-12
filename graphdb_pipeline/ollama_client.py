"""Local Ollama server checks, model pulls and startup."""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

from graphdb_pipeline import config


OLLAMA_SERVE_TIMEOUT_SECONDS = 90

# Keep the selected GGUF model resident between calls.
OLLAMA_KEEP_ALIVE = "30m"

# One parallel slot limits peak memory for the 9B Q4_K_M model.
OLLAMA_SERVER_ENV = {
    "OLLAMA_CONTEXT_LENGTH": "32768",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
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



def _check_chat_response(base_url: str, model: str) -> None:
    """Load the model with a tiny chat request and fail early if inference is unavailable."""
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "options": {"temperature": 0, "num_ctx": 1024, "num_predict": 4},
        "messages": [{"role": "user", "content": "Reply with only OK."}],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=config.OLLAMA_REQUEST_TIMEOUT_SECONDS
        ) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Ollama chat preflight failed (HTTP {exc.code}): {details[-2000:]}") from exc
    except Exception as exc:
        raise RuntimeError(f"Ollama chat preflight failed: {exc}") from exc
    content = result.get("message", {}).get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Ollama chat preflight returned an empty response")


def ensure_ollama_ready(base_url: str, models: list[str], in_colab: bool) -> None:
    """Verify Ollama, required model downloads, and chat inference before the notebook proceeds."""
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
    print(
        "[Preflight] Ollama server settings: "
        f"context={OLLAMA_SERVER_ENV['OLLAMA_CONTEXT_LENGTH']}, "
        f"kv_cache={OLLAMA_SERVER_ENV['OLLAMA_KV_CACHE_TYPE']}, "
        f"parallel={OLLAMA_SERVER_ENV['OLLAMA_NUM_PARALLEL']}, "
        f"max_loaded={OLLAMA_SERVER_ENV['OLLAMA_MAX_LOADED_MODELS']}"
    )
    present = _ollama_model_names(base_url)
    for name in models:
        if name not in present and f"{name}:latest" not in present:
            print(f"Model {name} is not downloaded; pulling it now ...")
            subprocess.run(["ollama", "pull", name], check=True)
            present = _ollama_model_names(base_url)
        if name not in present and f"{name}:latest" not in present:
            raise RuntimeError(f"Ollama model {name!r} is still unavailable after pull")
        print(f"[Preflight] Ollama model status: DOWNLOADED ({name})")
        _check_chat_response(base_url, name)
        print(f"[Preflight] Ollama chat status: RESPONDING ({name})")
