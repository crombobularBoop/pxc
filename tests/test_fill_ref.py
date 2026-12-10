# tags: fill, multiedit, qwen, flux2, flux3, workflows
"""Fill Selection with a reference image (FR1, FR2; docs/plan/fill-mit-referenz.md, user 7.12.): one image under the prompt
for Qwen, Flux 2 and Flux 3 (not Fibo); the typed text names the image by its tag, the crop gets the red outline like Fill
and the sentence of FR0 follows (Flux 3: the P2 sentence, no layout box); an image without words does not run.

    python tests/test_fill_ref.py
"""
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as t  # noqa: E402
from pccomfy import bridge, models, refslots, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

REF = Image.new("RGB", (300, 200), (240, 200, 20))


def run(key, prompt, refs=(REF,)):
    m = models.BY_KEY[key]
    spec = m.modes["inpaint"]
    tmp = tempfile.mkdtemp()
    pc, _, b = t.make(tmp, with_sel=True)
    b.comfy = t.FakeComfy()
    req = Request(mode="inpaint", workflow=str(t.ROOT / "workflows" / spec.workflow), fill_box=spec.fill_box, enhance=False,
                  layer_mask="soft", context=0.4, feather_pct=10.0, base_res=int(spec.settings.get("base_res", 1024)),
                  fill_flat=spec.fill_flat)
    req.refs, req.tag_style = list(refs), m.tag_style or ""
    req.params = workflows.GenParams(prompt=prompt, seed=7)
    res = b.run(req)
    return b, res


def sent(b) -> str:
    return json.dumps(b.comfy.graphs[-1], ensure_ascii=False)


def test_which_models():
    assert [m.key for m in models.MODELS if models.offers_fill_ref(m)] == ["flux3", "flux2", "qwen", "ideogram46"]   # Ideogram 4.6: user 10.12.
    assert not models.offers_fill_ref(models.BY_KEY["fibo"])                   # Fibo: no slot (user 7.12., F3 A)
    assert "inpaint" in bridge.REF_MODES and refslots.FILL_REF_MAX_REFS == 1


def test_placeholder_names_the_tag_in_the_models_form():
    for key, tag in (("qwen", "<image2>"), ("flux2", "image 2")):
        word = models.FILL_REF_PLACEHOLDER.format(tag=refslots.to_style("image 2", models.BY_KEY[key].tag_style))
        assert f"place the cup from {tag} on the table" in word and "type @" in word, word


def test_qwen_and_flux2_red_outline_and_fr0_sentence():
    for key in ("qwen", "flux2"):
        b, _res = run(key, "place the cup from image 2 on the table")
        g = sent(b)
        assert "Place it inside the red" in g and "Also remove the red" in g, key
        assert "exactly where the" not in g, key
        assert any(n.endswith("-ref1.png") for n in b.comfy.uploads), key


def test_flux3_p2_sentence_and_no_layout_box():
    b, _res = run("flux3", "place the cup from image 2 on the table")
    g = sent(b)
    assert "exactly where the" in g and "no red line may remain" in g, g[:400]
    assert "Flux3LayoutPrompt" not in g and "<obj_1>" not in g               # the red outline instead of the box
    assert "<ref_image_1>" in g                                               # the tag in Flux 3's form
    assert any(n.endswith("-ref1.png") for n in b.comfy.uploads)


def test_ideogram46_flat_with_a_reference_image():
    # G68 (user 10.12.): Ideogram 4.6 left red boxes with a reference image too; way A here as well: the selection flat,
    # no red outline, FILL_FLAT_REF_PROMPT around the text, the reference image still goes along
    import numpy as np
    b, _res = run("ideogram46", "place the cup from image 2 on the table")
    g = sent(b)
    assert "empty area of one flat colour, scaled to fill that area" in g, g[:400]
    assert "red rectangle" not in g and "red outline" not in g and "Place it inside the red" not in g, g[:400]
    assert any(n.endswith("-ref1.png") for n in b.comfy.uploads)
    im = next(v for k, v in b.comfy.uploads.items() if k.endswith("-image.png")).convert("RGB")
    a = np.asarray(im).astype(int)
    assert not ((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] < 60)).any()      # no red line anywhere
    assert bridge.fill_flat_prompt("x", True) != bridge.fill_flat_prompt("x")        # Fill with a text keeps its sentence


def test_without_an_image_fill_is_as_before():
    b, _res = run("flux3", "a red flower", refs=())
    g = sent(b)
    assert "<obj_1>" in g and "exactly where the" not in g                    # the layout box as before


def test_an_image_without_words_does_not_run():
    try:
        run("qwen", "   ")
    except bridge.BridgeError as e:
        assert "Add a prompt first" in str(e)
    else:
        raise AssertionError("ran without a prompt")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("OK test_fill_ref")
