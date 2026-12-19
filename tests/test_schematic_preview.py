import copy
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import schematic_preview as schematic


def example():
    return json.loads((ROOT / "assets/example_circuit.json").read_text())


class SchematicTest(unittest.TestCase):
    def test_outputs_share_connections_and_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = example()
            schematic.generate(data, folder)
            def read(name):
                return list(csv.DictReader(io.StringIO((folder / name).read_text())))
            pins = read("pin_connections.csv")
            netlist = read("netlist.csv")
            bom = read("BOM.csv")
            rendered = ElementTree.parse(folder / "schematic.svg")
            ns = {"s": "http://www.w3.org/2000/svg"}
            actual = {(ref.attrib["data-ref"], pin.attrib["data-pin"], pin.attrib["data-net"])
                      for ref in rendered.findall(".//s:g[@data-ref]", ns)
                      for pin in ref.findall("s:g[@data-pin]", ns)}
            self.assertEqual(actual, {(row["ref"], row["pin"], row["net"]) for row in pins})
            self.assertEqual(actual, {(row["ref"], row["pin"], row["net"]) for row in netlist})
            self.assertEqual({row["ref"] for row in bom}, set(data["components"]))
            self.assertTrue(all(row["status"] == "unknown" and not row["unit_price"] for row in bom))

    def test_overview_and_region_share_identical_wires(self):
        data = example()
        components = data["components"]
        components["J1"].update(sheet="电源", region="输入")
        components["R1"].update(sheet="电源", region="滤波")
        components["C1"].update(sheet="电源", region="滤波")
        data["notes"] = {"电源": {"滤波": ["测试文字"]}}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            schematic.generate(data, folder)
            doc = (folder / "schematic.html").read_text()
            self.assertEqual(doc.count('data-ref="J1"'), 2)
            self.assertEqual(doc.count('data-ref="R1"'), 2)
            self.assertEqual(doc.count('data-focus='), 2)
            self.assertLess(doc.index("data-focus"), doc.index("<article>"))
            self.assertIn("02 · 滤波", doc)
            self.assertIn("测试文字", doc)
            self.assertIn("本页 3 件", doc)
            self.assertIn("本页成本不作完整报价", doc)
            svg = (folder / "schematic.svg").read_text()
            self.assertEqual(svg.count('data-ref="C1"'), 1)

    def test_cross_page_and_recompute_after_rewire(self):
        data = example()
        for ref, c in data["components"].items():
            c["sheet"] = "接线" if ref == "J1" else "滤波"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            schematic.generate(data, folder)
            html = folder / "schematic.html"
            self.assertIn("VIN → 滤波", html.read_text())
            data["components"]["J1"]["nets"]["1"] = "FILTER_IN"
            data["components"]["R1"]["nets"]["1"] = "FILTER_IN"
            schematic.generate(data, folder)
            self.assertIn("FILTER_IN → 滤波", html.read_text())
            self.assertNotIn('data-net="VIN"', html.read_text())
            self.assertIn("FILTER_IN", (folder / "netlist.csv").read_text())

    def test_blocks_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"R1": {}, "R1": {}}', object_pairs_hook=schematic.unique)

    def test_blocks_bad_pin_or_nc(self):
        for name in ("R1", "C1"):
            data = example()
            data["components"][name]["nets"]["4"] = "GND"
            with self.assertRaisesRegex(ValueError, "every pin"):
                schematic.compile_circuit(data)
            data = example()
            data["components"][name]["nets"]["2"] = None
            with self.assertRaisesRegex(ValueError, "required"):
                schematic.compile_circuit(data)

    def test_blocks_dangling_single_pin_net(self):
        data = example()
        data["components"]["J1"]["nets"]["1"] = "VIN_typo"
        with self.assertRaisesRegex(ValueError, "one-ended"):
            schematic.compile_circuit(data)

    def test_blocks_unverified_and_wrong_sku(self):
        data = example()
        data["mode"] = "review"
        with self.assertRaisesRegex(ValueError, "unverified"):
            schematic.compile_circuit(data)
        data = example()
        data["parts"]["c"]["source"] = dict(status="quote", url="https://example.invalid/",
            date="2026-12-19", tax="测试", stock="测试", channel="LCSC", lcsc="C123",
            mpn="wrong", currency="CNY", tiers={"1": ["1", "1"]})
        with self.assertRaisesRegex(ValueError, "exact MPN"):
            schematic.compile_circuit(data)

    def test_untrusted_input_is_escaped(self):
        data = copy.deepcopy(example())
        data["title"] = "<script>alert(1)</script>"
        with tempfile.TemporaryDirectory() as tmp:
            schematic.generate(data, Path(tmp))
            text = (Path(tmp) / "schematic.html").read_text()
            self.assertNotIn(data["title"], text)
            self.assertIn("&lt;script&gt;", text)


if __name__ == "__main__":
    unittest.main()
