#!/usr/bin/env python3
"""Check recorded native drawing evidence, not live catalog/library truth."""
import argparse
import csv
from copy import deepcopy
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse


def unique_key(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip() == value


def https_url(value, host=None):
    if not nonempty(value):
        return False
    p = urlparse(value)
    return (p.scheme == "https" and bool(p.hostname) and not p.username
            and not p.password and (host is None or p.hostname == host)
            and p.path not in ("", "/"))


def date_ok(value):
    try:
        return nonempty(value) and date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def check_part(part, label):
    """Status is an evidence-record gate; it does not authenticate sources."""
    errors = []
    def require(condition, name):
        if not condition:
            errors.append(f"{label}: {name}")
    for k in ("maker", "mpn", "footprint", "name", "value"):
        require(nonempty(part.get(k)), f"missing {k}")
    require(https_url(part.get("datasheet")), "missing datasheet URL")
    s = part.get("selection", {})
    if not isinstance(s, dict):
        return [f"{label}: invalid selection"]
    require(date_ok(s.get("checked_date")), "missing/invalid evidence date")
    require(s.get("technical_status") == "confirmed" and nonempty(s.get("technical_evidence")),
            "technical evidence not confirmed")
    require(s.get("pin_status") == "confirmed" and nonempty(s.get("pin_evidence")),
            "symbol/footprint/pin map not confirmed")
    native = s.get("native", {})
    if not isinstance(native, dict):
        return errors + [f"{label}: invalid native record"]
    require(native.get("status") == "confirmed" and nonempty(native.get("evidence"))
            and nonempty(native.get("version")), "native professional library not confirmed")
    require(native.get("mpn") == part.get("mpn") and native.get("maker") == part.get("maker")
            and native.get("footprint") == part.get("footprint"),
            "native identity/footprint does not match")
    require(native.get("pins") == part.get("pins"), "native physical pin map mismatch")
    route = s.get("route", "mall")
    if route == "mall":
        mall = s.get("mall", {})
        if not isinstance(mall, dict):
            return errors + [f"{label}: invalid mall record"]
        code = mall.get("lcsc")
        require(isinstance(code, str) and re.fullmatch(r"C[1-9][0-9]*", code)
                and native.get("lcsc") == code, "C code missing or native code mismatch")
        require(mall.get("status") == "confirmed" and mall.get("mpn") == part.get("mpn")
                and mall.get("maker") == part.get("maker") and nonempty(mall.get("evidence")),
                "domestic mall identity not confirmed")
        require(https_url(mall.get("url"), "item.szlcsc.com"), "not a domestic mall product URL")
        require(mall.get("availability") in ("in_stock", "orderable", "unknown"),
                "unavailable, discontinued or unrecorded supply; replace")
        if isinstance(part.get("source"), dict) and part["source"].get("lcsc"):
            require(part["source"]["lcsc"] == code, "legacy source C code conflicts")
    elif route == "exception":
        require(s.get("exception_status") == "approved" and nonempty(s.get("approval_evidence"))
                and nonempty(s.get("exception_reason")), "no explicit user exception approval")
        require(https_url(s.get("alternate_url")) and nonempty(s.get("alternate_evidence"))
                and s.get("alternate_availability") in ("in_stock", "orderable"),
                "exception supply not confirmed")
        require(native.get("lcsc") in (None, ""), "exception must not assert a C code")
    else:
        require(False, "invalid sourcing route")
    if "replacement_for" in s:
        require(nonempty(s.get("replacement_for")) and s.get("replacement_status") == "confirmed"
                and nonempty(s.get("replacement_evidence")),
                "replacement equivalence/recalculation missing")
    return errors


def check(data, sheet):
    errors, rows = [], []
    all_parts, all_components = data["parts"], data["components"]
    if not isinstance(all_parts, dict) or not isinstance(all_components, dict):
        raise ValueError("parts/components must be mappings")
    placed = {ref: c for ref, c in all_components.items() if c.get("sheet") == sheet}
    if not placed:
        return [f"{sheet}: empty or missing sheet"], rows
    parts_used = {}
    for ref, c in placed.items():
        if not re.fullmatch(r"[A-Za-z]+[0-9]+", ref):
            errors.append(f"{ref}: invalid reference")
        key = c["part"]
        part = all_parts[key]
        parts_used[key] = part
        pins, nets = part["pins"], c["nets"]
        if not isinstance(pins, dict) or not isinstance(nets, dict) or not pins or set(pins) != set(nets):
            errors.append(f"{ref}: every physical pin needs a net or explicit NC")
            continue
        required = set(part.get("required", []))
        if not required <= set(pins):
            errors.append(f"{ref}: mandatory pin absent")
        for pin, name in pins.items():
            net = nets[pin]
            if not nonempty(pin) or not nonempty(name):
                errors.append(f"{ref}.{pin}: invalid physical pin/name")
            if net is None:
                if pin in required or not nonempty(c.get("nc_reason", {}).get(pin)):
                    errors.append(f"{ref}.{pin}: required pin or undocumented NC")
            elif not nonempty(net):
                errors.append(f"{ref}.{pin}: invalid net")
            else:
                rows.append({"net": net, "ref": ref, "pin": pin})
    for key, part in parts_used.items():
        errors.extend(check_part(part, key))
    codes = {}
    for key, part in parts_used.items():
        sel = part.get("selection", {})
        if isinstance(sel, dict) and sel.get("route", "mall") == "mall" and isinstance(sel.get("mall", {}), dict):
            code = sel.get("mall", {}).get("lcsc")
            identity = (part.get("maker"), part.get("mpn"), part.get("footprint"))
            if isinstance(code, str) and code:
                if code in codes and codes[code] != identity:
                    errors.append(f"{key}: same C code assigned to different identities")
                codes[code] = identity
    ports = data.get("ports", {}).get(sheet, {})
    if not isinstance(ports, dict) or any(not nonempty(k) or not nonempty(v) for k, v in ports.items()):
        raise ValueError("ports must map each declared net to a destination/use")
    counts = Counter(r["net"] for r in rows)
    for net in ports:
        if net not in counts:
            errors.append(f"{net}: declared port has no pin on this sheet")
    for net, count in counts.items():
        if count == 1 and net not in ports:
            errors.append(f"{net}: one-ended net with no explicit sheet port")
    return errors, rows


def record_native_miss(data, ref, evidence):
    """Invalidate every occurrence of the reported exact library part without rewiring."""
    if not nonempty(evidence):
        raise ValueError("record the actual search result")
    updated = deepcopy(data)
    part = updated["parts"][updated["components"][ref]["part"]]
    native = part.setdefault("selection", {}).setdefault("native", {})
    native.update(status="not_found", evidence=evidence)
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sheet")
    mode.add_argument("--record-native-miss", metavar="REF",
                      help="print amended circuit JSON to stdout; do not overwrite input")
    parser.add_argument("--evidence", help="actual observed search result and client context")
    parser.add_argument("--netlist", type=Path, help="optional expected netlist on successful record check")
    args = parser.parse_args()
    try:
        if args.netlist and args.netlist.resolve() == args.circuit.resolve():
            raise ValueError("netlist must not overwrite circuit")
        if args.netlist and args.netlist.exists():
            raise ValueError("netlist already exists; use a new versioned path")
        data = json.loads(args.circuit.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_key)
        if args.record_native_miss:
            if args.netlist:
                raise ValueError("cannot emit expected netlist with a missing device")
            print(json.dumps(record_native_miss(data, args.record_native_miss, args.evidence),
                             ensure_ascii=False, indent=2))
            return 0
        if args.evidence:
            raise ValueError("--evidence requires --record-native-miss")
        errors, rows = check(data, args.sheet)
        if errors:
            print("BLOCKED — not ready for drawing")
            print("\n".join(errors))
            return 1
        if args.netlist:
            with args.netlist.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["net", "ref", "pin"])
                writer.writeheader()
                writer.writerows(rows)
        print("RECORD_CHECK_PASS — recorded evidence/structure only; not live verification, ERC or production approval")
        print(f"sheet: {args.sheet}; connected pins: {len(rows)}")
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"ERROR — {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
