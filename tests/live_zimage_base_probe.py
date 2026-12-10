"""Manual check (not part of run_all.py): Z-Image Base, the variant of Z-Image Turbo (user 9.12.: "probelauf auf GPU für
z-image starten (5 bilder)"). Five prompts through the real code (Bridge._plan, Bridge._graph with Request.variant), the
Base file in the UNETLoader as a Model Links pick would put it, 30 steps, CFG 4, two of them with a negative prompt.

    python tests\\live_zimage_base_probe.py run [--into <folder>]
    python tests\\live_zimage_base_probe.py view [folder]

Output: data\\zimage-base-probe\\<time>\\ (bilder\\<cell>.png, records.json, vergleich.html).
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PCCOMFY_ALLOW_REAL_COMFY", "1")
if "PCCOMFY_HOME" not in os.environ:
    os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-zbase-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_sdxl_probe as probe  # noqa: E402  (CSS, JS)
import live_style_test as base  # noqa: E402
from pccomfy import variants, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

URL = "http://127.0.0.1:8188"
OUT = ROOT / "data" / "zimage-base-probe"
FILE = "z_image_int8_convrot.safetensors"
SEED = 2024
CANVAS = (1216, 832)
CELLS = [   # (id, prompt, negative)
    ("portrait", "close-up portrait of an old fisherman with a grey beard, weathered skin, wool cap, soft window light", ""),
    ("street", "a narrow street in an old Italian town at dusk, shop signs, people walking, warm lamps, wet cobblestones", ""),
    ("forest", "a mossy forest with ferns and a small wooden bridge over a stream, morning fog, sunbeams", ""),
    ("cafe_neg", "a cozy cafe interior with a barista making coffee, morning light, plants on the shelves",
     "blurry, low quality, oversaturated, cartoon"),
    ("poster_neg", 'a vintage travel poster of a lighthouse on a cliff, bold flat colours, the words "VISIT NORDHAVN" at the top',
     "photo, realistic, blurry text, misspelled words"),
]


def build(b: Bridge, prompt: str, negative: str):
    wf = str(ROOT / "workflows" / "z-image-t2i.json")
    req = Request(mode="txt2img", workflow=wf, variant=FILE, enhance=False, native=True, native_mp=4.0, base_res=1024)
    p = workflows.GenParams(prompt=prompt, negative=negative, seed=SEED)
    req, job = b._plan(req, p, None, None, CANVAS, [wf], editor=False, has_sel=False)
    graph, out_node = b._graph(req, p, None, None, wf)
    v = variants.get(FILE)
    for n in graph.values():        # what Model Links does: the Base file in place of the Turbo file
        if isinstance(n, dict) and n.get("class_type") == "UNETLoader" and n["inputs"].get("unet_name") == v.base:
            n["inputs"]["unet_name"] = FILE
    return graph, out_node, job.size


def cmd_run(a):
    try:
        socket.create_connection(("127.0.0.1", 8188), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({URL}).")
    out = (Path(a.into) if a.into else OUT / time.strftime("%Y%m%d-%H%M%S")).resolve()
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    comfy = ComfyUI(URL)
    b = Bridge(base._NoPhotoCraft(), comfy, out / "xch")
    failed, t_start = 0, time.time()
    for i, (cid, prompt, neg) in enumerate(CELLS, 1):
        if cid in recs and "error" not in recs[cid]:
            continue
        graph, out_node, size = build(b, prompt, neg)
        ks = graph[workflows.main_sampler(graph)]["inputs"]
        rec = {"prompt": prompt, "negative": neg, "asked": list(size), "seed": SEED, "steps": ks["steps"], "cfg": ks["cfg"],
               "sampler": ks["sampler_name"], "scheduler": ks["scheduler"]}
        t0 = time.time()
        try:
            hist = b._wait(comfy.queue(graph), graph, "z-image-t2i.json", 0, 1, "", lambda *x, **k: None)
            im = comfy.output_images(hist, out_node)[0].convert("RGB")
        except Exception as e:                 # one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            recs[cid] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(CELLS)} {cid}: FAILED {rec['error']}", flush=True)
            continue
        im.save(out / "bilder" / f"{cid}.png")
        rec.update(got=list(im.size), seconds=round(time.time() - t0, 1))
        recs[cid] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(CELLS)} {cid}: {im.size[0]}x{im.size[1]}, {rec['seconds']} s", flush=True)
    view = write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(CELLS)} pictures, {failed} failed, in {out}\n"
          f"View: {view.as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    cells = []
    for cid, r in recs.items():
        head = (f"<b>{html.escape(cid)}</b> {r['steps']} Steps, CFG {r['cfg']}, {r.get('seconds', '-')} s<br>"
                f"{html.escape(r['prompt'])}" + (f"<br>Negativ: {html.escape(r['negative'])}" if r["negative"] else ""))
        if "error" in r:
            cells.append(f"<div class=cell><div class=meta>{head}</div><div class=err>{html.escape(r['error'])}</div></div>")
            continue
        src = f"bilder/{cid}.png"
        cells.append(f"<div class=cell data-src='{src}' data-label='{html.escape(cid)}'><img src='{src}' loading=lazy "
                     f"alt='{cid}'><div class=meta>{head}</div></div>")
    page = (f"<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Z-Image Base</title><style>{probe.CSS}</style></head><body>"
            f"<header><h1>Z-Image Base: Probelauf</h1><span class=meta>Seed {SEED}. Klick: 100 %. Shift+Klick auf zwei Bilder: "
            f"A/B (Leertaste), F: einpassen. Ordner: {html.escape(str(out))}</span></header>"
            f"<main><div class=row>{''.join(cells)}</div></main><div id=ab><div class=bar></div><img alt=''></div>"
            f"<script>{probe.JS}</script></body></html>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--into", help="resume in this folder")
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    folder = Path(a.folder) if a.folder else sorted(p for p in OUT.iterdir() if (p / "records.json").exists())[-1]
    print(write_view(folder).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
