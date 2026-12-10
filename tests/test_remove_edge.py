# tags: remove, mask, qwen, flux3, fibo, flux2
"""Remove with way C8 (kanten-1B, user 8.12.; docs/plan/kanten-versatz.md rounds 2 and 3): every model pastes the result
opaque over the selection with a soft edge of Edge feather (start 8 %) outside it, and the shift and tone the model drew
around the selection are taken back (Flux 2 too since its probe of 8.12.: 10 of 11 good against 8 without).

    python tests/test_remove_edge.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402

from pccomfy import bridge, imaging, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

WF = {"qwen": "qwen-image-21-edit.json", "flux3": "flux3-klein-edit.json", "fibo": "fibo2-edit.json", "flux2": "flux2-klein-edit.json"}


def run(key, feather=None):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = T.FakeComfy()
    spec = models.BY_KEY[key].modes["remove"]
    req = Request(mode="remove", workflow=str(T.ROOT / "workflows" / WF[key]), layer_mask="soft", variants=1,
                  remove_target="lamp", remove_tries=1, remove_fix=spec.remove_fix, context=0.4,
                  feather_pct=spec.settings["feather_pct"] if feather is None else feather)
    req.params = workflows.GenParams(prompt="lamp", seed=7)
    b.run(req, lambda f, m="", **k: None)
    return pc


def test_models():
    for key in WF:
        spec = models.BY_KEY[key].modes["remove"]
        assert spec.settings["feather_pct"] == 8.0, key
        assert spec.remove_fix, key
    assert not any(s.remove_fix for m in models.MODELS for k, s in m.modes.items() if k != "remove")


def test_edge_and_fix():
    keep_imp, keep_drift, keep_tone = bridge.Bridge._import, imaging.outside_drift, imaging.tone_offset
    seen, measured = [], []

    def spy(self, orig, im, region, *a, **k):
        seen.append((k["layer_mask"], region))
        return keep_imp(self, orig, im, region, *a, **k)
    bridge.Bridge._import = spy
    imaging.outside_drift = lambda *a, **k: (measured.append("drift"), keep_drift(*a, **k))[1]
    imaging.tone_offset = lambda *a, **k: (measured.append("tone"), keep_tone(*a, **k))[1]
    try:
        counts = {}
        for key, feather in (("qwen", 4.0), ("qwen", 12.0), ("flux3", None), ("fibo", None), ("flux2", None)):
            n = len(measured)
            run(key, feather)
            counts[(key, feather)] = len(measured) - n
    finally:
        bridge.Bridge._import, imaging.outside_drift, imaging.tone_offset = keep_imp, keep_drift, keep_tone
    sel = T.make(tempfile.mkdtemp(), with_sel=True)[0].docs[0].sel
    widths = []
    for lm, reg in seen:
        q, cut = np.asarray(lm), np.asarray(sel.crop(reg.pil())) > 127
        assert q.shape == (reg.h, reg.w) and (q[cut] == 255).all(), "opaque over the whole selection"
        row = np.flatnonzero(cut.any(axis=1))
        y = int(row[len(row) // 2])
        left = int(np.flatnonzero(cut[y])[0])
        widths.append(int((q[y, :left] > 2).sum()))
        assert q[y, 0] == 0                       # nothing at the side of the crop
    assert len(seen) == 5 and 0 < widths[0] < widths[1], widths      # the edge outside grows with Edge feather
    # the shift and tone are measured (and taken back) for all four
    assert all(counts.values()), counts


def test_window_request():
    """The window sets remove_fix from the model's Remove mode only."""
    import test_gui_presets as t
    import shutil
    app = t.gui.App(t.cfgmod.load())
    wfdir = Path(app.workflows_dir)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        shutil.copy(t.ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [t.gui.BUILTIN] + names
    for key in WF:
        app.v_model.set(key)
        app.v_mode.set("remove")
        app._on_model()
        assert app._request().remove_fix, key
        assert app.v_feather.get() == 8.0, (key, app.v_feather.get())
    app.v_model.set("qwen")
    app.v_mode.set("inpaint")
    app._on_model()
    assert app._request().remove_fix is False


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok test_remove_edge")
