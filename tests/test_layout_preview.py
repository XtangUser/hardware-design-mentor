import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("layout_preview", ROOT / "scripts/layout_preview.py")
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)


def fixture():
    return json.loads((ROOT/"assets/example_pad_layout.json").read_text())


class PadPreviewTest(unittest.TestCase):
    def test_full_cli_and_schematic_crosscheck(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            subprocess.run([sys.executable, str(ROOT/"scripts/schematic_preview.py"),
                            str(ROOT/"assets/example_circuit.json"), tmp], check=True)
            subprocess.run([sys.executable, str(ROOT/"scripts/layout_preview.py"),
                            str(ROOT/"assets/example_pad_layout.json"), str(out/"pcb.html"),
                            "--pins",str(out/"pin_connections.csv"),"--report",str(out/"report.json"),
                            "--coordinates",str(out/"coordinates.csv")], check=True)
            report=json.loads((out/"report.json").read_text())
            self.assertEqual(set(report["pads"]), {"J1.1","J1.2","J1.3","R1.1","R1.2","C1.1","C1.2"})
            self.assertEqual(len(report["vias"]),1)
            self.assertEqual(len(report["trial"]),4)
            self.assertTrue(all("未标为已核验" in i for i in report["issues"]))
            self.assertFalse((out/"coordinates.csv").exists())
            self.assertIn("PCB 焊盘与关键路径预演",(out/"pcb.html").read_text())

    def test_same_layer_crossing_and_keepout(self):
        d=fixture()
        d["routes"][-1]["path"]=[[7,10.46,"top"],[11,17,"top"],[24,17,"top"],[23.8,13,"top"]]
        d["keepouts"].append({"x":13,"y":15.54,"w":1,"h":1})
        issues=layout.load_pads(d)["issues"]
        self.assertTrue(any("同层试布间距" in i for i in issues),issues)
        self.assertTrue(any("靠近禁铜区" in i for i in issues),issues)

    def test_stale_endpoint_after_drag_and_bad_pad_map(self):
        d=fixture()
        d["parts"][1]["x"]+=1
        with self.assertRaisesRegex(ValueError,"endpoint.*displaced"):
            layout.load_pads(d)
        with self.assertRaisesRegex(ValueError,"disagrees"):
            layout.load_pads(fixture(),{("J1","1"):"WRONG"})

    def test_pad_geometry_bottom_mirror_and_rotation(self):
        d=fixture()
        d["routes"]=[]
        p=d["parts"][1]
        p.update(side="bottom",angle=90)
        pads=layout.load_pads(d)["pads"]
        self.assertAlmostEqual(pads["R1.1"]["x"],p["x"])
        self.assertAlmostEqual(pads["R1.1"]["y"],p["y"]+.8)
        self.assertEqual(pads["R1.1"]["layers"],["bottom"])
        self.assertEqual(pads["J1.1"]["layers"],["bottom","top"])

    def test_wrong_origin_or_rotation_blocks_csv(self):
        d=fixture()
        d["parts"][1]["angle"]=90
        d["calibration"]={"origin":[100,50],"axes":[1,-1],"rotation":{"top":{"sign":-1,"zero":5}},
                          "eda_version":"fixture only","evidence":"test-only anchors","tolerance_mm":.02,"tolerance_deg":.1,
                          "anchors":[{"ref":"J1","xy":[107,37],"angle":5},{"ref":"R1","xy":[117,34.46],"angle":275}]}
        self.assertIsNotNone(layout.coordinate_rows(d,[])[0])
        bad=copy.deepcopy(d)
        bad["calibration"]["axes"][1]=1
        self.assertIsNone(layout.coordinate_rows(bad,[])[0])
        d["calibration"]["anchors"][1]["angle"]=95
        self.assertIsNone(layout.coordinate_rows(d,[])[0])

    def test_pads_overlap_and_routing_clearance(self):
        d=fixture()
        d["routes"]=[]
        d["parts"][1]["pads"][1]["x"]=-.7
        issues=layout.load_pads(d)["issues"]
        self.assertIn("R1.1/R1.2 焊盘间距候选冲突",issues)
        self.assertEqual(layout.near((0,0),(2,2),(2,0),(0,2)),0)
        self.assertAlmostEqual(layout.near((0,0),(2,0),(0,1),(2,1)),1)

    def test_pair_skew_and_layer_change_refusal(self):
        d=fixture()
        d["diff_pairs"]=[{"nets":["VIN","GND"],"max_skew_mm":.2}]
        self.assertTrue(any("长度差超过" in i for i in layout.load_pads(d)["issues"]))
        d["routes"][-1]["path"][2][0]+=.5
        with self.assertRaisesRegex(ValueError,"layer change"):
            layout.load_pads(d)


if __name__ == "__main__":
    unittest.main()
