"""Corpus selection, Colab download and manifest loading."""

from pathlib import Path
import csv
import hashlib
import io
import os
import re
import zipfile

from graphdb_pipeline import config


def ensure_colab_corpus() -> None:
    """On Colab with no corpus present, ask for a zip that contains manifest.csv and the split folders."""
    if os.getenv("PDF_CORPUS_DIR") or not config.IN_COLAB:
        return
    if list(Path("/content").glob("**/manifest.csv")):
        return
    from google.colab import files

    print("Upload a zip that contains manifest.csv and the split folders (finding27d, finding27e, finding27f).")
    for _name, data in files.upload().items():
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall("/content/corpus")
    manifests = list(Path("/content/corpus").glob("**/manifest.csv"))
    if not manifests:
        raise FileNotFoundError("The uploaded zip has no manifest.csv")
    os.environ["PDF_CORPUS_DIR"] = str(manifests[0].parent)



def choose_corpus_dir(start_dir: Path | None = None) -> Path:
    """Discover manifest folders and default to the candidate with the most available PDFs."""
    configured = os.getenv("PDF_CORPUS_DIR", "").strip()
    if configured:
        selected = Path(configured).expanduser().resolve()
        if not (selected / "manifest.csv").is_file():
            raise FileNotFoundError(f"Selected corpus has no manifest.csv: {selected.name}")
        return selected

    start = (start_dir or Path.cwd()).expanduser().resolve()
    for root in (start, *start.parents):
        manifests = set(root.glob("*/manifest.csv"))
        manifests.update(root.glob("data/corpora/manifest.csv"))
        manifests.update(root.glob("data/corpora/*/manifest.csv"))
        if (root / "manifest.csv").is_file():
            manifests.add(root / "manifest.csv")
        candidates = sorted(
            {match.parent.resolve() for match in manifests if match.is_file()},
            key=lambda path: str(path).casefold(),
        )
        if not candidates:
            continue
        if len(candidates) == 1:
            return candidates[0]
        print("Found multiple corpora:")
        ranked = []
        for index, candidate in enumerate(candidates, start=1):
            manifest_path = candidate / "manifest.csv"
            with manifest_path.open(newline="", encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
            available = 0
            for row in rows:
                relative = row.get("pdf") or row.get("file")
                if not relative:
                    continue
                entry = Path(relative).expanduser()
                paths = [entry] if entry.is_absolute() else [
                    candidate / entry,
                    candidate / (row.get("split", "") or "") / entry,
                ]
                available += any(path.is_file() for path in paths)
            ranked.append((available, len(rows), candidate))
            print(f"  {index}. {candidate.name}: {available}/{len(rows)} manifest PDFs available")
        selected = max(ranked, key=lambda item: (item[0], item[1]))[2]
        if not ranked or max(item[0] for item in ranked) == 0:
            raise FileNotFoundError("Discovered manifests, but none has available PDF files")
        print(f"Auto-selected {selected.name!r} (largest available corpus).")
        return selected

    entered = input(
        "No nearby corpus found. Enter the folder containing manifest.csv: "
    ).strip().strip('"').strip("'")
    if not entered:
        raise ValueError("No corpus folder was selected")
    selected = Path(entered).expanduser().resolve()
    if not (selected / "manifest.csv").is_file():
        raise FileNotFoundError(f"Selected folder has no manifest.csv: {selected.name}")
    return selected



_FILING_DATE_PATTERN = re.compile(r"_(\d{2})(\d{2})(\d{4})\d{6}")



def _filing_date_from_url(url: str) -> str | None:
    """Read the filing date (dd mm yyyy) from the timestamp in the PDF file name, as ISO, or None."""
    match = _FILING_DATE_PATTERN.search(url or "")
    if not match:
        return None
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"



def load_manifest(corpus_dir: Path = config.CORPUS_DIR) -> list[dict[str, str]]:
    """Validate corpus paths and file hashes, then return the filing records used by later stages."""
    if corpus_dir is None:
        corpus_dir = config.CORPUS_DIR
    manifest_path = corpus_dir / "manifest.csv"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"PDF corpus manifest not found: {manifest_path}")

    corpus_root = corpus_dir.resolve()
    documents: list[dict[str, str]] = []
    with manifest_path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required = {"split", "seq_id", "symbol", "sha256"}
        path_columns = {"file", "pdf"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames) or not path_columns.intersection(reader.fieldnames):
            raise ValueError("Manifest must contain split, seq_id, symbol, sha256, and either file or pdf columns")

        seen_ids: set[str] = set()
        for row in reader:
            pdf_value = (row.get("pdf") or row.get("file") or "").strip()
            if not pdf_value:
                raise ValueError(f"Manifest row {row['seq_id']} has no PDF path")
            relative_path = Path(pdf_value)
            if "pdf" not in reader.fieldnames or len(relative_path.parts) == 1:
                relative_path = Path(row["split"]) / relative_path
            pdf_path = (corpus_dir / relative_path).resolve()
            if not pdf_path.is_relative_to(corpus_root):
                raise ValueError(f"Manifest path escapes corpus directory: {relative_path}")
            if not pdf_path.is_file():
                raise FileNotFoundError(f"Manifest PDF not found: {pdf_path}")
            if row["seq_id"] in seen_ids:
                raise ValueError(f"Duplicate seq_id in manifest: {row['seq_id']}")
            seen_ids.add(row["seq_id"])

            actual_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
            if actual_hash.lower() != row["sha256"].strip().lower():
                raise ValueError(f"SHA-256 mismatch for {pdf_path.name}")

            documents.append(
                {
                    "filing_id": f"F_{row['seq_id']}_{row['symbol']}",
                    "split": row["split"],
                    "seq_id": row["seq_id"],
                    "symbol": row["symbol"],
                    "source_file": relative_path.as_posix(),
                    "sha256": actual_hash,
                    "path": str(pdf_path),
                    "filing_date": _filing_date_from_url(row.get("url", "")),
                }
            )

    if not documents:
        raise ValueError(f"No PDF records found in {manifest_path}")
    return documents
