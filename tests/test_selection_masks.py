# tags: mask
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pccomfy.selection_masks import build_masks, calculate_parameters, context_padding  # noqa: E402


def main():
    full = calculate_parameters(400, 300, 1.0)
    assert full.feather == int((400**2 + 300**2) ** 0.5 * 0.10)
    assert full.grow == 4 + full.feather // 2
    assert full.blend == min(25, full.grow + full.feather // 2)

    half = calculate_parameters(400, 300, 0.5)
    assert half.feather == max(int((400**2 + 300**2) ** 0.5 * 0.10 * 0.5), round(32 * 0.5))
    assert half.grow == 4 + half.feather // 2
    assert context_padding(400, 300, full) > full.support
    assert context_padding(400, 300, full, 0.12) > context_padding(400, 300, full)
    assert half.feather < full.feather

    selection = Image.new("L", (160, 120), 0)
    ImageDraw.Draw(selection).rectangle((50, 35, 109, 84), fill=255)
    masks = build_masks(selection, 0.6)
    expected = calculate_parameters(60, 50, 0.6)
    assert masks.parameters == expected
    assert masks.denoise.size == selection.size
    assert masks.composite.size == selection.size
    assert masks.denoise.getpixel((80, 60)) == 255
    assert masks.composite.getpixel((80, 60)) >= 250
    assert masks.denoise.getpixel((48, 60)) > 0
    assert masks.composite.getpixel((48, 60)) < masks.denoise.getpixel((48, 60))
    assert masks.denoise.getpixel((0, 0)) == 0
    assert masks.composite.getpixel((0, 0)) == 0

    pad = context_padding(60, 50, expected)
    padded = Image.new("L", (60 + 2 * pad, 50 + 2 * pad), 0)
    padded.paste(Image.new("L", (60, 50), 255), (pad, pad))
    cropped = build_masks(padded, 0.6, params=expected)
    assert cropped.denoise.getpixel((0, 0)) == 0
    assert cropped.composite.getpixel((0, 0)) == 0
    assert cropped.denoise.getpixel((pad - expected.support - 1, pad)) == 0

    try:
        build_masks(Image.new("L", (20, 20), 0), 0.6)
    except ValueError:
        pass
    else:
        raise AssertionError("empty selections must be rejected")
    print("ALL OK (Krita-style selection masks)")


if __name__ == "__main__":
    main()
