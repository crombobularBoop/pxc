# tags: mask, fill, flux3, qwen, photocraft
"""Layer mask "hard (from selection)" takes the run's own mask, for every model (user 8.12.: the selection was changed while
the run was on and the result got no layer mask; "auch in dem fall soll die ebenenmaske erzeugt werden!"). Before, the hard
mask was PhotoCraft's selection at the moment the result was placed: when that was gone or another one, the layer had no
mask or the wrong one. Now the run's mask, made hard, is loaded as
a selection and revealed as the layer mask, as ↻ and the choice window already did; the user's selection comes back after.
Bridge run against the PhotoCraft simulator of test_reference_mode and its fake ComfyUI.

    python tests/test_hard_mask_from_run.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator, FakeComfy)
from PIL import Image  # noqa: E402

from pccomfy import bridge, models, workflows  # noqa: E402  (bridge reads scribble.change_mask at the call)


def run(mk: str, mode: str = "inpaint", change_sel: bool = False) -> list:
    m = models.BY_KEY[mk]
    spec = m.modes[mode]
    req = bridge.Request(mode=mode, workflow=str(Path(bridge.__file__).resolve().parent.parent / "workflows" / spec.workflow),
                         layer_mask="selection", variants=1)
    req.params = workflows.GenParams(prompt="a cat", seed=1)
    for k, v in spec.settings.items():
        if hasattr(req, k) and k != "layer_mask":
            setattr(req, k, v)
    req.fill_box = bool(getattr(spec, "fill_box", False))
    req.fill_object = bool(getattr(spec, "fill_object_mask", False))     # as the window sets it (Qwen)
    pic = Image.new("RGB", (1024, 768), (90, 120, 150))
    sel = Image.new("L", pic.size, 0)
    sel.paste(255, (400, 300, 600, 500))
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="hardmask-")
    try:
        pc = T.FakePC(tmp)
        pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
        comfy = T.FakeComfy()
        if change_sel:          # the user draws another selection while ComfyUI works
            q = comfy.queue

            def queue(graph, *a, **k):
                other = Image.new("L", pic.size, 0)
                other.paste(255, (50, 50, 120, 120))
                pc.docs[0].sel = other
                return q(graph, *a, **k)
            comfy.queue = queue
        bridge.Bridge(pc, comfy, tmp).run(req)
        masks = [l["mask"] for d in pc.docs for l in d.layers if l.get("mask") is not None]
        return [c for c, _p in pc.log], masks
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    # Qwen's "mask follows the object" must not touch the hard mask: a stand-in that would soften any mask it gets
    from PIL import ImageFilter
    from pccomfy import scribble
    scribble.change_mask = lambda src, im, bbox, region, size, lm: lm.filter(ImageFilter.GaussianBlur(8))
    for mk in ("qwen", "flux3", "flux2"):
        log, masks = run(mk)
        assert masks and masks[-1].getbbox() == (400, 300, 600, 500), (mk, masks and masks[-1].getbbox())
        # and it stays hard: only 0 and 255 (Qwen's "mask follows the object" made it soft again, figure 8.12.)
        assert set(masks[-1].getdata()) <= {0, 255}, (mk, sorted(set(masks[-1].getdata()))[:10])
        i = log.index("layer.layerMask.revealSelection")
        # the run's mask was loaded as a selection just before (not PhotoCraft's selection of the moment)
        assert "select.loadSelection" in log[i - 3:i], (mk, log)
        assert "select.reselect" not in log, (mk, log)
        assert log[-1] == "select.loadSelection" or "select.loadSelection" in log[i + 1:], (mk, "the user's selection comes back")
    # the selection changed while the run was on: the layer still gets the run's mask, and the new selection stays
    log, masks = run("qwen", change_sel=True)
    assert masks and masks[-1].getbbox() == (400, 300, 600, 500), masks and masks[-1].getbbox()
    print("ALL OK (hard mask from the run)")


if __name__ == "__main__":
    main()
