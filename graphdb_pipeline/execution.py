"""Bounded, ordered parallel execution helpers for per-filing workloads."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Callable, Iterator, Sequence
from typing import TypeVar


T = TypeVar("T")
R = TypeVar("R")


def iter_batched(
    items: Sequence[T],
    worker: Callable[[T], R],
    batch_size: int = 5,
) -> Iterator[tuple[int, R]]:
    """Yield completed work by index, running at most one batch concurrently at a time."""
    if batch_size < 1:
        raise ValueError("batch_size must be a positive integer")

    for offset in range(0, len(items), batch_size):
        batch = items[offset:offset + batch_size]
        with ThreadPoolExecutor(max_workers=len(batch)) as executor:
            futures = {
                executor.submit(worker, item): offset + index
                for index, item in enumerate(batch)
            }
            for future in as_completed(futures):
                yield futures[future], future.result()
