#!/usr/bin/env python3
"""Validate a circuit JSON and generate an offline reference schematic + CSVs."""
import argparse
import base64
import subprocess
import csv
from collections import Counter
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from html import escape
import io
import json
from pathlib import Path
import re
from urllib.parse import urlparse

import bom_calculator as costs

BOM = "ref name maker mpn lcsc footprint value stock datasheet offer checked status currency order_qty tier unit_price batch_cost".split()
PINS = "ref pin name net state".split()
SHAPES = {
    "resistor": '<rect x="72" y="41" width="36" height="14"/>',
    "inductor": '<path d="M60 48a7.5 10 0 0 1 15 0a7.5 10 0 0 1 15 0a7.5 10 0 0 1 15 0a7.5 10 0 0 1 15 0"/>',
    "fuse": '<rect x="72" y="40" width="36" height="16"/><path d="M72 48h36"/>',
    "switch": '<circle cx="72" cy="48" r="3"/><circle cx="108" cy="48" r="3"/><path d="M75 45l27-16"/>',
    "capacitor": '<path d="M84 32v32 M96 32v32"/>',
    "diode": '<path d="M76 32v32l26-16z M103 32v32"/>',
    "led": '<path d="M76 32v32l26-16z M103 32v32 M98 27l13-11h-7 M111 16v7 M111 32l13-11h-7 M124 21v7"/>',
}


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def required(record, *keys):
    for key in keys:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"missing or empty {key}")


def check_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("evidence URLs must be public HTTPS links")


def csv_text(rows, fields):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    # Preserve legitimate signal names in JSON/HTML; neutralize formulas in CSV viewers.
    for row in rows:
        writer.writerow({k: "'" + v if isinstance(v, str) and
                         v.lstrip().startswith(("=", "+", "-", "@")) else v
                         for k, v in ((k, row[k]) for k in fields)})
    return stream.getvalue()


def compile_circuit(data):
    required(data, "title", "currency")
    parts, placed = data["parts"], data["components"]
    if not placed or not parts:
        raise ValueError("empty circuit")
    mode = data.get("mode", "draft")
    if mode not in ("draft", "review"):
        raise ValueError("mode must be draft or review")
    pins, nets, counts = [], Counter(), Counter()
    for ref, c in placed.items():
        if not re.fullmatch(r"[A-Za-z]+[0-9]+", ref):
            raise ValueError(f"invalid reference: {ref}")
        required(c, "part", "sheet")
        part = parts[c["part"]]
        counts[c["part"]] += 1
        if set(part["pins"]) != set(c["nets"]) or not part["pins"]:
            raise ValueError(f"{ref}: every pin must have one net or explicit NC (null); check package pins")
        mandatory = set(part.get("required", []))
        if not mandatory <= set(part["pins"]):
            raise ValueError(f"{ref}: required pin absent from package")
        for pin, name in part["pins"].items():
            net = c["nets"][pin]
            if not name or not isinstance(name, str):
                raise ValueError(f"{ref}.{pin}: missing pin name")
            if net is None:
                if pin in mandatory:
                    raise ValueError(f"{ref}.{pin}: required connection missing")
            elif not isinstance(net, str) or not net.strip() or net.strip() != net:
                raise ValueError(f"{ref}.{pin}: invalid net name")
            if net is not None:
                nets[net] += 1
            pins.append(dict(ref=ref, pin=pin, name=name, net=net or "", state="NC" if net is None else "connected"))
    if set(parts) != counts.keys():
        raise ValueError("unused part definitions: exclude alternatives from the frozen BOM")
    if any(n < 2 for n in nets.values()):
        raise ValueError("one-ended net: connect the port/test point or explicitly mark NC")

    quote_rows, unresolved, tax_scopes = [], [], set()
    for key, part in parts.items():
        required(part, "name", "maker", "mpn", "footprint", "value", "datasheet")
        check_url(part["datasheet"])
        if part.get("symbol", "ic") not in {"ic", "connector", *SHAPES}:
            raise ValueError(f"{key}: unsupported symbol")
        if part.get("symbol") in SHAPES and len(part["pins"]) != 2:
            raise ValueError(f"{key}: passive or diode symbols require two ordered physical pins")
        source = part.get("source", {})
        if source.get("lcsc") and not re.fullmatch(r"C[0-9]+", source["lcsc"]):
            raise ValueError(f"{key}: invalid LCSC code")
        if source.get("url"):
            check_url(source["url"])
        status = source.get("status", "unknown")
        if status != "unknown":
            required(source, "url", "date", "tax")
            date.fromisoformat(source["date"])
            tax_scopes.add(source["tax"])
            if not source.get("tiers"):
                raise ValueError(f"{key}: priced part needs explicit tiers")
        if status == "quote":
            required(source, "stock", "channel")
            if source["channel"] in ("SZLCSC", "LCSC") and not source.get("lcsc"):
                raise ValueError(f"{key}: LCSC channel requires exact SKU")
            if source.get("mpn") != part["mpn"] or source.get("currency") != data["currency"]:
                raise ValueError(f"{key}: quote does not match exact MPN or project currency")
        else:
            unresolved.append(key)
        tiers = source.get("tiers", {"1": ["", ""]})
        for tier, (low, high) in tiers.items():
            quote_rows.append(dict(item=key, category="hardware", basis="per_unit", qty=counts[key],
                                   spare_pct=0, moq=source.get("moq", 1), pack=source.get("pack", 1),
                                   break_qty=tier, price_low=low, price_high=high, status=status,
                                   currency=source.get("currency", data["currency"]), price_scope="normalized",
                                   evidence=" ".join(source.get(k, "") for k in ("url", "date", "tax")).strip()))
    if len(tax_scopes) > 1:
        raise ValueError("normalize prices to the same tax/shipping basis before totaling")
    if mode == "review" and unresolved:
        raise ValueError("EDA reference gated: unverified procurement " + ", ".join(unresolved))
    return pins, quote_rows, unresolved


def schematic(placed, parts, *, chat=False):
    items, tops = {}, {}
    for ref, c in placed.items():
        p = parts[c["part"]]
        sheet = c["sheet"]
        group = items.setdefault(sheet, [])
        ix = len(group)
        x, y = c.get("at", [200 + (ix % 2) * 670, tops.get(sheet, 96) if ix % 2 == 0 else tops[sheet + "\0"]])
        if any(type(n) is not int or not 0 <= n < 100000 for n in (x, y)):
            raise ValueError(f"{ref}: coordinates must be nonnegative integers")
        ps = list(p["pins"])
        side = p.get("left", ps[:(len(ps) + 1) // 2])
        if len(side) != len(set(side)) or not set(side) <= set(ps):
            raise ValueError(f"{ref}: invalid left-side pins")
        right = [pin for pin in ps if pin not in side]
        sym = p.get("symbol", "ic")
        shapes = SHAPES
        if chat:
            shapes = {**SHAPES, "polar_capacitor": '<path d="M84 32v32 M96 32q-7 16 0 32 M69 27h10m-5 -5v10"/>'}
        if sym in shapes and (len(side) != 1 or len(right) != 1):
            raise ValueError(f"{ref}: symbol needs one pin per side")
        if sym in ("led", "diode") and p["pins"][side[0]].upper() not in ("A", "ANODE"):
            raise ValueError(f"{ref}: diode left pin must be its anode")
        if chat and sym == "polar_capacitor" and p["pins"][side[0]].upper() not in ("+", "POS", "POSITIVE"):
            raise ValueError(f"{ref}: polarized capacitor left pin must be positive")
        if chat and sym in ("diode", "led") and p["pins"][right[0]].upper() not in ("K", "CATHODE"):
            raise ValueError(f"{ref}: diode right pin must be its cathode")
        h = max(86, 48 + 29 * max(len(side), len(right)))
        w = max(180, 80 + 8 * 2 * max(map(len, p["pins"].values())))
        if sym in shapes:
            w = 180
        if ix % 2 == 0:
            tops[sheet + "\0"] = y
        tops[sheet] = max(tops.get(sheet, 0), y + h + 70)

        s = [f'<g data-ref="{escape(ref)}" transform="translate({x},{y})">',
             f'<title>{escape(ref + " " + p["mpn"])}</title>',
             f'<text class="caption" x="90" y="-25" text-anchor="middle">{escape(ref + " · " + (p["mpn"] + " · " if chat else "") + p["value"])}</text>']
        if sym in shapes:
            a, b = {"resistor": (72, 108), "capacitor": (84, 96), "polar_capacitor": (84, 92.5), "inductor": (60, 120), "fuse": (72, 108), "switch": (69, 111)}.get(sym, (76, 103))
            s += [f'<path d="M0 48H{a} M{b} 48H180"/>', shapes[sym]]
        else:
            s.append(f'<rect width="{w}" height="{h}" rx="{0 if sym == "connector" else 3}"/>')
        for left, entries in ((True, side), (False, right)):
            for i, pin in enumerate(entries):
                yy, edge = (48 if sym in shapes else 32 + i * 29), (0 if left else w)
                label_x = edge + (-70 if left else 70)
                anchor = "end" if left else "start"
                net = c["nets"][pin]
                s.append(f'<g class="wire" data-net="{escape(net or "")}" data-pin="{escape(pin)}"' +
                         (' data-nc="true">' if chat and net is None else '>'))
                s.append(f'<path d="M{edge} {yy}H{label_x}"/>')
                s.append(f'<text x="{edge + (-13 if left else 13)}" y="{yy-5}" text-anchor="{anchor}">{escape(pin)}</text>')
                if sym not in shapes:
                    s.append(f'<text x="{edge + (10 if left else -10)}" y="{yy+4}" text-anchor="{"start" if left else "end"}">{escape(p["pins"][pin])}</text>')
                if net is None:
                    s.append(f'<path d="M{label_x-4} {yy-4}l8 8m0 -8l-8 8"/>')
                    label = "NC"
                elif net == "GND":
                    s.append(f'<path d="M{label_x} {yy}v7m-8 0h16m-13 4h10m-7 4h4"/>')
                    label = net
                else:
                    s.append(f'<circle cx="{label_x}" cy="{yy}" r="3"/>')
                    if chat and net in p.get("power_nets", []):
                        s.append(f'<path d="M{label_x} {yy}v-12m-5 5l5-5 5 5"/>')
                    label = net
                s.append(f'<text x="{label_x + (-6 if left else 6)}" y="{yy+4}" text-anchor="{anchor}">{escape(label)}</text></g>')
        s.append("</g>")
        group.append((x + w + 230, y + h + 25, "".join(s)))
    return [(sheet, max(x for x, _, _ in elements), max(y for _, y, _ in elements),
             "".join(svg for _, _, svg in elements)) for sheet, elements in items.items()]


def svg_page(width, height, content):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}"><style>{SVG_STYLE}</style>{content}</svg>'


SVG_STYLE = """
svg{background:#fffbef;font:12px sans-serif;touch-action:none}
svg path,svg rect,svg circle{stroke:#7e2632;stroke-width:1.7;fill:#fffbef}
svg path{fill:none} svg .wire path,svg .wire circle{stroke:#087554}
svg .hit path,svg .hit circle{stroke:#e36113;stroke-width:3}
svg .hit text{fill:#aa3900;font-weight:700}.caption{font-weight:bold;fill:#254f91}.frame{fill:none;stroke:#9e393a}.zone{cursor:zoom-in}.zone .frame{pointer-events:all}
"""

UI = r"""
const qs=s=>document.querySelector(s), pages=[...document.querySelectorAll('.sheet')], pick=qs('#sheet');
let selected=null, start=null;
function svg(){return pages[pick.selectedIndex].querySelector('svg')}
function box(){let b=svg().viewBox.baseVal;return [b.x,b.y,b.width,b.height]}
function set(v){svg().setAttribute('viewBox',v.join(' '))}
function at(e){return new DOMPoint(e.clientX,e.clientY).matrixTransform(svg().getScreenCTM().inverse())}
pick.onchange=()=>pages.forEach((p,i)=>p.hidden=i!==pick.selectedIndex);
pick.onchange();
function highlight(net,ref){document.querySelectorAll('svg .hit').forEach(e=>e.classList.remove('hit'));
 for(const p of pages) for(const e of p.querySelectorAll('.wire')) if(net ? e.dataset.net===net : ref && e.closest('[data-ref]').dataset.ref===ref) e.classList.add('hit');
 qs('#notice').textContent=net?'网络：'+net:ref?'器件：'+ref:'';
}
for(const p of pages) p.addEventListener('click',e=>{
 const a=e.target.closest('article [data-ref]');if(a){
  selected=a.dataset.ref;highlight(e.target.closest('.wire')?.dataset.net,selected);
  const row=[...document.querySelectorAll('#bom tbody tr')].find(r=>r.cells[0].textContent===selected);
  qs('#part').textContent=row?Array.from(row.cells).slice(0,8).map(c=>c.textContent).join(' · '):selected;
 }
});
const search=qs('#search');
search.oninput=()=>{let q=search.value.trim().toLowerCase();if(!q){highlight();return}
 for(const [i,p] of pages.entries()){
  let wire=[...p.querySelectorAll('.wire')].find(x=>x.dataset.net.toLowerCase()===q);
  let ref=[...p.querySelectorAll('[data-ref]')].find(x=>x.dataset.ref.toLowerCase()===q);
  if(wire||ref){pick.selectedIndex=i;pick.onchange();highlight(wire?.dataset.net,ref?.dataset.ref);return}}
 qs('#notice').textContent='无匹配';
};
for(const p of pages){
 const s=p.querySelector('svg');s.dataset.original=s.getAttribute('viewBox');
 s.addEventListener('wheel',e=>{e.preventDefault();let [x,y,w,h]=box(),k=e.deltaY<0?.85:1.18,a=at(e);
 if(w*k<60||w*k>50000)return;
 set([a.x+(x-a.x)*k,a.y+(y-a.y)*k,w*k,h*k]);},{passive:false});
 s.onpointerdown=e=>{if(e.button!==0)return;start={x:e.clientX,y:e.clientY,view:box(),target:e.target,moved:false};s.setPointerCapture(e.pointerId)};
 s.onpointermove=e=>{if(!start)return;let dx=e.clientX-start.x,dy=e.clientY-start.y;
 if(Math.hypot(dx,dy)<4&&!start.moved)return;start.moved=true;
 let [x,y,w,h]=start.view,m=s.getScreenCTM();set([x-dx/m.a,y-dy/m.d,w,h]);};
 s.onpointercancel=()=>start=null;
 s.onpointerup=()=>{if(!start)return;let t=start.target;
 if(!start.moved){let net=t.closest('.wire')?.dataset.net,ref=t.closest('[data-ref]')?.dataset.ref;
 highlight(net,ref);if(!ref && t.closest('.zone'))set(t.closest('.zone').dataset.focus.split(' '));if(ref){selected=ref;const row=[...document.querySelectorAll('#bom tbody tr')].find(r=>r.cells[0].textContent===ref);
 qs('#part').textContent=row?Array.from(row.cells).slice(0,8).map(c=>c.textContent).join(' · '):ref;
 } }start=null;};
}
qs('#reset').onclick=()=>svg().setAttribute('viewBox',svg().dataset.original);
qs('#full').onclick=()=>document.fullscreenElement?document.exitFullscreen():qs('main').requestFullscreen().catch(()=>qs('#notice').textContent='浏览器不支持全屏');
qs('#print').onclick=()=>window.print();
function download(name,txt,mime){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:mime}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
qs('#svg').onclick=()=>{let copy=svg().cloneNode(true);copy.setAttribute('viewBox',svg().dataset.original);download('schematic.svg',new XMLSerializer().serializeToString(copy),'image/svg+xml')};
qs('#bomdl').onclick=()=>download('BOM.csv',qs('#bomcsv').value,'text/csv');
qs('#copy').onclick=async()=>{let row=[...document.querySelectorAll('#bom tbody tr')].find(r=>r.cells[0].textContent===selected);
 let s=row?.cells[4].textContent;if(!s){qs('#notice').textContent='此器件立创编号未核实';return}
 try{await navigator.clipboard.writeText(s);qs('#notice').textContent='已复制 '+s;}catch{qs('#notice').textContent='请手动复制 '+s;}
};
"""


def table(ident, rows, fields, labels=None):
    def cell(row, key):
        val = escape(str(row[key]))
        return f'<a href="{val}">{val}</a>' if val and key in ("datasheet", "offer") else val
    head = "".join(f"<th>{escape((labels or {}).get(k, k))}</th>" for k in fields)
    body = "".join("<tr>" + "".join(f"<td>{cell(row,k)}</td>" for k in fields) + "</tr>" for row in rows)
    return f'<table id="{ident}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def page_regions(data, pins, bom, groups, unit):
    """Reuse one rendered region in both the overview and its drawing guide."""
    placed = data["components"]
    sheets = {}
    net_sheets = {}
    for p in pins:
        if p["net"]:
            net_sheets.setdefault(p["net"], set()).add(placed[p["ref"]]["sheet"])
    for ref, component in placed.items():
        sheet = component["sheet"]
        region = component.get("region", sheet)
        if not isinstance(region, str) or not region.strip():
            raise ValueError(f"{ref}: invalid region")
        sheets.setdefault(sheet, {}).setdefault(region, {})[ref] = component
    bom_by_ref = {r["ref"]: r for r in bom}
    pages, html = [], []
    for sheet, regions in sheets.items():
        overview, guides, y, w = [], [], 70, 0
        refs = set()
        for i, (region, subset) in enumerate(regions.items(), 1):
            _, rw, rh, symbols = schematic(subset, data["parts"])[0]
            label = f"{i:02d} · {region}"
            drawing = (f'<rect class="frame" x="8" y="8" width="{rw-16}" height="{rh-16}"/>'
                       f'<text class="caption" x="24" y="31">{escape(label)}</text>{symbols}')
            overview.append(f'<g class="zone" data-focus="0 {y} {rw} {rh}" transform="translate(0,{y})">{drawing}</g>')
            refs.update(subset)
            w = max(w, rw)
            y += rh + 22
            items = {}
            for ref, component in subset.items():
                key = component["part"]
                if key in items:
                    items[key]["ref"] += "、" + ref
                    items[key]["qty"] += 1
                else:
                    row = bom_by_ref[ref]
                    items[key] = {**row, "qty": 1, "lcsc": row["lcsc"] or "未核实／不适用",
                                  "unit_price": (row["unit_price"] + " " + unit) if row["unit_price"] else "未核实",
                                  "stock": row["stock"] or "未核实"}
            cols = "ref mpn value footprint lcsc qty unit_price stock offer".split()
            names = dict(zip(cols, "位号 完整型号 参数 封装 立创编号 数量 单价 库存 采购来源".split()))
            complex_refs = {ref for ref, c in subset.items()
                            if data["parts"][c["part"]].get("symbol", "ic") in ("ic", "connector", "mosfet", "switch")}
            pin_rows = [p for p in pins if p["ref"] in complex_refs]
            notes = data.get("notes", {}).get(sheet, {}).get(region, [])
            if not isinstance(notes, list) or any(not isinstance(n, str) for n in notes):
                raise ValueError(f"{sheet}/{region}: notes must be a list of strings")
            notice = "".join(f"<li>{escape(n)}</li>" for n in notes)
            guides.append(f'<article><h3>{escape(label)}</h3>{svg_page(rw,rh,drawing)}'
                          f'{table("", items.values(), cols, names)}'
                          + (f'<details open><summary>易错器件逐引脚连接</summary>{table("",pin_rows,PINS)}</details>' if pin_rows else "")
                          + (f"<ul>{notice}</ul>" if notice else "") + "</article>")
        y += 55
        frame = (f'<rect class="frame" x="2" y="2" width="{w-4}" height="{y-4}"/>'
                 f'<text class="caption" x="24" y="37">{escape(sheet)}</text>'
                 f'<path class="frame" d="M{w-390} {y-46}H{w-2} M{w-390} {y-46}V{y-2}"/>'
                 f'<text class="caption" x="{w-376}" y="{y-18}">Hardware Design Mentor · {len(refs)} 件</text>')
        content = frame + "".join(overview)
        cross = "；".join(f"{net} → {'、'.join(sorted(names - {sheet}))}"
                         for net, names in sorted(net_sheets.items()) if sheet in names and len(names) > 1)
        page_parts = Counter(placed[r]["part"] for r in refs)
        normalized = {key: {tier: ((spec[0], spec[1], page_parts[key], *spec[3:]), bounds, status)
                                    for tier, (spec, bounds, status) in groups[key].items()} for key in page_parts}
        bought = list(costs.calculate(normalized, 1))
        if all(r[-1] is not None for r in bought):
            lo, hi, _ = costs.summarize(bought)
            consumed = tuple(sum((r[-1][i] * Decimal(page_parts[r[0]]) / r[3] for r in bought), Decimal(0)) for i in (0, 1))
            price = f"本页物料 {costs.money(*consumed)} {unit}；本页单独采购 {costs.money(lo,hi)} {unit}"
            if any(r[5] == "estimate" for r in bought):
                price += "（含估算）"
        else:
            price = "存在未核实价格，本页成本不作完整报价"
        html.append(f'<section class="sheet"><h2>{escape(sheet)}</h2>{svg_page(w,y,content)}'
                    f'{"".join(guides)}<footer>本页 {len(refs)} 件 · {escape(price)}；整板采购不应把分页起购量相加。'
                    f'<br>跨页网络：{escape(cross or "无")}。'
                    '已检查数据结构；复现后核对脚号、同名网络、保护及 ERC。</footer></section>')
        pages.append((sheet, w, y, content))
    return pages, "".join(html)


def generate(data, out):
    pins, tiers, missing = compile_circuit(data)
    out.mkdir(parents=True, exist_ok=True)
    cost_file = out / "bom_cost_input.csv"
    # Delegate tier/quantity/price checks and arithmetic to the existing calculator.
    cost_file.write_text(csv_text(tiers, costs.FIELDS), encoding="utf-8")
    unit, groups = costs.load(cost_file)
    unit_costs = {row[0]: row for row in costs.calculate(groups, 1)}
    if data.get("mode") == "review" and any(row[5] != "quote" for row in unit_costs.values()):
        raise ValueError("EDA reference gated: a quoted tier must cover the actual prototype order quantity")
    cost_report = io.StringIO()
    with redirect_stdout(cost_report):
        for n in (1, 10, 100):
            costs.report(unit, groups, n, detail=True)
    bom = []
    for ref, c in data["components"].items():
        part, key = data["parts"][c["part"]], c["part"]
        source = part.get("source", {})
        _, _, _, ordered, tier, state, price = unit_costs[key]
        bom.append(dict(ref=ref, **{k: part[k] for k in ("name", "maker", "mpn", "footprint", "value", "datasheet")},
                        lcsc=source.get("lcsc", ""), stock=source.get("stock", ""), offer=source.get("url", ""),
                        checked=source.get("date", ""), status=state, currency=unit, order_qty=ordered,
                        tier=tier or "", unit_price=costs.money(*(x/ordered for x in price)) if price is not None else "",
                        batch_cost=costs.money(*price) if price is not None else ""))
    bom_csv = csv_text(bom, BOM)
    out.joinpath("BOM.csv").write_text(bom_csv, encoding="utf-8")
    out.joinpath("pin_connections.csv").write_text(csv_text(pins, PINS), encoding="utf-8")
    out.joinpath("netlist.csv").write_text(csv_text(sorted((p for p in pins if p["net"]), key=lambda p:p["net"]), ["net", "ref", "pin"]), encoding="utf-8")
    pages, drawings = page_regions(data, pins, bom, groups, unit)
    options = "".join(f"<option>{escape(sheet)}</option>" for sheet, *_ in pages)
    # One combined static SVG; HTML can additionally export just the active page.
    offset, layers = 0, []
    for sheet, w, h, s in pages:
        layers.append(f'<g transform="translate(0,{offset})"><text x="24" y="30">{escape(sheet)}</text>{s}</g>')
        offset += h + 30
    out.joinpath("schematic.svg").write_text(svg_page(max(p[1] for p in pages), offset, "".join(layers)), encoding="utf-8")
    title = escape(data["title"])
    statuses = ("有待核实采购项：" + "、".join(missing)) if missing else "采购字段齐全；需人工复核证据与工况"
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title>
<style>
body{{margin:0;background:#f0f4f9;color:#183047;font:15px system-ui}} main{{padding:1rem;overflow:auto;background:#f0f4f9}} nav{{display:flex;gap:.4rem;align-items:center;flex-wrap:wrap}} svg{{width:100%;height:65vh;border:1px solid #aab9c8;cursor:grab}} article{{margin:1rem 0 2rem;overflow:auto}} article svg{{height:min(38vh,450px);cursor:default}} footer{{padding:1rem;background:white}} button,select,input{{padding:.4rem}} table{{border-collapse:collapse;background:white}} td,th{{border:1px solid #bdc9d5;padding:.4rem;max-width:30ch;overflow-wrap:anywhere}} @media print{{nav,details,#notice,#part{{display:none}} .sheet{{display:block!important;break-after:page}} svg{{height:auto}}}}
{SVG_STYLE}</style>
<main><h1>{title}</h1><p>{escape(statuses)}。EDA 复现参考，不是原生工程、ERC 或生产放行。相同网络标签表示相连。</p>
<nav><select id="sheet" aria-label="原理图页">{options}</select><input id="search" placeholder="搜索位号或完整网名" aria-label="搜索位号或网名">
<button id="reset">复位</button><button id="full">全屏</button><button id="svg">导出本页 SVG</button><button id="print">打印</button>
<button id="bomdl">导出 BOM</button><button id="copy">复制立创编号</button></nav>
<p id="notice" role="status"></p><p id="part"></p>{drawings}
<details><summary>整板 BOM（同料号的采购量与批次价重复展示，请勿按位号累加）</summary>{table("bom",bom,BOM,dict(zip(BOM,"位号 名称 制造商 完整型号 立创编号 封装 参数 库存 手册 采购链接 查询日期 报价状态 币种 采购量 价格档 单价 批次金额".split())))}</details>
<details><summary>逐引脚连接</summary>{table("pins",pins,PINS,dict(zip(PINS,"位号 脚号 脚名 网络 连接状态".split())))}</details>
<details><summary>1 / 10 / 100 套板载器件采购成本</summary><pre>{escape(cost_report.getvalue())}</pre><p>制造、贴片、运输及其他产品成本单独录入成本模板；这里不是完整产品总价。</p></details>
<textarea id="bomcsv" hidden>{escape(bom_csv)}</textarea></main><script>{UI}</script></html>"""
    out.joinpath("schematic.html").write_text(html, encoding="utf-8")
    out.joinpath("review.txt").write_text("结构检查通过：" + str(len(pins)) + " 个引脚（含显式 NC）。\n" +
                                          statuses + "。\n" + "未检查实物、原生 ERC、封装或电气计算。\n", encoding="utf-8")


CHAT_STYLE = """
text{font:14px sans-serif;fill:#174c91}
.caption{font-weight:bold}.wire path{stroke:#087442;fill:none}
.wire circle{stroke:#087442;fill:#087442}
.wire[data-nc] path{stroke:#913232}
.symbols path,.symbols rect{stroke:#a12c3a;stroke-width:1.7}
.symbols path{fill:none}.symbols rect{fill:white}
.symbols .wire path{stroke:#087442}.symbols .wire[data-nc] path{stroke:#913232}
"""


def chat_regions(data, sheet, *, draft=False):
    """Return transient images and placement rows; no files and no purchase BOM."""
    from selection_gate import check
    # Use the gate for page-wide evidence and connectivity, not only the displayed subgroup.
    errors, _ = check(data, sheet)
    if errors and not draft:
        raise ValueError("page not ready: " + "; ".join(errors))
    grouped = {}
    for ref, raw in data["components"].items():
        if raw["sheet"] != sheet:
            continue
        part = data["parts"][raw["part"]]
        if set(part["pins"]) != set(raw["nets"]):
            raise ValueError(f"{ref}: pin map mismatch")
        region = raw.get("region", sheet)
        if not isinstance(region, str) or not region.strip():
            raise ValueError(f"{ref}: missing region name")
        grouped.setdefault(region, {})[ref] = raw
    if not grouped:
        raise ValueError("empty sheet")
    answer = []
    for region, source in grouped.items():
        if len(source) > 10:
            raise ValueError(f"{region}: split into smaller functional regions")
        # One readable column; ignore coordinates from the legacy overview and size
        # margins conservatively for mixed Latin/CJK names and longer net labels.
        placed, rows = {}, []
        left = 110 + 15 * max(len(net or "NC") for c in source.values() for net in c["nets"].values())
        y, width = 100, max(440, 40 + len(region) * 16)
        for ref, raw in source.items():
            part = data["parts"][raw["part"]]
            placed[ref] = {**raw, "at": [left, y]}
            sides = part.get("left", list(part["pins"])[:(len(part["pins"])+1)//2])
            side_max = max(len(sides), len(part["pins"]) - len(sides))
            body = max(180, 80 + 16 * max(map(len, part["pins"].values())))
            caption = ref + " · " + part["mpn"] + " · " + part["value"]
            y += max(86, 48 + 29 * side_max) + 65
            width = max(width, 2 * left + body, left + 90 + len(caption) * 8 + 30)
            # Drafts intentionally suppress catalog identifiers: they are not placeable lists.
            code = None if draft else part.get("selection", {}).get("mall", {}).get("lcsc")
            rows.append(dict(ref=ref, lcsc=code, **{k: part[k] for k in ("name", "mpn", "footprint", "value")}))
        _, _, _, symbols = schematic(placed, data["parts"], chat=True)[0]
        notice = "草案 / 未放行" if draft else "同名网络相连；非原生 ERC"
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{y}" viewBox="0 0 {width} {y}">'
               f'<style>{CHAT_STYLE}</style><defs><pattern id="grid" width="16" height="16" patternUnits="userSpaceOnUse">'
               '<path d="M16 0H0V16" fill="none" stroke="#e5e7eb"/></pattern></defs>'
               f'<rect width="{width}" height="{y}" fill="white"/><rect width="{width}" height="{y}" fill="url(#grid)"/>'
               f'<text class="caption" x="20" y="23">{escape(region)}</text><text x="20" y="45">{notice}</text>'
               f'<g class="symbols">{symbols}</g></svg>')
        answer.append({"region": region, "svg": svg, "parts": rows})
    return {"sheet": sheet, "draft": draft, "regions": answer, "blockers": errors}


def png_in_memory(svg):
    result = subprocess.run(["inkscape", "--pipe", "--export-type=png", "--export-filename=-"],
                            input=svg.encode("utf-8"), capture_output=True, timeout=30)
    if result.returncode or not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Inkscape did not return a PNG; check installed rendering support")
    return base64.b64encode(result.stdout).decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--chat-sheet")
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--chat-format", choices=("svg", "png"), default="svg")
    args = parser.parse_args()
    try:
        data = json.loads(args.circuit.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if args.chat_sheet:
            if args.output:
                raise ValueError("chat mode writes JSON to stdout, not an output directory")
            payload = chat_regions(data, args.chat_sheet, draft=args.draft)
            if args.chat_format == "png":
                for region in payload["regions"]:
                    region["png_base64"] = png_in_memory(region.pop("svg"))
            print(json.dumps(payload, ensure_ascii=False))
        elif args.output and not args.draft and args.chat_format == "svg":
            generate(data, args.output)
        else:
            raise ValueError("specify --chat-sheet or an output directory for legacy preview")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, ArithmeticError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
