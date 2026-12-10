# tags: ideogram, t2i, edit, models
"""Ideogram 4.6, Text to image, Edit image and Layout to Image (user 9.12.: its own place next to Ideogram 4; docs/plan/ideogram-46.md).

- the graphs follow the Comfy templates of 4.6: one int8 ConvRot model, no CFG and no second model (a CFGGuider at
  CFG 1 with an empty negative, as the template's BasicGuider; the CFG field is grey, pc_cfg_fixed),
  Ideogram4Scheduler 12 steps with mu 1.25, std 2.25, alpha 0.25, the Qwen3-VL 8B int8 encoder and the Flux 2 VAE
- the prompt writer is Ideogram46MagicPrompt with its LoRA on the encoder only (user 9.12.: "Magic Prompt, abschaltbar"):
  Enhance on = it writes the caption, off = the typed text goes into the encoder as it is
- Edit: the picture as the reference (ReferenceMultiLatent) and Ideogram46Snapback against the original picture
- the Ideogram 4 presets never touch the 4.6 scheduler (its field is grey)
- the files: size and SHA-256 of the files on Hugging Face (ideogram-ai/Ideogram-4.6-dev-Comfy, gated)

    python tests/test_ideogram46.py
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

WF = ROOT / "workflows" / "ideogram46-t2i.json"
WF_EDIT = ROOT / "workflows" / "ideogram46-edit.json"
WF_LAY = ROOT / "workflows" / "ideogram46-layout.json"
BUILDER = "Ideogram4PromptBuilderKJ"
UNET, LORA = "ideogram_4.6_int8_convrot.safetensors", "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors"
FILES = {UNET: ("unet", 9588217306, "065b12b2ccd96cf7a79a89d8bb8bd932e7fd756b24ed249c980d1a712042d5af", "diffusion_models"),
         LORA: ("lora", 840052936, "6619532aa6cd3ee869a5efeb7f808b35fbdf48c0e96e52bcba24fdcedf2670c0", "loras")}
PROMPT = "a poster saying \"OPEN\""


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def classes(g):
    return {n["class_type"] for n in g.values()}


def run(mode, wf, enhance):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    req = Request(mode=mode, workflow=str(wf), preset="X", run_no=1, enhance=enhance, layer_mask="none",
                  native=mode == "txt2img", sampler_override={"scheduler": "Turbo"})   # a preset left from Ideogram 4: nothing
    req.params = workflows.GenParams(prompt=PROMPT, seed=5)
    res = b.run(req)
    return b.comfy.graphs[0], res


def common(g):
    assert links_ok(g) and not bridge.mask_is_used(g)
    assert by_class(g, "UNETLoader")["unet_name"] == UNET and workflows.size_multiple(g) == 32
    clip = by_class(g, "CLIPLoader")
    assert (clip["clip_name"], clip["type"]) == ("qwen3vl_8b_int8_convrot.safetensors", "ideogram4"), clip
    assert by_class(g, "VAELoader")["vae_name"] == "flux2-vae.safetensors"
    lora = by_class(g, "LoraLoader")
    assert (lora["lora_name"], lora["strength_model"], lora["strength_clip"]) == (LORA, 0, 1), lora
    mp = by_class(g, "Ideogram46MagicPrompt")
    assert mp["clip"] == [next(k for k, n in g.items() if n["class_type"] == "LoraLoader"), 1]
    assert (mp["seed"], mp["max_length"], mp["temperature"], mp["top_k"], mp["top_p"]) == (42, 8192, 0.7, 20, 0.8), mp
    enc = by_class(g, "CLIPTextEncode")
    assert g[enc["clip"][0]]["class_type"] == "CLIPLoader"            # the encoder without the LoRA, as the template
    assert g[enc["text"][0]]["class_type"] == "Ideogram46MagicPrompt"
    assert "DualModelGuider" not in classes(g) and "CFGOverride" not in classes(g)
    s = by_class(g, "Ideogram4Scheduler")
    assert (s["steps"], s["mu"], s["std"], s["alpha"]) == (12, 1.25, 2.25, 0.25), s
    assert workflows.prompt_writers(g) and workflows.writer_samples(g) is not None
    vals = workflows.sampler_values(g)
    assert vals["steps"] == 12 and vals["sampler"] == "euler" and "scheduler" not in vals, vals   # no Ideogram 4 presets
    assert vals["cfg"] == 1 and workflows.cfg_fixed(g) and by_class(g, "CFGGuider")["model"][0] == "1"
    x = json.loads(json.dumps(g))
    workflows._set_custom(x, None, None, None, "Quality")
    assert by_class(x, "Ideogram4Scheduler") == s


def main():
    # Text to image
    t = workflows.load_template(WF)
    common(t)
    gd = by_class(t, "CFGGuider")
    assert gd["positive"][0] == next(k for k, n in t.items() if n["class_type"] == "CLIPTextEncode")
    assert t[gd["negative"][0]]["class_type"] == "ConditioningZeroOut"
    assert "pc:size" in t[next(k for k, n in t.items() if n["class_type"] == "Ideogram46MagicPrompt")]["_meta"]["title"]
    g, res = run("txt2img", WF, enhance=True)
    mp, lat, sch = by_class(g, "Ideogram46MagicPrompt"), by_class(g, "EmptyFlux2LatentImage"), by_class(g, "Ideogram4Scheduler")
    assert mp["prompt"] == PROMPT and (mp["width"], mp["height"]) == (lat["width"], lat["height"]) == (sch["width"], sch["height"])
    assert (sch["mu"], sch["std"]) == (1.25, 2.25) and by_class(g, "RandomNoise")["noise_seed"] == 5 and res["layers"], res
    g, res = run("txt2img", WF, enhance=False)          # Enhance off: the typed text as it is, no Magic Prompt
    assert "Ideogram46MagicPrompt" not in classes(g) and by_class(g, "CLIPTextEncode")["text"] == PROMPT and res["layers"]

    # Edit image: the picture as the reference, Snapback against the original
    e = workflows.load_template(WF_EDIT)
    common(e)
    img = next(k for k, n in e.items() if n["class_type"] == "LoadImage")
    assert "pc:image" in e[img]["_meta"]["title"]
    ref = by_class(e, "ReferenceMultiLatent")
    assert e[by_class(e, "CFGGuider")["negative"][0]]["class_type"] == "ReferenceMultiLatent"
    assert ref["resolution"] == "keep resolution" and e[ref["images.image0"][0]]["class_type"] == "ResizeImageMaskNode"
    assert by_class(e, "Ideogram46MagicPrompt")["images.image1"] == [img, 0]
    snap = by_class(e, "Ideogram46Snapback")
    assert snap["reference"] == [img, 0] and e[snap["image"][0]]["class_type"] == "VAEDecode"
    assert (snap["change_threshold"], snap["blur"], snap["feather"], snap["shade_match"]) == (15, 8, 60, True), snap
    out = next(k for k, n in e.items() if "pc:output" in n["_meta"]["title"])
    assert e[out]["inputs"]["images"][0] == next(k for k, n in e.items() if n["class_type"] == "Ideogram46Snapback")
    g, res = run("edit", WF_EDIT, enhance=True)
    assert by_class(g, "Ideogram46MagicPrompt")["prompt"] == PROMPT and res["layers"], res
    g, res = run("edit", WF_EDIT, enhance=False)
    assert "Ideogram46MagicPrompt" not in classes(g) and by_class(g, "CLIPTextEncode")["text"] == PROMPT and res["layers"]

    # Layout to Image (user 9.12.): the builder's JSON straight into the encoder, no Magic Prompt, no LoRA
    g = workflows.load_template(WF_LAY)
    assert links_ok(g) and {"Ideogram46MagicPrompt", "LoraLoader"}.isdisjoint(classes(g)) and not workflows.prompt_writers(g)
    assert g[by_class(g, "CLIPTextEncode")["text"][0]]["class_type"] == BUILDER and by_class(g, "UNETLoader")["unet_name"] == UNET
    b = by_class(g, BUILDER)
    assert (b["output_format"], b["coord_mode"], b["bbox_order"], b["elements_data"]) == ("compact", "normalized", "yx", "[]")
    s = by_class(g, "Ideogram4Scheduler")
    assert (s["steps"], s["mu"], s["std"], s["alpha"]) == (12, 1.25, 2.25, 0.25) and workflows.cfg_fixed(g)
    lay = {"meta": "", "boxes": [layout.new_box(0.1, 0.2, 0.5, 0.3, "text") | {"text": "OPEN", "desc": "red letters"},
                                 layout.new_box(0.6, 0.5, 0.3, 0.4) | {"desc": "a cat"}]}
    pc, _, br = T.make(tempfile.mkdtemp(), with_sel=False)
    br.comfy = T.FakeComfy()
    req = Request(mode="txt2img", workflow=str(WF_LAY), preset="X", run_no=1, enhance=True, layer_mask="none", native=True,
                  box_layout=lay, layout_builder=BUILDER)
    req.params = workflows.GenParams(prompt=PROMPT, seed=5)
    res = br.run(req)
    b = by_class(br.comfy.graphs[0], BUILDER)
    assert [x["type"] for x in json.loads(b["elements_data"])] == ["text", "object"] and b["high_level_description"] == PROMPT
    assert res["layers"], res

    # the files, the lock, the model
    for name, (kind, size, sha, folder) in FILES.items():
        f = manifest.FILES[name]
        assert (f.kind, f.size, f.sha256) == (kind, size, sha), f
        assert f.url == f"https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy/resolve/main/{folder}/{name}", f.url
        assert f.note.startswith("gated"), f.note
    assert set(manifest.tab_required("ideogram46")) == {UNET, "qwen3vl_8b_int8_convrot.safetensors", "flux2-vae.safetensors"}
    for mode in ("txt2img", "edit", "inpaint"):            # the LoRA: every function with the Magic Prompt, not Layout to Image
        assert LORA in manifest.mode_required("ideogram46", mode), mode
    assert LORA not in manifest.mode_required("ideogram46", "layout")
    assert set(manifest.mode_nodes("ideogram46", "layout")) == {BUILDER, "Ideogram4Scheduler"}
    assert set(manifest.mode_nodes("ideogram46", "txt2img")) == {"Ideogram46MagicPrompt", "Ideogram4Scheduler"}
    assert set(manifest.mode_nodes("ideogram46", "edit")) == {"Ideogram46MagicPrompt", "Ideogram46Snapback", "ReferenceMultiLatent"}
    m = models.BY_KEY["ideogram46"]
    assert m.label == "Ideogram 4.6" and models.SHORT["ideogram46"] == "Ideogram 4.6" and set(m.requires) == set(manifest.tab_required("ideogram46"))
    assert list(m.modes) == ["txt2img", "edit", "inpaint", "layout", "multi_edit", "remove", "outpaint"]
    # 10.12. (user, after the probe): Multi image edit, Fill with a reference, Remove and Expand with Context 100 %, all on
    # the Edit graph with three pc:ref slots; the LoRA as every Magic Prompt function
    assert m.max_refs == 3 and m.tag_style == "image {n}" and models.offers_fill_ref(m)
    for mode in ("multi_edit", "remove", "outpaint"):
        assert m.modes[mode].workflow == WF_EDIT.name and LORA in manifest.mode_required("ideogram46", mode), mode
    assert m.modes["multi_edit"].run_as == "edit" and m.modes["outpaint"].settings["context"] == 1.0
    rem = m.modes["remove"]
    assert rem.remove_text and rem.remove_fix and not rem.remove_style and rem.settings["base_res"] == 1536
    g = workflows.load_template(str(WF_EDIT))
    assert workflows.ref_slot_count(g) == 3
    for i in (1, 2, 3):        # each slot feeds the reference latent (image0 = the picture) and the Magic Prompt (image1 = it)
        assert g["59"]["inputs"][f"images.image{i}"] == [str(300 + i), 0] and g["7"]["inputs"][f"images.image{i + 1}"] == [str(300 + i), 0]
    workflows.drop_ref_slot(g, 1)          # no reference: the graph is the one of Edit and Fill before 10.12.
    assert workflows.ref_slot_count(g) == 0 and not any(k.startswith("images.image") and k != "images.image0" for k in g["59"]["inputs"])
    assert list(k for k in g["7"]["inputs"] if k.startswith("images.")) == ["images.image1"]
    fill = m.modes["inpaint"]      # Fill (user 9.12.: "Flux 3 + leeres Feld")
    assert fill.workflow == WF_EDIT.name and fill.fill_empty == "flat" and not fill.fill_box and not fill.fill_object_mask
    assert {k: fill.settings[k] for k in ("base_res", "context", "feather_pct", "layer_mask")} == {
        "base_res": 1536, "context": 0.4, "feather_pct": 10.0, "layer_mask": "soft"}, fill.settings
    assert LORA in manifest.mode_required("ideogram46", "inpaint")
    assert m.modes["layout"].workflow == WF_LAY.name and m.modes["layout"].run_as == "txt2img"
    assert layout.BUILDERS["ideogram46"] == BUILDER and layout.MODEL_TYPES["ideogram46"] == ("object", "text")
    assert not m.modes["txt2img"].writer_always and not m.modes["edit"].writer_always     # Enhance decides (user 9.12.)
    assert models.PICK_ORDER.index(m) == models.PICK_ORDER.index(models.BY_KEY["ideogram"]) + 1     # alphabetical
    assert models.model_for_workflow(WF.name) is m and models.model_for_workflow(WF_EDIT.name) is m
    print("ALL OK (Ideogram 4.6)")


if __name__ == "__main__":
    main()
