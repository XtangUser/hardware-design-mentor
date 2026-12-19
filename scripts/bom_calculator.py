#!/usr/bin/env python3
"""Summarize an editable, single-currency BOM. Never assume missing costs are zero."""
import argparse
import csv
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path

FIELDS = "item category basis qty spare_pct moq pack break_qty price_low price_high status currency price_scope evidence".split()
CATEGORIES = ("hardware", "software", "testing")
STATUSES = ("quote", "estimate", "unknown")


def number(value, field):
    try:
        out = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{field}: not a number") from None
    if not out.is_finite() or out < 0:
        raise ValueError(f"{field}: expected a finite, nonnegative number")
    return out


def integer(value, field):
    out = number(value, field)
    if out < 1 or out != out.to_integral_value():
        raise ValueError(f"{field}: expected a positive integer")
    return int(out)


def load(path):
    groups = defaultdict(dict)
    currencies = set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if (len(reader.fieldnames or []) != len(FIELDS)
                or set(reader.fieldnames or []) != set(FIELDS)):
            raise ValueError("unexpected BOM header; start from assets/BOM_TEMPLATE.csv")
        for line, raw in enumerate(reader, 2):
            try:
                if None in raw or any(v is None for v in raw.values()):
                    raise ValueError("incorrect column count")
                r = {k: v.strip() for k, v in raw.items()}
                key = r["item"]
                if (not key or r["category"] not in CATEGORIES or r["status"] not in STATUSES
                        or r["basis"] not in ("per_unit", "per_batch")
                        or r["price_scope"] != "normalized"):
                    raise ValueError("invalid item/category/status/basis or price_scope")
                if len(r["currency"]) != 3 or not r["currency"].isascii() or not r["currency"].isalpha() or not r["currency"].isupper():
                    raise ValueError("currency must be a three-letter uppercase code")
                currencies.add(r["currency"])
                qty, moq, pack, tier = (integer(r[k], k) for k in ("qty", "moq", "pack", "break_qty"))
                spare = number(r["spare_pct"], "spare_pct")
                spec = (r["category"], r["basis"], qty, spare, moq, pack)
                if groups[key] and next(iter(groups[key].values()))[0] != spec:
                    raise ValueError(f"inconsistent quantity terms across tiers of {key}")
                if tier in groups[key]:
                    raise ValueError(f"duplicate quantity break for {key}")
                bounds = None
                state = r["status"]
                if state == "unknown":
                    if r["price_low"] or r["price_high"]:
                        raise ValueError("price must be blank when unknown")
                else:
                    if not r["evidence"]:
                        raise ValueError("quote and estimate need evidence or a basis")
                    low = number(r["price_low"], "price_low")
                    high = number(r["price_high"], "price_high")
                    if low > high or (state == "quote" and low != high):
                        raise ValueError("invalid range; quote must have one exact price")
                    bounds = (low, high)
                groups[key][tier] = (spec, bounds, state)
            except ValueError as exc:
                raise ValueError(f"line {line}: {exc}") from None
    if len(currencies) != 1:
        raise ValueError("BOM must be nonempty and use one currency")
    return currencies.pop(), groups


def calculate(groups, units):
    for item, tiers in groups.items():
        (category, basis, qty, spare, moq, pack), _, _ = next(iter(tiers.values()))
        planned = qty * (units if basis == "per_unit" else 1)
        wanted = int((planned * (1 + spare / 100)).to_integral_value(rounding=ROUND_CEILING))
        ordered = (max(wanted, moq) + pack - 1) // pack * pack
        active = max((break_qty for break_qty in tiers if break_qty <= ordered), default=None)
        _, bounds, state = tiers[active] if active is not None else (None, None, "unknown")
        cost = None if bounds is None else tuple(n * ordered for n in bounds)
        yield item, category, wanted, ordered, active, state, cost


def summarize(rows):
    low = sum((r[-1][0] for r in rows if r[-1] is not None), Decimal(0))
    high = sum((r[-1][1] for r in rows if r[-1] is not None), Decimal(0))
    return low, high, [r[0] for r in rows if r[-1] is None]


def money(low, high):
    return f"{low:.2f}" if low == high else f"{low:.2f}–{high:.2f}"


def report(currency, groups, units, detail=False):
    rows = list(calculate(groups, units))
    print(f"\n{units} 套 [{currency}]")
    if detail:
        for item, cat, wanted, ordered, tier, state, cost in rows:
            print(f"  {item} [{cat}] 需{wanted}/买{ordered}，档位={tier or '无'}，"
                  f"{state}，批次={money(*cost) if cost is not None else '未核实'}")
    for cat in (*CATEGORIES, "all"):
        selected = rows if cat == "all" else [r for r in rows if r[1] == cat]
        if not selected:
            print(f"  {cat}: 未列项（不是零成本）")
            continue
        low, high, missing = summarize(selected)
        estimated = [r[0] for r in selected if r[5] == "estimate"]
        if missing or (cat == "all" and any(not any(r[1] == c for r in rows) for c in CATEGORIES)):
            partial = (f"已计小计 {money(low, high)}；已计均摊 {money(low/units, high/units)}"
                       if any(r[-1] is not None for r in selected) else "暂无可计金额")
            print(f"  {cat}: {partial}；"
                  f"完整成本未核实；缺价项：{'、'.join(missing) or '无（有未列类别）'}")
        else:
            print(f"  {cat}: 批次 {money(low, high)}；每套 {money(low/units, high/units)}")
        if estimated:
            print(f"    含工程估算：{'、'.join(estimated)}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bom", type=Path)
    p.add_argument("--units", nargs="+", type=int, default=[1, 10, 100])
    p.add_argument("--detail", action="store_true")
    args = p.parse_args()
    try:
        if any(n < 1 for n in args.units):
            raise ValueError("units must be positive")
        currency, groups = load(args.bom)
        for n in args.units:
            report(currency, groups, n, args.detail)
    except (ValueError, OSError, csv.Error, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
