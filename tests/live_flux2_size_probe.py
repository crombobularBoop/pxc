"""Manual check (not part of run_all.py): Flux 2 Klein (9B) Text to image, "stretched" pictures (ticket fix-flux2-stretch,
user 3.12.). The user saw elongated pictures on the other PC; the offline check found the aspect ratio right. Hypotheses:
(1) Text to image renders at the canvas size up to "Original size" 4 MP (gui_common.NATIVE_MP) and Klein 9B, a ~1 MP model,
stretches or doubles subjects at large sizes; (2) a scheduler other than Flux2Scheduler (workflows._set_custom puts a
BasicScheduler in its place, the resolution-dependent shift is lost).

The graph is built by the real code: the window's standard request for Flux 2 Text to image (live_style_test.standard_request),
then Bridge._plan (canvas -> generation size, capped at native_mp) and Bridge._graph. Matrix: 2 prompts x 2 canvases
(3000x2000 landscape, 2000x3000 portrait) x cap 4 / 2 / 1 MP with Flux2Scheduler, plus cap 4 MP with BasicScheduler
("simple"); seed 1234, everything else the standard values = 16 pictures.

    python tests\\live_flux2_size_probe.py plan             (the sizes and settings; no ComfyUI needed)
    python tests\\live_flux2_size_probe.py run [--into <folder>] [--dry]
    python tests\\live_flux2_size_probe.py view [folder]    (writes vergleich.html)

Output: data\\flux2-probe\\<time>\\ (bilder\\<prompt>_<canvas>_<cap>_<scheduler>.png, records.json, vergleich.html).
"""
from __future__ import annotations

import argparse
import html
import json
import socket
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_style_test as base  # noqa: E402  (the app and the standard request of the Styles round)
from pccomfy import config as cfgmod  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

BASE = cfgmod.CONFIG_DIR / "flux2-probe"
MODEL = "flux2"
SEED = 1234
PROMPTS = {
    "person": "Full-body photo of a woman standing on a city sidewalk, wearing a long beige coat, jeans and white sneakers, "
              "arms relaxed, looking at the camera, natural daylight.",
    "katze": "Photo of a ginger cat sitting on a wooden kitchen table, looking at the camera, soft window light.",
}
CANVASES = {"quer": (3000, 2000), "hoch": (2000, 3000)}
# (cap in MP, scheduler name): the window's own Flux2Scheduler at every cap, BasicScheduler only at 4 MP
VARIANTS = ((4.0, "Flux2Scheduler"), (2.0, "Flux2Scheduler"), (1.0, "Flux2Scheduler"), (4.0, "simple"))
SCHED_NAME = {"Flux2Scheduler": "Flux2Scheduler", "simple": "BasicScheduler simple"}


def jobs(prompts=None):
    """(fid, prompt key, canvas key, cap, scheduler); `prompts`: only these prompt keys (user 4.12.: 8 pictures, one prompt)."""
    return [(f"{pk}_{ck}_{cap:g}MP_{'f2s' if sc == 'Flux2Scheduler' else 'basic'}", pk, ck, cap, sc)
            for pk in PROMPTS if not prompts or pk in prompts for ck in CANVASES for cap, sc in VARIANTS]


def build(b: Bridge, req0, pk: str, ck: str, cap: float, sched: str):
    """The graph, the generation size and the scheduler node class the bridge sends for this cell."""
    req = replace(req0, native_mp=cap, sampler_override={**req0.sampler_override, "scheduler": sched})
    p = replace(req.params, prompt=PROMPTS[pk], seed=SEED, scheduler=sched)
    wf = req.workflow
    req, job = b._plan(req, p, None, None, CANVASES[ck], [wf], editor=False, has_sel=False)
    graph, out_node = b._graph(req, p, None, None, wf)
    cls = sorted({n["class_type"] for n in graph.values() if isinstance(n, dict)
                  and n.get("class_type") in ("Flux2Scheduler", "BasicScheduler")})
    return graph, out_node, job.size, cls, req


def cmd_plan(a):
    app = base.make_app(cfgmod.load()["comfyui"]["url"])
    req0, label = base.standard_request(app, MODEL)
    b = Bridge(base._NoPhotoCraft(), ComfyUI(cfgmod.load()["comfyui"]["url"]), Path(a.tmp or BASE / "_plan"))
    print(f"{label}: {Path(req0.workflow).name}, steps {req0.params.steps}, cfg {req0.params.cfg}, sampler "
          f"{req0.params.sampler}/{req0.params.scheduler}, native_mp {req0.native_mp}, enhance {req0.enhance}, "
          f"override {req0.sampler_override}")
    for fid, pk, ck, cap, sc in jobs():
        _g, _o, size, cls, _r = build(b, req0, pk, ck, cap, sc)
        print(f"{fid:28} canvas {CANVASES[ck]} -> {size[0]}x{size[1]} ({size[0] * size[1] / 1e6:.2f} MP), {cls}")
    print(f"\n{len(jobs())} pictures")
    app.root.destroy()


def cmd_run(a):
    url = cfgmod.load()["comfyui"]["url"]
    host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
    if not a.dry:
        try:
            socket.create_connection((host, port), timeout=2).close()
        except OSError:
            sys.exit(f"ComfyUI is not running ({url}). Start it first.")
    out = Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    comfy = ComfyUI(url)
    b = Bridge(base._NoPhotoCraft(), comfy, out / "xch")
    app = base.make_app(url)
    req0, label = base.standard_request(app, MODEL)
    js, failed, t_start = jobs(a.prompt), 0, time.time()
    for i, (fid, pk, ck, cap, sc) in enumerate(js, 1):
        if fid in recs and "error" not in recs[fid]:
            continue
        graph, out_node, size, cls, req = build(b, req0, pk, ck, cap, sc)
        rec = {"prompt": pk, "canvas": list(CANVASES[ck]), "cap_mp": cap, "scheduler": SCHED_NAME[sc], "nodes": cls,
               "asked": list(size), "seed": SEED, "steps": req.params.steps, "cfg": req.params.cfg,
               "sampler": req.params.sampler}
        if a.dry:
            print(f"{i}/{len(js)} {fid}: {size[0]}x{size[1]} {cls} (dry)", flush=True)
            continue
        t0 = time.time()
        try:
            hist = b._wait(comfy.queue(graph), graph, str(req.workflow), 0, 1, "", lambda *x, **k: None)
            im = comfy.output_images(hist, out_node)[0].convert("RGB")
        except Exception as e:                 # one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            recs[fid] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {fid}: FAILED {rec['error']}", flush=True)
            continue
        im.save(out / "bilder" / f"{fid}.png")
        rec.update(got=list(im.size), seconds=round(time.time() - t0, 1))
        recs[fid] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(js)} {fid}: {im.size[0]}x{im.size[1]}, {rec['seconds']} s", flush=True)
    app.root.destroy()
    if a.dry:
        return 0
    view = write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"View: {view.as_uri()}", flush=True)
    return failed


CSS = """
:root{color-scheme:dark light;--bg:#1e1e1e;--fg:#e8e8e8;--mut:#a0a0a0;--card:#2a2a2a;--line:#444;--acc:#378ef0}
@media (prefers-color-scheme:light){:root{--bg:#f4f4f4;--fg:#1a1a1a;--mut:#666;--card:#fff;--line:#ccc}}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 16px;
 display:flex;flex-wrap:wrap;gap:8px;align-items:center}
header h1{font-size:17px;margin:0 12px 0 0}
button{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:3px 10px;cursor:pointer}
button.on{background:var(--acc);color:#fff;border-color:var(--acc)}
main{padding:12px 16px}
h2{font-size:15px;margin:18px 0 8px}
.row{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;align-items:start}
.cell{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px}
.cell img{display:block;width:100%;height:auto;border-radius:4px;cursor:zoom-in}
.cell.sel{outline:3px solid var(--acc)}
.meta{font-size:12px;color:var(--mut);margin:4px 0}.meta b{color:var(--fg)}.err{color:#f77}
#ab{position:fixed;inset:0;background:#000;display:none;z-index:9;overflow:auto}#ab.open{display:block}
#ab img{display:block;margin:0 auto;max-width:none}#ab .bar{position:fixed;top:8px;left:8px;background:#000c;color:#fff;
 padding:4px 10px;border-radius:6px;font-size:13px}
#ab.fit img{max-width:100vw;max-height:100vh}
"""
JS = """
const ab=document.getElementById('ab'),img=ab.querySelector('img'),bar=ab.querySelector('.bar');let pair=[],k=0;
function open(list){pair=list;k=0;paint();ab.classList.add('open')}
function paint(){const c=pair[k];img.src=c.dataset.src;bar.textContent=(pair.length>1?(k===0?'A: ':'B: '):'')+c.dataset.label+
 (pair.length>1?'  (Leertaste: A/B wechseln)':'')+'  F: einpassen/100 %  Esc: schließen'}
document.addEventListener('click',e=>{const c=e.target.closest('.cell');
 if(c&&e.target.tagName==='IMG'){if(e.shiftKey){c.classList.toggle('sel');const s=[...document.querySelectorAll('.cell.sel')];
  if(s.length===2){s.forEach(x=>x.classList.remove('sel'));open(s)}return}open([c]);return}
 if(e.target.closest('#ab'))ab.classList.remove('open')});
document.addEventListener('keydown',e=>{if(!ab.classList.contains('open'))return;
 if(e.key==='Escape')ab.classList.remove('open');if(e.key===' '&&pair.length>1){e.preventDefault();k=1-k;paint()}
 if(e.key==='f'||e.key==='F')ab.classList.toggle('fit')});
"""


def write_view(out: Path) -> Path:
    """vergleich.html: one row per prompt and canvas, the columns 4 MP / 2 MP / 1 MP (Flux2Scheduler) and 4 MP BasicScheduler.
    A click opens the picture at 100 %; Shift+click on two pictures opens them as A/B (space switches)."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    rows = []
    for pk, prompt in PROMPTS.items():
        if not any(k.startswith(f"{pk}_") for k in recs):
            continue                    # a prompt left out of the run (--prompt)
        for ck, (cw, ch) in CANVASES.items():
            cells = []
            for cap, sc in VARIANTS:
                fid = f"{pk}_{ck}_{cap:g}MP_{'f2s' if sc == 'Flux2Scheduler' else 'basic'}"
                r = recs.get(fid)
                head = f"<b>{cap:g} MP</b>, {html.escape(SCHED_NAME[sc])}"
                if not r:
                    cells.append(f"<div class=cell><div class=meta>{head}</div>–</div>")
                elif "error" in r:
                    cells.append(f"<div class=cell><div class=meta>{head}</div><div class=err>{html.escape(r['error'])}</div></div>")
                else:
                    src = f"bilder/{fid}.png"
                    got = "×".join(map(str, r["got"]))
                    lab = f"{fid}  {got}"
                    cells.append(f"<div class=cell data-src='{src}' data-label='{html.escape(lab)}'><div class=meta>{head}</div>"
                                 f"<img src='{src}' loading=lazy alt='{fid}'><div class=meta>verlangt "
                                 f"{r['asked'][0]}×{r['asked'][1]}, bekommen {got}, {r['seconds']} s</div></div>")
            rows.append(f"<h2>{html.escape(pk)} · Leinwand {cw}×{ch} ({ck})</h2><p class=meta>{html.escape(prompt)}</p>"
                        f"<div class=row>{''.join(cells)}</div>")
    page = (f"<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Flux 2 Größen-Probe</title><style>{CSS}</style></head><body>"
            f"<header><h1>Flux 2 Klein Text to image: Größe und Scheduler</h1><span class=meta>Seed {SEED}. Klick: 100 %. "
            f"Shift+Klick auf zwei Bilder: A/B (Leertaste). Ordner: {html.escape(str(out))}</span></header>"
            f"<main>{''.join(rows)}</main><div id=ab><div class=bar></div><img alt=''></div><script>{JS}</script></body></html>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def latest(folder):
    if folder:
        return Path(folder)
    runs = sorted(p for p in BASE.iterdir() if (p / "records.json").exists())
    if not runs:
        sys.exit(f"No round in {BASE}")
    return runs[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--tmp", help="exchange folder of the bridge (default data\\flux2-probe\\_plan)")
    r = sub.add_parser("run")
    r.add_argument("--into", help="resume in this folder")
    r.add_argument("--dry", action="store_true", help="build every graph, queue nothing")
    r.add_argument("--prompt", action="append", choices=sorted(PROMPTS), help="only this prompt (repeatable); default all")
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        cmd_plan(a)
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    print(write_view(latest(a.folder)).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
