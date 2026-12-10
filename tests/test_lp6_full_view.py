# tags: tools, fill
"""The whole-picture view of the LP6/LP7 rating (voll/<fid>.jpg) puts the result's crop back where the selection is in
the photo. 6.12.: the LP7 run pasted it at the coordinates of cut()'s crop, so the place sat somewhere else in the whole
picture. A synthetic photo and mask, no ComfyUI, no GPU.

    python tests/test_lp6_full_view.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import live_lp6 as L  # noqa: E402


def main():
    tmp = Path(tempfile.mkdtemp(prefix="lp6fv-"))
    W, H = 3000, 2000                    # the longer side above FULL_SIDE, so full_view also scales
    photo = Image.new("RGB", (W, H), (40, 90, 140))
    photo.save(tmp / "photo.png")
    mask = Image.new("L", (W, H), 0)
    sel_box = (2100, 1500, 2400, 1700)   # far from the top left corner: the bug's place and the right one differ
    ImageDraw.Draw(mask).rectangle(sel_box, fill=255)
    mask.save(tmp / "mask.png")
    c = {"file": tmp / "photo.png", "mask": tmp / "mask.png"}

    pic, sel = L.cut(c)
    b = L.box(sel, 0.25)
    res = pic.copy()
    res.paste((255, 0, 0), b)            # the "result": its whole crop red
    pb = L.in_photo(c, b)
    whole = L.box(mask.point(lambda x: 255 if x > 127 else 0), 0.25)
    assert pb == whole, f"in_photo {pb} is not the box in the whole photo {whole}"

    view = np.asarray(L.full_view(c, res.convert("RGB").crop(b), pb), dtype=int)
    s = view.shape[1] / W
    cx, cy = round((sel_box[0] + sel_box[2]) / 2 * s), round((sel_box[1] + sel_box[3]) / 2 * s)
    assert tuple(view[cy, cx]) [0] > 200 and view[cy, cx][2] < 60, f"no red at the selection's place: {view[cy, cx]}"
    ox, oy = round((b[0] + b[2]) / 2 * s), round((b[1] + b[3]) / 2 * s)     # where the old code pasted it
    assert view[oy, ox][2] > 100, f"red at the crop's own coordinates (the 6.12. bug): {view[oy, ox]}"
    shutil.rmtree(tmp, ignore_errors=True)
    print("1 of 1 checks green: the result sits at the selection in the whole picture")


if __name__ == "__main__":
    main()
