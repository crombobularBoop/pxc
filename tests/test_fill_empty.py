# tags: fill, qwen, flux3, mask
"""Fill Selection with an empty field (user 7.12., docs/plan/fill-leer-neutral.md): Qwen and Flux 3 blend the selection into
its surroundings, the other editors still ask for a text; with a text nothing changes.

    python tests/test_fill_empty.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402

from pccomfy import bridge, imaging, models, workflows  # noqa: E402
from pccomfy.bridge import BridgeError, Request  # noqa: E402

WF = {"qwen": "qwen-image-21-edit.json", "flux3": "flux3-klein-edit.json", "fibo": "fibo2-edit.json", "flux2": "flux2-klein-edit.json",
      "ideogram46": "ideogram46-edit.json"}


def run(key, prompt="", variants=1, sel=None, **kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    if sel is not None:
        pc.docs[0].sel = sel
    b.comfy = T.FakeComfy()
    spec = models.BY_KEY[key].modes["inpaint"]
    said = []
    req = Request(mode="inpaint", workflow=str(T.ROOT / "workflows" / WF[key]), layer_mask="soft", variants=variants,
                  fill_empty=spec.fill_empty, fill_box=spec.fill_box, fill_object=spec.fill_object_mask,
                  context=0.4, **kw)
    req.params = workflows.GenParams(prompt=prompt, seed=7)
    res = b.run(req, lambda f, m="", **k: said.append(m))
    return b, res, said


def texts(g):
    return [v for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, str)]


def kinds(g):
    return {n["class_type"] for n in g.values()}


def error(*a, **k):
    try:
        run(*a, **k)
    except BridgeError as e:
        return str(e)
    raise AssertionError("expected an error")


def test_models():
    assert {k: m.modes["inpaint"].fill_empty for k, m in models.BY_KEY.items() if "inpaint" in m.modes
            and m.modes["inpaint"].fill_empty} == {"qwen": "flat", "flux3": "denoise", "ideogram46": "flat"}   # Ideogram 4.6 (user 9.12.)
    for key in ("fibo", "flux2"):
        e = error(key)
        assert "needs a text" in e and "Qwen" in e and "Flux 3" in e and "Remove Selection" in e, e


def test_qwen():
    b, res, said = run("qwen", variants=3)
    sent = [next(t for t in texts(g) if "red rectangle" in t).removeprefix("<image1> ") for g in b.comfy.graphs]
    plain = bridge.BLEND_PROMPT.format(shape="rectangle")
    assert sent == [plain, plain + bridge.BLEND_PRESERVE, plain], sent           # q-E0, q-EP, q-E0
    assert len(res["layers"]) == 3 and any(bridge.BLEND_STATUS in m for m in said), said
    # the place goes out empty (one colour inside the red outline), the yellow block of the photo that lay in it is gone
    im = next(v for k, v in b.comfy.uploads.items() if k.endswith("-image.png")).convert("RGB")
    assert not T.has_yellow(im.crop((im.width * 45 // 100, im.height * 45 // 100, im.width * 55 // 100, im.height * 55 // 100)))
    # variant 2 made again keeps its own sentence
    n = len(b.comfy.graphs)
    b.process_plan(b.last_plan, 1, "r", lambda *a, **k: None)
    assert len(b.comfy.graphs) == n + 1 and any(t.endswith(bridge.BLEND_PRESERVE) for t in texts(b.comfy.graphs[-1]))


def test_edge():
    """Qwen: opaque over the selection, then a short soft edge outside it, as wide as Edge feather (user 7.12.); Flux 3 keeps
    the 10 % edge inside."""
    keep, seen = bridge.Bridge._import, []

    def spy(self, orig, im, region, *a, **k):
        seen.append((k["layer_mask"], region))
        return keep(self, orig, im, region, *a, **k)
    bridge.Bridge._import = spy
    try:
        b, *_ = run("qwen", feather_pct=4.0)
        run("qwen", feather_pct=12.0)
        run("flux3")
    finally:
        bridge.Bridge._import = keep
    sel = T.make(tempfile.mkdtemp(), with_sel=True)[0].docs[0].sel
    inside = np.asarray(sel) > 127
    widths = []
    for lm, reg in seen[:2]:
        q, cut = np.asarray(lm), np.asarray(sel.crop(reg.pil())) > 127
        assert q.shape == (reg.h, reg.w) and (q[cut] == 255).all()
        row = np.flatnonzero(cut.any(axis=1))
        y = int(row[len(row) // 2])
        left = int(np.flatnonzero(cut[y])[0])
        widths.append(int((q[y, :left] > 2).sum()))
        assert q[y, 0] == 0                # nothing at the side of the crop
    ys, xs = np.nonzero(inside)
    side = min(np.ptp(xs), np.ptp(ys)) + 1
    assert widths[0] < widths[1] and widths[0] <= side * 0.06 + 2 and widths[1] <= side * 0.16 + 2, (widths, side)
    flux, reg = seen[2]
    cut = np.asarray(sel.crop(reg.pil())) > 127
    assert (np.asarray(flux)[cut] < 255).any()


def test_density():
    """The layer mask at full density with an empty field too (user 8.12.: way F, the Mask density slider is gone)."""
    keep, seen = bridge.Bridge._import, []

    def spy(self, *a, **k):
        seen.append("density" in k)
        return keep(self, *a, **k)
    bridge.Bridge._import = spy
    try:
        run("flux3")
        run("qwen")
    finally:
        bridge.Bridge._import = keep
    assert seen == [False, False], seen


def test_flux3():
    b, res, said = run("flux3", variants=3)
    assert len(b.comfy.graphs) == 3 and len(res["layers"]) == 3
    for g in b.comfy.graphs:
        assert {"DifferentialDiffusion", "SetLatentNoiseMask", "VAEEncode", "KSamplerAdvanced"} <= kinds(g), kinds(g)
        assert "TextGenerate" not in kinds(g) and "ReferenceMultiLatent" not in kinds(g)
        assert bridge.BLEND_PHOTO_PROMPT in texts(g)
        s = next(n["inputs"] for n in g.values() if n["class_type"] == "KSamplerAdvanced")
        assert (s["steps"], s["start_at_step"]) == (20, 5)                     # 15 steps at 0.75
        assert g[s["model"][0]]["class_type"] == "DifferentialDiffusion"
        lat = g[s["latent_image"][0]]
        assert lat["class_type"] == "SetLatentNoiseMask" and g[lat["inputs"]["samples"][0]]["class_type"] == "VAEEncode"
        names = {n["inputs"]["image"] for n in g.values() if n["class_type"] == "LoadImage"}
        assert len(names) == 2 and names <= set(b.comfy.uploads), names
    seeds = {n["inputs"]["noise_seed"] for g in b.comfy.graphs for n in g.values() if n["class_type"] == "KSamplerAdvanced"}
    assert len(seeds) == 3
    im = next(v for k, v in b.comfy.uploads.items() if k.endswith("-image.png"))
    nm = next(v for k, v in b.comfy.uploads.items() if k.endswith("-noise.png"))
    assert im.size == nm.size and 0.85e6 < im.width * im.height < 1.15e6, im.size


def test_with_text_unchanged():
    # "perfect" list: a typed text runs exactly as without the new flag
    for key in ("qwen", "flux3"):
        a, _, _ = run(key, "a red ball")
        spec = models.BY_KEY[key].modes["inpaint"]
        pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
        b.comfy = T.FakeComfy()
        req = Request(mode="inpaint", workflow=str(T.ROOT / "workflows" / WF[key]), layer_mask="soft", fill_box=spec.fill_box,
                      fill_object=spec.fill_object_mask, context=0.4)
        req.params = workflows.GenParams(prompt="a red ball", seed=7)
        b.run(req)

        def norm(g):        # (the file names carry the run's random tag)
            return [(k, n["class_type"], {i: v for i, v in n["inputs"].items() if n["class_type"] != "LoadImage"}) for k, n in g.items()]
        assert norm(a.comfy.graphs[0]) == norm(b.comfy.graphs[0]), key
        one, two = (next(v for k, v in x.comfy.uploads.items() if k.endswith("-image.png")) for x in (a, b))
        assert one.tobytes() == two.tobytes(), key


def test_ideogram46_text():
    # user 10.12. (way A): Ideogram 4.6 left the red outline in the picture; Fill with a text sends the selection flat
    # like an empty field, with no outline and FILL_FLAT_PROMPT around the text
    assert [k for k, m in models.BY_KEY.items() if "inpaint" in m.modes and m.modes["inpaint"].fill_flat] == ["ideogram46"]
    b, res, _ = run("ideogram46", "a red ball.", fill_flat=True)
    sent = texts(b.comfy.graphs[0])
    assert bridge.fill_flat_prompt("a red ball.") in sent and not any("red rectangle" in t or "red outline" in t for t in sent), sent
    assert bridge.fill_flat_prompt("a red ball.").startswith("a red ball. Place it in the empty area")
    im = next(v for k, v in b.comfy.uploads.items() if k.endswith("-image.png")).convert("RGB")
    a = np.asarray(im).astype(int)
    assert not ((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] < 60)).any()      # no red line anywhere
    assert not T.has_yellow(im.crop((im.width * 45 // 100, im.height * 45 // 100, im.width * 55 // 100, im.height * 55 // 100)))
    assert len(res["layers"]) == 1
    # without the flag (and Qwen with its flag off) the red outline stays as before
    q, _, _ = run("qwen", "a red ball")
    assert any("red rectangle" in t for t in texts(q.comfy.graphs[0]))


def test_request():
    req = Request(mode="inpaint", fill_empty="flat", fill_object=True)
    out = bridge.blend_request(req)
    assert not out.fill_object and not out.enhance and out.one_by_one
    assert not out.native      # "Send canvas in original size" off stays off (user 7.12.), on keeps its limit
    on = bridge.blend_request(Request(mode="inpaint", fill_empty="flat", native=True, native_mp=2.0))
    assert on.native and on.native_mp == 2.0
    # Flux 3 (way F, user 8.12.): Context 0.5, the Text to image graph
    f3 = bridge.blend_request(Request(mode="inpaint", fill_empty="denoise",
                                      workflow=str(T.ROOT / "workflows" / "flux3-klein-edit.json")))
    assert f3.context == bridge.BLEND_CONTEXT == 0.5
    assert f3.workflow.endswith("flux3-klein-t2i.json")
    assert not bridge.is_blend(Request(mode="inpaint", fill_empty="flat", remove=True))
    assert not bridge.is_blend(Request(mode="inpaint", fill_empty="flat", params=workflows.GenParams(prompt="x")))
    full = Image.new("L", (T.W, T.H), 255)
    for key in ("qwen", "flux3"):
        assert error(key, sel=full) == bridge.BLEND_WHOLE


def test_drift():
    """Qwen moves or stretches the picture a few px (user 7.12.): measured around the selection and taken back."""
    rng = np.random.default_rng(3)
    big = Image.fromarray(rng.integers(0, 256, (150, 160, 3), dtype=np.uint8)).resize((640, 600), Image.BICUBIC)
    sel = Image.new("L", big.size, 0)
    ImageDraw.Draw(sel).rectangle((200, 190, 440, 410), fill=255)
    w, h = big.size
    # the content lies 1.5 px further right, and from 0 (top) to 4 px further up (bottom)
    bad = big.transform(big.size, Image.AFFINE, (1, 0, -1.5, 0, 1 + 4 / h, 0), Image.BICUBIC)
    ImageDraw.Draw(bad).rectangle((200, 190, 440, 410), fill=(90, 120, 60))
    d = imaging.outside_drift(bad, big, sel)
    assert d is not None and abs(d[0][0] - 1.5) < 0.3 and abs(d[1][0] + 2) < 0.4, d
    ring = np.ones((h, w), bool)
    ring[:12], ring[-12:], ring[:, :12], ring[:, -12:], ring[180:420, 190:450] = False, False, False, False, False

    def off(x, ref=big):
        return np.abs(np.asarray(x, float) - np.asarray(ref, float))[ring].mean()
    assert off(imaging.undo_drift(bad, d, bad.size)) < off(bad) / 3
    wide = (w * 2, int(h * 1.5))       # measured small, taken back in the size of the crop
    up = imaging.undo_drift(bad.resize(wide, Image.LANCZOS), d, bad.size).resize(big.size, Image.LANCZOS)
    assert off(up) < off(bad) / 3
    assert imaging.outside_drift(big, big, sel) is None                                  # nothing moved
    assert imaging.outside_drift(Image.new("RGB", (w, h), (9, 9, 9)), big, sel) is None  # another picture
    flat = Image.new("RGB", (w, h), (80, 140, 230))
    assert imaging.outside_drift(flat, flat, sel) is None                                # only sky: nothing to measure


def test_tone():
    """Qwen draws the whole crop a little too dark (user 7.12.): measured around the selection, also on a rough texture."""
    rng = np.random.default_rng(5)
    noise = rng.normal(0, 30, (600, 640, 3))
    pic = Image.fromarray(np.clip(100 + noise, 0, 255).astype(np.uint8))
    sel = Image.new("L", pic.size, 0)
    sel.paste(255, (200, 190, 440, 410))
    # the same road, drawn anew with another grain, 5 / 4 / 8 levels darker, the selection much darker, one thing changed
    dark = Image.fromarray(np.clip(100 + rng.normal(0, 15, (600, 640, 3)) - (5, 4, 8), 0, 255).astype(np.uint8))
    dark.paste((40, 40, 40), (200, 190, 440, 410))
    dark.paste((250, 0, 0), (20, 20, 120, 120))
    t = imaging.tone_offset(dark, pic, sel)
    assert np.abs(t - (5, 4, 8)).max() < 1.5, t
    assert np.abs(imaging.tone_offset(dark.resize((320, 304)), pic, sel) - (5, 4, 8)).max() < 2     # drawn smaller than the crop
    assert imaging.add_tone(Image.new("RGB", (2, 2), (250, 10, 0)), t).getpixel((0, 0)) [0] == 255
    assert np.abs(imaging.tone_offset(pic, pic, sel)).max() < 0.5
    assert imaging.tone_offset(Image.new("RGB", pic.size, (255, 255, 255)), pic, sel) is None       # another picture
    assert imaging.tone_offset(dark, pic, Image.new("L", pic.size, 255)) is None                   # nothing around it


def test_drift_log():
    """Fill, Remove, Expand … write the move of every picture to drift.jsonl (user 7.12.); not in a test or a release."""
    import json
    assert not bridge.drift_wanted()          # (a test has a PCCOMFY_HOME)
    keep = bridge.drift_wanted
    b = T.make(tempfile.mkdtemp())[2]
    rng = np.random.default_rng(3)
    pic = Image.fromarray(rng.integers(0, 256, (150, 160, 3), dtype=np.uint8)).resize((640, 600), Image.BICUBIC)
    moved = pic.transform(pic.size, Image.AFFINE, (1, 0, -2, 0, 1, 0), Image.BICUBIC)
    sel = Image.new("L", pic.size, 0)
    sel.paste(255, (200, 190, 440, 410))
    box = imaging.Box(200, 190, 240, 220)
    req = Request(mode="inpaint")
    p = workflows.GenParams(prompt="x", seed=7)

    def out(**kw):
        job = bridge.Job(src=pic, mask=kw.pop("mask", sel), canvas=pic.size, region=imaging.Box(0, 0, 640, 600), size=pic.size,
                         wf_paths=["workflows/qwen-image-21-edit.json"], **kw)
        return bridge.Processed(results=[("", [moved, pic])], crop_plain=pic, job=job, req=req)
    assert b._measure_drift(req, p, out()) is None
    try:
        bridge.drift_wanted = lambda: True
        b._measure_drift(req, p, out()).join(60)
        b._measure_drift(req, p, out(mask=None, obj_box=box)).join(60)
        assert b._measure_drift(Request(mode="edit"), p, out(mask=None)) is None       # the whole picture: no edge
        # a picture as it comes from ComfyUI (read lazily) is read before the thread starts: both threads reading it at once
        # ended a run with an AssertionError (live round 7.12.)
        import io
        import threading
        buf = io.BytesIO()
        pic.save(buf, "PNG")
        lazy, readers = Image.open(buf), []
        load = lazy.load
        lazy.load = lambda: (readers.append(threading.current_thread()), load())[1]
        o = out()
        o.results = [("", [lazy])]
        b._measure_drift(req, p, o).join(60)
        assert readers[0] is threading.current_thread(), readers
    finally:
        bridge.drift_wanted = keep
    rec = [json.loads(x) for x in (b.exchange / "drift.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["fn"], r["state"]) for r in rec] == [("inpaint", "moved"), ("inpaint", "still"), ("insert", "moved"), ("insert", "still"), ("inpaint", "still")], rec
    assert abs(rec[0]["px"] - 2) < 0.4 and rec[0]["workflow"] == "qwen-image-21-edit.json" and rec[0]["seed"] == 7


def test_masks():
    m = Image.new("L", (800, 600), 0)
    ImageDraw.Draw(m).ellipse((200, 100, 599, 499), fill=255)
    reg = imaging.grow_box(imaging.mask_bbox(m), m.size, 0.4)
    a = np.asarray(imaging.blend_mask(m, reg))
    assert a.shape == (reg.h, reg.w)
    y, x0 = 300 - reg.y, 200 - reg.x
    assert a[y, 400 - reg.x] == 255 and a[y, x0 + 44] > 235 and a[y, x0 - 12] < 5      # full 10 % inside, gone just outside
    assert 60 < a[y, x0 + 18] < 200                                                     # in the middle of the edge
    # a thin selection (a cable): still there along its middle
    thin = Image.new("L", (800, 600), 0)
    ImageDraw.Draw(thin).rectangle((50, 300, 749, 309), fill=255)
    b = np.asarray(imaging.blend_mask(thin, imaging.Box(0, 0, 800, 600)))
    assert b[304, 400] > 200 and b[330, 400] == 0, (b[304, 400], b[330, 400])
    # the edge towards the canvas border stays full; a selection feathered in PhotoCraft stays as it is
    side = Image.new("L", (800, 600), 0)
    side.paste(255, (0, 200, 200, 400))
    assert np.asarray(imaging.blend_mask(side, imaging.Box(0, 0, 800, 600)))[300, 0] == 255
    from PIL import ImageFilter
    soft = m.filter(ImageFilter.GaussianBlur(20))
    assert imaging.blend_mask(soft, reg).tobytes() == soft.crop(reg.pil()).tobytes()
    # the emptied place has the colour around it
    pic = Image.new("RGB", (800, 600), (90, 120, 60))
    ImageDraw.Draw(pic).ellipse((200, 100, 599, 499), fill=(255, 0, 0))
    assert imaging.empty_area(pic, m).getcolors() == [(800 * 600, (90, 120, 60))]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK (Fill with an empty field)")
