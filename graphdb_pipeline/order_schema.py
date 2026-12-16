"""Order schema vocabularies, unit handling and native-amount arithmetic.

Leaf module: it imports nothing from graphdb_pipeline.classification, so classification
and evaluation can both depend on it without a cycle.
"""

from decimal import Decimal
from typing import Any
import re


ORDER_EVENTS = {"new_order", "results_or_order_book", "other"}


ORDER_ROLES = {"receives_work", "awards_work", "neither"}


ORDER_STAGES = {"l1_declared", "loa_received", "contract_signed", "empanelment", "ppa", "other", "not_applicable"}


ORDER_BINDING_STATUSES = {"confirmed", "pending", "conditional", "unknown", "not_applicable"}


CURRENCY_CODES = ["INR", "USD", "EUR", "GBP", "AED", "OMR", "SGD", "SAR", "JPY", "AUD", "CAD", "CHF", "CNY", "other"]


UNIT_MULTIPLIER = {"unit": 1, "thousand": 1e3, "lakh": 1e5, "million": 1e6, "crore": 1e7, "billion": 1e9}


UNIT_ALIASES = {
    "k": "thousand", "lac": "lakh", "lacs": "lakh", "lakhs": "lakh", "cr": "crore",
    "crores": "crore", "mn": "million", "mln": "million", "bn": "billion",
}


def normalize_unit(unit: str | None) -> str | None:
    """Lower-case and strip a unit, then resolve it through UNIT_ALIASES; None for blank input."""
    if unit is None:
        return None
    cleaned = str(unit).strip().casefold()
    if not cleaned:
        return None
    return UNIT_ALIASES.get(cleaned, cleaned)


def native_amount(order_amount: Any, amount_unit: str | None) -> float | None:
    """Return order_amount scaled by its unit (native currency, no FX); None if amount or unit is missing or unknown."""
    if order_amount is None:
        return None
    unit = normalize_unit(amount_unit)
    if unit is None or unit not in UNIT_MULTIPLIER:
        return None
    return order_amount * UNIT_MULTIPLIER[unit]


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
