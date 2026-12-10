# tags: custom, models
"""Custom model (user 4.12.; docs/plan/custom-model.md), CM3: the family of a model file from its safetensors header.

- SD 1.5 (UNet, 768 wide text), SDXL (second text encoder, or a bare UNet with label_emb and 2048 wide text, v_pred mark),
  SD 3.5 (joint_blocks), Flux 1 (double_blocks + img_in), Chroma (distilled_guidance_layer), Anima (llm_adapter), each as a
  checkpoint with text encoders and VAE (bundled) or as the diffusion part alone, with and without the checkpoint prefix
- not recognised: SD 2.x, Flux 2, Chroma Radiance, a SAM-like file, a broken file, a pickle file
- detect: checkpoints first, a checkpoint not recognised stays (warning sign), a diffusion file not recognised goes, PxC's own
  files are skipped, a name with no file goes, network mode lists every checkpoint unread

CM1, the graph of each family (core nodes only, every link to a node of the graph) and its loaders (user 4.12., choice A):
- the separate text encoders and VAE PxC finds in ComfyUI's lists (a fuller T5 first, Flux 1's ae, not Flux 2's VAE), what
  is missing named
- fill_loaders: the checkpoints folder loads with CheckpointLoaderSimple and its own encoders / VAE replace the loaders, a
  diffusion file loads with UNETLoader and gets the found files; the pc:checkpoint tag fills unet_name too

CM2, the presets of each family (user 4.12.: "Ja, so bauen"): every family has its presets and Custom last, labels name the
family, SDXL keeps its SX8 values and gains Pony, the values of the table of 4.12., the suggestion from the file name and the
v_pred mark

    python tests/test_custom_model.py
"""
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pccomfy import custom_model as cm  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def head(*keys, shapes=None):
    shapes = shapes or {}
    return {k: {"dtype": "F16", "shape": shapes.get(k, [1]), "data_offsets": [0, 0]} for k in keys}


def write(path: Path, table: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(table).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw)


P = cm.PREFIX
CKPT_SD15 = head(P + "input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight", "cond_stage_model.transformer.x",
                 "first_stage_model.decoder.x", shapes={P + "input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight": [320, 768]})
CKPT_SD2 = head(P + "input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight", "cond_stage_model.model.x",
                "first_stage_model.decoder.x", shapes={P + "input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight": [320, 1024]})
CKPT_SDXL = head(P + "input_blocks.4.1.transformer_blocks.0.attn2.to_k.weight", P + "label_emb.0.0.weight",
                 "conditioner.embedders.0.x", "conditioner.embedders.1.model.x", "first_stage_model.decoder.x")
CKPT_SDXL_V = dict(CKPT_SDXL, **head("v_pred"))
UNET_SDXL = head("input_blocks.4.1.transformer_blocks.0.attn2.to_k.weight", "label_emb.0.0.weight",
                 shapes={"input_blocks.4.1.transformer_blocks.0.attn2.to_k.weight": [640, 2048]})
CKPT_SD3 = head(P + "joint_blocks.0.context_block.attn.qkv.weight", "text_encoders.clip_l.x", "first_stage_model.decoder.x")
DIFF_SD3 = head("joint_blocks.0.context_block.attn.qkv.weight")
DIFF_FLUX1 = head("double_blocks.0.img_attn.norm.key_norm.scale", "img_in.weight")
CKPT_FLUX1 = head(P + "double_blocks.0.img_attn.norm.key_norm.scale", P + "img_in.weight", "text_encoders.t5xxl.x", "vae.decoder.x")
DIFF_FLUX2 = head("double_blocks.0.img_attn.norm.key_norm.scale", "img_in.weight", "double_stream_modulation_img.lin.weight")
DIFF_CHROMA = head("double_blocks.0.img_attn.norm.key_norm.scale", "img_in.weight", "distilled_guidance_layer.norms.0.scale")
DIFF_RADIANCE = head("double_blocks.0.img_attn.norm.key_norm.scale", "distilled_guidance_layer.norms.0.scale",
                     "nerf_blocks.0.norm.scale")
ANIMA = head(P + "blocks.0.mlp.layer1.weight", P + "llm_adapter.blocks.0.cross_attn.q_proj.weight")
ANIMA_BARE = head("blocks.0.mlp.layer1.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight")
COSMOS = head("blocks.0.mlp.layer1.weight")
SAM = head("detector.backbone.x", "tracker.model.x")


def family_checks():
    f = cm.family_of_header
    cases = [("SD 1.5 checkpoint", CKPT_SD15, cm.SD15, True), ("SDXL checkpoint", CKPT_SDXL, cm.SDXL, True),
             ("SDXL bare UNet", UNET_SDXL, cm.SDXL, False), ("SD 3.5 checkpoint", CKPT_SD3, cm.SD3, True),
             ("SD 3.5 diffusion file", DIFF_SD3, cm.SD3, False), ("Flux 1 diffusion file", DIFF_FLUX1, cm.FLUX1, False),
             ("Flux 1 all-in-one checkpoint", CKPT_FLUX1, cm.FLUX1, True), ("Chroma", DIFF_CHROMA, cm.CHROMA, False),
             ("Anima with the checkpoint prefix", ANIMA, cm.ANIMA, False), ("Anima bare", ANIMA_BARE, cm.ANIMA, False)]
    for name, h, fam, bundled in cases:
        i = f(h)
        check(f"family: {name}", (i.family, i.bundled) == (fam, bundled), repr(i))
    check("family: the SDXL label", f(CKPT_SDXL).label == "SDXL")
    check("family: the v_pred mark is read", f(CKPT_SDXL_V).vpred and not f(CKPT_SDXL).vpred)
    for name, h in [("SD 2.x", CKPT_SD2), ("Flux 2", DIFF_FLUX2), ("Chroma Radiance", DIFF_RADIANCE),
                    ("Cosmos without the Anima adapter", COSMOS), ("SAM", SAM), ("empty", {}), ("None", None)]:
        check(f"not recognised: {name}", f(h) == cm.NONE)


def file_checks():
    with tempfile.TemporaryDirectory() as t:
        md = Path(t) / "models"
        write(md / "checkpoints" / "sdxl.safetensors", CKPT_SDXL)
        write(md / "checkpoints" / "sub" / "dream15.safetensors", CKPT_SD15)
        write(md / "checkpoints" / "sam3.1_multiplex_fp16.safetensors", SAM)
        write(md / "checkpoints" / "odd.safetensors", SAM)
        (md / "checkpoints" / "broken.safetensors").write_bytes(b"\x01\x02")
        (md / "checkpoints" / "old.ckpt").write_bytes(b"pickle")
        write(md / "diffusion_models" / "chroma.safetensors", DIFF_CHROMA)
        write(md / "unet" / "flux1-dev.safetensors", DIFF_FLUX1)
        write(md / "diffusion_models" / "wan_video.safetensors", SAM)
        write(md / "diffusion_models" / "anima-turbo-v1.2b.safetensors", ANIMA)
        lists = {"checkpoints": ["sdxl.safetensors", "sub\\dream15.safetensors", "sam3.1_multiplex_fp16.safetensors",
                                 "odd.safetensors", "broken.safetensors", "old.ckpt", "gone.safetensors"],
                 "diffusion_models": ["chroma.safetensors", "flux1-dev.safetensors", "wan_video.safetensors",
                                      "anima-turbo-v1.2b.safetensors"]}
        rows = cm.detect(lists, md, skip=["sam3.1_multiplex_fp16.safetensors"])
        got = [(f, n, i.family) for f, n, i in rows]
        want = [("checkpoints", "sdxl.safetensors", cm.SDXL), ("checkpoints", "sub\\dream15.safetensors", cm.SD15),
                ("checkpoints", "odd.safetensors", ""), ("checkpoints", "broken.safetensors", ""),
                ("diffusion_models", "chroma.safetensors", cm.CHROMA), ("diffusion_models", "flux1-dev.safetensors", cm.FLUX1),
                ("diffusion_models", "anima-turbo-v1.2b.safetensors", cm.ANIMA)]
        check("detect: families, order, unknown checkpoints kept, unknown diffusion files, own files, pickle and missing out",
              got == want, repr(got))
        net = cm.detect(lists, None, skip=["sam3.1_multiplex_fp16.safetensors"])
        check("detect: network mode lists every safetensors checkpoint unread, no diffusion file",
              [(f, n) for f, n, _ in net] == [("checkpoints", n) for n in lists["checkpoints"]
                                               if n.endswith(".safetensors") and not n.startswith("sam")]
              and all(i == cm.NONE for *_, i in net), repr(net))
        p = md / "checkpoints" / "sdxl.safetensors"
        check("file: read once, then from the cache", cm.info_of_file(p).family == cm.SDXL and str(p) in cm._CACHE)
        write(p, CKPT_SD15)
        import os
        os.utime(p, ns=(1, 1))
        check("file: a changed file is read again", cm.info_of_file(p).family == cm.SD15)
        check("file: a missing file is NONE", cm.info_of_file(md / "nope.safetensors") == cm.NONE)


CORE = {"CheckpointLoaderSimple", "UNETLoader", "CLIPLoader", "DualCLIPLoader", "TripleCLIPLoader", "VAELoader",
        "CLIPSetLastLayer", "ModelSamplingDiscrete", "ModelSamplingAuraFlow", "T5TokenizerOptions", "FluxGuidance",
        "CLIPTextEncode", "EmptyLatentImage", "EmptySD3LatentImage", "KSampler", "VAEDecode", "PreviewImage"}


def links_ok(g: dict) -> bool:
    return all(str(v[0]) in g for n in g.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2
               and isinstance(v[1], int))


def graph_checks():
    import json
    from pccomfy import workflows
    for fam, wf in cm.WORKFLOWS.items():
        g = workflows.load_template(ROOT / "workflows" / wf)
        tags = {n["_meta"]["title"].split()[0] for n in g.values() if n["_meta"]["title"].startswith("pc:")}
        check(f"graph {wf}: core nodes only", {n["class_type"] for n in g.values()} <= CORE,
              repr({n["class_type"] for n in g.values()} - CORE))
        check(f"graph {wf}: every link reaches a node", links_ok(g))
        check(f"graph {wf}: prompt, negative, latent, sampler, output", {"pc:prompt", "pc:negative", "pc:latent", "pc:sampler",
                                                                          "pc:output"} <= tags, repr(tags))
        check(f"graph {wf}: its model loader is marked", cm.is_custom(g))
    clips = ["qwen_3_4b.safetensors", "t5xxl_fp8_e4m3fn_scaled.safetensors", "sub\\t5xxl_fp16.safetensors",
             "clip_l.safetensors", "clip_g.safetensors", "qwen_3_06b_base.safetensors"]
    vaes = ["flux2-vae.safetensors", "ae.safetensors", "qwen_image_2.1_vae_bf16.safetensors", "qwen_image_vae.safetensors"]
    check("parts: the fp16 T5 first", cm.find_part(cm.T5XXL, clips) == "sub\\t5xxl_fp16.safetensors")
    check("parts: Flux 1's ae, not Flux 2's VAE", cm.find_part(cm.FLUX_VAE, vaes) == "ae.safetensors"
          and cm.find_part(cm.FLUX_VAE, ["flux2-vae.safetensors"]) == "")
    check("parts: Qwen Image's VAE, not the 2.1 one", cm.find_part(cm.QWEN_VAE, vaes) == "qwen_image_vae.safetensors")
    flux = cm.Info(cm.FLUX1)
    found, missing = cm.find_parts(flux, clips, vaes)
    check("parts: Flux 1 finds CLIP L, T5 and ae", found == {cm.CLIP_L: "clip_l.safetensors", cm.T5XXL: "sub\\t5xxl_fp16.safetensors",
                                                         cm.FLUX_VAE: "ae.safetensors"} and not missing, repr(found))
    check("parts: what is missing is named", cm.missing_for(cm.Info(cm.SD3, vae=True), ["clip_l.safetensors"], []) ==
          [cm.PART_NAMES[cm.CLIP_G], cm.PART_NAMES[cm.T5XXL]])
    check("parts: a bundled checkpoint needs nothing", cm.missing_for(cm.Info(cm.SD3, True, True), [], []) == [])
    check("parts: an SD 1.5 / SDXL file without encoders cannot run", cm.missing_for(cm.Info(cm.SDXL), clips, vaes) != [])
    check("parts: not recognised cannot run", cm.missing_for(cm.NONE, clips, vaes) == ["not recognised"])

    g = workflows.load_template(ROOT / "workflows" / cm.WORKFLOWS[cm.FLUX1])
    out = cm.fill_loaders(g, "diffusion_models", "f\\flux1-dev.safetensors", flux, found)
    by = {n["class_type"]: n for n in out.values()}
    check("fill: a diffusion file loads with UNETLoader and the found files",
          by["UNETLoader"]["inputs"]["unet_name"] == "f\\flux1-dev.safetensors"
          and by["DualCLIPLoader"]["inputs"]["clip_name1"] == "clip_l.safetensors"
          and by["DualCLIPLoader"]["inputs"]["clip_name2"] == "sub\\t5xxl_fp16.safetensors"
          and by["VAELoader"]["inputs"]["vae_name"] == "ae.safetensors" and links_ok(out), json.dumps(out)[:300])
    check("fill: the template stays as it was", g == workflows.load_template(ROOT / "workflows" / cm.WORKFLOWS[cm.FLUX1]))
    aio = cm.fill_loaders(g, "checkpoints", "flux1-dev-fp8.safetensors", cm.Info(cm.FLUX1, True, True))
    kinds = {n["class_type"] for n in aio.values()}
    check("fill: an all-in-one checkpoint brings its encoders and VAE",
          "CheckpointLoaderSimple" in kinds and not kinds & {"UNETLoader", "DualCLIPLoader", "VAELoader"} and links_ok(aio),
          repr(kinds))
    sd3 = workflows.load_template(ROOT / "workflows" / cm.WORKFLOWS[cm.SD3])
    half = cm.fill_loaders(sd3, "checkpoints", "sd3.5_large.safetensors", cm.Info(cm.SD3, False, True),
                           {cm.CLIP_L: "clip_l.safetensors", cm.CLIP_G: "clip_g.safetensors", cm.T5XXL: "t5.safetensors"})
    kinds = {n["class_type"] for n in half.values()}
    trip = next(n for n in half.values() if n["class_type"] == "TripleCLIPLoader")["inputs"]
    check("fill: a checkpoint with its VAE only keeps the text encoder loader",
          "VAELoader" not in kinds and (trip["clip_name1"], trip["clip_name2"], trip["clip_name3"]) ==
          ("clip_l.safetensors", "clip_g.safetensors", "t5.safetensors") and links_ok(half), repr(kinds))
    anima = workflows.load_template(ROOT / "workflows" / cm.WORKFLOWS[cm.ANIMA])
    a = cm.fill_loaders(anima, "checkpoints", "anima-turbo-v1.2.safetensors", cm.Info(cm.ANIMA),
                        {cm.QWEN06B: "qwen_3_06b_base.safetensors", cm.QWEN_VAE: "qwen_image_vae.safetensors"})
    kinds = {n["class_type"] for n in a.values()}
    check("fill: an Anima file in the checkpoints folder keeps its encoder and VAE loaders",
          {"CheckpointLoaderSimple", "CLIPLoader", "VAELoader"} <= kinds and links_ok(a), repr(kinds))
    sd15_checks(clips)


def sd15_checks(clips):
    """SD 1.5 as a checkpoint and as a model file with CLIP L and its VAE apart (user 4.12.)."""
    from pccomfy import workflows
    vaes = ["sdxl_vae.safetensors", "ae.safetensors", "sub\\vae-ft-ema-560000-ema-pruned.safetensors",
            "vae-ft-mse-840000-ema-pruned.safetensors"]
    check("sd15: the mse VAE first, never SDXL's or Flux's", cm.find_part(cm.SD15_VAE, vaes) ==
          "vae-ft-mse-840000-ema-pruned.safetensors" and cm.find_part(cm.SD15_VAE, vaes[:2]) == ""
          and cm.find_part(cm.SD15_VAE, ["sd15_vae.safetensors"]) == "sd15_vae.safetensors")
    bare = cm.Info(cm.SD15)
    found, missing = cm.find_parts(bare, clips, vaes)
    check("sd15: a model file finds CLIP L and the VAE", found == {cm.CLIP_L: "clip_l.safetensors",
          cm.SD15_VAE: "vae-ft-mse-840000-ema-pruned.safetensors"} and not missing, repr(found))
    check("sd15: a model file runs when both are there", cm.missing_for(bare, clips, vaes) == [])
    check("sd15: a missing VAE is named", cm.missing_for(bare, clips, []) == [cm.PART_NAMES[cm.SD15_VAE]])
    check("sd15: a full checkpoint needs nothing", cm.missing_for(cm.Info(cm.SD15, True, True), [], []) == [])
    check("sd15: SDXL still needs a full checkpoint", cm.missing_for(cm.Info(cm.SDXL, True, False), clips, vaes) != [])
    tpl = workflows.load_template(ROOT / "workflows" / cm.WORKFLOWS[cm.SD15])
    out = cm.fill_loaders(tpl, "diffusion_models", "sd15\\rv6-unet.safetensors", bare, found)
    by = {n["class_type"]: n for n in out.values()}
    check("sd15: the model file loads with UNETLoader, CLIP L and the VAE apart",
          by["UNETLoader"]["inputs"]["unet_name"] == "sd15\\rv6-unet.safetensors"
          and by["CLIPLoader"]["inputs"]["clip_name"] == "clip_l.safetensors"
          and by["CLIPLoader"]["inputs"]["type"] == "stable_diffusion"
          and by["VAELoader"]["inputs"]["vae_name"] == "vae-ft-mse-840000-ema-pruned.safetensors"
          and "CheckpointLoaderSimple" not in by and links_ok(out), json.dumps(out)[:400])
    full = cm.fill_loaders(tpl, "checkpoints", "rv6.safetensors", cm.Info(cm.SD15, True, True))
    kinds = {n["class_type"] for n in full.values()}
    check("sd15: a full checkpoint brings its CLIP and VAE",
          "CheckpointLoaderSimple" in kinds and not kinds & {"UNETLoader", "CLIPLoader", "VAELoader"} and links_ok(full),
          repr(kinds))
    novae = cm.fill_loaders(tpl, "checkpoints", "rv6.safetensors", cm.Info(cm.SD15, True, False),
                            {cm.SD15_VAE: "vae-ft-mse-840000-ema-pruned.safetensors"})
    kinds = {n["class_type"] for n in novae.values()}
    check("sd15: a checkpoint without VAE keeps only the VAE loader",
          "VAELoader" in kinds and "CLIPLoader" not in kinds and links_ok(novae), repr(kinds))
    for name, g, src in (("model file", out, "CLIPLoader"), ("checkpoint", full, "CheckpointLoaderSimple")):
        lo = workflows.fill_sdxl(g, -2, "auto", [("x.safetensors", 0.8)])
        lora = next(n for n in lo.values() if n["class_type"] == "LoraLoader")
        check(f"sd15: the LoRA takes the text encoder of the {name}", lo[str(lora["inputs"]["clip"][0])]["class_type"] == src
              and links_ok(lo), json.dumps(lora))


def preset_checks():
    from pccomfy import icons, sdxl
    check("experimental: SD 3.5, Flux 1, Chroma and the Pony / Anima Standard presets (user 4.12.)",
          all(cm.is_experimental(f) for f in (cm.SD3, cm.FLUX1, cm.CHROMA))
          and cm.is_experimental(cm.SDXL, "sdxl:pony") and cm.is_experimental(cm.ANIMA, "anima:standard")
          and not any(cm.is_experimental(f, k) for f, k in ((cm.SD15, "sd15:standard"), (cm.SDXL, "sdxl:standard"),
                                                           (cm.ANIMA, "anima:turbo"), (cm.SDXL, "sdxl:illustration_v"))))
    check("experimental: every experimental preset exists", cm.EXPERIMENTAL_PRESETS <= set(cm.PRESETS))
    check("experimental: the flask icon draws", icons.render("flask", "#ffffff", 16).getbbox() is not None)
    for fam in cm.FAMILIES:
        keys = cm.presets_of(fam)
        check(f"presets: {fam} has its presets, Custom last", len(keys) >= 2 and keys[-1] == f"{fam}:custom", repr(keys))
    check("presets: none for a file not recognised", cm.presets_of("") == [])
    check("presets: the label names the family", cm.preset_label("sdxl:standard") == "SDXL · Standard"
          and cm.preset_label("flux1:schnell") == "Flux 1 · Schnell")
    check("presets: SDXL keeps the SX8 values", all(cm.PRESETS[f"sdxl:{k}"] == v for k, v in sdxl.PRESETS.items()))
    want = {"sd15:standard": ("dpmpp_2m", "karras", 25, 7.0, -1), "sd15:anime": ("euler_ancestral", "normal", 28, 7.0, -2),
            "sdxl:pony": ("euler_ancestral", "normal", 25, 7.0, -2), "sd3:standard": ("euler", "sgm_uniform", 28, 4.5, -1),
            "sd3:turbo": ("euler", "sgm_uniform", 4, 1.0, -1), "flux1:dev": ("euler", "simple", 20, 1.0, -1),
            "flux1:schnell": ("euler", "simple", 4, 1.0, -1), "chroma:standard": ("euler", "beta", 26, 3.5, -1),
            "anima:turbo": ("euler", "simple", 10, 1.0, -1), "anima:standard": ("euler_ancestral", "simple", 30, 4.0, -1)}
    for k, w in want.items():
        v = cm.PRESETS[k]
        check(f"presets: the values of {k}", (v["sampler"], v["scheduler"], v["steps"], v["cfg"], v["clip_skip"]) == w, repr(v))
    check("presets: Flux 1 guidance 3.5", cm.PRESETS["flux1:dev"]["guidance"] == 3.5)
    check("presets: Custom = the family's standard", cm.PRESETS["flux1:custom"] == cm.PRESETS["flux1:dev"]
          and cm.PRESETS["anima:custom"] == cm.PRESETS["anima:turbo"])
    I = cm.Info
    for name, info, want_key in [("DreamShaperXL_Turbo-Lightning.safetensors", I(cm.SDXL), "sdxl:fast"),
                                 ("hyperrealism.safetensors", I(cm.SDXL), "sdxl:standard"),
                                 ("noob.safetensors", I(cm.SDXL, vpred=True), "sdxl:illustration_v"),
                                 ("ponyDiffusionV6XL.safetensors", I(cm.SDXL), "sdxl:pony"),
                                 ("Illustrious-XL-v2.0.safetensors", I(cm.SDXL), "sdxl:illustration"),
                                 ("Juggernaut-XL_v9.safetensors", I(cm.SDXL), "sdxl:standard"),
                                 ("sd3.5_large_turbo.safetensors", I(cm.SD3), "sd3:turbo"),
                                 ("sub\flux1-schnell.safetensors", I(cm.FLUX1), "flux1:schnell"),
                                 ("flux1-dev.safetensors", I(cm.FLUX1), "flux1:dev"),
                                 ("anima-turbo-v1.2.safetensors", I(cm.ANIMA), "anima:turbo"),
                                 ("anima-base.safetensors", I(cm.ANIMA), "anima:standard"),
                                 ("dream.safetensors", I(cm.SD15), "sd15:standard"), ("x.safetensors", cm.NONE, "")]:
        check(f"suggest: {name} -> {want_key or 'none'}", cm.suggest(name, info) == want_key, cm.suggest(name, info))
    check("tooltip: Flux 1 shows its guidance, no clip skip", cm.preset_values_text("flux1:dev") ==
          "euler · simple · 20 steps · CFG 1 · guidance 3.5")
    check("tooltip: SD 1.5 shows clip skip", "clip skip 2" in cm.preset_values_text("sd15:anime"))


def run_checks():
    """CM4: a run of a Flux 1 diffusion file takes its family graph, the found encoders and VAE, and the preset's guidance."""
    from pccomfy import workflows
    from pccomfy.bridge import Bridge, Request
    wf = ROOT / "workflows" / cm.WORKFLOWS[cm.FLUX1]
    b = Bridge.__new__(Bridge)
    p = workflows.GenParams(prompt="a cat", seed=1, checkpoint="my_flux.safetensors")
    req = Request(mode="txt2img", workflow=str(wf), custom={
        "folder": "diffusion_models", "name": "my_flux.safetensors", "family": cm.FLUX1, "encoders": False, "vae": False,
        "parts": {cm.CLIP_L: "clip_l.safetensors", cm.T5XXL: "t5xxl_fp8.safetensors", cm.FLUX_VAE: "ae.safetensors"},
        "guidance": 2.5})
    g, _out = b._graph(req, p, None, None, wf=str(wf))
    by = {n["class_type"]: n for n in g.values()}
    check("run: UNETLoader loads the file", by["UNETLoader"]["inputs"]["unet_name"] == "my_flux.safetensors")
    check("run: the found encoders", by["DualCLIPLoader"]["inputs"]["clip_name2"] == "t5xxl_fp8.safetensors")
    check("run: the preset's guidance", by["FluxGuidance"]["inputs"]["guidance"] == 2.5)


if __name__ == "__main__":
    family_checks()
    file_checks()
    graph_checks()
    preset_checks()
    run_checks()
    print(f"\n{'ALL OK' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)
