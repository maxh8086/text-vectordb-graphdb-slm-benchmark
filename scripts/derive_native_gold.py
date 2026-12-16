"""Derive native gold columns for INR new_order rows (v5.0.11 X4a, job J4).

Fills contract_value and currency in data/corpora/evaluation_key.csv. value_inr is never
touched. A row is filled when it is a new_order row with a value_inr, a blank contract_value,
currency_iso INR in the fields file, and a source_quote whose amount arithmetic matches
value_inr within 0.05% (the check in inr_check.py). Two explicit rules sit on top:
HELD_ROWS stay blank; EXPLICIT_FILL_ROWS and USER_FILL_ROWS are filled without the quote check.

Run from the repo root: python scripts/derive_native_gold.py
"""

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpora"
KEY = CORPUS / "evaluation_key.csv"
FIELDS = CORPUS / "evaluation_key_fields.csv"

# Rows left blank pending a decision. Empty since the four J2 held rows were filled (below).
HELD_ROWS = ()
# Filled as INR with no iso or quote check, after validation against the filing (x3_validation.md):
# 106485155 DEVIT approx 1.90 Cr, 106667850 ARFIN 300 Crores, 106735931 SOUTHWEST ~6.64 Crores
# (domestic filings, Cr convention, no symbol printed), 106869375 RVNL Rs 86,58,00,000 (rendered PDF).
USER_FILL_ROWS = ("106485155", "106667850", "106735931", "106869375")
# Filled without the quote check. Reason for each: gold_native_check_sheet.md verdict "agrees".
# 106656141 BCPL: press-release figure Rs 47.23 million; the quote misses by 0.06%.
# The other nine: the source_quote does not contain value_inr (it quotes other figures), but J2
# read the PDF and the amount agrees with value_inr. Approved by the coordinator for this job.
EXPLICIT_FILL_ROWS = (
    "106656141",
    "106492726", "106536501", "106537892", "106542690", "106567172",
    "106644023", "106674452", "106792568", "106802104",
)
TOLERANCE = 0.0005

SCALES = {
    "crore": 1e7, "crores": 1e7, "cr": 1e7,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5,
    "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "thousand": 1e3,
}
NUM_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|lakh|million|mn|billion|bn|thousand)?\b",
    re.I,
)


def quote_matches(quote, value):
    for match in NUM_RE.finditer(quote or ""):
        try:
            number = float(match.group(1).replace(",", ""))
        except ValueError:
            continue
        candidate = number * SCALES.get((match.group(2) or "").lower(), 1)
        if abs(candidate - value) / value <= TOLERANCE:
            return True
    return False


def plan_fills(key_rows, fields_by_seq):
    """Return ({seq_id: contract_value}, report). Report lists are seq_ids, sorted."""
    fills = {}
    report = {k: [] for k in ("held", "non_order", "not_inr", "quote_mismatch", "already_filled")}
    for row in key_rows:
        seq_id = row["seq_id"]
        value_text = (row["value_inr"] or "").strip()
        if not value_text:
            continue
        if row["contract_value"]:
            report["already_filled"].append(seq_id)
            continue
        if row["event"] != "new_order":
            report["non_order"].append(seq_id)
            continue
        if seq_id in HELD_ROWS:
            report["held"].append(seq_id)
            continue
        if seq_id in USER_FILL_ROWS:
            fills[seq_id] = value_text
            continue
        fields = fields_by_seq.get(seq_id, {})
        if fields.get("currency_iso") != "INR":
            report["not_inr"].append(seq_id)
            continue
        if seq_id in EXPLICIT_FILL_ROWS or quote_matches(fields.get("source_quote", ""), float(value_text)):
            fills[seq_id] = value_text
        else:
            report["quote_mismatch"].append(seq_id)
    for key in report:
        report[key].sort()
    return fills, report


def rewrite_key(path, fills):
    """Set contract_value and currency=INR on the filled rows only; every other byte is kept."""
    path = Path(path)
    lines = path.read_bytes().splitlines(keepends=True)
    header = lines[0].decode("utf-8-sig").rstrip("\r\n").split(",")
    seq_index = header.index("seq_id")
    cv_index = header.index("contract_value")
    currency_index = header.index("currency")
    out = [lines[0]]
    applied = set()
    for line in lines[1:]:
        text = line.decode("utf-8")
        body = text.rstrip("\r\n")
        ending = text[len(body):]
        parts = body.split(",")
        seq_id = parts[seq_index] if len(parts) == len(header) else None
        if seq_id in fills:
            if parts[cv_index]:
                raise ValueError(f"{seq_id} already has contract_value; refusing to overwrite")
            parts[cv_index] = fills[seq_id]
            parts[currency_index] = "INR"
            out.append((",".join(parts) + ending).encode("utf-8"))
            applied.add(seq_id)
        else:
            out.append(line)
    missing = set(fills) - applied
    if missing:
        raise ValueError(f"fill rows not found in key: {sorted(missing)}")
    path.write_bytes(b"".join(out))
    return len(applied)


def main():
    with KEY.open(newline="", encoding="utf-8-sig") as handle:
        key_rows = list(csv.DictReader(handle))
    with FIELDS.open(newline="", encoding="utf-8-sig") as handle:
        fields_by_seq = {row["seq_id"]: row for row in csv.DictReader(handle)}
    fills, report = plan_fills(key_rows, fields_by_seq)
    changed = rewrite_key(KEY, fills)
    print(f"filled {changed} rows (contract_value = value_inr, currency = INR)")
    print("held, left blank pending user OK:", ", ".join(report["held"]) or "none")
    print("non-order rows with value_inr, left alone:", ", ".join(report["non_order"]))
    print("INR rows whose quote check misses, left blank:", ", ".join(report["quote_mismatch"]))
    print("not INR (left blank):", ", ".join(report["not_inr"]) or "none")
    print("already filled, left alone:", len(report["already_filled"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
