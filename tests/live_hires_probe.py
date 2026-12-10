"""Manual check (not part of run_all.py): the Hires fix of SD 1.5 / SDXL, three ways side by side (user 9.12.: "alle 3
testen, dann entscheiden. nimm juggernaut"):

    pixel  0.4   VAEDecode -> Lanczos -> VAEEncode -> second KSampler at denoise 0.4
    latent 0.55  LatentUpscaleBy -> second KSampler at 0.55
    latent 0.4   LatentUpscaleBy -> second KSampler at 0.4

plus the picture without the fix, made larger with Lanczos to the same size (the baseline). The graph is built by the real
code (Bridge._plan, Bridge._graph with Request.hires), the checkpoint's preset values as the window sets them.

    python tests\\live_hires_probe.py plan --ckpt <file> [--factor 2]
    python tests\\live_hires_probe.py run  --ckpt <file> [--factor 2] [--into <folder>]
    python tests\\live_hires_probe.py view [folder]

Output: data\\hires-probe\\<time>\\ (bilder\\<cell>.png, records.json, vergleich.html).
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
if "PCCOMFY_HOME" not in os.environ:          # never write the user's settings.json
    os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-hiresprobe-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image  # noqa: E402

import live_sdxl_probe as probe  # noqa: E402  (CSS, JS, models_dir)
import live_style_test as base  # noqa: E402
from pccomfy import custom_model, sdxl, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

URL = "http://127.0.0.1:8188"
BASE = ROOT / "data" / "hires-probe"
SEED = 4242
CANVAS = (1216, 832)
PROMPTS = {
    "portrait": "close-up portrait of an old fisherman with a grey beard, weathered skin, wool cap, soft window light",
    "street": "a narrow street in an old Italian town at dusk, shop signs, people walking, warm lamps, wet cobblestones",
    "forest": "a mossy forest with ferns and a small wooden bridge over a stream, morning fog, sunbeams",
}
WAYS = [("base", None, None), ("pixel04", "pixel", 0.4), ("latent055", "latent", 0.55), ("latent04", "latent", 0.4),
        ("model04", "model", 0.4), ("model03", "model", 0.3), ("model05", "model", 0.5)]
WAY_TEXT = {"base": "ohne Hires fix, Lanczos vergrößert", "pixel04": "Pixel-Upscale, Denoise 0,4",
            "latent055": "Latent-Upscale, Denoise 0,55", "latent04": "Latent-Upscale, Denoise 0,4",
            "model04": "4x-UltraSharp, Denoise 0,4", "model03": "4x-UltraSharp, Denoise 0,3", "model05": "4x-UltraSharp, Denoise 0,5"}


ONLY = {"prompts": None, "ways": None}      # --prompts / --ways narrow a round (the UltraSharp test: forest only)


def cells():
    return [(f"{pk}_{way}", pk, way, method, den) for pk in PROMPTS for way, method, den in WAYS
            if (not ONLY["prompts"] or pk in ONLY["prompts"]) and (not ONLY["ways"] or way in ONLY["ways"])]


def _sd15_info(name: str, mdir):
    """The file's Info when it is an SD 1.5 checkpoint (then it runs as in Your models: custom-sd15-t2i.json, its trained
    sizes, the SD 1.5 standard preset), else None (SDXL as before)."""
    path = custom_model.file_of(name, custom_model.folder_dirs(mdir, "checkpoints")) if mdir else None
    info = custom_model.info_of_file(path) if path else None
    return info if info is not None and info.family == custom_model.SD15 else None


def build(b: Bridge, name: str, mdir, pk: str, method, den, factor: float):
    sd15 = _sd15_info(name, mdir)
    vals = dict(custom_model.PRESETS[f"{custom_model.SD15}:standard"]) if sd15 else sdxl.start_values(name, mdir)
    wf = custom_model.WORKFLOWS[custom_model.SD15] if sd15 else "sdxl-t2i.json"
    custom = ({"folder": "checkpoints", "name": name, "family": sd15.family, "encoders": sd15.encoders, "vae": sd15.vae}
              if sd15 else None)
    req = Request(mode="txt2img", workflow=str(ROOT / "workflows" / wf), custom=custom,
                  sampler_override={k: vals[k] for k in probe.SAMPLER_KEYS if k in vals},
                  clip_skip=workflows.clip_skip_value(vals.get("clip_skip", -1)), prediction=str(vals.get("prediction", "auto")),
                  hires=factor if method else 0.0, hires_denoise=den or 0.4, hires_method=method or "pixel")
    p = workflows.GenParams(prompt=PROMPTS[pk], seed=SEED, checkpoint=name, negative="")
    req, job = b._plan(req, p, None, None, CANVAS, [req.workflow], editor=False, has_sel=False)
    graph, out_node = b._graph(req, p, None, None, req.workflow)
    return graph, out_node, job.size, vals


def cmd_plan(a):
    mdir = probe.models_dir()
    b = Bridge(base._NoPhotoCraft(), ComfyUI(URL), Path(tempfile.mkdtemp(prefix="hiresprobe-xch-")))
    for fid, pk, way, method, den in cells():
        g, _o, size, vals = build(b, a.ckpt, mdir, pk, method, den, a.factor)
        ks = [n["inputs"]["denoise"] for n in g.values() if isinstance(n, dict) and n.get("class_type") == "KSampler"]
        print(f"{fid:20} {size[0]}x{size[1]} denoise {ks} {vals.get('sampler')}/{vals.get('scheduler')} {vals.get('steps')} CFG {vals.get('cfg')}")
    print(f"\n{len(cells())} pictures, factor {a.factor}")


def cmd_run(a):
    try:
        socket.create_connection(("127.0.0.1", 8188), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({URL}).")
    mdir = probe.models_dir()
    out = (Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")).resolve()
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    comfy = ComfyUI(URL)
    b = Bridge(base._NoPhotoCraft(), comfy, out / "xch")
    js, failed, t_start = cells(), 0, time.time()
    for i, (fid, pk, way, method, den) in enumerate(js, 1):
        if fid in recs and "error" not in recs[fid]:
            continue
        graph, out_node, size, vals = build(b, a.ckpt, mdir, pk, method, den, a.factor)
        rec = {"prompt": pk, "way": way, "factor": a.factor, "asked": list(size), "seed": SEED,
               "values": {k: vals.get(k) for k in probe.SAMPLER_KEYS}}
        t0 = time.time()
        try:
            hist = b._wait(comfy.queue(graph), graph, "sdxl-t2i.json", 0, 1, "", lambda *x, **k: None)
            im = comfy.output_images(hist, out_node)[0].convert("RGB")
        except Exception as e:                 # one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            recs[fid] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {fid}: FAILED {rec['error']}", flush=True)
            continue
        rec["seconds"] = round(time.time() - t0, 1)
        if method is None:                     # the baseline: the same size as the fixed ones
            im = im.resize((round(im.width * a.factor), round(im.height * a.factor)), Image.LANCZOS)
        im.save(out / "bilder" / f"{fid}.png")
        rec["got"] = list(im.size)
        recs[fid] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(js)} {fid}: {im.size[0]}x{im.size[1]}, {rec['seconds']} s", flush=True)
    view = write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"View: {view.as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    """vergleich.html: one row per prompt; a click opens a picture at 100 %, Shift+click on two opens them as A/B."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    rows = []
    for pk, text in PROMPTS.items():
        cs = []
        for way, *_ in WAYS:
            fid = f"{pk}_{way}"
            r = recs.get(fid)
            if r is None:
                continue
            head = f"<b>{html.escape(WAY_TEXT[way])}</b><br>{r.get('got', r['asked'])}, {r.get('seconds', '-')} s"
            if "error" in r:
                cs.append(f"<div class=cell><div class=meta>{head}</div><div class=err>{html.escape(r['error'])}</div></div>")
                continue
            src = f"bilder/{fid}.png"
            cs.append(f"<div class=cell data-src='{src}' data-label='{html.escape(WAY_TEXT[way])}'><img src='{src}' "
                      f"loading=lazy alt='{fid}'><div class=meta>{head}</div></div>")
        if cs:
            rows.append(f"<h2>{html.escape(text)}</h2><div class=row>{''.join(cs)}</div>")
    page = (f"<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Hires-fix-Vergleich</title><style>{probe.CSS}</style></head><body>"
            f"<header><h1>Hires fix: drei Wege</h1><span class=meta>Seed {SEED}. Klick: 100 %. Shift+Klick auf zwei Bilder: "
            f"A/B (Leertaste), F: einpassen. Ordner: {html.escape(str(out))}</span></header>"
            f"<main>{''.join(rows)}</main><div id=ab><div class=bar></div><img alt=''></div><script>{probe.JS}</script></body></html>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--ckpt", required=True, help="the checkpoint as ComfyUI lists it")
        s.add_argument("--factor", type=float, default=2.0, choices=workflows.HIRES_FACTORS)
        s.add_argument("--prompts", nargs="*", help=f"only these of {list(PROMPTS)}")
        s.add_argument("--ways", nargs="*", help=f"only these of {[w[0] for w in WAYS]}")
        if name == "run":
            s.add_argument("--into", help="resume in this folder")
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    ONLY.update(prompts=getattr(a, "prompts", None), ways=getattr(a, "ways", None))
    if a.cmd == "plan":
        cmd_plan(a)
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    folder = Path(a.folder) if a.folder else sorted(p for p in BASE.iterdir() if (p / "records.json").exists())[-1]
    print(write_view(folder).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
