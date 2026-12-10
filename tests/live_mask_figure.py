r"""Manual check (not part of run_all.py): the README picture of the layer masks (user 8.12.: "können wir die einstellungen
für den user im readme visualisieren?", "bau mal einen entwurf").

One Fill Selection case (the mug on the coffee table of FR0, "a ceramic mug", 2 MP) with Qwen Image 2.1 and Flux 3, each with
Layer mask soft, hard (from selection) and none. ComfyUI draws each model's picture once (the memo of live_g45: the layer mask
never reaches the graph), so the run costs two pictures of GPU. Saves the composite and the layer mask of each run, then
the figure: per model a row of three (mask above, result below), with the selection outlined.

    python tests\live_mask_figure.py run [--dry] [--into <folder>]     the GPU run (remind the user first), then the figure
    python tests\live_mask_figure.py figure <folder>                    only the figure again
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_g45 as g  # noqa: E402  (the memo and the Fill request; imports live_teststrecke first: it isolates PCCOMFY_HOME)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from pccomfy import models  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402

fr0, nt, ts = g.fr0, g.nt, g.ts
T = ts.T
CASE = "p02-mug"
MASKS = (("soft", "soft"), ("selection", "hard (from selection)"), ("none", "none"))
MODELS = ("qwen", "flux3")
CROP_PAD = 0.9        # the figure shows the selection's box grown by this share on every side


def run_capture(comfy, req, pic, sel):
    """One run as the plugin makes it; returns (composite, the result layer's mask on the canvas or None)."""
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="maskfig-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    try:
        Bridge(pc, comfy, tmp).run(req)
        doc = pc.doc
        top = [l for l in doc.layers if l.get("visible") and l.get("id") != 1]
        mask = top[-1].get("mask") if top else None
        if mask is None and top:       # no layer mask: the layer itself, the crop the model drew, is what shows
            mask = top[-1]["img"].getchannel("A")
        return pc.composite(doc).convert("RGB"), (mask.convert("L") if mask is not None else None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cases(js, src):
    out = []
    for c in g.make_cases(js, src, seeds=1, text=True):
        if c["id"].startswith(f"G45T-{CASE}-") and c["id"].endswith("-A"):
            for key, _label in MASKS:
                out.append(dict(c, id=f"fig-{c['mk']}-{key}", lm=key, fix=False, memo=f"fig-{c['mk']}"))
    return out


def cmd_run(a):
    if not a.dry and not ts.comfy_up():
        sys.exit(f"ComfyUI is not running ({ts.URL}).")
    order, src = nt.t1.load_order()
    js = nt.t1.jobs(order, src)[0]
    objs = {**nt.t1.objects_by_id(src), **fr0.EXTRA}
    real = None if a.dry else ts.ComfyUI(ts.URL)
    app = ts.base.make_app(ts.URL)
    if real is not None:
        app.inv = ts.make_inventory(real)
    out = Path(a.into) if a.into else ts.OUT / (time.strftime("%Y%m%d-%H%M%S") + "-maskfig")
    out.mkdir(parents=True, exist_ok=True)
    recs = {}
    last = None
    for c in cases(js, src):
        req, pic, sel, _prev = g.build(app, c, objs)
        req.layer_mask = c["lm"]
        comfy = T.FakeComfy() if a.dry else real
        if real is not None and last is not None and c["mk"] != last:
            ts.free_memory(real)
        last = c["mk"]
        res, mask = run_capture(comfy, req, pic, sel)
        res.save(out / f"{c['id']}.png")
        if mask is not None:
            mask.save(out / f"{c['id']}-mask.png")
        if not (out / "input.png").exists():
            pic.convert("RGB").save(out / "input.png")
            sel.save(out / "selection.png")
        recs[c["id"]] = {"model": c["mk"], "layer_mask": c["lm"], "prompt": c["prompt"], "mask": mask is not None}
        print(f"{c['id']}: mask {'yes' if mask is not None else 'no'}", flush=True)
    (out / "records.json").write_text(json.dumps(recs, indent=1), encoding="utf-8")
    app.root.destroy()
    path = figure(out)
    print(f"\nDONE: {out}\nFigure: {path}")


def _font(px: int):
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default()


def figure(out: Path) -> Path:
    """Per model a block: three columns (soft, hard, none), the layer mask above (white = the new picture shows, black =
    the photo stays), the result below; the selection outlined in red on both."""
    sel = Image.open(out / "selection.png").convert("L")
    box = sel.getbbox()
    bw, bh = box[2] - box[0], box[3] - box[1]
    W, H = sel.size
    crop = (max(0, int(box[0] - bw * CROP_PAD)), max(0, int(box[1] - bh * CROP_PAD)),
            min(W, int(box[2] + bw * CROP_PAD)), min(H, int(box[3] + bh * CROP_PAD)))
    tile = 300
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    th = round(tile * ch / cw)
    pad, head, label = 16, 44, 30
    rows = [m for m in MODELS if (out / f"fig-{m}-soft.png").exists()]
    fig_w = pad + 3 * (tile + pad)
    fig_h = head + len(rows) * (label + 2 * th + 3 * pad)
    fig = Image.new("RGB", (fig_w, fig_h), (32, 32, 32))
    d = ImageDraw.Draw(fig)
    f_head, f_lab = _font(19), _font(17)
    for k, (_key, name) in enumerate(MASKS):
        d.text((pad + k * (tile + pad), 12), "Layer mask: " + name, fill=(255, 255, 255), font=f_head)
    y = head
    sel_c = sel.crop(crop).resize((tile, th), Image.NEAREST)
    outline = [(x, yy) for x, yy in ((sel_c.getbbox() or (0, 0, 0, 0))[:2], (sel_c.getbbox() or (0, 0, 0, 0))[2:])]
    for mk in rows:
        d.text((pad, y + 4), models.BY_KEY[mk].label + ", Fill Selection", fill=(200, 200, 200), font=f_lab)
        y += label
        for k, (key, _name) in enumerate(MASKS):
            x = pad + k * (tile + pad)
            mf = out / f"fig-{mk}-{key}-mask.png"
            if mf.exists():
                m = Image.open(mf).convert("L")
                if m.size != (W, H):            # a mask of the crop only: on a black canvas (outside = the photo stays)
                    m = Image.new("L", (W, H), 0)
                mimg = m.crop(crop).resize((tile, th), Image.BILINEAR).convert("RGB")
            else:                               # no mask: the whole layer shows
                mimg = Image.new("RGB", (tile, th), (255, 255, 255))
            res = Image.open(out / f"fig-{mk}-{key}.png").convert("RGB").crop(crop).resize((tile, th), Image.LANCZOS)
            for im, yy in ((mimg, y), (res, y + th + pad)):
                fig.paste(im, (x, yy))
                if sel_c.getbbox():
                    bx = sel_c.getbbox()
                    ImageDraw.Draw(fig).rectangle((x + bx[0], yy + bx[1], x + bx[2], yy + bx[3]), outline=(230, 60, 60), width=2)
        y += 2 * th + 2 * pad
    path = out / "layer-masks.png"
    fig.save(path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true")
    r.add_argument("--into")
    f = sub.add_parser("figure")
    f.add_argument("folder")
    a = ap.parse_args()
    if a.cmd == "figure":
        print(figure(Path(a.folder)))
    else:
        cmd_run(a)


if __name__ == "__main__":
    main()
