"""Local Ollama server checks, model pulls and startup."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from graphdb_pipeline import config


OLLAMA_SERVE_TIMEOUT_SECONDS = 90
GEMMA_DRAFT_ALIAS = "gemma4-e4b-draft"

# Keep the selected GGUF model resident between calls.
OLLAMA_KEEP_ALIVE = "30m"

# Conservative settings for a single GGUF inference model on Colab.
OLLAMA_SERVER_ENV = {
    "OLLAMA_CONTEXT_LENGTH": "32768",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_KEEP_ALIVE": OLLAMA_KEEP_ALIVE,
    "OLLAMA_FLASH_ATTENTION": "1",
}


def _tail_ollama_log(lines: int = 30) -> str:
    log_path = os.environ.get("OLLAMA_LOG_PATH", os.path.join(tempfile.gettempdir(), "ollama.log"))
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as server_log:
            return "".join(server_log.readlines()[-lines:]).strip()
    except OSError:
        return ""


def _ollama_up(base_url: str) -> bool:
    """Return True when the Ollama HTTP server answers on its version endpoint."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/version", timeout=3) as response:
            return response.status == 200
    except Exception:
        return False



def _ollama_model_names(base_url: str) -> set[str]:
    """List local model tags, retrying transient connection failures."""
    url = base_url.rstrip("/") + "/api/tags"
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                return {entry["name"] for entry in json.load(response).get("models", [])}
        except urllib.error.HTTPError:
            raise
        except (TimeoutError, ConnectionError, urllib.error.URLError) as exc:
            if attempt == 3:
                log_tail = _tail_ollama_log() or "(no local Ollama log available)"
                raise RuntimeError(
                    f"Ollama model listing at {url} failed after {attempt} attempts: {exc}. "
                    f"Check the server, then rerun only the Ollama setup cell.\n"
                    f"--- Ollama log tail ---\n{log_tail}"
                ) from exc
            print(f"[Preflight] Ollama model listing failed ({attempt}/3); retrying: {exc}", flush=True)
            time.sleep(attempt)



def _is_hf_qwen35(model: str) -> bool:
    return model.lower().startswith("hf.co/unsloth/qwen3.5-9b-gguf:")


def _check_chat_response(base_url: str, model: str) -> None:
    """Load the model with a tiny chat request and fail early if inference is unavailable."""
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "options": {"temperature": 0, "num_ctx": 1024, "num_predict": 16},
        "messages": [{"role": "user", "content": "Reply with only OK."}],
    }
    if _is_hf_qwen35(model) or model in {GEMMA_DRAFT_ALIAS, f"{GEMMA_DRAFT_ALIAS}:latest"}:

        payload["think"] = False
        payload["options"].update(num_ctx=4096, num_predict=128)
    elif not model.startswith("hf.co/"):
        payload["think"] = False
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
        log_tail = _tail_ollama_log()
        raise RuntimeError(
            f"Ollama chat preflight failed (HTTP {exc.code}): {details[-2000:]}\n"
            f"--- Ollama log tail ---\n{log_tail}"
        ) from exc
    except Exception as exc:
        log_tail = _tail_ollama_log()
        raise RuntimeError(
            f"Ollama chat preflight failed: {exc}\n--- Ollama log tail ---\n{log_tail}"
        ) from exc
    content = result.get("message", {}).get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Ollama chat preflight returned an empty response")


def ensure_ollama_ready(base_url: str, models: list[str], hosted_runtime: bool) -> None:
    """Verify Ollama, required model downloads, and chat inference before the notebook proceeds."""
    if not _ollama_up(base_url):
        if not hosted_runtime:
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
        log_path = os.environ.get("OLLAMA_LOG_PATH", os.path.join(tempfile.gettempdir(), "ollama.log"))
        with open(log_path, "a", encoding="utf-8") as server_log:
            subprocess.Popen(
                ["ollama", "serve"],
                env={**os.environ, **OLLAMA_SERVER_ENV, "OLLAMA_HOST": "127.0.0.1:11434"},
                stdout=server_log,
                stderr=subprocess.STDOUT,
            )
        print(f"Ollama server log: {log_path}")
        deadline = time.time() + OLLAMA_SERVE_TIMEOUT_SECONDS
        while not _ollama_up(base_url):
            if time.time() > deadline:
                raise RuntimeError(f"Ollama did not start within {OLLAMA_SERVE_TIMEOUT_SECONDS} seconds")
            time.sleep(1)
    with urllib.request.urlopen(base_url.rstrip("/") + "/api/version", timeout=3) as response:
        version = json.load(response).get("version", "unknown")
    print(f"[Preflight] Ollama server status: UP (version {version}; {base_url})")
    print(
        "[Preflight] Ollama server settings: "
        f"context={OLLAMA_SERVER_ENV['OLLAMA_CONTEXT_LENGTH']}, "
        "kv_cache=default, "
        f"parallel={OLLAMA_SERVER_ENV['OLLAMA_NUM_PARALLEL']}, "
        f"max_loaded={OLLAMA_SERVER_ENV['OLLAMA_MAX_LOADED_MODELS']}"
    )
    if not models:
        return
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
