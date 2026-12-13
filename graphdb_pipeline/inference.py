"""Cached Hugging Face generation and embedding backends for Colab and local GPU runs."""

from functools import lru_cache
from pathlib import Path
from typing import Any
import json
import logging
import os
import re
import time

from graphdb_pipeline import config


class _ExpectedTiedWeightReportFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "LOAD REPORT" not in message or "lm_head.weight" not in message:
            return True
        missing = [line for line in message.splitlines() if "MISSING" in line]
        return not (len(missing) == 1 and "lm_head.weight" in missing[0])


class _AnonymousHubNoticeFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "You are sending unauthenticated requests to the HF Hub" not in record.getMessage()


logging.getLogger("huggingface_hub.utils._http").addFilter(_AnonymousHubNoticeFilter())


def _cache_path() -> str | None:
    return str(Path(config.MODEL_CACHE_DIR).expanduser()) if config.MODEL_CACHE_DIR else None


@lru_cache(maxsize=2)
def _load_generator(model_id: str, cache_dir: str | None, load_in_4bit: bool):
    import torch
    from transformers import AutoConfig

    if not torch.cuda.is_available():
        raise RuntimeError(
            "GPU inference is required for the generation model. Enable a CUDA GPU runtime; "
            "CPU fallback is supported only for embeddings."
        )

    model_config = AutoConfig.from_pretrained(model_id, cache_dir=cache_dir)
    is_gemma4 = getattr(model_config, "model_type", None) == "gemma4"
    if is_gemma4:
        from transformers import AutoModelForImageTextToText, AutoProcessor

        tokenizer = AutoProcessor.from_pretrained(model_id, cache_dir=cache_dir, padding_side="left")
        model_class = AutoModelForImageTextToText
    else:
        from transformers import AutoModelForCausalLM, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(model_id, cache_dir=cache_dir)
        model_class = AutoModelForCausalLM
    options: dict[str, Any] = {
        "cache_dir": cache_dir,
        "config": model_config,
        "device_map": "auto" if is_gemma4 else {"": torch.cuda.current_device()},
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
    report_logger = logging.getLogger("transformers.modeling_utils")
    tied_weight_filter = _ExpectedTiedWeightReportFilter()
    if getattr(model_config, "tie_word_embeddings", False):
        report_logger.addFilter(tied_weight_filter)
    try:
        model = model_class.from_pretrained(model_id, **options)
    finally:
        if getattr(model_config, "tie_word_embeddings", False):
            report_logger.removeFilter(tied_weight_filter)
    if getattr(model_config, "tie_word_embeddings", False):
        model.tie_weights()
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
    is_gemma4 = getattr(getattr(model, "config", None), "model_type", None) == "gemma4"
    if is_gemma4:
        encoded = tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True,
            return_tensors="pt", return_dict=True,
        )
    else:
        encoded = tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
        )
    input_device = model.get_input_embeddings().weight.device
    encoded = {key: value.to(input_device) for key, value in encoded.items()}
    prompt_tokens = int(encoded["input_ids"].shape[-1])
    started = time.perf_counter()
    import torch

    pad_token_id = getattr(tokenizer, "eos_token_id", None)
    if pad_token_id is None:
        pad_token_id = getattr(getattr(tokenizer, "tokenizer", None), "eos_token_id", None)
    if pad_token_id is None:
        pad_token_id = model.generation_config.pad_token_id
    with torch.inference_mode():
        output = model.generate(
            **encoded,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            pad_token_id=pad_token_id,
        )
    elapsed = time.perf_counter() - started
    generated = output[:, prompt_tokens:]
    if is_gemma4:
        text = tokenizer.batch_decode(generated, skip_special_tokens=True)[0].strip()
    else:
        text = tokenizer.decode(generated[0], skip_special_tokens=True).strip()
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
def _load_embedder(model_id: str, cache_dir: str | None, device: str | None = None):
    from sentence_transformers import SentenceTransformer

    import torch

    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    return SentenceTransformer(model_id, cache_folder=cache_dir, device=device)


def embed_texts(texts: list[str], model_id: str | None = None, batch_size: int = 32) -> list[list[float]]:
    """Encode texts with a cached SentenceTransformer model."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if not texts:
        return []
    model_id = model_id or config.TRANSFORMERS_EMBEDDING_MODEL_ID
    model = _load_embedder(model_id, _cache_path(), config.TRANSFORMERS_EMBEDDING_DEVICE)
    vectors = model.encode(
        texts,
        batch_size=batch_size,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return vectors.tolist()
