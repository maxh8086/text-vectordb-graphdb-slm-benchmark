"""Rebuild the order-evaluation CSV from the existing split answer-key files."""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from pathlib import Path

KEY_DIRECTORIES = {
    "finding27d": Path("research/finding27-parser-comparison/keys/finding27d"),
    "finding27e": Path("research/finding27-parser-comparison/keys/finding27e"),
    "finding27f": Path("data/research/finding27f"),
}
EXPECTED_ROWS = {"finding27d": 50, "finding27e": 50, "finding27f": 50}
EXPECTED_SCORED_ROWS = {"finding27d": 49, "finding27e": 50, "finding27f": 50}
KEY_LINE = re.compile(
    r"^(\d+)\s+(\S+)\s+"
    r"(new_order|results_or_order_book|other|UNREADABLE|unread)\s+"
    r"(\S+)\s+(\S+)(?:\s+.*)?$",
    re.IGNORECASE,
)
CSV_FIELDS = [
    "split",
    "seq_id",
    "symbol",
    "event",
    "value_inr",
    "execution_months",
    "score_eligible",
]


def parse_optional_number(value: str, source: Path, line_number: int) -> str:
    """Validate a key number and preserve its original text for the CSV."""
    if value.casefold() in {"none", "-"}:
        return ""
    try:
        float(value)
    except ValueError as exc:
        raise ValueError(
            f"{source.name}:{line_number}: invalid numeric value {value!r}"
        ) from exc
    return value


def load_split_key(directory: Path) -> dict[str, dict[str, str]]:
    """Read one split's existing part-key files and reject ambiguous rows."""
    key_files = sorted(directory.glob("part*_key.txt"))
    if not key_files:
        raise FileNotFoundError(f"No part*_key.txt files found in {directory}")

    records: dict[str, dict[str, str]] = {}
    for source in key_files:
        with source.open(encoding="utf-8-sig") as file:
            for line_number, raw in enumerate(file, start=1):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                match = KEY_LINE.match(line)
                if not match:
                    raise ValueError(
                        f"{source.name}:{line_number}: unrecognized answer-key row"
                    )
                seq_id, symbol, event, value, months = match.groups()
                if seq_id in records:
                    raise ValueError(f"Duplicate answer-key sequence ID: {seq_id}")
                event = "UNREADABLE" if event.casefold() in {"unread", "unreadable"} else event
                records[seq_id] = {
                    "symbol": symbol,
                    "event": event,
                    "value_inr": parse_optional_number(value, source, line_number),
                    "execution_months": parse_optional_number(months, source, line_number),
                    "score_eligible": "false" if event == "UNREADABLE" else "true",
                }

    return records


def _manifest_file(row: dict[str, str], corpus_dir: Path) -> tuple[str, str, int]:
    """Resolve one manifest PDF inside the corpus and verify its recorded hash."""
    split = row["split"].strip()
    value = (row.get("pdf") or row.get("file") or "").strip()
    if not value:
        raise ValueError(f"Manifest row {row.get('seq_id', '')} has no PDF path")
    relative = Path(value)
    if "pdf" not in row or len(relative.parts) == 1:
        relative = Path(split) / relative
    root = corpus_dir.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Manifest path escapes corpus: {relative}")
    if not path.is_file():
        raise FileNotFoundError(f"Manifest PDF is missing: {relative}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = (row.get("sha256") or "").strip().lower()
    if expected and digest != expected:
        raise ValueError(f"Manifest SHA-256 mismatch: {relative}")
    return relative.as_posix(), digest, path.stat().st_size


def merge_corpus_manifests(
    primary_path: Path, additional_paths: list[Path], corpus_dir: Path
) -> int:
    """Merge manifests by sequence ID, validating duplicated pilot files by hash."""
    with primary_path.open(newline="", encoding="utf-8-sig") as file:
        primary_reader = csv.DictReader(file)
        if not primary_reader.fieldnames:
            raise ValueError(f"Manifest has no header: {primary_path.name}")
        fields = list(primary_reader.fieldnames)
        required = {"split", "seq_id", "symbol", "sha256"}
        if not required.issubset(fields) or not {"pdf", "file"}.intersection(fields):
            raise ValueError("Manifest must include split, seq_id, symbol, sha256, and a PDF path")
        rows = list(primary_reader)

    merged: dict[str, dict[str, str]] = {}
    ordered_ids: list[str] = []
    for row in rows:
        seq_id = (row.get("seq_id") or "").strip()
        if not seq_id or seq_id in merged:
            raise ValueError(f"Missing or duplicate sequence ID in primary manifest: {seq_id!r}")
        relative, digest, size = _manifest_file(row, corpus_dir)
        normalized = {name: (row.get(name) or "") for name in fields}
        normalized["seq_id"] = seq_id
        normalized["pdf" if "pdf" in fields else "file"] = relative
        normalized["sha256"] = digest
        if "bytes" in fields:
            normalized["bytes"] = str(size)
        merged[seq_id] = normalized
        ordered_ids.append(seq_id)

    for additional_path in additional_paths:
        with additional_path.open(newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames or not required.issubset(reader.fieldnames) or not {
                "pdf", "file"
            }.intersection(reader.fieldnames):
                raise ValueError(
                    f"Additional manifest has an unsupported schema: {additional_path.name}"
                )
            for row in reader:
                seq_id = (row.get("seq_id") or "").strip()
                if not seq_id:
                    raise ValueError(
                        f"Missing sequence ID in {additional_path.name}"
                    )
                relative, digest, size = _manifest_file(row, corpus_dir)
                existing = merged.get(seq_id)
                if existing:
                    if (
                        existing["split"] != row["split"].strip()
                        or existing["symbol"].casefold()
                        != row["symbol"].strip().casefold()
                        or existing["sha256"].lower() != digest.lower()
                    ):
                        raise ValueError(
                            f"Conflicting duplicate manifest entry: {seq_id}"
                        )
                    continue
                normalized = {name: (row.get(name) or "") for name in fields}
                normalized["seq_id"] = seq_id
                normalized["split"] = row["split"].strip()
                normalized["symbol"] = row["symbol"].strip()
                normalized["pdf" if "pdf" in fields else "file"] = relative
                normalized["sha256"] = digest
                if "bytes" in fields:
                    normalized["bytes"] = str(size)
                merged[seq_id] = normalized
                ordered_ids.append(seq_id)

    with primary_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(merged[seq_id] for seq_id in ordered_ids)
    return len(merged)


def build_evaluation_rows(
    manifest_path: Path, source_root: Path
) -> list[dict[str, str]]:
    """Join all split keys to the corpus manifest and enforce scored split sizes."""
    split_keys = {
        split: load_split_key(source_root / relative_dir)
        for split, relative_dir in KEY_DIRECTORIES.items()
    }
    manifest_by_id: dict[str, dict[str, str]] = {}
    with manifest_path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required = {"split", "seq_id", "symbol"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Manifest must contain split, seq_id, and symbol columns")
        for row in reader:
            seq_id = row["seq_id"].strip()
            if not seq_id or seq_id in manifest_by_id:
                raise ValueError(f"Missing or duplicate manifest sequence ID: {seq_id!r}")
            manifest_by_id[seq_id] = {
                "split": row["split"].strip(),
                "seq_id": seq_id,
                "symbol": row["symbol"].strip(),
            }

    rows: list[dict[str, str]] = []
    seen_key_ids: set[str] = set()
    for split, expected_count in EXPECTED_ROWS.items():
        key = split_keys[split]
        if len(key) != expected_count:
            raise ValueError(
                f"{split} key must contain {expected_count} rows; found {len(key)}"
            )
        for seq_id, answer in key.items():
            manifest_row = manifest_by_id.get(seq_id)
            if manifest_row is None:
                raise ValueError(f"Answer-key ID {seq_id} is missing from the corpus manifest")
            if manifest_row["split"] != split:
                raise ValueError(
                    f"Split mismatch for {seq_id}: key={split}, "
                    f"manifest={manifest_row['split']}"
                )
            if manifest_row["symbol"].casefold() != answer["symbol"].casefold():
                raise ValueError(f"Symbol mismatch for {seq_id}")
            seen_key_ids.add(seq_id)
            rows.append({**manifest_row, **answer})

    if seen_key_ids != set(manifest_by_id):
        missing_keys = sorted(set(manifest_by_id) - seen_key_ids)
        extra_keys = sorted(seen_key_ids - set(manifest_by_id))
        raise ValueError(
            f"Key/manifest IDs differ; missing keys={missing_keys[:5]}, "
            f"extra keys={extra_keys[:5]}"
        )

    rows.sort(key=lambda row: (row["split"], row["seq_id"]))
    scored_counts = {
        split: sum(
            row["split"] == split and row["score_eligible"] == "true"
            for row in rows
        )
        for split in EXPECTED_SCORED_ROWS
    }
    if scored_counts != EXPECTED_SCORED_ROWS:
        raise ValueError(
            f"Expected scored split sizes 48/50/50; found {scored_counts}"
        )
    return rows


def write_evaluation_key(rows: list[dict[str, str]], output_path: Path) -> None:
    """Write the validated labels in the notebook's supported CSV schema."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    """Parse paths, regenerate the key, and report only verified row counts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--corpus-dir", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--merge-manifest", action="append", type=Path, default=[])
    args = parser.parse_args()

    source_root = args.source_root.expanduser().resolve()
    corpus_dir = args.corpus_dir.expanduser().resolve()
    manifest_path = corpus_dir / "manifest.csv"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Corpus manifest not found: {manifest_path.name}")

    if args.merge_manifest:
        merged_count = merge_corpus_manifests(
            manifest_path,
            [path.expanduser().resolve() for path in args.merge_manifest],
            corpus_dir,
        )
        print(f"Merged manifests into {manifest_path.name}: {merged_count} unique filings")
    rows = build_evaluation_rows(manifest_path, source_root)
    output_path = args.output.expanduser().resolve() if args.output else corpus_dir / "evaluation_key.csv"
    write_evaluation_key(rows, output_path)

    scored_counts = {
        split: sum(
            row["split"] == split and row["score_eligible"] == "true"
            for row in rows
        )
        for split in EXPECTED_SCORED_ROWS
    }
    excluded = [row["seq_id"] for row in rows if row["score_eligible"] == "false"]
    print(f"Wrote {len(rows)} labels ({sum(scored_counts.values())} scored): {output_path}")
    print(f"Scored rows by split: {scored_counts}")
    print(f"Excluded unreadable source rows: {', '.join(excluded) if excluded else 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
