# tags: mask, start
"""Mask density is gone (user 8.12.: "maskendichte entfernen"; Flux 3 Fill with text keeps its box mask, at 100 %): no
slider in the window, no value in the request or the saved settings, and no run sets a density on PhotoCraft's layer mask
(layer.layerMask.edit); an old saved value is ignored (stubbed Tk, PhotoCraft and ComfyUI).

    python tests/test_mask_density.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reset_all as ra  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)
import test_reference_mode as t  # noqa: E402

from PIL import Image  # noqa: E402

from pccomfy import models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

ROOT = t.ROOT


def edit_calls(wf, remove=False, layer_mask="soft", **kw):
    pc, _, b = t.make(tempfile.mkdtemp(), layers=2)
    b.comfy = t.FakeComfy()
    if kw.get("choose"):
        b.comfy.output_images = lambda hist, node_id=None: [Image.new("RGB", (64, 64), (10, 200, 10))] * 2
    req = Request(mode="inpaint", workflow=str(ROOT / "workflows" / wf), enhance=False, remove=remove,
                  layer_mask=layer_mask, **kw)
    req.params = workflows.GenParams(prompt="a boat", seed=7)
    b.run(req)
    return [c for c, _ in pc.log if c == "layer.layerMask.edit"], b


def main():
    assert "mask_density" not in {f for f in Request.__dataclass_fields__}
    for m in models.MODELS:
        for key, spec in m.modes.items():
            assert "mask_density" not in spec.settings, (m.key, key)
    app = ra.make()
    for name in ("v_density", "w_density", "f_density", "lbl_density", "_on_density"):
        assert not hasattr(app, name), name
    assert "density" not in app._adv_anchor
    ra.go(app, "flux3", "inpaint")
    assert "mask_density" not in app._collect()
    app._apply_settings({"mask_density": 0})        # saved before 8.12.: ignored, nothing breaks
    app._request()
    for wf in ("qwen-image-21-edit.json", "flux3-klein-edit.json", "fibo2-edit.json"):
        assert edit_calls(wf)[0] == [], wf
        assert edit_calls(wf, remove=True)[0] == [], wf
    calls, br = edit_calls("flux3-klein-edit.json", variants=2, choose=True)
    assert calls == [] and "density" not in br._choice
    print("ALL OK (mask density gone)")


if __name__ == "__main__":
    main()
