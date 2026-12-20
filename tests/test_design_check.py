import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from design_check import check_placement, compare_netlists, load_netlist


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.expected = {("U1", "1"): "VCC", ("C1", "1"): "VCC", ("U1", "2"): "GND", ("C1", "2"): "GND"}

    def test_equal(self):
        self.assertEqual(compare_netlists(self.expected, self.expected)["status"], "PASS")

    def test_open_short_and_extra_missing_pins(self):
        actual = dict(self.expected)
        actual[("U1", "1")] = "GND"
        del actual[("C1", "2")]
        actual[("U2", "1")] = "GND"
        report = compare_netlists(self.expected, actual)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["missing_pins"], [("C1", "2")])
        self.assertEqual(report["extra_pins"], [("U2", "1")])
        self.assertTrue(report["split_nets"])
        self.assertTrue(report["merged_nets"])

    def test_net_rename_is_strict_by_default(self):
        actual = {p: "N_" + n for p, n in self.expected.items()}
        self.assertEqual(compare_netlists(self.expected, actual)["status"], "FAIL")
        report = compare_netlists(self.expected, actual, True)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(len(report["renamed_nets"]), 2)

    def test_bad_csv_and_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p, q = Path(d, "a.csv"), Path(d, "b.csv")
            p.write_text("net,ref,pin\nVCC,U1,1\n", encoding="utf8")
            q.write_text("net,ref,pin\nVCC,U1,1\nGND,U1,1\n", encoding="utf8")
            with self.assertRaises(ValueError):
                load_netlist(q)
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/design_check.py"), "netlist", str(p), str(q)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["status"], "ERROR")
            q.write_text("net,ref,pin\n", encoding="utf8")
            with self.assertRaises(ValueError):
                load_netlist(q)


    def test_cli_refuses_same_file_and_hashes_exact_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            p, q = Path(d, "expected.csv"), Path(d, "actual.csv")
            a = b"net,ref,pin\nVCC,U1,1\n"
            b = a.replace(b"\n", b"\r\n")
            p.write_bytes(a)
            q.write_bytes(b)
            def run(actual):
                proc = subprocess.run([sys.executable, str(ROOT / "scripts/design_check.py"),
                                       "netlist", str(p), str(actual)], capture_output=True, text=True)
                return proc.returncode, json.loads(proc.stdout)
            self.assertEqual(run(p)[0], 2)
            code, report = run(q)
            self.assertEqual(code, 0)
            self.assertEqual(report["sha256"], {"expected": hashlib.sha256(a).hexdigest(),
                                               "actual": hashlib.sha256(b).hexdigest()})


class PlacementTest(unittest.TestCase):
    def fixture(self):
        return {"unit": "mm", "revision": "test", "geometry_source": "synthetic",
                "points": {"U1.1": [0, 0], "C1.1": [3, 4]},
                "rules": [{"id": "x", "a": "U1.1", "b": "C1.1", "max_mm": 5, "source": "test"}]}

    def test_pass_fail_unknown(self):
        d = self.fixture()
        r = check_placement(d)
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["rules"][0]["distance_mm"], 5)
        d["rules"][0]["max_mm"] = 4
        self.assertEqual(check_placement(d)["status"], "FAIL")
        del d["points"]["U1.1"]
        self.assertEqual(check_placement(d)["status"], "UNKNOWN")

    def test_overflowing_distance_rejected(self):
        d = self.fixture()
        d["points"].update({"U1.1": [1e308, 0], "C1.1": [-1e308, 0]})
        with self.assertRaises(ValueError):
            check_placement(d)

    def test_bad_rules(self):
        for change in ({"max_mm": -1}, {"min_mm": 6}, {"max_mm": float("nan")}, {"source": ""}):
            d = self.fixture()
            d["rules"][0].update(change)
            with self.assertRaises(ValueError):
                check_placement(d)


if __name__ == "__main__":
    unittest.main()
