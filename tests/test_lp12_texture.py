# tags: tools, fill
"""LP12 tm (user 6.12.: the bad q-E0 pictures had hard edges; the fill was sharper than the blurred sand B03, smoother
than the grainy asphalt S02): texture_match brings the fine detail inside the selection to that of the ring around it.
A synthetic picture, no ComfyUI, no GPU.

    python tests/test_lp12_texture.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
import live_lp6 as L  # noqa: E402


def noisy(w, h, sigma, blur, seed):
    a = np.random.default_rng(seed).normal(128, sigma, (h, w))
    im = Image.fromarray(np.clip(a, 0, 255).astype("uint8")).convert("RGB")
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im


def detail(im, m):
    return L.grain(L.fine(im.convert("L"))[np.asarray(m) > 127])


def main():
    W, H = 600, 400
    sel = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sel).rectangle((200, 120, 399, 279), fill=255)
    inner = sel.filter(ImageFilter.MinFilter(9))          # away from the soft edge
    ring = Image.new("L", (W, H), 0)
    ImageDraw.Draw(ring).rectangle((100, 40, 499, 359), fill=255)
    ring.paste(0, (150, 80, 450, 320))

    # B03: blurred photo, a sharp fill -> blurred down to about the ring
    photo = noisy(W, H, 30, 2.0, 1)
    res = photo.copy()
    res.paste(noisy(W, H, 30, 0, 2).crop((200, 120, 400, 280)), (200, 120))
    want, before = detail(photo, ring), detail(res, inner)
    after = detail(L.texture_match(res, photo, sel), inner)
    assert before > 2 * want, (before, want)
    assert abs(after - want) < 0.35 * want, f"too sharp: {before:.1f} -> {after:.1f}, ring {want:.1f}"

    # S02: grainy photo, a smooth fill -> grain added up to about the ring
    photo = noisy(W, H, 20, 0, 3)
    res = photo.copy()
    res.paste((128, 128, 128), (200, 120, 400, 280))
    want, before = detail(photo, ring), detail(res, inner)
    out = L.texture_match(res, photo, sel)
    after = detail(out, inner)
    assert before < 0.2 * want, (before, want)
    assert abs(after - want) < 0.3 * want, f"too smooth: {before:.1f} -> {after:.1f}, ring {want:.1f}"
    assert abs(np.asarray(out, float)[150:250, 250:350].mean() - 128) < 2, "the grain keeps the brightness"

    # a fill that already fits stays as it is; outside the selection nothing changes
    photo = noisy(W, H, 25, 0.8, 4)
    res = photo.copy()
    res.paste(noisy(W, H, 25, 0.8, 5).crop((200, 120, 400, 280)), (200, 120))
    out = L.texture_match(res, photo, sel)
    assert np.array_equal(np.asarray(out), np.asarray(res)), "a fitting fill stays"
    assert "tm" in L.COPIES

    # em: the fill 25 brighter; a white stripe further out must not count, only the band at the edge
    photo = Image.new("RGB", (W, H), (120, 120, 120))
    photo.paste((250, 250, 250), (0, 0, W, 60))                 # a stripe in the far ring, not at the edge
    res = photo.copy()
    res.paste((145, 145, 145), (200, 120, 400, 280))
    out = np.asarray(L.edge_match(res, photo, sel), float)
    assert abs(out[200, 300, 0] - 120) < 1.5, f"the fill brought to the edge's brightness: {out[200, 300]}"
    assert out[100, 300, 0] == 120 and out[30, 300, 0] == 250, "outside nothing changes"
    assert "em" in L.COPIES

    # LP13 dd_mask: full on the selection, a soft ramp outward (about 16 px at 1024), nothing further out
    nm = np.asarray(L.dd_mask(sel, 1024)).astype(int)
    assert nm[200, 300] == 255 and nm[120, 200] == 255, "full on the selection"
    assert nm[200, 199] == 255 and 0 < nm[200, 188] < 255, f"a ramp outside: {nm[200, 175:201].tolist()}"
    assert nm[200, 150] == 0, "far outside nothing is repainted"
    assert (np.diff(nm[200, 160:201]) >= 0).all(), "the ramp rises towards the selection"
    assert {"D1", "D8", "I0", "IN", "IE", "I8", "I9", "IS", "CS", "CE"} == set(L.DD_DENOISE) == set(L.DD_PREFILL) and {"f3d", "qd", "f2d", "fbd", "krd",
                                                                                       "mod", "mmd"} <= set(L.DD)
    # LP15 invoke_noise: 25 % colour noise only inside the mask, as InvokeAI's img_noise
    grey = Image.new("RGB", (W, H), (128, 128, 128))
    nz = np.asarray(L.invoke_noise(grey, sel, 0.25, 11)).astype(int)
    assert (nz[30, 30] == 128).all(), "outside the mask nothing changes"
    inside = nz[130:270, 210:390]
    assert 10 < inside.std() < 60 and abs(inside.mean() - 128) < 10, (inside.std(), inside.mean())
    assert L.DD_DENOISE["I0"] == 0.75 and not L.DD_PREFILL["I0"] and L.DD_PREFILL["IE"] == "E0"
    # dd_graph: each model's text-to-image workflow made an inpaint graph; no prompt writer left, no link into nothing,
    # the sampler on DifferentialDiffusion and on the masked picture's latent, the sentence in the prompt
    for m in L.DD:
        g = L.dd_graph("i.png", "m.png", m, 0.8, (1024, 768))
        assert not [n for n in g.values() if n["class_type"] in L.WRITER], m
        links = [v for n in g.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2]
        assert all(str(v[0]) in g for v in links), f"{m}: a link into a removed node"
        assert {"DifferentialDiffusion", "SetLatentNoiseMask", "VAEEncode"} <= {n["class_type"] for n in g.values()}, m
        assert any(v == L.DD_PROMPT for n in g.values() for v in n["inputs"].values()), f"{m}: the sentence is missing"
        assert ["dd_lat", 0] in links and ["dd_model", 0] in links, m
    # LP17 cs_graph: Inpaint Crop before the VAE, Inpaint Stitch in front of the output; CE without any text
    for m in L.DD:
        for kind in ("CS", "CE"):
            g = L.cs_graph("i.png", "m.png", m, kind)
            links = [v for n in g.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2]
            assert all(str(v[0]) in g for v in links), m
            assert g["dd_enc"]["inputs"]["pixels"] == ["cs_crop", 1] and g["dd_lat"]["inputs"]["mask"] == ["cs_crop", 2]
            assert [n["class_type"] for n in g.values() if ["cs_stitch", 0] in n["inputs"].values()] == ["PreviewImage"], m
            assert any(v == L.DD_PROMPT for n in g.values() for v in n["inputs"].values()) == (kind == "CS"), m
    print("test_lp12_texture: OK")


if __name__ == "__main__":
    main()
