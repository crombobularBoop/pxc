"""Manual check (not part of run_all.py): the GPU probe of Layout to Image (LB1, user 30.11.; docs/plan/layout-boxen.md,
answers 10A and P-A). Three layouts with MOSS Image (a poster with a title, a product photo with a label, two people in a
café with a neon sign), each twice: "with" the fields of the whole picture and the box tags (canvas, meta, tags), "without"
them; the same seed 1234: 3 x 2 = 6 pictures. Afterwards the user decides whether canvas, meta and tags stay in the window.
The round machinery (window request, bridge with the PhotoCraft simulator, the real ComfyUI, blind rating, summary) is the
one of live_minimax_edit.py; the "input" beside each result is the layout itself (the boxes on black, numbered, with
their words), so the rating sees whether the boxes were kept.

    python tests\\live_layout_probe.py plan
    python tests\\live_layout_probe.py run [--passes with without] [--into <folder>] [--dry] [--free] [--url http://<ip>:8188]
    python tests\\live_layout_probe.py rate [folder]      (blind: layout left, result right; good / bad, faults 1 to 6)
    python tests\\live_layout_probe.py summary [folder]

Round 2 (docs/tests/layout-felder-testplan.md, user 30.11.: 58 pictures, 2 seeds, pairs): one field at a time, the
information only in that field, the scene text neutral; part C canvas, M meta (the tags of the whole picture), K the box
tags; every picture with the field against the same layout and seed without it, rated as a blind pair:

    python tests\\live_layout_probe.py plan --part C M K [--seeds 1234 5678]
    python tests\\live_layout_probe.py run --part C M K [--seeds ...] [--into <folder>] [--dry] [--free] [--url ...]
    python tests\\live_layout_probe.py rate [folder]      (a round-2 folder: layout on top, A and B below; keys A / G / D / S,
                                                         part K also Q / P "feature visible" left / right)
    python tests\\live_layout_probe.py summary [folder]   (per field: with / without better, same; the rule's suggestion)

Output: data\\layout-probe\\<time>\\ (eingabe\\, bilder\\, key.json, bewertung.json, ergebnis.md).
"""
import argparse
import copy
import json
import random
import shutil
import socket
import sys
import time
from dataclasses import replace
from pathlib import Path

import live_minimax_edit as lme         # sets PCCOMFY_HOME (live_style_round) before the plugin is imported
from PIL import Image, ImageDraw, ImageFont

from pccomfy import layout as lay

FONT = lme.lsr.ROOT / "pccomfy" / "assets" / "fonts" / "Inter-Regular.ttf"


def box(x, y, w, h, kind, desc, text="", tags="", palette=()):
    b = lay.new_box(x, y, w, h, kind)
    b.update(desc=desc, text=text, tags=tags, palette=list(palette))
    return b


# key -> (canvas size, scene prompt, layout with every field; "without" drops canvas, meta and the tags)
LAYOUTS = {
    "poster": ((1024, 1536), "Vintage travel poster for a seaside town, flat illustration, warm sunset colours.",
               {"canvas": "single", "meta": "poster, illustration", "boxes": [
                   box(0.0, 0.0, 1.0, 0.66, "object", "sunset sky over a calm sea", tags="flat, graphic"),
                   box(0.6, 0.22, 0.2, 0.44, "object", "white lighthouse with red stripes", tags="flat, graphic"),
                   box(0.08, 0.72, 0.84, 0.12, "text", "big title letters", "PORTO AZZURRO", "bold, serif", ("#F4E1C1",)),
                   box(0.3, 0.86, 0.4, 0.06, "text", "small subtitle", "SUMMER 1962", "thin, serif")]}),
    "product": ((1024, 1024), "Studio product photo of a skincare bottle on a marble table, soft daylight.",
                {"canvas": "single", "meta": "photograph, product", "boxes": [
                    box(0.0, 0.65, 1.0, 0.35, "object", "white marble table top", tags="polished"),
                    box(0.38, 0.2, 0.24, 0.55, "object", "amber glass dropper bottle", tags="glossy, glass"),
                    box(0.41, 0.45, 0.18, 0.08, "text", "label on the bottle", "GLOW SERUM", "minimal, sans-serif"),
                    box(0.68, 0.5, 0.25, 0.25, "object", "green eucalyptus leaves", tags="fresh")]}),
    "cafe": ((1536, 864), "Photo of two friends talking in a café, natural window light.",
             {"canvas": "single", "meta": "photograph", "boxes": [
                 box(0.08, 0.15, 0.35, 0.85, "character", "young woman with curly red hair, green sweater, laughing",
                     tags="candid"),
                 box(0.57, 0.12, 0.35, 0.88, "character", "older man with grey beard, blue shirt, holding a coffee cup",
                     tags="candid"),
                 box(0.38, 0.04, 0.24, 0.12, "text", "neon sign on the wall", "CAFÉ LUNA", "neon, pink glow", ("#FF4FD8",)),
                 box(0.3, 0.72, 0.4, 0.28, "object", "wooden table with two cups", tags="warm wood")]}),
}
EDITS = [(n, k, LAYOUTS[k][1]) for n, k in enumerate(LAYOUTS, 1)]
PASSES = {"with": ("moss", {"fields": True}), "without": ("moss", {"fields": False})}
PASS_NAME = {"with": "MOSS, mit canvas/meta/tags", "without": "MOSS, ohne canvas/meta/tags"}
SECS = {"with": 40, "without": 40}
FAULTS = (
    ("1", "place", "Kästen nicht eingehalten (Lage, Größe)"),
    ("2", "text", "Schrift falsch oder fehlt"),
    ("3", "object", "Objekt oder Person falsch oder fehlt"),
    ("4", "artifact", "Bildfehler (Hände, Gesichter, Verzerrung)"),
    ("5", "scene", "Szene oder Stil passt nicht"),
    ("6", "collage", "wirkt zusammengestückelt"),
)


def layout_for(p: str, key: str) -> dict:
    full = copy.deepcopy(LAYOUTS[key][2])
    if not PASSES[p][1]["fields"]:
        full["canvas"], full["meta"] = "none", ""
        for b in full["boxes"]:
            b["tags"] = ""
    return full


def preview(key: str) -> Image.Image:
    size, _prompt, layout = LAYOUTS[key]
    return draw_layout(size, layout)


def draw_layout(size, layout: dict) -> Image.Image:
    """The layout as the Layout window draws it: black, neon outlines, the number and the words of each box."""
    im = Image.new("RGB", size, (0, 0, 0))
    d = ImageDraw.Draw(im)
    fnt = ImageFont.truetype(str(FONT), max(14, size[1] // 40))
    for i, b in enumerate(layout["boxes"]):
        col = (b.get("palette") or [None])[0] or lay.color(i)     # the box colour like the window (user 4.12.)
        x0, y0 = b["x"] * size[0], b["y"] * size[1]
        x1, y1 = x0 + b["w"] * size[0], y0 + b["h"] * size[1]
        d.rectangle((x0, y0, x1, y1), outline=col, width=4)
        what = f"“{b['text']}”" if b["type"] == "text" else b["desc"]
        lines, line = [], ""
        for word in f"{i + 1} {lay.TYPE_LABELS[b['type']]}: {what}".split():      # wrapped inside the box
            test = (line + " " + word).strip()
            if line and d.textlength(test, font=fnt) > x1 - x0 - 16:
                lines.append(line)
                line = word
            else:
                line = test
        lines.append(line)
        d.multiline_text((x0 + 8, y0 + 6), "\n".join(lines), fill=col, font=fnt, spacing=4)
    return im


def window_request(app, p: str, text: str):
    """The Request the window sends in Layout to Image with MOSS' start settings, the pass' layout, seed 1234."""
    key = next(k for _n, k, t in EDITS if t == text)
    app.v_model.set("moss")
    app.v_mode.set("layout")
    app._factory = True
    try:
        app._on_model()
        app._on_mode()
    finally:
        app._factory = False
    app._ly_layout = layout_for(p, key)
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", text)
    req = app._request()
    req.params = replace(req.params, seed=lme.SEED)
    return req


_COMFY = None


def check(p: str, req) -> list:
    """What a dry run checks: Text to image with the boxes, the writer off, the KJNodes builder in the graph with the pass'
    fields."""
    bad = []
    if req.mode != "txt2img" or not (req.box_layout or {}).get("boxes"):
        bad.append(f"mode {req.mode}, boxes {len((req.box_layout or {}).get('boxes') or [])}")
    if req.enhance:
        bad.append("the writer is on")
    graphs = getattr(_COMFY, "graphs", None)
    g = graphs[-1] if graphs else {}
    builders = [n for n in g.values() if isinstance(n, dict) and n.get("class_type") == "MossImagePromptBuilderKJ"]
    if len(builders) != 1:
        bad.append(f"{len(builders)} layout builders in the graph")
    elif bool(builders[0]["inputs"]["meta"]) != PASSES[p][1]["fields"]:
        bad.append("canvas/meta not as the pass wants")
    return bad


_summarize = lme.summarize


def setup():
    lme.BASE = lme.lsr.DATA / "layout-probe"
    lme.EDITS, lme.PASSES, lme.PASS_NAME, lme.SECS, lme.FAULTS = EDITS, PASSES, PASS_NAME, SECS, FAULTS
    lme.PHOTOS = {k: f"{k}.png" for k in LAYOUTS}
    lme.window_request, lme.check = window_request, check
    folder = lme.lsr.DATA / "layout-probe" / "layouts"

    def photo_sources(_folder):
        folder.mkdir(parents=True, exist_ok=True)
        out = {}
        for k in LAYOUTS:
            preview(k).save(folder / f"{k}.png")
            out[k] = folder / f"{k}.png"
        return out
    lme.photo_sources = photo_sources
    fake = lme.tr.FakeComfy

    class Remember(fake):           # the dry run's check reads the last graph sent
        def __init__(self, *a, **k):
            global _COMFY
            super().__init__(*a, **k)
            _COMFY = self
    lme.tr.FakeComfy = Remember


def summarize(key: dict, data: dict) -> str:
    return _summarize(key, data).replace("# MiniMax Edit Blindtest", "# Layout to Image (LB1) Blindtest", 1)


# ---------- round 2: one field at a time (docs/tests/layout-felder-testplan.md, user 30.11.: 58 pictures, 2 seeds, pairs)

SEEDS2 = (1234, 5678)
SECS2 = 25                    # MOSS 18 to 28 s per picture (30.11.)
PART_NAME = {"C": "Canvas", "M": "Bild-Tags (meta)", "K": "Kasten-Tags"}
FIELD_EN = {"C": "canvas", "M": "meta", "K": "tags"}
EMPTY = {"C": "none", "M": "", "K": ""}      # the value "without the field"


def _l(boxes, size, scene, values, feature=""):
    return {"size": size, "scene": scene, "boxes": boxes, "values": values, "feature": feature}


# part -> [layout]: the scene text is neutral, the information is only in the field under test; "values" maps a short
# variant name to the field's value (the empty value is the "without" of every pair)
ROUND2 = {
    "C": [
        _l([box(0.02, 0.02, 0.47, 0.47, "character", "a boy throws a red ball across a park lawn"),
            box(0.51, 0.02, 0.47, 0.47, "object", "a small brown dog runs after the red ball"),
            box(0.02, 0.51, 0.47, 0.47, "object", "the dog searches for the ball in tall grass"),
            box(0.51, 0.51, 0.47, 0.47, "character", "the dog brings the ball back to the happy boy"),
            box(0.56, 0.54, 0.2, 0.1, "text", "speech bubble", "GOOD BOY!")],
           (1536, 1024), "A boy and his dog playing with a red ball in a park.", {"panels": "multi_panel", "ohne": "none"}),
        _l([box(0.01, 0.02, 0.32, 0.96, "character", "a young woman laughing"),
            box(0.34, 0.02, 0.32, 0.96, "character", "the same young woman pulling a funny face"),
            box(0.67, 0.02, 0.32, 0.96, "character", "the same young woman blowing a kiss")],
           (1792, 768), "A young woman with short black hair in a yellow jacket.", {"panels": "multi_panel", "ohne": "none"}),
        _l([box(0.05, 0.03, 0.6, 0.35, "object", "a sandy beach with turquoise water"),
            box(0.45, 0.2, 0.5, 0.3, "object", "a plate of grilled fish with lemon"),
            box(0.05, 0.4, 0.45, 0.3, "object", "a white church with a blue dome"),
            box(0.42, 0.52, 0.53, 0.3, "character", "a family of four smiling on a small boat"),
            box(0.1, 0.78, 0.5, 0.19, "object", "a sunset over a harbour")],
           (1024, 1536), "Summer holiday on a Greek island.", {"collage": "collage", "ohne": "none"}),
        _l([box(0.06, 0.03, 0.88, 0.1, "text", "headline", "WILD NORWAY"),
            box(0.04, 0.15, 0.92, 0.5, "object", "a fjord with steep green cliffs and a red wooden cabin"),
            box(0.04, 0.68, 0.45, 0.28, "character", "a hiker with a backpack on a mountain ridge"),
            box(0.51, 0.68, 0.45, 0.28, "object", "a bowl of fresh blueberries")],
           (1024, 1536), "Norway in summer.", {"collage": "collage", "ohne": "none"}),
    ],
    "M": [
        _l([box(0.0, 0.25, 0.32, 0.6, "object", "a fruit stall with oranges and apples"),
            box(0.68, 0.25, 0.32, 0.6, "object", "a vegetable stall with tomatoes and peppers"),
            box(0.34, 0.3, 0.14, 0.65, "character", "an old woman with a shopping basket"),
            box(0.52, 0.3, 0.14, 0.65, "character", "a young man in an apron"),
            box(0.05, 0.08, 0.25, 0.1, "text", "sign above the fruit stall", "FRUTTA"),
            box(0.0, 0.0, 1.0, 0.22, "object", "striped awnings and a blue sky"),
            box(0.3, 0.85, 0.4, 0.15, "object", "cobblestones")],
           (1536, 1024), "A street market with fruit stalls and two people.",
           {"photo": "photograph", "watercolor": "watercolor illustration", "leer": ""}),
        _l([box(0.05, 0.45, 0.65, 0.4, "object", "a sofa"),
            box(0.25, 0.4, 0.2, 0.2, "object", "a cat sleeping on the sofa"),
            box(0.72, 0.1, 0.25, 0.5, "object", "a window with curtains"),
            box(0.8, 0.55, 0.15, 0.4, "object", "a floor lamp")],
           (1024, 1024), "A living room with a cat on a sofa.", {"3d": "3d render", "leer": ""}),
        _l([box(0.0, 0.15, 1.0, 0.45, "object", "snowy mountains"),
            box(0.0, 0.55, 1.0, 0.3, "object", "a calm lake reflecting the mountains"),
            box(0.1, 0.87, 0.8, 0.09, "text", "title", "ALPENSEE")],
           (1024, 1536), "A mountain landscape with a lake.", {"poster": "vintage poster", "leer": ""}),
        _l([box(0.15, 0.05, 0.7, 0.85, "character", "an old fisherman with a white beard and a knitted cap"),
            box(0.35, 0.7, 0.3, 0.07, "text", "name tag on his jacket", "HANS")],
           (1024, 1280), "Portrait of an old fisherman.", {"sw-film": "black and white film photo", "leer": ""}),
    ],
    "K": [
        _l([box(0.0, 0.7, 1.0, 0.1, "object", "a wooden shelf"),
            box(0.35, 0.25, 0.3, 0.47, "object", "a vase", tags="cracked porcelain, blue glaze"),
            box(0.7, 0.45, 0.2, 0.27, "object", "a stack of books")],
           (1024, 1024), "A vase on a wooden shelf.", {"tags": "", "ohne": ""}, "Risse im Porzellan, blaue Glasur"),
        _l([box(0.05, 0.05, 0.9, 0.9, "object", "a shop window with clothes on display"),
            box(0.3, 0.15, 0.4, 0.25, "text", "sign in the shop window", "SALE", tags="handwritten brush script, red")],
           (1536, 1024), "A shop window with a sign.", {"tags": "", "ohne": ""}, "rote Pinselschrift, von Hand"),
        _l([box(0.0, 0.6, 1.0, 0.4, "object", "a city street"),
            box(0.2, 0.35, 0.55, 0.45, "object", "a car", tags="matte black, chrome rims"),
            box(0.85, 0.05, 0.06, 0.75, "object", "a street lamp")],
           (1536, 864), "A car parked on a city street.", {"tags": "", "ohne": ""}, "mattschwarz, Chromfelgen"),
        _l([box(0.25, 0.1, 0.45, 0.88, "character", "a woman", tags="1920s fashion, pearl necklace"),
            box(0.72, 0.15, 0.25, 0.75, "object", "a wooden door")],
           (1024, 1536), "A woman standing in a hallway.", {"tags": "", "ohne": ""}, "1920er-Mode, Perlenkette"),
        _l([box(0.2, 0.3, 0.5, 0.6, "object", "an armchair", tags="green velvet"),
            box(0.75, 0.1, 0.15, 0.75, "object", "a reading lamp"),
            box(0.05, 0.8, 0.9, 0.2, "object", "a rug")],
           (1024, 1024), "A reading corner.", {"tags": "", "ohne": ""}, "grüner Samt"),
        _l([box(0.0, 0.2, 1.0, 0.8, "object", "a small diner building"),
            box(0.35, 0.25, 0.3, 0.14, "text", "sign above the door", "OPEN", tags="blue neon, flickering")],
           (1536, 1024), "A small diner at night.", {"tags": "", "ohne": ""}, "blaues Neon"),
    ],
}


def variant_layout(part: str, lt: dict, vname: str) -> dict:
    """The layout of one variant: the field under test at its value, the other two fields empty."""
    out = {"canvas": "none", "meta": "", "boxes": copy.deepcopy(lt["boxes"])}
    if part == "C":
        out["canvas"] = lt["values"][vname]
    elif part == "M":
        out["meta"] = lt["values"][vname]
    if part != "K" or vname == "ohne":
        for b in out["boxes"]:
            b["tags"] = ""
    return out


def is_empty(part: str, lt: dict, vname: str) -> bool:
    return lt["values"][vname] == EMPTY[part] if part != "K" else vname == "ohne"


def fid2(part: str, n: int, vname: str, seed: int) -> str:
    return f"{part}{n}-{vname}-s{seed}"


def jobs2(parts, seeds) -> list:
    """(fid, part, layout number, variant, seed) in run order."""
    return [(fid2(p, n, v, s), p, n, v, s) for p in parts for n, lt in enumerate(ROUND2[p], 1)
            for s in seeds for v in lt["values"]]


def pairs2(items: dict) -> list:
    """Every "with the field" picture against the empty one of the same layout and seed, sides at random (fixed per pair),
    in a mixed order; only pairs whose two pictures exist."""
    out = []
    for p, lts in ROUND2.items():
        for n, lt in enumerate(lts, 1):
            empty = next(v for v in lt["values"] if is_empty(p, lt, v))
            for s in sorted({it["seed"] for it in items.values()}):
                for v in lt["values"]:
                    w, wo = fid2(p, n, v, s), fid2(p, n, empty, s)
                    if v == empty or w not in items or wo not in items:
                        continue
                    pid = f"{p}{n}-{v}-s{s}"
                    sides = [w, wo]
                    random.Random(pid).shuffle(sides)
                    out.append({"id": pid, "part": p, "layout": n, "variant": v, "seed": s, "with": w, "without": wo,
                                "links": sides[0], "rechts": sides[1]})
    random.Random(1711).shuffle(out)
    return out


def question(pr: dict) -> str:
    lt = ROUND2[pr["part"]][pr["layout"] - 1]
    if pr["part"] == "C":
        return f"Canvas im Test: „{lt['values'][pr['variant']]}“. Sind die Panels oder die Collage sauber getrennt?"
    if pr["part"] == "M":
        return f"Stil im Test: „{lt['values'][pr['variant']]}“. Folgt der Stil dem Wort, ohne den Kästen zu schaden?"
    return f"Merkmal: „{lt['feature']}“. Ist es zu sehen?"


def cmd_plan2(a):
    js = jobs2(a.part, a.seeds)
    for p in a.part:
        n = sum(1 for j in js if j[1] == p)
        print(f"Teil {p} ({PART_NAME[p]}): {len(ROUND2[p])} Layouts, {n} Bilder")
    print(f"\n{len(js)} Bilder, Seeds {', '.join(map(str, a.seeds))}, etwa {len(js) * SECS2 / 60:.0f} min")


def check2(part: str, layout: dict, req) -> list:
    """What a dry run checks: Text to image with the boxes, the writer off, the builder with the variant's fields."""
    bad = []
    if req.mode != "txt2img" or len((req.box_layout or {}).get("boxes") or []) != len(layout["boxes"]):
        bad.append(f"mode {req.mode}, boxes {len((req.box_layout or {}).get('boxes') or [])}")
    if req.enhance:
        bad.append("the writer is on")
    g = _COMFY.graphs[-1] if getattr(_COMFY, "graphs", None) else {}
    builders = [n for n in g.values() if isinstance(n, dict) and n.get("class_type") == "MossImagePromptBuilderKJ"]
    if len(builders) != 1:
        return bad + [f"{len(builders)} layout builders in the graph"]
    ins = builders[0]["inputs"]
    if ins["canvas"] != layout["canvas"] or ins["meta"] != layout["meta"]:
        bad.append(f"canvas {ins['canvas']!r}, meta {ins['meta']!r}")
    want_tags = [b["tags"] for b in layout["boxes"] if b["tags"]]
    got_tags = [b.get("tags", "") for b in json.loads(ins["elements_data"]) if b.get("tags")]
    if got_tags != want_tags:
        bad.append(f"tags {got_tags}, wanted {want_tags}")
    return bad


def cmd_run2(a):
    js = jobs2(a.part, a.seeds)
    out = lme.BASE / ("dry-" + time.strftime("%Y%m%d-%H%M%S")) if a.dry else (
        Path(a.into) if a.into else lme.BASE / time.strftime("%Y%m%d-%H%M%S"))
    for sub in ("bilder", "eingabe", "xch"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    kf = out / "key.json"
    items = json.load(open(kf, encoding="utf-8"))["items"] if kf.exists() else {}
    pics = {}
    for p in a.part:
        for n, lt in enumerate(ROUND2[p], 1):
            name = f"{p}{n}.png"
            pics[(p, n)] = draw_layout(lt["size"], variant_layout(p, lt, next(iter(lt["values"]))))
            pics[(p, n)].save(out / "eingabe" / name)

    def write_key():
        json.dump({"round": 2, "items": items, "pairs": pairs2(items), "seeds": list(a.seeds)},
                  open(kf, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    if a.dry:
        comfy = lme.tr.FakeComfy()
    else:
        url = a.url or lme.cfgmod.load()["comfyui"]["url"]
        host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
        try:
            socket.create_connection((host, port), timeout=2).close()
        except OSError:
            sys.exit(f"ComfyUI is not running ({url}). Start it first.")
        comfy = lme.ComfyUI(url)
    app = lme.lsr.live_sketch.make_app("http://127.0.0.1:1" if a.dry else (a.url or lme.cfgmod.load()["comfyui"]["url"]))
    failed, t_start, left = 0, time.time(), lme.Left(len(js))
    for i, (fid, p, n, v, seed) in enumerate(js, 1):
        if fid in items:
            continue
        lt = ROUND2[p][n - 1]
        layout = variant_layout(p, lt, v)
        req = request2(app, layout, lt["scene"], seed)
        t0 = time.time()
        try:
            # an empty black document of the layout's size: the window takes its size from the open document
            im, _res = lme.run_one(comfy, req, Image.new("RGB", lt["size"]), out / "xch")
        except Exception as e:            # one failing run must not stop the round
            failed += 1
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        if a.dry:
            bad = check2(p, layout, req) + ([] if im.size == tuple(lt["size"]) else [f"result {im.size}"])
            failed += bool(bad)
            print(f"{i}/{len(js)} {fid}: canvas {layout['canvas']!r}, meta {layout['meta']!r}, "
                  f"{sum(1 for b in layout['boxes'] if b['tags'])} boxes with tags, {im.size[0]}x{im.size[1]}: "
                  + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
            continue
        im.save(out / "bilder" / f"{fid}.png")
        value = lt["feature"] if p == "K" and v != "ohne" else lt["values"][v]
        items[fid] = {"part": p, "layout": n, "variant": v, "value": value, "seed": seed,
                      "input": f"{p}{n}.png", "scene": lt["scene"], "secs": round(time.time() - t0, 1)}
        write_key()
        print(f"{i}/{len(js)} {fid}: {items[fid]['secs']} s" + left(i), flush=True)
        if a.free:
            lme.lsr.free_memory(comfy)
    app.root.destroy()
    if a.dry:
        shutil.rmtree(out, ignore_errors=True)       # a dry run leaves no folder behind
    else:
        write_key()
    print(f"\n{'DRY RUN' if a.dry else 'DONE'} in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed"
          + ("" if a.dry else f", in {out}\nNext: python tests\\live_layout_probe.py rate"), flush=True)
    return failed


def request2(app, layout: dict, scene: str, seed: int):
    """The Request the window sends in Layout to Image with MOSS' start settings, this layout and scene text."""
    app.v_model.set("moss")
    app.v_mode.set("layout")
    app._factory = True
    try:
        app._on_model()
        app._on_mode()
    finally:
        app._factory = False
    app._ly_layout = copy.deepcopy(layout)
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", scene)
    req = app._request()
    req.params = replace(req.params, seed=seed)
    return req


CHOICES = (("a", "links besser", "links"), ("g", "gleich", "gleich"), ("d", "rechts besser", "rechts"),
           ("s", "beide schlecht", "beide schlecht"))


def cmd_rate2(out: Path, key: dict):
    """One pair at a time: the layout on top, the two results below (sides at random); keys A / G / D / S, Q and P tick
    "feature visible" left / right (part K), the faults are ticked with the mouse."""
    import tkinter as tk
    from PIL import ImageTk
    pairs = key["pairs"]
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    root = tk.Tk()
    root.title("Layout to Image Runde 2: Paare bewerten (blind)")
    root.configure(bg="#282828")
    st = {"i": next((k for k, pr in enumerate(pairs) if not data.get(pr["id"], {}).get("wahl")), 0), "loading": False}
    choice, note = tk.StringVar(), tk.StringVar()
    feat = [tk.BooleanVar(), tk.BooleanVar()]
    faults = [{code: tk.BooleanVar() for _, code, _ in FAULTS} for _ in range(2)]
    bg, fg = "#282828", "#e6e6e6"
    top = tk.Label(root, bg=bg, fg=fg, font=("Segoe UI", 12, "bold"), wraplength=1800, justify="left")
    top.pack(pady=(6, 2))
    lay_lbl = tk.Label(root, bg=bg)
    lay_lbl.pack()
    row = tk.Frame(root, bg=bg)
    row.pack(pady=4)
    cols, pics, feat_cb = [], [], []
    for k, side in enumerate(("links", "rechts")):
        col = tk.Frame(row, bg=bg)
        col.pack(side="left", padx=10, anchor="n")
        lbl = tk.Label(col, bg=bg)
        lbl.pack()
        pics.append(lbl)
        cb = tk.Checkbutton(col, text=f"Merkmal sichtbar ({'Q' if k == 0 else 'P'})", variable=feat[k], bg=bg,
                            fg="#7bd389", selectcolor="#535353", activebackground=bg, font=("Segoe UI", 11),
                            command=lambda: save())
        feat_cb.append(cb)
        ff = tk.Frame(col, bg=bg)
        ff.pack()
        for j, (_d, code, text) in enumerate(FAULTS):
            tk.Checkbutton(ff, text=text, variable=faults[k][code], bg=bg, fg="#f0c674", selectcolor="#535353",
                           activebackground=bg, font=("Segoe UI", 9), command=lambda: save()
                           ).grid(row=j // 2, column=j % 2, sticky="w", padx=4)
        cols.append(col)
    side_f = tk.Frame(root, bg=bg)
    side_f.pack(pady=4)
    for keych, text, val in CHOICES:
        tk.Radiobutton(side_f, text=f"{text} ({keych.upper()})", variable=choice, value=val, fg=fg, bg=bg,
                       selectcolor="#535353", activebackground=bg, font=("Segoe UI", 11),
                       command=lambda: save()).pack(side="left", padx=10)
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
        status.configure(text=f"bewertet: {sum(1 for pr in pairs if data.get(pr['id'], {}).get('wahl'))}/{len(pairs)}"
                              f"  ·  gespeichert in {fout}")

    def thumb(path, w, h):
        im = Image.open(path).convert("RGB")
        im.thumbnail((w, h))
        return ImageTk.PhotoImage(im)

    def show():
        pr = pairs[st["i"]]
        lt = ROUND2[pr["part"]][pr["layout"] - 1]
        top.configure(text=f"Paar {st['i'] + 1}/{len(pairs)}  ·  Teil {pr['part']} ({PART_NAME[pr['part']]}), "
                           f"Layout {pr['layout']}  ·  Szene: {lt['scene']}\n{question(pr)}")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        lay_h = sh * 13 // 50          # the layout on top, 30 % larger than a fifth of the screen (user 30.11.: to read it)
        st["photos"] = [thumb(out / "eingabe" / f"{pr['part']}{pr['layout']}.png", sw * 13 // 30, lay_h)]
        lay_lbl.configure(image=st["photos"][0])
        for lbl, fid in zip(pics, (pr["links"], pr["rechts"])):
            ph = thumb(out / "bilder" / f"{fid}.png", (sw - 80) // 2, sh - lay_h - 330)
            st["photos"].append(ph)
            lbl.configure(image=ph)
        for cb in feat_cb:
            if pr["part"] == "K":
                cb.pack(before=cb.master.winfo_children()[-1])
            else:
                cb.pack_forget()
        st["loading"] = True
        rec = data.get(pr["id"], {})
        choice.set(rec.get("wahl", ""))
        note.set(rec.get("notiz", ""))
        for k, fid in enumerate((pr["links"], pr["rechts"])):
            feat[k].set(fid in rec.get("merkmal", []))
            for code, var in faults[k].items():
                var.set(code in rec.get("fehler", {}).get(fid, []))
        st["loading"] = False
        count()

    def save():
        if st["loading"]:
            return
        pr = pairs[st["i"]]
        sides = (pr["links"], pr["rechts"])
        data[pr["id"]] = {"links": sides[0], "rechts": sides[1], "wahl": choice.get(), "notiz": note.get().strip(),
                          "merkmal": [fid for k, fid in enumerate(sides) if feat[k].get()],
                          "fehler": {fid: [c for _, c, _ in FAULTS if faults[k][c].get()] for k, fid in enumerate(sides)}}
        fout.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        count()

    def go(step):
        st["i"] = max(0, min(len(pairs) - 1, st["i"] + step))
        show()

    def key_press(e):
        if root.focus_get() is ent:
            return
        c = e.char.lower()
        if c in {k for k, _, _ in CHOICES}:
            choice.set(next(v for k, _, v in CHOICES if k == c))
            save()
            root.after(250, lambda: go(1))
        elif c in ("q", "p") and pairs[st["i"]]["part"] == "K":
            var = feat[0 if c == "q" else 1]
            var.set(not var.get())
            save()
        elif e.keysym in ("Right", "Left"):
            go(1 if e.keysym == "Right" else -1)

    note.trace_add("write", lambda *x: save())
    root.bind("<Key>", key_press)
    root.bind("<Button-1>", lambda e: root.focus_set() if e.widget in pics else None)
    root.state("zoomed")
    show()
    root.mainloop()


def summarize2(key: dict, data: dict) -> str:
    """Per field: how often the picture with the field won, lost or tied (and, part K, showed the feature), per layout
    too, and the faults with and without; then the rule of the test plan as a suggestion."""
    items, pairs = key["items"], key["pairs"]
    lines = [f"# Layout to Image (LB1) Runde 2 {key.get('folder', '')}".rstrip(), "",
             f"Bewertet: {sum(1 for pr in pairs if data.get(pr['id'], {}).get('wahl'))} von {len(pairs)} Paaren "
             f"(blind, Seiten zufällig, Seeds {', '.join(map(str, key.get('seeds', [])))})", ""]
    for part in ROUND2:
        prs = [pr for pr in pairs if pr["part"] == part and data.get(pr["id"], {}).get("wahl")]
        if not prs:
            continue
        rows, tot, feat, faults = {}, [0, 0, 0, 0], [0, 0], {}
        for pr in prs:
            rec = data[pr["id"]]
            w = rec["wahl"]
            col = 3 if w == "beide schlecht" else 2 if w == "gleich" else 0 if rec[w] == pr["with"] else 1
            r = rows.setdefault(f"{pr['layout']} · {items[pr['with']]['value']}", [0, 0, 0, 0, 0, 0])
            r[col] += 1
            tot[col] += 1
            for k, fid in enumerate((pr["with"], pr["without"])):
                if fid in rec.get("merkmal", []):
                    feat[k] += 1
                    r[4 + k] += 1
                for c in rec.get("fehler", {}).get(fid, []):
                    faults[(c, k)] = faults.get((c, k), 0) + 1
        f = FIELD_EN[part]
        lines += [f"## Teil {part}: {PART_NAME[part]} ({len(prs)} Paare)", "",
                  f"| Layout · Wert | mit {f} besser | ohne besser | gleich | beide schlecht |"
                  + (" Merkmal mit | Merkmal ohne |" if part == "K" else ""),
                  "|---|---|---|---|---|" + ("---|---|" if part == "K" else "")]
        for name, r in sorted(rows.items()):
            lines.append(f"| {name} | {r[0]} | {r[1]} | {r[2]} | {r[3]} |" + (f" {r[4]} | {r[5]} |" if part == "K" else ""))
        lines.append(f"| **zusammen** | **{tot[0]}** | **{tot[1]}** | **{tot[2]}** | **{tot[3]}** |"
                     + (f" **{feat[0]}** | **{feat[1]}** |" if part == "K" else ""))
        if faults:
            names = {c: t for _, c, t in FAULTS}
            lines += ["", "| Fehler | mit | ohne |", "|---|---|---|"]
            lines += [f"| {names[c]} | {faults.get((c, 0), 0)} | {faults.get((c, 1), 0)} |"
                      for c in dict.fromkeys(c for c, _k in faults)]
        hits = feat[0] - feat[1] if part == "K" else tot[0]
        # "the boxes get worse": more "boxes not kept" faults with the field; in C and M also "without" wins more often
        # (in K the pair choice is taste, the feature column answers the question)
        worse = faults.get(("place", 0), 0) > faults.get(("place", 1), 0) or (part != "K" and tot[1] > tot[0])
        verdict = ("behalten" if hits * 2 >= len(prs) and not worse else
                   "raus" if hits <= 0 or worse else "behalten, aber eingeklappt (selten, aber deutlich)")
        lines += ["", f"Vorschlag nach der Regel im Testplan: **{verdict}** "
                  f"({'Merkmal mit minus ohne' if part == 'K' else 'mit besser'} {hits} von {len(prs)}; "
                  f"ohne besser {tot[1]}). Entscheidung bei dir.", ""]
    notes = [(pr, data[pr["id"]]["notiz"]) for pr in pairs if data.get(pr["id"], {}).get("notiz")]
    if notes:
        lines += ["## Notizen", ""] + [f"- {pr['part']}{pr['layout']} {items[pr['with']]['value'] or '–'} "
                                       f"(Seed {pr['seed']}): {n}" for pr, n in notes]
    return "\n".join(lines) + "\n"


def round2_folder(argv: list) -> tuple[Path, dict] | None:
    """The folder that `rate` / `summary` would open, when it holds a round 2 (else None: round 1 as before)."""
    folder = next((x for x in argv[2:] if not x.startswith("-")), None)
    out = lme.latest(folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))
    return (out, key) if key.get("round") == 2 else None


def main2(argv: list):
    ap = argparse.ArgumentParser(description="Layout to Image, round 2 (one field at a time, pairs)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        r = sub.add_parser(name)
        r.add_argument("--part", nargs="+", default=list(ROUND2), choices=list(ROUND2))
        r.add_argument("--seeds", nargs="+", type=int, default=list(SEEDS2))
        if name == "run":
            r.add_argument("--into", help="resume in this folder")
            r.add_argument("--dry", action="store_true", help="the whole bridge against a fake ComfyUI, no GPU")
            r.add_argument("--free", action="store_true", help="ask ComfyUI to free memory after every run")
            r.add_argument("--url", help="the ComfyUI address (default: config of PCCOMFY_HOME)")
    a = ap.parse_args(argv[1:])
    if a.cmd == "plan":
        cmd_plan2(a)
        return 0
    return 1 if cmd_run2(a) else 0


def main():
    setup()
    if len(sys.argv) > 1 and sys.argv[1] in ("plan", "run") and "--part" in sys.argv:
        sys.exit(main2(sys.argv))
    if len(sys.argv) > 1 and sys.argv[1] in ("rate", "summary"):
        found = round2_folder(sys.argv)
        if found:
            out, key = found
            if sys.argv[1] == "rate":
                cmd_rate2(out, key)
            else:
                key["folder"] = out.name
                data = json.loads((out / "bewertung.json").read_text(encoding="utf-8")) \
                    if (out / "bewertung.json").exists() else {}
                text = summarize2(key, data)
                (out / "ergebnis.md").write_text(text, encoding="utf-8")
                print(text)
            return
    lme.summarize = summarize
    if len(sys.argv) > 1 and sys.argv[1] in ("plan", "run") and "--passes" not in sys.argv:
        sys.argv += ["--passes", *PASSES]
    lme.main()


if __name__ == "__main__":
    main()
