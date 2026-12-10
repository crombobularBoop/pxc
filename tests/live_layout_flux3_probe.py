"""Manual check (not part of run_all.py): the GPU probe of Layout to Image with Flux 3 Klein (LB2a, user 30.11.;
docs/plan/layout-boxen.md, docs/tests/layout-flux3-testplan.md). It builds the graphs itself from
workflows/flux3-klein-t2i.json with the start values of Flux 3 Text to image (the plugin has no Flux 3 layout yet) and
sends them to ComfyUI. Three layouts (the LB1 poster, product photo and café, adapted to Flux 3: no box types, no tags,
colours in words, the words of a text box in quotes inside its description), four variants, seeds 1234 and 5678:

    0        no boxes, writer off: the scene text and the box descriptions as one prompt (the control)
    A        writer off: KJNodes' FLUX.3 Prompt Builder (scene text + box table) straight into the text encoder
    B        writer on in box mode: the builder's upsampler_input into the upsampler, BFL's own system prompt t2i_bbox
             unchanged, PxC's writer settings; FLUX.3 Box Reconcile puts our boxes back into its answer
    B-Karte  B with the model card's writer settings (BFL pup.py: greedy, top_p 0.95, top_k 20, presence penalty 1.5)

The B variants need BFL's system_prompts.json (huggingface.co/black-forest-labs/flux-3-image-klein-pup, Apache 2.0) as
a local file, given with --prompts (default data/flux3-pup/system_prompts.json); without it they are skipped, 0 and A
still run. Every picture keeps what the writer wrote and the prompt that went into the text encoder (key.json).

    python tests\\live_layout_flux3_probe.py plan [--prompts <file>]
    python tests\\live_layout_flux3_probe.py run --dry [--builder-check] [--prompts <file>] [--url http://127.0.0.1:8188]
    python tests\\live_layout_flux3_probe.py run [--variants 0 A B B-Karte] [--seeds 1234 5678] [--into <folder>] [--free]
    python tests\\live_layout_flux3_probe.py rate [folder]      (blind: layout left, result right; good / bad, faults 1 to 6)
    python tests\\live_layout_flux3_probe.py summary [folder]

Round 2 (user 3.12.: round 1 rated A, B and B-Karte all 6/6 good, good / bad cannot show whether the writer makes
better pictures): `--round 2` on plan and run takes the three layouts above plus three harder ones (desk: 8 boxes with
overlaps; concert: a poster with three text boxes; beach: a portrait canvas with small objects at the edges), variants
A, B and B-Karte, seeds 1234 and 5678 (36 pictures). `rank` (or `rate` on a round-2 folder) shows per layout and seed the
layout drawing on the left and the results beside it in a hidden order: 1 / 2 / 3 the best, G all equal, the faults
with the mouse. `summary` then counts per variant the wins, ties, faults and the mean time.

    python tests\\live_layout_flux3_probe.py plan --round 2
    python tests\\live_layout_flux3_probe.py run --round 2 --dry --builder-check
    python tests\\live_layout_flux3_probe.py run --round 2
    python tests\\live_layout_flux3_probe.py rank [folder]

--dry builds every graph and checks node classes, input names, links and the model file names against ComfyUI's
/object_info (only read; without a running ComfyUI only the structure is checked); nothing is queued.
--builder-check (with --dry) also queues one tiny graph per layout that holds only the builder and two text previews
(no model loader, CPU only) and compares its prompt and upsampler_input with what this script expects.

Output: data\\layout-probe-flux3\\<time>\\ (eingabe\\, bilder\\, key.json, bewertung.json, ergebnis.md);
tools\\save_ratings.py copies the rating and key.json to docs\\tests\\runs\\layout-probe-flux3\\<time>\\.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import socket
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pccomfy import workflows as wf          # noqa: E402  (pure graph helpers, nothing is started)

WORKFLOW = ROOT / "workflows" / "flux3-klein-t2i.json"
BASE = ROOT / "data" / "layout-probe-flux3"
DEFAULT_PROMPTS = ROOT / "data" / "flux3-pup" / "system_prompts.json"
FONT = ROOT / "pccomfy" / "assets" / "fonts" / "Inter-Regular.ttf"
URL = "http://127.0.0.1:8188"
SEEDS = (1234, 5678)
VARIANTS = ("0", "A", "B", "B-Karte")
WRITER_VARIANTS = ("B", "B-Karte")
VARIANT_NAME = {"0": "ohne Kästen, Schreiber aus", "A": "Kästen, Schreiber aus",
                "B": "Kästen, Schreiber im Kastenmodus (PxC-Einstellungen)",
                "B-Karte": "Kästen, Schreiber im Kastenmodus (Einstellungen der Modellkarte)"}
SECS = {"0": 7, "A": 7, "B": 20, "B-Karte": 22}         # seconds per picture, measured in round 1 (3.12., PC A)
MODEL_LOAD_MIN = 3                                       # rough minutes for loading Flux 3 and the 9B writer once
NEON = ("#FF2BD6", "#00F0FF", "#39FF14", "#FFE600", "#FF7A00", "#A64DFF", "#FF3131", "#4DA6FF")   # = pccomfy.layout.NEON

# node ids of flux3-klein-t2i.json and the nodes this script adds
ENC, LATENT, SAMPLER, OUT, UPS, SYS, WRITER, VGL = "159", "161", "163", "16", "170", "171", "172", "173"
BUILDER, CANVAS, RECONCILE, FINAL = "180", "181", "182", "183"
BUILDER_CLASS, RECONCILE_CLASS = "Flux3PromptBuilderKJ", "Flux3BoxReconcileKJ"
# BFL pup.py (github.com/black-forest-labs/flux-3-image-klein, src/flux3/pup.py): SAMPLING = temperature 0.0, top_p 0.95,
# top_k 20, min_p 0.0, max_tokens 3584; PRESENCE_PENALTY t2i 1.5. TextGenerate's temperature has a floor of 0.01, so 0.01
# stands for greedy ("off" would be truly greedy but takes no presence penalty).
CARD_SAMPLING = {"sampling_mode": "on", "sampling_mode.temperature": 0.01, "sampling_mode.top_k": 20,
                 "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.0, "sampling_mode.repetition_penalty": 1.0,
                 "sampling_mode.presence_penalty": 1.5, "max_length": 3584}
# the upsampler's user turn in box mode, word for word as BFL's bbox.upsampling_input and KJNodes' _upsampler_input
LOCKED_HEADER = ("LOCKED BOUNDING-BOX ANNOTATIONS ([y_min, x_min, y_max, x_max] on a 0-1000 canvas, with (0, 0) at "
                 "the top-left). This is an authoritative JSON list of dictionaries; preserve every supplied identity, "
                 "provenance value, null, and coordinate exactly:")

FAULTS = (
    ("1", "place", "Kästen nicht eingehalten (Lage, Größe)"),
    ("2", "text", "Schrift falsch oder fehlt"),
    ("3", "object", "Objekt oder Person falsch oder fehlt"),
    ("4", "artifact", "Bildfehler (Hände, Gesichter, Verzerrung)"),
    ("5", "scene", "Szene oder Stil passt nicht"),
    ("6", "collage", "wirkt zusammengestückelt"),
)


def box(rid: str, x: float, y: float, w: float, h: float, desc: str) -> dict:
    """A box in the KJNodes editor's format (FLUX.3 builder): shares of the picture from the top left, an id (BFL style:
    class noun + index, a text block En_Text_n) and one description (colours in words, the words in quotes)."""
    return {"x": x, "y": y, "w": w, "h": h, "id": rid, "desc": desc, "view": 0}


# key -> (size, scene text, boxes): the LB1 layouts; figure -> object, tags and colour swatches into the words
LAYOUTS = {
    "poster": ((1024, 1536), "Vintage travel poster for a seaside town, flat illustration, warm sunset colours.", [
        box("sky_1", 0.0, 0.0, 1.0, 0.66, "sunset sky over a calm sea, flat graphic bands of orange, pink and deep blue"),
        box("lighthouse_1", 0.6, 0.22, 0.2, 0.44, "white lighthouse with red stripes, flat graphic style"),
        box("En_Text_1", 0.08, 0.72, 0.84, 0.12, 'big bold serif title in warm cream letters reading "PORTO AZZURRO"'),
        box("En_Text_2", 0.3, 0.86, 0.4, 0.06, 'small thin serif subtitle in cream letters reading "SUMMER 1962"')]),
    "product": ((1024, 1024), "Studio product photo of a skincare bottle on a marble table, soft daylight.", [
        box("table_1", 0.0, 0.65, 1.0, 0.35, "polished white marble table top with soft grey veins"),
        box("bottle_1", 0.38, 0.2, 0.24, 0.55, "glossy amber glass dropper bottle with a black dropper cap"),
        box("En_Text_1", 0.41, 0.45, 0.18, 0.08, 'minimal white sans-serif label on the bottle reading "GLOW SERUM"'),
        box("leaves_1", 0.68, 0.5, 0.25, 0.25, "fresh green eucalyptus leaves")]),
    "cafe": ((1536, 864), "Photo of two friends talking in a café, natural window light.", [
        box("woman_1", 0.08, 0.15, 0.35, 0.85, "young woman with curly red hair in a green sweater, laughing, candid"),
        box("man_1", 0.57, 0.12, 0.35, 0.88, "older man with a grey beard in a blue shirt, holding a coffee cup, candid"),
        box("En_Text_1", 0.38, 0.04, 0.24, 0.12, 'neon sign on the wall glowing pink, reading "CAFÉ LUNA"'),
        box("table_1", 0.3, 0.72, 0.4, 0.28, "warm brown wooden table with two cups")]),
}

# round 2 (user 3.12.: "wir müssen herausfinden ob es mit schreiber bessere bilder macht"): the three layouts above plus
# three harder ones, ranked blind per layout and seed (A, B, B-Karte side by side)
LAYOUTS_NEW = {
    # many boxes (8), several overlapping: the mug on the laptop's corner, pen and glasses on the notebook
    "desk": ((1536, 1024), "Top-down flat lay photo of a tidy work desk, soft morning light from the left.", [
        box("desk_1", 0.0, 0.0, 1.0, 1.0, "light oak wooden desk surface seen from straight above"),
        box("laptop_1", 0.06, 0.1, 0.42, 0.5, "open silver laptop seen from above, dark screen"),
        box("mug_1", 0.4, 0.06, 0.14, 0.2, "white ceramic mug of black coffee seen from above"),
        box("notebook_1", 0.56, 0.32, 0.26, 0.44, "open notebook with blank cream pages"),
        box("pen_1", 0.62, 0.4, 0.16, 0.05, "slim black fountain pen lying diagonally"),
        box("glasses_1", 0.66, 0.58, 0.18, 0.1, "round tortoiseshell reading glasses"),
        box("phone_1", 0.14, 0.68, 0.12, 0.24, "black smartphone lying face down"),
        box("plant_1", 0.84, 0.04, 0.14, 0.24, "small green succulent in a terracotta pot")]),
    # text-heavy poster: three text boxes of different sizes, one figure between them
    "concert": ((1152, 1536), "Jazz concert poster, bold two-colour screen print look, deep navy and mustard yellow.", [
        box("background_1", 0.0, 0.0, 1.0, 1.0, "flat deep navy background with fine paper grain"),
        box("En_Text_1", 0.06, 0.04, 0.88, 0.16, 'huge bold condensed sans-serif title in mustard yellow reading "BLUE NOTE NIGHTS"'),
        box("saxophonist_1", 0.22, 0.22, 0.56, 0.5, "silhouette of a saxophone player in mustard yellow, graphic style"),
        box("En_Text_2", 0.12, 0.75, 0.76, 0.08, 'medium bold sans-serif line in white reading "FRIDAY 14 MARCH"'),
        box("En_Text_3", 0.16, 0.86, 0.68, 0.05, 'small sans-serif line in mustard yellow reading "HARBOUR HALL - DOORS 8 PM"')]),
    # portrait canvas, small objects pressed to the edges and corners, a small text sign
    "beach": ((864, 1536), "Photo of a sandy beach seen from straight above, bright midday sun, turquoise water at the top.", [
        box("water_1", 0.0, 0.0, 1.0, 0.18, "shallow turquoise sea water with small waves"),
        box("seagull_1", 0.78, 0.2, 0.2, 0.07, "small white seagull standing on the sand"),
        box("starfish_1", 0.02, 0.22, 0.14, 0.07, "small orange starfish"),
        box("towel_1", 0.3, 0.42, 0.4, 0.3, "striped red and white beach towel"),
        box("ball_1", 0.86, 0.55, 0.13, 0.07, "small blue and yellow beach ball"),
        box("sandals_1", 0.02, 0.88, 0.2, 0.1, "pair of green flip-flops"),
        box("En_Text_1", 0.7, 0.9, 0.28, 0.08, 'small wooden sign stuck in the sand, painted white letters reading "NO DOGS"')]),
}
ALL_LAYOUTS = {**LAYOUTS, **LAYOUTS_NEW}
ROUNDS = {1: tuple(LAYOUTS), 2: tuple(ALL_LAYOUTS)}
ROUND_VARIANTS = {1: VARIANTS, 2: ("A", "B", "B-Karte")}      # round 2: does the writer make better pictures than A?


# ---------- what the builder makes of a layout (mirrors KJNodes flux3_nodes._rows / BFL bbox.to_canvas) ----------

def rows(boxes: list) -> list[dict]:
    """The FLUX.3 box table: id, bbox [y_min, x_min, y_max, x_max] on the 0-1000 grid (top left), desc."""
    def g(v):
        return max(0, min(1000, round(v * 1000)))
    return [{"id": b["id"], "bbox": [g(b["y"]), g(b["x"]), g(b["y"] + b["h"]), g(b["x"] + b["w"])], "desc": b["desc"]}
            for b in boxes]


def builder_prompt(scene: str, boxes: list) -> str:
    """The builder's `prompt` output: the scene text, one space, the box table as JSON (the DiT's prompt format)."""
    return f"{scene.rstrip()} {json.dumps(rows(boxes), ensure_ascii=False)}"


def upsampler_input(scene: str, boxes: list) -> str:
    """The builder's `upsampler_input` output with boxes and no references (= BFL bbox.upsampling_input)."""
    return f"ORIGINAL PROMPT:\n{scene.strip()}\n\n{LOCKED_HEADER}\n{json.dumps(rows(boxes), ensure_ascii=False)}"


def control_prompt(scene: str, boxes: list) -> str:
    """Variant 0: the same content without places, the descriptions as sentences after the scene text."""
    return " ".join([scene.rstrip()] + [b["desc"][0].upper() + b["desc"][1:] + "." for b in boxes])


def canvas_line(size) -> str:
    """t2i_bbox's optional first line of the request ("TARGET CANVAS: W:H"; BFL's own code never sends it)."""
    w, h = size
    k = math.gcd(w, h)
    return f"TARGET CANVAS: {w // k}:{h // k}"


def elements_data(boxes: list) -> str:
    return json.dumps(boxes, ensure_ascii=False)


def load_system_prompt(path) -> str | None:
    """t2i_bbox from BFL's system_prompts.json, unchanged; None when the file or the key is missing."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        text = json.loads(p.read_text(encoding="utf-8")).get("t2i_bbox")
    except (OSError, ValueError, AttributeError):
        return None
    return text if isinstance(text, str) and text.strip() else None


# ---------- the graphs ----------

def _outputs_upstream(g: dict) -> set:
    keep = set()
    for nid, n in g.items():
        if n.get("class_type") in ("PreviewImage", "SaveImage", "PreviewAny"):
            keep |= wf._upstream(g, nid)
    return keep


def prune(g: dict) -> dict:
    """Drop the nodes no output reads from (the upsampler loader and system prompt when the writer is off)."""
    keep = _outputs_upstream(g)
    return {k: v for k, v in g.items() if k in keep}


def build_graph(key: str, variant: str, seed: int, system_prompt: str | None = None, with_canvas: bool = False) -> dict:
    """The run graph of one picture: flux3-klein-t2i.json at the layout's size, the seed in the sampler and the writer."""
    size, scene, boxes = ALL_LAYOUTS[key]
    g = wf.load_template(WORKFLOW)
    g[LATENT]["inputs"].update(width=size[0], height=size[1])
    g[SAMPLER]["inputs"]["seed"] = int(seed)
    wf.set_writer_seed(g, seed)
    if variant == "0":
        return prune(wf.bypass_prompt_writer(g, control_prompt(scene, boxes)))
    builder = {"class_type": BUILDER_CLASS, "_meta": {"title": "Layout prompt (KJNodes FLUX.3)"},
               "inputs": {"width": size[0], "height": size[1], "prompt": scene, "elements_data": elements_data(boxes),
                          "bg_brightness": 25, "import_mode": "when empty"}}
    if variant == "A":
        g = wf.bypass_prompt_writer(g, "")
        g[BUILDER] = builder
        g[ENC]["inputs"]["text"] = [BUILDER, 0]
        g[FINAL] = {"class_type": "PreviewAny", "_meta": {"title": "probe:final"}, "inputs": {"source": [BUILDER, 0]}}
        return prune(g)
    if variant not in WRITER_VARIANTS:
        raise ValueError(f"unknown variant {variant}")
    if not system_prompt:
        raise ValueError("B needs BFL's t2i_bbox system prompt (--prompts)")
    g[BUILDER] = builder
    g[SYS]["inputs"]["value"] = system_prompt
    if with_canvas:
        g[CANVAS] = {"class_type": "StringConcatenate", "_meta": {"title": "Target canvas line"},
                     "inputs": {"string_a": canvas_line(size), "string_b": [BUILDER, 5], "delimiter": "\n"}}
        g[WRITER]["inputs"]["prompt"] = [CANVAS, 0]
    else:
        g[WRITER]["inputs"]["prompt"] = [BUILDER, 5]
    if variant == "B-Karte":
        g[WRITER]["inputs"].update(CARD_SAMPLING)
    g[RECONCILE] = {"class_type": RECONCILE_CLASS, "_meta": {"title": "Box reconcile (KJNodes FLUX.3)"},
                    "inputs": {"caption": [WRITER, 0], "prompt": [BUILDER, 0]}}
    g[ENC]["inputs"]["text"] = [RECONCILE, 0]
    g[FINAL] = {"class_type": "PreviewAny", "_meta": {"title": "probe:final"}, "inputs": {"source": [RECONCILE, 0]}}
    return prune(g)


def builder_graph(key: str) -> dict:
    """The CPU-only check graph: the builder and two text previews, no model loader."""
    size, scene, boxes = ALL_LAYOUTS[key]
    return {BUILDER: {"class_type": BUILDER_CLASS, "inputs": {"width": size[0], "height": size[1], "prompt": scene,
                                                             "elements_data": elements_data(boxes), "bg_brightness": 25,
                                                             "import_mode": "when empty"}},
            "1": {"class_type": "PreviewAny", "inputs": {"source": [BUILDER, 0]}},
            "2": {"class_type": "PreviewAny", "inputs": {"source": [BUILDER, 5]}}}


def jobs(variants=VARIANTS, seeds=SEEDS, have_prompt: bool = True, layouts=ROUNDS[1]) -> list:
    """(fid, layout, variant, seed) in run order: the variants without the writer first (fewer model loads)."""
    vs = [v for v in variants if have_prompt or v not in WRITER_VARIANTS]
    return [(f"{k}-{v}-s{s}", k, v, s) for v in vs for k in layouts for s in seeds]


def groups(items: dict) -> list:
    """Round 2: per layout and seed the pictures of every variant (at least two), in a hidden order that is fixed per
    group; the groups in a mixed order."""
    by = {}
    for fid, it in items.items():
        by.setdefault((it["photo"], it["seed"]), []).append(fid)
    out = []
    for (k, s), fids in by.items():
        if len(fids) < 2:
            continue
        gid = f"{k}-s{s}"
        fids = sorted(fids)
        random.Random(gid).shuffle(fids)
        out.append({"id": gid, "photo": k, "seed": s, "bilder": fids})
    out.sort(key=lambda g: g["id"])
    random.Random(1711).shuffle(out)
    return out


# ---------- checks against ComfyUI's /object_info ----------

def _spec(info: dict, cls: str, name: str):
    """The input spec of `name` (None = unknown); 'sampling_mode.top_k' is looked up inside the dynamic combo."""
    ins = info.get(cls, {}).get("input", {})
    flat = {**ins.get("required", {}), **ins.get("optional", {})}
    if name in flat:
        return flat[name]
    head, _, tail = name.partition(".")
    if tail and head in flat and flat[head][0] == "COMFY_DYNAMICCOMBO_V3":
        for opt in flat[head][1].get("options", []):
            sub = opt.get("inputs", {})
            sub = {**sub.get("required", {}), **sub.get("optional", {})}
            if tail in sub:
                return sub[tail]
    return None


def check_graph(g: dict, info: dict) -> list[str]:
    """What is wrong with the graph for this ComfyUI: unknown classes or inputs, missing required inputs, broken links,
    a link whose type does not fit, a value not among a list's choices (a model file that is not there)."""
    bad = []
    for nid, n in g.items():
        cls = n.get("class_type")
        if cls not in info:
            bad.append(f"{nid}: unknown node {cls}")
            continue
        req = info[cls].get("input", {}).get("required", {})
        for name, spec in req.items():
            if name not in n["inputs"] and spec[0] not in ("COMFY_AUTOGROW_V3",) and not name.startswith("sampling_mode"):
                bad.append(f"{nid} {cls}: required input {name} missing")
        for name, val in n["inputs"].items():
            spec = _spec(info, cls, name)
            if spec is None:
                bad.append(f"{nid} {cls}: unknown input {name}")
                continue
            kind = spec[0]
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str):
                src = g.get(val[0])
                if src is None:
                    bad.append(f"{nid}.{name}: link to missing node {val[0]}")
                    continue
                outs = info.get(src["class_type"], {}).get("output", [])
                if val[1] >= len(outs):
                    bad.append(f"{nid}.{name}: {src['class_type']} has no output {val[1]}")
                elif isinstance(kind, str) and kind not in ("*",) and outs[val[1]] != kind:
                    bad.append(f"{nid}.{name}: gets {outs[val[1]]}, wants {kind}")
                continue
            choices = kind if isinstance(kind, list) else spec[1].get("options") if kind == "COMBO" else None
            if choices is not None and val not in choices:
                bad.append(f"{nid} {cls}: {name}={val!r} is not among ComfyUI's choices")
    return bad


def fetch_info(url: str, classes) -> dict | None:
    """/object_info of these classes (plain urllib, Connection: close); None when ComfyUI does not answer."""
    out = {}
    for cls in sorted(set(classes)):
        req = urllib.request.Request(f"{url.rstrip('/')}/object_info/{cls}", headers={"Connection": "close"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                out.update(json.loads(r.read().decode("utf-8")))
        except OSError:
            return None
    return out


# ---------- the layout picture for the blind rating ----------

def draw_layout(key: str):
    """The layout as the Layout window draws it: black, neon outlines, the number, id and words of each box."""
    from PIL import Image, ImageDraw, ImageFont
    size, _scene, boxes = ALL_LAYOUTS[key]
    im = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(im)
    fnt = ImageFont.truetype(str(FONT), max(14, size[1] // 40))
    for i, b in enumerate(boxes):
        col = NEON[i % len(NEON)]
        x0, y0 = b["x"] * size[0], b["y"] * size[1]
        x1, y1 = x0 + b["w"] * size[0], y0 + b["h"] * size[1]
        d.rectangle((x0, y0, x1, y1), outline=col, width=4)
        wrap = max(x1 - x0 - 16, size[0] // 5)        # a small box (round 2) gets a readable width, not its own
        lines, line = [], ""
        for word in f"{i + 1} {b['desc']}".split():
            test = (line + " " + word).strip()
            if line and d.textlength(test, font=fnt) > wrap:
                lines.append(line)
                line = word
            else:
                line = test
        lines.append(line)
        text = "\n".join(lines)
        tw, th = (lambda r: (r[2] - r[0], r[3] - r[1]))(d.multiline_textbbox((0, 0), text, font=fnt, spacing=4))
        tx = max(0, min(x0 + 8, size[0] - tw - 8))
        ty = y0 + 6 if y0 + 6 + th <= size[1] - 4 else max(0, y0 - th - 8)   # at the bottom edge: above the box
        d.multiline_text((tx, ty), text, fill=col, font=fnt, spacing=4)
    return im


# ---------- commands ----------

def round_args(a):
    """Fill the round's defaults: its variants (when none are given) and its layouts."""
    if not a.variants:
        a.variants = list(ROUND_VARIANTS[a.round])
    a.layouts = ROUNDS[a.round]
    return a


def cmd_plan(a):
    sp = load_system_prompt(a.prompts)
    js = jobs(a.variants, a.seeds, sp is not None, a.layouts)
    print(f"Runde {a.round}: Layouts {', '.join(a.layouts)}")
    for v in a.variants:
        n = sum(1 for j in js if j[2] == v)
        print(f"{v:8} {VARIANT_NAME[v]}: {n} Bilder" + ("" if n else "  (übersprungen: system_prompts.json fehlt)"))
    print(f"\n{len(js)} Bilder ({len(a.layouts)} Layouts, Seeds {', '.join(map(str, a.seeds))}), "
          f"etwa {sum(SECS[j[2]] for j in js) / 60:.0f} min Rechnen plus etwa {MODEL_LOAD_MIN} min Modelle laden")
    if sp is None:
        print(f"B und B-Karte brauchen {a.prompts} (BFL system_prompts.json, Schlüssel t2i_bbox).")


def builder_check(url: str, layouts=ROUNDS[1]) -> list[str]:
    """Queue the CPU-only builder graph per layout; compare its outputs with builder_prompt / upsampler_input."""
    from pccomfy.comfy import ComfyUI
    comfy = ComfyUI(url)
    bad = []
    for k in layouts:
        _size, scene, boxes = ALL_LAYOUTS[k]
        h = comfy.wait(comfy.queue(builder_graph(k)), timeout=120)
        got = {nid: "\n".join(map(str, out.get("text", []))) for nid, out in h.get("outputs", {}).items()}
        for nid, want, what in (("1", builder_prompt(scene, boxes), "prompt"),
                                ("2", upsampler_input(scene, boxes), "upsampler_input")):
            ok = got.get(nid, "") == want
            print(f"builder {k} {what}: {'as expected' if ok else 'DIFFERENT'}", flush=True)
            if not ok:
                bad.append(f"builder {k} {what}:\n  got  {got.get(nid, '')[:400]!r}\n  want {want[:400]!r}")
    return bad


def cmd_dry(a) -> int:
    sp = load_system_prompt(a.prompts)
    if sp is None:
        print(f"system_prompts.json fehlt ({a.prompts}): B und B-Karte werden mit einem Platzhalter gebaut und geprüft, "
              "im GPU-Lauf aber übersprungen.", flush=True)
    graphs = {fid: build_graph(k, v, s, sp or "<t2i_bbox placeholder>", a.canvas_line)
              for fid, k, v, s in jobs(a.variants, a.seeds, True, a.layouts)}
    classes = {n["class_type"] for g in graphs.values() for n in g.values()}
    info = fetch_info(a.url, classes)
    if info is None:
        print(f"ComfyUI antwortet nicht ({a.url}): nur der Aufbau wird geprüft.", flush=True)
    failed = 0
    for fid, g in graphs.items():
        bad = check_graph(g, info) if info is not None else []
        bad += [f"link to missing node {v[0]}" for n in g.values() for v in n["inputs"].values()
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in g]
        failed += bool(bad)
        enc = g[ENC]["inputs"]["text"]
        print(f"{fid}: {len(g)} nodes, encoder text {'from node ' + enc[0] if isinstance(enc, list) else 'typed'}"
              f"{', writer ' + g[WRITER]['inputs']['sampling_mode'] + ' T=' + str(g[WRITER]['inputs']['sampling_mode.temperature']) if WRITER in g else ''}: "
              + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
    if a.builder_check:
        if info is None:
            print("builder check skipped: ComfyUI does not answer", flush=True)
        else:
            bad = builder_check(a.url, a.layouts)
            failed += len(bad)
            for b in bad:
                print(b, flush=True)
    print(f"\nDRY RUN: {len(graphs)} graphs, {failed} with problems", flush=True)
    return failed


def cmd_run(a) -> int:
    if a.dry:
        return cmd_dry(a)
    from PIL import Image
    from live_progress import Left
    from pccomfy.comfy import ComfyUI
    sp = load_system_prompt(a.prompts)
    if sp is None and any(v in WRITER_VARIANTS for v in a.variants):
        print(f"system_prompts.json fehlt ({a.prompts}): B und B-Karte werden übersprungen.", flush=True)
    js = jobs(a.variants, a.seeds, sp is not None, a.layouts)
    host, port = a.url.split("//")[-1].split(":")[0], int(a.url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({a.url}). Start it first.")
    comfy = ComfyUI(a.url)
    out = Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")
    for sub in ("bilder", "eingabe"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for k in a.layouts:
        draw_layout(k).save(out / "eingabe" / f"{k}.png")
    kf = out / "key.json"
    old = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {}
    if old and old.get("round", 1) != a.round:
        sys.exit(f"{out} holds round {old.get('round', 1)}, not round {a.round}.")
    items, order = old.get("items", {}), list(old.get("order", []))
    base = len(order)

    def write_key():
        new = sorted(f for f in items if f not in order[:base])        # blind: mixed after the old ones
        random.Random(1711).shuffle(new)
        order[base:] = new
        key = {"items": items, "order": order, "seeds": list(a.seeds), "canvas_line": a.canvas_line,
               "variants": VARIANT_NAME}
        if a.round != 1:                     # round 1 keys stay as they were (no "round", read as 1)
            key.update(round=a.round, groups=groups(items))
        kf.write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")

    failed, t_start, left = 0, time.time(), Left(len(js))
    for i, (fid, k, v, seed) in enumerate(js, 1):
        if fid in items:
            continue
        size, scene, boxes = ALL_LAYOUTS[k]
        g = build_graph(k, v, seed, sp, a.canvas_line)
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(g), timeout=1200)
            im = comfy.output_images(h, OUT)[0].convert("RGB")
        except Exception as e:                # one failing run must not stop the round
            failed += 1
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        texts = {nid: "\n".join(map(str, o.get("text", []))) for nid, o in h.get("outputs", {}).items()}
        im.save(out / "bilder" / f"{fid}.png")
        final = texts.get(FINAL) or (g[ENC]["inputs"]["text"] if isinstance(g[ENC]["inputs"]["text"], str) else "")
        items[fid] = {"pass": v, "photo": k, "edit": list(ALL_LAYOUTS).index(k) + 1, "input": f"{k}.png", "text": scene,
                      "seed": seed, "caption": texts.get(VGL, ""), "final_prompt": final,
                      "size": list(im.size), "secs": round(time.time() - t0, 1)}
        write_key()
        print(f"{i}/{len(js)} {fid}: {items[fid]['secs']} s" + left(i), flush=True)
        if a.free:
            try:
                comfy._json("/free", {"unload_models": True, "free_memory": True})
            except Exception as e:
                print(f"   (free memory failed: {type(e).__name__}: {e})", flush=True)
    write_key()
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"Next: python tests\\live_layout_flux3_probe.py {'rate' if a.round == 1 else 'rank'}", flush=True)
    return failed


# ---------- round 2: blind ranking (which of the three is best) ----------

RANK_EQUAL = "gleich"


def cmd_rank(out: Path, key: dict):
    """One layout and seed at a time: the layout drawing on the left (30 % larger, as LB1 round 2), the results beside it
    in a hidden order. Keys 1 / 2 / 3: that picture is the best, G: all equal; the faults are ticked with the mouse."""
    import tkinter as tk
    from PIL import Image, ImageTk
    grs, items = key["groups"], key["items"]
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    root = tk.Tk()
    root.title("Layout to Image Flux 3 Runde 2: bestes Bild wählen (blind)")
    bg, fg = "#282828", "#e6e6e6"
    root.configure(bg=bg)
    st = {"i": next((k for k, gr in enumerate(grs) if not data.get(gr["id"], {}).get("wahl")), 0), "loading": False}
    n_max = max(len(gr["bilder"]) for gr in grs)
    choice, note = tk.StringVar(), tk.StringVar()
    faults = [{code: tk.BooleanVar() for _, code, _ in FAULTS} for _ in range(n_max)]
    top = tk.Label(root, bg=bg, fg=fg, font=("Segoe UI", 12, "bold"), wraplength=1800, justify="left")
    top.pack(pady=(6, 2))
    row = tk.Frame(root, bg=bg)
    row.pack(pady=4)
    lay_lbl = tk.Label(row, bg=bg)
    lay_lbl.pack(side="left", padx=(6, 14), anchor="n")
    cols, pics, radios = [], [], []
    for k in range(n_max):
        col = tk.Frame(row, bg=bg)
        col.pack(side="left", padx=6, anchor="n")
        rb = tk.Radiobutton(col, text=f"Bild {k + 1} ist das beste ({k + 1})", variable=choice, value=str(k + 1),
                            fg=fg, bg=bg, selectcolor="#535353", activebackground=bg, font=("Segoe UI", 11),
                            command=lambda: save())
        rb.pack()
        radios.append(rb)
        lbl = tk.Label(col, bg=bg)
        lbl.pack()
        pics.append(lbl)
        ff = tk.Frame(col, bg=bg)
        ff.pack()
        for j, (_d, code, text) in enumerate(FAULTS):
            tk.Checkbutton(ff, text=text, variable=faults[k][code], bg=bg, fg="#f0c674", selectcolor="#535353",
                           activebackground=bg, font=("Segoe UI", 9), command=lambda: save()
                           ).grid(row=j // 2, column=j % 2, sticky="w", padx=4)
        cols.append(col)
    eq_f = tk.Frame(root, bg=bg)
    eq_f.pack(pady=4)
    tk.Radiobutton(eq_f, text="alle gleich gut (G)", variable=choice, value=RANK_EQUAL, fg=fg, bg=bg,
                   selectcolor="#535353", activebackground=bg, font=("Segoe UI", 11), command=lambda: save()).pack()
    nf = tk.Frame(root, bg=bg)
    nf.pack(pady=2)
    tk.Label(nf, text="Notiz:", bg=bg, fg="#cfcfcf").pack(side="left")
    ent = tk.Entry(nf, textvariable=note, bg="#535353", fg="#ffffff", insertbackground="#ffffff", width=90)
    ent.pack(side="left", padx=6)
    nav = tk.Frame(root, bg=bg)
    nav.pack(pady=2)
    tk.Button(nav, text="← Zurück", command=lambda: go(-1)).pack(side="left")
    tk.Button(nav, text="Weiter →", command=lambda: go(1)).pack(side="left", padx=8)
    status = tk.Label(nav, bg=bg, fg="#9a9a9a")
    status.pack(side="left", padx=16)

    def count():
        status.configure(text=f"bewertet: {sum(1 for gr in grs if data.get(gr['id'], {}).get('wahl'))}/{len(grs)}"
                              f"  ·  gespeichert in {fout}")

    def thumb(path, w, h):
        im = Image.open(path).convert("RGB")
        im.thumbnail((w, h))
        return ImageTk.PhotoImage(im)

    def show():
        gr = grs[st["i"]]
        fids = gr["bilder"]
        top.configure(text=f"Gruppe {st['i'] + 1}/{len(grs)}  ·  Szene: {items[fids[0]]['text']}\n"
                           "Welches Bild setzt das Layout links am besten um? (1, 2, 3; G = alle gleich gut; "
                           "Fehler mit der Maus, auch beim besten)")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        lay_w = sw * 13 // 50          # the layout 30 % larger than a fifth of the screen (as LB1 round 2, user 30.11.)
        pic_w = (sw - lay_w - 60 - 12 * len(fids)) // len(fids)
        st["photos"] = [thumb(out / "eingabe" / f"{gr['photo']}.png", lay_w, sh - 300)]
        lay_lbl.configure(image=st["photos"][0])
        for k, col in enumerate(cols):
            if k < len(fids):
                ph = thumb(out / "bilder" / f"{fids[k]}.png", pic_w, sh - 330)
                st["photos"].append(ph)
                pics[k].configure(image=ph)
                col.pack(side="left", padx=6, anchor="n")
            else:
                col.pack_forget()
        st["loading"] = True
        rec = data.get(gr["id"], {})
        w = rec.get("wahl", "")
        choice.set(str(fids.index(w) + 1) if w in fids else w)
        note.set(rec.get("notiz", ""))
        for k, fid in enumerate(fids):
            for code, var in faults[k].items():
                var.set(code in rec.get("fehler", {}).get(fid, []))
        st["loading"] = False
        count()

    def save():
        if st["loading"]:
            return
        gr = grs[st["i"]]
        fids = gr["bilder"]
        c = choice.get()
        data[gr["id"]] = {"bilder": fids, "wahl": fids[int(c) - 1] if c.isdigit() else c, "notiz": note.get().strip(),
                          "fehler": {fid: [code for _, code, _ in FAULTS if faults[k][code].get()]
                                     for k, fid in enumerate(fids)}}
        fout.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        count()

    def go(step):
        st["i"] = max(0, min(len(grs) - 1, st["i"] + step))
        show()

    def key_press(e):
        if root.focus_get() is ent:
            return
        c = e.char.lower()
        n = len(grs[st["i"]]["bilder"])
        if c in {str(k + 1) for k in range(n)} or c == "g":
            choice.set(RANK_EQUAL if c == "g" else c)
            save()
            root.after(250, lambda: go(1))
        elif e.keysym in ("Right", "Left"):
            go(1 if e.keysym == "Right" else -1)

    note.trace_add("write", lambda *x: save())
    root.bind("<Key>", key_press)
    root.bind("<Button-1>", lambda e: root.focus_set() if e.widget in pics or e.widget is lay_lbl else None)
    root.state("zoomed")
    show()
    root.mainloop()


def summarize_rank(key: dict, data: dict) -> str:
    """Round 2: per variant how often it was the best, how often all were equal, its faults and fault-free pictures,
    its mean time; then the wins per layout and the faults per variant."""
    items, grs = key["items"], key["groups"]
    variants = [v for v in VARIANTS if any(it["pass"] == v for it in items.values())]
    rated = [gr for gr in grs if data.get(gr["id"], {}).get("wahl")]
    wins = {v: 0 for v in variants}
    seen = {v: 0 for v in variants}
    clean = {v: 0 for v in variants}
    nfault = {v: 0 for v in variants}
    per_fault, per_layout, equal = {}, {}, 0
    for gr in rated:
        rec = data[gr["id"]]
        lay = per_layout.setdefault(gr["photo"], {**{v: 0 for v in variants}, RANK_EQUAL: 0})
        if rec["wahl"] == RANK_EQUAL:
            equal += 1
            lay[RANK_EQUAL] += 1
        elif rec["wahl"] in items:
            wins[items[rec["wahl"]]["pass"]] += 1
            lay[items[rec["wahl"]]["pass"]] += 1
        for fid in gr["bilder"]:
            v = items[fid]["pass"]
            seen[v] += 1
            fl = rec.get("fehler", {}).get(fid, [])
            nfault[v] += len(fl)
            clean[v] += not fl
            for c in fl:
                per_fault[(v, c)] = per_fault.get((v, c), 0) + 1
    secs = {v: [it["secs"] for it in items.values() if it["pass"] == v] for v in variants}
    lines = [f"# Layout to Image Flux 3 (LB2a) Runde 2, bestes Bild {key.get('folder', '')}".rstrip(), "",
             f"Bewertet: {len(rated)} von {len(grs)} Gruppen (blind, Reihenfolge verdeckt, Seeds "
             f"{', '.join(map(str, key.get('seeds', [])))}); „alle gleich“: {equal}", "",
             "## Je Variante", "",
             "| Variante | Gruppen | bestes Bild | alle gleich | Fehlerkreuze | fehlerfrei | Mittel s |",
             "|---|---|---|---|---|---|---|"]
    for v in variants:
        mean = f"{sum(secs[v]) / len(secs[v]):.0f}" if secs[v] else "–"
        lines.append(f"| {v} ({VARIANT_NAME[v]}) | {seen[v]} | {wins[v]} | {equal} | {nfault[v]} | {clean[v]} | {mean} |")
    if per_layout:
        lines += ["", "## Bestes Bild je Layout", "", "| Layout | " + " | ".join(variants) + " | alle gleich |",
                  "|---|" + "---|" * (len(variants) + 1)]
        for k in [k for k in ALL_LAYOUTS if k in per_layout]:
            r = per_layout[k]
            lines.append(f"| {k} | " + " | ".join(str(r[v]) for v in variants) + f" | {r[RANK_EQUAL]} |")
    if per_fault:
        names = {c: t for _, c, t in FAULTS}
        lines += ["", "## Fehler je Variante", "", "| Variante | Fehler | Anzahl |", "|---|---|---|"]
        lines += [f"| {v} | {names.get(c, c)} | {n} |" for (v, c), n in sorted(per_fault.items())]
    notes = [(gr, data[gr["id"]]["notiz"]) for gr in grs if data.get(gr["id"], {}).get("notiz")]
    if notes:
        lines += ["", "## Notizen", ""] + [f"- {gr['photo']} (Seed {gr['seed']}): {n}" for gr, n in notes]
    return "\n".join(lines) + "\n"


def _key_of(folder) -> tuple[Path, dict]:
    out = _lme().latest(folder)
    return out, json.loads((out / "key.json").read_text(encoding="utf-8"))


def _lme():
    """The blind rating and summary of live_minimax_edit.py, pointed at this round."""
    import live_minimax_edit as lme
    lme.BASE, lme.FAULTS, lme.PASS_NAME = BASE, FAULTS, VARIANT_NAME
    lme.SEED = "1234 und 5678"
    summarize = lme.summarize
    lme.summarize = lambda key, data: summarize(key, data).replace(
        "# MiniMax Edit Blindtest", "# Layout to Image Flux 3 (LB2) Blindtest", 1)
    return lme


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        r = sub.add_parser(name)
        r.add_argument("--prompts", default=str(DEFAULT_PROMPTS), help="BFL system_prompts.json (key t2i_bbox)")
        r.add_argument("--round", type=int, default=1, choices=sorted(ROUNDS),
                       help="1: three layouts, 0 A B B-Karte (rated good / bad); 2: six layouts, A B B-Karte (ranked)")
        r.add_argument("--variants", nargs="+", choices=list(VARIANTS), help="default: the round's variants")
        r.add_argument("--seeds", nargs="+", type=int, default=list(SEEDS))
        if name == "run":
            r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
            r.add_argument("--builder-check", action="store_true",
                           help="with --dry: run the builder alone (CPU, no model) and compare its texts")
            r.add_argument("--canvas-line", action="store_true",
                           help='B: put "TARGET CANVAS: W:H" before the request (not in BFL\'s own code)')
            r.add_argument("--into", help="resume in this folder")
            r.add_argument("--free", action="store_true", help="ask ComfyUI to free memory after every run")
            r.add_argument("--url", default=URL, help=f"the ComfyUI address (default {URL})")
    for name in ("rate", "rank", "summary"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        cmd_plan(round_args(a))
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(round_args(a)) else 0
    out, key = _key_of(a.folder)
    if key.get("round", 1) == 2:             # round 2 is ranked, `rate` opens the same window
        if a.cmd == "summary":
            key["folder"] = out.name
            fout = out / "bewertung.json"
            text = summarize_rank(key, json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {})
            (out / "ergebnis.md").write_text(text, encoding="utf-8")
            print(text)
        else:
            cmd_rank(out, key)
        return 0
    if a.cmd == "rank":
        sys.exit(f"{out} is a round-1 folder (good / bad): use rate.")
    lme = _lme()
    (lme.cmd_rate if a.cmd == "rate" else lme.cmd_summary)(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
