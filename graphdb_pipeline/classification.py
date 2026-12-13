"""Order classification with configurable Transformers inference, evidence quote checks and INR/month normalisation."""

from typing import Any
import bisect
import re
import csv
import json
import math
import time

import requests

from graphdb_pipeline import config
from graphdb_pipeline.ollama_client import OLLAMA_KEEP_ALIVE, _is_hf_qwen35, _tail_ollama_log


ORDER_EVENTS = {"new_order", "results_or_order_book", "other"}



ORDER_ROLES = {"receives_work", "awards_work", "neither"}



ORDER_STAGES = {"l1_declared", "loa_received", "contract_signed", "empanelment", "ppa", "other", "not_applicable"}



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
    outcome.update(value_inr=round(amount * UNIT_MULTIPLIER[scale] * rate, 2), status="ok")
    return outcome



def convert_duration_to_months(value: Any, unit: str | None) -> float | None:
    """Convert a stated execution period to months (years*12, weeks*7/30, days/30)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    factor = _DURATION_MONTHS.get((unit or "").strip().lower())
    if factor is None:
        return None
    return round(value * factor, 2)



def _number_token(number: Any) -> str | None:
    """Format a number as it would be printed without separators: 725.33, 32688550, 11."""
    if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
        return None
    if isinstance(number, int) or float(number).is_integer():
        return str(int(number))
    return f"{number:.10f}".rstrip("0").rstrip(".")



def _number_in_evidence(number: Any, evidence_texts: list[str]) -> bool:
    """True if the number appears as a standalone token in any evidence text, after removing digit-group separators."""
    token = _number_token(number)
    if token is None:
        return False
    pattern = re.compile(rf"(?<!\d)(?<!\d\.){re.escape(token)}(?:\.0+)?(?!\.?\d)")
    for text in evidence_texts:
        cleaned = re.sub(r"(?<=\d)[, ](?=\d)", "", _normalise_quote_text(text))
        if pattern.search(cleaned):
            return True
    return False



def _amount_from_quote(quote: str) -> tuple[float, str, str | None, str | None] | None:
    """Recover one explicitly cited amount when the model returned only its verbatim quote."""
    numbers = re.findall(r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?", quote)
    if len(numbers) != 1:
        return None
    lowered = quote.lower()
    unit_match = re.search(r"\b(crores?|cr|lakhs?|lacs?|lac|million|mn|mln|billion|bn|thousand)\b", lowered)
    currency_match = re.search(r"\b(INR|USD|EUR|GBP|AED|OMR|SGD|SAR|JPY|AUD|CAD|CHF|CNY)\b", quote, re.I)
    currency = currency_match.group(1).upper() if currency_match else None
    if currency is None and re.search(r"\u20b9|\bRs\.?", quote, re.I):
        currency = "INR"
    elif currency is None and "$" in quote:
        currency = "USD"
    if unit_match is None and currency is None:
        return None
    raw_unit = unit_match.group(1).lower() if unit_match else "unit"
    unit = _UNIT_ALIASES.get(raw_unit, raw_unit)
    if unit in {"crore", "lakh"}:
        unit = unit.rstrip("s")
    qualifier = (
        "lower_bound" if re.search(r"\b(exceed(?:ing|s)?|at least|more than)\b", lowered)
        else "upper_bound" if re.search(r"\b(up to|not more than|maximum)\b", lowered)
        else "approximate" if re.search(r"\b(approx(?:imately)?|around|roughly|estimated|estimate)\b", lowered)
        else "exact"
    )
    return float(numbers[0].replace(",", "")), unit, currency, qualifier


def _invalid_citations(prediction: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in prediction["citations"] if not row["valid"]]



def _classify_once(
    document: dict[str, str],
    evidence: list[dict[str, Any]],
    model: str = config.OLLAMA_MODEL,
    base_url: str = config.OLLAMA_BASE_URL,
    num_ctx: int = 65536,
    retry_note: str | None = None,
) -> dict[str, Any]:
    """Run one model attempt for an order decision and verify its field-level quotes."""
    if model is None:
        model = config.OLLAMA_MODEL
    if base_url is None:
        base_url = config.OLLAMA_BASE_URL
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
            "event": {"type": "string", "enum": sorted(ORDER_EVENTS)},
            "role": {"type": "string", "enum": sorted(ORDER_ROLES)},
            "stage": {"type": "string", "enum": sorted(ORDER_STAGES)},
            # Printed number and scale word only; code multiplies and converts to INR.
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
            "event", "role", "stage", "order_amount", "amount_qualifier", "amount_unit", "currency_code",
            "duration_value", "duration_unit", "currency", "unit_price", "order_quantity",
            "capacity", "contract_period", "decision_note", "evidence",
        ],
        "additionalProperties": False,
    }
    system_prompt = (
        "Classify one exchange filing for the listed company named in the input. Use only the "
        "supplied passages and return only the requested JSON. event=new_order when the company "
        "receives/is awarded an order or contract, including L1/lowest-bidder, empanelment, and "
        "PPA cases; use stage to show award maturity. For a new_order, use other if its maturity does not fit a listed stage; use not_applicable only for non-orders. Use results_or_order_book for a results "
        "release or periodic order-book update; use other for buyer/awarder transactions, partner "
        "awards, cancellations, progress/completion of an earlier award, or no qualifying order. "
        "role distinguishes receives_work, awards_work, and neither. Do NOT convert or multiply any number. "
        "Extract the explicitly stated order or contract value independently of event, role, and stage, "
        "including earlier awards and buyer-side contracts. Do not substitute aggregate order-book, "
        "revenue, budget, or unrelated figures. When a single monetary figure is stated, return it as "
        "a number even if it is approximate, a bound, or otherwise qualified. Cite the amount separately; "
        "a verbatim_quote is only the source wording, while order_amount is the separate numeric "
        "amount. order_amount = the number exactly as printed next to the order value (remove thousands "
        "separators only). amount_unit = the scale word printed with it (crore, lakh, "
        "million, billion, thousand), or 'unit' when the number is printed in full. currency_code = the ISO "
        "code of the currency of that amount. duration_value and duration_unit = the primary execution or "
        "completion period exactly as printed (120 days -> 120 and days; 3.5 years -> 3.5 and years). "
        "For a single stated order value, extract the printed number without inferring an exact value. "
        "Set amount_qualifier to exact for an unqualified figure, approximate for 'approximately' or 'estimated', "
        "lower_bound for 'exceeding' or 'at least', upper_bound for 'up to', or other for a different qualifier. "
        "Use range with a null order_amount for a range without a single stated figure, and null when no monetary "
        "order value is disclosed. Preserve the source wording in the decision note and any amount citation. "
        "Return null for amount or duration when there is a range, an estimate band with no single figure, "
        "capacity, tariff, O&M, warranty or PPA tenure, or a calendar date. Do not use an unstated total. "
        "Do not infer missing values. Give an exact source quote for event; quotes for the other fields are optional. "
        "For a new_order only, give currency, unit_price, and order_quantity as stated, or null. "
        "order_quantity is a count of units ordered (for example 2 units or 500 nos), never a project "
        "description or capacity; return null if no count is stated. "
        "Keep these categories apart: order_amount is only the explicitly stated order amount; capacity is plant, "
        "supply or installed capacity (for example MW or MVA) and is never an order value; contract_period is the "
        "stated tenure of the contract, PPA, O&M or warranty and is never duration_value; duration_value is only "
        "the time to deliver or complete the order. Give capacity and contract_period as stated, or null. "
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
        "Do not mix filings."
    )
    user_prompt = (
        f"Listed company: {document['symbol']}\nFiling ID: {document['seq_id']}\n\n"
        f"Evidence passages:\n{context}\n\n"
        "Return event, role, stage, order_amount, amount_qualifier, amount_unit, currency_code, duration_value, duration_unit, currency, unit_price, order_quantity, capacity, contract_period, decision_note, and "
        "evidence citations. Use evidence.field values event, role, stage, order_amount, amount_qualifier, duration, "
        "currency, unit_price, order_quantity, capacity, contract_period, or decision_note. Each citation quote must exactly match its node."
        + (f"\n\n{retry_note}" if retry_note else "")
    )
    started = time.perf_counter()
    if config.INFERENCE_BACKEND == "transformers":
        from graphdb_pipeline.inference import generate_json

        generated = generate_json(system_prompt, user_prompt, response_schema)
        content = generated["content"]
        payload = {
            **generated,
            "prompt_eval_count": generated["prompt_eval_count"],
            "eval_count": generated["eval_count"],
            "total_duration": int(generated["latency_seconds"] * 1e9),
            "load_duration": 0,
            "prompt_eval_duration": 0,
            "eval_duration": int(generated["latency_seconds"] * 1e9),
        }
        model = generated["model"]
    elif config.INFERENCE_BACKEND == "llama.cpp":
        from graphdb_pipeline.llama_cpp_client import chat_json

        content, payload = chat_json(base_url, model, system_prompt, user_prompt, response_schema)
    else:
        is_custom_hf_gemma4 = (model.startswith("hf.co/") and "gemma-4" in model.lower()) or model.split(":", 1)[0] == "gemma4-e4b-draft"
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
            "options": {"temperature": 0, "num_ctx": effective_num_ctx, "num_predict": 1200},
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
        content = payload.get("message", {}).get("content", "")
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
    required = set(response_schema["required"])
    if isinstance(result, dict):
        result.setdefault("amount_qualifier", None)
    if not isinstance(result, dict) or set(result) != required:
        raise ValueError(f"Model returned an invalid structured result: {result!r}")
    if result["event"] not in ORDER_EVENTS or result["role"] not in ORDER_ROLES or result["stage"] not in ORDER_STAGES:
        raise ValueError(f"Model returned an unsupported event, role, or stage: {result!r}")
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

    if result["order_amount"] is None and result["amount_qualifier"] != "range":
        for citation in citations:
            if citation["field"] not in {"order_amount", "amount_qualifier", "amount_unit", "currency_code"} or not citation["valid"]:
                continue
            recovered = _amount_from_quote(citation["verbatim_quote"])
            if recovered:
                result["order_amount"], inferred_unit, inferred_currency, inferred_qualifier = recovered
                result["amount_unit"] = result["amount_unit"] or inferred_unit
                result["currency_code"] = result["currency_code"] or inferred_currency
                result["amount_qualifier"] = result["amount_qualifier"] or inferred_qualifier
                break

    valid_fields = {_CITATION_ALIASES.get(row["field"], row["field"]) for row in citations if row["valid"]}
    # Only the event needs a valid quote. Numbers and durations are checked for presence in the text instead.
    uncited_claims = [] if "event" in valid_fields else ["event"]
    retention_event = result["event"]
    status = "ok"
    if "event" not in valid_fields:
        result["event"] = None
        status = "needs_review"

    evidence_texts = [row["text"] for row in evidence]
    amount_check = None
    if result["order_amount"] is not None:
        amount_check = "found" if _number_in_evidence(result["order_amount"], evidence_texts) else "number_not_in_text"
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
        if result["duration_value"] is not None:
            duration_check = "found" if _number_in_evidence(result["duration_value"], evidence_texts) else "number_not_in_text"
        execution_months = convert_duration_to_months(
            result["duration_value"] if duration_check == "found" else None,
            result["duration_unit"],
        )

    stage_warning = None
    if result["event"] == "new_order" and result["stage"] == "not_applicable":
        stage_warning = "new_order has no applicable award-stage label"
    elif result["event"] != "new_order" and result["stage"] != "not_applicable":
        stage_warning = "non-order event has an award-stage label"

    return {
        "filing_id": document["filing_id"],
        "split": document["split"],
        "seq_id": document["seq_id"],
        "symbol": document["symbol"],
        "status": status,
        "event": result["event"],
        "retention_event": retention_event,
        "uncited_claims": uncited_claims,
        "role": result["role"],
        "stage": result["stage"],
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
        "currency": result["currency"],
        "unit_price": result["unit_price"],
        "order_quantity": result["order_quantity"],
        "capacity": result["capacity"],
        "contract_period": result["contract_period"],
        "decision_note": result["decision_note"],
        "citations": citations,
        "telemetry": {
            "model": model,
            "latency_seconds": time.perf_counter() - started,
            "prompt_eval_count": payload.get("prompt_eval_count", 0),
            "eval_count": payload.get("eval_count", 0),
            "evidence_nodes": len(evidence),
            "citations_valid": sum(row["valid"] for row in citations),
            "citations_invalid": sum(not row["valid"] for row in citations),
            "model_total_seconds": payload.get("total_duration", 0) / 1e9,
            "model_load_seconds": payload.get("load_duration", 0) / 1e9,
            "model_prompt_eval_seconds": payload.get("prompt_eval_duration", 0) / 1e9,
            "model_eval_seconds": payload.get("eval_duration", 0) / 1e9,
        },
    }



def classify_order_filing(
    document: dict[str, str],
    evidence: list[dict[str, Any]],
    model: str = config.OLLAMA_MODEL,
    base_url: str = config.OLLAMA_BASE_URL,
    num_ctx: int = 65536,
) -> dict[str, Any]:
    """Classify once; if any quote fails the exact check, retry once with the failed quotes listed."""
    if model is None:
        model = config.OLLAMA_MODEL
    if base_url is None:
        base_url = config.OLLAMA_BASE_URL
    first = _classify_once(document, evidence, model=model, base_url=base_url, num_ctx=num_ctx)
    failed = _invalid_citations(first)
    uncited = first["uncited_claims"]
    if not failed and not uncited:
        first["telemetry"].update(attempts=1, retry_used=False, first_attempt_invalid_citations=0, first_attempt_failed_quotes=[], first_attempt_uncited_fields=[])
        return first

    listed = "\n".join(
        f'- field {row["field"]} in passage {row["source_node_id"]}: "{row["verbatim_quote"]}"'
        for row in failed
    )
    retry_note = (
        "Your previous answer had quotes that do not appear exactly in the passages they name:\n"
        f"{listed}\n" if failed else ""
    ) + (
        f"Your previous answer gave these fields with no supporting quote: {', '.join(uncited)}.\n"
        if uncited else ""
    ) + (
        "Answer again. Copy each quote character for character from the passage it names, or set "
        "that field to null if no passage states it. Do not paraphrase or join sentences."
    )
    try:
        second = _classify_once(
            document, evidence, model=model, base_url=base_url, num_ctx=num_ctx, retry_note=retry_note
        )
    except (ValueError, json.JSONDecodeError, requests.RequestException, RuntimeError) as exc:
        # A failed retry keeps the first attempt's answer; its failures stay recorded in telemetry.
        second = {**first, "telemetry": {**first["telemetry"], "latency_seconds": 0.0, "prompt_eval_count": 0, "eval_count": 0, "model_total_seconds": 0.0, "model_load_seconds": 0.0, "model_prompt_eval_seconds": 0.0, "model_eval_seconds": 0.0}, "uncited_claims": []}
        retry_error = f"{type(exc).__name__}: {exc}"
    else:
        retry_error = None
    best = second if len(_invalid_citations(second)) + len(second["uncited_claims"]) <= len(failed) + len(uncited) else first

    telemetry = dict(best["telemetry"])
    for key in (
        "latency_seconds", "prompt_eval_count", "eval_count", "model_total_seconds",
        "model_load_seconds", "model_prompt_eval_seconds", "model_eval_seconds",
    ):
        telemetry[key] = first["telemetry"][key] + second["telemetry"][key]
    telemetry.update(
        citations_valid=sum(row["valid"] for row in best["citations"]),
        citations_invalid=len(_invalid_citations(best)),
        attempts=2,
        retry_used=True,
        first_attempt_invalid_citations=len(failed),
        first_attempt_uncited_fields=uncited,
        retry_error=retry_error,
        first_attempt_failed_quotes=[
            {"field": row["field"], "source_node_id": row["source_node_id"], "verbatim_quote": row["verbatim_quote"]}
            for row in failed
        ],
    )
    return {**best, "telemetry": telemetry}
