"""Manual check (not part of run_all.py): SDXL checkpoints that "do not work" in PxC (ticket sdxl-fix, user 3.12.: an anime
v-prediction checkpoint and an anime eps checkpoint gave grey pictures or colour blobs; a photo checkpoint ran fine).

The graph is built by the real code: the window's standard request for SDXL Text to image (live_style_test.standard_request),
the checkpoint's preset values as the window sets them (sdxl.start_values / sdxl.run_settings with the models folder, so the
suggestion reads the file header), then Bridge._plan and Bridge._graph. Part "a" is PxC as it is; part "b" varies one thing at a
time (prediction auto / v-prediction with and without zsnr, clip skip, sampler, CFG, RescaleCFG, a tag prompt) to find what
works. No checkpoint names in here (docs/plan/sdxl-varianten.md): they come on the command line by role.

    python tests\\live_sdxl_probe.py plan --ckpt v=<file> --ckpt e=<file> --ckpt r=<file>
    python tests\\live_sdxl_probe.py run  --ckpt ... [--only a] [--into <folder>] [--dry]
    python tests\\live_sdxl_probe.py view [folder]

Roles: v = a v-prediction checkpoint (header mark v_pred), e = an anime checkpoint without marks, r = a photo checkpoint
(the control). Output: data\\sdxl-probe\\<time>\\ (bilder\\<cell>.png, records.json, vergleich.html).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import socket
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PCCOMFY_ALLOW_REAL_COMFY", "1")
# the pictures go to the main folder's data\ also from a helper worktree (<repo>\.claude\worktrees\<name>)
_REAL_DATA = (ROOT.parents[2] if ROOT.parent.name == "worktrees" and ROOT.parents[1].name == ".claude" else ROOT) / "data"
if "PCCOMFY_HOME" not in os.environ:          # never write the user's settings.json (the window picks checkpoints)
    os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-sdxlprobe-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_style_test as base  # noqa: E402
from pccomfy import comfydir, sdxl, workflows  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

URL = "http://127.0.0.1:8188"
BASE = _REAL_DATA / "sdxl-probe"
MODEL = "sdxl"
SEED = 1234
CANVAS = (1344, 768)
PROMPTS = {
    "satz": "a man walking on a beach",
    "tags": "1girl, solo, smile, outdoors, cherry blossoms, masterpiece, best quality",
}
# (cell id, role, prompt, preset key or None = PxC's own choice, changes on top: prediction, zsnr, clip_skip, sampler,
#  scheduler, steps, cfg, rescale)
CELLS = [
    # a: PxC as it is (the preset the window gives each checkpoint)
    ("a_v_pxc_satz", "v", "satz", None, {}),
    ("a_v_pxc_tags", "v", "tags", None, {}),
    ("a_e_pxc_satz", "e", "satz", None, {}),
    ("a_e_pxc_tags", "e", "tags", None, {}),
    ("a_e_illu_satz", "e", "satz", sdxl.ILLUSTRATION, {}),
    ("a_e_illu_tags", "e", "tags", sdxl.ILLUSTRATION, {}),
    ("a_r_pxc_satz", "r", "satz", None, {}),
    # b: the v-prediction checkpoint, one change at a time from the Illustration (v-prediction) preset
    ("b_v_auto_tags", "v", "tags", None, {"prediction": "auto"}),
    ("b_v_auto_satz", "v", "satz", None, {"prediction": "auto"}),
    ("b_v_zsnr_tags", "v", "tags", None, {"zsnr": True}),
    ("b_v_auto_euler_tags", "v", "tags", None, {"prediction": "auto", "sampler": "euler"}),
    ("b_v_auto_cfg4_tags", "v", "tags", None, {"prediction": "auto", "cfg": 4.0}),
    ("b_v_auto_rescale_tags", "v", "tags", None, {"prediction": "auto", "rescale": 0.7}),
    ("b_v_auto_clip1_tags", "v", "tags", None, {"prediction": "auto", "clip_skip": -1}),
    ("b_v_eps_tags", "v", "tags", sdxl.ILLUSTRATION, {"force_eps": True}),
    # b: the anime eps checkpoint
    ("b_e_std_clip2_tags", "e", "tags", sdxl.STANDARD, {"clip_skip": -2}),
    ("b_e_illu_clip1_tags", "e", "tags", sdxl.ILLUSTRATION, {"clip_skip": -1}),
    ("b_e_illu_euler_tags", "e", "tags", sdxl.ILLUSTRATION, {"sampler": "euler"}),
    ("b_e_illu_cfg7_tags", "e", "tags", sdxl.ILLUSTRATION, {"cfg": 7.0}),
    ("b_e_illu_cfg4_tags", "e", "tags", sdxl.ILLUSTRATION, {"cfg": 4.0}),
    ("b_e_vpred_tags", "e", "tags", sdxl.ILLUSTRATION_V, {}),
    ("b_e_illu_1024_tags", "e", "tags", sdxl.ILLUSTRATION, {"canvas": (1024, 1024)}),
    # c: after the fix (clip skip -1 = off drops CLIPSetLastLayer, SDXL's own penultimate layer)
    ("c_e_std_satz", "e", "satz", sdxl.STANDARD, {}),
    ("c_e_std_tags", "e", "tags", sdxl.STANDARD, {}),
    ("c_r_std_satz", "r", "satz", sdxl.STANDARD, {}),
    ("c_v_std_tags", "v", "tags", sdxl.STANDARD, {}),
    ("c_v_auto_euler_satz", "v", "satz", None, {"prediction": "auto", "sampler": "euler"}),
    ("c_v_auto_euler_cfg45_tags", "v", "tags", None, {"prediction": "auto", "sampler": "euler", "cfg": 4.5}),
    ("c_v_auto_euler_cfg45_rescale_tags", "v", "tags", None,
     {"prediction": "auto", "sampler": "euler", "cfg": 4.5, "rescale": 0.7}),
]
SAMPLER_KEYS = ("sampler", "scheduler", "steps", "cfg")


def models_dir() -> Path | None:
    """ComfyUI's models folder (from the process on port 8188, as the window finds it), so the suggestion reads headers."""
    root = comfydir.find_root(URL)
    return comfydir.models_dir_of(root) if root is not None else None


def cell_values(name: str, preset: str | None, ch: dict, mdir) -> dict:
    """What the window would send for this checkpoint (its preset, the suggestion when none is given), with the cell's changes."""
    key = preset or sdxl.suggest(name, mdir)
    vals = dict(sdxl.PRESETS[key])
    vals.update({k: v for k, v in ch.items() if k in (*SAMPLER_KEYS, "prediction", "clip_skip")})
    return {"preset": key, **vals, "zsnr": bool(ch.get("zsnr")), "rescale": ch.get("rescale"),
            "force_eps": bool(ch.get("force_eps")), "canvas": tuple(ch.get("canvas", CANVAS))}


def build(b: Bridge, req0, name: str, pk: str, vals: dict):
    """The graph the bridge sends for this cell (and the asked size)."""
    req = replace(req0, sampler_override={k: vals[k] for k in SAMPLER_KEYS},
                  clip_skip=workflows.clip_skip_value(vals["clip_skip"]), prediction=str(vals["prediction"]))
    p = replace(req.params, prompt=PROMPTS[pk], seed=SEED, checkpoint=name, negative="")
    wf = req.workflow
    req, job = b._plan(req, p, None, None, vals["canvas"], [wf], editor=False, has_sel=False)
    graph, out_node = b._graph(req, p, None, None, wf)
    msd = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == "ModelSamplingDiscrete"]
    if vals["zsnr"]:
        for nid in msd:
            graph[nid]["inputs"]["zsnr"] = True
    ks = workflows.main_sampler(graph) or next(nid for nid, n in graph.items() if n.get("class_type") == "KSampler")
    if vals["force_eps"]:          # a counter check: eps forced on a v-prediction file
        graph["probe_eps"] = {"class_type": "ModelSamplingDiscrete",
                              "inputs": {"model": graph[ks]["inputs"]["model"], "sampling": "eps", "zsnr": False}}
        graph[ks]["inputs"]["model"] = ["probe_eps", 0]
    if vals["rescale"]:
        graph["probe_rescale"] = {"class_type": "RescaleCFG",
                                  "inputs": {"model": graph[ks]["inputs"]["model"], "multiplier": float(vals["rescale"])}}
        graph[ks]["inputs"]["model"] = ["probe_rescale", 0]
    return graph, out_node, job.size


def summary(graph) -> dict:
    ks = next(n["inputs"] for n in graph.values() if isinstance(n, dict) and n.get("class_type") == "KSampler")
    msd = [n["inputs"] for n in graph.values() if isinstance(n, dict) and n.get("class_type") == "ModelSamplingDiscrete"]
    clip = [n["inputs"]["stop_at_clip_layer"] for n in graph.values() if isinstance(n, dict)
            and n.get("class_type") == "CLIPSetLastLayer"]
    return {"steps": ks["steps"], "cfg": ks["cfg"], "sampler": ks["sampler_name"], "scheduler": ks["scheduler"],
            "msd": [f"{m['sampling']}{' zsnr' if m['zsnr'] else ''}" for m in msd], "clip_skip": clip,
            "rescale": any(n.get("class_type") == "RescaleCFG" for n in graph.values() if isinstance(n, dict))}


def parse_roles(items) -> dict:
    roles = {}
    for it in items or ():
        k, _, v = it.partition("=")
        roles[k.strip()] = v.strip()
    missing = sorted({c[1] for c in CELLS} - set(roles))
    if missing:
        sys.exit(f"--ckpt missing for role(s) {missing} (e.g. --ckpt v=<file>)")
    return roles


def selected(only):
    return [c for c in CELLS if not only or any(c[0].startswith(o) for o in only)]


def setup(a):
    roles = parse_roles(a.ckpt)
    mdir = models_dir()
    app = base.make_app(URL)
    req0, _label = base.standard_request(app, MODEL)
    return roles, mdir, app, req0


def cmd_plan(a):
    roles, mdir, app, req0 = setup(a)
    b = Bridge(base._NoPhotoCraft(), ComfyUI(URL), Path(tempfile.mkdtemp(prefix="sdxlprobe-xch-")))
    print(f"models folder {mdir}; base request {Path(req0.workflow).name}")
    for r, n in roles.items():
        print(f"role {r}: suggest {sdxl.suggest(n, mdir)}, run_settings {sdxl.run_settings(n, mdir)}")
    for fid, role, pk, preset, ch in selected(a.only):
        vals = cell_values(roles[role], preset, ch, mdir)
        g, _o, size = build(b, req0, roles[role], pk, vals)
        print(f"{fid:24} {vals['preset']:15} {size[0]}x{size[1]} {summary(g)}")
    print(f"\n{len(selected(a.only))} pictures")
    app.root.destroy()


def cmd_run(a):
    if not a.dry:
        try:
            socket.create_connection(("127.0.0.1", 8188), timeout=2).close()
        except OSError:
            sys.exit(f"ComfyUI is not running ({URL}).")
    roles, mdir, app, req0 = setup(a)
    out = (Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")).resolve()
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    comfy = ComfyUI(URL)
    b = Bridge(base._NoPhotoCraft(), comfy, out / "xch")
    js, failed, t_start = selected(a.only), 0, time.time()
    for i, (fid, role, pk, preset, ch) in enumerate(js, 1):
        if fid in recs and "error" not in recs[fid]:
            continue
        vals = cell_values(roles[role], preset, ch, mdir)
        graph, out_node, size = build(b, req0, roles[role], pk, vals)
        rec = {"role": role, "prompt": pk, "preset": vals["preset"], "changes": {k: v for k, v in ch.items() if k != "canvas"},
               "asked": list(size), "seed": SEED, **summary(graph)}
        if a.dry:
            print(f"{i}/{len(js)} {fid}: {rec} (dry)", flush=True)
            continue
        t0 = time.time()
        try:
            hist = b._wait(comfy.queue(graph), graph, str(req0.workflow), 0, 1, "", lambda *x, **k: None)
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
header{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 16px}
header h1{font-size:17px;margin:0}
main{padding:12px 16px}
h2{font-size:15px;margin:18px 0 8px}
.row{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px;align-items:start}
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
GROUPS = {"a_v": "v-Prediction-Checkpoint, PxC wie es ist", "a_e": "Anime-Checkpoint ohne Marken, PxC wie es ist",
          "a_r": "Foto-Checkpoint (Kontrolle)", "b_v": "v-Prediction-Checkpoint, je eine Änderung",
          "b_e": "Anime-Checkpoint ohne Marken, je eine Änderung",
          "c_e": "Nach dem Fix (Clip skip -1 = Node raus): Anime-Checkpoint ohne Marken, Standard",
          "c_r": "Nach dem Fix: Foto-Checkpoint, Standard", "c_v": "Nach dem Fix: v-Prediction-Checkpoint"}


def write_view(out: Path) -> Path:
    """vergleich.html: one row per group; a click opens a picture at 100 %, Shift+click on two opens them as A/B."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    rows = []
    for g, title in GROUPS.items():
        cells = []
        for fid, r in recs.items():
            if not fid.startswith(g + "_"):
                continue
            head = (f"<b>{html.escape(fid)}</b><br>{html.escape(r['preset'])}, {r['sampler']}/{r['scheduler']} {r['steps']} "
                    f"CFG {r['cfg']}, clip {r['clip_skip']}, MSD {html.escape(str(r['msd']) or '-')}"
                    f"{', RescaleCFG' if r.get('rescale') else ''}; {html.escape(PROMPTS[r['prompt']])}")
            if "error" in r:
                cells.append(f"<div class=cell><div class=meta>{head}</div><div class=err>{html.escape(r['error'])}</div></div>")
                continue
            src = f"bilder/{fid}.png"
            cells.append(f"<div class=cell data-src='{src}' data-label='{html.escape(fid)}'><img src='{src}' loading=lazy "
                         f"alt='{fid}'><div class=meta>{head}</div></div>")
        if cells:
            rows.append(f"<h2>{html.escape(title)}</h2><div class=row>{''.join(cells)}</div>")
    page = (f"<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>SDXL-Probe</title><style>{CSS}</style></head><body>"
            f"<header><h1>SDXL: Checkpoints, die nicht gingen</h1><span class=meta>Seed {SEED}. Klick: 100 %. "
            f"Shift+Klick auf zwei Bilder: A/B (Leertaste), F: einpassen. Ordner: {html.escape(str(out))}</span></header>"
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
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--ckpt", action="append", help="role=checkpoint name as ComfyUI lists it (roles v, e, r)")
        s.add_argument("--only", nargs="*", help="cell id prefixes (a, b_v, ...)")
        if name == "run":
            s.add_argument("--into", help="resume in this folder")
            s.add_argument("--dry", action="store_true", help="build every graph, queue nothing")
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
