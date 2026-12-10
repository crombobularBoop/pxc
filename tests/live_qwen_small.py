r"""Manual check (not part of run_all.py): QS1, does Qwen Fill still fail on small selections (docs/plan/qwen-fill-klein.md;
user 7.12.: "Der Hinweis „Small selections don't work well with Qwen.“ … können wir den prüfen?").

9 photos, in each a small selection he marks in PhotoCraft for something new, x 3 forms x 2 seeds = up to 54 pictures
(1mp not from about 300 x 300 px up, the same as heute there):
  heute    as the window sends it (a small crop is scaled up at most 2x, Context 40 %)
  1mp      the crop always scaled up to about 1 MP
  ctx100   as heute, with Context 100 % (more surroundings)

    python tests\live_qwen_small.py open --images "<2MP folder>"            the photos as PhotoCraft documents qs-Q01_...
    python tests\live_qwen_small.py grab                                  his selections into data\qwen-small\masken
    python tests\live_qwen_small.py run --images "<2MP folder>" --dry       against a fake ComfyUI, nothing queued
    python tests\live_qwen_small.py run --images "<2MP folder>" [--url <PC C>]   the GPU run (remind the user first)
    python tests\live_minimax_fill_multi.py rate <folder>                           blind rating

key.json also holds "shift": how far Qwen moved the surroundings, in px of the photo (phase correlation outside the
selection; a hint only, a picture redrawn smaller shows up as low "match").
"""
from __future__ import annotations

import argparse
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
from pccomfy import bridge, config as cfgmod, imaging  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
BASE = Path(__file__).resolve().parent.parent / "data" / "qwen-small"
MASKS = BASE / "masken"
PREFIX = "qs-"
SAME = 300 * 300   # from this selection on a crop gets 1 MP today already: 1mp would be the same picture
SEEDS = (11, 22)
FORMS = {"heute": "wie heute", "1mp": "immer auf 1 MP vergrößert", "ctx100": "wie heute, Context 100 %"}
# (id, start of the file name, label of the PhotoCraft document, prompt)
PLACES = (
    ("Q01", "01_", "Schmetterling", "a blue butterfly sitting on the blade of grass"),
    ("Q02", "02_", "Hubschrauber", "a red helicopter flying in the sky"),
    ("Q03", "04_", "Apfel", "a red apple lying on the book"),
    ("Q04", "05_", "Hund", "a small brown dog sitting on the grass"),
    ("Q06", "07_", "Aufnaeher", "a round embroidered patch with a white star on the sweater"),
    ("Q07", "08_", "Rucksack", "a black backpack standing on the floor"),
    ("Q08", "09_", "Croissant", "a croissant on a small white plate on the table, seen from above"),
    ("Q09", "10_", "Reh", "a deer standing in the forest"),
    ("Q10", "11_", "Bauarbeiter", "a construction worker with a yellow safety vest and a white helmet standing on the ground"),
)


class Keep(bridge.Bridge):
    """Keeps the raw result and the crop for the shift measurement."""
    def _place(self, req, p, out, *a, **k):
        self.kept = out
        return super()._place(req, p, out, *a, **k)


def shift(out) -> dict:
    job = out.job
    raw = out.results[0][1][0].convert("L")
    old = out.crop_plain.convert("L").resize(raw.size, Image.LANCZOS)
    sel = np.asarray(job.mask.crop(job.region.pil()).resize(raw.size, Image.NEAREST)) > 0
    a, b = (np.asarray(x, dtype=np.float64) for x in (old, raw))
    keep = ~sel
    win = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
    a, b = (np.where(keep, x - x[keep].mean(), 0) * win for x in (a, b))
    f = np.fft.fft2(b) * np.conj(np.fft.fft2(a))
    c = np.fft.ifft2(f / np.maximum(np.abs(f), 1e-9)).real
    y, x = np.unravel_index(int(c.argmax()), c.shape)
    h, w = a.shape
    dy, dx = (y - h if y > h / 2 else y), (x - w if x > w / 2 else x)
    k = job.region.w / w
    return {"dx": round(float(dx * k), 1), "dy": round(float(dy * k), 1), "match": round(float(c.max()), 3)}


def photo(images: Path, start: str) -> Image.Image:
    f = next(images.glob(start + "*"), None)
    if f is None:
        sys.exit(f"No photo {start}* in {images}")
    with Image.open(f) as im:
        return im.convert("RGB")


def photocraft():
    import live_remove_name as lrn
    return lrn.photocraft()


def cmd_open(a):
    pc, exchange = photocraft()
    exchange.mkdir(parents=True, exist_ok=True)
    have = [str(d.get("name", "")) for d in pc.session().get("documents", [])]
    for cid, start, label, _prompt in PLACES:
        name = f"{PREFIX}{cid}_{label}.png"
        if name in have:
            print(f"{name}: already open", flush=True)
            continue
        photo(Path(a.images), start).save(exchange / name)
        pc.open(name)
        print(f"{name}: open", flush=True)


def cmd_grab(a):
    pc, exchange = photocraft()
    br = bridge.Bridge(pc, None, exchange)
    MASKS.mkdir(parents=True, exist_ok=True)
    for d in pc.session().get("documents", []):
        name = str(d.get("name", ""))
        if not name.startswith(PREFIX):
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
        mask = mask.point(lambda v: 255 if v > 127 else 0)
        b = mask.getbbox()
        if b is None or float((np.asarray(mask) > 0).mean()) > 0.95:
            print(f"{cid}: no selection drawn (or all selected), nothing saved", flush=True)
            continue
        mask.save(MASKS / f"{cid}.png")
        print(f"{cid}: saved, {b[2] - b[0]}x{b[3] - b[1]} px ({name})", flush=True)
    print("Missing: " + (", ".join(p[0] for p in PLACES if not (MASKS / f"{p[0]}.png").exists()) or "none"), flush=True)


def selection(cid: str, pic: Image.Image) -> tuple[Image.Image, imaging.Box]:
    with Image.open(MASKS / f"{cid}.png") as im:
        sel = im.convert("L")
    if sel.size != pic.size:
        sys.exit(f"{cid}: the selection is {sel.size}, the photo {pic.size}")
    x0, y0, x1, y1 = sel.getbbox()
    return sel, imaging.Box(x0, y0, x1 - x0, y1 - y0)


def run_one(comfy, app, form: str, prompt: str, pic, sel, seed: int):
    req = mm.window_request(app, "qwen", "inpaint")
    req.params = replace(req.params, prompt=prompt, seed=seed, batch=1)
    req.choose, req.loras = False, []
    if form == "ctx100":
        req.context = 1.0
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="qs-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    old = imaging.gen_size
    if form == "1mp":
        imaging.gen_size = lambda w, h, base, multiple=16, max_upscale=2.0: old(w, h, base, multiple, 100.0)
    br = Keep(pc, comfy, tmp)
    try:
        br.run(req)
    finally:
        imaging.gen_size = old
        shutil.rmtree(tmp, ignore_errors=True)
    return pc.composite(pc.doc).convert("RGB"), br.kept


def cmd_run(a):
    images = Path(a.images)
    url = a.url or cfgmod.load()["comfyui"]["url"]
    if a.dry:
        comfy, url = T.FakeComfy(), "http://127.0.0.1:1"
    else:
        from live_expand_remote import Timed
        comfy = Timed(url)
    app = mm.base.make_app(url)
    out = BASE / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S"))
    for sub in ("bilder", "eingabe", "roh"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    mm.NAME.update(FORMS)
    ready = []
    for cid, start, _label, prompt in PLACES:
        if not (MASKS / f"{cid}.png").exists():
            print(f"{cid}: no selection, left out (open, then grab)", flush=True)
            continue
        pic = photo(images, start)
        ready.append((cid, prompt, pic, *selection(cid, pic)))
    jobs = [(c, f, seed) for c in ready for seed in SEEDS for f in FORMS if not (f == "1mp" and c[4].w * c[4].h >= SAME)]
    key = {}
    try:
        for i, ((case, prompt, pic, sel, b), form, seed) in enumerate(jobs, 1):
            size = f"{b.w} x {b.h}"
            fid = f"{case}_{form}_s{seed}"
            t0 = time.time()
            try:
                res, kept = run_one(comfy, app, form, prompt, pic, sel, seed)
            except Exception as e:      # noqa: BLE001  one failed picture must not stop the round
                print(f"{i}/{len(jobs)} {fid} failed: {type(e).__name__}: {e}", flush=True)
                continue
            view = imaging.grow_box(b, pic.size, 1.1).pil()      # beyond every form's crop: all forms show the same cut
            res.crop(view).save(out / "bilder" / f"{fid}.png")
            kept.results[0][1][0].convert("RGB").save(out / "roh" / f"{fid}.png")
            inp = out / "eingabe" / f"{case}.jpg"
            if not inp.exists():
                mm.outlined(pic, sel).crop(view).save(inp, quality=92)
            key[fid] = {"variant": form, "case": case, "seed": seed, "secs": round(time.time() - t0), "size": size,
                        "gen": list(kept.job.size), "shift": shift(kept), "sent": prompt, "input": f"{case}.jpg",
                        "text": f"Fill: {prompt} (Auswahl {size} px)"}
            order = list(key)
            random.Random(712).shuffle(order)
            (out / "key.json").write_text(json.dumps({"items": key, "order": order, "names": FORMS}, indent=1,
                                                     ensure_ascii=False), encoding="utf-8")
            mm.page(out, key)
            print(f"{i}/{len(jobs)} {fid}: crop {kept.job.region.w}x{kept.job.region.h}, gen {kept.job.size}, "
                  f"shift {key[fid]['shift']}, {key[fid]['secs']} s", flush=True)
            if a.dry:
                comfy.uploads.clear()
        print(f"\nDONE: {len(key)} of {len(jobs)} pictures in {out}\nNext: python tests\\live_minimax_fill_multi.py rate \"{out}\"")
    finally:
        app.root.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("open", help="the ten photos as PhotoCraft documents, he marks a small place in each")
    s.add_argument("--images", required=True, help="the folder with the photos 01_ ... 11_")
    s.set_defaults(fn=cmd_open)
    sub.add_parser("grab", help="read his selections").set_defaults(fn=cmd_grab)
    s = sub.add_parser("run")
    s.add_argument("--images", required=True, help="the folder with the photos 01_ ... 11_")
    s.add_argument("--url", default="", help="ComfyUI (default: the plugin's)")
    s.add_argument("--dry", action="store_true", help="against a fake ComfyUI, nothing queued")
    s.set_defaults(fn=cmd_run)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
