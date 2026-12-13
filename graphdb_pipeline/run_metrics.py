"""Runtime resource sampling and durable benchmark report output."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread
from typing import Any
import csv
import json
import os
import platform
import shutil
import subprocess
import uuid


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_run_id() -> str:
    return uuid.uuid4().hex


def collect_environment_metadata() -> dict[str, Any]:
    """Return local runtime identifiers needed to interpret benchmark results."""
    try:
        import psutil

        logical_cpus = psutil.cpu_count(logical=True)
    except ImportError:
        logical_cpus = os.cpu_count()
    versions: dict[str, Any] = {}
    for label, command in (
        ("git_revision", ["git", "rev-parse", "--short", "HEAD"]),
        ("ollama_cli_version", ["ollama", "--version"]),
    ):
        try:
            result = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            versions[label] = None
            versions[f"{label}_unavailable_reason"] = f"{type(exc).__name__}: {exc}"
        else:
            versions[label] = (result.stdout or result.stderr).strip()
    return {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "processor": platform.processor() or None,
        "logical_cpu_count": logical_cpus,
        **versions,
    }


class SystemResourceMonitor:
    """Sample process RAM/CPU and system GPU load without making them hard dependencies."""

    def __init__(self, sample_interval_seconds: float = 1.0):
        if sample_interval_seconds <= 0:
            raise ValueError("sample_interval_seconds must be positive")
        self.sample_interval_seconds = sample_interval_seconds
        self._stop = Event()
        self._thread: Thread | None = None
        self._process = None
        self._psutil = None
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._errors: list[str] = []
        self._samples = 0
        self._process_rss_mib: list[float] = []
        self._process_cpu_pct: list[float] = []
        self._ollama_rss_mib: list[float] = []
        self._ollama_cpu_pct: list[float] = []
        self._ollama_process_names: set[str] = set()
        self._process_cpu_primed = False
        self._ollama_cpu_primed: set[int] = set()
        self._gpus: dict[str, dict[str, Any]] = {}
        self.started_at: str | None = None
        self.finished_at: str | None = None
        try:
            import psutil

            self._psutil = psutil
            self._process = psutil.Process(os.getpid())
        except ImportError:
            self._errors.append("Process RAM/CPU unavailable: psutil is not installed")

    def __enter__(self) -> SystemResourceMonitor:
        self.started_at = utc_now()
        self._sample()
        self._thread = Thread(target=self._sample_loop, name="benchmark-resource-monitor", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(3.0, self.sample_interval_seconds + 2.0))
        self._sample()
        self.finished_at = utc_now()

    def _sample_loop(self) -> None:
        while not self._stop.wait(self.sample_interval_seconds):
            self._sample()

    def _sample(self) -> None:
        self._samples += 1
        if self._process is not None:
            try:
                self._process_rss_mib.append(self._process.memory_info().rss / (1024 * 1024))
                process_cpu_pct = float(self._process.cpu_percent(interval=None))
                if self._process_cpu_primed:
                    self._process_cpu_pct.append(process_cpu_pct)
                self._process_cpu_primed = True
            except self._psutil.Error as exc:
                self._record_error(f"Process RAM/CPU sample failed: {type(exc).__name__}: {exc}")
            ollama_rss = 0
            ollama_cpu = 0.0
            ollama_cpu_sampled = False
            try:
                processes = list(self._psutil.process_iter(["name"]))
            except self._psutil.Error as exc:
                processes = []
                self._record_error(f"Process listing failed: {type(exc).__name__}: {exc}")
            for process in processes:
                try:
                    name = process.info.get("name") or ""
                    if "ollama" not in name.casefold():
                        continue
                    self._ollama_process_names.add(name)
                    ollama_rss += process.memory_info().rss
                    process_cpu_pct = float(process.cpu_percent(interval=None))
                    if process.pid in self._ollama_cpu_primed:
                        ollama_cpu += process_cpu_pct
                        ollama_cpu_sampled = True
                    self._ollama_cpu_primed.add(process.pid)
                except self._psutil.Error as exc:
                    self._record_error(f"Ollama process sample failed: {type(exc).__name__}: {exc}")
            if self._ollama_process_names:
                self._ollama_rss_mib.append(ollama_rss / (1024 * 1024))
                if ollama_cpu_sampled:
                    self._ollama_cpu_pct.append(ollama_cpu)
        if self._nvidia_smi is None:
            self._record_error("GPU metrics unavailable: nvidia-smi was not found")
            return
        try:
            result = subprocess.run(
                [
                    self._nvidia_smi,
                    "--query-gpu=index,name,utilization.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._record_error(f"GPU sample failed: {type(exc).__name__}: {exc}")
            return
        for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True):
            if len(row) != 5:
                self._record_error(f"GPU sample returned an unexpected row: {row!r}")
                continue
            index, name, utilization, memory_used, memory_total = row
            try:
                sample = {
                    "utilization_pct": float(utilization),
                    "memory_used_mib": float(memory_used),
                    "memory_total_mib": float(memory_total),
                }
            except ValueError:
                self._record_error(f"GPU sample returned non-numeric metrics: {row!r}")
                continue
            gpu = self._gpus.setdefault(index, {"name": name, "samples": []})
            gpu["samples"].append(sample)

    def _record_error(self, message: str) -> None:
        if message not in self._errors:
            self._errors.append(message)

    def snapshot(self) -> dict[str, Any]:
        gpu_metrics = []
        for index, gpu in sorted(self._gpus.items()):
            samples = gpu["samples"]
            gpu_metrics.append({
                "index": index,
                "name": gpu["name"],
                "sample_count": len(samples),
                "max_utilization_pct": max(row["utilization_pct"] for row in samples),
                "avg_utilization_pct": sum(row["utilization_pct"] for row in samples) / len(samples),
                "max_memory_used_mib": max(row["memory_used_mib"] for row in samples),
                "memory_total_mib": samples[-1]["memory_total_mib"],
                "memory_scope": "system-wide GPU memory; may include other processes",
            })
        return {
            "started_at_utc": self.started_at,
            "finished_at_utc": self.finished_at,
            "sample_interval_seconds": self.sample_interval_seconds,
            "sample_count": self._samples,
            "process_peak_rss_mib": max(self._process_rss_mib) if self._process_rss_mib else None,
            "process_avg_cpu_pct": (
                sum(self._process_cpu_pct) / len(self._process_cpu_pct)
                if self._process_cpu_pct else None
            ),
            "ollama_process_names": sorted(self._ollama_process_names),
            "ollama_process_peak_rss_mib": max(self._ollama_rss_mib) if self._ollama_rss_mib else None,
            "ollama_process_avg_cpu_pct": (
                sum(self._ollama_cpu_pct) / len(self._ollama_cpu_pct)
                if self._ollama_cpu_pct else None
            ),
            "ollama_process_metrics_available": bool(self._ollama_rss_mib),
            "gpus": gpu_metrics,
            "errors_or_unavailable_metrics": list(self._errors),
        }


def write_benchmark_report(
    results_dir: Path,
    run_id: str,
    report: dict[str, Any],
) -> Path:
    """Persist a complete run report as JSON for review and later comparison."""
    if not run_id or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for character in run_id):
        raise ValueError("run_id must contain only letters, digits, hyphens, or underscores")
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"benchmark_{run_id}.json"
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return path
