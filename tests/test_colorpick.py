# tags: window
"""PxC's colour picker (colorpick.py, user 1.12. evening: like ComfyUI's instead of the Windows dialog): the colour maths,
the list of colours used last and the square of saturation and brightness.

    python tests/test_colorpick.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pccomfy import colorpick as cp  # noqa: E402


def main():
    assert cp.norm_hex("#F0A") == "#ff00aa" and cp.norm_hex(" 3a8EF0 ") == "#3a8ef0"
    assert cp.norm_hex("#12345") is None and cp.norm_hex("red") is None and cp.norm_hex("") is None
    assert cp.hex_to_rgb("#378ef0") == (0x37, 0x8E, 0xF0) and cp.rgb_to_hex(55, 142, 240) == "#378ef0"
    assert cp.rgb_to_hex(-4, 300, 127.6) == "#00ff80"
    for c in ("#378ef0", "#ff0000", "#00ff00", "#123456", "#ffffff", "#000000", "#808080"):
        assert cp.hsv_to_hex(*cp.hex_to_hsv(c)) == c, c
    assert cp.hsv_to_hex(0.0, 1.0, 1.0) == "#ff0000" and cp.hsv_to_hex(1 / 3, 1.0, 1.0) == "#00ff00"
    assert cp.hsv_to_hex(0.5, 0.0, 1.0) == "#ffffff" and cp.hsv_to_hex(0.5, 1.0, 0.0) == "#000000"
    # the colours used last: newest first, no doubles, at most RECENT_MAX, broken ones dropped
    r = cp.add_recent(["#aaaaaa", "nope", "#BBBBBB"], "#bbb")
    assert r == ["#bbbbbb", "#aaaaaa"], r
    many = [f"#0000{i:02x}" for i in range(20)]
    assert len(cp.add_recent(many, "#ffffff")) == cp.RECENT_MAX and cp.add_recent(many, "x") == many[:cp.RECENT_MAX]
    # the square: white top left, the pure hue top right, black at the bottom
    img = cp.sv_image(0.0, 50, 40)
    tl, tr, bl = img.getpixel((0, 0)), img.getpixel((49, 0)), img.getpixel((0, 39))
    assert min(tl) >= 250 and tr[0] >= 250 and max(tr[1:]) <= 8 and max(bl) <= 8, (tl, tr, bl)
    bar = cp.hue_image(60, 4)
    assert bar.size == (60, 4) and bar.getpixel((0, 0))[0] >= 250 and bar.getpixel((20, 0))[1] >= 250
    print("test_colorpick: ok")


if __name__ == "__main__":
    main()
