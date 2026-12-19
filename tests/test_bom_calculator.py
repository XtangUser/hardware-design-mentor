import csv
from decimal import Decimal as D
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bom_calculator as bom


class Costs(unittest.TestCase):
    def read(self, *lines):
        path = self.add_tmp()
        with path.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(bom.FIELDS)
            writer.writerows(lines)
        return bom.load(path)

    def add_tmp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "bom.csv"

    def row(self, **updates):
        row = dict(zip(bom.FIELDS, ("part", "hardware", "per_unit", "2", "10", "3",
                                    "4", "1", "5", "5", "quote", "CNY", "normalized", "test fixture")))
        row.update(updates)
        return [row[k] for k in bom.FIELDS]

    def test_moq_pack_spares_and_quantity_tier(self):
        currency, groups = self.read(self.row(), self.row(break_qty="20", price_low="4", price_high="4"))
        self.assertEqual(currency, "CNY")
        self.assertEqual(list(bom.calculate(groups, 1))[0][2:], (3, 4, 1, "quote", (D(20), D(20))))
        self.assertEqual(list(bom.calculate(groups, 10))[0][2:], (22, 24, 20, "quote", (D(96), D(96))))

    def test_software_fixed_and_hardware_variable(self):
        _, groups = self.read(
            self.row(qty="1", spare_pct="0", moq="1", pack="1"),
            self.row(item="firmware", category="software", basis="per_batch", qty="1",
                     spare_pct="0", moq="1", pack="1", price_low="50", price_high="80", status="estimate"))
        for n in (1, 10, 100):
            rows = list(bom.calculate(groups, n))
            self.assertEqual(bom.summarize(rows), (D(5*n+50), D(5*n+80), []))

    def test_threshold_without_applicable_price_is_unknown(self):
        _, groups = self.read(self.row(break_qty="250"))
        self.assertEqual(bom.summarize(list(bom.calculate(groups, 1))), (0, 0, ["part"]))

    def test_unknown_higher_tier_not_backfilled(self):
        _, groups = self.read(self.row(), self.row(break_qty="20", status="unknown", price_low="", price_high=""))
        self.assertIsNone(list(bom.calculate(groups, 10))[0][-1])

    def test_invalid_evidence_and_numbers(self):
        for changes in ({"evidence": ""}, {"price_low": "NaN"}, {"price_high": "-1"},
                        {"status": "unknown"}, {"price_high": "9"}, {"qty": "1.5"}, {"price_scope": "untaxed"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read(self.row(**changes))

    def test_ambiguous_rows_fail(self):
        for other in (self.row(item="other", currency="USD"), self.row(), self.row(break_qty="12", pack="5")):
            with self.subTest(other=other), self.assertRaises(ValueError):
                self.read(self.row(), other)

    def test_rtk_cli_and_unknown_not_zero(self):
        result = subprocess.check_output(
            [sys.executable, "scripts/bom_calculator.py", "examples/rtk-base-rover/bom.csv", "--detail"],
            cwd=ROOT, text=True)
        for marker in ("1260.00", "12600.00", "115500.00", "完整成本未核实"):
            self.assertIn(marker, result)
        self.assertIn("软件开发", result)

    def test_csv_templates_and_sourcing_snapshot(self):
        for rel in ("assets/SOURCING_TEMPLATE.csv", "examples/rtk-base-rover/sourcing.csv"):
            with (ROOT / rel).open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    self.assertNotIn(None, row)
                    self.assertNotIn(None, row.values())
        bom.load(ROOT / "assets/BOM_TEMPLATE.csv")


if __name__ == "__main__":
    unittest.main()
