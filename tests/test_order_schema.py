"""X2: the order schema lives in its own module, and native amounts are computed from it."""

import ast
import hashlib
import importlib.util
import re
import unittest
from pathlib import Path

from graphdb_pipeline import classification, order_schema


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MOVED_NAMES = (
    "ORDER_EVENTS", "ORDER_ROLES", "ORDER_STAGES", "ORDER_BINDING_STATUSES",
    "CURRENCY_CODES", "UNIT_MULTIPLIER", "normalize_contract_period",
)


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _import_sources(path: Path) -> list[tuple[str, tuple[str, ...]]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        (node.module or "", tuple(alias.name for alias in node.names))
        for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    ]


class OrderSchemaModuleTests(unittest.TestCase):
    def test_moved_names_are_defined_in_order_schema(self):
        for name in MOVED_NAMES:
            with self.subTest(name=name):
                self.assertTrue(hasattr(order_schema, name))

    def test_classification_reexports_the_same_objects(self):
        for name in MOVED_NAMES:
            with self.subTest(name=name):
                self.assertIs(getattr(classification, name), getattr(order_schema, name))

    def test_order_schema_does_not_import_classification(self):
        for module, _names in _import_sources(PROJECT_ROOT / "graphdb_pipeline" / "order_schema.py"):
            self.assertNotIn("classification", module)
        source = (PROJECT_ROOT / "graphdb_pipeline" / "order_schema.py").read_text(encoding="utf-8")
        self.assertNotIn("import graphdb_pipeline.classification", source)

    def test_evaluation_imports_schema_names_from_order_schema(self):
        sources = _import_sources(PROJECT_ROOT / "graphdb_pipeline" / "evaluation.py")
        self.assertFalse([module for module, _ in sources if module.endswith("classification")])
        imported = {name for module, names in sources if module.endswith("order_schema") for name in names}
        self.assertTrue({"ORDER_EVENTS", "ORDER_ROLES", "ORDER_STAGES", "ORDER_BINDING_STATUSES", "normalize_contract_period"} <= imported)


class NativeAmountTests(unittest.TestCase):
    def test_crore_multiplies_by_ten_million(self):
        self.assertEqual(order_schema.native_amount(1800.0, "crore"), 1.8e10)

    def test_unit_is_identity(self):
        self.assertEqual(order_schema.native_amount(5, "unit"), 5)

    def test_unit_aliases_resolve_before_lookup(self):
        self.assertEqual(order_schema.native_amount(2, "cr"), 2e7)
        self.assertEqual(order_schema.native_amount(3, "lac"), 3e5)

    def test_missing_amount_or_unit_returns_none(self):
        self.assertIsNone(order_schema.native_amount(None, "crore"))
        self.assertIsNone(order_schema.native_amount(10, None))
        self.assertIsNone(order_schema.native_amount(10, ""))

    def test_unknown_unit_returns_none(self):
        self.assertIsNone(order_schema.native_amount(10, "gross"))

    def test_contract_period_normalisation_is_unchanged(self):
        self.assertEqual(order_schema.normalize_contract_period("12 months"), "12 months")
        self.assertEqual(order_schema.normalize_contract_period("one (1) year"), "1 year")
        self.assertIsNone(order_schema.normalize_contract_period(None))


class RescoreRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rescore = _load_script("rescore_run")

    def test_heldout_rule_takes_the_smallest_sha256_digests(self):
        seq_ids = ["100000001", "100000002", "100000003", "100000004"]
        expected = sorted(
            seq_ids,
            key=lambda sid: hashlib.sha256(f"v5-heldout-{sid}".encode()).hexdigest(),
        )[:2]
        self.assertEqual(self.rescore.heldout_seq_ids(seq_ids, 2), set(expected))

    def test_heldout_rule_reproduces_the_frozen_list(self):
        benchmark = PROJECT_ROOT / "data" / "v5_local" / "results" / "benchmark_47b841cb5e1e47c6919f94b59d80c47c.json"
        if not benchmark.is_file():
            self.skipTest("local benchmark JSON not present")
        import json
        data = json.loads(benchmark.read_text(encoding="utf-8"))
        scored = [row["seq_id"] for row in data["methods"]["plain_text"]["evaluation"]["rows"]]
        self.assertEqual(len(scored), 149)
        frozen_block = (PROJECT_ROOT / "docs" / "egm" / "measurement_foundation.md").read_text(encoding="utf-8")
        frozen_block = frozen_block.split("Held-out 35", 1)[1].split("Frozen rule", 1)[0]
        frozen = set(re.findall(r"\b\d{9}\b", frozen_block))
        self.assertEqual(len(frozen), 35)
        self.assertEqual(self.rescore.heldout_seq_ids(scored, 35), frozen)

    def test_group_counts_split_overall_dev_and_heldout(self):
        rows = [
            {"seq_id": "1", "row_correct": True},
            {"seq_id": "2", "row_correct": False},
            {"seq_id": "3", "row_correct": True},
        ]
        counts = self.rescore.count_rows_by_group(rows, {"1"})
        self.assertEqual(counts["overall"], (2, 3))
        self.assertEqual(counts["heldout"], (1, 1))
        self.assertEqual(counts["dev"], (1, 2))

    def test_format_line_prints_the_three_numbers(self):
        counts = {"overall": (121, 149), "dev": (100, 114), "heldout": (21, 35)}
        line = self.rescore.format_method_line("Plain Text", counts)
        self.assertIn("121/149", line)
        self.assertIn("dev 100/114", line)
        self.assertIn("held-out 21/35", line)


if __name__ == "__main__":
    unittest.main()
