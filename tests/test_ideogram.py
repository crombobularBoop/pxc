# tags: ideogram, t2i, models
"""Ideogram 4, Text to image and Layout to Image (LB3, user 30.11.; docs/plan/layout-boxen.md).

- the graph follows the Comfy template image_ideogram4_t2i_int8: two int8 ConvRot models (the second one runs the negative
  pass through DualModelGuider, CFG 7), CFGOverride 3 over the last 30 %, Ideogram4Scheduler, an empty negative; the
  existing Qwen3-VL 8B int8 encoder of Qwen Image (user 30.11.: "A: existing int8") and the Flux 2 VAE
- the model reads only JSON: the KJNodes builder is always in the graph, the typed prompt is its high_level_description,
  Layout to Image fills its boxes (elements_data), Text to image sends none (user 30.11.: "Auch Text to image")
- presets Quality / Default / Turbo in the Scheduler field (user 30.11.): steps, mu and std of the template
- the files: size and SHA-256 as Hugging Face lists them; behind MOSS in the pick list (user 30.11.)

    python tests/test_ideogram.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import bridge, layout, manifest, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

WF = ROOT / "workflows" / "ideogram4-t2i.json"
WF_LAY = ROOT / "workflows" / "ideogram4-layout.json"
MODELS = {"ideogram4_int8_convrot.safetensors": "a9164002943463b4c7b2abd88c82a488c088acc35762651e4d8604d6ce4a163d",
          "ideogram4_unconditional_int8_convrot.safetensors": "cd03ed94f244c9cb705e7d30ca0f40b5f5b004bb20674117adff88d16416c23d"}
BUILDER = "Ideogram4PromptBuilderKJ"


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def run(mode, wf=WF, enhance=False, **kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    req = Request(mode=mode, workflow=str(wf), preset="X", run_no=1, enhance=enhance, layer_mask="none", native=True, **kw)
    req.params = workflows.GenParams(prompt="a poster saying \"OPEN\"", seed=5)
    res = b.run(req)
    return b.comfy.graphs[0], res


def main():
    # the graph: the template's recipe, the builder in front of the encoder, nothing of a writer
    g = workflows.load_template(WF_LAY)
    assert links_ok(g) and not bridge.mask_is_used(g)
    unets = sorted(n["inputs"]["unet_name"] for n in g.values() if n["class_type"] == "UNETLoader")
    assert unets == sorted(MODELS), unets
    clip = by_class(g, "CLIPLoader")
    assert (clip["clip_name"], clip["type"]) == ("qwen3vl_8b_int8_convrot.safetensors", "ideogram4"), clip
    assert by_class(g, "VAELoader")["vae_name"] == "flux2-vae.safetensors"
    guide, over = by_class(g, "DualModelGuider"), by_class(g, "CFGOverride")
    assert guide["cfg"] == 7 and (over["cfg"], over["start_percent"], over["end_percent"]) == (3, 0.7, 1), (guide, over)
    assert g[guide["model"][0]]["class_type"] == "CFGOverride" and g[guide["negative"][0]]["class_type"] == "ConditioningZeroOut"
    assert g[guide["model_negative"][0]]["inputs"]["unet_name"] == "ideogram4_unconditional_int8_convrot.safetensors"
    enc = by_class(g, "CLIPTextEncode")
    assert g[enc["text"][0]]["class_type"] == BUILDER
    b = by_class(g, BUILDER)
    assert (b["style"], b["output_format"], b["coord_mode"], b["bbox_order"], b["elements_data"]) == ("none", "compact", "normalized", "yx", "[]")
    assert not workflows.prompt_writers(g) and workflows.size_multiple(g) == 16
    vals = workflows.sampler_values(g)
    assert (vals["steps"], vals["cfg"], vals["sampler"], vals["scheduler"]) == (20, 7, "euler", "Default"), vals

    # presets: steps, mu and std of the template; a typed Steps value wins over the preset's
    assert workflows.IDEOGRAM_PRESETS == {"Quality": (48, 0.0, 1.5), "Default": (20, 0.0, 1.75), "Turbo": (12, 0.5, 1.75)}
    for name, (steps, mu, std) in workflows.IDEOGRAM_PRESETS.items():
        x = json.loads(json.dumps(g))
        workflows._set_custom(x, None, None, None, name)
        s = by_class(x, "Ideogram4Scheduler")
        assert (s["steps"], s["mu"], s["std"]) == (steps, mu, std), (name, s)
        assert workflows.sampler_values(x)["scheduler"] == name
    x = json.loads(json.dumps(g))
    workflows._set_custom(x, 30, None, None, "Turbo")
    assert by_class(x, "Ideogram4Scheduler")["steps"] == 30

    # the files and the lock
    for name, sha in MODELS.items():
        f = manifest.FILES[name]
        assert f.kind == "unet" and f.size == 9583465712 and f.sha256 == sha, f
        assert f.url == f"https://huggingface.co/Comfy-Org/Ideogram-4/resolve/main/diffusion_models/{name}", f.url
    assert set(manifest.tab_required("ideogram")) == set(MODELS) | {"qwen3vl_8b_int8_convrot.safetensors", "flux2-vae.safetensors"}
    assert set(manifest.mode_nodes("ideogram", "layout")) == {BUILDER, "Ideogram4Scheduler", "DualModelGuider"}
    assert set(manifest.mode_nodes("ideogram", "txt2img")) == {"TextGenerate", "Ideogram4Scheduler", "DualModelGuider"}
    assert "KJNodes" in manifest.node_pack(BUILDER)[0] and manifest.node_pack("Ideogram4Scheduler")[0].startswith("ComfyUI itself")

    # the model: behind MOSS, Text to image and Layout to Image on the same graph, no writer
    m = models.BY_KEY["ideogram"]
    assert m.label == "Ideogram 4" and models.SHORT["ideogram"] == "Ideogram" and set(m.requires) == set(manifest.tab_required("ideogram"))
    assert list(m.modes) == ["txt2img", "layout"] and m.max_refs == 0
    assert models.PICK_ORDER.index(m) == models.PICK_ORDER.index(models.FLUX3) + 1      # alphabetical (user 8.12.)
    assert (m.modes["txt2img"].workflow, m.modes["layout"].workflow) == (WF.name, WF_LAY.name) and m.modes["layout"].run_as == "txt2img"
    assert m.modes["txt2img"].writer_always and not m.modes["layout"].writer_always
    assert models.model_for_workflow(WF.name) is m
    assert layout.BUILDERS["ideogram"] == BUILDER and layout.MODEL_TYPES["ideogram"] == ("object", "text")

    # Text to image (user 1.12., C1b): Ideogram's own encoder writes the JSON with PxC's short instruction, no builder
    t = workflows.load_template(WF)
    assert links_ok(t) and BUILDER not in {n["class_type"] for n in t.values()}
    gen = by_class(t, "TextGenerate")
    assert t[gen["clip"][0]]["inputs"]["clip_name"] == "qwen3vl_8b_int8_convrot.safetensors"
    assert t[by_class(t, "CLIPTextEncode")["text"][0]]["class_type"] == "TextGenerate"
    assert gen["sampling_mode.temperature"] == 0.7 and gen["thinking"] is False
    import live_ideogram_writer_probe2 as probe
    assert t[gen["system_prompt"][0]]["inputs"]["value"] == probe.SHORT_SYSTEM
    assert workflows.prompt_writers(t) and workflows.writer_samples(t)
    assert workflows.ratio_text(1024, 768) == "4:3" and workflows.ratio_text(1024, 1024) == "1:1" and workflows.ratio_text(0, 5) == "1:1"
    g, res = run("txt2img", enhance=True)     # the window always sends the writer on here (writer_always)
    reps = {n["inputs"]["find"]: n["inputs"]["replace"] for n in g.values() if n["class_type"] == "StringReplace"}
    lat, sch = by_class(g, "EmptyFlux2LatentImage"), by_class(g, "Ideogram4Scheduler")
    assert reps["{input text}"] == "a poster saying \"OPEN\"" and reps["{ratio}"] == workflows.ratio_text(lat["width"], lat["height"]), reps
    assert (lat["width"], lat["height"]) == (sch["width"], sch["height"]), (lat, sch)
    assert by_class(g, "RandomNoise")["noise_seed"] == 5 and res["layers"], res

    # Layout to Image: the boxes go into the graph's own builder (no second one)
    lay = {"meta": "", "boxes": [layout.new_box(0.1, 0.2, 0.5, 0.3, "text") | {"text": "OPEN", "desc": "red letters"},
                                 layout.new_box(0.6, 0.5, 0.3, 0.4) | {"desc": "a cat", "palette": ["#ff0000"]}]}
    g, res = run("txt2img", wf=WF_LAY, box_layout=lay, layout_builder=BUILDER)     # the window sends Layout to Image as txt2img (run_as)
    b = by_class(g, BUILDER)
    boxes = json.loads(b["elements_data"])
    assert [x["type"] for x in boxes] == ["text", "object"] and boxes[0]["text"] == "OPEN" and boxes[1]["palette"] == ["#ff0000"], boxes
    assert b["high_level_description"] == "a poster saying \"OPEN\"" and res["layers"], res
    print("ALL OK (Ideogram 4)")


if __name__ == "__main__":
    main()
