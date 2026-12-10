r"""Manual check (not part of run_all.py): T1 of the long test run, rebuilt as extreme cases (user 4.12.,
docs/plan/teststrecke-2026-12-04.md): 17 new high-resolution photos from D:\testpics\testpics8 hires at 2, 4 and 8 MP and,
where he ticks it, at their original size (up to 49 MP); Edit image, Multi image edit, Insert reference, Fill selection,
Remove selection, Scribble on photo.

    python tests\live_t1_extrem.py mark        the marking page (http://127.0.0.1:8772/): per photo the sizes, the functions,
                                                a prompt per function, the models, the mark (selection, box, scribble) and
                                                the objects on white (G18 sets 1 and 2); every change is saved at once
                                                into data\teststrecke-t1\auftrag.json
    python tests\live_t1_extrem.py list        the cases the marks give (photo x size x function x model)
    python tests\live_t1_extrem.py run --dry   every graph built against a fake ComfyUI, nothing queued
    python tests\live_t1_extrem.py run [--into <folder>]   the GPU run (remind the user first); goes on where it stopped

Marks are stored relative to the picture (0..1), so one mark fits every size. Every picture goes through the plugin's
real bridge like tests/live_teststrecke.py (window_request, run_one); the result folder (default
data\teststrecke\<time>-t1\) has its records.json in the same form, so `live_teststrecke.py rate <folder>` rates it.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_teststrecke as ts  # noqa: E402  (first: it isolates PCCOMFY_HOME before pccomfy reads it)
from PIL import Image, ImageDraw  # noqa: E402

from pccomfy import models  # noqa: E402
from pccomfy.bridge import is_oom  # noqa: E402

DIR = ROOT / "data" / "teststrecke-t1"
PHOTOS = Path(r"D:\testpics\testpics8 hires")
PREVIEW_MAX = 1600                 # the input shown on the rating page (with the mark drawn on it)
ORDER = ("edit", "multi", "insert", "fill", "remove", "scribble")
FN = {  # id: (label, window mode, what is marked, prompt placeholder)
    "edit": ("Edit image", "edit", "", "Auftrag, z. B. Make it a snowy winter evening"),
    "multi": ("Multi image edit", "multi_edit", "objects", "z. B. Put the robot toy from image 2 on the table"),
    "insert": ("Insert reference", "multi_edit", "box+object", "z. B. Add the teddy bear from image 2, sitting on the bench"),
    "fill": ("Fill selection", "inpaint", "selection", "was in die Auswahl kommt"),
    "remove": ("Remove selection", "remove", "selection", "was weg soll (Name; Qwen nimmt keinen)"),
    "scribble": ("Scribble on photo", "scribble", "scribble", "was aus dem Gekritzel werden soll"),
}
SECS = {"flux3": 40, "flux2": 15, "qwen": 40, "fibo": 15, "minimax": 30, "ming": 30}   # rough seconds per picture (PC A)
SIZES = ("2", "4", "8", "orig")


def offered(fid: str) -> list[str]:
    """The models that offer the function (as the window does)."""
    mode = FN[fid][1]
    out = []
    for m in models.MODELS:
        if mode not in m.modes:
            continue
        if fid == "insert" and m.key != "flux3":
            continue
        if fid == "multi" and not m.max_refs:
            continue
        out.append(m.key)
    return out


def page_data() -> dict:
    src = json.loads((DIR / "quellen.json").read_text(encoding="utf-8"))
    return {"photos": src["photos"], "objects": src["objects"], "order": ORDER,
            "fn": {k: {"label": v[0], "mark": v[2], "hint": v[3], "models": offered(k)} for k, v in FN.items()},
            "labels": {m.key: m.label for m in models.MODELS}, "refs": {m.key: m.max_refs for m in models.MODELS},
            "secs": SECS, "sizes": SIZES}


CSS = r"""
:root{color-scheme:dark light;--bg:#1e1e1e;--fg:#e8e8e8;--mut:#a0a0a0;--card:#2a2a2a;--line:#444;--acc:#378ef0;--ok:#3c3;--warn:#e9a23b}
@media (prefers-color-scheme:light){:root{--bg:#f4f4f4;--fg:#1a1a1a;--mut:#666;--card:#fff;--line:#ccc}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 16px;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
header h1{font-size:17px;margin:0}#sum{font-weight:600}#saved{color:var(--mut);font-size:12px}
main{padding:12px 16px;display:grid;gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;display:grid;grid-template-columns:minmax(200px,340px) 1fr;gap:12px}
@media (max-width:760px){.card{grid-template-columns:1fr}}
.thumb{position:relative;align-self:start}.thumb img{width:100%;height:auto;border-radius:6px;display:block}.thumb canvas{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.meta{font-size:12px;color:var(--mut)}.sizes label{margin-right:12px}
.fn{border-top:1px solid var(--line);padding:6px 0}.fn>.head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.fn .body{margin:6px 0 0 24px;display:grid;gap:6px}.fn:not(.on) .body{display:none}
.fn input[type=text]{width:100%;font:inherit;padding:5px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:4px}
.models label{margin-right:10px;font-size:13px;white-space:nowrap}
button{font:inherit;padding:4px 10px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--fg);cursor:pointer}
button.prim{background:var(--acc);color:#fff;border-color:var(--acc)}
.st{font-size:12px}.st.ok{color:var(--ok)}.st.miss{color:var(--warn)}
.chosen{display:flex;gap:4px;flex-wrap:wrap}.chosen img{width:44px;height:44px;object-fit:contain;background:#fff;border-radius:4px}
.chosen span{font-size:11px;color:var(--mut)}
#ed,#ob{position:fixed;inset:0;background:rgba(0,0,0,.92);z-index:20;display:none;flex-direction:column}
#ed.open,#ob.open{display:flex}
.bar{display:flex;gap:8px;align-items:center;padding:8px 12px;color:#fff;flex-wrap:wrap}
.bar .t{font-weight:600;margin-right:8px}
#cv{flex:1;min-height:0;display:flex;align-items:center;justify-content:center}
#cv canvas{max-width:100%;max-height:100%;cursor:crosshair;touch-action:none}
#obgrid{flex:1;overflow:auto;padding:12px;color:#fff}
#obgrid h3{margin:8px 0}.og{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:8px}
.o{position:relative;background:#fff;border-radius:6px;padding:4px;cursor:pointer;border:3px solid transparent;color:#222;font-size:11px;text-align:center}
.o img{width:100%;height:100px;object-fit:contain}.o.sel{border-color:var(--acc)}
.o b{position:absolute;top:2px;left:4px;background:var(--acc);color:#fff;border-radius:10px;padding:0 6px;font-size:12px}
"""

JS = r"""
const D=window.DATA;let A={};let dirty=null;const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function P(id){return A[id]||(A[id]={sizes:{'2':true,'4':true,'8':true,'orig':false},fn:{}})}
function F(id,f){const p=P(id);return p.fn[f]||(p.fn[f]={on:false,prompt:'',models:[...D.fn[f].models],objects:[]})}
function save(){clearTimeout(dirty);$('#saved').textContent='speichert …';dirty=setTimeout(async()=>{try{
 await fetch('save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(A)});
 $('#saved').textContent='gespeichert '+new Date().toLocaleTimeString()}catch(e){$('#saved').textContent='NICHT gespeichert: '+e}},300);sum()}
function sizesOf(ph){const p=P(ph.id);return D.sizes.filter(s=>p.sizes[s]&&(s==='orig'||ph.mp>=+s))}
function marked(ph,f){const x=F(ph.id,f),m=D.fn[f].mark;if(m==='selection')return !!(x.shape&&x.shape.pts&&x.shape.pts.length>1);
 if(m==='scribble')return !!(x.strokes&&x.strokes.length);if(m==='objects')return x.objects.length>0;
 if(m==='box+object')return !!x.box&&x.objects.length===1;return true}
function sum(){let n=0,s=0,miss=0;for(const ph of D.photos){const k=sizesOf(ph).length;for(const f of D.order){const x=F(ph.id,f);if(!x.on)continue;
 if(!marked(ph,f)||!x.prompt.trim()&&f!=='remove')miss++;for(const m of x.models){n+=k;s+=k*(D.secs[m]||30)}}}
 $('#sum').textContent=`${n} Bilder, etwa ${Math.round(s/60)} min GPU`+(miss?` · ${miss} Funktion(en) ohne Marke oder Prompt`:'')}
function card(ph){const p=P(ph.id);
 const sz=D.sizes.map(s=>{const dis=s!=='orig'&&ph.mp<+s;const lab=s==='orig'?`Original (${ph.mp} MP)`:s+' MP';
  return `<label title="${dis?'kleiner als '+s+' MP: nicht hochskalieren':''}"><input type=checkbox data-ph="${ph.id}" data-size="${s}" ${p.sizes[s]&&!dis?'checked':''} ${dis?'disabled':''}> ${lab}</label>`}).join('');
 const fns=D.order.map(f=>{const x=F(ph.id,f),d=D.fn[f];
  const mods=d.models.map(m=>`<label><input type=checkbox data-ph="${ph.id}" data-fn="${f}" data-model="${m}" ${x.models.includes(m)?'checked':''}> ${esc(D.labels[m])}${f==='multi'?` (${D.refs[m]})`:''}</label>`).join('');
  let tool='';if(d.mark==='selection'||d.mark==='scribble'||d.mark==='box+object')tool+=`<button data-mark="${f}" data-ph="${ph.id}">${d.mark==='scribble'?'Kritzeln':(d.mark==='box+object'?'Box zeichnen':'Auswahl zeichnen')}</button>`;
  if(d.mark==='objects'||d.mark==='box+object')tool+=` <button data-obj="${f}" data-ph="${ph.id}">${d.mark==='objects'?'Objekte wählen':'Objekt wählen'}</button>`;
  const ok=marked(ph,f);const st=d.mark?`<span class="st ${ok?'ok':'miss'}">${ok?'✓ markiert':'Marke fehlt'}</span>`:'';
  const ch=x.objects.map((o,i)=>{const ob=D.objects.find(q=>q.id===o);return ob?`<div><img src="${ob.thumb}" title="${esc(ob.name)}"><br><span>Bild ${i+2}</span></div>`:''}).join('');
  return `<div class="fn ${x.on?'on':''}"><div class=head><label><input type=checkbox data-ph="${ph.id}" data-on="${f}" ${x.on?'checked':''}> <b>${d.label}</b></label>${x.on?st:''}</div>
  <div class=body><input type=text data-ph="${ph.id}" data-prompt="${f}" placeholder="${esc(d.hint)}" value="${esc(x.prompt)}">
  <div>${tool}</div>${ch?`<div class=chosen>${ch}</div>`:''}<div class=models>${mods}</div></div></div>`}).join('');
 return `<div class=card id="c-${ph.id}"><div class=thumb><img src="${ph.preview}" loading=lazy><canvas data-ov="${ph.id}"></canvas></div>
 <div><div><b>${esc(ph.file)}</b> <span class=meta>${ph.w} × ${ph.h}, ${ph.mp} MP</span></div><div class=sizes>Größen: ${sz}</div>${fns}</div></div>`}
function drawAll(){$('main').innerHTML=D.photos.map(card).join('');for(const ph of D.photos)overlay(ph);sum()}
function redraw(ph){const el=$('#c-'+CSS.escape(ph.id));el.outerHTML=card(ph);overlay(ph);sum()}
const COL={fill:'#3c9',remove:'#f55',insert:'#378ef0',scribble:'#e02020'};
function paint(ctx,w,h,ph,only){for(const f of ['fill','remove','insert','scribble']){if(only&&only!==f)continue;const x=F(ph.id,f);if(!x.on&&!only)continue;
 ctx.strokeStyle=COL[f];ctx.fillStyle=COL[f]+'44';ctx.lineWidth=Math.max(2,w/400);
 if(x.shape&&x.shape.pts&&x.shape.pts.length>1&&(f==='fill'||f==='remove')){ctx.beginPath();const pts=x.shape.type==='rect'?rectPts(x.shape.pts):x.shape.pts;
  pts.forEach(([a,b],i)=>i?ctx.lineTo(a*w,b*h):ctx.moveTo(a*w,b*h));ctx.closePath();ctx.fill();ctx.stroke()}
 if(f==='insert'&&x.box){const [a,b,c,d]=x.box;ctx.fillRect(a*w,b*h,(c-a)*w,(d-b)*h);ctx.strokeRect(a*w,b*h,(c-a)*w,(d-b)*h)}
 if(f==='scribble'&&x.strokes){ctx.lineCap='round';ctx.lineJoin='round';for(const s of x.strokes){ctx.strokeStyle=s.c||COL.scribble;ctx.lineWidth=s.w*w;ctx.beginPath();
  s.pts.forEach(([a,b],i)=>i?ctx.lineTo(a*w,b*h):ctx.moveTo(a*w,b*h));if(s.pts.length===1)ctx.lineTo(s.pts[0][0]*w+.1,s.pts[0][1]*h);ctx.stroke()}}}}
function rectPts(p){const [[a,b],[c,d]]=[p[0],p[p.length-1]];return [[a,b],[c,b],[c,d],[a,d]]}
function overlay(ph){const c=document.querySelector(`canvas[data-ov="${CSS.escape(ph.id)}"]`);if(!c)return;const img=c.previousElementSibling;
 const go=()=>{c.width=img.naturalWidth;c.height=img.naturalHeight;const x=c.getContext('2d');x.clearRect(0,0,c.width,c.height);paint(x,c.width,c.height,ph)};
 img.complete?go():img.onload=go}
// ---- editor ----
let E=null;
function openEd(ph,f){const d=D.fn[f];const x=F(ph.id,f);const img=new Image();img.src=ph.preview;
 E={ph,f,x,img,tool:d.mark==='scribble'?'brush':(d.mark==='box+object'?'box':(x.shape&&x.shape.type)||'lasso'),drag:null,width:0.012,hist:[]};
 $('#edt').textContent=`${d.label}: ${ph.file}`;
 $('#tools').innerHTML=d.mark==='selection'?`<button data-tool=rect>Rechteck</button><button data-tool=lasso>Lasso (frei)</button>`
  :d.mark==='scribble'?`Strich <input type=range id=bw min=0.003 max=0.05 step=0.001 value=0.012> <select id=bc><option value="#e02020">rot</option><option value="#1f6fe0">blau</option><option value="#20a040">grün</option></select>`:'';
 img.onload=()=>{const c=$('#cv canvas');const W=window.innerWidth-24,H=window.innerHeight-70;const s=Math.min(W/img.width,H/img.height);
  c.width=Math.round(img.width*s);c.height=Math.round(img.height*s);edPaint()};$('#ed').classList.add('open');markTool()}
function markTool(){document.querySelectorAll('[data-tool]').forEach(b=>b.classList.toggle('prim',b.dataset.tool===E.tool))}
function edPaint(){const c=$('#cv canvas'),x=c.getContext('2d');x.drawImage(E.img,0,0,c.width,c.height);paint(x,c.width,c.height,E.ph,E.f)}
function pos(e){const c=$('#cv canvas'),r=c.getBoundingClientRect();return [Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))]}
function snap(){E.hist.push(JSON.stringify({shape:E.x.shape,box:E.x.box,strokes:E.x.strokes}))}
document.addEventListener('pointerdown',e=>{if(!E||e.target!==$('#cv canvas'))return;e.preventDefault();e.target.setPointerCapture(e.pointerId);snap();const p=pos(e);
 if(E.tool==='brush'){E.x.strokes=E.x.strokes||[];E.cur={w:+($('#bw')?.value||E.width),c:$('#bc')?.value||'#e02020',pts:[p]};E.x.strokes.push(E.cur)}
 else if(E.tool==='box')E.drag=p;else E.x.shape={type:E.tool,pts:[p]};edPaint()});
document.addEventListener('pointermove',e=>{if(!E||!(e.buttons&1)||e.target!==$('#cv canvas'))return;const p=pos(e);
 if(E.tool==='brush'&&E.cur)E.cur.pts.push(p);else if(E.tool==='box'&&E.drag)E.x.box=[Math.min(E.drag[0],p[0]),Math.min(E.drag[1],p[1]),Math.max(E.drag[0],p[0]),Math.max(E.drag[1],p[1])];
 else if(E.x.shape){if(E.tool==='rect')E.x.shape.pts=[E.x.shape.pts[0],p];else E.x.shape.pts.push(p)}edPaint()});
document.addEventListener('pointerup',()=>{if(E){E.cur=null;E.drag=null}});
function closeEd(){if(!E)return;$('#ed').classList.remove('open');const ph=E.ph;E=null;save();redraw(ph)}
// ---- objects ----
let O=null;
function openOb(ph,f){O={ph,f,x:F(ph.id,f),max:f==='insert'?1:Math.max(...D.fn.multi.models.map(m=>D.refs[m]))};
 $('#obt').textContent=`${D.fn[f].label}: ${ph.file} — ${f==='insert'?'ein Objekt':'Klick-Reihenfolge = Bild 2, 3 … (Modelle mit weniger Plätzen nehmen die ersten)'}`;obPaint();$('#ob').classList.add('open')}
function obPaint(){const sel=O.x.objects;const grp=s=>D.objects.filter(o=>o.set===s).map(o=>{const i=sel.indexOf(o.id);
 return `<div class="o ${i>=0?'sel':''}" data-o="${o.id}">${i>=0?`<b>${i+2}</b>`:''}<img src="${o.thumb}" loading=lazy><div>${esc(o.name)}</div></div>`}).join('');
 $('#obgrid').innerHTML=`<h3>Satz 2 (Flux 3, 30.11., mit Details)</h3><div class=og>${grp(2)}</div><h3>Satz 1 (Flux 3, 30.11.)</h3><div class=og>${grp(1)}</div>`}
function closeOb(){if(!O)return;$('#ob').classList.remove('open');const ph=O.ph;O=null;save();redraw(ph)}
// ---- events ----
document.addEventListener('click',e=>{const t=e.target.closest('button,.o');if(!t)return;const ph=D.photos.find(p=>p.id===t.dataset.ph);
 if(t.dataset.mark){openEd(ph,t.dataset.mark);return}if(t.dataset.obj){openOb(ph,t.dataset.obj);return}
 if(t.dataset.tool&&E){E.tool=t.dataset.tool;markTool();return}
 if(t.id==='undo'&&E){const h=E.hist.pop();if(h){const v=JSON.parse(h);E.x.shape=v.shape;E.x.box=v.box;E.x.strokes=v.strokes}edPaint();return}
 if(t.id==='clear'&&E){snap();delete E.x.shape;delete E.x.box;E.x.strokes=[];edPaint();return}
 if(t.id==='done'){closeEd();return}if(t.id==='obdone'){closeOb();return}
 if(t.classList.contains('o')&&O){const s=O.x.objects,i=s.indexOf(t.dataset.o);if(i>=0)s.splice(i,1);else{if(O.max===1)s.length=0;if(s.length<O.max)s.push(t.dataset.o)}obPaint()}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){closeEd();closeOb()}if((e.ctrlKey||e.metaKey)&&e.key==='z'&&E){e.preventDefault();$('#undo').click()}});
document.addEventListener('change',e=>{const t=e.target,id=t.dataset.ph;if(!id)return;const ph=D.photos.find(p=>p.id===id);
 if(t.dataset.size){P(id).sizes[t.dataset.size]=t.checked;save();return}
 if(t.dataset.on){F(id,t.dataset.on).on=t.checked;save();redraw(ph);return}
 if(t.dataset.model){const m=F(id,t.dataset.fn).models,i=m.indexOf(t.dataset.model);if(t.checked&&i<0)m.push(t.dataset.model);if(!t.checked&&i>=0)m.splice(i,1);save();return}});
document.addEventListener('input',e=>{const t=e.target;if(t.dataset.prompt){F(t.dataset.ph,t.dataset.prompt).prompt=t.value;save()}});
(async()=>{try{A=await (await fetch('auftrag')).json()}catch(e){A={}}drawAll()})();
"""


def write_page() -> Path:
    data = json.dumps(page_data(), ensure_ascii=False).replace("</", "<\\/")
    page = ("<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>T1 markieren</title><style>{CSS}</style></head><body>"
            "<header><h1>T1 Extremfälle: markieren</h1><span id=sum></span><span id=saved></span>"
            "<span class=meta>Je Foto: Größen, Funktionen ankreuzen, je Funktion Prompt, Marke und Modelle. Grün = Fill, rot = Remove, "
            "blau = Insert-Box, rot gestrichelt = Gekritzel. Alles wird sofort gespeichert.</span></header><main></main>"
            "<div id=ed><div class=bar><span class=t id=edt></span><span id=tools></span><button id=undo>Rückgängig (Strg+Z)</button>"
            "<button id=clear>Löschen</button><button id=done class=prim>Fertig (Esc)</button></div><div id=cv><canvas></canvas></div></div>"
            "<div id=ob><div class=bar><span class=t id=obt></span><button id=obdone class=prim>Fertig (Esc)</button></div><div id=obgrid></div></div>"
            f"<script>window.DATA={data};</script><script>{JS}</script></body></html>")
    p = DIR / "markieren.html"
    p.write_text(page, encoding="utf-8")
    return p


def cmd_mark(a):
    page = write_page()
    afile = DIR / "auftrag.json"

    class Handler(http.server.SimpleHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0].lstrip("/")
            if path == "auftrag":
                self._send(200, afile.read_bytes() if afile.exists() else b"{}")
            elif path in ("", page.name) or (path.startswith(("vorschau/", "objekte/")) and ".." not in path):
                if not path:
                    self.path = "/" + page.name
                super().do_GET()
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != "/save":
                self.send_error(404)
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 20_000_000:
                    raise ValueError("request too large")
                data = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                tmp = afile.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                tmp.replace(afile)
            except (ValueError, UnicodeDecodeError) as e:
                self._send(400, str(e).encode("utf-8"), "text/plain; charset=utf-8")
                return
            self._send(200, b'{"ok": true}')

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=str(DIR)))
    url = f"http://127.0.0.1:{a.port}/{page.name}"
    print(f"Marking page: {url}  (saved into {afile})", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------- the run ----------

def sizes_of(ph: dict, order: dict) -> list[str]:
    """The ticked sizes the photo can give without upscaling (as the page counts them)."""
    s = order.get("sizes", {})
    return [k for k in SIZES if s.get(k) and (k == "orig" or ph["mp"] >= float(k))]


def scaled_size(ph: dict, size: str) -> tuple[int, int]:
    if size == "orig":
        return ph["w"], ph["h"]
    f = (float(size) * 1e6 / (ph["w"] * ph["h"])) ** 0.5
    return max(64, round(ph["w"] * f)), max(64, round(ph["h"] * f))


def is_marked(x: dict, fid: str) -> bool:
    mark = FN[fid][2]
    if mark == "selection":
        return len((x.get("shape") or {}).get("pts") or []) > 1
    if mark == "scribble":
        return bool(x.get("strokes"))
    if mark == "objects":
        return bool(x.get("objects"))
    if mark == "box+object":
        return bool(x.get("box")) and len(x.get("objects") or []) == 1
    return True


def jobs(order: dict, src: dict) -> tuple[list[tuple], list[str]]:
    """(jobs, skipped): one job per photo x ticked size x ticked function x ticked model; sizes 2, 4, 8 MP, then the
    originals (an out-of-memory crash, expected at the large sizes, only hits the end), within a size grouped by model
    (fewer swaps). A ticked function without its mark or prompt is skipped and named."""
    js, skipped = [], []
    for n, ph in enumerate(src["photos"], 1):
        o = order.get(ph["id"])
        if not o:
            continue
        for fid in ORDER:
            x = (o.get("fn") or {}).get(fid) or {}
            if not x.get("on"):
                continue
            if not is_marked(x, fid) or (not x.get("prompt", "").strip() and fid != "remove"):
                skipped.append(f"{ph['file']} {FN[fid][0]}: Marke oder Prompt fehlt")
                continue
            for size in sizes_of(ph, o):
                for mk in x.get("models") or []:
                    if mk in offered(fid):
                        js.append((mk, n, ph, size, fid, x))
    rank = {k: i for i, k in enumerate(m.key for m in models.MODELS)}
    js.sort(key=lambda j: (SIZES.index(j[3]), rank.get(j[0], 99), j[1], ORDER.index(j[4])))
    out = [(f"p{n:02d}-{size}-{fid}-{mk}", mk, ph, size, fid, x) for mk, n, ph, size, fid, x in js]
    return out, skipped


def selection_mask(size: tuple[int, int], shape: dict) -> Image.Image:
    W, H = size
    pts = shape["pts"]
    if shape.get("type") == "rect":
        (a, b), (c, d) = pts[0], pts[-1]
        pts = [(a, b), (c, b), (c, d), (a, d)]
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).polygon([(px * W, py * H) for px, py in pts], fill=255)
    return m


def box_mask(size: tuple[int, int], box) -> Image.Image:
    W, H = size
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rectangle([box[0] * W, box[1] * H, box[2] * W, box[3] * H], fill=255)
    return m


def draw_strokes(im: Image.Image, strokes: list) -> Image.Image:
    """The scribble drawn into the photo as the user draws it in PhotoCraft (stroke width relative to the width)."""
    out = im.copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    for s in strokes:
        w = max(2, round(float(s.get("w", 0.012)) * W))
        col = s.get("c") or "#e02020"
        pts = [(px * W, py * H) for px, py in s["pts"]]
        if len(pts) > 1:
            d.line(pts, fill=col, width=w, joint="curve")
        r = w / 2
        for px, py in (pts[0], pts[-1]) if len(pts) > 1 else pts:        # round caps
            d.ellipse([px - r, py - r, px + r, py + r], fill=col)
    return out


@functools.lru_cache(maxsize=2)
def _photo(file: str) -> Image.Image:
    return ts.load(PHOTOS / file)


def photo_at(ph: dict, size: str) -> Image.Image:
    im = _photo(ph["file"])
    wh = scaled_size(ph, size)
    return im if wh == im.size else im.resize(wh, Image.LANCZOS)


def objects_by_id(src: dict) -> dict:
    return {o["id"]: o for o in src["objects"]}


def build_case(app, job, objs: dict):
    """(request, picture, selection, preview) for one case."""
    _jid, mk, ph, size, fid, x = job
    label, mode, _mark, _hint = FN[fid]
    m = models.BY_KEY[mk]
    spec = m.modes[mode]
    pic = photo_at(ph, size)
    sel = None
    if fid == "scribble":
        pic = draw_strokes(pic, x["strokes"])
    elif fid in ("fill", "remove"):
        sel = selection_mask(pic.size, x["shape"])
    elif fid == "insert":
        sel = box_mask(pic.size, x["box"])
    prompt = x.get("prompt", "").strip()
    req = ts.window_request(app, mk, mode, prompt if not (mode == "remove" and not spec.remove_text) else "")
    if mode == "remove":
        req.remove_target = prompt if spec.remove_text else ""
    ids = list(x.get("objects") or [])
    if fid == "multi":
        ids = ids[: m.max_refs]
    if fid in ("multi", "insert"):
        req.refs = [ts.load(Path(objs[i]["src"])) for i in ids]
    if fid == "insert":
        req.bbox = True
    req.variants = 1
    prev = pic.copy()
    prev.thumbnail((PREVIEW_MAX, PREVIEW_MAX))
    if sel is not None:                          # the selection drawn on the preview, as on the marking page
        col = {"fill": (51, 204, 153), "remove": (255, 85, 85), "insert": (55, 142, 240)}[fid]
        ov = Image.new("RGB", prev.size, col)
        prev = Image.composite(Image.blend(prev, ov, 0.35), prev, sel.resize(prev.size))
    return req, pic, sel, prev


def describe_case(job, req, pic) -> dict:
    jid, mk, ph, size, fid, x = job
    sz = "Original" if size == "orig" else f"{size} MP"
    return {"block": "T1", "model": models.BY_KEY[mk].label, "model_key": mk,
            "function": f"{FN[fid][0]} · {ph['file']} · {sz} ({pic.size[0]} × {pic.size[1]})",
            "photo": ph["file"], "size": size, "fid": fid, "in_size": list(pic.size), "objects": x.get("objects") or [],
            "prompt": req.remove_target or req.params.prompt}


def load_order() -> tuple[dict, dict]:
    src = json.loads((DIR / "quellen.json").read_text(encoding="utf-8"))
    af = DIR / "auftrag.json"
    order = json.loads(af.read_text(encoding="utf-8")) if af.exists() else {}
    return order, src


def cmd_list(a):
    order, src = load_order()
    js, skipped = jobs(order, src)
    secs = 0
    for j in js:
        secs += SECS.get(j[1], 30) * (2 if j[3] in ("8", "orig") else 1)
        print(" ", j[0])
    for s in skipped:
        print("  ÜBERSPRUNGEN:", s)
    print(f"{len(js)} pictures, about {secs / 60:.0f} min GPU (8 MP and Original counted twice)")


def wait_for_comfy(seconds: int = 180) -> bool:
    """After a failure: is ComfyUI still listening? An out-of-memory crash of the process ends it; wait a little in case
    it is just busy freeing memory."""
    end = time.time() + seconds
    while True:
        if ts.comfy_up():
            return True
        if time.time() > end:
            return False
        print("   ComfyUI does not answer, waiting ...", flush=True)
        time.sleep(15)


def cmd_run(a):
    if not ts.comfy_up():
        sys.exit(f"ComfyUI is not running ({ts.URL}); the run (also --dry) reads its model lists.")
    order, src = load_order()
    js, skipped = jobs(order, src)
    for s in skipped:
        print("ÜBERSPRUNGEN:", s, flush=True)
    if not js:
        sys.exit("No case: nothing marked yet.")
    objs = objects_by_id(src)
    real = ts.ComfyUI(ts.URL)
    app = ts.base.make_app(ts.URL)
    app.inv = ts.make_inventory(real)
    out = (Path(a.into) if a.into else ts.OUT / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S") + "-t1")).resolve()
    for sub in ("eingabe", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    failed, t_start, last_model, done = 0, time.time(), None, 0
    for i, job in enumerate(js, 1):
        jid, mk = job[0], job[1]
        if jid in recs and ("error" not in recs[jid] or (recs[jid].get("oom") and not a.retry_oom)):
            continue                             # done, or an out-of-memory finding (again only with --retry-oom)
        try:
            req, pic, sel, prev = build_case(app, job, objs)
        except Exception as e:                   # noqa: BLE001  a case that cannot even be built is a finding too
            failed += 1
            recs[jid] = {"block": "T1", "model": mk, "function": FN[job[4]][0], "error": f"build: {type(e).__name__}: {e}"}
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {jid}: BUILD FAILED {recs[jid]['error']}", flush=True)
            continue
        rec = describe_case(job, req, pic)
        prev.save(out / "eingabe" / f"{jid}.png")
        comfy = ts.T.FakeComfy() if a.dry else real
        if not a.dry and last_model is not None and mk != last_model:
            ts.free_memory(real)
        last_model = mk
        t0 = time.time()
        try:
            res, run = ts.run_one(comfy, req, pic, sel)
        except Exception as e:                   # noqa: BLE001  one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            rec["oom"] = is_oom(e)
            rec["seconds"] = round(time.time() - t0, 1)
            recs[jid] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {jid}: {'OUT OF MEMORY' if rec['oom'] else 'FAILED'} {rec['error'][:300]}", flush=True)
            if not a.dry:
                if not wait_for_comfy():
                    app.root.destroy()
                    sys.exit(f"\nComfyUI is not running any more (after {jid}). Start it again, then the same line goes on:\n"
                             f"  .venv\\Scripts\\python.exe tests\\live_t1_extrem.py run --into \"{out}\"")
                ts.free_memory(real)
                last_model = None
            continue
        done += 1
        rec.update(seconds=round(time.time() - t0, 1), got=list(res.size), sent=run.get("size"))
        if a.dry:
            print(f"{i}/{len(js)} {jid}: {len(comfy.graphs)} graph(s), {len(comfy.uploads)} upload(s), in {pic.size}, "
                  f"out {res.size}", flush=True)
            recs[jid] = rec
            continue
        res.save(out / "bilder" / f"{jid}.png")
        recs[jid] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        left = (time.time() - t_start) / max(1, done) * (len(js) - i) / 60
        print(f"{i}/{len(js)} {jid}: {res.size[0]}x{res.size[1]}, {rec['seconds']} s (noch etwa {left:.0f} min)", flush=True)
    app.root.destroy()
    if a.dry:
        bad = [k for k, r in recs.items() if "error" in r]
        print(f"\nDRY: {len(js)} cases, {len(bad)} failed:")
        for k in bad:
            print(f"  {k}: {recs[k]['error']}")
        shutil.rmtree(out, ignore_errors=True)
        return len(bad)
    for k, r in recs.items():
        if "error" in r:
            print(f"  {'OOM ' if r.get('oom') else ''}{k}: {r['error'][:200]}")
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"Rate: .venv\\Scripts\\python.exe tests\\live_teststrecke.py rate \"{out}\" --port 8773", flush=True)
    return failed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mark")
    m.add_argument("--port", type=int, default=8772)
    m.add_argument("--no-open", action="store_true")
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true")
    r.add_argument("--into")
    r.add_argument("--retry-oom", action="store_true", help="run the cases that ran out of memory once more")
    a = ap.parse_args(argv)
    if a.cmd == "mark":
        cmd_mark(a)
    elif a.cmd == "list":
        cmd_list(a)
    elif a.cmd == "run":
        return 1 if cmd_run(a) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
