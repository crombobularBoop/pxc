# tags: photocraft, undo
"""Placing the variants of Fill / Remove ×3 (user 8.12.: "placing the result am ende von drei läufen dauert sehr lange", a
12 MP picture; the soft edge of Fill with an empty field took 6 to 9 s per variant): while the variants run, PxC sends nothing to PhotoCraft for them (no selection saved, no top layer picked),
and the picker's variant_place_all saves the user's selection once for all variants, not once each. Every step writes its
time to comfy-net.log ("step name=... ms=...").

    python tests/test_variant_place_fast.py
"""
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import test_reference_mode as T  # noqa: E402
import test_variant_choice as V  # noqa: E402


def feather_fast():
    """The soft edge of Fill with an empty field (outer_feather) on a big crop: the distance on a smaller copy is at most
    3 of 255 off the exact one, the selection stays fully opaque, and it is several times faster (8 s → 0.6 s at 2560 x 3840)."""
    import time
    import numpy as np
    from PIL import ImageDraw
    from pccomfy import imaging
    m = Image.new("L", (1600, 1600), 0)
    ImageDraw.Draw(m).ellipse((200, 250, 1400, 1300), fill=255)
    t = time.monotonic()
    fast = np.asarray(imaging.outer_feather(m, 160), np.int16)
    t_fast = time.monotonic() - t
    work = imaging.FEATHER_EXACT_WORK
    imaging.FEATHER_EXACT_WORK = float("inf")          # the exact way, as before 8.12.
    try:
        t = time.monotonic()
        exact = np.asarray(imaging.outer_feather(m, 160), np.int16)
        t_exact = time.monotonic() - t
    finally:
        imaging.FEATHER_EXACT_WORK = work
    inside = np.asarray(m) > 127
    assert (fast[inside] == 255).all()
    assert np.abs(fast - exact).max() <= 3, np.abs(fast - exact).max()
    assert t_fast < t_exact, (t_fast, t_exact)
    small = Image.new("L", (400, 400), 0)                # small crops keep the exact way
    ImageDraw.Draw(small).rectangle((100, 100, 300, 300), fill=255)
    assert imaging._feather_distance(np.asarray(small) > 127, 52).shape == (400, 400)


def main():
    pc, _, b = T.make(tempfile.mkdtemp())
    d = pc.docs[0]
    assert d.sel is not None, "the fake picture needs a selection"
    logged = []
    make = V.comfy

    def logging_comfy(n):
        c = make(n)
        c._log = lambda event, **f: logged.append((event, f))
        return c
    V.comfy = logging_comfy
    pc.log.clear()
    V.run(b, 3, layer_mask="soft")
    assert b.variant_items(), "the run should wait for the picker"
    cmds = [c for c, _p in pc.log]
    # one save belongs to taking the picture (its mask copy); none for the variants, and no layer is picked
    assert cmds.count("select.saveSelection") == 1 and "select.loadSelection" not in cmds, cmds
    assert "layer.select" not in cmds[cmds.index("channel.delete"):], cmds
    steps = [f["name"] for e, f in logged if e == "step"]
    for s in ("take", "process", "place", "place_drift_start", "place_layer_mask", "place_result"):
        assert s in steps, (s, steps)

    pc.log.clear()
    assert b.variant_place_all() == 3
    cmds = [c for c, _p in pc.log]
    assert cmds.count("select.saveSelection") <= 2, cmds     # once for the placing, once to hide it while choosing
    assert sum(1 for c in cmds if c == "select.saveSelection") >= 1
    steps = [f["name"] for e, f in logged if e == "step"]
    assert steps.count("variant_place") == 3 and "variant_place_all" in steps, steps
    b.variant_apply()
    b.variant_tidy()
    assert d.sel is not None, "the user's selection is back after the choice"
    feather_fast()
    print("ALL OK (variant place fast)")


if __name__ == "__main__":
    main()
