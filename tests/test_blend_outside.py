# tags: mask, fill, flux3
"""Fill with an empty field, Flux 3: the soft edge lies outside the selection like Qwen's (user 8.12.: "die weiche kante bei
flux 3 auch wie bei qwen machen ... auf jeden fall umkehrbar"). models.Mode.blend_outside switches it; False gives the edge
from 10 % inside again (imaging.blend_mask). Bridge run against the PhotoCraft simulator and its fake ComfyUI.

    python tests/test_blend_outside.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator, FakeComfy)
from PIL import Image  # noqa: E402

from pccomfy import bridge, models, workflows  # noqa: E402

BOX = (400, 300, 600, 500)


def layer_mask(outside: bool) -> Image.Image:
    spec = models.BY_KEY["flux3"].modes["inpaint"]
    req = bridge.Request(mode="inpaint", workflow=str(Path(bridge.__file__).resolve().parent.parent / "workflows" / spec.workflow),
                         layer_mask="soft", variants=1)
    req.params = workflows.GenParams(prompt="", seed=1)
    for k, v in spec.settings.items():
        if hasattr(req, k) and k != "layer_mask":
            setattr(req, k, v)
    req.fill_empty, req.fill_box, req.blend_outside = spec.fill_empty, spec.fill_box, outside
    pic = Image.new("RGB", (1024, 768), (90, 120, 150))
    sel = Image.new("L", pic.size, 0)
    sel.paste(255, BOX)
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="blendout-")
    try:
        pc = T.FakePC(tmp)
        pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
        bridge.Bridge(pc, T.FakeComfy(), tmp).run(req)
        masks = [l["mask"] for d in pc.docs for l in d.layers if l.get("mask") is not None]
        assert masks, "a layer mask"
        return masks[-1].convert("L")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    assert models.BY_KEY["flux3"].modes["inpaint"].blend_outside, "Flux 3 Fill: the edge outside (8.12.)"
    out = layer_mask(True)
    # opaque over the whole selection, right up to its edge; the soft edge only outside it
    x0, y0, x1, y1 = BOX
    assert min(out.getpixel((x, y)) for x, y in ((x0, y0), (x1 - 1, y0), (x0, y1 - 1), (x1 - 1, y1 - 1), (x0 + 3, (y0 + y1) // 2))) == 255
    assert 0 < out.getpixel((x0 - 3, (y0 + y1) // 2)) < 255, "the soft edge starts just outside"
    old = layer_mask(False)                     # the way back: the edge from inside, as till 8.12.
    assert old.getpixel((x0 + 3, (y0 + y1) // 2)) < 255, "old way: soft inside the selection"
    print("ALL OK (blend edge outside)")


if __name__ == "__main__":
    main()
