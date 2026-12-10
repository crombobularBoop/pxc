r"""Manual check (not part of run_all.py): edges and shift of Fill and Remove (docs/plan/kanten-versatz.md, user 7.12.).

Remove and Fill with a prompt with Qwen, Flux 2, Flux 3 and Fibo, Fill without a prompt with Flux 3, at three places
(sky against a mountain, straight lines, a meadow): 27 pictures. Each raw result is put into the photo up to three ways,
without another run:  A as today,  B with the model's shift and tone taken back,  C as B, opaque over the selection with a
short soft edge outside it (not for Fill with a prompt of Qwen, Flux 2 and Fibo: the mask round of 30.10. chose theirs).
A way that gives the same picture as the one before it is left out. `rebuild` makes the ways again from the raw results.

    python tests\live_edges.py run --photos data\lp6\fotos-lp14 --images "<2MP folder>" [--url <PC C>] [--dry]
    python tests\live_edges.py rebuild <folder> --photos ... --images ...
    python tests\live_edges.py rebuild <folder> ... --was 10 --only qwen-remove-K,...      today's Edge feather against 10 %
    python tests\live_minimax_fill_multi.py webrate <folder> --port 8775      blind rating
    python tests\live_edges.py open --round 2 --photos "<2MP folder>"   then grab --round 2, run --own --round 2 (test 1B, 7.12.)
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
import live_minimax_fill_multi as mm  # noqa: E402
import test_reference_mode as T  # noqa: E402
from pccomfy import bridge, config as cfgmod, fillmask, imaging  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
BASE = Path(__file__).resolve().parent.parent / "data" / "edges"
SEED = 11
MODELS = ("qwen", "flux2", "flux3", "fibo")
WAYS = {"A": "wie heute", "B": "Versatz und Helligkeit ausgeglichen", "C": "wie B, kurze weiche Kante außen", "D": "Edge feather wie früher",
        "C4": "Kante außen 4 % (Qwen, Flux 3, Fibo mit Ausgleich)", "C8": "Kante außen 8 % (Qwen, Flux 3, Fibo mit Ausgleich)"}
# id, label, folder ("photos" / "images"), start of the file name, then per function: box as shares of the photo, text
PLACES = (
    ("K", "Berg gegen Himmel", "photos", "high-mountains",
     {"fill": ((.28, .10, .46, .36), "a hot air balloon flying in front of the mountains"),
      "remove": ((.50, .09, .73, .36), "mountain peak")}),
    ("L", "gerade Linien", "images", "09_",
     {"fill": ((.76, .55, .92, .85), "a green potted plant standing on the floor"),
      "remove": ((.225, .335, .335, .44), "coffee cup and phone")}),
    ("W", "Wiese", "photos", "herd-cows",
     {"fill": ((.10, .70, .26, .90), "a brown horse grazing"),
      "remove": ((.615, .765, .71, .90), "cow")}),
)

# his own selections for Remove (user 7.12.): id, start of the file name in the photo folder, German label, what to remove
OWN = (
    ("1", "fiave-italy", "Grosser-Baum", "tree"),
    ("2", "aegean-sea", "Grosse-Kiefer", "pine tree"),
    ("3", "young-people-skateboarding", "Skater-mit-Brett", "skateboarder"),
    ("4", "smiling-woman", "Pfeffermuehle", "pepper mill"),
    ("5", "student-learns", "Student-mit-Laptop", "student with laptop"),
    ("6", "man-sportswear", "Laeufer-mit-Schatten", "running man and his shadow"),
    ("7", "clean-empty-library", "Vorderer-Sessel", "front armchair"),
    ("8", "herd-cows", "Kuh-ganz-rechts", "cow"),
)
# round 2 (user 7.12., PC A, test 1B): new photos, what to mark is in the file name; ways A, C4, C8 (Flux 2 without the
# shift and tone taken back: it barely moves and the tone fix made it darker, kanten-versatz.md "Verfeinert")
OWN2 = (
    ("1", "01_", "Katze", "cat"),
    ("2", "02_", "Fackelturm", "flare stack tower"),
    ("3", "03_", "Stativlampe-hinten", "tripod lamp"),
    ("4", "04_", "Buch-rechts", "book"),
    ("5", "05_", "Braune-Ziege", "brown goat"),
    ("6", "06_", "Mann-mit-Brille", "man with glasses"),
    ("7", "07_", "Roboter-in-der-Hand", "small robot"),
    ("8", "08_", "Mann-im-roten-Pulli-hinten", "man in red sweater"),
    ("9", "09_", "Buecherstapel", "stack of books"),
    ("10", "10_", "Dicker-Stamm-Mitte", "tree trunk"),
    ("11", "11_", "Lkw-hinten-rechts", "dump truck"),
)
PREFIX = "kante-"
OWN_DIR = BASE / "eigene"
# round 3 (user 7.12.: "noch einen lauf mit kleinen markierungen"): the same photos, small things, ways as round 2
OWN3 = (
    ("1", "01_", "Bluete-links-oben", "flower"),
    ("2", "02_", "Flamme-oben", "flame"),
    ("3", "03_", "Rote-Lampe-an-der-Wand", "red lamp"),
    ("4", "04_", "Bleistift", "pencil"),
    ("5", "05_", "Schuh-des-Jungen", "shoe"),
    ("6", "06_", "Brille", "glasses"),
    ("7", "07_", "Ring-am-Finger", "ring"),
    ("8", "08_", "Leerer-Klappstuhl-vorne", "folding chair"),
    ("9", "09_", "Kaffeebecher", "coffee cup"),
    ("10", "10_", "Junger-Baum-links", "young tree"),
    ("11", "11_", "Kleiner-Stein-rechts", "stone"),
)
ROUNDS = {2: {"own": OWN2, "prefix": "kante2-", "dir": BASE / "eigene2"},
          3: {"own": OWN3, "prefix": "kante3-", "dir": BASE / "eigene3"}}
ROUND2 = ROUNDS[2]


def own_set(a) -> tuple:
    """(the list, the document prefix, the folder of his selections) of round 1 or round 2."""
    r = ROUNDS.get(getattr(a, "round", 1))
    if r:
        return r["own"], r["prefix"], r["dir"]
    return OWN, PREFIX, OWN_DIR


def cmd_open(a):
    """Each photo of OWN as a copy in PhotoCraft, named after what to mark: kante-1_Grosser-Baum.png ..."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    own, prefix, _dir = own_set(a)
    have = [str(d.get("name", "")) for d in pc.session().get("documents", [])]
    for cid, start, label, _text in own:
        name = f"{prefix}{cid}_{label}.png"
        if name in have:
            print(f"{name}: already open", flush=True)
            continue
        with Image.open(next(f for f in sorted(Path(a.photos).glob(start + "*")) if f.is_file())) as im:
            pic = im.convert("RGB")
        if max(pic.size) > 3000:
            pic.thumbnail((3000, 3000), Image.LANCZOS)
        pic.save(exchange / name)
        pc.open(name)
        print(f"{name}: {pic.size}", flush=True)


def cmd_grab(a):
    """His selections of the open kante-* documents, with the photo as it was opened, into data/edges/eigene."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    br = bridge.Bridge(pc, None, exchange)
    _own, prefix, own_dir = own_set(a)
    own_dir.mkdir(parents=True, exist_ok=True)
    for d in pc.session().get("documents", []):
        name = str(d.get("name", ""))
        if not name.startswith(prefix):
            continue
        cid = name[len(prefix):].split("_")[0]
        pc.activate(d.get("index"))
        try:
            _src, mask = br._export(d.get("index"), f"grab-{cid}", need_mask=True)
        except Exception as e:      # noqa: BLE001  PhotoCraft says "no selection": report it, go on with the others
            print(f"{cid}: no selection ({str(e)[-60:]})", flush=True)
            continue
        finally:
            br._cleanup()
        share = float((np.asarray(mask) > 127).mean())
        with Image.open(exchange / name) as im:
            pic = im.convert("RGB")
        if not 0 < share < 0.95 or mask.size != pic.size:
            print(f"{cid}: no usable selection ({100 * share:.1f} %, {mask.size} against {pic.size})", flush=True)
            continue
        soft = imaging.is_soft(mask)
        mask.save(own_dir / f"{cid}.png")
        pic.save(own_dir / f"{cid}-foto.png")
        print(f"{cid}: {name}, {100 * share:.1f} %, box {mask.getbbox()}{', SOFT' if soft else ''}", flush=True)


def cmd_save(a):
    """Every open document with a selection into a folder he names (user 7.12.: his own hires photos): the photo file as it is,
    `NN <name>.<ext>`, the selection as `masken/NN.png`. He then writes what to remove into the name ("03 car.jpg")."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    br = bridge.Bridge(pc, None, exchange)
    src_dir, out = Path(a.photos), Path(a.to)
    (out / "masken").mkdir(parents=True, exist_ok=True)
    n = 0
    for d in pc.session().get("documents", []):
        name = str(d.get("name", ""))
        src = src_dir / name
        if not src.is_file():
            print(f"{name}: not in {src_dir}, left out", flush=True)
            continue
        pc.activate(d.get("index"))
        try:
            _pic, mask = br._export(d.get("index"), f"save-{n}", need_mask=True)
        except Exception as e:      # noqa: BLE001  no selection: report it, go on
            print(f"{name}: no selection ({str(e)[-60:]})", flush=True)
            continue
        finally:
            br._cleanup()
        with Image.open(src) as im:
            size = im.size
        share = float((np.asarray(mask) > 127).mean())
        if mask.size != size or not 0 < share < 0.95:
            print(f"{name}: no usable selection ({100 * share:.2f} %, {mask.size} against {size})", flush=True)
            continue
        n += 1
        shutil.copy2(src, out / f"{n:02d} {src.stem}{src.suffix}")
        mask.save(out / "masken" / f"{n:02d}.png")
        print(f"{n:02d} {name}: {size[0]}x{size[1]}, {100 * share:.2f} %, box {mask.getbbox()}{', SOFT' if imaging.is_soft(mask) else ''}",
              flush=True)
    print(f"{n} saved in {out}", flush=True)


def folder_set(folder: Path) -> dict:
    """{nr: (label, photo, {"remove": (hard selection, what to remove)})} from a folder of cmd_save, the text from the name."""
    data = {}
    for f in sorted(folder.iterdir()):
        if not f.is_file() or not f.name[:2].isdigit():
            continue
        nr, text = f.name[:2], f.stem[3:].strip()
        if " - " in text:           # he kept the photo's name and added " - what to remove" (7.12.)
            text = text.rsplit(" - ", 1)[1].strip()
        with Image.open(f) as p, Image.open(folder / "masken" / f"{nr}.png") as m:
            data[nr] = (text, p.convert("RGB"), {"remove": (imaging.hard(m), text)})
    return data


class Keep(bridge.Bridge):
    """Keeps the raw result and what goes into PhotoCraft; `given`: a raw result to place instead of a run."""
    given = None

    def process_image(self, *a, **k):
        return copy.copy(self.given) if self.given is not None else super().process_image(*a, **k)

    def _place(self, req, p, out, *a, **k):
        self.kept, self.kept_req = out, req
        return super()._place(req, p, out, *a, **k)

    def _import(self, orig, im, region, mode, *a, **k):
        self.put = (im.convert("RGB"), region, k.get("layer_mask"), k.get("density"))
        return super()._import(orig, im, region, mode, *a, **k)


def place(comfy, req, pic, sel, given=None) -> Keep:
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="edges-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    br = Keep(pc, comfy, tmp)
    br.given = given
    try:
        br.run(copy.deepcopy(req))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return br


def merged(pic, im, region, mask, density) -> Image.Image:
    """The photo with the layer on it: the mask at its density in PhotoCraft (0 % = the mask does nothing)."""
    out = pic.copy()
    if mask is None:
        out.paste(im, (region.x, region.y))
        return out
    m = mask.convert("L")
    if density is not None:
        m = m.point(lambda v: round(255 - (255 - v) * density / 100))
    out.paste(im, (region.x, region.y), m)
    return out


def request(app, model: str, kind: str, text: str):
    req = mm.window_request(app, model, "remove" if kind == "remove" else "inpaint")
    req.variants, req.choose, req.loras = 1, False, []
    if kind == "remove":
        req.remove_target, req.remove_tries = text, 1
    req.params = replace(req.params, prompt="" if kind == "empty" else text, seed=SEED, batch=1)
    return req


def ways(comfy, req, pic, sel, first: Keep) -> tuple[dict, dict]:
    """{way: the photo with the result}, and the measurement of the shift."""
    out = first.kept
    job = out.job
    raw = out.results[0][1][0].convert("RGB")
    new = job.mask.crop(job.region.pil())
    fit = imaging.drift_fit(raw, out.crop_plain, new)
    tone = imaging.tone_offset(raw, out.crop_plain, new)
    pics = {"A": merged(pic, *first.put)}
    put, fixed = first.put, raw
    if fit["state"] == "moved":
        fixed = imaging.undo_drift(fixed, (fit["cx"], fit["cy"]), raw.size)
    if tone is not None and np.abs(tone).max() >= 1.5:
        fixed = imaging.add_tone(fixed, tone)
    if fixed is not raw:
        put = place(comfy, req, pic, sel, replace(out, results=[(out.results[0][0], [fixed])])).put
        pics["B"] = merged(pic, *put)
    im, region, _mask, _density = put
    if req.remove_target or first.kept.job.blend or first.kept.job.fill_box:
        edge = bridge.flat_layer_mask(first.kept_req, sel, region, imaging.mask_bbox(sel))
        c = merged(pic, im, region, edge, None)
        last, cut = pics.get("B", pics["A"]), region.pil()
        if float(np.abs(np.asarray(c.crop(cut), float) - np.asarray(last.crop(cut), float)).mean()) > 0.1:
            pics["C"] = c
    info = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in fit.items() if k not in ("cx", "cy")}
    if "cx" in fit:
        info["move"] = [round(float(v), 5) for v in (*fit["cx"], *fit["cy"])]
    info["tone"] = None if tone is None else [round(float(v), 1) for v in tone]
    return pics, info


def ways2(comfy, req, pic, sel, first: Keep, model: str) -> tuple[dict, dict]:
    """Round 2: A as today; C4 and C8 opaque over the selection with a soft edge of 4 or 8 % outside it, from the raw result
    with the shift and tone taken back (not for Flux 2)."""
    out = first.kept
    raw = out.results[0][1][0].convert("RGB")
    new = out.job.mask.crop(out.job.region.pil())
    fit = imaging.drift_fit(raw, out.crop_plain, new)
    tone = imaging.tone_offset(raw, out.crop_plain, new)
    pics, put, fixed = {"A": merged(pic, *first.put)}, first.put, raw
    if model != "flux2":
        if fit["state"] == "moved":
            fixed = imaging.undo_drift(fixed, (fit["cx"], fit["cy"]), raw.size)
        if tone is not None and np.abs(tone).max() >= 1.5:
            fixed = imaging.add_tone(fixed, tone)
        if fixed is not raw:
            put = place(comfy, req, pic, sel, replace(out, results=[(out.results[0][0], [fixed])])).put
    im, region, _mask, _density = put
    for way, pct in (("C4", 4.0), ("C8", 8.0)):
        edge = bridge.flat_layer_mask(replace(first.kept_req, feather_pct=pct), sel, region, imaging.mask_bbox(sel))
        pics[way] = merged(pic, im, region, edge, None)
    info = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in fit.items() if k not in ("cx", "cy")}
    info["tone"] = None if tone is None else [round(float(v), 1) for v in tone]
    info["fixed"] = fixed is not raw
    return pics, info


def cmd_run(a):
    url = a.url or cfgmod.load()["comfyui"]["url"]
    old = Path(a.folder) if a.cmd == "rebuild" else None
    if old or a.dry:
        comfy, url = T.FakeComfy(), "http://127.0.0.1:1"
    else:
        from live_expand_remote import Timed
        comfy = Timed(url)
    app = mm.base.make_app(url)
    out = BASE / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S") + ("-neu" if old else ""))
    for sub in ("bilder", "eingabe", "roh", "voll", "voll-orig"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    data = folder_set(Path(a.dir)) if a.dir else {}
    own, _prefix, own_dir = own_set(a)
    for cid, _start, label, text in (own if a.own and not a.dir else ()):
        with Image.open(own_dir / f"{cid}-foto.png") as p, Image.open(own_dir / f"{cid}.png") as m:
            data[cid] = (label, p.convert("RGB"), {"remove": (imaging.hard(m), text)})   # a soft selection would hide Edge feather
    for cid, label, where, start, kinds in (() if a.own else PLACES):
        f = next(Path(a.photos if where == "photos" else a.images).glob(start + "*"))
        pic = Image.open(f).convert("RGB")
        if pic.width > 3000:
            pic = pic.resize((3000, round(pic.height * 3000 / pic.width)), Image.LANCZOS)
        sels = {}
        for kind, (b, text) in kinds.items():
            sel = Image.new("L", pic.size, 0)
            sel.paste(255, tuple(round(v * s) for v, s in zip(b, pic.size * 2)))
            sels[kind] = (sel, text)
        sels["empty"] = (sels["remove"][0], "(leeres Feld)")
        data[cid] = (label, pic, sels)
    jobs = [(m, k, c) for m in MODELS for k in (("remove",) if a.own else ("remove", "fill") + (("empty",) if m == "flux3" else ())) for c in data]
    if a.only:
        jobs = [j for j in jobs if "-".join(j) in a.only.split(",")]
    items, order, report = {}, [], []
    times = {r["name"]: r["secs"] for r in json.loads((old / "versatz.json").read_text(encoding="utf-8"))} if old else {}
    rnd = random.Random(712)
    try:
        for i, (model, kind, cid) in enumerate(jobs, 1):
            label, pic, sels = data[cid]
            sel, text = sels[kind]
            name, t0 = f"{model}-{kind}-{cid}", time.time()
            try:
                req = request(app, model, kind, text)
                first = place(comfy, req, pic, sel)
                if old:
                    with Image.open(old / "roh" / f"{name}.png") as r:
                        given = replace(first.kept, results=[("", [r.convert("RGB")])])
                    first = place(comfy, req, pic, sel, given)
                    secs0 = times.get(name, 0)
                secs = secs0 if old else round(time.time() - t0)
                first.kept.results[0][1][0].convert("RGB").save(out / "roh" / f"{name}.png")
                pics, info = ways2(comfy, req, pic, sel, first, model) if a.round in ROUNDS else ways(comfy, req, pic, sel, first)
                if a.was is not None:       # another Edge feather against today's: D the old one; B looked like A (7.12.)
                    before = replace(req, feather_pct=a.was)
                    print(f"   {name}: Edge feather {req.feather_pct} against {a.was}", flush=True)
                    pics.pop("B", None)
                    pics["D"] = merged(pic, *place(comfy, before, pic, sel, replace(first.kept)).put)
            except Exception as e:      # noqa: BLE001  one failed picture must not stop the round
                print(f"{i}/{len(jobs)} {name} FAILED: {type(e).__name__}: {e}", flush=True)
                continue
            region = first.kept.job.region
            view = imaging.grow_box(imaging.Box(region.x, region.y, region.w, region.h), pic.size, 0.1).pil()
            inp = f"{kind}-{cid}-{model}.jpg"
            mm.outlined(pic, sel).crop(view).save(out / "eingabe" / inp, quality=92)
            def whole(im, name):          # the whole picture (V in the rating page)
                im = im.copy()
                im.thumbnail((2400, 2400), Image.LANCZOS)
                im.save(out / name, quality=90)
            whole(pic, f"voll-orig/{Path(inp).stem}.jpg")
            fids = []
            for way, im in pics.items():
                # (the file name is in the rating page: no model, no way in it)
                fid = f"{i:02d}{rnd.randrange(1000, 9999)}"
                im.crop(view).save(out / "bilder" / f"{fid}.png")
                whole(im, f"voll/{fid}.jpg")
                items[fid] = {"variant": way, "case": f"{kind}-{cid}", "model": model, "name": name, "seed": SEED, "secs": secs,
                              "size": f"{sel.getbbox()}", "gen": list(first.kept.job.size), "drift": info, "input": inp,
                              "text": f"Bild {i}: {'Remove' if kind == 'remove' else 'Fill'}: {text} ({label})"}
                fids.append(fid)
            rnd.shuffle(fids)
            order.append(fids)
            report.append(dict(name=name, secs=secs, **info))
            shown = [f for g in order for f in g]           # the ways of one result one after the other, in random order
            (out / "key.json").write_text(json.dumps({"items": items, "order": shown, "names": WAYS}, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
            (out / "versatz.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            print(f"{i}/{len(jobs)} {name}: crop {region.w}x{region.h}, gen {first.kept.job.size}, ways {''.join(pics)}, {info}, {secs} s", flush=True)
        print(f"\nDONE: {len(order)} of {len(jobs)} results, {len(items)} pictures in {out}", flush=True)
    finally:
        app.root.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("run", "rebuild"):
        s = sub.add_parser(cmd)
        if cmd == "rebuild":
            s.add_argument("folder", help="a finished round")
        s.add_argument("--own", action="store_true", help="Remove on his own selections (open, grab)")
        s.add_argument("--round", type=int, default=1, choices=(1, 2, 3), help="2, 3: the photos of OWN2, OWN3, ways A, C4, C8")
        s.add_argument("--dir", default="", help="with --own --round 2: the photos of a folder of `save` instead of OWN2")
        s.add_argument("--photos", default="", help="the folder with the landscape photos")
        s.add_argument("--images", default="", help="the folder with the photos 01_ ... 11_")
        s.add_argument("--url", default="", help="ComfyUI (default: the plugin's)")
        s.add_argument("--only", default="", help="model-kind-place, several with commas")
        s.add_argument("--was", type=float, default=None, help="Edge feather to compare with today's start value (way D)")
        s.add_argument("--dry", action="store_true", help="against a fake ComfyUI, nothing queued")
        s.set_defaults(fn=cmd_run)
    s = sub.add_parser("open", help="the photos of OWN (or OWN2) in PhotoCraft, for his own selections")
    s.add_argument("--photos", required=True)
    s.add_argument("--round", type=int, default=1, choices=(1, 2, 3))
    s.set_defaults(fn=cmd_open)
    s = sub.add_parser("save", help="every open document with its selection into a folder (his own photos)")
    s.add_argument("--photos", required=True, help="the folder the open photos come from")
    s.add_argument("--to", required=True, help="the new folder")
    s.set_defaults(fn=cmd_save)
    s = sub.add_parser("grab", help="his selections of the open documents")
    s.add_argument("--round", type=int, default=1, choices=(1, 2, 3))
    s.set_defaults(fn=cmd_grab)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
