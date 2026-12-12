"""Persistent per-document storage for model prediction results."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping


# Not cached: model/retrieval errors can be transient, and extraction errors depend on ingestion state.
TRANSIENT_STATUSES = frozenset({"model_error", "retrieval_error", "extraction_error"})


def build_cache_config(
    method: str,
    *,
    version: str,
    model: str,
    num_ctx: int,
    parser_version: str,
    **extra: Any,
) -> dict[str, Any]:
    """Build the settings mapping used to identify a prediction cache."""
    return {
        "method": method,
        "version": version,
        "model": model,
        "num_ctx": num_ctx,
        "parser_version": parser_version,
        **extra,
    }


class PredictionCache:
    """Read and atomically write predictions in a config-specific directory."""

    def __init__(
        self,
        root: Path,
        config: Mapping[str, Any],
        enabled: bool = True,
    ) -> None:
        """Initialize a cache for one method and configuration."""
        if "method" not in config or not isinstance(config["method"], str):
            raise ValueError('config must contain a string "method"')
        self.config = dict(config)
        self.enabled = enabled
        self.config_hash = hashlib.sha256(
            json.dumps(self.config, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        method = re.sub(r"[^A-Za-z0-9_-]", "_", self.config["method"])
        self.directory = Path(root) / method / self.config_hash
        if self.enabled:
            self.directory.mkdir(parents=True, exist_ok=True)
            config_path = self.directory / "config.json"
            if not config_path.exists():
                config_path.write_text(
                    json.dumps(self.config, indent=2, sort_keys=True, default=str),
                    encoding="utf-8",
                )

    def path_for(self, document: Mapping[str, str]) -> Path:
        """Return the prediction file path for a document identity."""
        return self.directory / f"{document['seq_id']}_{document['sha256'].lower()[:16]}.json"

    def get(self, document: Mapping[str, str]) -> dict[str, Any] | None:
        """Load one prediction, adding a transient cache-hit marker."""
        if not self.enabled:
            return None
        try:
            value = json.loads(self.path_for(document).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        if not isinstance(value, dict):
            return None
        return {**value, "cache_hit": True}

    def put(self, document: Mapping[str, str], prediction: Mapping[str, Any]) -> bool:
        """Atomically store a prediction unless its status is transient."""
        if not self.enabled or prediction.get("status") in TRANSIENT_STATUSES:
            return False
        value = dict(prediction)
        value.pop("cache_hit", None)
        payload = json.dumps(value, ensure_ascii=False, default=str)
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.path_for(document)
        fd, temporary_name = tempfile.mkstemp(dir=self.directory, prefix=".prediction-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write(payload)
            os.replace(temporary_name, target)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
        return True

    def seed(
        self,
        documents: Iterable[Mapping[str, str]],
        predictions: Iterable[Mapping[str, Any]],
    ) -> int:
        """Store predictions matched to documents by sequence identifier."""
        documents_by_id = {doc["seq_id"]: doc for doc in documents}
        written = 0
        for prediction in predictions:
            document = documents_by_id.get(prediction.get("seq_id"))
            if document is not None and self.put(document, prediction):
                written += 1
        return written

    def clear(self) -> int:
        """Delete prediction JSON files while preserving the config metadata."""
        if not self.enabled or not self.directory.exists():
            return 0
        deleted = 0
        for path in self.directory.glob("*.json"):
            if path.name == "config.json":
                continue
            path.unlink()
            deleted += 1
        return deleted
