"""Local checks on normalized, independently acquired design data (not native ERC/DRC)."""
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path

LIMIT = "Normalized input only; not native ERC/DRC, routing, electrical or manufacturing verification."


def text_field(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}: nonempty string required")
    return value.strip()


def load_netlist(path, raw=None):
    """Map each unique physical pin to the nonempty connected net name."""
    pins = {}
    if raw is None:
        raw = Path(path).read_bytes()
    with io.StringIO(raw.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or len(reader.fieldnames) != 3 or set(reader.fieldnames) != {"net", "ref", "pin"}:
            raise ValueError(f"{path}: CSV must have net,ref,pin columns")
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"{path}:{reader.line_num}: malformed row")
            key = (text_field(row["ref"], "ref"), text_field(row["pin"], "pin"))
            net = text_field(row["net"], "net")
            if key in pins:
                raise ValueError(f"{path}:{reader.line_num}: duplicate pin {key}")
            pins[key] = net
    if not pins:
        raise ValueError(f"{path}: empty connected-pin netlist")
    return pins


def compare_netlists(expected, actual, allow_rename=False):
    def groups(data):
        result = {}
        for pin, net in data.items():
            result.setdefault(net, set()).add(pin)
        return result

    eg, ag = groups(expected), groups(actual)
    expected_sets = {frozenset(v): k for k, v in eg.items()}
    actual_sets = {frozenset(v): k for k, v in ag.items()}
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    splits, merges, renamed = [], [], []
    for net, pins in sorted(eg.items()):
        targets = sorted({actual[p] for p in pins if p in actual})
        if len(targets) > 1:
            splits.append({"expected_net": net, "actual_nets": targets})
    for net, pins in sorted(ag.items()):
        sources = sorted({expected[p] for p in pins if p in expected})
        if len(sources) > 1:
            merges.append({"actual_net": net, "expected_nets": sources})
    for pins, name in sorted(expected_sets.items(), key=lambda item: item[1]):
        if pins in actual_sets and actual_sets[pins] != name:
            renamed.append({"expected": name, "actual": actual_sets[pins]})
    topology_same = set(expected_sets) == set(actual_sets)
    ok = topology_same and (allow_rename or not renamed)
    return {"status": "PASS" if ok else "FAIL", "connectivity_same": topology_same,
            "missing_pins": missing, "extra_pins": extra, "split_nets": splits,
            "merged_nets": merges, "renamed_nets": renamed,
            "expected_pin_count": len(expected), "actual_pin_count": len(actual),
            "allow_rename": allow_rename, "limitation": LIMIT}


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}: finite numeric value required")
    return value


def check_placement(data):
    if not isinstance(data, dict) or data.get("unit") != "mm":
        raise ValueError("placement input must be an object in mm")
    revision = text_field(data.get("revision"), "revision")
    provenance = text_field(data.get("geometry_source"), "geometry_source")
    points = data.get("points")
    rules = data.get("rules")
    if not isinstance(points, dict) or not points or not isinstance(rules, list) or not rules:
        raise ValueError("nonempty points and rules required")
    coords = {}
    for key, point in points.items():
        text_field(key, "pad identifier")
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError(f"{key}: expected [x,y] from calibrated pad geometry")
        coords[key] = tuple(number(v, key) for v in point)
    seen = set()
    results = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("rule must be an object")
        rid = text_field(rule.get("id"), "rule id")
        if rid in seen:
            raise ValueError(f"duplicate rule id: {rid}")
        seen.add(rid)
        a, b = text_field(rule.get("a"), rid), text_field(rule.get("b"), rid)
        if a == b:
            raise ValueError(f"{rid}: endpoints must be different")
        source = text_field(rule.get("source"), f"{rid} source")
        low, high = rule.get("min_mm"), rule.get("max_mm")
        if low is None and high is None:
            raise ValueError(f"{rid}: min_mm or max_mm required")
        low = number(low, rid) if low is not None else None
        high = number(high, rid) if high is not None else None
        if (low is not None and low < 0) or (high is not None and high < 0) or (low is not None and high is not None and low > high):
            raise ValueError(f"{rid}: invalid distance range")
        if a not in coords or b not in coords:
            results.append({"id": rid, "a": a, "b": b, "status": "UNKNOWN", "reason": "pad geometry missing", "source": source})
            continue
        distance = math.dist(coords[a], coords[b])
        if not math.isfinite(distance):
            raise ValueError(f"{rid}: pad distance out of numeric range")
        ok = (low is None or distance >= low) and (high is None or distance <= high)
        results.append({"id": rid, "a": a, "b": b, "distance_mm": distance, "min_mm": low,
                        "max_mm": high, "status": "PASS" if ok else "FAIL", "source": source})
    statuses = {x["status"] for x in results}
    status = "FAIL" if "FAIL" in statuses else "UNKNOWN" if "UNKNOWN" in statuses else "PASS"
    return {"status": status, "revision": revision, "geometry_source": provenance,
            "rules": results, "limitation": LIMIT + " Pad center distance only; not copper length, edge clearance or loop area."}


def unique_json(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    net = sub.add_parser("netlist")
    net.add_argument("expected")
    net.add_argument("actual")
    net.add_argument("--allow-net-rename", action="store_true")
    geo = sub.add_parser("placement")
    geo.add_argument("input")
    args = parser.parse_args()
    try:
        if args.command == "netlist":
            expected_path, actual_path = Path(args.expected), Path(args.actual)
            if expected_path.samefile(actual_path):
                raise ValueError("expected and actual must be different input files")
            expected, actual = expected_path.read_bytes(), actual_path.read_bytes()
            report = compare_netlists(load_netlist(expected_path, expected), load_netlist(actual_path, actual), args.allow_net_rename)
            report["sha256"] = {"expected": digest(expected), "actual": digest(actual)}
        else:
            raw = Path(args.input).read_bytes()
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_json)
            report = check_placement(data)
            report["sha256"] = {"input": digest(raw)}
    except (ValueError, OSError, TypeError, OverflowError, csv.Error) as exc:
        report = {"status": "ERROR", "error": str(exc), "limitation": LIMIT}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2, "ERROR": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
