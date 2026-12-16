"""Order classification with configurable Transformers inference, evidence quote checks and INR/month normalisation."""

from collections.abc import Callable
from typing import Any
import bisect
import re
import csv
import json
import math
import time
from decimal import Decimal, InvalidOperation

import requests

from graphdb_pipeline import config
from graphdb_pipeline.ollama_client import OLLAMA_KEEP_ALIVE, _is_hf_qwen35, _tail_ollama_log


ORDER_EVENTS = {"new_order", "results_or_order_book", "other"}



ORDER_ROLES = {"receives_work", "awards_work", "neither"}



ORDER_STAGES = {"l1_declared", "loa_received", "contract_signed", "empanelment", "ppa", "other", "not_applicable"}


ORDER_BINDING_STATUSES = {"confirmed", "pending", "conditional", "unknown", "not_applicable"}


EVIDENCE_FIELDS = {"event", "role", "stage", "value_inr", "execution_months", "order_amount", "amount_qualifier", "amount_unit", "currency_code", "duration", "currency", "unit_price", "order_quantity", "capacity", "contract_period", "decision_note"}



_QUOTE_GLYPHS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u00a0": " "})



def _normalise_quote_text(text: str) -> str:
    """Unify Unicode forms, quote and dash glyphs, and whitespace only; wording and case must still match."""
    import re
    import unicodedata

    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).translate(_QUOTE_GLYPHS)).strip()



def _quote_in_text(quote: str, text: str) -> bool:
    needle = _normalise_quote_text(quote)
    return bool(needle) and needle in _normalise_quote_text(text)


def _recover_event_citation(
    event: str, role: str, document: dict[str, str], evidence: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Recover only explicit, label-specific wording from a supplied source passage."""
    issuer = re.escape(document["symbol"])
    subject = rf"\b(?:{issuer}\b(?:[ \t]+(?:[A-Z][A-Za-z]*|&|\([A-Za-z]+\))){{0,5}}|(?i:the\s+company|we))\s+"
    if event == "new_order" and role == "receives_work":
        pattern = subject + (
            r"(?i:(?:(?:has|have)\s+(?:received|secured)\s+(?:(?:a|an|the)\s+)?"
            r"(?:work\s+order|purchase\s+order|notification\s+of\s+award|letter\s+of\s+award)\b"
            r"|has\s+been\s+allocated\s+additional\s+quantity\s+for\s+[^.;\n]{1,55}?\bsupply\b))"
        )
    elif event == "results_or_order_book" and role == "neither":
        pattern = r"(?i:\b(?:total\s+)?consolidated\s+order\s+book\s+position\s+of\s+the\s+company\b)"
    elif event == "other" and role == "neither":
        pattern = (
            subject + r"(?i:has\s+(?:successfully\s+)?sold\s+\d[\d,]*\s+residential\s+units\b)"
            r"|(?i:\bappointment\s+of\s+[^.;]{1,100}?\bas\s+(?:an?\s+)?director(?:\s+\([A-Za-z]+\))?\s+on\s+the\s+board\s+of\s+the\s+company\b)"
        )
    else:
        return None
    for source in evidence:
        match = re.search(pattern, source["text"])
        if match:
            return {
                "field": "event", "source_node_id": source["node_id"],
                "verbatim_quote": match.group().strip(), "valid": True,
                "symbol": source["symbol"], "seq_id": source["seq_id"], "page": source["page"],
                "origin": "source_recovery",
            }
    return None



AMOUNT_UNITS = ["unit", "thousand", "lakh", "million", "crore", "billion"]



CURRENCY_CODES = ["INR", "USD", "EUR", "GBP", "AED", "OMR", "SGD", "SAR", "JPY", "AUD", "CAD", "CHF", "CNY", "other"]



DURATION_UNITS = ["days", "weeks", "months", "years"]



UNIT_MULTIPLIER = {"unit": 1, "thousand": 1e3, "lakh": 1e5, "million": 1e6, "crore": 1e7, "billion": 1e9}



_UNIT_ALIASES = {
    "k": "thousand", "lac": "lakh", "lacs": "lakh", "lakhs": "lakh", "cr": "crore",
    "crores": "crore", "mn": "million", "mln": "million", "bn": "billion",
}



_DURATION_MONTHS = {"months": 1.0, "years": 12.0, "weeks": 7 / 30, "days": 1 / 30}



_CITATION_ALIASES = {"order_amount": "value_inr", "duration": "execution_months"}



_FX_TABLE: dict[tuple[str, str], float] | None = None



_FX_DATES: dict[str, list[str]] = {}



def _load_fx_table() -> dict[tuple[str, str], float]:
    """Load the dated INR table once as {(currency, 'YYYY-MM-DD'): INR per unit}."""
    global _FX_TABLE
    if _FX_TABLE is None:
        table: dict[tuple[str, str], float] = {}
        with config.FX_RATES_PATH.open(newline="", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                table[(row["currency"].strip().upper(), row["date"].strip())] = float(row["inr_per_unit"])
        dates: dict[str, list[str]] = {}
        for code, day in table:
            dates.setdefault(code, []).append(day)
        _FX_DATES.clear()
        _FX_DATES.update({code: sorted(days) for code, days in dates.items()})
        _FX_TABLE = table
    return _FX_TABLE



def fx_rate_to_inr(code: str | None, filing_date: str | None) -> tuple[float | None, str | None]:
    """INR per unit of the currency on the filing date, or on the nearest earlier dated row."""
    key = (code or "").strip().upper()
    if key == "INR":
        return 1.0, filing_date
    if filing_date is None or not key:
        return None, None
    table = _load_fx_table()
    days = _FX_DATES.get(key)
    if not days:
        return None, None
    index = bisect.bisect_right(days, filing_date) - 1
    if index < 0:
        return None, None
    rate_date = days[index]
    return table[(key, rate_date)], rate_date



def convert_amount_to_inr(amount: Any, unit: str | None, currency_code: str | None, filing_date: str | None) -> dict[str, Any]:
    """Convert a stated amount and its scale word to INR. The model never does this arithmetic."""
    outcome: dict[str, Any] = {"value_inr": None, "fx_rate": None, "fx_date": None, "status": "no_amount"}
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount < 0:
        return outcome
    scale = (unit or "unit").strip().lower()
    scale = _UNIT_ALIASES.get(scale, scale)
    if scale not in UNIT_MULTIPLIER:
        outcome["status"] = "unknown_unit"
        return outcome
    rate, rate_date = fx_rate_to_inr(currency_code, filing_date)
    outcome.update(fx_rate=rate, fx_date=rate_date)
    if rate is None:
        outcome["status"] = "no_fx_rate"
        return outcome
    value_inr = round(amount * UNIT_MULTIPLIER[scale] * rate, 2)
    if value_inr.is_integer():
        value_inr = int(value_inr)
    outcome.update(value_inr=value_inr, status="ok")
    return outcome



def convert_duration_to_months(value: Any, unit: str | None) -> int | float | None:
    """Convert execution time to months, retaining up to two decimal places."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    factor = _DURATION_MONTHS.get((unit or "").strip().lower())
    if factor is None:
        return None
    months = round(value * factor, 2)
    return int(months) if months.is_integer() else months


def normalize_contract_period(period: str | None) -> str | None:
    """Standardize simple tenures without converting units or collapsing multiple terms."""
    if period is None or period.strip().casefold() in {"", "none", "null", "n/a"}:
        return None
    words = {word: str(number) for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    )}
    match = re.fullmatch(
        r"(\d+(?:\.\d+)?|[a-z]+)(?:\s*\((\d+(?:\.\d+)?|[a-z]+)\))?"
        r"(?:\s*-\s*|\s+)(?:calendar\s+)?(day|week|month|year)s?(?:\s+term)?",
        period.strip().casefold(),
    )
    if not match:
        return period.strip()
    number, repeated, unit = match.groups()
    number = words.get(number, number)
    if not number[0].isdigit():
        return period.strip()
    amount = Decimal(number)
    if repeated:
        repeated = words.get(repeated, repeated)
        if not repeated[0].isdigit() or Decimal(repeated) != amount:
            return period.strip()
    formatted = format(amount, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return f"{formatted} {unit if amount == 1 else unit + 's'}"



def _numeric_token_value(token: str) -> float:
    if "." not in token and re.fullmatch(r"\d{1,3},\d{2}", token):
        return float(token.replace(",", "."))
    return float(token.replace(",", ""))


def _number_in_evidence(number: Any, evidence_texts: list[str]) -> bool:
    """Match numeric values, not their spelling, after removing digit-group separators."""
    if isinstance(number, bool) or not isinstance(number, (int, float, Decimal)):
        return False
    try:
        target = Decimal(str(number))
    except (InvalidOperation, ValueError):
        return False
    if not target.is_finite():
        return False

    for text in evidence_texts:
        cleaned = re.sub(r"(?<=\d) (?=\d)", "", _normalise_quote_text(text))
        for token in re.findall(r"(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?", cleaned):
            try:
                evidence_number = Decimal(str(_numeric_token_value(token)))
            except InvalidOperation:
                continue
            if evidence_number == target:
                return True
    return False



def _currency_from_quote(quote: str) -> str | None:
    pattern = r"(?<!\w)(INR|USD|EUR|GBP|AED|OMR|SGD|SAR|JPY|AUD|CAD|CHF|CNY|Rs\.?|₹|\$|€|£)(?!\w)"
    matches = {match.group(1).upper() for match in re.finditer(pattern, quote, re.I)}
    if len(matches) != 1:
        return None
    currency = matches.pop()
    return {"₹": "INR", "RS": "INR", "RS.": "INR", "$": "USD", "€": "EUR", "£": "GBP"}.get(currency, currency)


def _unit_from_quote(quote: str) -> str | None:
    pattern = r"\b(crores?|cr|lakhs?|lacs?|lac|million|mn|mln|billion|bn|thousand)\b"
    matches = {_UNIT_ALIASES.get(match.group(1).lower(), match.group(1).lower()) for match in re.finditer(pattern, quote, re.I)}
    if len(matches) != 1:
        return None
    unit = matches.pop()
    return unit.rstrip("s") if unit in {"crores", "lakhs"} else unit


def _single_number_from_quote(quote: str) -> float | None:
    numbers = re.findall(r"(?<!\d)\d+(?:,\d+)*(?:\.\d+)?", quote)
    if len(numbers) != 1:
        return None
    return float(numbers[0].replace(",", ""))


_SCALE_RANK = {"thousand": 1, "lakh": 2, "crore": 3}


def _header_scale_from_quote(quote: str) -> str | None:
    """Return the unit of a single table header such as '(Rs. In Crores)', otherwise None."""
    headers = re.findall(r"\((?:Rs\.?|INR|₹)\s*in\s*(crores?|lakhs?)\)", quote, re.I)
    if len(headers) != 1:
        return None
    return headers[0].lower().rstrip("s")


def _amount_candidates_from_quote(quote: str) -> list[tuple[float, str, str | None, str]]:
    """Return every monetary candidate in a quote as (amount, unit, currency, qualifier)."""
    lowered = quote.casefold()
    if re.search(r"\border classification\b|\b(?:value|price) band\b", lowered):
        return []
    numbers = list(re.finditer(r"(?<!\d)\d+(?:,\d+)*(?:\.\d+)?", quote))
    currency_pattern = r"(?<!\w)(INR|USD|EUR|GBP|AED|OMR|SGD|SAR|JPY|AUD|CAD|CHF|CNY|Rs\.?|₹|\$|€|£)"
    unit_pattern = r"(crores?|cr|lakhs?|lacs?|lac|million|mn|mln|billion|bn|thousand)"
    qualifier = (
        "lower_bound" if re.search(r"\b(exceed(?:ing|s)?|at least|more than)\b", lowered)
        else "upper_bound" if re.search(r"\b(up to|not more than|maximum)\b", lowered)
        else "approximate" if re.search(r"\b(approx(?:imately)?|around|roughly|estimated|estimate)\b", lowered)
        else "exact"
    )
    header_unit = _header_scale_from_quote(quote)
    candidates = []
    for number in numbers:
        before, after = quote[:number.start()], quote[number.end():]
        unit_match = re.match(
            r"\s*\+?\s*(?:/\s*-\s*)?(?:[A-Za-z]{1,2}\s+)?" + unit_pattern + r"\b",
            after, re.I,
        )
        currency_match = re.search(currency_pattern + r"\s*$", before, re.I)
        if currency_match is None:
            tail = after[unit_match.end():] if unit_match else after
            currency_match = re.match(r"\s*" + currency_pattern + r"(?!\w)", tail, re.I)
        has_currency = currency_match is not None
        has_scale = unit_match is not None
        has_slash_amount = bool(re.match(r"\s*/\s*-", after))
        amount = _numeric_token_value(number[0])
        if not (has_currency or has_scale or has_slash_amount):
            # Undecorated grouped or decimal figures under a single table header take the header scale.
            if (
                header_unit is not None and re.search(r"[.,]", number[0])
                and not re.match(r"\s*(?:days?|months?|years?|MW|MWh|MVA|GW|kW|%)\b", after, re.I)
            ):
                candidates.append((amount, header_unit, "INR", qualifier))
            continue
        if unit_match is None and re.match(r"\s*(?:MW|MWh|MVA|GW|kW|%)\b", after, re.I):
            continue
        currency = _currency_from_quote(currency_match.group(1)) if currency_match else None
        unit = _unit_from_quote(unit_match.group(1)) if unit_match else "unit"
        if (unit or "unit") == "unit" and amount < 1e5:
            # Scale in words, e.g. '(Rupees Six Hundred Sixty Crore and Seventy-Nine Lakhs only)'.
            words = re.match(r"\s*(?:/\s*-\s*)?\(\s*(?:Rupees|Rs\.?|INR)(?!\w)[^)]*\)", after, re.I)
            scales = [
                _UNIT_ALIASES.get(word.lower(), word.lower())
                for word in re.findall(r"\b(crores?|lakhs?|lacs?|thousand)\b", words.group(0), re.I)
            ] if words else []
            if scales:
                scale = max(scales, key=lambda item: _SCALE_RANK.get(item, 0))
                if amount < UNIT_MULTIPLIER[scale]:
                    unit = scale
        candidates.append((amount, unit or "unit", currency, qualifier))
    return candidates


def _amount_from_quote(quote: str) -> tuple[float, str, str | None, str | None] | None:
    """Extract a single monetary candidate while tolerating number punctuation and separate metadata."""
    candidates = _amount_candidates_from_quote(quote)
    return candidates[0] if len(candidates) == 1 else None


def _numeric_hint_passages(evidence: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return bounded, deduplicated monetary and duration passages as verification clues."""
    amount_signal = re.compile(
        r"(?i)\b(?:order|contract|project|estimated|aggregate|total|consideration)\s+"
        r"(?:value|price|amount|worth)\b|\b(?:INR|USD|EUR|GBP|AED|OMR|SGD|SAR|JPY|AUD|CAD|CHF|CNY)\b|"
        r"₹|\bRs\.?|\$|€|£|\b(?:crores?|cr|lakhs?|lacs?|lac|million|mn|mln|billion|bn|thousand)\b"
    )
    amount_number = re.compile(r"(?<!\d)\d+(?:,\d+)*(?:\.\d+)?")
    duration_pattern = re.compile(r"(?i)(?<![\d.])\d+(?:\.\d+)?\s*(?:days?|weeks?|months?|years?)\b")
    amount_hints: list[str] = []
    duration_hints: list[str] = []
    for row in evidence:
        text = _normalise_quote_text(row["text"])
        for match in amount_number.finditer(text):
            start, end = max(0, match.start() - 90), min(len(text), match.end() + 90)
            snippet = text[start:end]
            if amount_signal.search(snippet):
                hint = f"[{row['node_id']} p.{row['page']}] …{snippet}…"
                if hint not in amount_hints:
                    amount_hints.append(hint)
        for match in duration_pattern.finditer(text):
            start, end = max(0, match.start() - 70), min(len(text), match.end() + 70)
            hint = f"[{row['node_id']} p.{row['page']}] …{text[start:end]}…"
            if hint not in duration_hints:
                duration_hints.append(hint)
    return {"amount": amount_hints[:8], "duration": duration_hints[:8]}


def _format_numeric_hint_passages(passages: dict[str, list[str]]) -> str:
    sections = []
    if passages["amount"]:
        sections.append("Possible monetary passages (regex hints; verify and extract currency/scale separately):\n" + "\n".join(passages["amount"]))
    if passages["duration"]:
        sections.append("Possible time-period passages (regex hints; distinguish execution/delivery from warranty or contract tenure):\n" + "\n".join(passages["duration"]))
    return "\n\n".join(sections)


def _numeric_extraction_hints(evidence: list[dict[str, Any]]) -> str:
    return _format_numeric_hint_passages(_numeric_hint_passages(evidence))


def _duration_from_quote(quote: str) -> tuple[float, str] | None:
    if not re.search(r"\b(?:execut\w*|complet\w*|deliver\w*|from (?:the )?(?:letter of intent|letter of award|purchase order))\b", quote, re.I):
        return None
    if re.search(r"\b(?:maintenance|warranty|tenure|service term|contract period|PPA|O&M)\b", quote, re.I):
        return None
    durations = re.findall(r"(?<![\d.])\b(\d+(?:\.\d+)?)(?:\s*\([a-z -]+\))?\s*(day|week|month|year)s?\b", quote, re.I)
    if len(durations) != 1 or re.search(r"\b\d+(?:\.\d+)?\s*(?:to|[-–])\s*\d", quote, re.I):
        return None
    value, unit = durations[0]
    return float(value), unit.lower() + "s"


def _invalid_citations(prediction: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in prediction["citations"] if not row["valid"]]


def _model_response_telemetry(
    model: str, payload: dict[str, Any], elapsed_seconds: float
) -> dict[str, Any]:
    """Capture backend usage immediately, including responses rejected during validation."""
    return {
        "model": model,
        "done_reason": payload.get("done_reason"),
        "response_received": True,
        "structured_response_valid": False,
        "latency_seconds": elapsed_seconds,
        "prompt_eval_count": payload.get("prompt_eval_count", 0) or 0,
        "eval_count": payload.get("eval_count", 0) or 0,
        "model_total_seconds": (
            payload["total_duration"] / 1e9 if payload.get("total_duration") is not None else None
        ),
        "model_load_seconds": (
            payload["load_duration"] / 1e9 if payload.get("load_duration") is not None else None
        ),
        "model_prompt_eval_seconds": (
            payload["prompt_eval_duration"] / 1e9
            if payload.get("prompt_eval_duration") is not None else None
        ),
        "model_eval_seconds": (
            payload["eval_duration"] / 1e9 if payload.get("eval_duration") is not None else None
        ),
    }


def aggregate_model_response_telemetry(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate response usage while keeping unavailable backend timings as null."""
    telemetry: dict[str, Any] = {}
    for key in (
        "latency_seconds", "prompt_eval_count", "eval_count", "model_total_seconds",
        "model_load_seconds", "model_prompt_eval_seconds", "model_eval_seconds",
    ):
        values = [float(record[key]) for record in records if record.get(key) is not None]
        telemetry[key] = sum(values) if values else (0 if key in {"prompt_eval_count", "eval_count"} else None)
    prompt_seconds = telemetry["model_prompt_eval_seconds"]
    generation_seconds = telemetry["model_eval_seconds"]
    telemetry.update({
        "model_response_count": len(records),
        "successful_model_call_count": sum(bool(record.get("structured_response_valid")) for record in records),
        "invalid_structured_response_count": sum(
            not bool(record.get("structured_response_valid")) for record in records
        ),
        "model_response_records": records,
        "prompt_tokens_per_second": (
            telemetry["prompt_eval_count"] / prompt_seconds if prompt_seconds and prompt_seconds > 0 else None
        ),
        "generated_tokens_per_second": (
            telemetry["eval_count"] / generation_seconds
            if generation_seconds and generation_seconds > 0 else None
        ),
    })
    return telemetry


def _generate_structured_response(
    system_prompt: str,
    user_prompt: str,
    response_schema: dict[str, Any],
    model: str,
    base_url: str,
    num_ctx: int,
) -> tuple[str, dict[str, Any], str]:
    """Call the configured backend for any JSON task and return its text and telemetry."""
    if config.INFERENCE_BACKEND == "transformers":
        from graphdb_pipeline.inference import generate_json

        generated = generate_json(system_prompt, user_prompt, response_schema)
        payload = {
            **generated,
            "total_duration": int(generated["latency_seconds"] * 1e9),
            "load_duration": 0,
            "prompt_eval_duration": 0,
            "eval_duration": int(generated["latency_seconds"] * 1e9),
        }
        return generated["content"], payload, generated["model"]

    if config.INFERENCE_BACKEND == "llama.cpp":
        from graphdb_pipeline.llama_cpp_client import chat_json

        content, payload = chat_json(base_url, model, system_prompt, user_prompt, response_schema)
        return content, payload, model

    is_custom_hf_gemma4 = (
        (model.startswith("hf.co/") and "gemma-4" in model.lower())
        or model.split(":", 1)[0] == "gemma4-e4b-draft"
    )
    effective_num_ctx = min(num_ctx, 32768) if is_custom_hf_gemma4 else num_ctx
    schema_hint = (
        "Return only one valid JSON object matching this schema, with no markdown or extra keys:\n"
        + json.dumps(response_schema, separators=(",", ":"))
    )
    chat_payload = {
        "model": model,
        "stream": False,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "format": "json" if is_custom_hf_gemma4 else response_schema,
        "options": {
            "temperature": 0,
            "num_ctx": effective_num_ctx,
            "num_predict": getattr(config, "MAX_GENERATION_TOKENS", 2400),
        },
        "messages": [
            {
                "role": "system",
                "content": f"{system_prompt}\n\n{schema_hint}" if is_custom_hf_gemma4 else system_prompt,
            },
            {"role": "user", "content": user_prompt},
        ],
    }
    if _is_hf_qwen35(model) or not model.startswith("hf.co/"):
        chat_payload["think"] = False
    try:
        response = requests.post(
            f"{base_url.rstrip('/')}/api/chat",
            json=chat_payload,
            timeout=config.OLLAMA_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        log_tail = _tail_ollama_log()
        raise RuntimeError(
            f"Ollama /api/chat request failed: {exc}\n--- Ollama log tail ---\n{log_tail}"
        ) from exc
    if not response.ok:
        details = response.text.strip()
        log_tail = _tail_ollama_log()
        raise RuntimeError(
            f"Ollama /api/chat failed with HTTP {response.status_code}: {details[-4000:]}\n"
            f"--- Ollama log tail ---\n{log_tail}"
        )
    payload = response.json()
    return payload.get("message", {}).get("content", ""), payload, model



def _classify_once(
    document: dict[str, str],
    evidence: list[dict[str, Any]],
    model: str = config.OLLAMA_MODEL,
    base_url: str = config.OLLAMA_BASE_URL,
    num_ctx: int = 32768,
    retry_note: str | None = None,
    prompt_mode: str = "extract",
    telemetry_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run one model attempt for an order decision and verify its field-level quotes."""
    if model is None:
        model = config.OLLAMA_MODEL
    if base_url is None:
        base_url = config.OLLAMA_BASE_URL
    evidence = _limit_evidence_chars(
        evidence, getattr(config, "MAX_EVIDENCE_CHARS_PER_CALL", 18000)
    )
    if not evidence:
        raise ValueError(f"No filing evidence retrieved for {document['symbol']} {document['seq_id']}")

    context = "\n\n".join(
        f"[{row['node_id']}] {row['label']} | {row['symbol']} filing {row['seq_id']} "
        f"page {row['page']}: {row['text']}"
        for row in evidence
    )
    source_ids = [row["node_id"] for row in evidence]
    response_schema = {
        "type": "object",
        "properties": {
            "role": {"type": "string", "enum": sorted(ORDER_ROLES)},
            "stage": {"type": "string", "enum": sorted(ORDER_STAGES)},
            "event": {"type": "string", "enum": sorted(ORDER_EVENTS)},
            "binding_status": {"type": "string", "enum": sorted(ORDER_BINDING_STATUSES)},
            "stage_conditions": {"type": ["string", "null"]},
            # Preserve the printed amount and scale; INR conversion is retained only for legacy metrics.
            "order_amount": {"type": ["number", "null"]},
            "amount_qualifier": {"type": ["string", "null"], "enum": [
                None, "exact", "approximate", "lower_bound", "upper_bound", "range", "other",
            ]},
            "amount_unit": {"type": ["string", "null"], "enum": [None, *AMOUNT_UNITS]},
            "currency_code": {"type": ["string", "null"], "enum": [None, *CURRENCY_CODES]},
            "duration_value": {"type": ["number", "null"]},
            "duration_unit": {"type": ["string", "null"], "enum": [None, *DURATION_UNITS]},
            "currency": {"type": ["string", "null"]},
            "unit_price": {"type": ["string", "null"]},
            "order_quantity": {"type": ["string", "null"]},
            "capacity": {"type": ["string", "null"]},
            "contract_period": {"type": ["string", "null"]},
            "decision_note": {"type": "string"},
            "evidence": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string", "enum": sorted(EVIDENCE_FIELDS)},
                        "source_node_id": {"type": "string", "enum": source_ids},
                        "verbatim_quote": {"type": "string"},
                    },
                    "required": ["field", "source_node_id", "verbatim_quote"],
                    "additionalProperties": False,
                },
            },
        },
        "required": [
            "role", "stage", "event", "binding_status", "stage_conditions", "order_amount", "amount_qualifier", "amount_unit", "currency_code",
            "duration_value", "duration_unit", "currency", "unit_price", "order_quantity",
            "capacity", "contract_period", "decision_note", "evidence",
        ],
        "additionalProperties": False,
    }
    experimental = config.EXPERIMENTAL_AWARD_EXTRACTION
    if not experimental:
        for field in ("binding_status", "stage_conditions"):
            del response_schema["properties"][field]
            response_schema["required"].remove(field)
    system_prompt = (
        "Classify one exchange filing for the listed company named in the input. Use only the "
                "supplied passages and return only the requested JSON. Keep decision_note to one concise "
                "factual sentence of at most 20 words; do not include chain-of-thought or analysis. Return "
                "the required event citation and at most three additional field-specific citations. "
        + (
                "event=new_order when the listed company receives work, and role=receives_work only for that direction. "
                "A keywords (LoA, award/receipt, work order, purchase order, bagged order/contract, order win) are high-priority "
                "review cues, not proof without role context. B keywords (LOI, L1/lowest bidder, concession agreement, PPA) "
                "require the actual milestone to be stated; L1/tender is not a confirmed award. C sector terms (EPC, supply, "
                "procurement, MoD, managed services, multi-year deal) qualify only with an explicit incoming award, securing, "
                "or signing event. Use stage for the milestone, binding_status for confirmed/pending/conditional/unknown, "
                "and stage_conditions for concise material conditions explicitly stated in the filing; use not_applicable "
                "for non-orders and null conditions when none are stated. Do not treat court, tax, regulatory, "
                "buyer-side purchase, supplier award, or an order-book update as a new incoming order. Use "
                "not_applicable only for non-orders. Use results_or_order_book for a results "
            if experimental else
                "event=new_order when the company "
                "receives/is awarded an order or contract, including L1/lowest-bidder, empanelment, and "
                "PPA cases; use stage to show award maturity. For a new_order, use other if its maturity does not fit a listed stage; use not_applicable only for non-orders. Use results_or_order_book for a results "
        )
        + "release or periodic order-book update; use other for buyer/awarder transactions, partner "
        "awards, cancellations, progress/completion of an earlier award, or no qualifying order. "
        "role distinguishes receives_work, awards_work, and neither. Do NOT convert or multiply any number. "
        "Extract the explicitly stated order or contract value independently of event, role, and stage, "
        "including earlier awards and buyer-side contracts. Do not substitute aggregate order-book, "
        "revenue, budget, or unrelated figures. When a single monetary figure is stated, return it as "
        "a number even if it is approximate, a bound, or otherwise qualified. "
        + (
            "A verbatim_quote, if supplied, is only the source wording, while order_amount is the separate numeric "
            "amount. Amount citations are optional; prioritize capturing the printed amount, source currency, scale and qualifier. "
            if experimental else
            "Cite the amount separately; a verbatim_quote is only the source wording, while order_amount is the separate numeric amount. "
        )
        + "Preserve the numeric value without rounding or inventing precision; trailing zeros are "
        "formatting only (87.1 and 87.10 are the same value). The result display standardizes reported "
        "amounts to two decimal places. order_amount = the number exactly as printed next to the order value "
        "(remove thousands separators only). amount_unit = the scale word printed with it (crore, lakh, "
        "million, billion, thousand), or 'unit' when the number is printed in full. currency_code = the ISO "
        "code of the currency of that amount. duration_value and duration_unit = the primary execution or "
        "completion period exactly as printed (120 days -> 120 and days; 3.5 years -> 3.5 and years). "
        "For a single stated order value, extract the printed number without inferring an exact value. "
        "Set amount_qualifier to exact for an unqualified figure, approximate for 'approximately' or 'estimated', "
        "lower_bound for 'exceeding' or 'at least', upper_bound for 'up to', or other for a different qualifier. "
        "Use range with a null order_amount for a range without a single stated figure, and null when no monetary "
        "order value is disclosed. "
        + ("Preserve the source wording in the decision note; an amount citation is optional. " if experimental else
           "Preserve the source wording in the decision note and any amount citation. ")
        + "Return null for amount or duration when there is a range, an estimate band with no single figure, "
        "capacity, tariff, O&M, warranty or PPA tenure, or a calendar date. Do not use an unstated total. "
        "Do not infer missing values. Add an evidence citation with field='event' containing an exact source quote "
        + (
        "that supports the event label, even for other or results_or_order_book. Cite the filing's positive "
        "description of what happened (for example, a director appointment or consolidated order-book update), "
        "not a sentence you wrote saying it is not a new order. Put this citation first; a decision_note "
        "citation does not replace it. Use a short contiguous excerpt rather than paraphrasing or joining lines "
        "that are not adjacent in the source. Quotes for the other fields are optional. "
        if experimental else
        "that supports the event label. A decision_note citation does not replace the required event citation. "
        "Quotes for the other fields are optional. "
        )
        + "For a new_order only, give currency, unit_price, and order_quantity as stated, or null. "
        "order_quantity is a count of units ordered (for example 2 units or 500 nos), never a project "
        "description or capacity; return null if no count is stated. "
        "Keep these categories apart: order_amount is only the explicitly stated order amount; capacity is plant, "
        "supply or installed capacity (for example MW or MVA) and is never an order value; contract_period is the "
        "stated tenure of the contract, PPA, O&M or warranty and is never duration_value; duration_value is only "
        "the time to deliver or complete the order. Give capacity and contract_period as stated, or null. "
        "Classify each period by what the filing says happens during it, not by its number, unit, or a keyword alone. "
        "Execution cues include 'to be executed', 'delivery within', 'completion within', 'execution timeline', "
        "and 'time period by which the order is to be executed'. Tenure cues include 'for a period of', "
        "'contract period', 'PPA', 'O&M', 'maintenance', and 'warranty'; use context to decide what the period "
        "describes. A period for ongoing service, maintenance, warranty, or power purchase is contract_period, "
        "not execution duration. If only tenure is stated, duration_value and duration_unit must be null. "
        "Determine event and role from the direction of work involving the listed company, not from keywords "
        "such as 'order', 'purchase order', or 'LOA'. Ask whether the listed company receives the work or instead "
        "buys from, or awards work to, another party. Apply this role-based rule even when the filing wording "
        "does not resemble an example. If the filing does not establish a qualifying incoming order, do not label "
        "it new_order; use other and explain the uncertainty in decision_note rather than guessing. "
        "Examples (invented companies, for format only):\n"
        "Example A, Zentra Infra Ltd: \"Order value Approximately INR 725.33 Cr. (Incl. Taxes)\" -> "
        "order_amount 725.33, amount_qualifier approximate, amount_unit crore, currency_code INR.\n"
        "Example B, Miro Steel Works Ltd: \"Estimated Contract Value - Rs. 3,26,88,550/- ... Time period 3 Months\" -> "
        "order_amount 32688550, amount_qualifier approximate, amount_unit unit, currency_code INR, duration_value 3, duration_unit months.\n"
        "Example C, Halvex Systems Inc: \"USD 11 million ... to be completed within 120 days\" -> "
        "order_amount 11, amount_qualifier exact, amount_unit million, currency_code USD, duration_value 120, duration_unit days.\n"
        "Example D, Luma Rail Ltd: \"Estimated contract value exceeding Rs. 240 Crore\" -> "
        "order_amount 240, amount_qualifier lower_bound, amount_unit crore, currency_code INR; "
        "note that the value exceeds Rs. 240 crore.\n"
        "Example E, Nivara Systems Ltd: \"Nivara placed purchase orders on Orion Supplies for 500 laptops\" -> "
        "event other, role awards_work: Nivara is buying from the supplier, not receiving an order.\n"
        "Example F, Nivara Systems Ltd: \"Nivara awarded an LOA to Kestrel Services to perform maintenance\" -> "
        "event other, role awards_work: Nivara is awarding work to the contractor, not receiving it.\n"
        "Example G, Nivara Systems Ltd: \"Nivara received a purchase order from Orion Supplies for 500 laptops\" -> "
        "event new_order, role receives_work: Nivara is the seller receiving the customer's order.\n"
        "Example H, Aster Build Ltd: \"The road works are to be completed within 18 months; "
        "the contractor will maintain the road for 5 years after completion\" -> "
        "duration_value 18, duration_unit months, contract_period '5 years'. The 18 months is the "
        "delivery/completion deadline; the 5 years is ongoing maintenance tenure.\n"
        "Example I, Aster Build Ltd: \"The PPA is for a period of 25 years\" with no stated "
        "construction or commissioning deadline -> duration_value null, duration_unit null, "
        "contract_period '25 years'. Do not copy the PPA tenure into execution duration.\n"
        "Example J, Aster Build Ltd: \"The order is to be executed within the next 35 months\" -> "
        "duration_value 35, duration_unit months, contract_period null if no separate tenure is stated.\n"
        "If a differently worded filing does not match these examples, apply the same direction-of-work test; "
        "if the listed company's role remains unclear from the supplied evidence, use event other, role neither, "
        "and state what is unclear in decision_note.\n"
        "Do not mix filings."
    )
    system_prompt += (
       " Regex-located amount and duration snippets are hints only: verify them in the filing and choose the figure "
       "that represents the relevant order value and execution/delivery period. Extract currency (for example Rs./₹ = INR) "
       "separately from denomination/scale (unit, lakh, crore, million, etc.); Rs. is not a scale. Keep execution time "
       "distinct from contract tenure, warranty, and maintenance. When source text lists component and aggregate amounts, "
       "use the explicitly stated aggregate for the whole order if it is clearly identified; do not calculate a total or "
       "combine unrelated amounts yourself. Do not convert amounts; preserve the source number, currency, and scale "
       "for downstream conversion."
    )
    numeric_hint_passages = _numeric_hint_passages(evidence)
    numeric_hints = _format_numeric_hint_passages(numeric_hint_passages)
    user_prompt = (
        f"Listed company: {document['symbol']}\nFiling ID: {document['seq_id']}\n\n"
        + (f"Regex-located numeric hints (clues only; verify against the evidence and do not treat as conclusions):\n{numeric_hints}\n\n" if numeric_hints else "")
        + f"Evidence passages:\n{context}\n\n"
        f"Return event, role, stage, {'binding_status, stage_conditions, ' if experimental else ''}"
        "order_amount, amount_qualifier, amount_unit, currency_code, duration_value, duration_unit, currency, unit_price, order_quantity, capacity, contract_period, decision_note, and "
        "evidence citations. Use evidence.field values event, role, stage, order_amount, amount_qualifier, duration, "
        "currency, unit_price, order_quantity, capacity, contract_period, or decision_note. Each citation quote must exactly match its node."
        + (f"\n\n{retry_note}" if retry_note else "")
    )
    if prompt_mode == "independent":
        system_prompt += (
            " You are the independent second extractor: derive every field afresh from the filing rather "
            "than assuming another answer is correct. Give particular attention to who is buying versus "
            "who receives work, the reported amount and qualifier, and execution time versus contract tenure."
        )
    elif prompt_mode == "adjudicate":
        system_prompt += (
            " You are the final evidence adjudicator. Re-check each disputed field against the supplied "
            "filing passages and candidate answers. Accept neither candidate without direct support; "
            "prefer an exact source quote, preserve reported units and qualifiers, and leave unsupported "
            "fields null."
        )
    started = time.perf_counter()
    content, payload, model = _generate_structured_response(
        system_prompt, user_prompt, response_schema, model, base_url, num_ctx
    )
    response_record = _model_response_telemetry(model, payload, time.perf_counter() - started)
    response_record["call_kind"] = {
        "extract": "initial_extraction",
        "independent": "independent_verification",
        "adjudicate": "react_adjudication",
    }.get(prompt_mode, prompt_mode)
    response_record["evidence_nodes"] = len(evidence)
    response_record["evidence_chars"] = len(context)
    response_record["prompt_chars"] = len(system_prompt) + len(user_prompt)
    if telemetry_records is not None:
        telemetry_records.append(response_record)
    response_details = (
        f"model={model}, done_reason={payload.get('done_reason', 'unknown')}, "
        f"prompt_tokens={payload.get('prompt_eval_count', 'unknown')}, "
        f"generated_tokens={payload.get('eval_count', 'unknown')}"
    )
    filing = f"{document['symbol']} {document['seq_id']}"
    if not isinstance(content, str) or not content.strip():
        raise ValueError(f"Model returned no answer for {filing} ({response_details})")
    cleaned_content = content.strip()
    if cleaned_content.startswith("```"):
        cleaned_content = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned_content, flags=re.IGNORECASE).strip()
    try:
        result = json.loads(cleaned_content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Model returned invalid JSON for {filing} ({response_details}): {exc}") from exc
    raw_model_numeric = {
        field: result.get(field)
        for field in ("order_amount", "amount_unit", "currency_code", "amount_qualifier", "duration_value", "duration_unit")
    } if isinstance(result, dict) else {}
    required = set(response_schema["required"])
    if isinstance(result, dict):
        result.setdefault("amount_qualifier", None)
        if experimental:
            result.setdefault("binding_status", "unknown")
            result.setdefault("stage_conditions", None)
    if not isinstance(result, dict) or set(result) != required:
        raise ValueError(f"Model returned an invalid structured result: {result!r}")
    if (
        result["event"] not in ORDER_EVENTS or result["role"] not in ORDER_ROLES
        or result["stage"] not in ORDER_STAGES
        or (experimental and result["binding_status"] not in ORDER_BINDING_STATUSES)
    ):
        raise ValueError(f"Model returned an unsupported event, role, stage, or binding status: {result!r}")
    if result.get("stage_conditions") is not None and not isinstance(result["stage_conditions"], str):
        raise ValueError(f"Model returned invalid stage conditions: {result!r}")
    if not isinstance(result["decision_note"], str) or not isinstance(result["evidence"], list):
        raise ValueError(f"Model returned invalid note or evidence fields: {result!r}")
    for field in ("order_amount", "duration_value"):
        value = result[field]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0
        ):
            raise ValueError(f"Model returned an invalid {field}: {value!r}")
    for field, allowed in (("amount_unit", AMOUNT_UNITS), ("currency_code", CURRENCY_CODES), ("duration_unit", DURATION_UNITS)):
        value = result[field]
        if isinstance(value, str):
            value = value.strip().lower()
            if field == "amount_unit":
                value = _UNIT_ALIASES.get(value, value)
            elif field == "currency_code" and value != "other":
                value = value.upper()
            elif field == "duration_unit" and f"{value}s" in allowed:
                value = f"{value}s"
            result[field] = value
        if value is not None and value not in allowed:
            raise ValueError(f"Model returned an invalid {field}: {result[field]!r}")

    qualifier = result["amount_qualifier"]
    if qualifier not in response_schema["properties"]["amount_qualifier"]["enum"]:
        result["amount_qualifier"] = "other" if result["order_amount"] is not None else None
    for field in ("currency", "unit_price", "order_quantity", "capacity", "contract_period"):
        if result[field] is not None and not isinstance(result[field], str):
            raise ValueError(f"Model returned an invalid {field}: {result[field]!r}")

    evidence_by_id = {row["node_id"]: row for row in evidence}
    citations = []
    for citation in result["evidence"]:
        if not isinstance(citation, dict) or set(citation) != {
            "field", "source_node_id", "verbatim_quote"
        }:
            raise ValueError(f"Model returned a malformed evidence citation: {citation!r}")
        field, node_id, quote = (
            citation["field"], citation["source_node_id"], citation["verbatim_quote"]
        )
        if field not in EVIDENCE_FIELDS or not isinstance(node_id, str) or not isinstance(quote, str):
            raise ValueError(f"Model returned invalid evidence citation fields: {citation!r}")
        source = evidence_by_id.get(node_id)
        citations.append({
            **citation,
            "valid": bool(source and _quote_in_text(quote, source["text"])),
            "symbol": source["symbol"] if source else document["symbol"],
            "seq_id": source["seq_id"] if source else document["seq_id"],
            "page": source["page"] if source else None,
        })

    if result["event"] == "new_order" and result["role"] in {"awards_work", "neither"}:
        result["event"] = "other"
        result["stage"] = "not_applicable"

    amount_rows = [row for row in citations if row["valid"] and row["field"] in {
        "order_amount", "value_inr", "amount_qualifier", "amount_unit", "currency_code",
    }]
    amount_quotes = [row["verbatim_quote"] for row in amount_rows]
    quoted_currencies = {
        currency for row in amount_rows
        if (currency := _currency_from_quote(row["verbatim_quote"])) is not None
    }
    quoted_units = {
        unit for row in amount_rows
        if (unit := _unit_from_quote(row["verbatim_quote"])) is not None
    }
    if len(quoted_currencies) == 1:
        result["currency_code"] = quoted_currencies.pop()
    if len(quoted_units) == 1:
        result["amount_unit"] = quoted_units.pop()
    if (
        result["order_amount"] is not None
        and result["order_amount"] >= 1e7
        and result["amount_unit"] in {"lakh", "crore"}
    ):
        explicit_scale = any(
            (amount := _amount_from_quote(row["verbatim_quote"])) is not None
            and amount[0] == result["order_amount"]
            and amount[1] in {"lakh", "crore"}
            for row in citations if row["valid"]
        )
        if not explicit_scale:
            result["amount_unit"] = "unit"
    amount_check = None
    if result["amount_qualifier"] != "range":
        quoted = {amount for quote in amount_quotes if (amount := _amount_from_quote(quote)) is not None}
        if not quoted:
            number_quotes = [
                amount for row in amount_rows if row["field"] == "order_amount"
                if (amount := _single_number_from_quote(row["verbatim_quote"])) is not None
            ]
            if len(number_quotes) == 1:
                number = number_quotes[0]
                quoted = {(number, result["amount_unit"] or "unit", result["currency_code"], result["amount_qualifier"] or "exact")}
        if len(quoted) == 1:
            amount, unit, currency, qualifier = quoted.pop()
            result.update(order_amount=amount, amount_unit=unit, currency_code=currency or result["currency_code"],
                          amount_qualifier=result["amount_qualifier"] or qualifier)
            amount_check = "found"
        elif result["order_amount"] is not None:
            # Without a decisive quote, confirm the structured number next to a monetary marker.
            expected = result["order_amount"], result["amount_unit"] or "unit", result["currency_code"]
            candidates = set(quoted)
            for text in [*amount_quotes, *(_normalise_quote_text(row["text"]) for row in evidence)]:
                candidates.update(_amount_candidates_from_quote(text))
            event_amounts = [
                amount for row in citations if row["valid"] and row["field"] == "event"
                and (amount := _amount_from_quote(row["verbatim_quote"])) is not None
            ]
            if (
                any((amount, unit, currency or expected[2]) == expected for amount, unit, currency, _ in candidates)
                or any(amount[:3] == expected for amount in event_amounts)
            ):
                amount_check = "found"
            else:
                amount_check = "unverified_monetary_amount"

    if experimental and not any(row["field"] == "event" and row["valid"] for row in citations):
        recovered_event = _recover_event_citation(result["event"], result["role"], document, evidence)
        if recovered_event is not None:
            citations.append(recovered_event)

    valid_fields = {_CITATION_ALIASES.get(row["field"], row["field"]) for row in citations if row["valid"]}
    uncited_claims = [] if "event" in valid_fields else ["event"]
    status = "ok"
    if "event" not in valid_fields:
        status = "needs_review"

    evidence_texts = [row["text"] for row in evidence]
    fx = convert_amount_to_inr(
        result["order_amount"] if amount_check == "found" else None,
        result["amount_unit"],
        result["currency_code"],
        document.get("filing_date"),
    )
    value_inr = fx["value_inr"]
    execution_months = None
    duration_check = None
    if result["event"] != "new_order":
        for field in ("duration_value", "duration_unit", "currency", "unit_price", "order_quantity"):
            result[field] = None
    else:
        duration_quotes = [row["verbatim_quote"] for row in citations if row["valid"] and row["field"] in {
            "duration", "execution_months",
        }]
        quoted_durations = {duration for quote in duration_quotes if (duration := _duration_from_quote(quote)) is not None}
        if len(quoted_durations) == 1:
            result["duration_value"], result["duration_unit"] = quoted_durations.pop()
            duration_check = "found"
        elif result["duration_value"] is not None:
            duration_check = "found" if _number_in_evidence(result["duration_value"], evidence_texts) else "number_not_in_text"
        if duration_check != "found" and duration_quotes:
            duration_check = "unresolved_duration_quote"
        execution_months = convert_duration_to_months(
            result["duration_value"] if duration_check == "found" else None,
            result["duration_unit"],
        )

    stage_warning = None
    if result["event"] == "new_order" and result["stage"] == "not_applicable":
        stage_warning = "new_order has no applicable award-stage label"
    elif result["event"] != "new_order" and result["stage"] != "not_applicable":
        stage_warning = "non-order event has an award-stage label"

    response_record["structured_response_valid"] = True
    return {
        "filing_id": document["filing_id"],
        "split": document["split"],
        "seq_id": document["seq_id"],
        "symbol": document["symbol"],
        "status": status,
        "event": result["event"],
        "retention_event": result["event"],
        "uncited_claims": uncited_claims,
        "role": result["role"],
        "stage": result["stage"],
        **({"binding_status": result["binding_status"], "stage_conditions": result["stage_conditions"]}
           if experimental else {}),
        "stage_warning": stage_warning,
        "value_inr": value_inr,
        "execution_months": execution_months,
        "order_amount": result["order_amount"],
        "amount_qualifier": result["amount_qualifier"],
        "amount_unit": result["amount_unit"],
        "currency_code": result["currency_code"],
        "duration_value": result["duration_value"],
        "duration_unit": result["duration_unit"],
        "fx_rate": fx["fx_rate"],
        "fx_date": fx["fx_date"],
        "fx_status": fx["status"],
        "amount_check": amount_check,
        "duration_check": duration_check,
        "numeric_diagnostics": {
            "regex_hints": numeric_hint_passages,
            "model_output": raw_model_numeric,
            "postprocessed": {
                "order_amount": result["order_amount"],
                "amount_unit": result["amount_unit"],
                "currency_code": result["currency_code"],
                "amount_qualifier": result["amount_qualifier"],
                "duration_value": result["duration_value"],
                "duration_unit": result["duration_unit"],
                "value_inr": value_inr,
                "execution_months": execution_months,
                "amount_check": amount_check,
                "duration_check": duration_check,
            },
        },
        "currency": result["currency"],
        "unit_price": result["unit_price"],
        "order_quantity": result["order_quantity"],
        "capacity": result["capacity"],
        "contract_period": normalize_contract_period(result["contract_period"]),
        "decision_note": result["decision_note"],
        "citations": citations,
        "telemetry": {
            "model": model,
            "latency_seconds": time.perf_counter() - started,
            "prompt_eval_count": payload.get("prompt_eval_count", 0),
            "eval_count": payload.get("eval_count", 0),
            "evidence_nodes": len(evidence),
            "evidence_chars": len(context),
            "citations_valid": sum(row["valid"] for row in citations),
            "citations_invalid": sum(not row["valid"] for row in citations),
            "model_total_seconds": (
                payload["total_duration"] / 1e9 if payload.get("total_duration") is not None else None
            ),
            "model_load_seconds": (
                payload["load_duration"] / 1e9 if payload.get("load_duration") is not None else None
            ),
            "model_prompt_eval_seconds": (
                payload["prompt_eval_duration"] / 1e9
                if payload.get("prompt_eval_duration") is not None else None
            ),
            "model_eval_seconds": (
                payload["eval_duration"] / 1e9 if payload.get("eval_duration") is not None else None
            ),
        },
    }


_ENSEMBLE_FIELDS = (
    "event", "role", "stage", "order_amount", "amount_qualifier", "amount_unit",
    "currency_code", "duration_value", "duration_unit", "currency", "unit_price",
    "order_quantity", "capacity", "contract_period",
)

_REACT_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "terms": {
            "type": "array", "items": {"type": "string"}, "maxItems": 4,
        },
        "fields": {
            "type": "array",
            "items": {"type": "string", "enum": list(_ENSEMBLE_FIELDS)},
            "maxItems": len(_ENSEMBLE_FIELDS),
        },
    },
    "required": ["terms", "fields"],
    "additionalProperties": False,
}

_REACT_FIELD_TERMS = {
    "event": ["order received", "purchase order", "contract awarded"],
    "role": ["placed by", "awarded to", "received from"],
    "stage": ["letter of award", "letter of acceptance", "L1", "contract signed"],
    "order_amount": ["order value", "contract value", "consideration"],
    "amount_qualifier": ["approximately", "estimated", "exceeding", "up to"],
    "amount_unit": ["crore", "lakh", "million", "billion"],
    "currency_code": ["currency", "INR", "USD", "EUR"],
    "duration_value": ["time period", "delivery period", "execution period"],
    "duration_unit": ["days", "weeks", "months", "years"],
    "currency": ["currency", "foreign currency"],
    "unit_price": ["unit price", "per unit"],
    "order_quantity": ["quantity", "units", "nos"],
    "capacity": ["capacity", "MW", "MVA"],
    "contract_period": ["contract period", "tenure", "operational period", "PPA period"],
}


def _candidate_value(candidate: dict[str, Any], field: str) -> Any:
    if field == "event":
        return candidate.get("raw_event", candidate.get("event"))
    return candidate.get(field)


def _field_conflicts(candidates: list[dict[str, Any]]) -> list[str]:
    conflicts = []
    for field in _ENSEMBLE_FIELDS:
        values = []
        for candidate in candidates:
            value = _candidate_value(candidate, field)
            normalized = " ".join(value.casefold().split()) if isinstance(value, str) else value
            if normalized not in values:
                values.append(normalized)
        if len(values) > 1:
            conflicts.append(field)
    return conflicts


def _candidate_quality(candidate: dict[str, Any]) -> tuple[int, int, int, int, int]:
    citations = candidate.get("citations", [])
    valid_event = int(any(row.get("field") == "event" and row.get("valid") for row in citations))
    valid = sum(bool(row.get("valid")) for row in citations)
    invalid = sum(not bool(row.get("valid")) for row in citations)
    populated = sum(_candidate_value(candidate, field) is not None for field in _ENSEMBLE_FIELDS)
    unresolved = len(_unresolved_numeric_fields(candidate))
    return valid_event, -unresolved, valid, -invalid, populated


def _unresolved_numeric_fields(candidate: dict[str, Any]) -> list[str]:
    fields = []
    diagnostics = candidate.get("numeric_diagnostics") or {}
    hints = diagnostics.get("regex_hints") or {}
    new_order = candidate.get("event") == "new_order"

    amount_hints = hints.get("amount", [])
    if candidate.get("amount_check") == "unverified_monetary_amount" or (
        new_order and amount_hints and (
            candidate.get("order_amount") is None or (
                len(amount_hints) > 1
                and not (candidate.get("amount_check") == "found" and candidate.get("order_amount") is not None)
            )
        )
    ):
        fields.append("order_amount")

    duration_hints = hints.get("duration", [])
    if candidate.get("duration_check") in {"unresolved_duration_quote", "number_not_in_text"} or (
        new_order and duration_hints and (
            candidate.get("duration_value") is None or (
                len(duration_hints) > 1
                and not (candidate.get("duration_check") == "found" and candidate.get("duration_value") is not None)
            )
        )
    ):
        fields.append("duration_value")
    return fields


def _plan_react_search(
    document: dict[str, str],
    candidates: list[dict[str, Any]],
    conflicts: list[str],
    model: str,
    base_url: str,
    num_ctx: int,
    telemetry_records: list[dict[str, Any]] | None = None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Ask the model for bounded, filing-local search actions to resolve extraction conflicts."""
    candidate_text = json.dumps([
        {
            field: _candidate_value(candidate, field)
            for field in _ENSEMBLE_FIELDS
        } | {
            "decision_note": candidate.get("decision_note", "")[:700],
            "numeric_hints": (candidate.get("numeric_diagnostics") or {}).get("regex_hints", {}),
        }
        for candidate in candidates
    ], ensure_ascii=False)
    system_prompt = (
        "Plan a targeted evidence search within one supplied company's filing. Use the numeric hint passages "
        "to formulate searches for the exact amount or execution/delivery period, while distinguishing components "
        "from aggregate totals and execution time from tenure. Return only JSON with "
        "up to four short literal search phrases and the disputed fields they could resolve. Do not "
        "answer the filing question, invent evidence, or request external information. Prefer phrases "
        "likely to occur in an exchange disclosure, such as 'time period by which the order is to be "
        "executed', 'placed purchase orders', 'contract period', or 'order value'. Do not reveal "
        "chain-of-thought."
    )
    user_prompt = (
        f"Company: {document['symbol']}; filing: {document['seq_id']}.\n"
        f"Fields that differ between independent extractions: {', '.join(conflicts) or 'event citation'}.\n"
        f"Candidate structured extractions: {candidate_text}\n"
        "Return focused search phrases that could locate the exact source wording for these fields."
    )
    started = time.perf_counter()
    content, payload, _ = _generate_structured_response(
        system_prompt, user_prompt, _REACT_SEARCH_SCHEMA, model, base_url, num_ctx
    )
    response_record = _model_response_telemetry(model, payload, time.perf_counter() - started)
    response_record["call_kind"] = "react_search_planner"
    response_record["prompt_chars"] = len(system_prompt) + len(user_prompt)
    if telemetry_records is not None:
        telemetry_records.append(response_record)
    details = (
        f"model={model}, done_reason={payload.get('done_reason', 'unknown')}, "
        f"prompt_tokens={payload.get('prompt_eval_count', 'unknown')}, "
        f"generated_tokens={payload.get('eval_count', 'unknown')}"
    )
    try:
        plan = json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"React search planner returned invalid JSON ({details}): {exc}") from exc
    if (
        not isinstance(plan, dict)
        or set(plan) != {"terms", "fields"}
        or not isinstance(plan["terms"], list)
        or not isinstance(plan["fields"], list)
        or len(plan["terms"]) > 4
        or len(plan["fields"]) > len(_ENSEMBLE_FIELDS)
        or any(not isinstance(term, str) or not term.strip() for term in plan["terms"])
        or any(field not in _ENSEMBLE_FIELDS for field in plan["fields"])
    ):
        raise ValueError(f"React search planner returned an invalid plan: {plan!r}")
    response_record["structured_response_valid"] = True
    telemetry = {
        "model": model,
        "latency_seconds": time.perf_counter() - started,
        "prompt_eval_count": payload.get("prompt_eval_count", 0),
        "eval_count": payload.get("eval_count", 0),
        "model_total_seconds": (
            payload["total_duration"] / 1e9 if payload.get("total_duration") is not None else None
        ),
        "model_load_seconds": (
            payload["load_duration"] / 1e9 if payload.get("load_duration") is not None else None
        ),
        "model_prompt_eval_seconds": (
            payload["prompt_eval_duration"] / 1e9
            if payload.get("prompt_eval_duration") is not None else None
        ),
        "model_eval_seconds": (
            payload["eval_duration"] / 1e9 if payload.get("eval_duration") is not None else None
        ),
    }
    return [term.strip() for term in plan["terms"]], plan["fields"], telemetry


def _rank_evidence_for_react(
    evidence: list[dict[str, Any]],
    terms: list[str],
    max_nodes: int = 12,
    max_chars: int = 14000,
) -> list[dict[str, Any]]:
    """Select a bounded, same-filing evidence set for the verifier's targeted follow-up."""
    if not evidence:
        return []
    normalized_terms = [term.casefold().strip() for term in terms if term.strip()]
    ranked = sorted(
        evidence,
        key=lambda row: (
            -sum(str(row.get("text", "")).casefold().count(term) for term in normalized_terms),
            int(row.get("page") or 0),
            str(row.get("node_id", "")),
        ),
    )
    selected = []
    used_chars = 0
    for row in ranked:
        text = str(row.get("text") or "")
        if not text or len(text) > max_chars - used_chars:
            continue
        selected.append(row)
        used_chars += len(text)
        if len(selected) >= max_nodes:
            break
    return selected


def _merge_evidence(
    original: list[dict[str, Any]], additional: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    merged = []
    seen = set()
    used_chars = 0
    for row in [*additional, *original]:
        node_id = row.get("node_id")
        text = str(row.get("text") or "")
        if not node_id or node_id in seen or not text or len(text) > config.MAX_EVIDENCE_CHARS_PER_CALL - used_chars:
            continue
        merged.append(row)
        seen.add(node_id)
        used_chars += len(text)
        if len(merged) >= 32:
            break
    return merged


def _limit_evidence_chars(
    evidence: list[dict[str, Any]], max_chars: int | None
) -> list[dict[str, Any]]:
    """Keep prompt evidence within a character budget while covering early passages."""
    if max_chars is None or max_chars <= 0:
        return evidence
    passages = [row for row in evidence if str(row.get("text") or "")]
    if not passages:
        return []
    remaining = max_chars
    passage_count = min(len(passages), 32)
    passage_limit = max(1, (max_chars + passage_count - 1) // passage_count)
    limited = []
    for row in passages[:passage_count]:
        if remaining <= 0:
            break
        text = str(row.get("text") or "")
        snippet = text[:min(len(text), passage_limit, remaining)]
        if snippet:
            limited.append({**row, "text": snippet})
            remaining -= len(snippet)
    return limited


def classify_order_filing(
    document: dict[str, str],
    evidence: list[dict[str, Any]],
    model: str = config.OLLAMA_MODEL,
    base_url: str = config.OLLAMA_BASE_URL,
    num_ctx: int | None = None,
    evidence_retriever: Callable[[list[str]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Ensemble two extractions and use one bounded evidence-search adjudication when they disagree."""
    if num_ctx is None:
        num_ctx = config.RETRIEVAL_NUM_CTX
    if model is None:
        model = config.OLLAMA_MODEL
    if base_url is None:
        base_url = config.OLLAMA_BASE_URL
    model_response_records: list[dict[str, Any]] = []
    try:
        first = _classify_once(
            document, evidence, model=model, base_url=base_url, num_ctx=num_ctx,
            telemetry_records=model_response_records,
        )
    except (ValueError, json.JSONDecodeError, requests.RequestException, RuntimeError) as exc:
        setattr(exc, "model_response_records", model_response_records)
        raise
    candidates = [first]
    attempted_calls = 1
    planner_telemetry = None
    search_terms: list[str] = []
    react_error = None
    ensemble_error = None
    react_retrieval_seconds = 0.0
    react_evidence_nodes = 0
    react_evidence_chars = 0
    react_added_nodes = 0
    extraction_passes = min(
        2, max(1, int(getattr(config, "ENSEMBLE_EXTRACTION_PASSES", 1)))
    )
    if extraction_passes > 1:
        try:
            attempted_calls += 1
            second = _classify_once(
                document, evidence, model=model, base_url=base_url, num_ctx=num_ctx,
                prompt_mode="independent", telemetry_records=model_response_records,
            )
            candidates.append(second)
        except (ValueError, json.JSONDecodeError, requests.RequestException, RuntimeError) as exc:
            ensemble_error = f"{type(exc).__name__}: {exc}"

    conflicts = _field_conflicts(candidates)
    event_quote_missing = any(
        not any(row.get("field") == "event" and row.get("valid") for row in candidate.get("citations", []))
        for candidate in candidates
    )
    unresolved_fields = list(dict.fromkeys(
        field for candidate in candidates for field in _unresolved_numeric_fields(candidate)
    ))
    needs_react = bool(conflicts or unresolved_fields or event_quote_missing or any(_invalid_citations(row) for row in candidates))
    react_count = 0
    if needs_react:
        try:
            attempted_calls += 1
            search_terms, planned_fields, planner_telemetry = _plan_react_search(
                document, candidates, conflicts, model, base_url, num_ctx,
                telemetry_records=model_response_records,
            )
            planned_fields = list(dict.fromkeys([
                *unresolved_fields, *conflicts, *planned_fields, *(["event"] if event_quote_missing else []),
            ]))
            for field in planned_fields:
                search_terms.extend(_REACT_FIELD_TERMS[field])
            search_terms = list(dict.fromkeys(term for term in search_terms if term.strip()))[:12]
            retrieval_started = time.perf_counter()
            try:
                additional = (
                    evidence_retriever(search_terms)
                    if evidence_retriever else _rank_evidence_for_react(evidence, search_terms)
                )
            finally:
                react_retrieval_seconds = time.perf_counter() - retrieval_started
            react_count = 1
            react_evidence_nodes = len(additional)
            react_evidence_chars = sum(len(str(row.get("text") or "")) for row in additional)
            react_added_nodes = len({
                row.get("node_id") for row in additional
                if row.get("node_id") and row.get("node_id") not in {item.get("node_id") for item in evidence}
            })
            react_evidence = _merge_evidence(evidence, additional)
            skip_adjudication = (
                react_added_nodes == 0
                and len(candidates) == 1
                and not event_quote_missing
                and not any(_invalid_citations(row) for row in candidates)
            )
            if react_evidence and not skip_adjudication:
                candidate_summary = json.dumps([
                    {
                        field: _candidate_value(candidate, field)
                        for field in _ENSEMBLE_FIELDS
                    } | {
                        "decision_note": candidate.get("decision_note", "")[:700],
                        "numeric_hints": (candidate.get("numeric_diagnostics") or {}).get("regex_hints", {}),
                    }
                    for candidate in candidates
                ], ensure_ascii=False)
                retry_note = (
                    "Re-check disputed or unverified extraction fields against the exact source in the supplied "
                    "passages before choosing: " + candidate_summary + ".\n"
                    "Search the newly retrieved passages for the disputed facts. Keep order execution "
                    "separate from contract tenure; preserve the printed amount, currency, unit, and "
                    "qualifier. Cite exact source wording. If the evidence does not settle a field, "
                    "leave it null rather than guessing."
                )
                attempted_calls += 1
                final = _classify_once(
                    document, react_evidence, model=model, base_url=base_url, num_ctx=num_ctx,
                    retry_note=retry_note, prompt_mode="adjudicate",
                    telemetry_records=model_response_records,
                )
                candidates.append(final)
            elif skip_adjudication:
                react_error = "Targeted evidence search returned no new passages"
            else:
                react_error = "Targeted evidence search returned no passages"
        except (ValueError, json.JSONDecodeError, requests.RequestException, RuntimeError) as exc:
            react_error = f"{type(exc).__name__}: {exc}"

    best = max(candidates, key=_candidate_quality)
    telemetry = dict(best["telemetry"])
    model_calls = [candidate["telemetry"] for candidate in candidates]
    if planner_telemetry:
        model_calls.append(planner_telemetry)
    if model_response_records:
        model_calls = model_response_records
    for key in (
        "latency_seconds", "prompt_eval_count", "eval_count", "model_total_seconds",
        "model_load_seconds", "model_prompt_eval_seconds", "model_eval_seconds",
    ):
        available = [float(call[key]) for call in model_calls if call.get(key) is not None]
        telemetry[key] = sum(available) if available else None
    prompt_eval_seconds = telemetry.get("model_prompt_eval_seconds")
    generation_seconds = telemetry.get("model_eval_seconds")
    cited_fields = {row.get("field") for row in best["citations"] if row.get("field")}
    valid_cited_fields = {
        row.get("field") for row in best["citations"] if row.get("field") and row.get("valid")
    }
    initial_response = model_response_records[0] if model_response_records else {}
    telemetry.update(
        citations_valid=sum(row["valid"] for row in best["citations"]),
        citations_invalid=len(_invalid_citations(best)),
        citation_field_count=len(cited_fields),
        citation_field_coverage_pct=(
            100 * len(valid_cited_fields) / len(cited_fields) if cited_fields else None
        ),
        uncited_claim_count=len(best.get("uncited_claims", [])),
        model_call_attempts=attempted_calls,
        model_response_count=(
            len(model_response_records) if model_response_records else len(model_calls)
        ),
        successful_model_call_count=(
            sum(record["structured_response_valid"] for record in model_response_records)
            if model_response_records else len(model_calls)
        ),
        invalid_structured_response_count=sum(
            not record["structured_response_valid"] for record in model_response_records
        ),
        model_call_count=attempted_calls,
        prompt_tokens_per_second=(
            telemetry["prompt_eval_count"] / prompt_eval_seconds
            if prompt_eval_seconds and prompt_eval_seconds > 0 else None
        ),
        generated_tokens_per_second=(
            telemetry["eval_count"] / generation_seconds
            if generation_seconds and generation_seconds > 0 else None
        ),
        attempts=attempted_calls,
        ensemble_passes=min(2, len(candidates)),
        react_planner_attempted=int(needs_react),
        react_searches=react_count,
        react_search_terms=search_terms,
        react_search_term_count=len(search_terms),
        react_retrieval_seconds=react_retrieval_seconds,
        react_evidence_nodes=react_evidence_nodes,
        react_evidence_chars=react_evidence_chars,
        react_added_nodes=react_added_nodes,
        adjudication_calls=int(len(candidates) > 2),
        initial_evidence_nodes=initial_response.get("evidence_nodes", len(evidence)),
        initial_evidence_chars=initial_response.get(
            "evidence_chars", sum(len(str(row.get("text") or "")) for row in evidence)
        ),
        conflicting_fields=conflicts,
        verification_error=ensemble_error,
        react_error=react_error,
    )
    telemetry["model_response_records"] = model_response_records or model_calls
    numeric_diagnostics = dict(best.get("numeric_diagnostics") or {})
    numeric_diagnostics["attempts"] = [
        {
            "call_kind": (candidate.get("telemetry") or {}).get("call_kind"),
            **(candidate.get("numeric_diagnostics") or {}),
        }
        for candidate in candidates
    ]
    return {
        **best,
        "raw_event": best.get("raw_event", best.get("event")),
        "review_needed": best.get("status") != "ok" or bool(conflicts) or bool(react_error),
        "conflicting_fields": conflicts,
        "numeric_diagnostics": numeric_diagnostics,
        "telemetry": telemetry,
    }
