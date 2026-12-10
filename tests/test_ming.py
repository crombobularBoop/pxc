# tags: ming, t2i, edit
"""Ming Image 0.2 Design, Text to image only (MI2, user 30.11.; Edit gone 5.12.; docs/plan/ming-image.md).

- the two graphs follow the official templates as probed on PC B (MI1): 12 steps simple, ModelSamplingFlux 1.15 / 0.5,
  CFG 1 (CFGGuider with an empty negative = the template's BasicGuider), Text to image euler, Edit SamplerLCM 1.02 / 1.0 / 0
  with the picture through TextEncodeMingImageEdit (and its VAE); core nodes only
- the files: DiT int8 ConvRot, encoder Ling mini 2.0 w4a8 (user 30.11.), VAE; size and SHA-256 as Hugging Face lists them
- the model: behind MiniMax in the pick list, Text to image only (user 5.12.: "ming: nur text2image ermöglichen"), up to
  1 MP, no prompt writer (user 30.11.); the Edit graph stays in workflows/, unused
- a run: the typed text lands in the right field, Text to image draws the canvas shape at most 1 MP

    python tests/test_ming.py
"""
import os
import sys

os.environ["PCCOMFY_SHOW_HIDDEN"] = "1"     # Ming is hidden for 1.3.0 (user 8.12. late); its own checks run with it shown
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import bridge, imaging, manifest, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

T2I = ROOT / "workflows" / "ming-image-t2i.json"
EDIT = ROOT / "workflows" / "ming-image-edit.json"
FILES = {"ming_image_0.2_design_int8_convrot.safetensors": ("unet", 6175239953),
         "ming_image_0.2_ling_mini_2.0_w4a8.safetensors": ("clip", 12813574339),
         "ming_image_vae_bf16.safetensors": ("vae", 253816696)}


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def run(mode, wf, **kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    req = Request(mode=mode, workflow=str(wf), preset="X", run_no=1, enhance=False, layer_mask="none", **kw)
    req.params = workflows.GenParams(prompt="a poster saying \"OPEN\"", seed=5)
    res = b.run(req)
    return b.comfy.graphs[0], res


def main():
    # both graphs: the files, the recipe of the official templates, nothing of a writer
    for wf in (T2I, EDIT):
        g = workflows.load_template(wf)
        assert links_ok(g) and not bridge.mask_is_used(g), wf.name
        assert by_class(g, "UNETLoader")["unet_name"] == "ming_image_0.2_design_int8_convrot.safetensors"
        assert by_class(g, "CLIPLoader")["clip_name"] == "ming_image_0.2_ling_mini_2.0_w4a8.safetensors"
        assert by_class(g, "VAELoader")["vae_name"] == "ming_image_vae_bf16.safetensors"
        ms = by_class(g, "ModelSamplingFlux")
        assert (ms["max_shift"], ms["base_shift"]) == (1.15, 0.5), ms
        sched = by_class(g, "BasicScheduler")
        assert (sched["steps"], sched["scheduler"], sched["denoise"]) == (12, "simple", 1.0), sched
        assert by_class(g, "CFGGuider")["cfg"] == 1 and by_class(g, "ModelAttentionBackend")["attention"] == "comfy kitchen attention"
        assert workflows.sampler_values(g) == {**workflows.sampler_values(g), "steps": 12, "cfg": 1, "scheduler": "simple"}
        assert not workflows.prompt_writers(g), "no prompt writer yet (user 30.11.)"
        assert workflows.size_multiple(g) == 16
        assert not any(n["class_type"].startswith(("TextGenerate", "Json")) for n in g.values())
    assert by_class(workflows.load_template(T2I), "KSamplerSelect")["sampler_name"] == "euler"
    lcm = by_class(workflows.load_template(EDIT), "SamplerLCM")
    assert (lcm["s_noise"], lcm["s_noise_end"], lcm["noise_clip_std"]) == (1.02, 1.0, 0.0), lcm
    enc = by_class(workflows.load_template(EDIT), "TextEncodeMingImageEdit")
    assert enc["vae"] == ["3", 0] and "images.image_1" in enc and not any(k.startswith("images.") and k != "images.image_1" for k in enc)

    # the files
    for name, (kind, size) in FILES.items():
        f = manifest.FILES[name]
        assert f.kind == kind and f.size == size and len(f.sha256) == 64 and "MIT" in f.note, f
        assert f.url == f"https://huggingface.co/Comfy-Org/Ming-Image/resolve/main/{manifest.KINDS[kind][2]}/{name}", f.url
    assert set(manifest.tab_required("ming")) == set(FILES) and not manifest.TABS["ming"].optional
    # an older ComfyUI without the Ming nodes locks the model and says to update ComfyUI
    assert manifest.mode_nodes("ming", "txt2img") == ("TextEncodeMingImageEdit",) and not manifest.mode_nodes("ming", "edit")
    assert manifest.node_pack("TextEncodeMingImageEdit")[0].startswith("ComfyUI itself")

    # the model
    m = models.BY_KEY["ming"]
    assert m.label == "Ming Image 0.2 Design" and models.SHORT["ming"] == "Ming" and set(m.requires) == set(FILES)
    assert list(m.modes) == ["txt2img"] and m.max_refs == 0 and m.preview == "latent2rgb"
    assert models.PICK_ORDER.index(m) == models.PICK_ORDER.index(models.MINIMAX) - 1       # alphabetical (user 8.12.)
    t = m.modes["txt2img"]
    assert t.workflow == T2I.name
    assert t.settings["native_mp"] == 1.0 and "gen_mp" not in t.settings
    assert t.prompt_tip == models.MING_T2I_TIP and "double quotes" in t.prompt_tip
    assert models.model_for_workflow(T2I.name) is m

    # Text to image: the canvas' shape at most 1 MP, the text in CLIPTextEncode, the size on the shift node and the latent
    big = imaging.canvas_size(3000, 2000, 1.0, multiple=16)
    assert big[0] * big[1] <= 1.0e6 * 1.05 and abs(big[0] / big[1] - 1.5) < 0.05, big
    g, res = run("txt2img", T2I, native=True, native_mp=1.0)
    want = imaging.canvas_size(T.W, T.H, 1.0, multiple=16)
    assert by_class(g, "CLIPTextEncode")["text"] == "a poster saying \"OPEN\""
    lat, ms = by_class(g, "EmptyLatentImage"), by_class(g, "ModelSamplingFlux")
    assert (lat["width"], lat["height"]) == (ms["width"], ms["height"]) == want, (lat, ms, want)
    assert by_class(g, "RandomNoise")["noise_seed"] == 5 and res["layers"], res

    # Edit: the picture goes to the encoder (image_1) and decides the size; the text in its "prompt" field
    g, res = run("edit", EDIT, base_res=1024)
    enc = by_class(g, "TextEncodeMingImageEdit")
    assert enc["prompt"] == "a poster saying \"OPEN\"" and g[enc["images.image_1"][0]]["class_type"] == "LoadImage"
    assert by_class(g, "LoadImage")["image"] != "example.png" and res["layers"], res
    assert by_class(g, "EmptyLatentImage")["width"][0] == by_class(g, "ModelSamplingFlux")["width"][0]   # both from GetImageSize
    print("ALL OK (Ming Image 0.2 Design)")


if __name__ == "__main__":
    main()
