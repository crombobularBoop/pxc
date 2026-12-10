r"""Manual check (not part of run_all.py): the long test run of 4.12. (docs/plan/teststrecke-2026-12-04.md).

Every picture goes through the plugin's real bridge (Bridge.run) against the PhotoCraft simulator of
tests/test_reference_mode.py, with the Request the window builds from the model's factory settings (saved pages ignored),
seed 1234. Blocks (user 4.12.: "T2 direkt starten, T1 kürzen (keine t2i, keine expand), T3 starten"):

  T2  Custom model: every custom model file ComfyUI lists that PxC recognises and can run (SD 1.5, SDXL, Anima ...),
      4 prompts each with the preset PxC suggests; Realistic Vision once more with the separate VAE wired in (does PxC
      need a VAE choice?).
  T1  Release round 1.3.0, shortened: every model x every picture function once (Edit, Multi image edit, Insert reference,
      Fill, Remove, Sketch, Scribble on photo, Scribble with reference, Refine, Upscale); no Text to image, Layout or Expand.
  T2A The anime files of T2 again (Illustrious, NoobAI, Anima) with tag prompts that suit them (user 4.12.).
  T3  Text to image, all models side by side: 8 prompts (those of G5/G17), 1024 x 1024; Z-Image without and with the
      prompt writer.

    python tests\live_teststrecke.py list [--blocks T2 T1 T3]
    python tests\live_teststrecke.py run --dry [--blocks ...]     every graph built against a fake ComfyUI, nothing queued
    python tests\live_teststrecke.py run [--blocks T2 T1 T3] [--into <folder>]   the GPU run (remind the user first)
    python tests\live_teststrecke.py view [folder]

Output: data\teststrecke\<time>\ (eingabe\, bilder\, records.json, uebersicht.html); a run with --into goes on where it
stopped. The rating page comes with `rate` (docs/plan/teststrecke-2026-12-04.md).
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import os
import shutil
import socket
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PCCOMFY_ALLOW_REAL_COMFY", "1")
if "PCCOMFY_HOME" not in os.environ:          # never touch the user's settings.json (the checkpoint pick is a setting)
    os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-teststrecke-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image  # noqa: E402

import live_fill_flux as lff  # noqa: E402  (selection shapes)
import live_sketch as ls  # noqa: E402  (draw_scribble)
import live_style_test as base  # noqa: E402  (make_app)
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator, FakeComfy)
from pccomfy import comfydir, inventory, models, sdxl  # noqa: E402
from pccomfy import config as cfgmod  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

URL = "http://127.0.0.1:8188"
OUT = ROOT / "data" / "teststrecke"
SEED = 1234
PHOTOS = Path(r"C:\programs\testpics magnific\2MP")
IN = ROOT / "data" / "original-size" / "eingabe"           # 05.png, katze-4mp.png ... (live_original_size.py prepare)
SKETCH = ROOT / "data" / "sketch-test" / "round3-20261109-094900" / "eingabe" / "1.png"
SCRIBBLE_PHOTOS = Path(r"D:\testpics\testpics2")
SCRIBBLE_REFS = Path(r"D:\testpics\testpics1")
SQUARE = (1024, 1024)

# ---------- T1: the picture functions ----------
# function id: (window mode, picture, prompt / remove target, selection shape, box as fractions, extra)
T1_CASES = {
    "edit": ("edit", "05.png", "Make it a sunny autumn day with orange and yellow leaves on the trees and in the grass.",
             None, None, {}),
    "multi": ("multi_edit", "05.png", "Add the cat from the second image, sitting in the grass in front of the boy.",
              None, None, {"refs": ["katze-4mp.png"]}),
    "insert": ("multi_edit", "05.png", "Add the cat from the second image, sitting in the grass.", "rect",
               (0.55, 0.62, 0.80, 0.95), {"refs": ["katze-4mp.png"], "bbox": True}),
    "fill": ("inpaint", "05.png", "a brown dog sitting in the grass", "lasso", (0.53, 0.68, 0.71, 0.98), {}),
    "remove": ("remove", "05.png", "the brown goat", "lasso", (0.71, 0.32, 1.00, 0.92), {}),
    "sketch": ("sketch", "sketch", "a cozy wooden cabin by a lake, photograph", None, None, {}),
    "scribble": ("scribble", "scribble", "a beagle dog", None, None, {}),
    "refscribble": ("scribble", "scribble", "", None, None, {"ref": "Screenshot 2025-04-10 184350.png", "obj": "beagle dog"}),
    "refine": ("refine", "11.png", None, None, None, {}),
    "upscale": ("upscale", "01.png", None, None, None, {}),
}
T1_LABEL = {"edit": "Edit image", "multi": "Multi image edit", "insert": "Insert reference", "fill": "Fill selection",
            "remove": "Remove", "sketch": "Sketch to image", "scribble": "Scribble on photo",
            "refscribble": "Scribble with reference", "refine": "Refine", "upscale": "Upscale"}
T1_MODELS = ("flux3", "flux2", "qwen", "fibo", "minimax", "ming")
# the scribble of round 6's first pair (live_ref_scribble.PAIRS[0]): a beagle drawn as a hatched outline
SCRIBBLE = ("Screenshot 2025-03-14 091321.png", "dog", 0.30, 0.86, 0.22, "hatch")


def t1_offered(mk: str, fid: str) -> bool:
    m = models.BY_KEY[mk]
    mode = T1_CASES[fid][0]
    if mode not in m.modes:
        return False
    spec = m.modes[mode]
    if fid == "insert":
        return mk == "flux3"                           # Insert reference is a tab of Fill at Flux 3 only
    if fid == "refscribble":
        return bool(spec.ref_scribble) and m.max_refs > 0 and mk not in ("fibo", "minimax")   # off since 15.11. / 21.11.
    if fid in ("multi", "insert"):
        return m.max_refs > 0
    return True


def t1_jobs():
    return [("T1", f"{mk}-{fid}", mk, fid) for mk in T1_MODELS for fid in T1_CASES if t1_offered(mk, fid)]


# ---------- T2: custom model files ----------
T2_PROMPTS = {
    "foto": "photo of a fisherman mending his nets on a wooden pier at golden hour, detailed skin, 35mm",
    "portrait": "close-up portrait of an old woman with silver hair and a knitted scarf, soft window light",
    "illu": "illustration of a girl with a red umbrella walking through a rainy city at night, anime style",
    "produkt": "product photo of a leather wristwatch on a slate stone, studio light, sharp focus",
}
EXTRA_VAE = "vae-ft-mse-840000-ema-pruned.safetensors"     # Realistic Vision 6 B1 is the noVAE build


def t2_files(inv) -> list[str]:
    return list(inv.sdxl_checkpoints()) if inv is not None else []


def t2_jobs(inv):
    js = []
    for n in t2_files(inv):
        short = Path(n.replace("\\", "/")).stem[:40]
        for pk in T2_PROMPTS:
            js.append(("T2", f"{short}-{pk}", n, pk))
        if "realistic_vision" in n.lower() and "unet_only" not in n.lower():   # the model file has its VAE apart anyway
            js.append(("T2", f"{short}-foto-vae", n, "foto+vae"))
            js.append(("T2", f"{short}-portrait-vae", n, "portrait+vae"))
    return js


# ---------- T2A: the anime files again, with prompts that suit them (user 4.12.: "anime modelle kurz nochmal testen") ----------
T2A_PROMPTS = {
    "regen": "1girl, solo, long hair, school uniform, holding red umbrella, rain, night, city street, neon lights, "
             "reflections, looking at viewer, masterpiece, best quality",
    "samurai": "1boy, samurai, katana, traditional clothes, cherry blossoms, petals in wind, dynamic pose, mountains, sunset, "
               "masterpiece, best quality",
    "schloss": "no humans, scenery, fantasy castle, floating islands, waterfall, clouds, blue sky, detailed background, "
               "masterpiece, best quality",
    "chibi": "1girl, chibi, cat ears, smile, holding cake, birthday party, balloons, pastel colors, masterpiece, best quality",
}
ANIME_WORDS = ("illustrious", "noob", "anima")


def t2a_jobs(inv):
    js = []
    for n in t2_files(inv):
        if not any(w in n.lower() for w in ANIME_WORDS):
            continue
        short = Path(n.replace("\\", "/")).stem[:40]
        js += [("T2A", f"{short}-{pk}", n, pk) for pk in T2A_PROMPTS]
    return js


# ---------- T3: text to image ----------
T3_PROMPTS = {
    1: "a red fox in snow",
    2: "old lighthouse at dusk",
    3: "busy street market in Marrakech",
    4: "portrait of an astronaut cat",
    5: "A woman in a sunlit wheat field at sunset, strong backlight through her hair, she holds a straw hat with both "
       "hands, warm film photo",
    6: "A round wall clock showing ten past three above a wooden desk, a paper calendar on the desk open at March 14, "
       "soft window light",
    7: 'A small ramen shop in Tokyo at night, a red paper lantern and a wooden sign with the word "ラーメン" in white '
       "letters, rain on the street, neon reflections",
    8: "Five green apples and three yellow lemons in a white ceramic bowl on a kitchen table, seen from above",
}
T3_MODELS = (("flux3", None), ("flux2", None), ("qwen", None), ("fibo", None), ("krea2", None), ("moss", None),
             ("minimax", None), ("ming", None), ("zimage", False), ("zimage", True), ("ideogram", None))


def t3_jobs():
    return [("T3", f"{mk}{'' if w is None else ('-llm' if w else '-ohne')}-p{n}", mk, (n, w))
            for mk, w in T3_MODELS for n in T3_PROMPTS]


def all_jobs(blocks, inv):
    js = []
    for b in blocks:
        js += {"T1": t1_jobs, "T2": lambda: t2_jobs(inv), "T2A": lambda: t2a_jobs(inv), "T3": t3_jobs}[b]()
    return js


# ---------- the window's request ----------

def window_request(app, mk: str, mode: str, prompt: str, checkpoint: str = ""):
    """The Request the window sends with the model's factory settings (and, for a custom model file, its preset)."""
    if checkpoint:
        sdxl.set_chosen(checkpoint)
    app.v_model.set(mk)
    app.v_mode.set(mode)
    app._factory = True
    try:
        app._on_model()
        app._on_mode()
    finally:
        app._factory = False
    if app.v_model.get() != mk or app.v_mode.get() != mode:     # a locked model: the window would show another one
        raise RuntimeError(f"the window did not take {mk} / {mode} (now {app.v_model.get()} / {app.v_mode.get()}); "
                           f"files missing or ComfyUI not restarted since a download?")
    if checkpoint and sdxl.chosen(app.inv.sdxl_checkpoints()) != checkpoint:
        raise RuntimeError(f"the custom model list does not offer {checkpoint}")
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", prompt)
    req = copy.deepcopy(app._request())
    req.params = replace(req.params, seed=SEED)
    return req


def load(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def scribble_photo() -> Image.Image:
    name, shape, fx, fy, fw, style = SCRIBBLE
    return ls.draw_scribble(load(SCRIBBLE_PHOTOS / name), shape, fx, fy, fw, style, seed=100)


def t1_case(app, mk: str, fid: str):
    """(request, picture, selection) for one T1 case."""
    mode, src, prompt, shape, box, ex = T1_CASES[fid]
    m = models.BY_KEY[mk]
    if src == "sketch":
        pic = load(SKETCH)
    elif src == "scribble":
        pic = scribble_photo()
    else:
        pic = load(IN / src) if (IN / src).exists() else load(next(PHOTOS.glob(src[:2] + "_*.png")))
    if fid == "upscale":
        pic.thumbnail((1000, 1000))             # 2x of a 2 MP photo would be 8 MP
    if prompt is None:                          # Refine / Upscale: the text the field starts with
        prompt = m.modes[mode].prompt_hint or ""
    if fid == "refscribble":
        prompt = models.ref_scribble_text(m.tag_style).replace(models.REF_MARK, "a " + ex["obj"])
    spec = m.modes[mode]
    req = window_request(app, mk, mode, prompt if not (mode == "remove" and not spec.remove_text) else "")
    if mode == "remove":
        req.remove_target = prompt if spec.remove_text else ""
    if ex.get("refs"):
        req.refs = [load(IN / r) for r in ex["refs"]]
    if ex.get("ref"):
        req.refs = [load(SCRIBBLE_REFS / ex["ref"])]
    if ex.get("bbox"):
        req.bbox = True
    req.variants = 1
    sel = lff.selection(pic.size, shape, box) if shape else None
    return req, pic, sel


def t2_case(app, name: str, pk: str):
    key = pk.split("+")[0]
    pic = Image.new("RGB", SQUARE, "white")
    req = window_request(app, "sdxl", "txt2img", {**T2_PROMPTS, **T2A_PROMPTS}[key], checkpoint=name)
    # PxC takes SD 1.5's VAE from the checkpoint always (custom_model.needed_parts); the test wires the separate one in
    req.label = "extra-vae" if pk.endswith("+vae") else ""
    req.variants = 1
    return req, pic, None


def t3_case(app, mk: str, arg):
    n, writer = arg
    pic = Image.new("RGB", SQUARE, "white")
    req = window_request(app, mk, "txt2img", T3_PROMPTS[n])
    if writer is not None:
        req.enhance = bool(writer)
    req.variants = 1
    return req, pic, None


def build(app, job):
    block, _jid, who, what = job
    if block == "T1":
        return t1_case(app, who, what)
    if block in ("T2", "T2A"):
        return t2_case(app, who, what)
    return t3_case(app, who, what)


def describe(job, req) -> dict:
    block, jid, who, what = job
    if block == "T1":
        m = models.BY_KEY[who]
        return {"block": block, "model": m.label, "model_key": who, "function": T1_LABEL[what],
                "prompt": req.remove_target or req.params.prompt}
    if block in ("T2", "T2A"):
        c = req.custom or {}
        return {"block": block, "model": "Custom model", "file": who, "family": c.get("family", ""),
                "preset": sdxl.suggest(who, None) if who else "", "parts": c.get("parts", {}),
                "prompt": req.params.prompt, "extra_vae": what.endswith("+vae"),
                "sampler": {k: getattr(req.params, k) for k in ("steps", "cfg", "sampler", "scheduler")},
                "clip_skip": req.clip_skip, "prediction": req.prediction}
    n, writer = what
    m = models.BY_KEY[who]
    return {"block": block, "model": m.label, "model_key": who, "prompt_no": n, "prompt": req.params.prompt,
            "writer": bool(req.enhance)}


def run_one(comfy, req, pic: Image.Image, sel):
    """One run as the plugin makes it; returns (result picture, the last line of runs.jsonl)."""
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="teststrecke-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    queue = comfy.queue
    if req.label == "extra-vae":

        def with_vae(graph, *k, **kw):           # a VAELoader with the separate file feeds every "vae" input of the checkpoint
            ck = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == "CheckpointLoaderSimple"]
            graph["tv_vae"] = {"class_type": "VAELoader", "inputs": {"vae_name": EXTRA_VAE}}
            for n in graph.values():
                if isinstance(n, dict) and isinstance(n.get("inputs", {}).get("vae"), list) and n["inputs"]["vae"][0] in ck:
                    n["inputs"]["vae"] = ["tv_vae", 0]
            return queue(graph, *k, **kw)

        comfy.queue = with_vae
        req.label = ""
    try:
        Bridge(pc, comfy, tmp).run(req)
        res = getattr(pc.doc, "raw", None) or pc.composite(pc.doc)
        rf = Path(tmp) / "runs.jsonl"
        lines = [json.loads(x) for x in rf.read_text(encoding="utf-8").splitlines() if x.strip()] if rf.exists() else []
        return res.convert("RGB"), (lines[-1] if lines else {})
    finally:
        comfy.queue = queue
        shutil.rmtree(tmp, ignore_errors=True)


def free_memory(comfy) -> None:
    try:
        comfy._json("/free", {"unload_models": True, "free_memory": True})
    except Exception as e:                       # noqa: BLE001
        print(f"   (free memory failed: {type(e).__name__}: {e})", flush=True)


def make_inventory(comfy):
    root = comfydir.find_root(URL)
    mdir = comfydir.models_dir_of(root) if root is not None else None
    return inventory.fetch(comfy, cfgmod.model_map(), models_dir=mdir)


def comfy_up() -> bool:
    try:
        socket.create_connection(("127.0.0.1", 8188), timeout=2).close()
        return True
    except OSError:
        return False


# ---------- commands ----------

def cmd_list(a):
    inv = make_inventory(ComfyUI(URL)) if comfy_up() else None
    if "T2" in a.blocks:
        print("Custom model files that run:", t2_files(inv) or "(ComfyUI not running: none known)")
    js = all_jobs(a.blocks, inv)
    for b in a.blocks:
        print(f"{b}: {sum(1 for j in js if j[0] == b)} pictures")
    for j in js:
        print(" ", j[0], j[1])
    print(f"{len(js)} pictures")


def cmd_run(a):
    if not comfy_up():
        sys.exit(f"ComfyUI is not running ({URL}); the run (also --dry) reads its model lists.")
    real = ComfyUI(URL)
    inv = make_inventory(real)
    app = base.make_app(URL)
    app.inv = inv
    js = all_jobs(a.blocks, inv)
    out = (Path(a.into) if a.into else OUT / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S"))).resolve()
    for sub in ("eingabe", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    failed, t_start, last_model = 0, time.time(), None
    for i, job in enumerate(js, 1):
        jid = job[1]
        if jid in recs and "error" not in recs[jid]:
            continue
        try:
            req, pic, sel = build(app, job)
        except Exception as e:                   # noqa: BLE001  a case that cannot even be built is a finding too
            failed += 1
            recs[jid] = {"block": job[0], "error": f"build: {type(e).__name__}: {e}"}
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {jid}: BUILD FAILED {recs[jid]['error']}", flush=True)
            continue
        rec = describe(job, req)
        pic.save(out / "eingabe" / f"{jid}.png")
        if sel is not None:
            sel.save(out / "eingabe" / f"{jid}-auswahl.png")
        comfy = T.FakeComfy() if a.dry else real
        model_now = job[2]
        if not a.dry and last_model is not None and model_now != last_model:
            free_memory(real)
        last_model = model_now
        t0 = time.time()
        try:
            res, run = run_one(comfy, req, pic, sel)
        except Exception as e:                   # noqa: BLE001  one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            recs[jid] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(js)} {jid}: FAILED {rec['error']}", flush=True)
            continue
        rec.update(seconds=round(time.time() - t0, 1), got=list(res.size), size=run.get("size"),
                   graphs=len(comfy.graphs) if a.dry else None)
        if a.dry:
            g = comfy.graphs[0] if comfy.graphs else {}
            loaders = sorted({str(v) for n in g.values() if isinstance(n, dict) for k, v in n.get("inputs", {}).items()
                              if k in ("unet_name", "ckpt_name", "vae_name", "lora_name", "clip_name", "clip_name1")})
            print(f"{i}/{len(js)} {jid}: {len(comfy.graphs)} graph(s), {len(comfy.uploads)} upload(s), files {loaders}",
                  flush=True)
            recs[jid] = rec
            continue
        res.save(out / "bilder" / f"{jid}.png")
        recs[jid] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        left = (time.time() - t_start) / max(1, i) * (len(js) - i) / 60
        print(f"{i}/{len(js)} {jid}: {res.size[0]}x{res.size[1]}, {rec['seconds']} s (noch etwa {left:.0f} min)", flush=True)
    app.root.destroy()
    if a.dry:
        bad = [k for k, r in recs.items() if "error" in r]
        print(f"\nDRY: {len(js)} cases, {len(bad)} failed: {bad}")
        shutil.rmtree(out, ignore_errors=True)
        return len(bad)
    view = write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"View: {view.as_uri()}", flush=True)
    return failed


CSS = """
:root{color-scheme:dark light;--bg:#1e1e1e;--fg:#e8e8e8;--mut:#a0a0a0;--card:#2a2a2a;--line:#444}
@media (prefers-color-scheme:light){:root{--bg:#f4f4f4;--fg:#1a1a1a;--mut:#666;--card:#fff;--line:#ccc}}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif;padding:12px 16px}
.row{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px}
.cell{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px}
.cell img{width:100%;height:auto;border-radius:4px}.meta{font-size:12px;color:var(--mut)}.err{color:#f77}
"""


def write_view(out: Path) -> Path:
    """uebersicht.html: every picture with its case (no rating; that is `rate`)."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    parts = []
    for b in ("T2", "T2A", "T1", "T3"):
        cells = []
        for jid, r in recs.items():
            if r.get("block") != b:
                continue
            head = html.escape(f"{jid} · {r.get('model', '')} {r.get('function', '')} {r.get('family', '')}")
            if "error" in r:
                cells.append(f"<div class=cell><b>{head}</b><div class=err>{html.escape(r['error'])}</div></div>")
            else:
                cells.append(f"<div class=cell><a href='bilder/{jid}.png'><img src='bilder/{jid}.png' loading=lazy></a>"
                             f"<div class=meta><b>{head}</b><br>{html.escape(str(r.get('prompt', ''))[:160])}<br>"
                             f"{r.get('seconds')} s</div></div>")
        if cells:
            parts.append(f"<h2>{b}</h2><div class=row>{''.join(cells)}</div>")
    page = ("<!doctype html><html lang=de><head><meta charset=utf-8><title>Teststrecke</title>"
            f"<style>{CSS}</style></head><body><h1>Teststrecke 4.12.</h1>{''.join(parts)}</body></html>")
    p = out / "uebersicht.html"
    p.write_text(page, encoding="utf-8")
    return p


# ---------- rating page (served, every mark saved at once into bewertung.json) ----------
FAULTS_OPEN = (("1", "Auftrag nicht erfüllt"), ("2", "Rest verändert (Person, Gesicht, Motiv)"), ("3", "Kante / Naht sichtbar"),
               ("4", "Bildfehler (Hände, Text, Verzerrung)"), ("5", "unscharf / matschig"), ("6", "Farbe / Helligkeit falsch"))
FAULTS_T3 = (("1", "Prompt verfehlt"), ("2", "Schrift falsch"), ("3", "Anatomie / Hände"), ("4", "Menge / Uhr / Datum falsch"),
             ("5", "unscharf / matschig"), ("6", "Bildfehler"))
RATE_JS = r"""
const D=window.DATA;let R={};const $=s=>document.querySelector(s);
async function load(){try{R=await (await fetch('ratings')).json()}catch(e){R={}}draw()}
function save(id){fetch('rate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,v:R[id]})});count()}
function count(){for(const b of ['T2','T2A','T1','T3']){const ids=D.groups[b]||[];const done=ids.filter(g=>R[g.id]&&(R[g.id].wahl||R[g.id].best)).length;
 const t=document.querySelector(`[data-tab=${b}] .n`);if(t)t.textContent=` ${done}/${ids.length}`}}
function tab(b){document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x.dataset.tab===b));
 document.querySelectorAll('section').forEach(x=>x.hidden=x.id!==b);try{localStorage.setItem('ts-tab',b)}catch(e){}}
function faults(list,id,key){const r=R[id]||(R[id]={});const f=(key?((r.fehler||(r.fehler={}))[key]||(r.fehler[key]=[])):(r.fehler||(r.fehler=[])));
 return list.map(([c,t])=>`<label><input type=checkbox data-id="${id}" data-key="${key||''}" data-c="${c}" ${f.includes(c)?'checked':''}> ${c} ${t}</label>`).join('')}
function openCard(g){const r=R[g.id]||{};const w=v=>`<button class="w ${r.wahl===v?'sel':''}" data-id="${g.id}" data-w="${v}">${v}</button>`;
 return `<div class=card><div class=pics>${g.input?`<a href="${g.input}" target=_blank><img src="${g.input}"></a>`:''}<a href="${g.pic}" target=_blank><img src="${g.pic}"></a></div>
 <div class=meta><b>${g.title}</b><br>${g.sub}</div><div class=btns>${w('gut')}${w('gut mit Fehler')}${w('schlecht')}</div>
 <div class=f>${faults(D.faults_open,g.id)}</div><input class=note data-id="${g.id}" placeholder="Notiz" value="${(r.notiz||'').replace(/"/g,'&quot;')}"></div>`}
function gridCard(g){const r=R[g.id]||{};const cells=g.pics.map((p,i)=>{const L=String.fromCharCode(65+i);
 const tag=r.best===p.id?'best':(r.second===p.id?'second':'');
 return `<div class="cell ${tag}"><a href="${p.src}" target=_blank><img src="${p.src}"></a><div class=meta><b>${L}</b>${D.reveal?' · '+p.label:''}
 <button class=b data-id="${g.id}" data-p="${p.id}" data-k=best>bestes</button><button class=b data-id="${g.id}" data-p="${p.id}" data-k=second>zweites</button></div>
 <div class=f>${faults(D.faults_t3,g.id,p.id)}</div></div>`}).join('');
 return `<div class=gcard><div class=meta><b>${g.title}</b></div><div class=grid>${cells}</div><input class=note data-id="${g.id}" placeholder="Notiz zu diesem Prompt" value="${(r.notiz||'').replace(/"/g,'&quot;')}"></div>`}
function draw(){for(const b of ['T2','T2A','T1','T3']){const s=$('#'+b);if(!s)continue;const gs=D.groups[b]||[];
 s.innerHTML=gs.length?gs.map(g=>b==='T3'?gridCard(g):openCard(g)).join(''):'<p>noch keine Bilder</p>'}count()}
document.addEventListener('click',e=>{const t=e.target;if(t.classList.contains('tab')||t.parentNode.classList?.contains('tab')){tab((t.dataset.tab?t:t.parentNode).dataset.tab);return}
 if(t.classList.contains('w')){const r=R[t.dataset.id]||(R[t.dataset.id]={});r.wahl=r.wahl===t.dataset.w?'':t.dataset.w;save(t.dataset.id);draw()}
 if(t.classList.contains('b')){const r=R[t.dataset.id]||(R[t.dataset.id]={});const k=t.dataset.k;r[k]=r[k]===t.dataset.p?'':t.dataset.p;
  if(k==='best'&&r.second===r.best)r.second='';if(k==='second'&&r.best===r.second)r.best='';save(t.dataset.id);draw()}});
document.addEventListener('change',e=>{const t=e.target;if(t.type==='checkbox'){const r=R[t.dataset.id]||(R[t.dataset.id]={});
 let f;if(t.dataset.key){r.fehler=r.fehler&&!Array.isArray(r.fehler)?r.fehler:{};f=r.fehler[t.dataset.key]||(r.fehler[t.dataset.key]=[])}else{f=Array.isArray(r.fehler)?r.fehler:(r.fehler=[])}
 const i=f.indexOf(t.dataset.c);if(t.checked&&i<0)f.push(t.dataset.c);if(!t.checked&&i>=0)f.splice(i,1);save(t.dataset.id)}
 if(t.classList.contains('note')){(R[t.dataset.id]||(R[t.dataset.id]={})).notiz=t.value;save(t.dataset.id)}});
const full=['T2','T2A','T1','T3'].filter(b=>(D.groups[b]||[]).length);
document.querySelectorAll('.tab').forEach(x=>x.hidden=!full.includes(x.dataset.tab));
let start=full[0]||'T2';try{const s=localStorage.getItem('ts-tab');if(full.includes(s))start=s}catch(e){}tab(start);load();
"""
RATE_CSS = CSS + """
.tabs{position:sticky;top:0;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line);z-index:3}
.tab{font:inherit;padding:6px 14px;margin-right:6px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
.tab.on{background:#378ef0;color:#fff;border-color:#378ef0}
.card,.gcard{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px;margin:10px 0}
.pics{display:flex;gap:8px}.pics a{flex:1;min-width:0}.pics img{width:100%;height:auto;border-radius:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:8px}
.cell{border:2px solid transparent;border-radius:6px;padding:4px}.cell img{width:100%;height:auto;border-radius:4px}
.cell.best{border-color:#3c3}.cell.second{border-color:#378ef0}
button.w,button.b{font:inherit;margin:4px 4px 0 0;padding:4px 10px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--fg);cursor:pointer}
button.w.sel{background:#378ef0;color:#fff}.f label{display:inline-block;margin:4px 10px 0 0;font-size:12px}
.note{width:100%;box-sizing:border-box;margin-top:6px;font:inherit;padding:4px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:4px}
"""


def rate_data(out: Path, reveal: bool) -> dict:
    import random
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    ok = {k: r for k, r in recs.items() if "error" not in r and (out / "bilder" / f"{k}.png").exists()}
    groups = {"T2": [], "T2A": [], "T1": [], "T3": []}
    for jid, r in ok.items():
        if r["block"] in ("T2", "T2A"):
            vae = " + getrennte VAE (vom Skript eingehängt)" if r.get("extra_vae") else ""
            s = r.get("sampler", {})
            groups[r["block"]].append({"id": jid, "pic": f"bilder/{jid}.png", "title": f"{r['file']}{vae}",
                                 "sub": html.escape(f"{r.get('family', '')} · {s.get('sampler')}/{s.get('scheduler')} {s.get('steps')} "
                                                    f"Schritte, CFG {s.get('cfg')} · {r['prompt']} · {r.get('seconds')} s")})
        elif r["block"] == "T1":
            groups["T1"].append({"id": jid, "pic": f"bilder/{jid}.png", "input": f"eingabe/{jid}.png",
                                 "title": f"{r['model']} · {r['function']}",
                                 "sub": html.escape(f"{str(r.get('prompt', ''))[:200]} · {r.get('seconds')} s")})
    for n, text in T3_PROMPTS.items():
        pics = [{"id": jid, "src": f"bilder/{jid}.png",
                 "label": f"{r['model']}{' mit Schreiber' if r.get('writer') else ''} ({r.get('seconds')} s)"}
                for jid, r in ok.items() if r["block"] == "T3" and r.get("prompt_no") == n]
        random.Random(1000 + n).shuffle(pics)
        if pics:
            groups["T3"].append({"id": f"T3-p{n}", "title": f"Prompt {n}: {html.escape(text)}", "pics": pics})
    return {"groups": groups, "faults_open": FAULTS_OPEN, "faults_t3": FAULTS_T3, "reveal": reveal}


def write_rate_page(out: Path, reveal: bool) -> Path:
    data = json.dumps(rate_data(out, reveal), ensure_ascii=False).replace("</", "<\\/")
    tabs = "".join(f"<button class=tab data-tab={b}>{b} {lab}<span class=n></span></button>"
                   for b, lab in (("T2", "Custom model"), ("T2A", "Anime-Dateien"), ("T1", "Funktionen"), ("T3", "Text to image (blind)")))
    page = ("<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Teststrecke bewerten</title><style>{RATE_CSS}</style></head><body>"
            "<h1>Teststrecke 4.12. bewerten</h1><p class=meta>Jede Marke wird sofort gespeichert (bewertung.json). "
            "T1/T2: gut / gut mit Fehler / schlecht und Fehlerkreuze. T3: je Prompt das beste und zweitbeste Bild, "
            "Fehlerkreuze je Bild; die Modelle sind verdeckt. Klick aufs Bild: volle Größe.</p>"
            f"<div class=tabs>{tabs}</div><section id=T2></section><section id=T2A hidden></section><section id=T1 hidden></section><section id=T3 hidden></section>"
            f"<script>window.DATA={data};</script><script>{RATE_JS}</script></body></html>")
    p = out / "bewertung.html"
    p.write_text(page, encoding="utf-8")
    return p


def cmd_rate(a):
    import functools
    import http.server
    import webbrowser
    out = latest(a.folder).resolve()
    page = write_rate_page(out, a.reveal)
    rfile = out / "bewertung.json"

    class Handler(http.server.SimpleHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0].lstrip("/")
            if path == "ratings":
                self._send(200, rfile.read_bytes() if rfile.exists() else b"{}")
            elif path in ("", page.name) or (path.startswith(("bilder/", "eingabe/")) and ".." not in path):
                if not path:
                    self.path = "/" + page.name
                super().do_GET()
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != "/rate":
                self.send_error(404)
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 20000:
                    raise ValueError("request too large")
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                data = json.loads(rfile.read_text(encoding="utf-8")) if rfile.exists() else {}
                data[str(body["id"])] = body["v"]
                rfile.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            except (ValueError, KeyError, AttributeError) as e:
                self._send(400, str(e).encode("utf-8"), "text/plain; charset=utf-8")
                return
            self._send(200, b'{"ok": true}')

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=str(out)))
    url = f"http://127.0.0.1:{a.port}/{page.name}"
    print(f"Rating page: {url}  (saved into {rfile})", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def latest(folder):
    if folder:
        return Path(folder)
    runs = sorted(p for p in OUT.iterdir() if (p / "records.json").exists() and not p.name.startswith("dry-"))
    if not runs:
        sys.exit(f"No run in {OUT}")
    return runs[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "run"):
        s = sub.add_parser(name)
        s.add_argument("--blocks", nargs="*", default=["T2", "T1", "T3"], choices=["T1", "T2", "T2A", "T3"])
        if name == "run":
            s.add_argument("--dry", action="store_true")
            s.add_argument("--into")
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    r = sub.add_parser("rate")
    r.add_argument("folder", nargs="?")
    r.add_argument("--port", type=int, default=8771)
    r.add_argument("--reveal", action="store_true", help="T3: show the model names (after rating)")
    r.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        cmd_list(a)
        return 0
    if a.cmd == "rate":
        cmd_rate(a)
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    print(write_view(latest(a.folder)).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
