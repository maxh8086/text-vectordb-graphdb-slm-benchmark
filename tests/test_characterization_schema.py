"""Characterization tests for the V5 gold key before the schema change (X1).

These pin current behaviour so X2-X6 can be checked against it. Known defects are
marked expectedFailure so the suite stays green and the defect stays visible.
"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from graphdb_pipeline.classification import CURRENCY_CODES
from graphdb_pipeline.corpus import load_manifest
from graphdb_pipeline.evaluation import EXPECTED_SCORED_ROWS_BY_SPLIT, load_order_gold_key
from scripts.build_run_history import _load_reports

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpora"
KEY = CORPUS / "evaluation_key.csv"

# Rows whose contract_value and currency were filled by the v5.0.7 apply and the 2026-12-16 D4 pass.
PINNED_CONTRACT_ROWS = {
    "106471487": ("", ""),
    "106528782": ("1250000", "USD"),
    "106761659": ("288000000", "USD"),
    "106773997": ("20560000", "EUR"),
    "106849534": ("52119109", "USD"),
    "106646041": ("11000000", "USD"),
    "106611968": ("1125608", "GBP"),
    "106462445": ("72960000", "USD"),
    "106643050": ("1350900000", "INR"),
    "106528761": ("73460000", "OMR"),
    "106840813": ("4000000000", "INR"),
}


def _key_rows():
    with KEY.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


class GoldKeyCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = load_manifest(CORPUS)
        cls.gold = load_order_gold_key(KEY, cls.manifest, only_loaded=False)

    def test_key_loads_149_scored_rows_with_scorer_split_sizes(self):
        self.assertEqual(len(self.gold), 149)
        counts = {}
        for row in self.gold:
            counts[row["split_code"]] = counts.get(row["split_code"], 0) + 1
        self.assertEqual(counts, dict(EXPECTED_SCORED_ROWS_BY_SPLIT))

    def test_scorer_reads_legacy_value_inr_not_contract_value(self):
        by_id = {row["seq_id"]: row for row in self.gold}
        # 106849534 POWERMECH: value_inr is the printed INR equivalent; contract_value is USD and unscored.
        self.assertEqual(by_id["106849534"]["value_inr"], 4920000000)
        self.assertNotIn("contract_value", by_id["106849534"])

    def test_seamec_rows_keep_other_event_and_blank_value(self):
        by_id = {row["seq_id"]: row for row in self.gold}
        for seq_id in ("106471487", "106862702"):
            self.assertEqual(by_id[seq_id]["event"], "other", seq_id)
            self.assertIsNone(by_id[seq_id]["value_inr"], seq_id)

    def test_relabelled_contract_value_and_currency_are_pinned(self):
        with KEY.open(newline="", encoding="utf-8-sig") as handle:
            rows = {row["seq_id"]: row for row in csv.DictReader(handle)}
        for seq_id, (amount, currency) in PINNED_CONTRACT_ROWS.items():
            self.assertEqual(rows[seq_id]["contract_value"], amount, seq_id)
            self.assertEqual(rows[seq_id]["currency"], currency, seq_id)

    def test_every_non_blank_currency_is_an_iso_code_in_the_scorer_list(self):
        for row in _key_rows():
            if row["currency"]:
                self.assertIn(row["currency"], CURRENCY_CODES, row["seq_id"])

    def test_sidecar_rows_are_not_read_by_the_loader(self):
        sidecar = CORPUS / "evaluation_key_alt_amounts.csv"
        with sidecar.open(newline="", encoding="utf-8-sig") as handle:
            sidecar_rows = list(csv.DictReader(handle))
        self.assertEqual({row["seq_id"] for row in sidecar_rows},
                         {"106849534", "106462445", "106528761", "106646041", "106611968", "106840813"})
        for row in self.gold:
            self.assertNotIn("ordinal", row)

    def test_pre_x4_snapshot_matches_key_on_value_inr_and_event(self):
        # The snapshot is git-ignored (/data/corpora/*.before_*), so it exists only in the local checkout.
        snapshot = CORPUS / "evaluation_key.before_x4.csv"
        if not snapshot.is_file():
            self.skipTest("pre-X4 snapshot is local only (git-ignored)")
        with snapshot.open(newline="", encoding="utf-8-sig") as handle:
            before = {row["seq_id"]: row for row in csv.DictReader(handle)}
        after = {row["seq_id"]: row for row in _key_rows()}
        self.assertEqual(before.keys(), after.keys())
        for seq_id in before:
            self.assertEqual(before[seq_id]["value_inr"], after[seq_id]["value_inr"], seq_id)
            self.assertEqual(before[seq_id]["event"], after[seq_id]["event"], seq_id)


class BenchmarkJsonCharacterizationTests(unittest.TestCase):
    def _report(self, run_id, saved_at):
        return {
            "schema_version": 1,
            "run_id": run_id,
            "saved_at_utc": saved_at,
            "configuration": {"model": "m", "embedding_model": "e"},
            "methods": {},
        }

    def test_v1_benchmark_json_loads_in_saved_order_and_skips_bad_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            results = Path(temp_dir)
            (results / "benchmark_b.json").write_text(
                json.dumps(self._report("b", "2026-12-14T09:00:00Z")), encoding="utf-8"
            )
            (results / "benchmark_a.json").write_text(
                json.dumps(self._report("a", "2026-12-14T08:00:00Z")), encoding="utf-8"
            )
            (results / "benchmark_bad.json").write_text("{not json", encoding="utf-8")
            reports, warnings = _load_reports(results)
            self.assertEqual([report["_run_id"] for report in reports], ["a", "b"])
            self.assertEqual(reports[0]["_source_file"], "benchmark_a.json")
            self.assertEqual(len(warnings), 1)
            self.assertIn("benchmark_bad.json", warnings[0])


class RegenerateScriptCharacterizationTests(unittest.TestCase):
    @unittest.expectedFailure
    def test_regenerate_error_text_matches_scored_split_sizes(self):
        # Known defect: the message says 48/50/50 while EXPECTED_SCORED_ROWS is 49/50/50.
        # X6 retires or refuses the script, which removes this message.
        import inspect
        import regenerate_evaluation_key as regenerate

        source = inspect.getsource(regenerate.build_evaluation_rows)
        self.assertIn("49/50/50", source)

    def test_regenerate_script_refuses_and_writes_nothing(self):
        import contextlib
        import io
        import regenerate_evaluation_key as regenerate

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = regenerate.main()
        self.assertEqual(status, 2)
        self.assertIn("Refusing to run", output.getvalue())
        self.assertFalse(hasattr(regenerate, "_legacy_main"))
        # 150 key rows: 149 scored plus 106727847 (score_eligible=false, unreadable PDF).
        self.assertEqual(len(_key_rows()), 150)


if __name__ == "__main__":
    unittest.main()
