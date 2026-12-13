"""Schema-constrained text inference through a llama.cpp server."""

import time
from typing import Any

import requests

from graphdb_pipeline import config


def chat_json(
    base_url: str, model: str, system_prompt: str, user_prompt: str,
    schema: dict[str, Any], *, max_tokens: int = 1200,
) -> tuple[str, dict[str, Any]]:
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    started = time.perf_counter_ns()
    try:
        response = requests.post(url, json={
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0,
            "stream": False,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object", "schema": schema},
        }, timeout=config.OLLAMA_REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as exc:
        details = f" — {exc.response.text[:500]}" if exc.response is not None else ""
        raise RuntimeError(f"llama.cpp chat failed at {url}: {exc}{details}") from exc

    try:
        result = response.json()
        choice = result["choices"][0]
        content = choice["message"]["content"]
        usage = result.get("usage") or {}
        stats = {
            "done_reason": choice.get("finish_reason", "unknown"),
            "prompt_eval_count": usage.get("prompt_tokens", 0),
            "eval_count": usage.get("completion_tokens", 0),
            "total_duration": time.perf_counter_ns() - started,
        }
    except (IndexError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise RuntimeError(f"llama.cpp returned an invalid chat response at {url}") from exc
    return content, stats
