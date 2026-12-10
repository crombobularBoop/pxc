"""Bridge-side image ops: crop with context, scaling, mask preparation, outpaint pre-fill."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageFilter


@dataclass
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    def pil(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.x + self.w, self.y + self.h)


def mask_bbox(mask: Image.Image, threshold: int = 3) -> Box | None:
    a = np.asarray(mask.convert("L"))
    ys, xs = np.nonzero(a > threshold)
    if len(xs) == 0:
        return None
    return Box(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def content_box(img: Image.Image, threshold: int = 250, min_band: int = 8) -> Box | None:
    """Bounding box of the real image inside a canvas that was extended around it.

    Empty canvas is transparent (alpha < threshold) or pure white: PhotoCraft's Crop tool fills new canvas with
    white. Only bands along the edges that are empty across the whole image width/height count, and only if they
    are at least `min_band` px thick (a thin white line is not an extension).
    None when there is no such band, or when nothing is left.
    """
    rgba = np.asarray(img.convert("RGBA"))
    empty = (rgba[..., 3] < threshold) | (rgba[..., :3].min(axis=2) >= 254)
    rows, cols = np.flatnonzero(~empty.all(axis=1)), np.flatnonzero(~empty.all(axis=0))
    if len(rows) == 0:
        return None
    W, H = img.size
    x0, x1, y0, y1 = int(cols[0]), int(cols[-1]) + 1, int(rows[0]), int(rows[-1]) + 1
    x0, y0 = (x0 if x0 >= min_band else 0), (y0 if y0 >= min_band else 0)
    x1, y1 = (x1 if W - x1 >= min_band else W), (y1 if H - y1 >= min_band else H)
    return None if (x0, y0, x1, y1) == (0, 0, W, H) else Box(x0, y0, x1 - x0, y1 - y0)


def clear_outside(img: Image.Image, keep: Box) -> Image.Image:
    """Make everything outside `keep` transparent, so the new canvas gets the edge-extended fill (to_rgb) whether
    the Crop tool left it white or transparent."""
    out = img.convert("RGBA")
    alpha = Image.new("L", out.size, 0)
    alpha.paste(255, keep.pil())
    out.putalpha(alpha)
    return out


def white_outside(img: Image.Image, keep: Box, color: tuple = (255, 255, 255)) -> Image.Image:
    """RGB copy with everything outside `keep` flat white (or `color`), whatever the Crop tool left there (white or
    transparent)."""
    rgba = img.convert("RGBA")
    out = Image.new("RGBA", rgba.size, tuple(color) + (255,))
    out.paste(Image.alpha_composite(out.crop(keep.pil()), rgba.crop(keep.pil())), (keep.x, keep.y))
    return out.convert("RGB")


def new_area_rect(keep: Box, canvas: tuple[int, int], overlap: int) -> tuple[int, int, int, int]:
    """Rectangle (x0, y0, x1, y1) to subtract from "select all" so the selection is the empty canvas around `keep`
    plus `overlap` px onto the existing image, on every side where canvas was added."""
    W, H = canvas
    ov = max(0, int(overlap))
    x0 = keep.x + (ov if keep.x > 0 else 0)
    y0 = keep.y + (ov if keep.y > 0 else 0)
    x1 = keep.x + keep.w - (ov if keep.x + keep.w < W else 0)
    y1 = keep.y + keep.h - (ov if keep.y + keep.h < H else 0)
    return x0, y0, x1, y1


def outpaint_mask(keep: Box, canvas: tuple[int, int], overlap: int) -> Image.Image:
    """The Expand mask: white on the new canvas plus `overlap` px onto the original, soft only across that inner edge
    (about as wide as PhotoCraft's feather of overlap/2 was there: 2 x overlap, centred on the edge), black on the rest
    of the original right up to the canvas edge where no canvas was added."""
    W, H = canvas
    x0, y0, x1, y1 = new_area_rect(keep, canvas, overlap)
    half = max(1, int(overlap))

    def inside(n: int, lo: int, hi: int, size: int) -> np.ndarray:
        """1 inside [lo, hi), ramping over 2 x half px across an edge that lies inside the canvas, hard at its border."""
        p = np.arange(n) + 0.5
        a = np.clip((p - lo + half) / (2 * half), 0, 1) if lo > 0 else np.ones(n)
        b = np.clip((hi - p + half) / (2 * half), 0, 1) if hi < size else np.ones(n)
        t = np.minimum(a, b)
        return t * t * (3 - 2 * t)          # smoothstep: no hard start or end of the ramp

    if x1 <= x0 or y1 <= y0:
        return Image.new("L", (W, H), 255)
    keep_soft = np.outer(inside(H, y0, y1, H), inside(W, x0, x1, W))
    return Image.fromarray(np.round(255 * (1 - keep_soft)).astype(np.uint8), "L")


def grow_box(b: Box, canvas: tuple[int, int], context: float, min_px: int = 32) -> Box:
    """Grow the box by context (fraction of the longer side, at least min_px), clipped to the canvas."""
    W, H = canvas
    pad = max(min_px, int(round(context * max(b.w, b.h))))
    x0, y0 = max(0, b.x - pad), max(0, b.y - pad)
    x1, y1 = min(W, b.x + b.w + pad), min(H, b.y + b.h + pad)
    return Box(x0, y0, x1 - x0, y1 - y0)


FEATHER_OUT = 1.5      # outside=True: the hard box grows by this many feather radii before the blur (the blur's sigma is
                       # radius / 2, so 1.5 radii = 3 sigma: the grown box itself stays at 99.9 %)


def box_margin_mask(box: Box, canvas: tuple[int, int], margin: float, feather_pct: float,
                    outside: bool = False) -> Image.Image:
    """Layer mask for a result that may only count around `box`: the box grown by `margin` (share of its width and
    height) on every side, clipped to the canvas, soft edge by `feather_pct` of the grown box's shorter side. Canvas size.
    `outside`: the soft edge lies wholly outside the grown box, which stays fully opaque (Insert reference, user 16.11.: an
    object drawn larger than the selection faded out into the soft edge); else it is centred on the box's edge."""
    W, H = canvas
    dx, dy = round(box.w * margin), round(box.h * margin)
    x0, y0 = max(0, box.x - dx), max(0, box.y - dy)
    x1, y1 = min(W, box.x + box.w + dx), min(H, box.y + box.h + dy)
    radius = feather_radius(x1 - x0, y1 - y0, feather_pct)
    if outside and radius > 0:
        g = round(radius * FEATHER_OUT)
        x0, y0, x1, y1 = max(0, x0 - g), max(0, y0 - g), min(W, x1 + g), min(H, y1 + g)
    m = Image.new("L", (W, H), 0)
    m.paste(255, (x0, y0, x1, y1))
    return auto_feather(m, radius)


def gen_size(w: int, h: int, base: int, multiple: int = 16, max_upscale: float = 2.0) -> tuple[int, int]:
    """Generation size with an area of ~base², the crop's aspect ratio, rounded to a multiple of `multiple`."""
    scale = math.sqrt((base * base) / float(w * h))
    scale = min(scale, max_upscale)
    gw = max(multiple, int(round(w * scale / multiple)) * multiple)
    gh = max(multiple, int(round(h * scale / multiple)) * multiple)
    return gw, gh


def canvas_size(w: int, h: int, cap_mp: float, multiple: int = 16) -> tuple[int, int]:
    """Text to image: the generation gets the canvas size, at most `cap_mp` megapixels (then scaled down, same aspect),
    never scaled up. Both sides are rounded DOWN to a multiple, so it never exceeds the canvas or the cap."""
    cap = max(0.25, float(cap_mp)) * 1e6
    k = min(1.0, math.sqrt(cap / float(w * h)))
    return (max(multiple, int(w * k) // multiple * multiple), max(multiple, int(h * k) // multiple * multiple))


def area_size(w: int, h: int, mp: float, multiple: int = 32) -> tuple[int, int]:
    """MiniMax H3 Image (PLAN 2.0b): the size with an area of `mp` megapixels in the aspect ratio of w × h, both sides
    rounded to the nearest multiple (the official examples round to 32). Larger or smaller than the canvas alike. MiniMax
    counts a megapixel as 1024 × 1024 (min_generation_area 4 194 304 = 4 MP, 16 MP = 4096 × 4096, 16:9 = 5472 × 3072)."""
    k = math.sqrt(max(0.25, float(mp)) * 1024 * 1024 / float(w * h))
    return (max(multiple, int(round(w * k / multiple)) * multiple), max(multiple, int(round(h * k / multiple)) * multiple))


def native_base(w: int, h: int, base: int, cap_mp: float) -> float:
    """"Original size": the side of the square whose area the generation gets (for gen_size). A crop larger than the model's
    base size is kept as it is, up to `cap_mp` megapixels (above that it is scaled down to the cap); a smaller crop
    is handled as usual (up to the base size). Never below `base`."""
    cap = max(0.25, float(cap_mp)) * 1e6
    return math.sqrt(max(float(base) * base, min(float(w) * h, cap)))


def prepare_mask(mask: Image.Image, grow: int, blur: int) -> Image.Image:
    """Mask for the model: grown and blurred a little so the generation overlaps the edge."""
    m = mask.convert("L")
    if grow > 0:
        m = m.filter(ImageFilter.MaxFilter(grow * 2 + 1))
    if blur > 0:
        m = m.filter(ImageFilter.GaussianBlur(blur))
    return m


def is_soft(mask: Image.Image) -> bool:
    """True when the mask already has a soft edge (e.g. a selection feathered in PhotoCraft)."""
    a = np.asarray(mask.convert("L"))
    inside = np.count_nonzero(a > 0)
    return inside > 0 and np.count_nonzero((a > 8) & (a < 247)) > 0.01 * inside


def feather_radius(sel_w: int, sel_h: int, percent: float) -> int:
    """Feather width in px: a percentage of the selection's shorter side (0 = hard edge)."""
    return max(0, round(min(sel_w, sel_h) * max(0.0, percent) / 100.0))


def auto_feather(mask: Image.Image, radius: int) -> Image.Image:
    """Soften a hard selection mask by `radius` px. A mask that is already soft is returned unchanged,
    so a feather set in PhotoCraft always wins over the automatic one."""
    m = mask.convert("L")
    if radius <= 0 or is_soft(m):
        return m
    return m.filter(ImageFilter.GaussianBlur(radius / 2.0))


# ---------- Fill Selection with an empty field (7.12., docs/plan/fill-leer-neutral.md; the recipes of tests/live_lp6.py) ----------

BLEND_EDGE_PCT = 10.0      # the soft edge: % of the selection's longer side (user 7.12.: 10 % best in 4 of 7, 20 % in 2)


def hard(mask: Image.Image) -> Image.Image:
    return mask.convert("L").point(lambda v: 255 if v > 127 else 0)


def dilate(m: Image.Image, r: int) -> Image.Image:
    """A hard mask grown by r px (a square), fast at any r."""
    return m.filter(ImageFilter.BoxBlur(r)).point(lambda v: 255 if v > 0 else 0)


def erode(m: Image.Image, r: int) -> Image.Image:
    return dilate(m.point(lambda v: 255 - v), r).point(lambda v: 255 - v)


def empty_area(img: Image.Image, mask: Image.Image) -> Image.Image:
    """RGB copy with the selection (grown a little, so a flaw on its edge goes too) in the mean colour of a ring around it:
    nothing left there for an edit model to copy (E0)."""
    out = to_rgb(img).copy()
    b = mask_bbox(mask, 127)
    if b is None:
        return out
    side = max(b.w, b.h)
    near = grow_box(b, out.size, 0.15)          # the ring lies inside this part: no blur over the whole document
    part = out.crop(near.pil())
    area = dilate(hard(mask.crop(near.pil())), max(1, side // 80))
    gone = np.asarray(area) > 127
    ring = (np.asarray(dilate(area, max(4, side // 16))) > 127) & ~gone
    a = np.asarray(part)
    if not ring.any():
        ring = ~gone if not gone.all() else np.ones_like(gone)
    part.paste(tuple(int(v) for v in a[ring].mean(axis=0)), mask=area)
    out.paste(part, (near.x, near.y))
    return out


def blend_noise_mask(mask: Image.Image, size: tuple[int, int]) -> Image.Image:
    """The noise mask for Differential Diffusion at the size the model draws: full on the selection grown a little, then a
    soft ramp outward of about 16 px per 1024 (InvokeAI's coherence edge)."""
    m = hard(mask).resize(size, Image.NEAREST)
    ramp = max(4, round(16 * max(size) / 1024))
    core = dilate(m, max(2, ramp // 4))
    return ImageChops.lighter(core, dilate(core, ramp).filter(ImageFilter.GaussianBlur(ramp / 2)))


def blend_mask(mask: Image.Image, region: Box, pct: float = BLEND_EDGE_PCT) -> Image.Image:
    """The layer mask, the size of `region`: the edge ends about 1 % of the longer side outside the selection and starts
    `pct` % inside it. A thin selection (a cable) gets a narrower edge, else nothing of it would be left; a selection
    feathered in PhotoCraft is kept as it is."""
    b = mask_bbox(mask, 127)
    if b is None or is_soft(mask):
        return mask.convert("L").crop(region.pil())
    near = grow_box(b, mask.size, 0.25)         # wider than the crop may be: the edge never depends on Context
    m = hard(mask.crop(near.pil()))
    side = max(b.w, b.h)
    r = max(2, round(side * 0.01))
    w = max(r + 2, round(side * pct / 100))
    e0 = max(1, (w - r) // 2)
    e = e0
    if erode(m, int(e0 / 0.4) + 1).getbbox() is None:      # thin: at most 40 % of the way to its middle
        lo, hi = 0, int(e0 / 0.4) + 1                      # erode(lo) leaves something, erode(hi) nothing
        while hi - lo > 1:
            mid = (lo + hi) // 2
            lo, hi = (mid, hi) if erode(m, mid).getbbox() is not None else (lo, mid)
        e = min(e0, int(0.4 * lo))
    core = erode(m, e) if e else m
    soft = core.filter(ImageFilter.GaussianBlur((w + r) / 4 * e / e0 if e else 0.8))
    full = Image.new("L", mask.size, 0)
    full.paste(soft, (near.x, near.y))
    return full.crop(region.pil())


def _outside_distance(inside: np.ndarray, limit: int) -> np.ndarray:
    """Euclidean distance in px from each pixel to the nearest `inside` pixel (0 inside), capped at `limit` + 1.
    Two passes: the distance along each column, then the nearest column within `limit` px (numpy only, no SciPy)."""
    h, w = inside.shape
    cap = float(limit + 1)
    col = np.where(inside, 0.0, cap).astype(np.float32)
    for y in range(1, h):                      # down, then up: distance to the nearest inside pixel in the same column
        np.minimum(col[y], col[y - 1] + 1, out=col[y])
    for y in range(h - 2, -1, -1):
        np.minimum(col[y], col[y + 1] + 1, out=col[y])
    g2 = np.minimum(col, cap) ** 2
    d2 = g2.copy()
    for dx in range(1, min(limit, w - 1) + 1):  # then the nearest of the columns beside it
        np.minimum(d2[:, dx:], g2[:, :-dx] + dx * dx, out=d2[:, dx:])
        np.minimum(d2[:, :-dx], g2[:, dx:] + dx * dx, out=d2[:, :-dx])
    return np.sqrt(d2)


FEATHER_EXACT_WORK = 2e8    # pixels × fade width above which the fade's distance is measured at a lower resolution
FEATHER_STEPS = 96          # ... with at least this many steps across the fade (at most 3 of 255 off, user 8.12.)


def _feather_distance(inside: np.ndarray, limit: int) -> np.ndarray:
    """_outside_distance for the fade of outer_feather. Its cost grows with the crop's pixels times the fade's width: a
    2560 x 3840 crop with a 250 px edge took 8 s per variant (user 8.12.: Fill x3 on a 12 MP picture). For such big
    ones the distance is measured on a smaller copy (the fade still gets FEATHER_STEPS steps) and scaled back; the
    selection itself stays exact (the caller keeps every inside pixel opaque). 8 s → 0.6 s, at most 3 of 255 off."""
    h, w = inside.shape
    s = max(1, limit // FEATHER_STEPS) if h * w * limit > FEATHER_EXACT_WORK else 1
    if s == 1:
        return _outside_distance(inside, limit)
    small = np.asarray(Image.fromarray(inside.astype(np.uint8) * 255).resize((math.ceil(w / s), math.ceil(h / s)), Image.BOX)) > 0
    sd = _outside_distance(small, math.ceil(limit / s) + 1) * s
    d = np.asarray(Image.fromarray(sd.astype(np.float32), "F").resize((w, h), Image.BILINEAR))
    return np.where(inside, 0.0, np.maximum(d, 0.5))


def outer_feather(mask: Image.Image, radius: int) -> Image.Image:
    """Soften a hard selection mask OUTSIDE its edge: inside it stays fully opaque, around it the mask fades out over
    about `radius` px (1 at the edge, ~0.05 at `radius`: the profile twice a Gaussian blur of half the radius gives a
    straight edge). Used for Fill with an instruction editor: the new object keeps its full outline, only the redrawn
    surroundings blend in. The fade follows the distance to the selection, so a corner fades as wide as an edge
    (the blur alone gave a rectangle hard corners, live test 28.10.). A mask that is already soft is returned
    unchanged, as in auto_feather."""
    m = mask.convert("L")
    if radius <= 0 or is_soft(m):
        return m
    a = np.asarray(m, dtype=np.float32)
    limit = int(radius * 1.3)                  # cut off beyond 1.3 × radius (below 1 %), where the blur ended too
    d = _feather_distance(a > 127, limit)
    sigma = radius / 2.0
    xs = np.arange(0, limit + 2, 0.25)
    table = np.array([1.0 - math.erf(x / (sigma * math.sqrt(2.0))) for x in xs])   # = 2 × (1 - Phi(x / sigma))
    b = np.interp(np.maximum(d - 0.5, 0.0), xs, table) * 255.0   # measured from the pixel's edge, as the blur was
    b[d > limit] = 0.0
    return Image.fromarray(np.maximum(a, np.minimum(255.0, b)).round().astype(np.uint8))


def fill_transparent(img: Image.Image) -> Image.Image:
    """Fill transparent pixels with a blurred extension of the edges (pull–push).

    When outpainting, the new canvas area is transparent; this gives the model plausible colours
    instead of black, which makes the transition much better.
    """
    rgba = np.asarray(img.convert("RGBA")).astype(np.float32) / 255.0
    alpha = rgba[..., 3:4]
    if alpha.min() > 0.99:
        return img.convert("RGB")
    rgb = rgba[..., :3] * alpha
    out = rgba[..., :3].copy()
    known = alpha[..., 0] > 0.99
    h, w = alpha.shape[:2]
    for radius in (2, 8, 32, 128, 512):
        if known.all():
            break
        small = max(1, int(radius / 2))
        sw, sh = max(1, w // small), max(1, h // small)
        # Blur via downscale + Gaussian + upscale (fast for large radii).
        def blur(arr):
            im = Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8))
            im = im.resize((sw, sh), Image.BILINEAR).filter(ImageFilter.GaussianBlur(2)).resize((w, h), Image.BILINEAR)
            return np.asarray(im).astype(np.float32) / 255.0
        brgb = blur(rgb)
        ba = blur(alpha[..., 0])[..., None]
        fill = (~known) & (ba[..., 0] > 0.02)
        out[fill] = (brgb / np.maximum(ba, 1e-4))[fill]
        known = known | fill
    out[~known] = rgba[..., :3][known].mean(axis=0) if known.any() else 0.5
    return Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8), "RGB")


def to_rgb(img: Image.Image) -> Image.Image:
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        return fill_transparent(img)
    return img.convert("RGB")


def match_outside(gen: Image.Image, ref: Image.Image, outside: Image.Image, max_ratio: float = 1.25) -> Image.Image:
    """BBOX: the model redrew the whole picture with slightly different colours, but only the box zone is used. Per channel,
    brightness and contrast of `gen` are fitted (mean and spread, spread ratio kept within 1/max_ratio..max_ratio) so that the
    part beyond the box zone (`outside`, white = reference pixels) matches the original `ref` there; applied to all of `gen`.
    Returns `gen` unchanged when the reference part is too small (< 5 % of the picture)."""
    size = gen.size
    o = np.asarray(outside.convert("L").resize(size, Image.NEAREST)) > 127
    if o.mean() < 0.05:
        return gen
    g = np.asarray(gen.convert("RGB"), dtype=np.float32)
    r = np.asarray(ref.convert("RGB").resize(size, Image.BILINEAR), dtype=np.float32)
    out = g.copy()
    for c in range(3):
        gm, gs = float(g[..., c][o].mean()), float(g[..., c][o].std())
        rm, rs = float(r[..., c][o].mean()), float(r[..., c][o].std())
        k = min(max_ratio, max(1.0 / max_ratio, rs / gs)) if gs > 1.0 else 1.0
        out[..., c] = (g[..., c] - gm) * k + rm
    return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), "RGB")


ZOOM_LEVEL = 20          # levels: a pixel further off than this from the original counts as changed
ZOOM_LIMIT = 0.30        # Insert reference: more of the part beyond the box changed = the model zoomed or moved the picture


def outside_changed(gen: Image.Image, ref: Image.Image, outside: Image.Image, level: int = ZOOM_LEVEL) -> float:
    """The share (0..1) of the part beyond the box (`outside`, white) where `gen` is more than `level` off `ref` in any
    channel, at the size of `gen`. T1 and its re-run N5 (5.12.): a zoomed Flux 3 Insert changed 62–80 % there, a good one
    0–4 %; 0.0 when that part is too small (< 5 % of the picture)."""
    size = gen.size
    o = np.asarray(outside.convert("L").resize(size, Image.NEAREST)) > 127
    if o.mean() < 0.05:
        return 0.0
    g = np.asarray(gen.convert("RGB"), dtype=np.int16)
    r = np.asarray(ref.convert("RGB").resize(size, Image.BILINEAR), dtype=np.int16)
    off = np.abs(g - r).max(axis=2) > level
    return float(off[o].mean())


DRIFT_MAX = 0.015       # a larger move (share of the shorter side) is no drift but another picture: left as it is
DRIFT_MIN = 0.3         # px: a smaller one is not worth a second resampling
DRIFT_FIT = 0.6         # px: how well the fit must explain the measured moves (median)


def _tile_shift(a: np.ndarray, b: np.ndarray, win: np.ndarray) -> tuple[float, float, float]:
    """By how many pixels (x, y) the content of `b` lies right of and below the same content in `a` (phase correlation,
    below one pixel too), and how sure that is (0..1)."""
    fa, fb = np.fft.fft2((a - a.mean()) * win), np.fft.fft2((b - b.mean()) * win)
    c = fa * np.conj(fb)
    r = np.real(np.fft.ifft2(c / (np.abs(c) + 1e-9)))
    h, w = r.shape
    y, x = np.unravel_index(int(r.argmax()), r.shape)

    def peak(lo, mid, hi):
        d = lo - 2 * mid + hi
        return 0.0 if abs(d) < 1e-12 else 0.5 * (lo - hi) / d
    sx, sy = peak(r[y, x - 1], r[y, x], r[y, (x + 1) % w]), peak(r[y - 1, x], r[y, x], r[(y + 1) % h, x])
    return -float((x - w if x > w / 2 else x) + sx), -float((y - h if y > h / 2 else y) + sy), float(r.max())


def outside_drift(gen: Image.Image, ref: Image.Image, mask: Image.Image) -> "tuple[np.ndarray, np.ndarray] | None":
    """How an editing model moved or stretched the picture around the selection (`mask`, white): (cx, cy), the move in px of
    `gen` at (x, y) = c[0] + c[1] (x - w/2) + c[2] (y - h/2). None when there is none, or when it cannot be measured safely
    (little texture around the selection, a changed picture). Qwen Fill 7.12.: up to 3 px of 1056, measured to about 0.1."""
    fit = drift_fit(gen, ref, mask)
    return (fit["cx"], fit["cy"]) if fit["state"] == "moved" else None


def grow_square(a: np.ndarray, size: int) -> np.ndarray:
    """`a` (bool) grown by a size x size square: the same as PIL's MaxFilter(size), but in two passes of shifted maxima
    (MaxFilter(31) took 12 s on a 9 MP crop and 30 s on a 20 MP canvas; the plugin seemed to hang, user 15.11.; in
    tone_offset and outside_drift 2.5 s each per Qwen Fill result, user 8.12.)."""
    r = size // 2
    out = a.copy()
    for axis in (1, 0):
        src, out = out, out.copy()
        n = src.shape[axis]
        for d in range(1, min(r, n - 1) + 1):
            if axis == 1:
                out[:, d:] |= src[:, :-d]
                out[:, :-d] |= src[:, d:]
            else:
                out[d:, :] |= src[:-d, :]
                out[:-d, :] |= src[d:, :]
    return out


def drift_fit(gen: Image.Image, ref: Image.Image, mask: Image.Image) -> dict:
    """The measurement of outside_drift: "state" is "moved", "still", "unclear" (the moves do not fit together), "large" (more
    than DRIFT_MAX) or "few" (not enough to measure); "tiles", and where it was measured "px" (the largest move, at a
    corner), "left" (the median move the fit does not explain), "cx" and "cy"."""
    w, h = gen.size
    a = np.asarray(ref.convert("L").resize((w, h), Image.LANCZOS), dtype=np.float64)
    b = np.asarray(gen.convert("L"), dtype=np.float64)
    side = min(w, h)
    grow = max(3, side // 50) * 2 + 1
    new = grow_square(np.asarray(mask.convert("L").resize((w, h), Image.BILINEAR)) > 8, grow)     # = MaxFilter(grow), > 8
    s = max(32, side // 8)
    win = np.outer(np.hanning(s), np.hanning(s))
    limit = DRIFT_MAX * side
    pts = []
    for y in range(0, h - s + 1, s // 2):
        for x in range(0, w - s + 1, s // 2):
            if new[y:y + s, x:x + s].any() or a[y:y + s, x:x + s].std() < 4:
                continue
            dx, dy, sure = _tile_shift(a[y:y + s, x:x + s], b[y:y + s, x:x + s], win)
            if sure > 0.12 and max(abs(dx), abs(dy)) < limit:
                pts.append((x + s / 2 - w / 2, y + s / 2 - h / 2, dx, dy))
    if len(pts) < 12:
        return {"state": "few", "tiles": len(pts)}
    q = np.array(pts)
    if np.ptp(q[:, 0]) < w * 0.4 or np.ptp(q[:, 1]) < h * 0.4:      # all on one side: the other side would be a guess
        return {"state": "few", "tiles": len(pts)}
    m = np.c_[np.ones(len(q)), q[:, 0], q[:, 1]]
    weight = np.ones(len(q))
    for _ in range(10):             # outliers (a changed cloud) lose their weight
        k = np.sqrt(weight)
        cx, cy = (np.linalg.lstsq(m * k[:, None], q[:, i] * k, rcond=None)[0] for i in (2, 3))
        off = np.hypot(q[:, 2] - m @ cx, q[:, 3] - m @ cy)
        weight = 1 / (1 + (off / 0.5) ** 2)
    corners = np.array([(1, sx * w / 2, sy * h / 2) for sx in (-1, 1) for sy in (-1, 1)])
    far = float(np.hypot(corners @ cx, corners @ cy).max())
    left = float(np.median(off))
    state = "unclear" if left > DRIFT_FIT else "still" if far < DRIFT_MIN else "large" if far > limit else "moved"
    return {"state": state, "tiles": len(pts), "px": far, "left": left, "cx": cx, "cy": cy}


def undo_drift(im: Image.Image, drift: "tuple[np.ndarray, np.ndarray]", measured: tuple[int, int]) -> Image.Image:
    """`im` (the result in any size) with the move of outside_drift, measured at the size `measured`, taken back."""
    (w, h), (mw, mh) = im.size, measured
    cx, cy = drift
    kx, ky = w / mw, h / mh
    ax = (1 + cx[1], cx[2] * kx / ky, 0.0)
    ay = (cy[1] * ky / kx, 1 + cy[2], 0.0)
    data = (ax[0], ax[1], cx[0] * kx - cx[1] * w / 2 - ax[1] * h / 2, ay[0], ay[1], cy[0] * ky - ay[0] * w / 2 - cy[2] * h / 2)
    moved = im.transform((w, h), Image.AFFINE, data, Image.BICUBIC)
    inside = Image.new("L", (w, h), 255).transform((w, h), Image.AFFINE, data, Image.NEAREST)
    return Image.composite(moved, im, inside)      # (a sliver at the border has nothing to move in: as it was)


TONE_BLOCK = 16         # px: the tone is compared in blocks of this size, so a rough texture (asphalt, grass) evens out
TONE_MAX = 25.0         # levels: a block further off than this is a changed thing, not the model's tone


def tone_offset(gen: Image.Image, ref: Image.Image, mask: Image.Image) -> "np.ndarray | None":
    """By how many levels (R, G, B) an editing model drew the picture around the selection (`mask`, white) darker than it is
    (below 0: lighter), at the size of `gen`. Qwen Fill 7.12.: 2 to 8 levels too dark everywhere. None when too little of
    the picture is left to compare."""
    w, h = gen.size
    n = (max(1, w // TONE_BLOCK), max(1, h // TONE_BLOCK))
    grow = max(3, min(w, h) // 50) * 2 + 1
    new = Image.fromarray(grow_square(np.asarray(mask.convert("L").resize((w, h), Image.BILINEAR)) > 8, grow).astype(np.uint8) * 255)
    keep = np.asarray(new.resize(n, Image.BOX)) == 0
    g = np.asarray(gen.convert("RGB").resize(n, Image.BOX), dtype=np.float32)
    r = np.asarray(ref.convert("RGB").resize((w, h), Image.LANCZOS).resize(n, Image.BOX), dtype=np.float32)
    diff = (r - g)[keep & (np.abs(r - g).max(axis=2) <= TONE_MAX)]
    if len(diff) < max(40, 0.05 * keep.size):
        return None
    return np.median(diff, axis=0)


def add_tone(im: Image.Image, offset: np.ndarray) -> Image.Image:
    """`im` with `offset` levels added to R, G, B."""
    a = np.asarray(im.convert("RGB"), dtype=np.float32) + np.asarray(offset, dtype=np.float32)
    return Image.fromarray(np.clip(a, 0, 255).round().astype(np.uint8), "RGB")


SEAM_OUTLIER = 40.0    # levels: a difference this large is a changed object (a shadow, a new edge), not a tone shift


def _seam_parts(gen: Image.Image, ref: Image.Image, mask: Image.Image):
    """What the seam correction works with, all at the size of `gen`: the difference ref - gen (float RGB), the weight of
    each pixel (1 where the result must match the original: outside the new area and not a changed object) and the ring
    just outside the new area where the seam is measured. None when there is not enough to measure."""
    size = gen.size
    g = np.asarray(gen.convert("RGB"), dtype=np.float32)
    r = np.asarray(ref.convert("RGB").resize(size, Image.BILINEAR), dtype=np.float32)
    m = np.asarray(mask.convert("L").resize(size, Image.BILINEAR))
    new, known = m > 127, m < 8           # (Expand: the soft overlap between them counts as neither)
    if new.sum() < 64 or known.sum() < 64:
        return None
    diff = r - g
    lum = np.abs(diff @ np.array([0.299, 0.587, 0.114], dtype=np.float32))
    w = (known & (lum < SEAM_OUTLIER)).astype(np.float32)
    if w.sum() < 64:
        return None
    band = max(3.0, 0.03 * min(size))
    near = np.asarray(Image.fromarray((new * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(band))) > 6
    ring = near & known
    return diff, w, ring


def _smooth_field(diff: np.ndarray, w: np.ndarray, sigma: float) -> np.ndarray:
    """The weighted difference, blurred: a smooth correction for every pixel. Where no measured pixel lies near (deep
    inside a large selection) the next wider blur fills in, at last the overall mean (as fill_transparent does)."""
    h, wd = w.shape

    def blur(a: np.ndarray, s: float) -> np.ndarray:
        k = max(1, int(s / 2))           # downscale + Gaussian + upscale: fast for large radii (Pillow cannot blur
        sw, sh = max(1, wd // k), max(1, h // k)     # float images, so the small one is blurred with numpy)
        small = np.asarray(Image.fromarray(a.astype(np.float32), "F").resize((sw, sh), Image.BILINEAR), dtype=np.float32)
        ss = max(0.5, s / k)
        x = np.arange(-int(3 * ss), int(3 * ss) + 1, dtype=np.float32)
        kern = np.exp(-0.5 * (x / ss) ** 2)
        kern /= kern.sum()
        n = len(x) // 2
        for axis in (0, 1):
            p = np.pad(small, [(n, n) if ax == axis else (0, 0) for ax in (0, 1)], mode="edge")
            small = sum(kern[i] * np.take(p, range(i, i + small.shape[axis]), axis=axis) for i in range(len(x)))
        return np.asarray(Image.fromarray(small.astype(np.float32), "F").resize((wd, h), Image.BILINEAR), dtype=np.float32)

    out = np.zeros_like(diff)
    done = np.zeros((h, wd), bool)
    s = sigma
    while not done.all() and s < 4 * max(h, wd):
        bw = blur(w, s)
        ok = (bw > 0.05) & ~done
        if ok.any():
            for c in range(3):
                out[..., c][ok] = (blur(diff[..., c] * w, s) / np.maximum(bw, 1e-4))[ok]
            done |= ok
        s *= 2
    if not done.all():
        mean = (diff * w[..., None]).sum((0, 1)) / max(1.0, float(w.sum()))
        out[~done] = mean
    return out


def seam_jump(gen: Image.Image, ref: Image.Image, mask: Image.Image) -> float:
    """The tone jump at the seam in levels (0..255): the smoothed brightness difference between the result and the
    original, averaged over a ring just outside the new area. 0 when there is nothing to measure."""
    parts = _seam_parts(gen, ref, mask)
    if parts is None:
        return 0.0
    diff, w, ring = parts
    if not ring.any():
        return 0.0
    field = _smooth_field(diff, w, max(4.0, 0.04 * min(gen.size)))
    lum = field @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    return float(np.abs(lum[ring]).mean())


def seam_correct(gen: Image.Image, ref: Image.Image, mask: Image.Image) -> Image.Image:
    """Seam correction (OpenFill's idea, T2): where the result must match the original (outside the new area, `mask`
    white = new) the tone difference is measured, smoothed and added to the whole result, so the redrawn surroundings
    meet the original without a lighter or darker rim. Only the smooth part changes: the detail stays as the model drew
    it, a geometric shift is not corrected. Returns `gen` unchanged when there is nothing to measure."""
    parts = _seam_parts(gen, ref, mask)
    if parts is None:
        return gen
    diff, w, _ring = parts
    field = _smooth_field(diff, w, max(4.0, 0.04 * min(gen.size)))
    g = np.asarray(gen.convert("RGB"), dtype=np.float32)
    return Image.fromarray(np.clip(g + field, 0, 255).round().astype(np.uint8), "RGB")


def layer_box(layer: Image.Image) -> "Box | None":
    """Where a layer's visible pixels lie on the canvas (the layer exported at canvas size), or None when it is empty."""
    box = layer.convert("RGBA").getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    return Box(box[0], box[1], box[2] - box[0], box[3] - box[1]) if box else None


def mark_outline(img: Image.Image, mask: Image.Image, width: int = 4, color: tuple[int, int, int] = (255, 0, 0)) -> Image.Image:
    """Draw the outline of the selection (`mask`, same size as `img`) into a copy of `img`: a line `width` px thick on
    each side of the edge. Instruction-based editors (Fibo) cannot read a mask, but they can see a coloured outline."""
    width = max(1, int(width))
    img = img.convert("RGB")
    m = mask.convert("L").resize(img.size, Image.NEAREST).point(lambda v: 255 if v > 127 else 0)
    size = 2 * width + 1
    ring = np.asarray(m.filter(ImageFilter.MaxFilter(size))).astype(int) - np.asarray(m.filter(ImageFilter.MinFilter(size))).astype(int)
    out = np.array(img)
    out[ring > 0] = color
    return Image.fromarray(out)


def removal_score(before: Image.Image, after: Image.Image, mask: Image.Image, width: int) -> float:
    """How much of the selection was really replaced (0..1; 0 when the red outline is still there). Measured on
    live tests: failed removals 0 to 0.11, successful ones 0.16 and up. `before` is the picture sent (without the
    red outline), `after` the result, `mask` the selection (all in the generated size), `width` the outline's half
    thickness. Low = the area is practically unchanged (the model only wiped the outline and kept the object)."""
    after = after.convert("RGB").resize(before.size, Image.BILINEAR)
    m = mask.convert("L").resize(before.size, Image.NEAREST).point(lambda v: 255 if v > 127 else 0)
    small = m.resize((max(1, m.width // 4), max(1, m.height // 4)), Image.NEAREST)
    k = max(1, (2 * width) // 4)
    inner = np.asarray(small.filter(ImageFilter.MinFilter(2 * k + 1))) > 0   # without the outline's own pixels
    if not inner.any():
        inner = np.asarray(small) > 0
    b = np.asarray(before.convert("RGB").resize(small.size, Image.BILINEAR)).astype(int)
    a = np.asarray(after.resize(small.size, Image.BILINEAR)).astype(int)
    changed = (np.abs(a - b).max(axis=2) > 40)[inner].mean() if inner.any() else 1.0
    size = 2 * max(1, int(width)) + 1
    ring = (np.asarray(m.filter(ImageFilter.MaxFilter(size))).astype(int) - np.asarray(m.filter(ImageFilter.MinFilter(size))).astype(int)) > 0
    arr = np.asarray(after).astype(int)
    red = (arr[..., 0] > 200) & (arr[..., 1] < 70) & (arr[..., 2] < 70)
    outline_left = ring.any() and red[ring].mean() > 0.25
    return 0.0 if outline_left else float(changed)


REMOVAL_MIN = 0.13   # between the failed (<= 0.11) and the successful (>= 0.16) live tests


def removal_done(before: Image.Image, after: Image.Image, mask: Image.Image, width: int, min_changed: float = REMOVAL_MIN) -> bool:
    """True when `removal_score` says the selection was replaced."""
    return removal_score(before, after, mask, width) >= min_changed


CLEAR_SHARE = 0.02   # an Edit result counts as transparent from this share of pixels that are more than half see-through


def edit_result(im: Image.Image) -> Image.Image:
    """An Edit result as it goes into PhotoCraft: RGBA when the model cut something away (Qwen Image 2.1 draws real
    transparency, issue pxc #10), else RGB as always (choice A, 7.12.: a normal edit never gets see-through pixels from a
    slightly uneven alpha). Nearly opaque pixels become opaque."""
    if im.mode != "RGBA" and not (im.mode in ("LA", "PA") or "transparency" in im.info):
        return im.convert("RGB")
    rgba = im.convert("RGBA")
    alpha = rgba.getchannel("A")
    if sum(alpha.histogram()[:128]) < CLEAR_SHARE * im.width * im.height:
        return rgba.convert("RGB")
    rgba.putalpha(alpha.point(lambda v: 255 if v >= 250 else 0 if v <= 5 else v))
    return rgba


def crop_to_alpha(im: Image.Image, threshold: int = 4) -> Image.Image:
    """An RGBA picture cut to the box around its visible pixels (alpha above `threshold`, so faint specks of a cut-out do not
    widen it). A picture with nothing visible stays as it is."""
    if im.mode != "RGBA":
        return im
    box = im.getchannel("A").point(lambda v: 255 if v > threshold else 0).getbbox()
    return im.crop(box) if box and box != (0, 0, im.width, im.height) else im


def _box_blur(a: np.ndarray, r: int) -> np.ndarray:
    """Separable box blur of radius r on an HxW or HxWxC float array (cumulative sums: the cost does not grow with r)."""
    n = 2 * r + 1
    for axis in (0, 1):
        pad = [(r, r) if i == axis else (0, 0) for i in range(a.ndim)]
        c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
        c = np.concatenate([np.zeros_like(np.take(c, [0], axis=axis)), c], axis=axis)
        size = a.shape[axis]
        a = ((np.take(c, range(n, n + size), axis=axis) - np.take(c, range(0, size), axis=axis)) / n).astype(np.float32)
    return a


def defringe(im: Image.Image, work_side: int = 1024, core_alpha: float = 0.95) -> Image.Image:
    """Edge colour clean-up of a cut-out (PLAN: Cutout-Knopf, 6.11.): the pixels along the edge of a cut-out still carry the colour of
    the old background (a light wall shows as a bright rim once the subject lies on black). The colours of the sure inside (alpha
    above `core_alpha`, eroded by 2 px) are spread outwards in steps (radius 2, 4, 8, 16) and replace the colour of every pixel
    outside that core; alpha stays untouched. The colour field is made at most `work_side` px on the long side (it is smooth) and
    scaled up. Pixels no inside colour reaches keep their own colour. Not RGBA: returned as it is."""
    if im.mode != "RGBA":
        return im
    w, h = im.size
    alpha = im.getchannel("A")
    lo, hi = alpha.getextrema()
    if hi == 0 or lo == 255:                      # nothing visible, or no edge at all
        return im
    k = min(1.0, work_side / max(w, h))
    sw, sh = max(1, round(w * k)), max(1, round(h * k))
    rgb = im.convert("RGB")
    small = np.asarray(rgb.resize((sw, sh), Image.BILINEAR) if k < 1 else rgb, dtype=np.float32)
    a_s = np.asarray(alpha.resize((sw, sh), Image.BILINEAR) if k < 1 else alpha, dtype=np.float32) / 255.0
    core_img = Image.fromarray(((a_s > core_alpha) * 255).astype("uint8")).filter(ImageFilter.MinFilter(5))
    core = np.asarray(core_img) > 127
    if not core.any():
        return im
    out = np.where(core[..., None], small, 0.0)
    wt = core.astype(np.float32)
    for r in (2, 4, 8, 16):
        num = _box_blur(_box_blur(out * wt[..., None], r), r)
        den = _box_blur(_box_blur(wt, r), r)
        take = (wt < 0.5) & (den > 0.02)
        out = np.where(take[..., None], num / np.maximum(den[..., None], 1e-4), out)
        wt = np.where(take, 1.0, wt)
    field = np.where((wt > 0.5)[..., None], out, small).clip(0, 255).astype("uint8")
    field_img = Image.fromarray(field, "RGB")
    core_full = core_img if k >= 1 else core_img.resize((w, h), Image.BILINEAR).point(lambda v: 255 if v > 127 else 0)
    if k < 1:
        field_img = field_img.resize((w, h), Image.BILINEAR)
    res = Image.composite(rgb, field_img, core_full)
    res.putalpha(alpha)
    return res
