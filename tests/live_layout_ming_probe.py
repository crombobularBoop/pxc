"""Manual check (not part of run_all.py): the GPU probe of Layout to Image with Ming Image 0.2 Design (LB4, user 3.12.:
"ming image kann bounding boxes"; docs/plan/layout-boxen.md section LB4, docs/tests/layout-ming-testplan.md). It builds
the graphs itself from workflows/ming-image-t2i.json with the start values of Ming Text to image (12 steps, euler, CFG 1;
the plugin has no Ming layout yet) and sends them to ComfyUI. Ming takes boxes as a JSON prompt with layers (the format
of Ming's rewriter: canvas_settings, layers back to front, coordinates "cx: …, cy: …, w: …, h: …" as 0-1 shares from the
centre); KJNodes' MingImagePromptBuilderKJ (nodes/ming_image_nodes.py, experimental, 26.11.) writes it from editor boxes.

Three layouts at about 1 MP (objects only; objects plus one text box with exact words; a poster with title text), three
variants, seeds 1234 and 5678 = 18 pictures:

    0   no boxes: the scene text and the box descriptions as one plain prompt (the control)
    A   the builder's JSON: our scene text as background layer 0 (whole canvas), the boxes as layers above it,
        canvas_settings ambient_lighting and image_style empty
    B   A with ambient_lighting and image_style filled from the scene text

    python tests\\live_layout_ming_probe.py plan
    python tests\\live_layout_ming_probe.py run --dry [--builder-check] [--url http://127.0.0.1:8188]
    python tests\\live_layout_ming_probe.py run [--variants 0 A B] [--seeds 1234 5678] [--into <folder>]
    python tests\\live_layout_ming_probe.py rate [folder]      (blind: layout left, result right; good / bad, faults 1 to 6)
    python tests\\live_layout_ming_probe.py summary [folder]

--dry builds every graph and checks node classes, input names, links and the model file names against ComfyUI's
/object_info (only read; nothing is queued). When the running ComfyUI does not have MingImagePromptBuilderKJ yet
(KJNodes older than 26.11.), the builder is checked against the copy of its schema below (MING_SCHEMA, from the source)
and the dry run says so; `run` then refuses A and B until KJNodes is updated.
--builder-check (with --dry, only when the node is there) queues one tiny graph per layout and variant that holds only
the builder and a text preview (no model, CPU) and compares its prompt with builder_prompt() of this script.

Output: data\\layout-probe-ming\\<time>\\ (eingabe\\, bilder\\, key.json, bewertung.json, ergebnis.md);
tools\\save_ratings.py copies the rating and key.json to docs\\tests\\runs\\layout-probe-ming\\<time>\\.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
for p in (ROOT, HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from pccomfy import workflows as wf          # noqa: E402  (pure graph helpers, nothing is started)
import live_layout_flux3_probe as f3         # noqa: E402  (object_info check and the blind rating, shared)

WORKFLOW = ROOT / "workflows" / "ming-image-t2i.json"
BASE = ROOT / "data" / "layout-probe-ming"
FONT = ROOT / "pccomfy" / "assets" / "fonts" / "Inter-Regular.ttf"
URL = "http://127.0.0.1:8188"
SEEDS = (1234, 5678)
VARIANTS = ("0", "A", "B")
BOX_VARIANTS = ("A", "B")
VARIANT_NAME = {"0": "ohne Kästen, einfacher Prompt", "A": "Kästen als Ming-JSON (Licht und Stil leer)",
                "B": "Kästen als Ming-JSON, Licht und Stil aus dem Prompt"}
SECS = 22                     # rough seconds per picture at 1 MP (MI1 30.11. PC B: 18 s at 1024x1024, 26 s at 1536x1024)
LOAD_SECS = 40                # first model load
NEON = f3.NEON

# node ids of ming-image-t2i.json and the nodes this script adds
SHIFT, ENC, LATENT, NOISE, OUT = "5", "6", "7", "11", "14"
BUILDER, FINAL = "20", "21"
BUILDER_CLASS = "MingImagePromptBuilderKJ"

# MingImagePromptBuilderKJ's inputs as /object_info would show them (KJNodes nodes/ming_image_nodes.py, main 3.12.):
# used only when the running ComfyUI does not know the node yet.
MING_SCHEMA = {BUILDER_CLASS: {
    "input": {
        "required": {
            "width": ["INT", {"default": 1024, "min": 64, "max": 16384, "step": 16}],
            "height": ["INT", {"default": 1024, "min": 64, "max": 16384, "step": 16}],
            "aspect_ratio": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                {"key": "auto", "inputs": {}}, {"key": "auto_with_size", "inputs": {}},
                {"key": "custom", "inputs": {"required": {"custom": ["STRING", {"default": ""}]}}}]}],
            "ambient_lighting": ["STRING", {"default": "", "multiline": True}],
            "image_style": ["STRING", {"default": "", "multiline": True}],
            "elements_data": ["STRING", {"default": "", "socketless": True, "advanced": True}],
            "bg_brightness": ["INT", {"default": 25, "min": 0, "max": 100}],
            "import_mode": ["COMBO", {"default": "when empty", "options": ["when empty", "always"]}],
            "output_format": ["STRING", {"default": "pretty", "socketless": True, "advanced": True}]},
        "optional": {
            "image": ["IMAGE", {}],
            "import_json": ["STRING", {"default": "", "forceInput": True}],
            "bboxes": ["BOUNDING_BOX", {"forceInput": True}]}},
    "output": ["STRING", "IMAGE", "BOUNDING_BOX", "INT", "INT"],
    "output_name": ["prompt", "preview", "bboxes", "width", "height"]}}

FAULTS = (
    ("1", "place", "Kästen nicht eingehalten (Lage, Größe)"),
    ("2", "text", "Schrift falsch oder fehlt"),
    ("3", "object", "Objekt oder Person falsch oder fehlt"),
    ("4", "artifact", "Bildfehler (Hände, Gesichter, Verzerrung)"),
    ("5", "scene", "Szene oder Stil passt nicht"),
    ("6", "collage", "wirkt zusammengestückelt"),
)


def box(x: float, y: float, w: float, h: float, desc: str, rel: str = "", palette=()) -> dict:
    """A layer in the KJNodes Ming editor's format: shares of the picture from the top left, one description (the words
    of a text in double quotes), its relation to the other layers, and hex colours (-> color_specs)."""
    return {"x": x, "y": y, "w": w, "h": h, "desc": desc, "rel": rel, "palette": list(palette)}


# key -> (size, scene text, ambient lighting, image style, boxes). Sizes about 1 MP, multiples of 16. Lighting and style
# are words of the scene text (variant B copies them into canvas_settings, nothing new is added).
LAYOUTS = {
    "objects": ((1360, 768), "Candid documentary photo of two friends talking in a café, natural window light.",
                "natural window light", "candid documentary photo", [
        box(0.06, 0.15, 0.34, 0.85, "young woman with curly red hair in a green sweater, laughing",
            "foreground left, facing the man", ["#B5452B", "#2F6B3A"]),
        box(0.60, 0.12, 0.34, 0.88, "older man with a grey beard in a blue shirt, holding a coffee cup",
            "foreground right, facing the woman", ["#8C8C8C", "#2D4F8A"]),
        box(0.30, 0.72, 0.40, 0.28, "warm brown wooden table with two cups", "in front of both people, bottom centre",
            ["#7A4E2D"])]),
    "product": ((1024, 1024), "Studio product photo of a skincare bottle on a marble table, soft daylight.",
                "soft daylight", "studio product photo", [
        box(0.0, 0.65, 1.0, 0.35, "polished white marble table top with soft grey veins", "the surface under the bottle",
            ["#F2F2F0", "#B8B8B8"]),
        box(0.38, 0.20, 0.24, 0.55, "glossy amber glass dropper bottle with a black dropper cap",
            "standing on the table, centre", ["#B8641E", "#111111"]),
        box(0.41, 0.45, 0.18, 0.08, 'minimal white sans-serif label text "GLOW SERUM"', "printed on the bottle",
            ["#FFFFFF"]),
        box(0.68, 0.50, 0.25, 0.25, "fresh green eucalyptus leaves", "on the table, right of the bottle",
            ["#6E9B7A"])]),
    "poster": ((832, 1248), "Vintage travel poster for a seaside town, flat illustration, warm sunset light.",
               "warm sunset light", "vintage travel poster, flat illustration", [
        box(0.0, 0.0, 1.0, 0.66, "sunset sky over a calm sea, flat graphic bands of orange, pink and deep blue",
            "upper two thirds, behind the lighthouse", ["#F28C38", "#E86A8E", "#1D3557"]),
        box(0.60, 0.22, 0.20, 0.44, "white lighthouse with red stripes, flat graphic style", "in front of the sky, right",
            ["#FFFFFF", "#C8102E"]),
        box(0.08, 0.72, 0.84, 0.12, 'big bold serif title in warm cream letters "PORTO AZZURRO"',
            "title below the picture", ["#F3E3C3"]),
        box(0.30, 0.86, 0.40, 0.06, 'small thin serif subtitle in cream letters "SUMMER 1962"', "under the title",
            ["#F3E3C3"])]),
}


# ---------- what the builder makes of a layout (mirrors KJNodes ming_image_nodes / ideogram4_nodes helpers) ----------

_RATIOS = [(1, 1), (5, 4), (4, 3), (3, 2), (16, 10), (5, 3), (16, 9), (2, 1), (21, 9), (3, 1)]
_RATIO_TOL = 0.02


def _round_half_up(v: float, nd: int) -> float:
    return math.floor(v * 10 ** nd + 0.5) / 10 ** nd


def aspect(w: int, h: int) -> str:
    """The builder's aspect_ratio 'auto': snap to a common ratio (log distance under 0.02), else the reduced fraction."""
    w, h = int(round(w)), int(round(h))
    r = w / h
    best, bd = None, 9.0
    for a, b in _RATIOS:
        for p, q in ((a, b), (b, a)):
            d = abs(math.log(r) - math.log(p / q))
            if d < bd:
                best, bd = (p, q), d
    if bd < _RATIO_TOL:
        return "%d:%d" % best
    g = math.gcd(w, h)
    if max(w, h) // g <= 32:
        return "%d:%d" % (w // g, h // g)
    return "%.2f:1" % _round_half_up(r, 2) if r >= 1 else "1:%.2f" % _round_half_up(1 / r, 2)


def coords(b: dict) -> str:
    """x, y, w, h from the top left -> Ming's 'cx: …, cy: …, w: …, h: …' (clipped to the canvas, three decimals)."""
    def c(v):
        return max(0.0, min(1.0, v))
    x1, x2 = sorted((c(b["x"]), c(b["x"] + b["w"])))
    y1, y2 = sorted((c(b["y"]), c(b["y"] + b["h"])))
    vals = ((x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)
    return "cx: %.3f, cy: %.3f, w: %.3f, h: %.3f" % tuple(_round_half_up(v, 3) for v in vals)


def _dumps(v, lvl=0, ind="  "):
    """KJNodes' pretty JSON: like json.dumps(indent), but arrays of plain values stay on one line."""
    pad, end = ind * (lvl + 1), ind * lvl
    if isinstance(v, list):
        if not v:
            return "[]"
        if all(not isinstance(x, (dict, list)) for x in v):
            return "[" + ", ".join(_dumps(x, lvl, ind) for x in v) + "]"
        return "[\n" + ",\n".join(pad + _dumps(x, lvl + 1, ind) for x in v) + "\n" + end + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        items = [pad + json.dumps(k, ensure_ascii=False) + ": " + _dumps(val, lvl + 1, ind) for k, val in v.items()]
        return "{\n" + ",\n".join(items) + "\n" + end + "}"
    return json.dumps(v, ensure_ascii=False)


def layers(key: str) -> list[dict]:
    """The editor boxes of a layout: our scene text as background layer 0 (whole canvas), then the boxes."""
    _size, scene, _light, _style, boxes = LAYOUTS[key]
    return [box(0.0, 0.0, 1.0, 1.0, scene, "background, behind all other layers")] + boxes


def canvas_settings(key: str, variant: str) -> dict:
    size, _scene, light, style, _boxes = LAYOUTS[key]
    filled = variant == "B"
    return {"aspect_ratio": aspect(*size), "ambient_lighting": light if filled else "",
            "image_style": style if filled else ""}


def caption(key: str, variant: str) -> dict:
    """The JSON the builder writes (layers back to front; color_specs as upper-case hex)."""
    return {"canvas_settings": canvas_settings(key, variant),
            "layers": [{"description": b["desc"], "coordinates": coords(b), "hierarchy_and_relation": b["rel"],
                        "color_specs": [c.upper() for c in b["palette"] if c]} for b in layers(key)]}


def builder_prompt(key: str, variant: str) -> str:
    """The builder's `prompt` output in the default output_format 'pretty'."""
    return _dumps(caption(key, variant))


def control_prompt(key: str) -> str:
    """Variant 0: the same content without places, the descriptions as sentences after the scene text."""
    _size, scene, _l, _s, boxes = LAYOUTS[key]
    return " ".join([scene.rstrip()] + [b["desc"][0].upper() + b["desc"][1:] + "." for b in boxes])


def elements_data(key: str) -> str:
    return json.dumps(layers(key), ensure_ascii=False)


# ---------- the graphs ----------

def builder_node(key: str, variant: str) -> dict:
    size = LAYOUTS[key][0]
    cs = canvas_settings(key, variant)
    return {"class_type": BUILDER_CLASS, "_meta": {"title": "Layout prompt (KJNodes Ming)"},
            "inputs": {"width": size[0], "height": size[1], "aspect_ratio": "auto",
                       "ambient_lighting": cs["ambient_lighting"], "image_style": cs["image_style"],
                       "elements_data": elements_data(key), "bg_brightness": 25, "import_mode": "when empty",
                       "output_format": "pretty"}}


def build_graph(key: str, variant: str, seed: int) -> dict:
    """The run graph of one picture: ming-image-t2i.json at the layout's size, the seed in the noise."""
    size = LAYOUTS[key][0]
    g = wf.load_template(WORKFLOW)
    g[LATENT]["inputs"].update(width=size[0], height=size[1])
    g[SHIFT]["inputs"].update(width=size[0], height=size[1])
    g[NOISE]["inputs"]["noise_seed"] = int(seed)
    if variant == "0":
        g[ENC]["inputs"]["text"] = control_prompt(key)
        return g
    if variant not in BOX_VARIANTS:
        raise ValueError(f"unknown variant {variant}")
    g[BUILDER] = builder_node(key, variant)
    g[ENC]["inputs"]["text"] = [BUILDER, 0]
    g[FINAL] = {"class_type": "PreviewAny", "_meta": {"title": "probe:final"}, "inputs": {"source": [BUILDER, 0]}}
    return g


def builder_graph(key: str, variant: str) -> dict:
    """The CPU-only check graph: the builder and one text preview, no model loader."""
    return {BUILDER: builder_node(key, variant), "1": {"class_type": "PreviewAny", "inputs": {"source": [BUILDER, 0]}}}


def jobs(variants=VARIANTS, seeds=SEEDS) -> list:
    """(fid, layout, variant, seed) in run order (one model, so no reloads between variants)."""
    return [(f"{k}-{v}-s{s}", k, v, s) for v in variants for k in LAYOUTS for s in seeds]


# ---------- the layout picture for the blind rating ----------

def draw_layout(key: str):
    """The layout as the Layout window draws it: black, neon outlines, the number and words of each box (layer 0, the
    background, is the whole canvas and not drawn)."""
    from PIL import Image, ImageDraw, ImageFont
    size, _scene, _l, _s, boxes = LAYOUTS[key]
    im = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(im)
    fnt = ImageFont.truetype(str(FONT), max(14, size[1] // 40))
    for i, b in enumerate(boxes):
        col = NEON[i % len(NEON)]
        x0, y0 = b["x"] * size[0], b["y"] * size[1]
        x1, y1 = x0 + b["w"] * size[0], y0 + b["h"] * size[1]
        d.rectangle((x0, y0, x1, y1), outline=col, width=4)
        lines, line = [], ""
        for word in f"{i + 1} {b['desc']}".split():
            test = (line + " " + word).strip()
            if line and d.textlength(test, font=fnt) > x1 - x0 - 16:
                lines.append(line)
                line = word
            else:
                line = test
        lines.append(line)
        d.multiline_text((x0 + 8, y0 + 6), "\n".join(lines), fill=col, font=fnt, spacing=4)
    return im


# ---------- commands ----------

def estimate_min(n: int) -> float:
    return (LOAD_SECS + n * SECS) / 60


def cmd_plan(a):
    js = jobs(a.variants, a.seeds)
    for v in a.variants:
        print(f"{v:3} {VARIANT_NAME[v]}: {sum(1 for j in js if j[2] == v)} Bilder")
    print(f"\n{len(js)} Bilder ({len(LAYOUTS)} Layouts, Seeds {', '.join(map(str, a.seeds))}), "
          f"etwa {estimate_min(len(js)):.0f} min (ein Modell, kein Wechsel)")


def builder_check(url: str) -> list[str]:
    """Queue the CPU-only builder graph per layout and variant; compare its prompt with builder_prompt()."""
    from pccomfy.comfy import ComfyUI
    comfy = ComfyUI(url)
    bad = []
    for k in LAYOUTS:
        for v in BOX_VARIANTS:
            h = comfy.wait(comfy.queue(builder_graph(k, v)), timeout=120)
            got = "\n".join(map(str, h.get("outputs", {}).get("1", {}).get("text", [])))
            want = builder_prompt(k, v)
            ok = got == want
            print(f"builder {k} {v}: {'as expected' if ok else 'DIFFERENT'}", flush=True)
            if not ok:
                bad.append(f"builder {k} {v}:\n  got  {got[:600]!r}\n  want {want[:600]!r}")
    return bad


def info_for(url: str, graphs: dict):
    """(object_info of every class in the graphs or None, True when the builder came from MING_SCHEMA)."""
    classes = {n["class_type"] for g in graphs.values() for n in g.values()}
    info = f3.fetch_info(url, classes - {BUILDER_CLASS})
    if info is None:
        return None, False
    ming = f3.fetch_info(url, [BUILDER_CLASS]) if BUILDER_CLASS in classes else {}
    if ming is None:
        return None, False
    if BUILDER_CLASS in classes and BUILDER_CLASS not in ming:
        return {**info, **MING_SCHEMA}, True
    return {**info, **ming}, False


def cmd_dry(a) -> int:
    graphs = {fid: build_graph(k, v, s) for fid, k, v, s in jobs(a.variants, a.seeds)}
    info, mirrored = info_for(a.url, graphs)
    if info is None:
        print(f"ComfyUI antwortet nicht ({a.url}): nur der Aufbau wird geprüft.", flush=True)
    elif mirrored:
        print(f"{BUILDER_CLASS} fehlt im laufenden ComfyUI (KJNodes älter als 26.11.): der Baustein wird gegen die Kopie "
              "seines Schemas aus dem Quelltext geprüft; vor dem GPU-Lauf KJNodes aktualisieren.", flush=True)
    failed = 0
    for fid, g in graphs.items():
        bad = f3.check_graph(g, info) if info is not None else []
        bad += [f"link to missing node {v[0]}" for n in g.values() for v in n["inputs"].values()
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in g]
        failed += bool(bad)
        enc = g[ENC]["inputs"]["text"]
        print(f"{fid}: {len(g)} nodes, encoder text {'from node ' + enc[0] if isinstance(enc, list) else 'typed'}: "
              + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
    if a.builder_check:
        if info is None or mirrored:
            print("builder check skipped: ComfyUI does not answer or has no " + BUILDER_CLASS, flush=True)
        else:
            bad = builder_check(a.url)
            failed += len(bad)
            for b in bad:
                print(b, flush=True)
    print(f"\nDRY RUN: {len(graphs)} graphs, {failed} with problems"
          + (f" ({BUILDER_CLASS} only from the copied schema)" if mirrored else ""), flush=True)
    return failed


def cmd_run(a) -> int:
    if a.dry:
        return cmd_dry(a)
    from PIL import Image  # noqa: F401  (fails early when Pillow is missing)
    from live_progress import Left
    from pccomfy.comfy import ComfyUI
    js = jobs(a.variants, a.seeds)
    host, port = a.url.split("//")[-1].split(":")[0], int(a.url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({a.url}). Start it first.")
    if any(v in BOX_VARIANTS for v in a.variants):
        have = f3.fetch_info(a.url, [BUILDER_CLASS]) or {}
        if BUILDER_CLASS not in have:
            sys.exit(f"ComfyUI has no {BUILDER_CLASS}: update ComfyUI-KJNodes (26.11. or newer) and restart ComfyUI, "
                     "or run only --variants 0.")
    comfy = ComfyUI(a.url)
    out = Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")
    for sub in ("bilder", "eingabe"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for k in LAYOUTS:
        draw_layout(k).save(out / "eingabe" / f"{k}.png")
    kf = out / "key.json"
    old = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {}
    items, order = old.get("items", {}), list(old.get("order", []))
    base = len(order)

    def write_key():
        new = sorted(f for f in items if f not in order[:base])        # blind: mixed after the old ones
        random.Random(1711).shuffle(new)
        order[base:] = new
        kf.write_text(json.dumps({"items": items, "order": order, "seeds": list(a.seeds), "variants": VARIANT_NAME},
                                 indent=1, ensure_ascii=False), encoding="utf-8")

    failed, t_start, left = 0, time.time(), Left(len(js))
    for i, (fid, k, v, seed) in enumerate(js, 1):
        if fid in items:
            continue
        g = build_graph(k, v, seed)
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
        items[fid] = {"pass": v, "photo": k, "edit": list(LAYOUTS).index(k) + 1, "input": f"{k}.png",
                      "text": LAYOUTS[k][1], "seed": seed, "final_prompt": final,
                      "prompt_as_expected": final == (control_prompt(k) if v == "0" else builder_prompt(k, v)),
                      "size": list(im.size), "secs": round(time.time() - t0, 1)}
        write_key()
        print(f"{i}/{len(js)} {fid}: {items[fid]['secs']} s" + left(i), flush=True)
    write_key()
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"Next: python tests\\live_layout_ming_probe.py rate", flush=True)
    return failed


def _lme():
    """The blind rating and summary of live_minimax_edit.py, pointed at this round."""
    import live_minimax_edit as lme
    lme.BASE, lme.FAULTS, lme.PASS_NAME = BASE, FAULTS, VARIANT_NAME
    lme.SEED = "1234 und 5678"
    summarize = lme.summarize
    lme.summarize = lambda key, data: summarize(key, data).replace(
        "# MiniMax Edit Blindtest", "# Layout to Image Ming (LB4) Blindtest", 1)
    return lme


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        r = sub.add_parser(name)
        r.add_argument("--variants", nargs="+", default=list(VARIANTS), choices=list(VARIANTS))
        r.add_argument("--seeds", nargs="+", type=int, default=list(SEEDS))
        if name == "run":
            r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
            r.add_argument("--builder-check", action="store_true",
                           help="with --dry: run the builder alone (CPU, no model) and compare its prompt")
            r.add_argument("--into", help="resume in this folder")
            r.add_argument("--url", default=URL, help=f"the ComfyUI address (default {URL})")
    for name in ("rate", "summary"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        cmd_plan(a)
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    lme = _lme()
    (lme.cmd_rate if a.cmd == "rate" else lme.cmd_summary)(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
