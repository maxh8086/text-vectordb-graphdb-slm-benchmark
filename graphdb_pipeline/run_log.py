"""Write a notebook run's results to a timestamped log file for later review."""

from datetime import datetime
from pathlib import Path
from typing import Any
import json


def write_run_log(log_dir: Path, run_name: str, sections: dict[str, Any]) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = log_dir / f"{run_name}_{stamp}.log"
    with path.open("w", encoding="utf-8") as handle:
        for title, value in sections.items():
            handle.write(f"=== {title} ===\n")
            handle.write(json.dumps(value, ensure_ascii=False, indent=2, default=str))
            handle.write("\n\n")
    return path
