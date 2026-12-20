import copy
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import selection_gate as gate


def fixture():
    """Synthetic evidence records for validator tests, not real parts or URLs."""
    data = json.loads((ROOT / "assets/example_circuit.json").read_text())
    for i, part in enumerate(data["parts"].values(), 1):
        code = f"C90000000{i}"
        part["selection"] = {
            "route": "mall", "checked_date": "2026-12-20",
            "technical_status": "confirmed", "technical_evidence": "synthetic design record",
            "pin_status": "confirmed", "pin_evidence": "synthetic pin record",
            "mall": {"status": "confirmed", "maker": part["maker"], "mpn": part["mpn"],
                     "lcsc": code, "url": f"https://item.szlcsc.com/{i}.html",
                     "evidence": "synthetic recorded match", "availability": "unknown"},
            "native": {"status": "confirmed", "maker": part["maker"], "mpn": part["mpn"],
                       "lcsc": code, "version": "synthetic professional client",
                       "evidence": "synthetic native result",
                       "footprint": part["footprint"], "pins": copy.deepcopy(part["pins"])}
        }
    return data


SHEET = "低压 RC 演练"


class GateTest(unittest.TestCase):
    def assertBlocked(self, data, reason):
        errors, _ = gate.check(data, SHEET)
        self.assertTrue(any(reason in e for e in errors), errors)

    def test_unknown_price_and_stock_quantity_are_not_drawing_blockers(self):
        errors, rows = gate.check(fixture(), SHEET)
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 7)

    def test_historical_example_is_not_ready(self):
        data = json.loads((ROOT / "assets/example_circuit.json").read_text())
        self.assertBlocked(data, "native professional library not confirmed")

    def test_domestic_listing_is_not_native_library_confirmation(self):
        data = fixture()
        data["parts"]["header"]["selection"]["native"]["status"] = "not_found"
        self.assertBlocked(data, "native professional library not confirmed")

    def test_lcsc_international_or_portal_is_not_domestic_product(self):
        for url in ["https://www.lcsc.com/product-detail/C123.html",
                    "https://jlcpcb.com/partdetail/C123",
                    "https://item.szlcsc.com/", "https://item.szlcsc.com.fake.test/1.html"]:
            with self.subTest(url=url):
                data = fixture()
                data["parts"]["header"]["selection"]["mall"]["url"] = url
                self.assertBlocked(data, "not a domestic mall product URL")

    def test_wrong_code_mpn_maker_and_footprint(self):
        for key, value, msg in [("lcsc", "C123", "C code"),
                                ("mpn", "wrong", "native identity"),
                                ("maker", "wrong", "native identity"),
                                ("footprint", "wrong", "native identity"),
                                ("pins", {"1": "wrong"}, "native physical pin map")]:
            with self.subTest(key=key):
                data = fixture()
                data["parts"]["header"]["selection"]["native"][key] = value
                self.assertBlocked(data, msg)

    def test_wrong_domestic_identity_or_missing_number(self):
        for key, value, msg in [("mpn", "other", "domestic mall identity"),
                                ("maker", "other", "domestic mall identity"),
                                ("lcsc", "", "C code")]:
            data = fixture()
            data["parts"]["header"]["selection"]["mall"][key] = value
            self.assertBlocked(data, msg)

    def test_known_out_of_stock_or_discontinued(self):
        for availability in ("out_of_stock", "discontinued", "unavailable", ""):
            data = fixture()
            data["parts"]["r"]["selection"]["mall"]["availability"] = availability
            self.assertBlocked(data, "unavailable")

    def test_missing_replacement_check(self):
        data = fixture()
        sel = data["parts"]["r"]["selection"]
        sel["replacement_for"] = "synthetic old part"
        self.assertBlocked(data, "replacement equivalence")
        sel.update(replacement_status="confirmed", replacement_evidence="synthetic comparison and recalculation")
        self.assertEqual(gate.check(data, SHEET)[0], [])

    def test_explicit_exception_approval_and_supply(self):
        data = fixture()
        sel = data["parts"]["header"]["selection"]
        sel["route"] = "exception"
        sel["native"]["lcsc"] = ""
        self.assertBlocked(data, "no explicit user exception")
        sel.update(exception_status="approved", approval_evidence="synthetic approval", exception_reason="synthetic specialty item",
                   alternate_url="https://example.invalid/part", alternate_evidence="synthetic alternate record",
                   alternate_availability="orderable")
        self.assertEqual(gate.check(data, SHEET)[0], [])
        sel["alternate_availability"] = "unknown"
        self.assertBlocked(data, "exception supply")

    def test_inconsistent_old_source_and_duplicate_code(self):
        data = fixture()
        data["parts"]["r"]["source"] = {"lcsc": "C1"}
        self.assertBlocked(data, "legacy source C code conflicts")
        data = fixture()
        c = data["parts"]["r"]["selection"]["mall"]["lcsc"]
        data["parts"]["c"]["selection"]["mall"]["lcsc"] = c
        data["parts"]["c"]["selection"]["native"]["lcsc"] = c
        self.assertBlocked(data, "same C code assigned to different identities")

    def test_pin_and_one_ended_net(self):
        data = fixture()
        del data["components"]["J1"]["nets"]["1"]
        self.assertBlocked(data, "every physical pin")
        data = fixture()
        data["components"]["J1"]["nets"]["1"] = "EXT"
        self.assertBlocked(data, "one-ended net")
        data["ports"] = {SHEET: {"EXT": "external connection", "VIN": "power page"}}
        self.assertEqual(gate.check(data, SHEET)[0], [])

    def test_required_nc_and_undocumented_nc(self):
        data = fixture()
        data["components"]["J1"]["nets"]["1"] = None
        self.assertBlocked(data, "required pin")
        data["parts"]["header"]["required"].remove("1")
        self.assertBlocked(data, "undocumented NC")
        data["components"]["J1"]["nc_reason"] = {"1": "synthetic intentionally unused"}
        data["ports"] = {SHEET: {"VIN": "external page"}}
        self.assertEqual(gate.check(data, SHEET)[0], [])

    def test_cli_only_writes_expected_netlist_on_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            p = pathlib.Path(temp)
            source, out = p / "circuit.json", p / "expected.csv"
            cmd = [sys.executable, str(ROOT / "scripts/selection_gate.py"), str(source),
                   "--sheet", SHEET, "--netlist", str(out)]
            data = fixture()
            data["parts"]["header"]["selection"]["native"]["status"] = "not_found"
            source.write_text(json.dumps(data))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)
            self.assertFalse(out.exists())
            source.write_text(json.dumps(fixture()))
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn("RECORD_CHECK_PASS", result.stdout.decode())
            self.assertEqual(out.read_text().splitlines()[0], "net,ref,pin")
            self.assertEqual(set(p.iterdir()), {source, out})
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
