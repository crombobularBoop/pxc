# tags: tools, fill
"""LP7 fe (user 6.12.): the result laid over the ORIGINAL photo with a soft edge just outside the selection. Inside the
selection the result stays, a few px outside the original comes back (the blurred prefill ring of the run is gone), and
the edge is a soft step, not a hard one. A synthetic picture, no ComfyUI, no GPU.

    python tests/test_lp7_feather.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import live_lp6 as L  # noqa: E402


def main():
    W, H = 800, 600
    photo = Image.new("RGB", (W, H), (100, 100, 100))
    sel = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sel).rectangle((300, 200, 499, 399), fill=255)      # 200 px: the soft edge is 2 px
    res = Image.new("RGB", (W, H), (200, 200, 200))                     # the run's picture: result and a prefill ring
    out = np.asarray(L.feather_onto(res, photo, sel))[..., 0].astype(int)

    assert out[300, 400] == 200 and out[205, 305] == 200, "inside the selection the result must stay"
    assert 150 < out[300, 299] < 200, f"just outside the edge it fades out, still near the result: {out[300, 299]}"
    for x in (296, 290, 200):
        assert out[300, x] == 100, f"{500 - x if x > 499 else 300 - x} px outside the original must come back: {out[300, x]}"
    row = out[300, 290:301]   # 290 … 300
    assert (np.diff(row) >= 0).all() and len(set(row.tolist())) > 2, f"a soft step, not a hard one: {row.tolist()}"

    big = Image.new("L", (W, H), 0)
    ImageDraw.Draw(big).rectangle((100, 100, 699, 499), fill=255)        # 600 px: 1 % = 6 px
    out = np.asarray(L.feather_onto(res, photo, big))[..., 0].astype(int)
    assert out[300, 99] > 180 and out[300, 95] > 100 and out[300, 92] == 100, \
        f"the edge grows with the selection, about 6 px: {out[300, 85:101].tolist()}"

    # LP9: the selection grown by 3 % (600 px: 18 px) for the model; the soft mask is full on his selection and gone at
    # the grown edge, so the seam falls on the repainted strip, and outside it the original stays
    g_sel, soft = L.grown(big, 3)
    gs, sm = np.asarray(g_sel) > 127, np.asarray(soft).astype(int)
    assert gs[300, 82] and not gs[300, 81], f"grown by 18 px: {gs[300, 78:86].tolist()}"
    assert sm[300, 100] >= 250 and sm[300, 400] == 255, "full on his selection"
    assert sm[300, 82] <= 10 and sm[300, 70] == 0, f"gone at the grown edge: {sm[300, 70:101].tolist()}"
    assert 60 < sm[300, 91] < 200, f"half way across the strip: {sm[300, 91]}"
    out = np.asarray(Image.composite(res, photo, soft))[..., 0].astype(int)
    assert out[300, 75] == 100 and out[300, 150] == 200, "the original outside the strip, the result inside"

    # fe3, fe5 (user 6.12. "mehr feathering?"): the edge ends about 1 % outside as fe, but starts 3 % / 5 % inside
    for pct, inside in ((3, 18), (5, 30)):
        out = np.asarray(L.feather_onto(res, photo, big, pct))[..., 0].astype(int)
        assert out[300, 90] == 100, f"{pct} %: 10 px outside the original stays: {out[300, 85:101].tolist()}"
        assert 110 < out[300, 100] < 180, f"{pct} %: at the selection's edge half way: {out[300, 100]}"
        assert out[300, 100 + inside // 2] < 199 and out[300, 100 + inside + 4] == 200, \
            f"{pct} %: the result full only about {inside} px inside: {out[300, 100:140].tolist()}"
        assert (np.diff(out[300, 85:140]) >= 0).all(), f"{pct} %: a soft rise"
    assert set(L.COPIES) == {"cm", "fe", "fecm", "fe3", "fe5", "tm", "em"} and set(L.FE_PCT) == {"fe3", "fe5"}
    print("test_lp7_feather: OK")


if __name__ == "__main__":
    main()
