"""Custom model: any model file the user brings, with presets per model family (user 4.12.; docs/plan/custom-model.md).

CM3, the detection: which family a file of ComfyUI's ``checkpoints`` or ``diffusion_models`` folder belongs to, read from the
header of the safetensors file only (``sthead.read_header``: 8 bytes length + the JSON list of the weights, never the
gigabytes behind it; a pickle file .ckpt/.pt is never opened). The rules follow ComfyUI's own ``comfy/model_detection.py``
(the weight names it looks for), so a file PxC names a family is one ComfyUI loads as that family:

- SD 1.5: a UNet (``input_blocks.*``) without SDXL's ``label_emb`` whose cross attention reads 768 wide text (CLIP L);
  SD 2.x (1024 wide) is no SD 1.5.
- SDXL (Pony, Illustrious and NoobAI are SDXL too): the second text encoder ``conditioner.embedders.1.*`` of a checkpoint, or a
  bare UNet with ``label_emb`` and 2048 wide text; the ``v_pred`` mark of a v-prediction file is read along.
- SD 3.5: the MMDiT blocks ``joint_blocks.0.context_block.attn.qkv.weight``.
- Flux 1 (dev, schnell and finetunes): ``double_blocks.0.img_attn.norm.key_norm`` with ``img_in`` and none of Flux 2's
  modulation or Chroma's guidance layer.
- Chroma: Flux's blocks with ``distilled_guidance_layer``; Chroma Radiance (pixel space, ``nerf_blocks``) is not recognised.
- Anima: Cosmos blocks (``blocks.0.mlp.layer1.weight``) with the ``llm_adapter`` of Anima.

The weights of a checkpoint sit under ``model.diffusion_model.``; a bare diffusion file has them at the top (Anima's own files
carry the prefix too). ``bundled`` says whether the file brings its text encoder(s) and VAE (a checkpoint for
CheckpointLoaderSimple) or is the diffusion part alone (UNETLoader plus separate files). Anything else is "" (not recognised:
the window shows it with a warning sign, user 4.12.). No Tk here.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import sthead

SD15, SDXL, SD3, FLUX1, CHROMA, ANIMA = "sd15", "sdxl", "sd3", "flux1", "chroma", "anima"
FAMILIES = {SD15: "SD 1.5", SDXL: "SDXL", SD3: "SD 3.5", FLUX1: "Flux 1", CHROMA: "Chroma", ANIMA: "Anima"}   # key -> label
FOLDERS = ("checkpoints", "diffusion_models")       # where the files lie (ComfyUI's old name "unet" counts as diffusion_models)
PREFIX = "model.diffusion_model."                   # the diffusion weights inside a checkpoint
VPRED_KEY = "v_pred"                                # ComfyUI's mark of a v-prediction checkpoint (an empty tensor)


@dataclass(frozen=True)
class Info:
    family: str = ""          # a key of FAMILIES, "" = not recognised
    encoders: bool = False    # the text encoder(s) are in the file
    vae: bool = False         # the VAE is in the file
    vpred: bool = False       # the v_pred mark (a v-prediction SDXL or SD 1.5 file)

    @property
    def label(self) -> str:
        return FAMILIES.get(self.family, "")

    @property
    def bundled(self) -> bool:
        """Text encoder(s) and VAE are in the file: a checkpoint that needs nothing else."""
        return self.encoders and self.vae


NONE = Info()


def _shape(head: dict, key: str) -> list:
    v = head.get(key)
    return list(v.get("shape") or []) if isinstance(v, dict) else []


def _has_any(keys: set, *names: str) -> bool:
    return any(n in keys for n in names)


def family_of_header(head: dict | None) -> Info:
    """The family of a file from its tensor table (``sthead.read_header``); NONE when it is no model PxC knows."""
    if not head:
        return NONE
    keys = set(map(str, head))
    pre = PREFIX if any(k.startswith(PREFIX) for k in keys) else ""
    dm = {k[len(pre):] for k in keys if k.startswith(pre)} if pre else keys
    vpred = VPRED_KEY in keys
    encoders = any(k.startswith(("cond_stage_model.", "conditioner.", "text_encoders.")) for k in keys)
    vae = any(k.startswith(("first_stage_model.", "vae.")) for k in keys)
    bundled = (encoders, vae)

    if any(k.startswith("conditioner.embedders.1.") for k in keys):           # SDXL's second text encoder
        return Info(SDXL, *bundled, vpred)
    if "joint_blocks.0.context_block.attn.qkv.weight" in dm:                  # SD 3 / 3.5 (MMDiT)
        return Info(SD3, *bundled, vpred)
    if _has_any(dm, "double_blocks.0.img_attn.norm.key_norm.weight", "double_blocks.0.img_attn.norm.key_norm.scale"):
        if "double_stream_modulation_img.lin.weight" in dm:                   # Flux 2: one of PxC's own models
            return NONE
        if any(k.startswith("nerf_blocks.") for k in dm):                     # Chroma Radiance (pixel space)
            return NONE
        if any(k.startswith(("distilled_guidance_layer.",)) for k in dm):
            return Info(CHROMA, *bundled, vpred)
        if "img_in.weight" in dm:
            return Info(FLUX1, *bundled, vpred)
        return NONE
    if "blocks.0.mlp.layer1.weight" in dm and "llm_adapter.blocks.0.cross_attn.q_proj.weight" in dm:
        return Info(ANIMA, *bundled, vpred)
    if any(k.startswith("input_blocks.") for k in dm):                        # a UNet: SD 1.5, SDXL or SD 2.x
        width = next((s[-1] for k in sorted(dm) if k.endswith("attn2.to_k.weight") and len(s := _shape(head, pre + k)) == 2),
                     None)
        if "label_emb.0.0.weight" in dm and width == 2048:
            return Info(SDXL, *bundled, vpred)
        if "label_emb.0.0.weight" not in dm and width == 768:
            return Info(SD15, *bundled, vpred)
    return NONE


_CACHE: dict[str, tuple[int, int, Info]] = {}     # path -> (mtime_ns, size, Info): read once until the file changes


def info_of_file(path: str | Path) -> Info:
    """The family of a file on disk (only its header is read; cached by time and size). A missing, broken or pickle file is
    NONE."""
    p = Path(path)
    try:
        st = os.stat(p)
    except OSError:
        return NONE
    hit = _CACHE.get(str(p))
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    result = family_of_header(sthead.read_header(p))
    _CACHE[str(p)] = (st.st_mtime_ns, st.st_size, result)
    return result


def folder_dirs(models_dir: str | Path, folder: str) -> list[Path]:
    """The folders ComfyUI reads ``folder`` from: the one in its models folder and the extra ones of extra_model_paths.yaml
    (``diffusion_models`` also under its old name ``unet``)."""
    from . import comfydir
    base = Path(models_dir)
    own = [base / folder] + ([base / "unet"] if folder == "diffusion_models" else [])
    return list(dict.fromkeys(own + comfydir.extra_model_dirs(base, folder)))


def file_of(name: str, dirs) -> Path | None:
    """The file on disk of a name as ComfyUI lists it ("sub\\x.safetensors"), in the first of ``dirs`` that has it."""
    rel = str(name).replace("\\", "/")
    for d in dirs:
        try:
            if (Path(d) / rel).is_file():
                return Path(d) / rel
        except OSError:
            continue
    return None


def detect(lists: dict, models_dir: str | Path | None, skip=()) -> list[tuple[str, str, Info]]:
    """The custom model files among ComfyUI's lists, as (folder, name, Info), checkpoints first, each list's order kept.
    ``lists`` holds ComfyUI's names per folder ({"checkpoints": [...], "diffusion_models": [...]}); ``skip`` the names of
    files PxC's own models use (they are no custom model). With the folder known (``models_dir``) every file is read: a
    checkpoint not recognised comes with NONE (shown with a warning sign), a diffusion file not recognised is left out (that
    folder holds video, upscale and other models PxC does not run); a name with no file on disk is left out (it cannot be
    checked). In network mode (``models_dir`` None) nothing can be read: every checkpoint comes with NONE, the diffusion
    files are left out."""
    skip = {str(s).replace("\\", "/").rsplit("/", 1)[-1].lower() for s in skip or ()}
    out: list[tuple[str, str, Info]] = []
    for folder in FOLDERS:
        names = [str(n) for n in (lists.get(folder) or ()) if str(n).lower().endswith(".safetensors")
                 and str(n).replace("\\", "/").rsplit("/", 1)[-1].lower() not in skip]
        if models_dir is None:
            out += [(folder, n, NONE) for n in names] if folder == "checkpoints" else []
            continue
        dirs = folder_dirs(models_dir, folder)
        for n in dict.fromkeys(names):
            f = file_of(n, dirs)
            if f is None:
                continue
            i = info_of_file(f)
            if i.family or folder == "checkpoints":
                out.append((folder, n, i))
    return out


# ---------- CM1: the graph of each family and the files it needs besides the model file ----------
# One graph per family (workflows/), core nodes only. The loaders of a graph carry `pc_custom` in their _meta: "model"
# (the file the user picked), "clip" (the text encoder loader), "vae" (the VAE loader). fill_loaders fits them to the file: a
# file in the checkpoints folder loads with CheckpointLoaderSimple, and what it brings itself (text encoders, VAE) replaces the
# separate loader; what it does not bring comes from the files PxC finds in ComfyUI's folders (user 4.12., choice A: "PxC
# sucht sie"; no download, a missing one is named).
WORKFLOWS = {SD15: "custom-sd15-t2i.json", SDXL: "sdxl-t2i.json", SD3: "custom-sd3-t2i.json", FLUX1: "custom-flux1-t2i.json",
             CHROMA: "custom-chroma-t2i.json", ANIMA: "anima-t2i.json"}

# the separate files a family may need, in the order of its text encoder loader's inputs; each with the words a file name is
# found by (all of them, in its base name, lower case) and the preferred ones first
CLIP_L, CLIP_G, T5XXL, QWEN06B = "clip_l", "clip_g", "t5xxl", "qwen_3_06b"
FLUX_VAE, SD3_VAE, QWEN_VAE, SD15_VAE = "flux_vae", "sd3_vae", "qwen_image_vae", "sd15_vae"
# SD 1.5 as a bare model file (diffusion_models) takes CLIP L (the same text encoder Flux 1 uses) and an SD 1.5 VAE; a
# checkpoint without its VAE takes only the VAE (user 4.12.: "sd 1.5 muss als checkpoint und mit clip und vae getrennt
# funktionieren"). SDXL still needs a full checkpoint.
ENCODERS = {SD15: (CLIP_L,), SD3: (CLIP_L, CLIP_G, T5XXL), FLUX1: (CLIP_L, T5XXL), CHROMA: (T5XXL,), ANIMA: (QWEN06B,)}
VAES = {SD15: SD15_VAE, SD3: SD3_VAE, FLUX1: FLUX_VAE, CHROMA: FLUX_VAE, ANIMA: QWEN_VAE}
PART_NAMES = {CLIP_L: "CLIP L text encoder (clip_l)", CLIP_G: "CLIP G text encoder (clip_g)",
              T5XXL: "T5 XXL text encoder (t5xxl)", QWEN06B: "Qwen 3 0.6B text encoder (qwen_3_06b_base)",
              FLUX_VAE: "Flux 1 VAE (ae.safetensors)", SD15_VAE: "SD 1.5 VAE (vae-ft-mse-840000)", SD3_VAE: "SD 3 VAE", QWEN_VAE: "Qwen Image VAE (qwen_image_vae)"}
_PREFER = {T5XXL: ("fp16", "fp8_e4m3fn_scaled", "fp8"), SD15_VAE: ("ft-mse", "ft-ema")}       # a fuller T5 first; any t5xxl file still counts


def _base(name: str) -> str:
    return str(name).replace("\\", "/").rsplit("/", 1)[-1].lower()


def _matches(part: str, name: str) -> bool:
    b = _base(name)
    if part == FLUX_VAE:          # Flux 1's VAE is ae.safetensors; a renamed one says flux and vae / ae (not Flux 2's)
        return b == "ae.safetensors" or ("flux" in b and ("vae" in b or b.startswith("ae")) and "flux2" not in b
                                         and "flux-2" not in b)
    if part == SD3_VAE:
        return "vae" in b and ("sd3" in b or "sd35" in b or "sd_3" in b)
    if part == SD15_VAE:          # stabilityai's vae-ft-mse / -ema-840000 or one named for SD 1.5 (not SDXL's, not SD 3's)
        if "sdxl" in b or "xl_" in b or "sd3" in b or "flux" in b:
            return False
        return "vae-ft-" in b or ("vae" in b and any(w in b for w in ("sd15", "sd1.5", "sd_1.5", "sd-v1", "v1-5", "sd1_5")))
    if part == QWEN_VAE:          # Qwen Image's own VAE, not the 2.1 one
        return b.startswith("qwen_image_vae")
    if part == QWEN06B:
        return b.startswith("qwen_3_06b")
    return part in b


def find_part(part: str, names) -> str:
    """The file of ComfyUI's list ``names`` that serves as ``part`` ("" = none): the first match, a preferred one first."""
    hits = [str(n) for n in names or () if str(n).lower().endswith(".safetensors") and _matches(part, n)]
    for word in _PREFER.get(part, ()):
        pick = next((n for n in hits if word in _base(n)), "")
        if pick:
            return pick
    return hits[0] if hits else ""


def needed_parts(info: Info) -> tuple[tuple[str, ...], str]:
    """(text encoder parts, VAE part) the file does not bring itself; SDXL always brings its own (a full checkpoint)."""
    if info.family == SDXL:
        return (), ""
    enc = () if info.encoders else ENCODERS.get(info.family, ())
    vae = "" if info.vae else VAES.get(info.family, "")
    return enc, vae


def find_parts(info: Info, clips, vaes) -> tuple[dict, list[str]]:
    """The files PxC found for what the model file does not bring ({part: file}) and the parts with no file (their names for
    the window, PART_NAMES). ``clips`` / ``vaes``: ComfyUI's lists of text encoders and VAEs."""
    enc, vae = needed_parts(info)
    found, missing = {}, []
    for part in enc:
        f = find_part(part, clips)
        (found.__setitem__(part, f) if f else missing.append(part))
    if vae:
        f = find_part(vae, vaes)
        (found.__setitem__(vae, f) if f else missing.append(vae))
    return found, missing


def missing_for(info: Info, clips, vaes) -> list[str]:
    """What keeps the file from running, as words for the window ([] = it runs): not recognised, an SDXL file without its
    text encoders or VAE, or a separate part PxC did not find (SD 1.5: CLIP L, its VAE)."""
    if not info.family:
        return ["not recognised"]
    if info.family == SDXL and not info.bundled:
        return ["a checkpoint with text encoders and VAE (this file has the model part only)"]
    return [PART_NAMES[p] for p in find_parts(info, clips, vaes)[1]]


def _node(graph: dict, role: str) -> str | None:
    return next((nid for nid, n in graph.items() if isinstance(n, dict) and n.get("_meta", {}).get("pc_custom") == role), None)


def _relink(graph: dict, old: list, new: list) -> None:
    for n in graph.values():
        if not isinstance(n, dict):
            continue
        for k, v in n.get("inputs", {}).items():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(old[0]) and v[1] == old[1]:
                n["inputs"][k] = list(new)


def is_custom(graph: dict) -> bool:
    """True for a family graph of Custom model (its model loader is marked `pc_custom: model`)."""
    return _node(graph, "model") is not None


def fill_loaders(graph: dict, folder: str, name: str, info: Info, parts: dict | None = None) -> dict:
    """The family graph with its loaders fitted to one file (a copy): the model loader loads ``name`` (CheckpointLoaderSimple
    for the checkpoints folder, UNETLoader for diffusion_models); a text encoder or VAE the file brings replaces its separate
    loader, the others get the files of ``parts`` ({part: file}, find_parts) in the order of the family's encoders."""
    import json
    g = json.loads(json.dumps(graph))
    mid = _node(g, "model")
    if mid is None:
        return g
    if folder == "checkpoints":
        g[mid] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": str(name)}, "_meta": dict(g[mid]["_meta"])}
    else:
        g[mid] = {"class_type": "UNETLoader", "inputs": {"unet_name": str(name), "weight_dtype": "default"},
                  "_meta": dict(g[mid]["_meta"])}
    parts = dict(parts or {})
    cid, vid = _node(g, "clip"), _node(g, "vae")
    if cid is not None:
        if info.encoders and folder == "checkpoints":
            _relink(g, [cid, 0], [mid, 1])
            del g[cid]
        else:
            keys = [k for k in ("clip_name", "clip_name1", "clip_name2", "clip_name3") if k in g[cid]["inputs"]]
            for k, part in zip(keys, ENCODERS.get(info.family, ())):
                if parts.get(part):
                    g[cid]["inputs"][k] = parts[part]
    if vid is not None:
        if info.vae and folder == "checkpoints":
            _relink(g, [vid, 0], [mid, 2])
            del g[vid]
        elif parts.get(VAES.get(info.family, "")):
            g[vid]["inputs"]["vae_name"] = parts[VAES[info.family]]
    return g


def set_guidance(graph: dict, value: float) -> dict:
    """The graph with FluxGuidance (the node marked `pc_custom: guidance`, Flux 1) at ``value`` (a copy; no such node:
    unchanged)."""
    import json
    g = json.loads(json.dumps(graph))
    nid = _node(g, "guidance")
    if nid is not None and value and float(value) > 0:
        g[nid]["inputs"]["guidance"] = round(float(value), 2)
    return g


# ---------- CM2: the value presets of each family (user 4.12.: "Ja, so bauen") ----------
# A preset key is "<family>:<name>"; its label always names the family ("SDXL · Standard"). The values are the proposals of
# 4.12. from ComfyUI's templates and the model cards (Anima Standard estimated); a GPU round checks them. clip_skip and
# prediction count only for SD 1.5 and SDXL (CLIPSetLastLayer, ModelSamplingDiscrete), guidance only for Flux 1 (FluxGuidance).
# SDXL's presets are those of pccomfy/sdxl.py (SX8), plus Pony. "Custom" of a family = its standard values; the user's own
# ones come with "Save settings".
def _p(sampler, scheduler, steps, cfg, clip_skip=-1, prediction="auto", **extra) -> dict:
    return {"sampler": sampler, "scheduler": scheduler, "steps": steps, "cfg": float(cfg), "clip_skip": clip_skip,
            "prediction": prediction, **extra}


def _sdxl_presets() -> dict:
    from . import sdxl
    out = {f"{SDXL}:{k}": dict(v) for k, v in sdxl.PRESETS.items() if k != sdxl.CUSTOM}
    out[f"{SDXL}:pony"] = _p("euler_ancestral", "normal", 25, 7, -2)
    out[f"{SDXL}:custom"] = dict(sdxl.PRESETS[sdxl.STANDARD])
    return out


PRESETS = {
    f"{SD15}:standard": _p("dpmpp_2m", "karras", 25, 7),
    f"{SD15}:anime": _p("euler_ancestral", "normal", 28, 7, -2),
    **_sdxl_presets(),
    f"{SD3}:standard": _p("euler", "sgm_uniform", 28, 4.5),
    f"{SD3}:turbo": _p("euler", "sgm_uniform", 4, 1),
    f"{FLUX1}:dev": _p("euler", "simple", 20, 1, guidance=3.5),
    f"{FLUX1}:schnell": _p("euler", "simple", 4, 1, guidance=3.5),
    f"{CHROMA}:standard": _p("euler", "beta", 26, 3.5),
    f"{ANIMA}:turbo": _p("euler", "simple", 10, 1),
    f"{ANIMA}:standard": _p("euler_ancestral", "simple", 30, 4),     # estimated (no source for the base model's values)
}
STANDARD_OF = {SD15: "standard", SDXL: "standard", SD3: "standard", FLUX1: "dev", CHROMA: "standard", ANIMA: "turbo"}
for _fam, _std in STANDARD_OF.items():
    PRESETS.setdefault(f"{_fam}:custom", dict(PRESETS[f"{_fam}:{_std}"]))
_NAMES = {"standard": "Standard", "anime": "Anime", "fast": "Fast (few steps)", "illustration": "Illustration",
          "illustration_v": "Illustration (v-prediction)", "pony": "Pony", "turbo": "Turbo", "dev": "Dev", "schnell": "Schnell",
          "custom": "Custom"}


# Not tested with PxC (user 4.12.: "diese werden als experimentell ausgewiesen"; choice "SD 3.5, Flux 1, Chroma, Pony +
# Anima Standard", shown with a sign of its own): a file of these families, or one run with these presets
EXPERIMENTAL_FAMILIES = frozenset({SD3, FLUX1, CHROMA})
EXPERIMENTAL_PRESETS = frozenset({f"{SDXL}:pony", f"{ANIMA}:standard"})
EXPERIMENTAL_TIP = ("Experimental: PxC has not tested this model type yet. It may work well or give poor pictures; "
                    "if it does, try another preset.")      # user 5.12.: "B"


def is_experimental(family: str, preset: str = "") -> bool:
    """True for a family or preset not tested with PxC (the flask sign in the window)."""
    return family in EXPERIMENTAL_FAMILIES or preset in EXPERIMENTAL_PRESETS


def preset_label(key: str) -> str:
    """ "SDXL · Standard": the family, then the preset's name."""
    fam, _, name = str(key).partition(":")
    return f"{FAMILIES.get(fam, fam)} · {_NAMES.get(name, name)}"


def presets_of(family: str) -> list[str]:
    """The preset keys of a family in their order (Custom last); [] for a file not recognised."""
    keys = [k for k in PRESETS if k.startswith(f"{family}:") and not k.endswith(":custom")]
    return keys + [f"{family}:custom"] if keys else []


_FAST = ("lightning", "turbo", "hyper", "lcm")


def _words(name: str) -> str:
    return _base(name).rsplit(".", 1)[0]


def _has_word(base: str, words) -> bool:
    """A word of ``words`` in the file name on its own ("hyperreal" is no "hyper"); "xl" / "sdxl" may stick to its end."""
    import re
    return re.search(r"(?<![a-z])(?:" + "|".join(words) + r")(?:sdxl|xl)?(?![a-z])", base) is not None


def suggest(name: str, info: Info) -> str:
    """The preset PxC suggests for a file (the user may pick another): from the words of its name and the v_pred mark."""
    base, fam = _words(name), info.family
    if fam == SDXL:
        if _has_word(base, _FAST):
            return f"{SDXL}:fast"
        if info.vpred:
            return f"{SDXL}:illustration_v"
        if _has_word(base, ("pony",)) or "pony" in base:
            return f"{SDXL}:pony"
        if any(w in base for w in ("illustrious", "noob")):
            return f"{SDXL}:illustration"
    if fam == SD3 and _has_word(base, ("turbo",)):
        return f"{SD3}:turbo"
    if fam == FLUX1 and "schnell" in base:
        return f"{FLUX1}:schnell"
    if fam == ANIMA:
        return f"{ANIMA}:turbo" if "turbo" in base else f"{ANIMA}:standard"
    return f"{fam}:{STANDARD_OF[fam]}" if fam in STANDARD_OF else ""


def preset_values_text(key: str) -> str:
    """The values of a preset in one line (the tooltip of the preset dropdown)."""
    v = PRESETS.get(key)
    if not v:
        return ""
    parts = [v["sampler"], v["scheduler"], f"{v['steps']} steps", f"CFG {v['cfg']:g}"]
    if key.split(":")[0] in (SD15, SDXL):
        skip = int(v["clip_skip"])
        parts += ["clip skip off" if skip == -1 else f"clip skip {-skip}", f"prediction {v['prediction']}"]
    if v.get("guidance"):
        parts.append(f"guidance {v['guidance']:g}")
    if v.get("rescale"):
        parts.append(f"RescaleCFG {v['rescale']:g}")
    return " · ".join(parts)
