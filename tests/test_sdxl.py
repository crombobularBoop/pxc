# tags: sdxl, t2i, workflows, models
"""SDXL: any SDXL checkpoint, Text to image only (user 30.11.; docs/plan/sdxl-varianten.md).

SX1, the graph workflows/sdxl-t2i.json (core nodes only):
- CheckpointLoaderSimple (pc:checkpoint) -> CLIPSetLastLayer (clip skip, start -1) and ModelSamplingDiscrete (v-prediction,
  dropped for "auto") -> CLIPTextEncode pc:prompt / pc:negative -> EmptyLatentImage pc:latent -> KSampler pc:sampler
  (dpmpp_2m / karras, 30 steps, CFG 5) -> VAEDecode with the checkpoint's VAE -> pc:output
- fill_sdxl: clip skip, prediction and the user's LoRAs as a LoraLoader chain (model and CLIP) behind the checkpoint
- a run: the checkpoint, prompt and negative land in their nodes, the size is the SDXL size nearest the canvas shape, the
  Denoise of Text to image (image to image) works on its KSampler

SX2, the detection (pccomfy/sdxl.py, choice 1A): only the header of each local checkpoint file is read; SDXL = weights named
conditioner.embedders.1.*; SD 1.5, a SAM-like file, a broken file and a pickle file are no SDXL; the extra folders of
extra_model_paths.yaml count; network mode (no folder) = every checkpoint, unfiltered.

SX3, the model "SDXL": Text to image only, no fixed files (free once one SDXL checkpoint is found and not hidden), no prompt
writer, live preview with taesdxl (user 3.12.); shown since SX5 (the tenth model); the hooks for SX4 / SX5 (hidden checkpoints, the chosen
one, settings per checkpoint).

SX8, value presets per checkpoint (user 3.12.): Standard, Fast (few steps), Illustration, Illustration (v-prediction), Custom;
the suggestion from the file name and the header's v_pred mark; the user's pick wins; Clip skip and Prediction of a run.

    python tests/test_sdxl.py
"""
import sys
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import bridge, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

WF = ROOT / "workflows" / "sdxl-t2i.json"
CORE = {"CheckpointLoaderSimple", "CLIPSetLastLayer", "ModelSamplingDiscrete", "CLIPTextEncode", "EmptyLatentImage",
        "KSampler", "VAEDecode", "PreviewImage", "LoraLoader"}


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def ids(g, cls):
    return [nid for nid, n in g.items() if n["class_type"] == cls]


def run(**kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    params = workflows.GenParams(prompt="a lighthouse at dusk", negative=kw.pop("negative", ""),
                                 checkpoint=kw.pop("checkpoint", "my_sdxl.safetensors"), seed=7)
    req = Request(mode="txt2img", workflow=str(WF), preset="X", run_no=1, enhance=False, layer_mask="none", native=True, **kw)
    req.params = params
    res = b.run(req)
    run.bridge = b
    return b.comfy.graphs[0], res


def graph_checks():
    g = workflows.load_template(WF)
    assert links_ok(g) and {n["class_type"] for n in g.values()} <= CORE, {n["class_type"] for n in g.values()}
    assert workflows.is_sdxl(g) and not workflows.prompt_writers(g) and not workflows.lora_switches(g)
    assert workflows.sampler_values(g) == {"steps": 30, "cfg": 5.0, "denoise": 1.0, "sampler": "dpmpp_2m", "scheduler": "karras"}
    assert by_class(g, "CLIPSetLastLayer")["stop_at_clip_layer"] == -1
    assert by_class(g, "VAEDecode")["vae"] == [ids(g, "CheckpointLoaderSimple")[0], 2]      # the checkpoint's own VAE
    assert workflows.size_list(g) == list(workflows.SDXL_SIZES) and workflows.size_multiple(g) == 64
    titles = " ".join(n.get("_meta", {}).get("title", "") for n in g.values())
    for tag in ("pc:checkpoint", "pc:prompt", "pc:negative", "pc:latent", "pc:sampler", "pc:output"):
        assert tag in titles, tag
    assert not workflows.is_sdxl(workflows.load_template(ROOT / "workflows" / "ming-image-t2i.json"))

    # auto: ModelSamplingDiscrete leaves, the sampler takes the checkpoint's model; v-prediction keeps it
    a = workflows.fill_sdxl(g)
    assert not ids(a, "ModelSamplingDiscrete") and links_ok(a) and by_class(a, "KSampler")["model"] == [ids(a, "CheckpointLoaderSimple")[0], 0]
    v = workflows.fill_sdxl(g, prediction="v-prediction", zsnr=True)
    ms = by_class(v, "ModelSamplingDiscrete")
    assert (ms["sampling"], ms["zsnr"]) == ("v_prediction", True) and by_class(v, "KSampler")["model"] == [ids(v, "ModelSamplingDiscrete")[0], 0]
    assert ids(g, "ModelSamplingDiscrete"), "fill_sdxl works on a copy"

    # clip skip: -2 as typed, "2" as other programs write it, out of range clamped, broken = off
    assert [workflows.clip_skip_value(x) for x in (-2, 2, "3", -99, 0, "x", None)] == [-2, -2, -3, -24, -1, -1, -1]
    assert by_class(workflows.fill_sdxl(g, clip_skip=-2), "CLIPSetLastLayer")["stop_at_clip_layer"] == -2
    # off (-1) drops CLIPSetLastLayer: -1 on it moves SDXL's text encoders to their last layer instead of the penultimate one
    # SDXL reads (ComfyUI's default without the node); anime checkpoints gave colour blobs (sdxl-fix, 3.12.)
    for off in (-1, None, "x"):
        o = workflows.fill_sdxl(g, clip_skip=off)
        assert not ids(o, "CLIPSetLastLayer") and links_ok(o), off
        assert {tuple(n["inputs"]["clip"]) for n in o.values() if n["class_type"] == "CLIPTextEncode"} == {
            (ids(o, "CheckpointLoaderSimple")[0], 1)}

    # LoRAs: a LoraLoader chain behind the checkpoint, model and CLIP; clip skip and the sampler read its end
    lo = workflows.fill_sdxl(g, loras=[("a.safetensors", 0.8), ("b.safetensors", 0.5), ("", 1.0)])
    chain = ids(lo, "LoraLoader")
    assert len(chain) == 2 and links_ok(lo)
    first, second = (lo[i]["inputs"] for i in chain)
    ck = ids(lo, "CheckpointLoaderSimple")[0]
    assert first["model"] == [ck, 0] and first["clip"] == [ck, 1] and first["strength_clip"] == 0.8
    assert second["model"] == [chain[0], 0] and second["clip"] == [chain[0], 1] and second["lora_name"] == "b.safetensors"
    assert not ids(lo, "CLIPSetLastLayer") and by_class(lo, "KSampler")["model"] == [chain[1], 0]
    assert {tuple(n["inputs"]["clip"]) for n in lo.values() if n["class_type"] == "CLIPTextEncode"} == {(chain[1], 1)}
    ls = workflows.fill_sdxl(g, clip_skip=-2, loras=[("a.safetensors", 0.8)])
    assert by_class(ls, "CLIPSetLastLayer")["clip"] == [ids(ls, "LoraLoader")[0], 1] and links_ok(ls)
    assert by_class(lo, "VAEDecode")["vae"] == [ck, 2]          # the VAE stays the checkpoint's
    lv = workflows.fill_sdxl(g, prediction="v-prediction", loras=[("a.safetensors", 1.0)])
    assert by_class(lv, "ModelSamplingDiscrete")["model"] == [ids(lv, "LoraLoader")[0], 0]
    other = workflows.load_template(ROOT / "workflows" / "ming-image-t2i.json")
    assert workflows.fill_sdxl(other, loras=[("a.safetensors", 1.0)]) == other     # no SDXL graph: unchanged
    # RescaleCFG (SX8, the v-prediction preset): right before the sampler, after the LoRAs and ModelSamplingDiscrete
    assert not ids(workflows.fill_sdxl(g), "RescaleCFG") and not ids(workflows.fill_sdxl(g, rescale=0), "RescaleCFG")
    rc = workflows.fill_sdxl(g, prediction="v-prediction", loras=[("a.safetensors", 1.0)], rescale=0.7)
    (rid,) = ids(rc, "RescaleCFG")
    assert rc[rid]["inputs"]["multiplier"] == 0.7 and by_class(rc, "KSampler")["model"] == [rid, 0]
    assert rc[rid]["inputs"]["model"] == [ids(rc, "ModelSamplingDiscrete")[0], 0]
    assert by_class(workflows.fill_sdxl(g, rescale=0.7), "RescaleCFG")["model"] == [ids(g, "CheckpointLoaderSimple")[0], 0]

    # the SDXL sizes: the shape nearest the canvas
    S = workflows.SDXL_SIZES
    assert workflows.snap_size(1000, 1000, S) == (1024, 1024)
    assert workflows.snap_size(3000, 2000, S) == (1216, 832) and workflows.snap_size(2000, 3000, S) == (832, 1216)
    assert workflows.snap_size(1920, 1080, S) == (1344, 768) and workflows.snap_size(4000, 1000, S) == (1536, 640)
    assert workflows.snap_size(1300, 1000, S) == (1152, 896) and workflows.snap_size(10, 20, []) == (10, 20)


def run_checks():
    g, res = run(negative="blurry, low quality")
    assert res["layers"], res
    assert by_class(g, "CheckpointLoaderSimple")["ckpt_name"] == "my_sdxl.safetensors"
    texts = {n["_meta"]["title"]: n["inputs"]["text"] for n in g.values() if n["class_type"] == "CLIPTextEncode"}
    assert texts == {"pc:prompt Prompt": "a lighthouse at dusk", "pc:negative Negative prompt": "blurry, low quality"}, texts
    lat = by_class(g, "EmptyLatentImage")
    assert (lat["width"], lat["height"]) == workflows.snap_size(T.W, T.H, workflows.SDXL_SIZES) == (1344, 768), lat
    assert by_class(g, "KSampler")["seed"] == 7 and not ids(g, "ModelSamplingDiscrete")      # auto by default
    assert not ids(g, "CLIPSetLastLayer") and links_ok(g)        # clip skip off by default: SDXL's own layer (sdxl-fix)
    # runs.jsonl names the checkpoint and its clip skip and prediction (sdxl-fix, 3.12.: the user's runs did not say which)
    rec = json.loads((run.bridge.exchange / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert (rec["checkpoint"], rec["clip_skip"], rec["prediction"]) == ("my_sdxl.safetensors", -1, "auto"), rec

    # an empty negative stays empty; the checkpoint's settings and LoRAs come from the request
    g, _ = run(clip_skip=-2, prediction="v-prediction", loras=[("style.safetensors", 0.7)])
    assert by_class(g, "CLIPSetLastLayer")["stop_at_clip_layer"] == -2 and by_class(g, "ModelSamplingDiscrete")["sampling"] == "v_prediction"
    assert by_class(g, "LoraLoader")["lora_name"] == "style.safetensors" and not ids(g, "LoraLoaderModelOnly")
    assert [n["inputs"]["text"] for n in g.values() if n["class_type"] == "CLIPTextEncode" and "negative" in n["_meta"]["title"]] == [""]

    # the Denoise of Text to image: the KSampler starts from the picture
    g, _ = run(start_denoise=0.6)
    ks = by_class(g, "KSamplerAdvanced")      # G32: from a start step, not the KSampler's denoise
    assert (ks["steps"], ks["start_at_step"]) == (50, 20) and g[ks["latent_image"][0]]["class_type"] == "VAEEncode", ks
    assert bridge.starts_from_image(Request(mode="txt2img", params=workflows.GenParams(), start_denoise=0.6))


def st_file(path: Path, keys, data: bytes = b"\0\0") -> Path:
    """A tiny safetensors file: the 8-byte length, the JSON header with ``keys`` (each 1 x F16), the data."""
    import json
    import struct
    head = json.dumps({k: {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]} for k in keys}).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(head)) + head + data)
    return path


SDXL_KEYS = ("conditioner.embedders.0.transformer.text_model.final_layer_norm.weight",
             "conditioner.embedders.1.model.ln_final.weight", "model.diffusion_model.out.2.weight",
             "first_stage_model.decoder.conv_in.weight")      # a whole checkpoint: text encoders and VAE (CM4 runs only those)
SD15_KEYS = ("cond_stage_model.transformer.text_model.final_layer_norm.weight", "model.diffusion_model.out.2.weight")
SAM_KEYS = ("detector.backbone.vision_backbone.trunk.blocks.0.attn.qkv.weight", "tracker.maskmem_backbone.pix_feat_proj.weight")


def detection_checks():
    from pccomfy import inventory, sdxl
    tmp = Path(tempfile.mkdtemp())
    models = tmp / "ComfyUI" / "models"
    ck = models / "checkpoints"
    st_file(ck / "juggernaut.safetensors", SDXL_KEYS)
    st_file(ck / "sub" / "other_xl.safetensors", SDXL_KEYS)
    st_file(ck / "sd15.safetensors", SD15_KEYS)
    st_file(ck / "sam3.1_multiplex_fp16.safetensors", SAM_KEYS)
    (ck / "broken.safetensors").write_bytes(b"\xff" * 40)                # no valid header
    (ck / "short.safetensors").write_bytes(b"\x10\0\0")                  # shorter than the 8-byte length
    st_file(ck / "old.ckpt", SDXL_KEYS)                                  # pickle files are never opened
    extra = tmp / "elsewhere" / "ckpts"
    st_file(extra / "far_xl.safetensors", SDXL_KEYS)
    (models.parent / "extra_model_paths.yaml").write_text(f"mine:\n  base_path: {tmp / 'elsewhere'}\n  checkpoints: ckpts\n",
                                                          encoding="utf-8")

    assert sdxl.is_sdxl_header({"conditioner.embedders.1.model.x": {}}) and not sdxl.is_sdxl_header({}) and not sdxl.is_sdxl_header(None)
    assert sdxl.is_sdxl_file(ck / "juggernaut.safetensors") and not sdxl.is_sdxl_file(ck / "sd15.safetensors")
    assert not any(sdxl.is_sdxl_file(ck / n) for n in ("sam3.1_multiplex_fp16.safetensors", "broken.safetensors",
                                                         "short.safetensors", "old.ckpt", "missing.safetensors"))
    assert sdxl.checkpoint_dirs(models) == [ck, extra], sdxl.checkpoint_dirs(models)
    listed = ["broken.safetensors", "juggernaut.safetensors", "old.ckpt", "sam3.1_multiplex_fp16.safetensors", "sd15.safetensors",
              "short.safetensors", "sub\\other_xl.safetensors", "far_xl.safetensors", "gone.safetensors"]
    assert sdxl.detect(listed, models) == ["juggernaut.safetensors", "sub\\other_xl.safetensors", "far_xl.safetensors"]
    assert sdxl.detect(listed, None) == listed           # network mode: every checkpoint, unfiltered (1A)
    assert sdxl.detect([], models) == [] and sdxl.detect(None, None) == []

    # read once: a changed file is read again
    st_file(ck / "sd15.safetensors", SDXL_KEYS, b"\0\0\0")
    assert sdxl.is_sdxl_file(ck / "sd15.safetensors")
    st_file(ck / "sd15.safetensors", SD15_KEYS)

    # the inventory (CM4): the runnable model files; network mode: every safetensors checkpoint counts as SDXL, a pickle file
    # never; with the folder: the recognised ones, PxC's own (SAM 3) left out, the unrecognised ones only in custom_names
    inv = inventory.Inventory({"checkpoint": listed})
    assert inv.models_dir is None and inv.sdxl_checkpoints() == [n for n in listed if n.endswith(".safetensors")
                                                                  and not n.startswith("sam3")], inv.sdxl_checkpoints()
    inv.models_dir = models
    assert inv.sdxl_checkpoints() == ["juggernaut.safetensors", "sub\\other_xl.safetensors", "far_xl.safetensors"]
    assert inv.custom_names() == ["broken.safetensors", "juggernaut.safetensors", "sd15.safetensors", "short.safetensors",
                                  "sub\\other_xl.safetensors", "far_xl.safetensors"], inv.custom_names()
    assert inv.custom_missing("broken.safetensors") == ["not recognised"] and inv.custom_missing("juggernaut.safetensors") == []
    assert inventory.Inventory({"checkpoint": listed}, models_dir=models).sdxl_checkpoints() == inv.sdxl_checkpoints()


def model_checks():
    from pccomfy import config, inventory, manifest, models, sdxl
    m = models.BY_KEY["sdxl"]
    assert m is models.SDXL and m.label == "Your models" and models.SHORT["sdxl"] == "Your models" and m.requires == ()   # CM4
    assert list(m.modes) == ["txt2img"] and m.modes["txt2img"].workflow == WF.name and m.max_refs == 0
    s = m.modes["txt2img"].settings
    assert s["enhance"] is False and s["layer_mask"] == "none" and m.modes["txt2img"].prompt_tip == models.T2I_TIP
    assert m.preview == "taesd" and "taesdxl_decoder.pth" in manifest.TABS["sdxl"].optional     # user 3.12.: taesdxl
    assert manifest.tab_required("sdxl") == () and "sdxl" in manifest.ANY_CHECKPOINT
    assert models.model_for_workflow(WF.name) is m
    # shown since SX5 (3.12.): the tenth model, at the end of the tabs and of the model chip (tentative)
    assert models.MODELS[-1] is m and models.PICK_ORDER[-1] is m and len(models.ALL_MODELS) == 12 and models.PENDING == [models.MING]   # Ming hidden (8.12.)
    assert not hasattr(models, "SDXL_SHOWN")

    listed = ["a_xl.safetensors", "b_xl.safetensors"]
    inv = inventory.Inventory({"checkpoint": listed})
    assert inv.tab_status("sdxl").state == "ready" and inventory.preflight(inv, "sdxl", "txt2img") == []
    none = inventory.Inventory({"checkpoint": []})
    st = none.tab_status("sdxl")
    assert st.state == "missing" and st.missing == (sdxl.ANY_FILE,) and "SDXL checkpoint" in inventory.tooltip_text(st)
    assert inventory.preflight(none, "sdxl", "txt2img") == [f"missing: {inventory._one(sdxl.ANY_FILE)}"]

    # hidden checkpoints and the chosen one (hooks for SX4 / SX5)
    assert sdxl.visible(listed) == listed and sdxl.chosen(listed) == "a_xl.safetensors" and sdxl.chosen([]) == ""
    sdxl.set_chosen("b_xl.safetensors")
    assert sdxl.chosen(listed) == "b_xl.safetensors" and config.get_setting(sdxl.CHOSEN_KEY) == "b_xl.safetensors"
    sdxl.set_hidden("b_xl.safetensors", True)
    assert sdxl.visible(listed) == ["a_xl.safetensors"] and sdxl.chosen(listed) == "a_xl.safetensors"
    sdxl.set_hidden("a_xl.safetensors", True)
    assert inv.tab_status("sdxl").state == "missing" and inventory.preflight(inv, "sdxl", "txt2img")
    sdxl.set_hidden("a_xl.safetensors", False)
    sdxl.set_hidden("b_xl.safetensors", False)
    assert sdxl.hidden() == set() and config.get_setting(sdxl.HIDDEN_KEY) is None
    sdxl.set_chosen("")
    assert sdxl.display_name("sub\\Juggernaut-XL_v9.safetensors") == "sub\\Juggernaut-XL_v9" and sdxl.display_name("x.ckpt") == "x.ckpt"

    # settings per checkpoint (3B): the start values, a saved clip skip wins for that checkpoint only
    assert sdxl.run_settings("a_xl.safetensors") == {"clip_skip": -1, "prediction": "auto"}
    sdxl.set_saved_settings("a_xl.safetensors", {"clip_skip": -2, "prediction": "v-prediction", "steps": 28})
    assert sdxl.run_settings("a_xl.safetensors") == {"clip_skip": -2, "prediction": "v-prediction"}
    assert sdxl.run_settings("b_xl.safetensors") == sdxl.START and sdxl.saved_settings("a_xl.safetensors")["steps"] == 28
    sdxl.set_saved_settings("a_xl.safetensors", None)
    assert config.get_setting(sdxl.SETTINGS_KEY) is None

    # the rows of the gear window (SX4): every checkpoint found is entered once; x deletes a row for good, "+" adds an empty
    # one, its dropdown picks a checkpoint; the model offers only the rows that are found and not hidden
    assert sdxl.entries(listed) == listed and config.get_setting(sdxl.ENTRIES_KEY) is None       # nothing written yet
    assert sdxl.sync(listed) == listed and config.get_setting(sdxl.SEEN_KEY) == listed
    sdxl.delete_entry(0, listed)
    assert sdxl.entries(listed) == ["b_xl.safetensors"] and sdxl.visible(listed) == ["b_xl.safetensors"]
    assert sdxl.sync(listed + ["c_xl.safetensors"]) == ["b_xl.safetensors", "c_xl.safetensors"]     # a new one comes in
    sdxl.add_entry(listed)
    assert sdxl.entries(listed) == ["b_xl.safetensors", "c_xl.safetensors", ""]
    sdxl.set_entry(2, "a_xl.safetensors", listed)
    assert sdxl.visible(listed) == ["b_xl.safetensors", "a_xl.safetensors"]       # c is not found now; the rows' order
    sdxl.set_entry(0, "a_xl.safetensors", listed)
    assert sdxl.visible(listed) == ["a_xl.safetensors"]                            # twice in the rows, once offered
    sdxl.delete_entry(0, listed)
    sdxl.delete_entry(0, listed)
    sdxl.delete_entry(0, listed)
    assert sdxl.entries(listed) == [] and sdxl.visible(listed) == [] and inv.tab_status("sdxl").state == "missing"
    for k in (sdxl.ENTRIES_KEY, sdxl.SEEN_KEY):
        config.set_setting(k, None)
    assert sdxl.visible(listed) == listed


def preset_checks():
    """SX8 (user 3.12.): value presets per checkpoint. PxC suggests one from the file name and the header's marks only; the
    user's pick wins; a preset gives a checkpoint's start values (Clip skip and Prediction of a run too), saved ones win."""
    from pccomfy import config, sdxl
    assert list(sdxl.PRESET_LABELS.values()) == ["Standard", "Fast (few steps)", "Illustration", "Illustration (v-prediction)",
                                                 "Custom"]
    assert set(sdxl.PRESETS) == set(sdxl.PRESET_LABELS)
    std = sdxl.PRESETS[sdxl.STANDARD]
    assert std == {"sampler": "dpmpp_2m", "scheduler": "karras", "steps": 30, "cfg": 5.0, "clip_skip": -1, "prediction": "auto"}
    assert {k: std[k] for k in sdxl.START} == sdxl.START and sdxl.PRESETS[sdxl.CUSTOM] == std
    # the standard preset is the graph's own start values (the window shows the same with or without a preset)
    vals = workflows.sampler_values(workflows.load_template(WF))
    assert {k: vals[k] for k in ("sampler", "scheduler", "steps", "cfg")} == {k: std[k] for k in ("sampler", "scheduler", "steps", "cfg")}
    assert sdxl.PRESETS[sdxl.FAST] == {**std, "sampler": "dpmpp_sde", "steps": 6, "cfg": 2.0}
    ill = {"sampler": "euler_ancestral", "scheduler": "normal", "steps": 28, "cfg": 5.5, "clip_skip": -2, "prediction": "auto"}
    assert sdxl.PRESETS[sdxl.ILLUSTRATION] == ill
    # v-prediction: euler, CFG 4.5, RescaleCFG 0.7 (the probe's best, user 3.12. "alle drei"); no other preset rescales
    assert sdxl.PRESETS[sdxl.ILLUSTRATION_V] == {**ill, "sampler": "euler", "cfg": 4.5, "prediction": "v-prediction",
                                                  "rescale": 0.7}
    assert [k for k, v in sdxl.PRESETS.items() if v.get("rescale")] == [sdxl.ILLUSTRATION_V]

    # CM4: the preset keys name the family ("sdxl:fast"); a pick saved before CM4 ("standard") is the SDXL one
    from pccomfy import custom_model as cm
    X_STANDARD, X_FAST, X_ILLUSTRATION, X_ILLUSTRATION_V, X_CUSTOM = (f"sdxl:{k}" for k in (
        sdxl.STANDARD, sdxl.FAST, sdxl.ILLUSTRATION, sdxl.ILLUSTRATION_V, sdxl.CUSTOM))
    assert sdxl.suggest("") == ""
    # the suggestion from the file name: a few-step word on its own (also with "xl" stuck to it), not inside another word
    for name in ("my_model_lightning.safetensors", "sub\\My-Model_Turbo-v2.safetensors", "my_hyperxl_8step.safetensors",
                 "my_model.LCM.safetensors", "a_TURBOSDXL.safetensors"):
        assert sdxl.suggest(name) == X_FAST, name
    for name in ("my_model.safetensors", "my_hyperrealism_xl.safetensors", "myturbomodel.safetensors",
                 "lightning\\my_model.safetensors"):
        assert sdxl.suggest(name) == X_STANDARD, name
    # ... and from the header's v_pred mark (only with the folder: network mode reads no header)
    tmp = Path(tempfile.mkdtemp())
    ck = tmp / "models" / "checkpoints"
    st_file(ck / "my_model_v.safetensors", SDXL_KEYS + ("v_pred",))
    st_file(ck / "my_model_eps.safetensors", SDXL_KEYS)
    assert sdxl.is_sdxl_file(ck / "my_model_v.safetensors") and sdxl.is_vpred_file(ck / "my_model_v.safetensors")
    assert not sdxl.is_vpred_file(ck / "my_model_eps.safetensors") and not sdxl.is_vpred_file(ck / "gone.safetensors")
    assert sdxl.suggest("my_model_v.safetensors", tmp / "models") == X_ILLUSTRATION_V
    assert sdxl.suggest("my_model_v.safetensors") == X_STANDARD
    assert sdxl.suggest("my_model_eps.safetensors", tmp / "models") == X_STANDARD
    st_file(ck / "my_model_v_turbo.safetensors", SDXL_KEYS + ("v_pred",))
    assert sdxl.suggest("my_model_v_turbo.safetensors", tmp / "models") == X_FAST       # the name first
    # choice A (user 3.12.): the marked file gets the v-prediction values with Prediction auto (ComfyUI reads the mark,
    # no second forcing); a file without the mark under the same preset is forced; RescaleCFG comes with the preset
    vp = cm.PRESETS[X_ILLUSTRATION_V]
    assert sdxl.start_values("my_model_v.safetensors", tmp / "models") == {**vp, "prediction": "auto"}
    assert sdxl.run_settings("my_model_v.safetensors", tmp / "models") == {"clip_skip": -2, "prediction": "auto"}
    assert sdxl.rescale("my_model_v.safetensors", tmp / "models") == 0.7
    sdxl.set_preset("my_model_eps.safetensors", X_ILLUSTRATION_V)
    assert sdxl.start_values("my_model_eps.safetensors", tmp / "models")["prediction"] == "v-prediction"
    assert sdxl.rescale("my_model_eps.safetensors", tmp / "models") == 0.7
    sdxl.set_preset("my_model_eps.safetensors", None)
    assert sdxl.rescale("my_model_eps.safetensors", tmp / "models") == 0.0 and sdxl.rescale("") == 0.0

    # the user's pick wins over the suggestion and is kept per checkpoint; None goes back to the suggestion
    a = "my_model_lightning.safetensors"
    assert sdxl.preset(a) == (X_FAST, True) and sdxl.picked_preset(a) == ""
    assert sdxl.start_values(a) == cm.PRESETS[X_FAST] and sdxl.start_values("") == {}
    sdxl.set_preset(a, X_ILLUSTRATION)
    assert sdxl.preset(a) == (X_ILLUSTRATION, False) and config.get_setting(sdxl.PRESET_KEY) == {a: X_ILLUSTRATION}
    assert sdxl.start_values(a) == ill and sdxl.preset("my_model.safetensors") == (X_STANDARD, True)
    sdxl.set_preset(a, "no such preset")
    assert sdxl.preset(a) == (X_FAST, True) and config.get_setting(sdxl.PRESET_KEY) is None
    sdxl.set_preset(a, X_CUSTOM)
    assert sdxl.preset(a) == (X_CUSTOM, False) and sdxl.start_values(a) == std

    # a run's Clip skip and Prediction: saved over the preset over the start values
    sdxl.set_preset(a, X_ILLUSTRATION_V)
    assert sdxl.run_settings(a) == {"clip_skip": -2, "prediction": "v-prediction"}
    sdxl.set_saved_settings(a, {"clip_skip": -1})
    assert sdxl.run_settings(a) == {"clip_skip": -1, "prediction": "v-prediction"}
    sdxl.set_saved_settings(a, None)
    sdxl.set_preset(a, None)
    assert config.get_setting(sdxl.PRESET_KEY) is None and sdxl.run_settings(a) == sdxl.START

    # G21 (user 3.12.): picking the suggestion is no pick, it stays "(suggested)"; a pick equal to the suggestion saved before
    # counts as the suggestion; deleting the row forgets the pick (added again: the suggestion), another row with it keeps it
    sdxl.set_preset(a, X_STANDARD)
    sdxl.set_preset(a, X_FAST)
    assert config.get_setting(sdxl.PRESET_KEY) is None and sdxl.preset(a) == (X_FAST, True)
    config.set_setting(sdxl.PRESET_KEY, {"plain.safetensors": X_STANDARD})
    assert sdxl.preset("plain.safetensors") == (X_STANDARD, True)
    config.set_setting(sdxl.PRESET_KEY, None)
    found = [a, "plain.safetensors"]
    sdxl.sync(found)
    sdxl.set_preset(a, X_STANDARD)
    sdxl.add_entry(found)
    sdxl.set_entry(2, a, found)                  # a second row with the same checkpoint
    sdxl.delete_entry(2, found)
    assert sdxl.picked_preset(a) == X_STANDARD
    sdxl.delete_entry(0, found)
    assert sdxl.picked_preset(a) == "" and sdxl.preset(a) == (X_FAST, True)
    sdxl.add_entry(found)
    sdxl.set_entry(len(sdxl.entries(found)) - 1, a, found)
    assert sdxl.preset(a) == (X_FAST, True)
    config.set_setting(sdxl.ENTRIES_KEY, None)
    config.set_setting(sdxl.SEEN_KEY, None)

    # G22 (user 4.12.): the values of a preset for the dropdown's tooltip
    # (CM4: the family's key; clip skip as other programs write it, "2" for -2, custom_model.preset_values_text)
    assert sdxl.preset_values_text(X_ILLUSTRATION_V) == (
        "euler · normal · 28 steps · CFG 4.5 · clip skip 2 · prediction v-prediction · RescaleCFG 0.7")
    assert sdxl.preset_values_text(X_STANDARD) == (
        "dpmpp_2m · karras · 30 steps · CFG 5 · clip skip off · prediction auto")
    assert sdxl.preset_values_text("nope") == ""


def main():
    graph_checks()
    run_checks()
    detection_checks()
    model_checks()
    preset_checks()
    print("ALL OK (SDXL)")


if __name__ == "__main__":
    main()
