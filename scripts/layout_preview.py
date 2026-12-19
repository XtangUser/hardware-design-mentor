"""Offline PCB preview with backward-compatible rectangle mode."""
import json
from pathlib import Path

def legacy(p, output):
    html='''<!doctype html><meta charset=utf-8><title>PCB布局预演</title><style>body{font:16px sans-serif;margin:24px}svg{width:min(100%,1000px);touch-action:none;background:#eee}button{margin:8px;padding:8px}pre{white-space:pre-wrap}</style><h2>PCB布局预演（非制造验证）</h2><p>拖动器件，点击旋转，导出坐标。矩形碰撞检查仅支持90度倍数旋转。</p><svg id="s"></svg><button onclick="rotate()">选中器件旋转90°</button><button onclick="save()">导出JSON</button><pre id="info"></pre><script>const d=DATA;const s=document.querySelector('#s');let sel=null,drag=false; s.setAttribute('viewBox',`0 0 ${d.width} ${d.height}`);function bounds(p){let flip=p.angle%180!==0;let w=flip?p.h:p.w,h=flip?p.w:p.h;return [p.x-w/2,p.y-h/2,p.x+w/2,p.y+h/2]}function overlap(a,b){return a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1]}function el(tag,attrs){let e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(let k in attrs)e.setAttribute(k,attrs[k]);s.append(e);return e}function draw(){s.replaceChildren();el('rect',{width:d.width,height:d.height,fill:'#145447'});let issues=[];for(let k of d.keepouts||[])el('rect',{x:k.x-k.w/2,y:d.height-k.y-k.h/2,width:k.w,height:k.h,fill:'#b55'});for(let n of d.nets||[]){let a=d.parts.find(p=>p.ref===n[0]),b=d.parts.find(p=>p.ref===n[1]);if(a&&b)el('line',{x1:a.x,y1:d.height-a.y,x2:b.x,y2:d.height-b.y,stroke:'#ddd','stroke-width':.2,'stroke-dasharray':'.5 .5'})}for(let p of d.parts){let b=bounds(p);if(b[0]<0||b[1]<0||b[2]>d.width||b[3]>d.height)issues.push(p.ref+' 越界');for(let k of d.keepouts||[])if(overlap(b,bounds({...k,angle:0})))issues.push(p.ref+' 禁区冲突');for(let q of d.parts)if(q.ref>p.ref&&overlap(b,bounds(q)))issues.push(p.ref+' / '+q.ref+' 重叠');let r=el('rect',{x:b[0],y:d.height-b[3],width:b[2]-b[0],height:b[3]-b[1],fill:p===sel?'#f0b44c':'#bbb',stroke:'#222','stroke-width':.15});r.onpointerdown=e=>{sel=p;drag=true;s.setPointerCapture(e.pointerId);draw()};let t=el('text',{x:p.x,y:d.height-p.y,'font-size':1.3,'text-anchor':'middle','pointer-events':'none'});t.textContent=p.ref}document.querySelector('#info').textContent=(issues.join('\\n')||'矩形检查未发现冲突')+'\\n'+d.parts.map(p=>`${p.ref}: X=${p.x} Y=${p.y} 角度=${p.angle}`).join('\\n')}s.onpointermove=e=>{if(!drag||!sel)return;let pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(s.getScreenCTM().inverse());sel.x=Math.round(pt.x*10)/10;sel.y=Math.round((d.height-pt.y)*10)/10;draw()};s.onpointerup=s.onpointercancel=()=>drag=false;function rotate(){if(sel){sel.angle=(sel.angle+90)%360;draw()}}function save(){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));a.download='layout.json';a.click();URL.revokeObjectURL(a.href)}draw()</script>'''
    output.write_text(html.replace('DATA',json.dumps(p,ensure_ascii=False).replace('<','\\u003c')),encoding='utf-8')

# V2 pad-level mode. Legacy rectangle JSON still takes the original path.
import argparse
import csv
import io
import math
from collections import defaultdict
from itertools import combinations


def finite(value, name, minimum=None):
    if type(value) not in (int, float) or not math.isfinite(value) or (minimum is not None and value < minimum):
        raise ValueError(f"{name}: invalid dimension or coordinate")
    return value


def xy(values):
    x, y = values
    return finite(x, "x"), finite(y, "y")


def turn(x, y, angle):
    a = math.radians(angle)
    return math.cos(a) * x - math.sin(a) * y, math.sin(a) * x + math.cos(a) * y


def near(a, b, c, d):
    """Exact minimum distance between 2D closed segments, including point segments."""
    def cross(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])

    def point(p, q, r):
        dx, dy = r[0]-q[0], r[1]-q[1]
        t = ((p[0]-q[0])*dx+(p[1]-q[1])*dy)/(dx*dx+dy*dy) if q != r else 0
        t = max(0, min(1,t))
        return math.hypot(p[0]-q[0]-t*dx, p[1]-q[1]-t*dy)

    boxes = all(max(min(a[i],b[i]),min(c[i],d[i])) <= min(max(a[i],b[i]),max(c[i],d[i])) for i in (0,1))
    if boxes and cross(a,b,c)*cross(a,b,d) <= 0 and cross(c,d,a)*cross(c,d,b) <= 0:
        return 0
    return min(point(a,c,d),point(b,c,d),point(c,a,b),point(d,a,b))


def box_gap(a, b, box):
    x0,y0,x1,y1 = box
    if any(x0 <= x <= x1 and y0 <= y <= y1 for x,y in (a,b)):
        return 0
    corners = [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
    return min(near(a,b,p,q) for p,q in zip(corners,corners[1:]+corners[:1]))


def load_pads(data, pins=None):
    def check_side(side):
        if side not in ("top", "bottom"):
            raise ValueError("layer must be top or bottom in this preview")
        return side

    layers = {"top","bottom"}
    pads, bodies, issues = {}, [], []
    w,h = (finite(data[k], k, 0.001) for k in ("width","height"))
    rules = data["rules"]
    gap = finite(rules["clearance"], "clearance", 0.001)
    edge = finite(rules["edge"], "board edge", 0)
    minimum = finite(rules["min_width"], "minimum width", 0.001)
    known = set()
    for p in data["parts"]:
        ref = p["ref"]
        if not isinstance(ref,str) or not ref or "." in ref or ref in known:
            raise ValueError(f"invalid or duplicate reference {ref}")
        known.add(ref)
        side = check_side(p.get("side","top"))
        px,py = xy((p["x"],p["y"]))
        angle = finite(p.get("angle",0),"angle")
        pw,ph = (finite(p[k],k,0.001) for k in ("w","h"))
        color_box = []
        bx,by = xy(p.get("body_offset",[0,0]))
        def world(x,y):
            rx,ry = turn(-x if side=="bottom" else x,y,angle)
            return px+rx,py+ry
        for x,y in ((-pw/2,-ph/2),(pw/2,-ph/2),(pw/2,ph/2),(-pw/2,ph/2)):
            color_box.append(world(bx+x,by+y))
        span = [*map(min,zip(*color_box)),*map(max,zip(*color_box))]
        bodies.append((ref,side,span))
        if span[0]<0 or span[1]<0 or span[2]>w or span[3]>h:
            issues.append(f"{ref} 器件外廓越界（外接框）")
        if not p.get("footprint_source") or not p.get("pads") or p.get("footprint_status") != "verified":
            issues.append(f"{ref} 封装未标为已核验；仅演练／候选")
        for entry in p.get("pads",[]):
            label = f"{ref}.{entry['pin']}"
            if label in pads:
                raise ValueError(f"duplicate pad: {label}")
            kind = entry["type"]
            if kind not in ("smd","tht") or entry["shape"] not in ("rect","round","oval"):
                raise ValueError(f"{label}: unsupported pad kind/shape")
            a,b = (finite(entry[k],k,0.001) for k in ("w","h"))
            if entry["shape"] == "round" and a != b:
                raise ValueError(f"{label}: round pad must have equal dimensions")
            if kind == "tht":
                finite(entry["drill"],"plated pad drill",0.001)
                if entry["drill"] >= min(a,b):
                    raise ValueError(f"{label}: drill exceeds pad")
            x,y = world(*xy((entry["x"],entry["y"])))
            ap = finite(entry.get("angle",0),"pad angle")
            orientation = angle + (-ap if side == "bottom" else ap)
            net = entry.get("net")
            if pins is not None:
                key = (ref,str(entry["pin"]))
                if key not in pins:
                    raise ValueError(f"{label}: absent from schematic pin CSV")
                if "net" in entry and (net or "") != pins[key]:
                    raise ValueError(f"{label}: pad net disagrees with schematic")
                net = pins[key]
            if net is not None and not isinstance(net,str):
                raise ValueError(f"{label}: invalid net")
            # Outer circumscribed box: may conservatively reject diagonal/oval clearance.
            c,s = abs(math.cos(math.radians(orientation))),abs(math.sin(math.radians(orientation)))
            hx,hy = (c*a+s*b)/2,(s*a+c*b)/2
            box = [x-hx,y-hy,x+hx,y+hy]
            pads[label] = dict(x=x,y=y,w=a,h=b,angle=orientation,net=net or "",layers=sorted(layers if kind=="tht" else {side}),
                               box=box,shape=entry["shape"],drill=entry.get("drill") if kind=="tht" else None,ref=ref)
            if box[0]<edge or box[1]<edge or box[2]>w-edge or box[3]>h-edge:
                issues.append(f"{label} 板边间距不足")
    if pins is not None:
        absent = [f"{r}.{n}" for r,n in pins if f"{r}.{n}" not in pads]
        if absent:
            issues.append("缺少对应焊盘："+", ".join(absent))
    for (r,l,a),(q,m,b) in combinations(bodies,2):
        if l==m and a[0]<b[2] and a[2]>b[0] and a[1]<b[3] and a[3]>b[1]:
            issues.append(f"{r}/{q} 同面外廓重叠（外接框）")
    for (r,a),(q,b) in combinations(pads.items(),2):
        if not set(a["layers"]) & set(b["layers"]) or (a["net"] and a["net"]==b["net"]):
            continue
        x,y,z,t = a["box"]
        if min(box_gap((x,y),(z,y),b["box"]),box_gap((x,t),(z,t),b["box"]),
               box_gap((x,y),(x,t),b["box"]),box_gap((z,y),(z,t),b["box"])) < gap or (
               x<=b["box"][0] and y<=b["box"][1] and z>=b["box"][2] and t>=b["box"][3]):
            issues.append(f"{r}/{q} 焊盘间距候选冲突")
    blockers = []
    for k in data.get("keepouts",[]):
        x,y=xy((k["x"],k["y"]))
        kw,kh=(finite(k[n],n,0.001) for n in ("w","h"))
        sides=set(k.get("layers",layers))
        if not sides or not sides<=layers:
            raise ValueError("invalid keepout layers")
        blockers.append((sides,[x-kw/2,y-kh/2,x+kw/2,y+kh/2]))
    for label,p in pads.items():
        x0,y0,x1,y1=p["box"]
        for sides,box in blockers:
            if set(p["layers"])&sides and x0<box[2] and x1>box[0] and y0<box[3] and y1>box[1]:
                issues.append(f"{label} 焊盘进入禁铜区")
    segments, vias, trial = [], [], []
    for r in data.get("routes",[]):
        net=r["net"]
        width=finite(r["width"],"trace width",minimum)
        path=r["path"]
        if len(path)<2 or not isinstance(net,str) or not net:
            raise ValueError("route requires net and two or more vertices")
        points=[]
        for item in path:
            x,y=xy(item[:2])
            points.append((x,y,check_side(item[2])))
        for key,point in ((r["from"],points[0]),(r["to"],points[-1])):
            p=pads.get(key)
            if not p or p["net"]!=net or point[2] not in p["layers"] or math.hypot(point[0]-p["x"],point[1]-p["y"])>1e-6:
                raise ValueError(f"{net}: endpoint {key} is missing, displaced or not on the route net/layer")
        length=0
        for a,b in zip(points,points[1:]):
            if a[2]!=b[2]:
                if a[:2]!=b[:2]:
                    raise ValueError(f"{net}: layer change must keep XY")
                spec=r["via"]
                radius=finite(spec["diameter"],"via diameter",0.001)/2
                drill=finite(spec["drill"],"via drill",0.001)
                if drill>=radius*2:
                    raise ValueError(f"{net}: via drill exceeds diameter")
                vias.append(dict(x=a[0],y=a[1],diameter=radius*2,drill=drill,net=net))
                segments.extend((net,l,a[:2],a[:2],radius) for l in layers)
            else:
                length+=math.hypot(a[0]-b[0],a[1]-b[1])
                segments.append((net,a[2],a[:2],b[:2],width/2))
        trial.append({"net":net,"from":r["from"],"to":r["to"],"width":width,"length_mm":round(length,4),"path":points})
    for net,side,a,b,r in segments:
        if any(not(edge+r<=x<=w-edge-r and edge+r<=y<=h-edge-r) for x,y in (a,b)):
            issues.append(f"{net} 走线或过孔越过板边余量")
        if any(side in sides and box_gap(a,b,k)<r+gap for sides,k in blockers):
            issues.append(f"{net} 走线或过孔靠近禁铜区")
        for label,p in pads.items():
            if side in p["layers"] and p["net"]!=net and box_gap(a,b,p["box"])<r+gap:
                issues.append(f"{net} 与 {label} 间距不足")
    for (n,l,a,b,r),(m,j,c,d,s) in combinations(segments,2):
        if n!=m and l==j and near(a,b,c,d)<r+s+gap:
            issues.append(f"{n}/{m} 同层试布间距不足")
    for pair in data.get("diff_pairs",[]):
        net_a,net_b=pair["nets"]
        limit=finite(pair["max_skew_mm"],"differential skew",0)
        la=[t["length_mm"] for t in trial if t["net"]==net_a]
        lb=[t["length_mm"] for t in trial if t["net"]==net_b]
        if len(la)!=1 or len(lb)!=1:
            issues.append(f"{net_a}/{net_b} 未各给出一条完整路径，未核长度差")
        elif abs(la[0]-lb[0])>limit:
            issues.append(f"{net_a}/{net_b} 试布长度差超过 {limit} mm")
    return dict(pads=pads, vias=vias, trial=trial, issues=list(dict.fromkeys(issues)))


def pin_csv(path):
    pins={}
    if path:
        with open(path,encoding="utf-8-sig",newline="") as f:
            for row in csv.DictReader(f):
                key=(row["ref"],row["pin"])
                if key in pins:
                    raise ValueError("duplicate schematic pin")
                pins[key]=row["net"]
    return pins if path else None

def coordinate_rows(data, issues):
    cal=data.get("calibration")
    parts={p["ref"]:p for p in data["parts"]}
    used={p.get("side","top") for p in parts.values()}
    if not cal:
        return None, "未做嘉立创坐标校准"
    x0,y0=xy(cal["origin"])
    sx,sy=cal["axes"]
    if any(v not in (-1,1) or type(v) is not int for v in (sx,sy)):
        raise ValueError("calibration axes must be ±1")
    finite(cal["tolerance_mm"],"calibration tolerance",0)
    finite(cal["tolerance_deg"],"angle tolerance",0)
    if cal["tolerance_mm"]>0.1 or cal["tolerance_deg"]>1:
        raise ValueError("calibration tolerance too large for this tool")
    def row(p):
        side=p.get("side","top")
        rot=cal["rotation"][side]
        direction=rot["sign"]
        if type(direction) is not int or direction not in (-1,1):
            raise ValueError("rotation sign must be ±1")
        return (x0+sx*p["x"],y0+sy*p["y"],(direction*p.get("angle",0)+finite(rot["zero"],"angle zero"))%360)
    verified=defaultdict(list)
    if not cal.get("eda_version") or not cal.get("evidence"):
        return None,"坐标校准缺 EDA 版本或证据"
    for anchor in cal["anchors"]:
        p=parts[anchor["ref"]]
        x,y,a=row(p)
        ex,ey=xy(anchor["xy"])
        ea=finite(anchor["angle"],"anchor angle")
        if math.hypot(x-ex,y-ey)>cal["tolerance_mm"] or abs((a-ea+180)%360-180)>cal["tolerance_deg"]:
            return None,f"{p['ref']} 与 EDA 实测坐标或转角不符"
        verified[p.get("side","top")].append(p)
    for side in used:
        sample=verified[side]
        if len({p["x"] for p in sample})<2 or len({p["y"] for p in sample})<2 or len({p.get("angle",0)%180 for p in sample})<2:
            return None,f"{side} 缺两个坐标与转角不同的实测锚点"
    if issues:
        return None,"几何检查仍有问题，不输出可录入坐标"
    return [(p["ref"],p.get("mpn",""),p.get("footprint",""),*row(p),p.get("side","top"),
             bool(p.get("locked")),p.get("reason",""),cal["eda_version"]) for p in parts.values()], "已对照输入锚点；仍需 EDA 复核"

PAD_UI = r'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>PCB 焊盘与试布</title>
<style>body{font:15px system-ui;margin:1.5rem;background:#eef4f6;color:#16344c}svg{display:block;width:min(100%,1100px);height:min(65vh,700px);touch-action:none;background:#123f38}button,select{margin:.3rem;padding:.4rem}pre{white-space:pre-wrap}label{margin-right:.5rem}</style>
<h1>PCB 焊盘与关键路径预演</h1><p>候选几何图，不是嘉立创工程或 DRC。试布不证明地平面回流、阻抗及实物性能。</p>
<label>显示图层 <select id="layer"><option>top</option><option>bottom</option><option>both</option></select></label>
<label>高亮 <select id="net"><option value="">全部</option></select></label>
<button id="turn">旋转 90°</button><button id="lock">切换锁定</button><button id="save">导出布局 JSON</button>
<svg id="board" aria-label="焊盘及走线路径"></svg><pre id="info"></pre>
<script>const data=__DATA__, d=data.input, r=data.result, $=s=>document.querySelector(s), board=$('#board');
let sel=null, drag=false, dirty=false;
board.setAttribute('viewBox',[0,0,d.width,d.height].join(' '));
const nets=new Set(Object.values(r.pads).map(p=>p.net).filter(Boolean));
for(const n of nets)$('#net').add(new Option(n,n));
for(const pair of d.diff_pairs||[])$('#net').add(new Option(pair.nets.join(' / '),JSON.stringify(pair.nets)));
function el(tag, attrs, text){let node=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);if(text)node.textContent=text;board.append(node);return node}
const visible=s=>$('#layer').value==='both'||$('#layer').value===s;
function hilite(n){const v=$('#net').value;return !v||v===n||(v.startsWith('[')&&(d.diff_pairs||[]).some(p=>JSON.stringify(p.nets)===v&&p.nets.includes(n)))}
function line(a,b,w,color,opacity,dash){el('line',{x1:a[0],y1:d.height-a[1],x2:b[0],y2:d.height-b[1],stroke:color,'stroke-width':w,opacity,'stroke-dasharray':dash||''})}
function draw(){
board.replaceChildren();
el('rect',{x:.06,y:.06,width:d.width-.12,height:d.height-.12,fill:'#125341',stroke:'#91dac9','stroke-width':.12});
for(const k of d.keepouts||[])if((k.layers||['top','bottom']).some(visible))el('rect',{x:k.x-k.w/2,y:d.height-k.y-k.h/2,width:k.w,height:k.h,fill:'#953e53',opacity:.7});
for(const k of d.holes||[])el('circle',{cx:k.x,cy:d.height-k.y,r:k.diameter/2,fill:'#132b40'});
if(!dirty){
 const connections=new Map();
 for(const p of Object.values(r.pads))if(p.net&&p.layers.some(visible)&&hilite(p.net)){const a=connections.get(p.net)||[];a.push([p.x,p.y]);connections.set(p.net,a)}
 for(const a of connections.values())a.slice(1).forEach((v,i)=>line(a[i],v,.07,'#bfd5ca',.62,'.35 .45'));
 for(const t of r.trial)t.path.slice(1).forEach((b,i)=>{const a=t.path[i];if(a[2]===b[2]&&visible(b[2]))line(a,b,t.width,b[2]==='top'?'#ffa263':'#66baf1',hilite(t.net)?1:.2)});
 for(const v of r.vias){el('circle',{cx:v.x,cy:d.height-v.y,r:v.diameter/2,fill:'#ffba72',opacity:hilite(v.net)?1:.2});el('circle',{cx:v.x,cy:d.height-v.y,r:v.drill/2,fill:'#13372e'})}
}
for(const p of d.parts){if(!visible(p.side||'top'))continue;
 const bx=p.body_offset?.[0]||0,by=p.body_offset?.[1]||0;
 const axis=p.side==='bottom'?-1:1;
 let body=el('rect',{x:-p.w/2+axis*bx,y:-p.h/2-by,width:p.w,height:p.h,transform:'translate('+p.x+','+(d.height-p.y)+') rotate('+(-(p.angle||0))+')',fill:p===sel?'#bd9452':'#51977c',opacity:.6,stroke:'#f3f3c1','stroke-width':.09});
 body.onpointerdown=e=>{sel=p;drag=!p.locked;board.setPointerCapture(e.pointerId);draw()};
 el('text',{x:p.x,y:d.height-p.y+.3,'text-anchor':'middle','font-size':.8,fill:'#fff','pointer-events':'none'},p.ref+(p.locked?' ·锁':''));
}
if(!dirty)for(const [id,p] of Object.entries(r.pads)){if(!p.layers.some(visible))continue;
 let a=el('rect',{x:p.x-p.w/2,y:d.height-p.y-p.h/2,width:p.w,height:p.h,rx:p.shape==='rect'?0:Math.min(p.w,p.h)/2,
 transform:'rotate('+(-p.angle)+' '+p.x+' '+(d.height-p.y)+')',fill:'#f8d781',opacity:hilite(p.net)?1:.25,'pointer-events':'none'});
 let title=document.createElementNS('http://www.w3.org/2000/svg','title');title.textContent=id+' · '+p.net;a.append(title);
 if(p.drill)el('circle',{cx:p.x,cy:d.height-p.y,r:p.drill/2,fill:'#13372e','pointer-events':'none'});
}
const pts=d.parts.map(p=>p.ref+': '+p.x+', '+p.y+' mm · '+(p.angle||0)+'° · '+(p.side||'top'));
$('#info').textContent=(dirty?'布局已改动；旧焊盘视图和走线已停用。导出布局，更新受影响的试布，再运行脚本复核。':
 data.coordinate+'\n'+(r.issues.join('\n')||'未检出本工具覆盖的几何冲突')+'\n'+r.trial.map(t=>t.net+' '+t.from+' → '+t.to+' · '+t.length_mm+' mm').join('\n'))+'\n'+pts.join('\n');
}
board.onpointermove=e=>{if(!drag||!sel)return;const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(board.getScreenCTM().inverse());sel.x=Math.round(p.x*100)/100;sel.y=Math.round((d.height-p.y)*100)/100;dirty=true;draw()};
board.onpointerup=board.onpointercancel=()=>drag=false;
$('#turn').onclick=()=>{if(sel&&!sel.locked){sel.angle=((sel.angle||0)+90)%360;dirty=true;draw()}};
$('#lock').onclick=()=>{if(sel){sel.locked=!sel.locked;draw()}};
$('#layer').onchange=$('#net').onchange=draw;
$('#save').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='layout.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
draw();
</script></html>'''

def run_pad_mode(data, args):
    if data.get("schema_version")!=2:
        raise ValueError("unsupported layout schema")
    holes=data.get("holes",[])
    if holes:
        drilling=[dict(x=k["x"],y=k["y"],w=finite(k["diameter"],"mechanical hole",0.001),
                       h=k["diameter"]) for k in holes]
        analysis={**data,"keepouts":data.get("keepouts",[])+drilling}
    else:
        analysis=data
    result=load_pads(analysis,pin_csv(args.pins))
    rows,status=coordinate_rows(data,result["issues"])
    if args.coordinates and args.coordinates.exists() and rows is None:
        raise ValueError("verified coordinates unavailable; use a fresh output path (old CSV was not touched): "+status)
    if args.coordinates and rows is not None:
        with args.coordinates.open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(("ref","mpn","footprint","x_mm","y_mm","angle_deg","side","locked","reason","eda_version"))
            for row in rows:
                writer.writerow([("’"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for v in row])
    if args.report:
        args.report.write_text(json.dumps({**result,"coordinate_status":status},ensure_ascii=False,indent=2),encoding="utf-8")
    payload=json.dumps({"input":data,"result":result,"coordinate":status},ensure_ascii=False,allow_nan=False).replace("<","\\u003c")
    args.output.write_text(PAD_UI.replace("__DATA__",payload),encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description="Offline PCB layout and critical-route geometry preview")
    parser.add_argument("input",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--pins",type=Path,help="schematic pin_connections.csv")
    parser.add_argument("--coordinates",type=Path,help="CSV only after verified EDA anchors")
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    try:
        data=json.loads(args.input.read_text(encoding="utf-8"),parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON value")))
        if "schema_version" in data:
            run_pad_mode(data,args)
        elif any((args.pins,args.coordinates,args.report)):
            raise ValueError("pad-mode outputs require schema_version 2")
        else:
            legacy(data,args.output)
    except (OSError,TypeError,KeyError,ValueError,ArithmeticError,AttributeError) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
