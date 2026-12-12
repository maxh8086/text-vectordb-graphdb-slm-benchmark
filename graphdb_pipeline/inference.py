"""Cached Hugging Face generation and embedding backends for Colab and local GPU runs."""

from functools import lru_cache
from pathlib import Path
from typing import Any
import json
import re
import time

from graphdb_pipeline import config


def _cache_path() -> str | None:
    return str(Path(config.MODEL_CACHE_DIR).expanduser()) if config.MODEL_CACHE_DIR else None


@lru_cache(maxsize=2)
def _load_generator(model_id: str, cache_dir: str | None, load_in_4bit: bool):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not torch.cuda.is_available():
        raise RuntimeError(
            "GPU inference is required for the generation model. Enable a CUDA GPU runtime; "
            "CPU fallback is supported only for embeddings."
        )

    tokenizer = AutoTokenizer.from_pretrained(model_id, cache_dir=cache_dir)
    options: dict[str, Any] = {
        "cache_dir": cache_dir,
        "device_map": {"": torch.cuda.current_device()},
    }
    if load_in_4bit:
        from transformers import BitsAndBytesConfig

        options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )
    else:
        options["torch_dtype"] = torch.float16 if torch.cuda.is_available() else torch.float32
    model = AutoModelForCausalLM.from_pretrained(model_id, **options)
    model.eval()
    return tokenizer, model


def generate_json(
    system_prompt: str,
    user_prompt: str,
    schema: dict[str, Any],
    model_id: str | None = None,
    max_new_tokens: int = 1200,
) -> dict[str, Any]:
    """Generate JSON with a cached Transformers model and return text plus token/timing metrics."""
    model_id = model_id or config.TRANSFORMERS_MODEL_ID
    tokenizer, model = _load_generator(model_id, _cache_path(), config.LOAD_MODEL_IN_4BIT)
    schema_prompt = (
        "Return exactly one valid JSON object and no markdown. It must match this JSON Schema; "
        "include every required key and use null where appropriate:\n"
        + json.dumps(schema, ensure_ascii=False)
    )
    messages = [
        {"role": "system", "content": f"{system_prompt}\n\n{schema_prompt}"},
        {"role": "user", "content": user_prompt},
    ]
    encoded = tokenizer.apply_chat_template(
        messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
    )
    input_device = model.get_input_embeddings().weight.device
    encoded = {key: value.to(input_device) for key, value in encoded.items()}
    prompt_tokens = int(encoded["input_ids"].shape[-1])
    started = time.perf_counter()
    import torch

    with torch.inference_mode():
        output = model.generate(
            **encoded,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id,
        )
    elapsed = time.perf_counter() - started
    generated = output[0, prompt_tokens:]
    text = tokenizer.decode(generated, skip_special_tokens=True).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    if not text:
        raise ValueError(f"Transformers returned no answer for {model_id}")
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Transformers returned invalid JSON: {text[:500]}") from exc
    return {
        "content": text,
        "prompt_eval_count": prompt_tokens,
        "eval_count": int(generated.numel()),
        "latency_seconds": elapsed,
        "model": model_id,
    }


@lru_cache(maxsize=2)
def _load_embedder(model_id: str, cache_dir: str | None):
    from sentence_transformers import SentenceTransformer

    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    return SentenceTransformer(model_id, cache_folder=cache_dir, device=device)


def embed_texts(texts: list[str], model_id: str | None = None, batch_size: int = 32) -> list[list[float]]:
    """Encode texts with a cached SentenceTransformer model."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if not texts:
        return []
    model_id = model_id or config.TRANSFORMERS_EMBEDDING_MODEL_ID
    model = _load_embedder(model_id, _cache_path())
    vectors = model.encode(
        texts,
        batch_size=batch_size,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return vectors.tolist()
