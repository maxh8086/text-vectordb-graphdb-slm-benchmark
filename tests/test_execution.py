import threading
import time
import unittest

from graphdb_pipeline.execution import iter_batched


class IterBatchedTests(unittest.TestCase):
    def test_runs_items_concurrently_in_batches_and_preserves_indexes(self):
        lock = threading.Lock()
        active = 0
        peak_active = 0

        def worker(item):
            nonlocal active, peak_active
            with lock:
                active += 1
                peak_active = max(peak_active, active)
            time.sleep(0.02)
            with lock:
                active -= 1
            return item * 2

        completed = list(iter_batched(list(range(12)), worker, batch_size=5))

        self.assertEqual(sorted(completed), [(i, i * 2) for i in range(12)])
        self.assertGreater(peak_active, 1)
        self.assertLessEqual(peak_active, 5)

    def test_rejects_non_positive_batch_size(self):
        with self.assertRaisesRegex(ValueError, "batch_size"):
            list(iter_batched([1], lambda item: item, batch_size=0))


if __name__ == "__main__":
    unittest.main()
