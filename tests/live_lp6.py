r"""Manual check (not part of run_all.py): LP6, Fill Selection with an empty field on neutral places
(docs/plan/fill-inpaint-lanpaint.md, section 13; user 6.12.: "wir testen neutrale stellen mit fill selection leer, und
sehen ob es repainted. das sollte mit und ohne lanpaint auch getestet werden … öffne bilder und ich markiere. teste in
mehreren MP schritten (2,4,8, max)").

The eight hi-res photos open in PhotoCraft at their own size, he marks one neutral place in each (wall, sky, snow,
grass, floor …), grab reads the selections. Then the run, with "Original size" on and the given megapixel limits (the
window stops at 4 MP; 8 and max only here; Flux 3 has no Original size in the window at all).

Variants (his choice 6.12.): model x text.
  models  q   Qwen Fill (red outline)          ql  Qwen Fill with LanPaint (no outline, 2 thinking steps)
          f3  Flux 3 Fill (box <obj_1>)        fb  Fibo Fill (red outline)
  texts   P1  the fixed instruction: the same material and texture as the surroundings, no new objects
          WR  the writer sees only the ring around the selection (the selection grey) and describes the surface
          WG  the writer sees the crop with the red outline and must not name an object
  Stage 1: all 12 at 2 MP (96 pictures). Then, with the best per model (--variants q-P1,f3-WR …): the counter-checks
  --context 0.2 and --noscale (his wish 6.12.), and stage 2 at --mps 4,8,max where the crop is larger than the step.

    python tests\live_lp6.py open --images "D:\testpics\testpics8 hires"
    python tests\live_lp6.py grab
    python tests\live_lp6.py run --images "D:\testpics\testpics8 hires" --dry      graphs against a fake ComfyUI
    python tests\live_lp6.py run --images "D:\testpics\testpics8 hires"            stage 1 on the GPU (remind first)
    python tests\live_minimax_fill_multi.py rate <folder>                              blind rating (crops)
    python tests\live_minimax_fill_multi.py webrate <folder>                           the same in the browser, Space = input/result

Selections: data\lp6\masken\B01.png … (the photo's own size, white = selected). Output: data\lp6\<time>\ (eingabe\,
bilder\ = the place with a margin, cut from the photo; key.json; texte.json = what the writer wrote).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import shutil
import tempfile
import time
from dataclasses import replace
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
from PIL import Image, ImageChops, ImageDraw, ImageFilter  # noqa: E402
import live_minimax_fill_multi as mm  # noqa: E402  (window_request, page, make_app)
import live_fill_flux as lff  # noqa: E402  (lanpaint_workflow)
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator and FakeComfy)
from pccomfy import bridge  # noqa: E402
from pccomfy import config as cfgmod  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402

Image.MAX_IMAGE_PIXELS = None          # the photos go up to 45 MP
SEED = 11                  # run --seed sets another (6.12.: q-E0 with a second seed)
MODELS = ("q", "ql", "f3", "fb")
TEXTS = ("P1", "WR", "WG")
MODEL = {"q": "qwen", "ql": "qwen", "f3": "flux3", "fb": "fibo", "f3l": "flux3", "fbl": "fibo"}
MNAME = {"q": "Qwen", "ql": "Qwen LanPaint", "f3": "Flux 3", "fb": "Fibo", "f3l": "Flux 3 LanPaint", "fbl": "Fibo LanPaint"}
# LanPaint (his wish 6.12.: "flux 3 und fibo auch mit lanpaint testen"): no outline, no box, LanPaint sees the mask
LANPAINT = {"ql": "qwen-image-21-edit.json", "f3l": "flux3-klein-edit.json", "fbl": "fibo2-edit.json"}
TNAME = {"P1": "feste Anweisung", "WR": "Schreiber Ring", "WG": "Schreiber ganz",
         "E0": "erst geleert (flache Farbe), dann P1", "EB": "erst geleert (weichgezeichnet), dann P1",
         "RM": "Remove, Namensfeld leer",
         "EP": "erst geleert (flache Farbe), dann P1 + Unschärfe und Korn der Umgebung halten",
         # LP8 (6.12., the ways of Krita AI and comfyui-inpaint-nodes, only the way, no code)
         "GR": "grün gefüllt, Krita-Satz", "LM": "erst LaMa-Vorfüllung, dann P1", "MT": "erst MAT-Vorfüllung, dann P1",
         "IP": "ohne Prompt, IP-Adapter 1,0 (0–1)", "IK": "ohne Prompt, IP-Adapter 0,5 (0,2–0,8)", "N0": "ohne Prompt, ohne IP-Adapter"}
STATE = {"E0": "empty, a flat colour", "EP": "empty, a flat colour", "EB": "blurred",     # LP7: what the sentence says about the emptied place
         "GR": "green", "LM": "roughly filled from its surroundings", "MT": "roughly filled from its surroundings"}
PRESERVE = "Preserve the blur, sharpness and grain of the surroundings."
# LP13 (6.12., his "ja, bauen" after the InvokeAI research): the model NOT as an editor but as text to image with a latent
# noise mask and Differential Diffusion (InvokeAI's way for every model; ComfyUI core nodes), the place filled flat first
# (E0), a soft ramp of about 16 px outside the mask, the result laid over the original with a soft edge.
# model: its text-to-image workflow (the speed LoRA and steps as there), processing size in MP, size multiple.
# 6.12. his "prüfe den invoke weg für die anderen edit modelle gleich mit … und auch für krea und moss … sowie minimax"
DD = {"f3d": ("flux3-klein-t2i.json", 1.0, 16), "qd": ("qwen-image-21-t2i.json", 1.0, 16),
      "f2d": ("flux2-klein-t2i.json", 1.0, 16), "fbd": ("fibo2-t2i.json", 1.0, 16),
      "krd": ("krea2-turbo-t2i.json", 1.0, 16), "mod": ("moss-image-t2i.json", 1.0, 16),
      "mmd": ("minimax-h3-image-t2i.json", 1.0, 16)}
DD_DENOISE = {"D1": 1.0, "D8": 0.8, "I0": 0.75, "IN": 0.75, "IE": 0.75,
              "I8": 0.85, "I9": 0.95, "IS": 0.75}
# LP15 (6.12., his "invoke ist berühmt für gutes inpainting, also müssen wir das irgendwie hinkriegen"): InvokeAI's canvas
# inpaint as its code builds it (frontend webv2 compileCanvasGraph.graftInpaint, create_gradient_mask, img_noise): under
# the mask stays the ORIGINAL (no infill; that is only for outpaint), strength 0.75 (its default), coherence edge 16 px,
# mask blur 16 px for the paste-back. I0 exactly so; IN with the mask's "Noise" row (25 %: colour noise blended in);
# IE the place first painted flat (E0, as a user paints over the flaw) plus the 25 % noise.
DD_PREFILL = {"D1": "E0", "D8": "E0", "I0": "", "IN": "", "IE": "E0", "I8": "", "I9": "", "IS": ""}
DD_STEPS = {"IS": 30}      # LP15, 7.12.: I0 with more steps (Flux 3: 15 in its workflow); a KSampler workflow only
DD_NOISE = {"IN": 0.25, "IE": 0.25}
DD_PROMPT = ("A photograph. The same material and texture as the surroundings continues seamlessly across the whole "
             "picture; no objects.")
# LP17 (7.12., his "ich möchte nochmal den weg für promptless inpaint über ComfyUI-Inpaint-CropAndStitch testen"): as I0, but
# the two nodes of that pack cut out and put back, with their own start values (context 1.2, blend 32 px, padding 32) and
# the 1024 x 1024 its README names. CS with the sentence of I0 (only the cut and the edge differ), CE with no text at all.
DD_DENOISE.update(CS=0.75, CE=0.75)
DD_PREFILL.update(CS="", CE="")
CS_TEXT = {"CS": DD_PROMPT, "CE": ""}
for _m, _k, _n in (("f3d", "flux3", "Flux 3"), ("qd", "qwen", "Qwen"), ("f2d", "flux2", "Flux 2"), ("fbd", "fibo", "Fibo"),
                   ("krd", "krea2", "Krea 2"), ("mod", "moss", "MOSS"), ("mmd", "minimax", "MiniMax H3")):
    MODEL[_m], MNAME[_m] = _k, _n + " als Text-zu-Bild + Differential Diffusion"
TNAME.update({"D1": "flach gefüllt, Stärke 1,0", "D8": "flach gefüllt, Stärke 0,8",
              "I0": "Invoke: Original unter der Maske, Stärke 0,75", "IN": "Invoke: Original + 25 % Rauschen, Stärke 0,75",
              "IE": "Invoke: flach gefüllt + 25 % Rauschen, Stärke 0,75",
              "I8": "Invoke: Original unter der Maske, Stärke 0,85", "I9": "Invoke: Original unter der Maske, Stärke 0,95",
              "IS": "Invoke: Original unter der Maske, Stärke 0,75, 30 Schritte",
              "CS": "Crop-and-Stitch, unser Satz, Stärke 0,75", "CE": "Crop-and-Stitch, ganz ohne Text, Stärke 0,75"})
GREEN = (0, 255, 0)
GREEN_SENTENCE = "Fill the green spaces according to the image."    # Krita's instruction for edit models (6.12.)
PREFILL = {"LM": "big-lama.pt", "MT": "MAT_Places512_G_fp16.safetensors"}     # D:\AI_Models\inpaint (6.12.)
MNAME["sx"] = "SDXL Juggernaut + Fooocus Inpaint"
MODEL["f2"], MNAME["f2"] = "flux2", "Flux 2"      # 6.12.: Flux 2 had never run for neutral Fill (E0, and GR as Krita)
MODEL["sx"] = "sdxl"
SDXL_CKPT = "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"   # not Lightning: Fooocus needs a normal checkpoint
FOOOCUS = ("fooocus_inpaint_head.pth", "inpaint_v26.fooocus.patch")
IPADAPTER = {"IP": (1.0, 0.0, 1.0), "IK": (0.5, 0.2, 0.8)}         # weight, start, end: inpaint-nodes example, Krita
SDXL_MP = 1.0
# what each LP8 part needs in ComfyUI (live_lp6.py check): nodes, and files in a model folder
NEEDS = {"LM": (["INPAINT_LoadInpaintModel", "INPAINT_InpaintWithModel"], {"INPAINT_LoadInpaintModel": ["big-lama.pt"]}),
         "MT": (["INPAINT_LoadInpaintModel", "INPAINT_InpaintWithModel"],
                {"INPAINT_LoadInpaintModel": ["MAT_Places512_G_fp16.safetensors"]}),
         "sx": (["INPAINT_LoadFooocusInpaint", "INPAINT_ApplyFooocusInpaint", "INPAINT_VAEEncodeInpaintConditioning",
                 "INPAINT_MaskedFill", "IPAdapterUnifiedLoader", "IPAdapter"],
                {"INPAINT_LoadFooocusInpaint": list(FOOOCUS), "CheckpointLoaderSimple": [SDXL_CKPT]})}
LANPAINT_STEPS = 2
# LP11 (6.12., his word "die neuen werte unbedingt testen"): LanPaint with its own recommended values instead of our
# Fill start values (README: 20-50 sampling steps, "very important"; 5 thinking steps; the official Qwen 2.1 Edit example
# 20 steps, cfg 4, no speed LoRA). Flux 3 and Fibo keep cfg 1 (distilled, no CFG); Fibo Turbo gets 8 steps instead of its 4.
# model: (sampling steps, cfg, LanPaint_NumSteps)
LP_STRONG = {"qL": (20, 4.0, 5), "f3L": (20, 1.0, 5), "fbL": (8, 1.0, 5)}
for _m, _base in (("qL", "ql"), ("f3L", "f3l"), ("fbL", "fbl")):
    MODEL[_m], LANPAINT[_m] = MODEL[_base], LANPAINT[_base]
    MNAME[_m] = MNAME[_base] + " ({} Schritte, CFG {:g}, {} Denkschritte)".format(*LP_STRONG[_m])
CONTEXT = 0.4                          # the margin around the selection the writer sees (as Fill's context)
P1_CORE = "the same material and texture as its surroundings"
WR_QUESTION = ("The grey area is a hole in this photo. Describe only the surface around it that should continue into the "
               "hole: material, texture, colour and light, in at most 15 English words. Name no object, person or animal. "
               "Only the words, no sentence.")
WG_QUESTION = ("Describe only the surface inside the red outline as it should look with nothing on it, continuing its "
               "surroundings: material, texture, colour and light, in at most 15 English words. Do not name the main "
               "subject of the photo or any object, person or animal. Only the words, no sentence.")

PREFIX = "lp6-"
BASE = cfgmod.CONFIG_DIR / "lp6"
MASKS = BASE / "masken"
# (file name start in the hi-res folder, what he marks: the label of the PhotoCraft document)
CASES = (
    ("ajeet-mestry", "Fliesenwand"),
    ("de-an-sun", "Wand-oder-Boden"),
    ("hans-jurgen-mager-Fbdr6gXJBVY", "Sand"),
    ("hans-jurgen-mager-qQWV91TTBrE", "Schnee"),
    ("jacek-janiczak", "Beton"),
    ("kristaps-ungurs", "Gras"),
    ("michelle-mason", "Ziegel-oder-Pflaster"),
    ("taan-huyn", "Boden-oder-Vorhang"),
)


# LP7 (6.12.): real disturbances he marks (one small to medium flaw per photo: a stain, a cable, a sign …)
CASES_S = (
    ("de-an-sun", "Stoerung-Raum"),
    ("keithen-schwahn", "Stoerung-Strasse"),
    ("michelle-mason", "Stoerung-Hauswand"),
    ("jacek-janiczak", "Stoerung-Treppe"),
    ("mari-duarte", "Stoerung-Zaun"),
    ("portraits-of-modern-dairy-DCk1", "Stoerung-Stall"),
    ("harrison-lin-II0U7", "Stoerung-Garten"),
    ("taan-huyn", "Stoerung-Zimmer"),
)
GRAB_SETS = ("R", "M")    # sets `grabdocs` makes from his open PhotoCraft photos: R round selections (LP10), M spots (LP14)


def round_set(letter: str = "R") -> list[tuple[str, str]]:
    """(file name without extension, label) per case of a set `grabdocs` saved (data/lp6/masken/<letter>.json)."""
    f = MASKS / f"{letter}.json"
    return [tuple(x) for x in json.loads(f.read_text(encoding="utf-8"))] if f.exists() else []


SETS = {"B": CASES, "S": CASES_S, **{k: round_set(k) for k in GRAB_SETS}}


def photo(folder: Path, start: str) -> Path:
    hits = sorted(p for p in folder.iterdir() if p.name.startswith(start) and p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not hits:
        sys.exit(f"No photo starting with {start!r} in {folder}")
    return hits[0]


def cmd_grabdocs(a):
    """LP10 (user 6.12.: "ich habe in photocraft bilder geöffnet und markiert, nimm diese"): the selection of every open
    PhotoCraft document that has a file in --images becomes a case of the set R (R01 … in the order of the documents);
    data/lp6/masken/R.json keeps which photo each case is."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    br = Bridge(pc, None, exchange)
    MASKS.mkdir(parents=True, exist_ok=True)
    folder = Path(a.images).resolve()
    found = []
    for d in pc.session().get("documents", []):
        path = Path(str(d.get("path") or ""))
        if not path.name or path.resolve().parent != folder:
            print(f"{d.get('name')}: not a photo from {folder}, skipped", flush=True)
            continue
        pc.activate(d.get("index"))
        try:
            _src, mask = br._export(d.get("index"), f"grab-r{len(found) + 1}", need_mask=True)
        except Exception as e:      # noqa: BLE001  PhotoCraft says "no selection": report it, go on with the others
            print(f"{path.name}: no selection ({str(e)[-60:]}), skipped", flush=True)
            continue
        finally:
            br._cleanup()
        share = float((np.asarray(mask) > 127).mean())
        with Image.open(path) as im:
            size = im.size
        if share == 0 or share > 0.95 or mask.size != size:
            print(f"{path.name}: no usable selection ({100 * share:.1f} %, {mask.size} against the photo {size}), skipped",
                  flush=True)
            continue
        cid = f"{a.set}{len(found) + 1:02d}"
        mask.point(lambda v: 255 if v > 127 else 0).save(MASKS / f"{cid}.png")
        found.append((path.stem, f"{'Rund' if a.set == 'R' else 'Stelle'}-{len(found) + 1:02d}"))
        print(f"{cid}: {path.name}, {100 * share:.2f} % of the picture", flush=True)
    out = MASKS / f"{a.set}.json"
    out.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n{len(found)} cases in the set {a.set} ({out})", flush=True)


def cmd_open(a):
    """Every case as its own PhotoCraft document at the photo's own size: lp6-B01_Fliesenwand.png …"""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    exchange.mkdir(parents=True, exist_ok=True)
    have = [str(d.get("name", "")) for d in pc.session().get("documents", [])]
    for i, (start, label) in enumerate(SETS[a.set]):
        cid = f"{a.set}{i + 1:02d}"
        name = f"{PREFIX}{cid}_{label}.png"
        if any(h.startswith(f"{PREFIX}{cid}_") for h in have):
            print(f"{name}: already open", flush=True)
            continue
        src = photo(Path(a.images), start)
        with Image.open(src) as im:
            im.convert("RGB").save(exchange / name)
            size = im.size
        pc.open(name)
        print(f"{name}: {size[0]}x{size[1]} ({size[0] * size[1] / 1e6:.1f} MP), from {src.name}", flush=True)


def cmd_grab(a):
    """Reads the selection of every open lp6-B* document into data/lp6/masken."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    br = Bridge(pc, None, exchange)
    MASKS.mkdir(parents=True, exist_ok=True)
    for d in pc.session().get("documents", []):
        name = str(d.get("name", ""))
        if not name.startswith(PREFIX) or name[len(PREFIX):len(PREFIX) + 1] not in SETS:
            continue
        cid = name[len(PREFIX):].split("_")[0]
        pc.activate(d.get("index"))
        try:
            _src, mask = br._export(d.get("index"), f"grab-{cid}", need_mask=True)
        except Exception as e:      # noqa: BLE001  PhotoCraft says "no selection": report it, go on with the others
            print(f"{cid}: no selection ({str(e)[-60:]}), nothing saved", flush=True)
            continue
        finally:
            br._cleanup()
        share = float((np.asarray(mask) > 127).mean())
        if share == 0 or share > 0.95:
            print(f"{cid}: no selection drawn (or all selected), nothing saved", flush=True)
            continue
        mask.point(lambda v: 255 if v > 127 else 0).save(MASKS / f"{cid}.png")
        print(f"{cid}: saved, {100 * share:.1f} % of the picture, {mask.size[0]}x{mask.size[1]} ({name})", flush=True)
    missing = [f"{k}{i + 1:02d}" for k, cs in SETS.items() for i in range(len(cs)) if not (MASKS / f"{k}{i + 1:02d}.png").exists()]
    print("\nMissing: " + (", ".join(missing) if missing else "none"), flush=True)


def variants(arg: str) -> list[str]:
    if arg:
        return [v.strip() for v in arg.split(",") if v.strip()]
    return [f"{m}-{t}" for m in MODELS for t in TEXTS]


def mps(arg: str) -> list[float]:
    return [1e9 if x.strip() == "max" else float(x) for x in arg.split(",") if x.strip()]


def mp_name(mp: float) -> str:
    return "max" if mp >= 1e8 else f"{mp:g}"


def box(sel: Image.Image, margin: float) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = sel.getbbox()
    mx, my = round((x1 - x0) * margin), round((y1 - y0) * margin)
    return max(0, x0 - mx), max(0, y0 - my), min(sel.width, x1 + mx), min(sel.height, y1 + my)


def writer_pictures(pic: Image.Image, sel: Image.Image) -> dict[str, Image.Image]:
    """What the writer sees: WR the crop with the selection grey, WG the crop with the selection's edge in red."""
    b = box(sel, CONTEXT)
    crop, m = pic.crop(b), sel.crop(b)
    ring = crop.copy()
    ring.paste((128, 128, 128), mask=m)
    edge = m.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(max(3, (max(crop.size) // 300) | 1)))
    red = crop.copy()
    red.paste((255, 0, 0), mask=edge)
    return {"WR": ring, "WG": red}


def clean(text: str) -> str:
    t = " ".join((text or "").split()).strip().strip('"\'').rstrip(".!")
    return t[:1].lower() + t[1:] if t else ""


def core(text_kind: str, desc: dict) -> str:
    return P1_CORE if text_kind not in ("WR", "WG") else (desc[text_kind] + ", continuing its surroundings")


def sentence(model: str, core_text: str, shape: str, erased: str = "") -> str:
    """The instruction the model gets, in the form of its Fill (outline, box, or plain for LanPaint). erased (LP7): the
    place was emptied before sending (E0 flat colour, EB blurred), and the sentence says so."""
    if erased == "GR":
        return GREEN_SENTENCE
    if erased == "EP":          # LP12 (user 6.12. "über den satz preserve blur"): E0 and the texture said in words
        return sentence(model, core_text, shape, "E0") + " " + PRESERVE
    if erased:
        st = STATE[erased]
        if model == "f3":
            return (f"<obj_1> is {st}. Fill it with {core_text}, so that the background continues naturally; no new objects. "
                    "Keep everything else unchanged.")
        if model in LANPAINT:
            return f"This area is {st}. Fill it with {core_text}, so that the background continues naturally; no new objects."
        return (f"The area inside the red {shape} is {st}. Fill it with {core_text}, so that the background continues "
                f"naturally; no new objects. Do not change anything outside the red {shape}. Also remove the red {shape} itself.")
    if model == "f3":
        return f"Fill <obj_1> with {core_text}, so that the background continues naturally; no new objects. Keep everything else unchanged."
    if model in LANPAINT:
        return f"Fill this area with {core_text}, so that the background continues naturally; no new objects."
    return (f"Fill the area inside the red {shape} with {core_text}, so that the background continues naturally; no new "
            f"objects. Do not change anything outside the red {shape}. Also remove the red {shape} itself.")


def lanpaint_workflow(model: str) -> str:
    """The model's Fill graph with LanPaint, as a file beside the runs. ql: the graph of live_fill_flux. f3l, fbl: the same
    surgery on their Fill graph: a pc:mask picture (Flux 3 has none, the bridge then uploads the mask), its red channel
    as the noise mask of LanPaint_ImageEncode of the crop, which becomes the sampler's latent (through pc:latent where
    there is one, Fibo's comes straight from its text encoder), and the KSampler becomes LanPaint_KSampler."""
    if model == "ql":
        return lff.lanpaint_workflow(LANPAINT_STEPS)
    n = LP_STRONG[model][2] if model in LP_STRONG else LANPAINT_STEPS
    g = json.loads((lff.ROOT / "workflows" / LANPAINT[model]).read_text(encoding="utf-8"))
    by_title = {(n.get("_meta", {}).get("title", "").split() or [""])[0]: k for k, n in g.items()}   # "pc:image Your picture"
    img, smp = by_title["pc:image"], by_title["pc:sampler"]
    msk = by_title.get("pc:mask")
    if msk is None:
        msk = "lp_maskimg"
        g[msk] = {"class_type": "LoadImage", "inputs": {"image": "mask.png"}, "_meta": {"title": "pc:mask"}}
    vae = next(k for k, n in g.items() if n["class_type"] == "VAELoader")
    g["lp_mask"] = {"class_type": "ImageToMask", "inputs": {"image": [msk, 0], "channel": "red"}, "_meta": {"title": "LanPaint mask"}}
    g["lp_encode"] = {"class_type": "LanPaint_ImageEncode", "inputs": {"image": [img, 0], "vae": [vae, 0], "mask": ["lp_mask", 0]},
                      "_meta": {"title": "LanPaint encode"}}
    lat = by_title.get("pc:latent")
    if lat is not None:
        g[lat]["inputs"]["samples"] = ["lp_encode", 0]
    else:
        g[smp]["inputs"]["latent_image"] = ["lp_encode", 0]
    g[smp] = {"class_type": "LanPaint_KSampler",
              "inputs": {**g[smp]["inputs"], "LanPaint_NumSteps": n, "LanPaint_PromptMode": "Image First",
                         "LanPaint_Info": "LanPaint KSampler.", "Inpainting_mode": "\U0001f5bc️ Image Inpainting"},
              "_meta": {"title": "pc:sampler"}}
    if model in LP_STRONG:
        g[smp]["inputs"]["steps"], g[smp]["inputs"]["cfg"] = LP_STRONG[model][:2]
    path = BASE / "lanpaint-graphs" / f"{Path(LANPAINT[model]).stem}-lanpaint-{model}-n{n}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(g, indent=1, ensure_ascii=False), encoding="utf-8")
    return str(path)


class NoMark(Bridge):
    """ql: the crop goes to the model without the red outline (LanPaint sees the mask itself)."""
    def _plan(self, *a, **k):
        req, job = super()._plan(*a, **k)
        return req, dataclasses.replace(job, marked=False)


def dilate(m: Image.Image, r: int) -> Image.Image:
    """The mask grown by r pixels (a square), fast at any r: a box blur is non-zero wherever a white pixel is within r.
    (MaxFilter is O(r²) per pixel and hung LP7 at B06, a 1432 px place, 6.12.)"""
    return m.filter(ImageFilter.BoxBlur(r)).point(lambda v: 255 if v > 0 else 0)


def emptied(pic: Image.Image, sel: Image.Image, kind: str) -> Image.Image:
    """LP7: the place emptied before it goes out, so the model has nothing to copy (as the white margin of Expand).
    E0: the mean colour of a ring around it; EB: the picture blurred strongly (radius a third of the place's longer
    side). The selection is grown a little, so a flaw on its edge goes too."""
    x0, y0, x1, y1 = sel.getbbox()
    side = max(x1 - x0, y1 - y0)
    area = dilate(sel, max(1, side // 80))
    out = pic.copy()
    if kind == "GR":            # Krita's way for edit models: a hard green area, nothing left to copy
        out.paste(GREEN, mask=area)
    elif kind in ("E0", "EP"):
        ring = np.asarray(dilate(area, max(4, side // 16))) > 127
        ring &= ~(np.asarray(area) > 127)
        col = tuple(int(v) for v in np.asarray(pic.convert("RGB"))[ring].mean(axis=0))
        out.paste(col, mask=area)
    else:
        out.paste(pic.filter(ImageFilter.GaussianBlur(max(4, side / 3))), mask=area)
    return out


def run_remove(comfy, app, pic: Image.Image, sel: Image.Image) -> Image.Image:
    """LP7 RM: Flux 3 Remove with an empty name field, as the window does it (the writer names what it sees, then
    "remove …"; his LP0 and LP5), on the original place; Remove has no Original size for Flux 3."""
    req = mm.window_request(app, "flux3", "remove")
    req.remove_target, req.remove_tries = "", 1
    req.params = replace(req.params, prompt="", seed=SEED)
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="lp7-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    try:
        Bridge(pc, comfy, tmp).run(req)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return pc.composite(pc.doc)


def mask_upload(sel: Image.Image) -> Image.Image:
    return sel.convert("L").point(lambda v: 255 if v > 127 else 0).convert("RGB")


def run_graph(comfy, graph: dict, size: tuple[int, int]) -> Image.Image:
    """One raw graph through ComfyUI, its first output picture at `size` (the fake ComfyUI answers 64×64)."""
    im = comfy.output_images(comfy.wait(comfy.queue(graph), timeout=1800))[0].convert("RGB")
    return im if im.size == size else im.resize(size, Image.LANCZOS)


def prefill(comfy, pic: Image.Image, sel: Image.Image, kind: str) -> Image.Image:
    """LP8 LM / MT: the place filled first by LaMa or MAT (comfyui-inpaint-nodes, Inpaint using Model; the remove way of
    Krita), on the grown selection; only the place changes."""
    area = dilate(sel, max(1, max(sel.getbbox()[2] - sel.getbbox()[0], sel.getbbox()[3] - sel.getbbox()[1]) // 80))
    img = comfy.upload_image(pic.convert("RGB"), f"lp8-{kind}-image.png")
    msk = comfy.upload_image(mask_upload(area), f"lp8-{kind}-mask.png")
    g = {"1": {"class_type": "LoadImage", "inputs": {"image": img}},
         "2": {"class_type": "LoadImage", "inputs": {"image": msk}},
         "3": {"class_type": "ImageToMask", "inputs": {"image": ["2", 0], "channel": "red"}},
         "4": {"class_type": "INPAINT_LoadInpaintModel", "inputs": {"model_name": PREFILL[kind]}},
         "5": {"class_type": "INPAINT_InpaintWithModel",
               "inputs": {"inpaint_model": ["4", 0], "image": ["1", 0], "mask": ["3", 0], "seed": SEED}},
         "6": {"class_type": "PreviewImage", "inputs": {"images": ["5", 0]}}}
    filled = run_graph(comfy, g, pic.size)
    out = pic.convert("RGB").copy()
    out.paste(filled, mask=area)
    return out


def sdxl_graph(img: str, msk: str, ref: str, kind: str) -> dict:
    """LP8 sx: the promptless way of comfyui-inpaint-nodes (its example workflow, rebuilt from the description, no copy):
    a normal SDXL checkpoint made an inpaint model by the Fooocus patch, the picture as IP-Adapter reference instead of a
    text (IP, IK; N0 without), the place filled neutral first, empty positive prompt, full denoise."""
    g = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SDXL_CKPT}},
         "2": {"class_type": "LoadImage", "inputs": {"image": img}},
         "3": {"class_type": "LoadImage", "inputs": {"image": msk}},
         "4": {"class_type": "ImageToMask", "inputs": {"image": ["3", 0], "channel": "red"}},
         "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
         "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "text, watermark", "clip": ["1", 1]}},
         "7": {"class_type": "INPAINT_MaskedFill", "inputs": {"image": ["2", 0], "mask": ["4", 0], "fill": "neutral", "falloff": 9}},
         "8": {"class_type": "INPAINT_VAEEncodeInpaintConditioning",
               "inputs": {"positive": ["5", 0], "negative": ["6", 0], "vae": ["1", 2], "pixels": ["7", 0], "mask": ["4", 0]}},
         "9": {"class_type": "INPAINT_LoadFooocusInpaint", "inputs": {"head": FOOOCUS[0], "patch": FOOOCUS[1]}}}
    model = ["1", 0]
    if kind in IPADAPTER:
        w, s, e = IPADAPTER[kind]
        g["20"] = {"class_type": "IPAdapterUnifiedLoader", "inputs": {"model": ["1", 0], "preset": "STANDARD (medium strength)"}}
        g["21"] = {"class_type": "LoadImage", "inputs": {"image": ref}}
        g["22"] = {"class_type": "IPAdapter", "inputs": {"model": ["20", 0], "ipadapter": ["20", 1], "image": ["21", 0],
                                                         "weight": w, "start_at": s, "end_at": e, "weight_type": "standard"}}
        model = ["22", 0]
    g["10"] = {"class_type": "INPAINT_ApplyFooocusInpaint", "inputs": {"model": model, "patch": ["9", 0], "latent": ["8", 2]}}
    g["11"] = {"class_type": "KSampler", "inputs": {"model": ["10", 0], "seed": SEED, "steps": 24, "cfg": 5.0,
                                                    "sampler_name": "dpmpp_2m_sde_gpu", "scheduler": "karras",
                                                    "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["8", 3],
                                                    "denoise": 1.0}}
    g["12"] = {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["1", 2]}}
    g["13"] = {"class_type": "PreviewImage", "inputs": {"images": ["12", 0]}}
    return g


WRITER = ("TextGenerate", "TextGenerateV2", "PreviewAny", "StringReplace", "JsonExtractString", "PrimitiveStringMultiline")


def dd_graph(img: str, msk: str, model: str, denoise: float, size: tuple[int, int], steps: int | None = None) -> dict:
    """LP13: the model's text-to-image workflow made an inpaint graph as InvokeAI does it: the prompt writer out, the
    sentence in its place; the start latent is the picture (VAEEncode) with a grey noise mask (SetLatentNoiseMask); the
    model goes through DifferentialDiffusion; the sampler starts at `denoise` (KSampler's denoise, or SplitSigmasDenoise
    on a custom sampler's sigmas). Speed LoRA, steps, cfg and sampler stay as the workflow has them."""
    g = json.loads((lff.ROOT / "workflows" / DD[model][0]).read_text(encoding="utf-8"))
    gone = {k for k, n in g.items() if n["class_type"] in WRITER}
    for k in gone:
        del g[k]
    for n in g.values():
        for name, v in list(n["inputs"].items()):
            if isinstance(v, list) and len(v) == 2 and str(v[0]) in gone:
                n["inputs"][name] = DD_PROMPT
    dec = next(n for n in g.values() if n["class_type"] == "VAEDecode")
    vae = dec["inputs"]["vae"]
    ks = [k for k, n in g.items() if n["class_type"] == "KSampler"]
    adv = [k for k, n in g.items() if n["class_type"] == "SamplerCustomAdvanced"]
    g["dd_img"] = {"class_type": "LoadImage", "inputs": {"image": img}}
    g["dd_mimg"] = {"class_type": "LoadImage", "inputs": {"image": msk}}
    g["dd_mask"] = {"class_type": "ImageToMask", "inputs": {"image": ["dd_mimg", 0], "channel": "red"}}
    g["dd_enc"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["dd_img", 0], "vae": vae}}
    g["dd_lat"] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["dd_enc", 0], "mask": ["dd_mask", 0]}}
    if ks:
        smp = g[ks[-1]]["inputs"]
        g["dd_model"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": smp["model"], "strength": 1.0}}
        smp.update(model=["dd_model", 0], latent_image=["dd_lat", 0], denoise=denoise, seed=SEED)
        if steps:
            smp["steps"] = steps
    else:
        smp = g[adv[-1]]["inputs"]
        guider = g[smp["guider"][0]]["inputs"]
        g["dd_model"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": guider["model"], "strength": 1.0}}
        guider["model"] = ["dd_model", 0]
        g["dd_sig"] = {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": smp["sigmas"], "denoise": denoise}}
        smp.update(latent_image=["dd_lat", 0], sigmas=["dd_sig", 1])
        noise = g[smp["noise"][0]]["inputs"]
        if "noise_seed" in noise:
            noise["noise_seed"] = SEED
    for n in g.values():        # the size nodes (Flux 2 scheduler, MiniMax conditioning) at the processing size
        inp = n["inputs"]
        if isinstance(inp.get("width"), int) and isinstance(inp.get("height"), int) and inp["width"] > 0                 and n["class_type"] not in ("EmptyLatentImage", "EmptyFlux2LatentImage"):
            inp["width"], inp["height"] = size
    for k in [k for k, n in g.items() if n["class_type"] in ("EmptyLatentImage", "EmptyFlux2LatentImage")]:
        del g[k]
    return g


def cs_graph(img: str, msk: str, model: str, kind: str) -> dict:
    """LP17: dd_graph with Inpaint Crop before the VAE and Inpaint Stitch after it; the picture comes back whole."""
    g = dd_graph(img, msk, model, DD_DENOISE[kind], (1024, 1024))
    for n in g.values():
        for name, v in n["inputs"].items():
            if v == DD_PROMPT:
                n["inputs"][name] = CS_TEXT[kind]
    dec = next(k for k, n in g.items() if n["class_type"] == "VAEDecode")
    for n in g.values():
        for name, v in n["inputs"].items():
            if v == [dec, 0]:
                n["inputs"][name] = ["cs_stitch", 0]
    g["cs_crop"] = {"class_type": "InpaintCropImproved", "inputs": {
        "image": ["dd_img", 0], "mask": ["dd_mask", 0], "downscale_algorithm": "bilinear", "upscale_algorithm": "bicubic",
        "preresize": False, "preresize_mode": "ensure minimum resolution", "preresize_min_width": 1024,
        "preresize_min_height": 1024, "preresize_max_width": 16384, "preresize_max_height": 16384, "mask_fill_holes": True,
        "mask_expand_pixels": 0, "mask_invert": False, "mask_blend_pixels": 32, "mask_hipass_filter": 0.1,
        "extend_for_outpainting": False, "extend_up_factor": 1.0, "extend_down_factor": 1.0, "extend_left_factor": 1.0,
        "extend_right_factor": 1.0, "context_from_mask_extend_factor": 1.2, "output_resize_to_target_size": True,
        "output_target_width": 1024, "output_target_height": 1024, "output_padding": "32",
        "device_mode": "cpu (compatible)"}}
    g["dd_enc"]["inputs"]["pixels"] = ["cs_crop", 1]
    g["dd_lat"]["inputs"]["mask"] = ["cs_crop", 2]
    g["cs_stitch"] = {"class_type": "InpaintStitchImproved", "inputs": {"stitcher": ["cs_crop", 0], "inpainted_image": [dec, 0]}}
    return g


def run_cs(comfy, pic: Image.Image, sel: Image.Image, model: str, kind: str) -> Image.Image:
    img = comfy.upload_image(pic.convert("RGB"), f"lp17-{model}-image.png")
    msk = comfy.upload_image(mask_upload(sel), f"lp17-{model}-mask.png")
    return run_graph(comfy, local_names(comfy, cs_graph(img, msk, model, kind)), pic.size)


def dd_mask(m: Image.Image, side: int) -> Image.Image:
    """The noise mask: full on the selection grown a little, then a soft ramp outward of about 16 px at the processing
    size (InvokeAI's coherence edge), so the edge is repainted last and joins the surroundings."""
    ramp = max(4, round(16 * side / 1024))
    core = dilate(m, max(2, ramp // 4))
    return ImageChops.lighter(core, dilate(core, ramp).filter(ImageFilter.GaussianBlur(ramp / 2)))


def invoke_noise(im: Image.Image, m: Image.Image, amount: float, seed: int) -> Image.Image:
    """InvokeAI's img_noise (gaussian, colour): normal(0, 1) * 255 as uint8 (it wraps, so it is a random colour per
    pixel), blended into the picture by `amount` where the mask is."""
    rs = np.random.RandomState(np.random.MT19937(np.random.SeedSequence(seed)))
    noise = Image.fromarray((rs.normal(0, 1, (im.height, im.width, 3)) * 255).astype(np.int64).astype(np.uint8), "RGB")
    out = im.convert("RGB").copy()
    out.paste(Image.blend(out, noise, amount), (0, 0), m)
    return out


# a file another PC has in its place (7.12., PC B: MiniMax H3 only as w4a8)
STAND_IN = {"minimax_h3_image_pruned_int8_convrot.safetensors": "minimax_h3_image_pruned_w4a8.safetensors"}


def local_names(comfy, g: dict) -> dict:
    """The graph with the model file names of this PC's ComfyUI (a raw graph skips the bridge's own matching): the same
    file in another sub-folder, else its stand-in. A file that is nowhere stays, ComfyUI then names it."""
    if not hasattr(comfy, "_choices"):      # the dry run's fake ComfyUI
        return g
    for n in g.values():
        for name, v in n["inputs"].items():
            if isinstance(v, str) and v.endswith(".safetensors"):
                have = comfy._choices(n["class_type"], name) or []
                if v not in have:
                    for want in (v, STAND_IN.get(v, v)):
                        hit = next((x for x in have if x.replace("/", "\\").split("\\")[-1] == want.split("\\")[-1]), None)
                        if hit:
                            n["inputs"][name] = hit
                            break
    return g


def run_dd(comfy, pic: Image.Image, sel: Image.Image, model: str, kind: str) -> Image.Image:
    """LP13: the crop as run_sdxl takes it, the place filled flat (E0), scaled to about 1 MP, through dd_graph, back over
    the ORIGINAL with the noise mask's soft edge."""
    _wf, mp, align = DD[model]
    x0, y0, x1, y1 = sel.getbbox()
    pad = max(64, max(x1 - x0, y1 - y0) // 2)
    b = (max(0, x0 - pad), max(0, y0 - pad), min(pic.width, x1 + pad), min(pic.height, y1 + pad))
    orig, m = pic.convert("RGB").crop(b), sel.crop(b)
    filled = emptied(orig, m, DD_PREFILL[kind]) if DD_PREFILL[kind] else orig.copy()
    if kind in DD_NOISE:
        filled = invoke_noise(filled, m, DD_NOISE[kind], SEED)
    f = math.sqrt(mp * 1e6 / (orig.width * orig.height))
    gw, gh = (max(64, round(v * f / align) * align) for v in orig.size)
    nm = dd_mask(m.resize((gw, gh), Image.NEAREST), max(gw, gh))
    img = comfy.upload_image(filled.resize((gw, gh), Image.LANCZOS), f"lp13-{model}-image.png")
    msk = comfy.upload_image(nm.convert("RGB"), f"lp13-{model}-mask.png")
    g = local_names(comfy, dd_graph(img, msk, model, DD_DENOISE[kind], (gw, gh), DD_STEPS.get(kind)))
    res = run_graph(comfy, g, (gw, gh)).resize(orig.size, Image.LANCZOS)
    soft = nm.resize(orig.size, Image.BILINEAR)
    out = pic.convert("RGB").copy()
    out.paste(Image.composite(res, orig, soft), b[:2])
    return out


def run_sdxl(comfy, pic: Image.Image, sel: Image.Image, kind: str) -> Image.Image:
    """The crop (selection plus half its longer side, at least 64 px; Krita takes about that) scaled to about 1 MP in
    multiples of 8, the result scaled back and laid over the picture with a soft edge (the mask grown 4 px, blurred)."""
    x0, y0, x1, y1 = sel.getbbox()
    pad = max(64, max(x1 - x0, y1 - y0) // 2)
    b = (max(0, x0 - pad), max(0, y0 - pad), min(pic.width, x1 + pad), min(pic.height, y1 + pad))
    crop, m = pic.convert("RGB").crop(b), sel.crop(b)
    f = math.sqrt(SDXL_MP * 1e6 / (crop.width * crop.height))
    gw, gh = (max(64, round(v * f / 8) * 8) for v in crop.size)
    area = dilate(m, 4)
    img = comfy.upload_image(crop.resize((gw, gh), Image.LANCZOS), f"lp8-sx-image.png")
    msk = comfy.upload_image(mask_upload(area.resize((gw, gh), Image.NEAREST)), f"lp8-sx-mask.png")
    ref = comfy.upload_image(crop.resize((gw, gh), Image.LANCZOS), f"lp8-sx-ref.png")    # the place's surroundings
    res = run_graph(comfy, sdxl_graph(img, msk, ref, kind), (gw, gh)).resize(crop.size, Image.LANCZOS)
    soft = area.filter(ImageFilter.GaussianBlur(max(2, min(crop.size) / 100)))
    out = pic.convert("RGB").copy()
    out.paste(Image.composite(res, crop, soft), b[:2])
    return out


def run_one(comfy, app, model: str, core_text: str, pic: Image.Image, sel: Image.Image, mp: float,
            context: float | None = None, noscale: bool = False, erase: str = "") -> Image.Image:
    """context None: the model's start value (0.4, Fibo 0.1). noscale: a crop smaller than the model's base size goes out
    in its own pixels (the counter-check of 6.12.; the plugin scales it up to the base size)."""
    req = mm.window_request(app, MODEL[model], "inpaint")
    req.enhance = False
    req.loras = []          # not the custom LoRAs of his window (LP18: one of Flux 2 is not on PC C)
    req.native, req.native_mp = True, mp
    if context is not None:
        req.context = context
    if model in LANPAINT:
        req.workflow = lanpaint_workflow(model)
        req.fill_box = False                # Flux 3: no <obj_1> box, LanPaint sees the mask
    plain = model in LANPAINT or erase == "GR"      # GR: the green area is the mark, no red outline, no box
    if erase == "GR":
        req.fill_box = False
    # Fill with an editor refuses an empty field today (Bridge._kind), so a stand-in goes in that fill_prompt replaces;
    # the LanPaint graph uses the mask and the bridge sends the field as it is, so the sentence goes in directly
    first = sentence(model, core_text, "", erase) if plain else "(empty)"
    if erase in PREFILL:
        pic = prefill(comfy, pic, sel, erase)
    elif erase:
        pic = emptied(pic, sel, erase)
    req.params = replace(req.params, prompt=first, seed=SEED)
    if model in LP_STRONG:      # steps and cfg stand in its graph (main_sampler knows only KSampler, no override)
        req.turbo = False          # Qwen: its speed LoRA out, the official LanPaint example runs the plain model
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="lp6-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    keep = bridge.fill_prompt, bridge.box_fill_prompt, bridge.imaging.native_base
    if noscale:
        bridge.imaging.native_base = lambda w, h, base, cap_mp: math.sqrt(min(float(w) * h, max(0.25, cap_mp) * 1e6))
    bridge.fill_prompt = lambda text, mask, workflow=None: sentence(model, core_text, bridge._shape(mask), erase)
    bridge.box_fill_prompt = lambda text: sentence("f3", core_text, "", erase)
    try:
        (NoMark if plain else Bridge)(pc, comfy, tmp).run(req)
    finally:
        bridge.fill_prompt, bridge.box_fill_prompt, bridge.imaging.native_base = keep
        shutil.rmtree(tmp, ignore_errors=True)
    return pc.composite(pc.doc)


def cut(c: dict) -> tuple[Image.Image, Image.Image]:
    """The photo and selection cut to the selection plus more margin than Fill's context takes, at the photo's own pixels:
    the model gets the same crop as from the whole photo, but the simulator need not carry 45 MP (a dry run took a
    minute per picture)."""
    with Image.open(c["file"]) as im, Image.open(c["mask"]) as m:
        sel = m.convert("L").point(lambda x: 255 if x > 127 else 0)
        b = cut_box(sel)
        return im.convert("RGB").crop(b), sel.crop(b)


def cut_box(sel: Image.Image) -> tuple[int, int, int, int]:
    """Where cut() cuts, in the photo's pixels: the selection plus 0.6 of its longer side on every side."""
    b = box(sel, 0.0)
    pad = round(0.6 * max(b[2] - b[0], b[3] - b[1]))
    return max(0, b[0] - pad), max(0, b[1] - pad), min(sel.width, b[2] + pad), min(sel.height, b[3] + pad)


def in_photo(c: dict, b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """A box in cut()'s crop moved to the photo's pixels (full_view pastes into the whole photo; 6.12. the LP7 run
    pasted at the crop's own coordinates, so the place sat somewhere else in the whole picture)."""
    with Image.open(c["mask"]) as m:
        ox, oy = cut_box(m.convert("L").point(lambda x: 255 if x > 127 else 0))[:2]
    return b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy


FULL_SIDE = 2400                       # the whole picture for the rating's third view: longer side in pixels


def full_view(c: dict, crop: Image.Image, b: tuple[int, int, int, int]) -> Image.Image:
    """The whole photo with the result's crop put back (outside the crop Fill changes nothing but its soft edge),
    scaled to FULL_SIDE, for judging how the place sits in the whole picture."""
    with Image.open(c["file"]) as im:
        im.draft("RGB", (FULL_SIDE * 2, FULL_SIDE * 2))
        photo_ = im.convert("RGB")
        scale = photo_.width / Image.open(c["file"]).width
    W, H = Image.open(c["mask"]).size
    if scale != 1:      # draft mode decoded a smaller JPEG: put the crop back at that scale
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), Image.LANCZOS)
    photo_.paste(crop, (round(b[0] * scale), round(b[1] * scale)))
    photo_.thumbnail((FULL_SIDE, FULL_SIDE), Image.LANCZOS)
    return photo_


def orig_view(c: dict) -> Image.Image:
    """The whole photo as it is, scaled exactly like full_view (same size, so Space switches in place)."""
    with Image.open(c["file"]) as im:
        im.draft("RGB", (FULL_SIDE * 2, FULL_SIDE * 2))
        photo_ = im.convert("RGB")
    photo_.thumbnail((FULL_SIDE, FULL_SIDE), Image.LANCZOS)
    return photo_


def cmd_orig(a):
    """Makes voll-orig/<case>.jpg for the cases of a run: the whole original, for the browser rating (webrate, V / Space)."""
    out = Path(a.folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))["items"]
    cs = {c["id"]: c for c in cases(Path(a.images), "B,S")}
    (out / "voll-orig").mkdir(exist_ok=True)
    for cid in sorted({it["case"] for it in key.values()}):
        orig_view(cs[cid]).save(out / "voll-orig" / f"{cid}.jpg", quality=90)
    print(f"whole originals in {out / 'voll-orig'}", flush=True)


def cmd_full(a):
    """Makes voll/ for a finished run: the whole picture per result (the rating window then shows it as a third view)."""
    out = Path(a.folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))["items"]
    cs = {c["id"]: c for c in cases(Path(a.images), "B,S")}
    (out / "voll").mkdir(exist_ok=True)
    for fid, it in key.items():
        c = cs[it["case"]]
        with Image.open(c["mask"]) as m:
            sel = m.convert("L").point(lambda x: 255 if x > 127 else 0)
        b = box(sel, 0.25)
        with Image.open(out / "bilder" / f"{fid}.png") as r:
            full_view(c, r.convert("RGB"), b).save(out / "voll" / f"{fid}.jpg", quality=90)
    print(f"{len(key)} whole pictures in {out / 'voll'}", flush=True)


def cmd_measure(a):
    """Without a rating (user 6.12.: most results not repainted, or pasted too bright): per variant how much the place
    changed (mean |result - photo| inside the selection, away from its soft edge; below 4 = practically not repainted)
    and how much brighter it is than the photo's ring around it (minus the photo's own inside-ring difference)."""
    import collections
    cs = {c["id"]: c for c in cases(Path(a.images), "B,S")}
    ref = {}
    for cid, c in cs.items():
        with Image.open(c["file"]) as im, Image.open(c["mask"]) as m:
            sel = m.convert("L").point(lambda x: 255 if x > 127 else 0)
            b = box(sel, 0.25)
            ph = np.asarray(im.convert("RGB").crop(b)).astype(float)
            s = sel.crop(b)
            inner = np.asarray(s.filter(ImageFilter.MinFilter(15))) > 127
            ring = (np.asarray(s.filter(ImageFilter.MaxFilter(41))) > 127) & ~(np.asarray(s) > 127)
        ref[cid] = (ph, inner, ring)
    lum = lambda x: x @ [0.299, 0.587, 0.114]          # noqa: E731
    for d in a.folders:
        key = json.load(open(Path(d) / "key.json", encoding="utf-8"))["items"]
        agg = collections.defaultdict(list)
        for fid, it in key.items():
            ph, inner, ring = ref[it["case"]]
            r = np.asarray(Image.open(Path(d) / "bilder" / f"{fid}.png").convert("RGB")).astype(float)
            change = float(np.abs(r - ph)[inner].mean())
            bright = float(lum(r)[inner].mean() - lum(ph)[inner].mean())
            agg[it["variant"]].append((change, bright, it["case"]))
        print(f"\n== {d}\nvariant  change  not repainted   brighter (mean, max)", flush=True)
        for v in sorted(agg):
            xs = agg[v]
            still = [c for ch, _, c in xs if ch < 4]
            print(f"{v:7s} {np.mean([x[0] for x in xs]):6.1f}  {len(still)}/{len(xs)} {','.join(still):24s} "
                  f"{np.mean([x[1] for x in xs]):+6.1f} {max(x[1] for x in xs):+6.1f}", flush=True)


def crop_mp(c: dict, context: float = CONTEXT) -> float:
    """Megapixels of the crop Fill sends at the photo's own pixels (selection plus context of its longer side)."""
    with Image.open(c["mask"]) as m:
        x0, y0, x1, y1 = m.convert("L").point(lambda x: 255 if x > 127 else 0).getbbox()
        W, H = m.size
    pad = max(32, round(context * max(x1 - x0, y1 - y0)))
    return (min(W, x1 + pad) - max(0, x0 - pad)) * (min(H, y1 + pad) - max(0, y0 - pad)) / 1e6


def cases(images: Path, sets: str = "B") -> list[dict]:
    out = []
    for k in [x.strip() for x in sets.split(",") if x.strip()]:
        for i, (start, label) in enumerate(SETS[k]):
            cid = f"{k}{i + 1:02d}"
            out.append({"id": cid, "label": label, "file": photo(images, start), "mask": MASKS / f"{cid}.png"})
    return out


def describe_all(app, comfy, cs: list[dict], dry: bool) -> dict:
    """The writer's texts per case (WR, WG), once for all models (the Qwen writer file, as the window's LLM button)."""
    mm.window_request(app, "qwen", "inpaint")
    clip = "" if dry else app._llm_file()
    br = Bridge(None, comfy, Path(tempfile.mkdtemp(prefix="lp6w-")))
    texts = {}
    for c in cs:
        pic, sel = cut(c)
        texts[c["id"]] = {}
        for kind, im in writer_pictures(pic, sel).items():
            if dry:
                texts[c["id"]][kind] = "dry grey concrete surface"
                continue
            q = WR_QUESTION if kind == "WR" else WG_QUESTION
            texts[c["id"]][kind] = clean(br._describe(im, None, q, clip=clip, seed=SEED)) or P1_CORE
            print(f"{c['id']} {kind}: {texts[c['id']][kind]}", flush=True)
    return texts


def cmd_run(a):
    global SEED
    SEED = getattr(a, "seed", None) or SEED
    cs = cases(Path(a.images), a.sets)
    if getattr(a, "cases", ""):
        cs = [c for c in cs if c["id"] in {x.strip() for x in a.cases.split(",")}]
    missing = [c["id"] for c in cs if not c["mask"].exists()]
    if missing:
        sys.exit(f"No selection for {', '.join(missing)} (live_lp6.py open / grab)")
    vs, ms = variants(a.variants), mps(a.mps)
    url = a.url or cfgmod.load()["comfyui"]["url"]
    app = mm.base.make_app("http://127.0.0.1:1" if a.dry else url)
    try:
        if a.dry:
            comfy = T.FakeComfy()
            comfy_desc = comfy
        else:
            from live_expand_remote import Timed
            comfy = Timed(url)
            comfy_desc = comfy
        out = BASE / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S"))
        for sub in ("bilder", "eingabe"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        need = any(v.split("-")[1] in ("WR", "WG") for v in vs)
        texts = describe_all(app, comfy_desc, cs, a.dry) if need else {c["id"]: {} for c in cs}
        json.dump(texts, open(out / "texte.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        jobs = [(v, mp, c) for v in vs for mp in ms for c in cs]       # model after model, so each loads once
        if getattr(a, "only", ""):          # LP9: only these pictures, e.g. B02_q-EB,S06_f3-EB (the good ones of LP7)
            want = {x.strip() for x in a.only.split(",") if x.strip()}
            jobs = [j for j in jobs if f"{j[2]['id']}_{j[0]}" in want]
        grow = getattr(a, "grow", 0.0) or 0.0
        key, names = {}, {v: f"{MNAME[v.split('-')[0]]}, {TNAME[v.split('-')[1]]}" for v in vs}
        mm.NAME.update(names)          # the overview page names the variants from there
        for i, (v, mp, c) in enumerate(jobs, 1):
            model, kind = v.split("-")
            fid = f"{c['id']}_{v}_{mp_name(mp)}" + (f"_c{a.context:g}" if a.context is not None else "") + ("_ns" if a.noscale else "")                 + (f"_g{grow:g}" if grow else "") + (f"_s{SEED}" if SEED != 11 else "")
            pic, sel = cut(c)
            user_sel = sel
            if grow:
                sel, soft = grown(sel, grow)
            erase = kind if kind in STATE else ""
            text = ("Remove (empty name): the writer names it, then remove …" if kind == "RM"
                    else f"(empty; SDXL + Fooocus, {TNAME[kind]})" if model == "sx"
                    else f"{CS_TEXT[kind] or '(no text)'} (Crop and Stitch)" if kind in CS_TEXT
                    else f"{DD_PROMPT} (Differential Diffusion, {TNAME[kind]})" if model in DD
                    else sentence(model, core(kind, texts[c["id"]]), bridge._shape(sel), erase))
            t0 = time.time()
            try:
                if kind == "RM":
                    res = run_remove(comfy, app, pic, sel)
                elif model == "sx":
                    res = run_sdxl(comfy, pic, sel, kind)
                elif kind in CS_TEXT:
                    res = run_cs(comfy, pic, sel, model, kind)
                elif model in DD:
                    res = run_dd(comfy, pic, sel, model, kind)
                else:
                    res = run_one(comfy, app, model, core(kind, texts[c["id"]]), pic, sel, mp, a.context, a.noscale, erase)
            except Exception as e:      # noqa: BLE001  one failed picture must not stop the round
                msg = str(e).splitlines()[-1][:300] if str(e) else type(e).__name__
                print(f"{i}/{len(jobs)} {fid} failed: {msg}", flush=True)
                continue
            secs = round(time.time() - t0)
            if grow:            # over the original photo, not over the prefilled picture the run laid it on
                res = Image.composite(res.convert("RGB"), pic.convert("RGB"), soft)
            sel = user_sel      # the crop, the input picture and the whole view as for his own selection
            b = box(sel, 0.25)
            res.convert("RGB").crop(b).save(out / "bilder" / f"{fid}.png")
            (out / "voll").mkdir(exist_ok=True)
            full_view(c, res.convert("RGB").crop(b), in_photo(c, b)).save(out / "voll" / f"{fid}.jpg", quality=90)
            inp = out / "eingabe" / f"{c['id']}.jpg"
            if not inp.exists():
                mm.outlined(pic, sel).crop(b).save(inp, quality=92)
            whole = out / "voll-orig" / f"{c['id']}.jpg"
            if not whole.exists():      # 6.12.: `orig` run while LP9 was still going left the later cases black (V)
                whole.parent.mkdir(exist_ok=True)
                orig_view(c).save(whole, quality=90)
            if a.dry:
                g = comfy.graphs[-1]
                kinds = {n.get("class_type") for n in g.values() if isinstance(n, dict)}
                main = next((x for k, x in comfy.uploads.items() if k.endswith("-image.png")), None)
                print(f"{fid}: crop {main.size if main else '-'} ({(main.size[0] * main.size[1] / 1e6) if main else 0:.1f} MP); "
                      f"LanPaint {'LanPaint_KSampler' in kinds}; " + "".join(
                          f"steps {n['inputs'].get('steps')}, cfg {n['inputs'].get('cfg')}, denken "
                          f"{n['inputs'].get('LanPaint_NumSteps')}; " for n in g.values()
                          if isinstance(n, dict) and n.get("class_type") == "LanPaint_KSampler")
                      + f"{mm.sent(g)[:110]!r}", flush=True)
                comfy.uploads.clear()
            key[fid] = {"variant": v, "case": c["id"], "mp": mp_name(mp), "context": a.context, "noscale": a.noscale, "grow": grow, "seed": SEED, "secs": secs, "sent": text,
                        "text": (f"Störung weg ({c['label']}): die Störung soll verschwinden, die Umgebung geht neutral "
                                 f"weiter, kein neues Objekt, keine Naht" if c["id"].startswith("S") else
                                 f"neutral füllen ({c['label']}): die markierte Stelle soll wie die Umgebung weitergehen, "
                                 f"kein neues Objekt, keine Naht"), "input": f"{c['id']}.jpg"}
            order = list(key)
            random.Random(2111).shuffle(order)
            json.dump({"items": key, "order": order, "names": names}, open(out / "key.json", "w", encoding="utf-8"),
                      indent=1, ensure_ascii=False)
            mm.page(out, key)          # in the dry run too: it broke the first GPU run on 6.12.
            if not a.dry:
                print(f"{i}/{len(jobs)} {fid}: {secs} s", flush=True)
        print(f"\nDONE: {len(key)} pictures in {out}\nNext: python tests\\live_minimax_fill_multi.py rate \"{out}\"", flush=True)
    finally:
        app.root.destroy()


def color_match(res: Image.Image, photo_: Image.Image, sel: Image.Image) -> Image.Image:
    """LP8 Color Match afterwards (the idea of Krita and comfyui-inpaint-nodes against a place pasted too bright; our own
    simple form): inside the selection each channel gets the mean and, within 0.7 to 1.4 times, the spread of the photo's
    ring around it; laid in with a soft edge. All three pictures are the same crop."""
    x0, y0, x1, y1 = sel.getbbox()
    side = max(x1 - x0, y1 - y0)
    inner = np.asarray(sel) > 127
    ring = (np.asarray(dilate(sel, max(4, side // 4))) > 127) & ~(np.asarray(dilate(sel, max(2, side // 40))) > 127)
    r, p = np.asarray(res.convert("RGB"), float), np.asarray(photo_.convert("RGB"), float)
    out = r.copy()
    for ch in range(3):
        mi, si = r[..., ch][inner].mean(), r[..., ch][inner].std() + 1e-3
        mr, sr = p[..., ch][ring].mean(), p[..., ch][ring].std() + 1e-3
        out[..., ch] = (r[..., ch] - mi) * float(np.clip(sr / si, 0.7, 1.4)) + mr
    matched = Image.fromarray(np.clip(out, 0, 255).astype("uint8"))
    soft = sel.filter(ImageFilter.GaussianBlur(max(1, side / 60)))
    return Image.composite(matched, res.convert("RGB"), soft)


def grain(a: "np.ndarray") -> float:
    """How sharp or grainy a grey area is: the median size of its fine detail (picture minus a 2 px blur), robust
    against a few strong edges (a stripe in the ring)."""
    return float(np.median(np.abs(a)))


def fine(gray: Image.Image) -> "np.ndarray":
    return np.asarray(gray, float) - np.asarray(gray.filter(ImageFilter.GaussianBlur(2)), float)


def texture_match(res: Image.Image, photo_: Image.Image, sel: Image.Image) -> Image.Image:
    """LP12 tm (user 6.12. on B03 and S02: "die schlechten hatten wieder harte kanten"; the fill was sharper than the
    blurred sand, smoother than the grainy asphalt): the fine detail inside the selection matched to the ring around it
    in the photo. Too sharp: blurred until it matches; too smooth: grey grain of the missing size added. Laid in with a
    soft edge as color_match. All three pictures are the same crop."""
    x0, y0, x1, y1 = sel.getbbox()
    side = max(x1 - x0, y1 - y0)
    inner = np.asarray(sel) > 127
    ring = (np.asarray(dilate(sel, max(4, side // 4))) > 127) & ~(np.asarray(dilate(sel, max(2, side // 40))) > 127)
    want = grain(fine(photo_.convert("L"))[ring])
    have = grain(fine(res.convert("L"))[inner])
    out = res.convert("RGB")
    if have > want * 1.15:              # too sharp: the smallest blur that brings it down to the ring
        for r in (0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0):
            out = res.convert("RGB").filter(ImageFilter.GaussianBlur(r))
            if grain(fine(out.convert("L"))[inner]) <= want:
                break
    elif have < want * 0.85:            # too smooth: grain of the missing size (independent noise adds in squares)
        add = math.sqrt(max(0.0, want ** 2 - have ** 2)) / 0.6745      # median |x| of a normal is 0.6745 sigma
        noise = np.random.default_rng(1206).normal(0, add, (res.height, res.width))[..., None]
        out = Image.fromarray(np.clip(np.asarray(out, float) + noise, 0, 255).astype("uint8"))
    soft = sel.filter(ImageFilter.GaussianBlur(max(1, side / 60)))
    return Image.composite(out, res.convert("RGB"), soft)


def edge_match(res: Image.Image, photo_: Image.Image, sel: Image.Image) -> Image.Image:
    """LP12 em (Krita's colour match, which our cm did not copy: 6.12. S02 +23 and B03 +14 grey levels brighter than
    around): one offset per colour channel, from a thin band just inside the selection's edge in the result to a thin
    band just outside it in the photo, added to the whole selection, laid in with a soft edge. Only the edge counts, not
    the ring's mean (a white stripe a bit further out moved cm, and cm made many pictures too dark)."""
    x0, y0, x1, y1 = sel.getbbox()
    side = max(x1 - x0, y1 - y0)
    w = max(3, side // 30)
    s_ = np.asarray(sel) > 127
    band_in = s_ & ~(np.asarray(erode(sel, w)) > 127)
    band_out = (np.asarray(dilate(sel, w)) > 127) & ~s_
    r, p = np.asarray(res.convert("RGB"), float), np.asarray(photo_.convert("RGB"), float)
    off = np.array([np.median(p[..., ch][band_out]) - np.median(r[..., ch][band_in]) for ch in range(3)])
    matched = Image.fromarray(np.clip(r + off, 0, 255).astype("uint8"))
    soft = sel.filter(ImageFilter.GaussianBlur(max(1, side / 60)))
    return Image.composite(matched, res.convert("RGB"), soft)


def erode(m: Image.Image, r: int) -> Image.Image:
    """The mask shrunk by r pixels (the inverse grown)."""
    return dilate(m.point(lambda v: 255 - v), r).point(lambda v: 255 - v)


def feather_onto(res: Image.Image, photo_: Image.Image, sel: Image.Image, pct: float = 1.0) -> Image.Image:
    """LP7 fe (user 6.12.: "feiner rand, der den inpaint sichtbar macht … leichtes feathering?"): the result laid over the
    ORIGINAL photo, not over the prefilled picture, with a soft edge of about 1 % of the selection's longer side (at
    least 2 px) just outside the selection. The run laid it over the prefilled picture, so a ring of the blurred prefill
    wider than the model's mask stayed (LanPaint, B05 12 px and S06 16 px against a mask grown 8 px). All three pictures
    are the same crop.
    pct > 1 (user 6.12.: "mehr feathering?", 3 % and 5 %, as Krita's shrunk soft mask): the edge still ends about 1 %
    outside (beyond that lies the prefill), but it starts pct % of the side INSIDE the selection, so the result fades
    into the original over a wider strip."""
    x0, y0, x1, y1 = sel.getbbox()
    side = max(x1 - x0, y1 - y0)
    r = max(2, round(side * 0.01))
    if pct > 1:
        w = max(r + 2, round(side * pct / 100))
        core = erode(sel, (w - r) // 2)                 # the ramp's middle half-way between w inside and r outside
        soft = core.filter(ImageFilter.GaussianBlur((w + r) / 4))
        return Image.composite(res.convert("RGB"), photo_.convert("RGB"), soft)
    # full at the selection's edge, gone r px outside it (first try 6.12.: grown r and blurred r/2 kept most of the
    # ring of up to 1.25 % of the side, so the blurred prefill still showed)
    soft = dilate(sel, max(1, r // 2)).filter(ImageFilter.GaussianBlur(r / 4))
    return Image.composite(res.convert("RGB"), photo_.convert("RGB"), soft)


def grown(sel: Image.Image, pct: float) -> tuple[Image.Image, Image.Image]:
    """LP9 (user 6.12.: "den ausschnitt den der user macht ein wenig größer an das modell schicken, und dann das ergebnis
    mit weicher kante einbauen"): the selection grown by pct % of its longer side (what the prefill and the model get),
    and the soft mask that lays the result over the original: full on his selection, gone at the grown edge, so the
    seam falls on a strip the model repainted from intact surroundings."""
    x0, y0, x1, y1 = sel.getbbox()
    g = max(2, round(max(x1 - x0, y1 - y0) * pct / 100))
    return dilate(sel, g), dilate(sel, max(1, g // 2)).filter(ImageFilter.GaussianBlur(g / 4))


COPIES = {"cm": ("Color Match", True, False), "fe": ("Feathering", False, True), "fecm": ("Feathering + Color Match", True, True),
          "fe3": ("Feathering 3 %", False, True), "fe5": ("Feathering 5 %", False, True),
          "tm": ("Schärfe- und Kornabgleich", False, False), "em": ("Helligkeit am Rand angeglichen", False, False)}
FE_PCT = {"fe3": 3.0, "fe5": 5.0}      # how far inside the selection the soft edge starts (fe, fecm: 1 %, at the edge)


def cmd_cm(a):
    """LP8 and LP7 fe: a finished run with Color Match (cm), the result feathered over the original (fe) or both (fecm)
    afterwards, as its own folder <run>-<kind> for the rating (no GPU). fe skips Flux 3 Remove (RM): it is laid over
    the original already and has no prefill."""
    kind = getattr(a, "kind", "cm")
    label, do_cm, do_fe = COPIES[kind]
    src = Path(a.folder)
    out = src.parent / (src.name + "-" + kind)
    k = json.load(open(src / "key.json", encoding="utf-8"))
    cs = {c["id"]: c for c in cases(Path(a.images), "B,S,R,M")}
    for sub in ("bilder", "voll"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for sub in ("eingabe", "voll-orig"):
        if (src / sub).is_dir():
            shutil.copytree(src / sub, out / sub, dirs_exist_ok=True)
    items, done = {}, {}
    for fid, it in k["items"].items():
        if do_fe and it["variant"].endswith("-RM"):
            continue
        c = cs[it["case"]]
        if c["id"] not in done:
            with Image.open(c["mask"]) as m:
                sel = m.convert("L").point(lambda x: 255 if x > 127 else 0)
            b = box(sel, 0.25)
            with Image.open(c["file"]) as im:
                done[c["id"]] = (b, im.convert("RGB").crop(b), sel.crop(b))
        b, ph, sl = done[c["id"]]
        with Image.open(src / "bilder" / f"{fid}.png") as r:
            res = r.convert("RGB")
        if kind == "tm":
            res = texture_match(res, ph, sl)
        if kind == "em":
            res = edge_match(res, ph, sl)
        if do_cm:
            res = color_match(res, ph, sl)
        if do_fe:
            res = feather_onto(res, ph, sl, FE_PCT.get(kind, 1.0))
        nid = fid + "_" + kind
        res.save(out / "bilder" / f"{nid}.png")
        full_view(c, res, b).save(out / "voll" / f"{nid}.jpg", quality=90)
        items[nid] = {**it, "variant": it["variant"] + "+" + kind, "color_match": do_cm, "feather": do_fe}
    names = {v + "+" + kind: n + " + " + label for v, n in k.get("names", {}).items()}
    order = list(items)
    random.Random(2111).shuffle(order)
    json.dump({"items": items, "order": order, "names": names}, open(out / "key.json", "w", encoding="utf-8"),
              indent=1, ensure_ascii=False)
    mm.NAME.update(names)
    mm.page(out, items)
    print(f"{len(items)} pictures with {label} in {out}", flush=True)


def cmd_check(a):
    """Which LP8 parts ComfyUI can run now (after his restart): the nodes and the model files, read from /object_info."""
    import urllib.request
    url = (a.url or cfgmod.load()["comfyui"]["url"]).rstrip("/")
    with urllib.request.urlopen(urllib.request.Request(url + "/object_info", headers={"Connection": "close"}), timeout=60) as r:
        info = json.load(r)
    for part, (nodes, files) in NEEDS.items():
        missing = [n for n in nodes if n not in info]
        for node, names in files.items():
            if node in info:
                offered = json.dumps(info[node]["input"])
                missing += [f for f in names if f not in offered]
        print(f"{part}: {'ready' if not missing else 'missing ' + ', '.join(missing)}", flush=True)
    print("GR (green), cm (Color Match): need nothing new", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("open", help="each case as a PhotoCraft document at full size, he marks a neutral place")
    s.add_argument("--set", default="B", choices=tuple(SETS), help="B neutral places (LP6), S real disturbances (LP7)")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    sub.add_parser("grab", help="read his selections into data\\lp6\\masken")
    s = sub.add_parser("grabdocs", help="LP10: the selections of the photos he opened himself, as the set R")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s.add_argument("--set", default="R", choices=GRAB_SETS, help="R: round selections (LP10); M: his marked spots (LP14)")
    s = sub.add_parser("run", help="the round (stage 1: every variant at 2 MP)")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s.add_argument("--variants", default="", help="e.g. q-P1,f3-WR (default: all 12)")
    s.add_argument("--mps", default="2", help="megapixel limits of Original size, e.g. 4,8,max")
    s.add_argument("--url", default="", help="ComfyUI (default: the plugin's)")
    s.add_argument("--context", type=float, default=None, help="counter-check: the margin around the selection (default: the model's, 0.4)")
    s.add_argument("--noscale", action="store_true", help="counter-check: a small crop is not scaled up to the model's base size")
    s.add_argument("--dry", action="store_true", help="every graph against a fake ComfyUI, nothing queued")
    s.add_argument("--cases", default="", help="only these cases, e.g. B06 (the only crop above 2 MP)")
    s.add_argument("--sets", default="B", help="B neutral places, S real disturbances (LP7), e.g. B,S")
    s.add_argument("--seed", type=int, default=None, help="another seed than 11 (the picture names get _s<seed>)")
    s.add_argument("--only", default="", help="LP9: only these pictures, CASE_VARIANT, e.g. B02_q-EB,S06_f3-EB")
    s.add_argument("--grow", type=float, default=0.0,
                   help="LP9: the selection grown by this %% of its longer side for the model, the result laid back over "
                        "the original with a soft edge across the grown strip")
    s = sub.add_parser("full", help="the whole pictures (voll/) for a finished run, for the rating's third view")
    s.add_argument("folder")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s = sub.add_parser("orig", help="the whole originals (voll-orig/) of a run, for the browser rating")
    s.add_argument("folder")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s = sub.add_parser("measure", help="per variant: repainted or not, how much brighter (no rating needed)")
    s.add_argument("folders", nargs="+")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s = sub.add_parser("cm", help="LP8: a finished run with Color Match afterwards, as <run>-cm (no GPU)")
    s.add_argument("folder")
    s.add_argument("--kind", default="cm", choices=tuple(COPIES),
                   help="cm Color Match, fe the result feathered over the original, fecm both (folder <run>-<kind>)")
    s.add_argument("--images", required=True, help="the folder with the hi-res photos")
    s = sub.add_parser("check", help="LP8: which parts ComfyUI can run now (nodes and model files)")
    s.add_argument("--url", default="", help="ComfyUI (default: the plugin's)")
    a = ap.parse_args()
    {"open": cmd_open, "grab": cmd_grab, "run": cmd_run, "full": cmd_full, "orig": cmd_orig, "measure": cmd_measure,
     "cm": cmd_cm, "check": cmd_check, "grabdocs": cmd_grabdocs}[a.cmd](a)


if __name__ == "__main__":
    main()
