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
from scripts.derive_native_gold import EXPLICIT_FILL_ROWS, HELD_ROWS, USER_FILL_ROWS, plan_fills, rewrite_key

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpora"
KEY = CORPUS / "evaluation_key.csv"
SNAPSHOT = CORPUS / "evaluation_key.before_x4.csv"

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

# Non-order rows with a value_inr: left alone by J4 and listed.
NON_ORDER_WITH_VALUE_INR = {"106555051", "106590453", "106755609", "106787446", "106812481"}
# 10 rows filled before J4 plus the 93 rows J4 fills (83 quote-checked, BCPL, and 9 J2-verified).
TOTAL_CONTRACT_VALUE_ROWS = 107


def _key_rows():
    with KEY.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _snapshot_value_inr():
    """Pre-X4 value_inr per seq_id, from the local snapshot (git-ignored). Skips the test when absent."""
    if not SNAPSHOT.is_file():
        raise unittest.SkipTest("pre-X4 snapshot is local only (git-ignored)")
    with SNAPSHOT.open(newline="", encoding="utf-8-sig") as handle:
        return {row["seq_id"]: row["value_inr"] for row in csv.DictReader(handle)}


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

    def test_loader_returns_native_contract_value_and_currency(self):
        by_id = {row["seq_id"]: row for row in self.gold}
        # 106849534 POWERMECH: the native amount is USD 52119109 (aggregate primary); no INR field is exposed.
        self.assertEqual(by_id["106849534"]["contract_value"], 52119109)
        self.assertEqual(by_id["106849534"]["currency"], "USD")
        for row in self.gold:
            self.assertNotIn("value_inr", row, row["seq_id"])

    def test_key_has_no_value_inr_column(self):
        with KEY.open(newline="", encoding="utf-8-sig") as handle:
            header = next(csv.reader(handle))
        self.assertEqual(
            header,
            ["split", "seq_id", "symbol", "event", "execution_months", "score_eligible", "contract_value", "currency"],
        )

    def test_seamec_rows_keep_other_event_and_blank_value(self):
        by_id = {row["seq_id"]: row for row in self.gold}
        for seq_id in ("106471487", "106862702"):
            self.assertEqual(by_id[seq_id]["event"], "other", seq_id)
            self.assertIsNone(by_id[seq_id]["contract_value"], seq_id)
            self.assertIsNone(by_id[seq_id]["currency"], seq_id)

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

    def test_pre_x4_snapshot_matches_key_on_event(self):
        # The snapshot is git-ignored (/data/corpora/*.before_*), so it exists only in the local checkout.
        snapshot = CORPUS / "evaluation_key.before_x4.csv"
        if not snapshot.is_file():
            self.skipTest("pre-X4 snapshot is local only (git-ignored)")
        with snapshot.open(newline="", encoding="utf-8-sig") as handle:
            before = {row["seq_id"]: row for row in csv.DictReader(handle)}
        after = {row["seq_id"]: row for row in _key_rows()}
        self.assertEqual(before.keys(), after.keys())
        for seq_id in before:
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


class NativeGoldDerivationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (CORPUS / "evaluation_key_fields.csv").open(newline="", encoding="utf-8-sig") as handle:
            cls.fields = {row["seq_id"]: row for row in csv.DictReader(handle)}
        cls.rows = _key_rows()
        cls.by_id = {row["seq_id"]: row for row in cls.rows}

    def test_user_approved_rows_are_filled_as_inr(self):
        # DEVIT, ARFIN, SOUTHWEST, RVNL: filled after validation against the filing (x3_validation.md).
        self.assertEqual(set(USER_FILL_ROWS), {"106485155", "106667850", "106735931", "106869375"})
        value_inr = _snapshot_value_inr()
        for seq_id in USER_FILL_ROWS:
            row = self.by_id[seq_id]
            self.assertEqual(row["event"], "new_order", seq_id)
            self.assertEqual(row["contract_value"], value_inr[seq_id], seq_id)
            self.assertEqual(row["currency"], "INR", seq_id)

    def test_held_list_is_empty(self):
        self.assertEqual(HELD_ROWS, ())

    def test_every_new_order_row_with_value_inr_is_filled(self):
        value_inr = _snapshot_value_inr()
        blank = {
            row["seq_id"] for row in self.rows
            if row["event"] == "new_order" and value_inr.get(row["seq_id"]) and not row["contract_value"]
        }
        self.assertEqual(blank, set())

    def test_non_order_rows_with_value_inr_are_left_blank(self):
        value_inr = _snapshot_value_inr()
        found = {
            row["seq_id"] for row in self.rows
            if row["event"] != "new_order" and value_inr.get(row["seq_id"])
        }
        self.assertEqual(found, NON_ORDER_WITH_VALUE_INR)
        for seq_id in found:
            self.assertEqual(self.by_id[seq_id]["contract_value"], "", seq_id)

    def test_contract_value_row_count_is_pinned(self):
        filled = [row for row in self.rows if row["contract_value"]]
        self.assertEqual(len(filled), TOTAL_CONTRACT_VALUE_ROWS)

    def test_inr_contract_value_equals_pre_x4_value_inr(self):
        value_inr = _snapshot_value_inr()
        for row in self.rows:
            if row["contract_value"] and row["currency"] == "INR":
                self.assertEqual(row["contract_value"], value_inr.get(row["seq_id"]), row["seq_id"])

    def test_plan_fills_applies_quote_gate_and_lists_exceptions(self):
        key_rows = [
            {"seq_id": "1", "event": "new_order", "value_inr": "5000000", "contract_value": "", "currency": ""},
            {"seq_id": "2", "event": "new_order", "value_inr": "5000000", "contract_value": "", "currency": ""},
            {"seq_id": "3", "event": "new_order", "value_inr": "5000000", "contract_value": "", "currency": ""},
            {"seq_id": "106656141", "event": "new_order", "value_inr": "47230000", "contract_value": "", "currency": ""},
            {"seq_id": "106485155", "event": "new_order", "value_inr": "19000000", "contract_value": "", "currency": ""},
            {"seq_id": "4", "event": "other", "value_inr": "5000000", "contract_value": "", "currency": ""},
            {"seq_id": "5", "event": "new_order", "value_inr": "", "contract_value": "", "currency": ""},
            {"seq_id": "6", "event": "new_order", "value_inr": "7", "contract_value": "7", "currency": "INR"},
        ]
        fields = {
            "1": {"currency_iso": "INR", "source_quote": "Worth Rs. 50 lakh"},
            "2": {"currency_iso": "INR", "source_quote": "Worth Rs. 9 lakh"},
            "3": {"currency_iso": "USD", "source_quote": "Worth Rs. 50 lakh"},
            "106656141": {"currency_iso": "INR", "source_quote": "Worth Rs. 9 lakh"},
            "106485155": {"currency_iso": "none", "source_quote": "Worth Rs. 1.9 crore"},
            "4": {"currency_iso": "INR", "source_quote": "Worth Rs. 50 lakh"},
            "5": {"currency_iso": "INR", "source_quote": ""},
            "6": {"currency_iso": "INR", "source_quote": "Worth Rs. 7"},
        }
        fills, report = plan_fills(key_rows, fields)
        self.assertEqual(fills, {"1": "5000000", "106656141": "47230000", "106485155": "19000000"})
        self.assertEqual(report["quote_mismatch"], ["2"])
        self.assertEqual(report["not_inr"], ["3"])
        self.assertEqual(report["held"], [])
        self.assertEqual(report["non_order"], ["4"])
        self.assertEqual(report["already_filled"], ["6"])

    def test_rewrite_touches_only_filled_rows_and_keeps_bytes(self):
        header = "split,seq_id,symbol,event,value_inr,execution_months,score_eligible,contract_value,currency\n"
        filled_line = "x,1,AAA,new_order,5000000,3,true,,\n"
        untouched = "x,2,BBB,new_order,5000000,,true,,\n"
        other = "x,4,CCC,other,,,true,,\n"
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "key.csv"
            path.write_bytes((header + filled_line + untouched + other).encode("utf-8"))
            changed = rewrite_key(path, {"1": "5000000"})
            self.assertEqual(changed, 1)
            self.assertEqual(
                path.read_bytes().decode("utf-8"),
                header + "x,1,AAA,new_order,5000000,3,true,5000000,INR\n" + untouched + other,
            )


if __name__ == "__main__":
    unittest.main()
