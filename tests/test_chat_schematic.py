"""Electrical drawing regression fixtures only; no vendor or native library evidence."""
from copy import deepcopy
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
from test_selection_gate import fixture
from selection_gate import check, record_native_miss
from schematic_preview import chat_regions, png_in_memory

SHEET = "电源"
NS = {"s": "http://www.w3.org/2000/svg"}


def power_case(rtk):
    obj = fixture()
    prot = {"name": "保险丝" if rtk else "磁珠", "mpn": "FIXTURE-ONLY",
            "value": "1 A" if rtk else "滤波", "symbol": "fuse" if rtk else "inductor",
            "pins": {"1": "输入", "2": "输出"}, "required": ["1", "2"]}
    obj["parts"]["r"].update(prot)
    # This invalidates the old MPN and intentionally prevents formal placement.
    obj["parts"]["c"].update(mpn="FIXTURE-CAP", value="47 µF", symbol="polar_capacitor", pins={"1": "+", "2": "-"})
    if rtk:
        obj["parts"]["tvs"] = {**obj["parts"]["c"], "mpn": "FIXTURE-TVS",
                               "symbol": "diode", "value": "单向 TVS", "pins": {"1": "A", "2": "K"}}
    out = "VIN_PROTECTED" if rtk else "USB_5V_FILTERED"
    refs = {"J1": ("header", {"1": "VIN", "2": out, "3": "GND"}),
            ("F1" if rtk else "FB1"): ("r", {"1": "VIN", "2": out}),
            "C1": ("c", {"1": out, "2": "GND"})}
    if rtk:
        refs["D1"] = ("tvs", {"1": "GND", "2": out})
    obj["components"] = {r: dict(part=p, nets=n, sheet=SHEET, region="接口" if r=="J1" else "保护与滤波")
                         for r, (p, n) in refs.items()}
    return obj


class ChatSchematicTest(unittest.TestCase):
    def test_rtk_input_and_usb_filter(self):
        for rtk in (True, False):
            with self.subTest(rtk=rtk):
                data = power_case(rtk)
                payload = chat_regions(data, SHEET, draft=True)
                self.assertEqual(len(payload["regions"]), 2)
                actual = {}
                for region in payload["regions"]:
                    xml = ET.fromstring(region["svg"])
                    symbols = xml.findall(".//s:g[@data-ref]", NS)
                    self.assertEqual({s.attrib["data-ref"] for s in symbols}, {p["ref"] for p in region["parts"]})
                    self.assertTrue(all(p["lcsc"] is None for p in region["parts"]))
                    self.assertIn("草案", region["svg"])
                    for symbol in symbols:
                        actual[symbol.attrib["data-ref"]] = {
                            pin.attrib["data-pin"]: pin.attrib["data-net"]
                            for pin in symbol.findall("./s:g[@data-pin]", NS)}
                self.assertEqual(actual, {ref: c["nets"] for ref, c in data["components"].items()})
                self.assertEqual(payload, chat_regions(data, SHEET, draft=True))
                self.assertIn("m-5 -5v10", payload["regions"][1]["svg"])
                with self.assertRaises(ValueError):
                    chat_regions(data, SHEET)

    def test_polarity_is_not_automatically_swapped(self):
        data = power_case(True)
        data["parts"]["c"]["left"] = ["2"]
        with self.assertRaisesRegex(ValueError, "must be positive"):
            chat_regions(data, SHEET, draft=True)

    def test_user_miss_blocks_and_replacement_updates_only_affected_design(self):
        data = fixture()
        original = deepcopy(data)
        sheet = data["components"]["C1"]["sheet"]
        self.assertFalse(check(data, sheet)[0])
        revoked = record_native_miss(data, "C1", "目标客户端按准确型号搜索未找到")
        self.assertEqual(data, original)
        self.assertEqual(revoked["components"], original["components"])
        self.assertEqual(revoked["parts"]["r"], original["parts"]["r"])
        self.assertIn("native professional library not confirmed", " ".join(check(revoked, sheet)[0]))
        with self.assertRaisesRegex(ValueError, "page not ready"):
            chat_regions(revoked, sheet)
        cap = revoked["parts"]["c"]
        old = cap["mpn"]
        cap["mpn"] = "SYNTHETIC-REPLACEMENT"
        rec = cap["selection"]
        rec.update(replacement_for=old, replacement_status="confirmed",
                   replacement_evidence="fixture: same terminal function, capacitance and dimensions verified")
        for kind in ("native", "mall"):
            rec[kind].update(status="confirmed", mpn=cap["mpn"], lcsc="C990001", evidence="test-only")
        self.assertFalse(check(revoked, sheet)[0])
        regions = chat_regions(revoked, sheet)["regions"]
        self.assertIn("SYNTHETIC-REPLACEMENT", regions[-1]["svg"])
        self.assertEqual(regions[-1]["parts"][-1]["lcsc"], "C990001")
        self.assertEqual(revoked["components"], original["components"])

    def test_cli_writes_no_artifacts_and_preserves_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            data = Path(d) / "circuit.json"
            data.write_text(json.dumps(power_case(True)), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT/"scripts/schematic_preview.py"), str(data),
                                   "--chat-sheet", SHEET, "--draft"], cwd=d, capture_output=True,
                                  text=True, check=True)
            self.assertEqual(len(json.loads(proc.stdout)["regions"]), 2)
            self.assertEqual(list(Path(d).iterdir()), [data])

    @unittest.skipUnless(shutil.which("inkscape"), "optional raster renderer not installed")
    def test_png_fallback(self):
        image = chat_regions(power_case(False), SHEET, draft=True)["regions"][0]["svg"]
        self.assertTrue(png_in_memory(image).startswith("iVBORw0KGgo"))
