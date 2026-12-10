"""Orchestration: PhotoCraft → (image + mask) → ComfyUI → new layer back in PhotoCraft.

Flow for inpaint ("Fill Selection"):
  1. Remember the active document and check the selection (document.inspect).
  2. image.duplicate {mergedOnly} → a flattened copy that keeps the selection.
     Save the composite to PNG (app.save); on the copy, fill a new layer white inside the
     selection over a black background and save that as the mask. Close the copy.
  3. In Python: crop around the mask with some context, scale to ~the model's resolution.
  4. Upload to ComfyUI, queue, wait, download the results.
  5. For each result: save PNG → app.open → Select All + Copy → close → back to the document →
     Paste at the crop position, then paste a soft mask into the new layer's layer mask
     (or Edit › Paste Special › Paste Into for a hard mask from the selection).

Outpaint: the user extends the canvas visually (Crop tool, transparent extension); the bridge finds
the empty area, selects it with an overlap onto the original, then the same as inpaint.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import random
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from . import __version__, config, custom_model, fillmask, imaging, inventory, manifest, models, refslots, scribble, variants, workflows
from .comfy import Cancelled, ComfyError, ComfyUI
from .photocraft import PhotoCraft, PhotoCraftError

MODES = ("inpaint", "remove", "outpaint", "img2img", "edit", "txt2img", "upscale", "refine")
REF_MODES = ("edit", "inpaint")      # the bridge modes that take reference images: Multi Image Edit runs as a whole-image edit; Fill Selection with one image (FR2, user 7.12.)
SCALE_MODES = ("upscale", "refine")   # the picture goes to the workflow at its own size; the workflow sets the result's size
MAX_RESULT_MP = 24.0                  # Original size: refuse pictures above this many megapixels
MAX_SCALE_MP = 16.0                   # Upscale and Refine: their graphs size the result with ComfyUI's ImageScaleToTotalPixels,
                                      # which refuses more than 16 megapixels (found in the upscale stage round, 9.11.; user 10.11.)
LAYER_MASKS = ("auto", "soft", "selection", "none")
# Free the GPU memory (ComfyUI /free) before a Fibo run (user 13.11., choice C of 2a): only when other models may still be
# loaded (the run before used model files Fibo does not, or no run of this window is known yet) AND the job is large.
# Found in the Original size test (docs/tests/original-size-testlauf.md, part E and H): Fibo Refine 6 MP and Multi Image
# Edit with 3 slots ran out of memory with Qwen / Flux still loaded, and went through after /free.
FREE_BEFORE = ("fibo",)               # workflow file names starting with this
FREE_MIN_MP = 3.0                     # Refine / Upscale (also Fibo Refine run as Edit): result from this many megapixels
FREE_MIN_REFS = 2                     # Multi Image Edit: from this many reference images (3 slots with the picture)
FREE_PAUSE_S = 5.0                    # ComfyUI unloads in its worker loop: wait before the next job is queued (as in part H)
MODEL_EXTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".sft")


def graph_models(graph: dict) -> frozenset:
    """The model files a graph loads (every input value that is a file name with a model extension)."""
    out = set()
    for node in (graph or {}).values():
        for v in ((node or {}).get("inputs") or {}).values():
            if isinstance(v, str) and v.lower().endswith(MODEL_EXTS):
                out.add(v.replace("\\", "/").lower())
    return frozenset(out)


OOM_RETRY = "Out of GPU memory: freeing it and trying again"     # the status line before the one new try (user 25.11.)


def is_oom(err: BaseException) -> bool:
    """True when ComfyUI's error says the GPU ran out of memory (torch.OutOfMemoryError, "Allocation on device ... (out of
    memory)"; 25.11.: Fibo Sketch ×3, variant 2)."""
    text = str(err).lower()
    return "out of memory" in text or "outofmemory" in text


def big_job(req: "Request", size: tuple[int, int]) -> bool:
    """A job large enough that leftover models make Fibo run out of memory (choice B of 2a): Refine / Upscale with a result
    from FREE_MIN_MP, a Refine run as Edit (full_size) of that size, Multi Image Edit with FREE_MIN_REFS reference images or
    with the reference images in original size."""
    gw, gh = size
    if req.mode in SCALE_MODES or req.full_size:
        factor = float(req.scale) if req.mode == "upscale" else 1.0
        if gw * gh * factor * factor / 1e6 >= FREE_MIN_MP - 1e-9:
            return True
    return bool(req.refs) and (len(req.refs) >= FREE_MIN_REFS or req.ref_native)


def frees_memory(wf) -> bool:
    return bool(wf) and Path(wf).name.lower().startswith(FREE_BEFORE)


STAGE_AFTER_S = 2.0       # a step other than sampling gets its own word in the status line only when it takes this long
STAGE_LABELS = (          # (class name prefix, word); the first match wins
    ("SeedVR2", "Restoring detail"),
    ("VAEEncode", "Encoding"), ("VAEDecode", "Decoding"),
    ("UNETLoader", "Loading models"), ("UnetLoaderGGUF", "Loading models"), ("CLIPLoader", "Loading models"), ("VAELoader", "Loading models"),
    ("CheckpointLoader", "Loading models"), ("LoraLoader", "Loading models"), ("AUSBOSS_NODES_LoraLoader", "Loading models"),
    ("AUSBOSS_NODES_TiledUpscale", "Cutting tiles"),
)


def _accepts(func, name: str) -> bool:
    """True when `func` takes the keyword argument `name` (or any keyword)."""
    import inspect
    try:
        params = inspect.signature(func).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _root_id(node) -> str:
    """The id of a node that ComfyUI may have expanded ("163.0.1" or "163:0" -> "163")."""
    return re.split(r"[.:]", str(node))[0]


def stage_label(graph: dict, node) -> str:
    """The word for what ComfyUI is doing in `node` ("Loading models", "Decoding" ...), "" for sampling and unknown nodes."""
    n = graph.get(str(node)) or graph.get(_root_id(node)) or {}
    cls = str(n.get("class_type", ""))
    for prefix, word in STAGE_LABELS:
        if cls.startswith(prefix):
            return word
    return ""


class BridgeError(RuntimeError):
    pass


SAME_RUN = "Same as the last run. Change something, or click Generate again."      # G30, user 4.12.


class SameRun(BridgeError):
    """G30: the run would give the picture of the last run again; nothing was sent to ComfyUI (no error: a hint)."""


@dataclass
class Request:
    mode: str = "inpaint"
    params: workflows.GenParams = field(default_factory=workflows.GenParams)
    workflow: str | None = None          # None = built-in graph, else path to an API-format JSON
    base_res: int = 1024                 # side of a square with the generation's area (SD1.5: 512–768, SDXL/Flux: 1024)
    native: bool = False                 # "Original size": a crop larger than base_res² goes to the model as it is (up to native_mp)
    full_size: bool = False              # Refine that runs as Edit (Fibo): the picture goes in at its own size, never scaled down
    native_mp: float = 4.0               # megapixels: the most that "Original size" sends to the model
    gen_mp: float = 0.0                  # Text to image with MiniMax H3 Image (PLAN 2.0b): the area the model draws, in megapixels,
                                         # in the canvas' aspect ratio (larger or smaller than the canvas); 0 = the usual canvas rule
    new_document: bool = False           # Text to image with gen_mp: the result opens as a new document in its full size (the tick
                                         # "Downsize to canvas" off); False = a layer scaled down to the canvas (LANCZOS, the official rule)
    context: float = 0.4                 # context around the mask (fraction of the selection's longer side)
    mask_grow: int = 8                   # px (document scale) the model mask is grown by
    mask_blur: int = 8                   # px the model mask is blurred by
    outpaint: tuple[int, int, int, int] = (0, 0, 0, 0)  # left, top, right, bottom (px)
    overlap: int = 48                    # outpaint overlap onto the existing image (px)
    variants: int = 1
    one_by_one: bool = False             # ×n one picture after the other, not one batch (Sketch, Scribble, Multi Edit; user
    #                                      24.11.: a batch needs the VRAM of n pictures at once)
    remove: bool = False                 # "Remove" (the bridge runs it as an inpaint with the removal instruction)
    remove_tries: int = 1                # tries (new seed each) until the object is really gone; 1 = never again by
    #                                      itself (decision of the user 28.10.: generate again by hand, see REMOVE_AGAIN)
    remove_target: str = ""              # Remove Selection (Flux Klein): the name of what to remove ("the dog"); empty = the whole selection
    remove_style: str = ""               # Remove with a named object (16.11.): "E" = the writer writes the instruction for the
    #                                      typed words (Flux 3), "F" = the typed words as the name in sentence D (Flux 2, Fibo);
    #                                      both: an empty field = the writer names the object. "" = remove_prompt (Qwen)
    remove_writer: str = ""              # the text model file (as ComfyUI lists it) that names the object or writes E
    enhance: bool = True                 # text-model workflows: let the text model write the prompt (off = typed text as is)
    turbo: bool = True                   # workflows with a speed (turbo) LoRA, nodes titled pc:lora: off = cut it out, full steps
    layer_mask: str = "auto"             # "auto" = none for Fill with an editor that ignores the mask, else soft;
                                         # "soft" = same mask the model got, "selection" = hard selection, "none"
    feather_pct: float = 2.0             # soft layer mask for editors that ignore the mask: % of the selection's shorter side
    scale: float = 2.0                   # Upscale: factor per side (Refine always runs at 1.0)
    lora_strength: float | None = None   # strength of the workflow's pc:lora loader (None = what the workflow has)
    stage_on: bool = True                # workflows with a switchable stage (pc_stage_off, e.g. SeedVR2): False = skip the first one
    stage_strengths: dict = field(default_factory=dict)   # stage node id -> LoRA strength (a stage with a slider, e.g. MOSS' Lenovo LoRA)
    stages_off: list = field(default_factory=list)   # node ids of more stages (pc_stage_off) to skip: an optional LoRA, SLG ...
    detail: float = 1.0                  # Upscale/Refine: share of the new result mixed with the plainly scaled original (1 = all new)
    ref_side: int = refslots.MAX_SIDE   # Multi Image Edit: the longest side of a reference image (the model's value)
    tag_style: str = ""                  # Multi Image Edit: the model's image names (Model.tag_style); "" = leave the text as is
    ref_native: bool = False             # "Send reference images in original size": each one keeps its size, up to ref_mp megapixels
    ref_mp: float = 2.0
    refs: list = field(default_factory=list)     # Multi Image Edit: the reference images (PIL, RGB or RGBA); image 1 is the picture, these are 2, 3 ...
    loras: list = field(default_factory=list)   # extra LoRAs [(file name, strength), ...] chained in front of the samplers
    seam: bool = False                   # Fill / Remove / Expand: seam correction as an A/B test, each result twice
    #                                      ("[seam fix]" on top, "[raw]" hidden below it; imaging.seam_correct)
    seam_fixed: bool = False             # the same correction always on (Fibo, user 29.10.): one corrected layer, no A/B
    sampler_override: dict = field(default_factory=dict)   # {"steps": .., "cfg": .., "denoise": .., "sampler": .., "scheduler": ..} typed over the workflow's sampler
    start_denoise: float = 1.0           # Text to image: below 1.0 the whole picture is the start (image to image; user 26.11.,
    #                                      issue pxc #2, docs/plan/image-to-image.md); 1.0 = an empty latent, as always
    variant: str = ""                    # the file of a known model variant the run uses (pccomfy/variants.py, set by the window)
    doc_tag: str = ""                    # Upscale: model and options in the new document's name ("Flux3Klein x1.5 SeedVR2")
    label: str = ""                      # added to the layer names (a comparison run: "res 1024")
    preset: str = ""                     # name of the preset used: the layers are named "<preset> #<run_no>"
    preview: bool = False                # live preview: ComfyUI sends the sampler's frames to Bridge.on_preview (T3a)
    preview_method: str = "taesd"        # the model's preview method (models.Model.preview): "taesd" or "latent2rgb"
    run_no: int = 0                      # running number of this preset's runs (kept by the window)
    bbox: bool = False                   # Multi Image Edit (Flux 3): the selection is the box <obj_1> (BBOX switch); no selection = no run (user 23.11.)
    choose: bool = False                 # Fill / Remove with ×n: no layers after the run; the picker window shows one variant at
    #                                      a time and Apply keeps it (user 5.12., Bridge.variant_show / variant_apply / variant_discard)
    fill_box: bool = False               # Fill (Flux 3): the selection's box is <obj_1> in the crop, no red mark (BOX_FILL_PROMPT)
    fill_flat: bool = False              # Fill with a text (Ideogram 4.6, models.Mode.fill_flat): the selection flat, no red mark
    remove_fix: bool = False             # Remove (kanten-1B, models.Mode.remove_fix): take back the shift and tone around the selection
    blend_context: float = 0.0           # Fill with an empty field, Flux 3: another Context than BLEND_CONTEXT (probe 8.12.); 0 = it
    blend_outside: bool = False          # Fill with an empty field, Flux 3 (models.Mode.blend_outside): the edge outside like Qwen's
    fill_mask: str = ""                  # Flux 3 Fill (probe 8.12., tests/live_flux3_mask.py): "qwen" = Qwen's soft mask (opaque
                                         # over the selection, then a fade to the crop's sides) instead of the box; off in the window
    fill_fix: bool = False               # Fill Selection with a text or an image (G45, user 8.12.): the same shift and tone fix as
                                         # Remove; off, only the probe tests/live_g45.py sets it (with an image: 24/24 good either way)
    fill_empty: str = ""                 # Fill with an empty field (7.12., models.Mode.fill_empty): "flat" (Qwen) or "denoise"
    #                                      (Flux 3) = blend into the surroundings; "" = the field needs a text
    group_name: str = ""                 # several results: the name of the layer group they go into ("Fill Selection 3");
                                         # empty = "<mode> variants"
    scribble: bool = False               # Sketch, "Scribble on photo" (runs as edit): find the scribble, generate only a crop
                                         # around it and put it back there with a fading layer mask (scribble.py)
    scribble_object: bool = False        # ... with the layer mask following the drawn object (Mode.scribble_object_mask, MiniMax)
    fill_object: bool = False            # Fill: the layer mask also covers the object where it reaches past the selection (Qwen)
    box_layout: dict | None = None       # Layout to Image (LB1, user 30.11.): the drawn boxes (pccomfy/layout.py); None = none
    clip_skip: int = -1                  # SDXL (SX1): CLIPSetLastLayer of the checkpoint's settings; -1 = off
    prediction: str = "auto"             # SDXL (SX1): "auto" (ComfyUI reads the file) or "v-prediction" (ModelSamplingDiscrete)
    rescale: float = 0.0                 # SDXL (SX8): RescaleCFG multiplier of the checkpoint's preset; 0 = no node
    hires: float = 0.0                   # SD 1.5 / SDXL Text to image (user 9.12.): Hires fix factor (1.5 or 2); 0 = off. The result
    #                                      opens as a new document in the larger size (opens_new_document)
    hires_denoise: float = workflows.HIRES_DENOISE    # ... the denoise of its second pass
    hires_method: str = "pixel"          # ... "pixel" (Lanczos) or "model" (4x-UltraSharp, the window's start, user 9.12.)
    custom: dict | None = None           # Custom model (CM4): {"folder", "name", "family", "encoders", "vae", "parts",
    #                                      "guidance"} of the file; the workflow is its family's graph (custom_model.WORKFLOWS)
    layout_builder: str = ""             # ... the KJNodes prompt builder of the model that turns them into its prompt
    layout_compact: bool = True          # ... its output as compact JSON (Output ▾ of the Layout window, user 1.12. evening)
    autosave: dict | None = None         # "Save every image from these modes automatically" (user 4.12.): the run's settings
    #                                      for the file (imagemeta.make without the seed; the window sends it only for Text to
    #                                      image and Layout to image when the switch is on); None = no automatic save


BBOX_MARGIN = 0.15  # BBOX layer mask: the box grown by this share of its size on every side (user 30.10.: 50 % was far too big; big test: 40 % kept nearly every object whole, 0 % cut larger ones)
BBOX_NO_SELECTION = "Insert reference needs a selection: draw a rectangle where the object goes."   # no run without one (user 23.11.)
NO_SELECTION = "Select the area to fill first (e.g. Lasso or Rectangular Marquee)."
# Quick Mask was on and switching it off left no selection (a marquee drawn in Quick Mask is lost; user 24.11., choice A)
QUICK_MASK_NO_SELECTION = "Quick Mask was on and held no selection. PxC switched it off: select the area now and start again."
BBOX_SENTENCE = "Place the result in <obj_1>."   # added to the prompt when BBOX is on and the text has no <obj_1> (user 30.10.)


def bbox_prompt(text: str) -> str:
    """The typed text plus BBOX_SENTENCE, with a full stop between them (T1 5.12.: "... on the floor Place the result ...")."""
    t = text.rstrip()
    if t and t[-1] not in ".!?":
        t += "."
    return (t + " " + BBOX_SENTENCE).strip()
# Fill with Flux 3 (plan B step 4, Fill round 5, 11.11.: crop + "Place" 8 of 8 good, all five hard cases; the user's choice):
# no red mark, the selection's box is the layout box <obj_1> (its description = the typed text), this sentence names it
BOX_FILL_PROMPT = "Place {text} in <obj_1>. Keep everything else unchanged."
_FILL_VERBS = ("add ", "place ", "put ", "insert ")     # "add a red flower" (the Fill tip's example) must not become "Place add ..."
PLACEHOLDER = "<DESCRIBE THE IMAGE>"


def group_title(req: "Request", fallback: str) -> str:
    """The name of the layer group of a run's results: like its layers, with the model ("Qwen Image 2.1 Fill Selection #3",
    user 5.12.), not only the function ("Fill Selection 3"); `fallback` when the run has no group name."""
    if req.group_name and req.preset and req.run_no:
        return f"{req.preset} #{req.run_no}"
    return req.group_name or fallback


def box_fill_text(text: str) -> str:
    """The typed Fill text as the object for BOX_FILL_PROMPT: without a leading verb and the final full stop."""
    t = " ".join(text.split()).rstrip(".!")
    for verb in _FILL_VERBS:
        if t.lower().startswith(verb):
            t = t[len(verb):].lstrip()
            break
    return t


def box_fill_prompt(text: str) -> str:
    return BOX_FILL_PROMPT.format(text=box_fill_text(text))


def sketch_text(text: str) -> str:
    """The Sketch templates stand in the prompt field with models.SKETCH_MARK where the subject goes (user 10.11.: the
    prompt is always visible and editable). Left in, it becomes the generic sentence of the test rounds: "Turn this sketch
    into ...", "Replace the coloured scribbles with what they show, ..."; anywhere else it is dropped."""
    mark = models.SKETCH_MARK
    for old in models.OLD_SKETCH_MARKS:      # a prompt saved before 21.11.
        text = (text or "").replace(old, mark)
    if mark not in (text or ""):
        return text
    text = text.replace("sketch of " + mark + " into", "sketch into").replace("with " + mark, "with what they show")
    return re.sub(r"[ \t]{2,}", " ", text.replace(mark, "")).strip()


def ref_scribble_object(request: str) -> str:
    """The object typed after "scribbles with" (without a leading a / an / the), "" when the text was rewritten."""
    m = re.search(r"scribbles with (.+?)(?:,|\.|$)", request or "")
    name = re.sub(r"^(a|an|the)\s+", "", m.group(1).strip(), flags=re.I) if m else ""
    return "" if any(k in name for k in (models.REF_MARK,) + models.OLD_REF_MARKS) or refslots.mentions_reference(name) else name


def _drop_tags(sentence: str) -> str:
    """The sentence without its reference tags ("the book from <ref_image_1>" -> "the book")."""
    for t in refslots.reference_tags(sentence):
        sentence = re.sub(r"\bwith\s+(?:the\s+)?" + re.escape(t), "with the object", sentence)     # the tag was the object
        sentence = re.sub(r"\s*(?:\b(?:as shown in|shown in|as in|from|in|of|like)\s+)?(?:the\s+)?" + re.escape(t), "", sentence)
    return re.sub(r"\s+([,.!?])", r"\1", re.sub(r"[ 	]{2,}", " ", sentence)).strip()


def ref_scribble_split(text: str) -> tuple[str, str]:
    """Reference at scribble (user 15.11.): (the request for the prompt writer, the sentences that name the reference). The
    writer does not see the reference, so the sentences with its tag go past it and are appended to what it wrote (the round
    docs/tests/ref-scribble-ergebnis.md: 23/24 with the upsampler). "It looks exactly like ..." becomes "The <object> looks
    exactly like ...", the object being what was typed after "scribbles with". A tag inside the request itself ("with the
    book from <ref_image_1>") stays with the writer without the tag, so the writer still gets the whole request (window test
    15.11.: the request went past it and it wrote a removal); the sentence "The <object> looks exactly like <tag>." is then
    made for it."""
    text = (text or "").strip()
    parts = [x for x in re.split(r"(?<=[.!?])\s+", text) if x]
    if not any(refslots.mentions_reference(x) for x in parts):
        return text, ""
    keep, past, cut = [], [], []
    for x in parts:
        if not refslots.mentions_reference(x):
            keep.append(x)
        elif re.search(r"\bscribbles?\b", x, re.I):           # the request itself
            cut += refslots.reference_tags(x)
            keep.append(_drop_tags(x))
        else:
            past.append(x)
    name = ref_scribble_object(" ".join(x for x in keep if x))
    if name:      # "It fills the scribbled area ..." (the size sentence) and "It looks exactly like ..."
        keep = [re.sub(r"^It\b", "The " + name, x) for x in keep]
    rest = " ".join(x for x in keep if x)
    if name:
        past = [re.sub(r"^It\b", "The " + name, x) for x in past]
    if cut and not past:
        past = [f"The {name or 'object'} looks exactly like {cut[0]}."]
    return rest, " ".join(past)


def strip_placeholder(text: str) -> str:
    """Presets put <DESCRIBE THE IMAGE> into the prompt where a short description of the picture helps the result. Whoever
    does not replace it sends nothing: the marker itself is never part of a prompt."""
    return re.sub(r"\s{2,}", " ", (text or "").replace(PLACEHOLDER, "")).strip()


# progress(overall_fraction, message, phase="", phase_fraction=-1.0, elapsed=0.0)
#   phase is "prepare", "prompt" (a text model writes the prompt), "image" (the image model) or "place".
#   phase_fraction is -1 when the phase has no real progress (the UI then shows elapsed time / an estimate).
Progress = Callable[..., None]


def prompt_phase_nodes(graph: dict) -> set[str]:
    """Ids of the nodes that belong to "writing the prompt": a pc:prompt node that is a text model
    (not a plain text encoder), the nodes up to its end (`workflows.writer_end`: MiniMax' TextGenerateV2 and
    JsonExtractString) and everything upstream of it (loaders, image, system prompt)."""
    writers = [workflows.writer_end(graph, nid) for nid in workflows.prompt_writers(graph)]
    seen: set[str] = set()
    todo = list(writers)
    while todo:
        nid = todo.pop()
        if nid in seen or nid not in graph:
            continue
        seen.add(nid)
        for v in graph[nid].get("inputs", {}).values():
            if isinstance(v, list) and v and isinstance(v[0], str):
                todo.append(v[0])
    return seen if writers else set()


def mask_is_used(graph: dict) -> bool:
    """True when a pc:mask node feeds another node. Instruction-based editors (Fibo) load the mask but ignore it."""
    import re
    ids = {nid for nid, n in graph.items()
           if "mask" in re.findall(r"pc:\s*([a-z]+)", n.get("_meta", {}).get("title", "").lower())}
    return any(isinstance(v, list) and v and str(v[0]) in ids
               for n in graph.values() for v in n.get("inputs", {}).values())


def layer_visible(layer: dict) -> bool | None:
    """Is this layer (an entry of document.inspect's "layers") switched on? None = the entry does not say."""
    for k in ("visible", "isVisible", "is_visible", "show", "shown"):
        if isinstance(layer.get(k), bool):
            return layer[k]
    if isinstance(layer.get("hidden"), bool):
        return not layer["hidden"]
    v = layer.get("visibility")
    if isinstance(v, str):
        return v.lower() in ("visible", "shown", "on", "true")
    if isinstance(v, bool):
        return v
    return None


def has_tag(graph: dict, tag: str) -> bool:
    """True when a node of the workflow is titled pc:<tag> (e.g. an image node: an instruction editor that needs a picture)."""
    import re
    return any(tag in re.findall(r"pc:\s*([a-z]+)", n.get("_meta", {}).get("title", "").lower()) for n in graph.values())


def effective_layer_mask(choice: str, mode: str, editor: bool, has_sel: bool) -> str:
    """The layer mask that is really used. "auto" = none for a Fill with an instruction-based editor (Fibo): it
    regenerates the whole crop and ignores the mask, so a layer mask would cut off parts it changed on purpose
    (a person's shadow, outline, pose). Everything else gets the soft mask."""
    if not has_sel:
        return "none"
    if choice == "auto":
        return "none" if (editor and mode in ("inpaint", "outpaint")) else "soft"
    return choice


def flat_layer_mask(req: "Request", mask: "Image.Image", region: "imaging.Box", bbox: "imaging.Box | None") -> "Image.Image":
    """Qwen Fill with an empty field, the size of `region`: opaque over the selection, then a short soft edge just outside it,
    as wide as Edge feather says (user 7.12.: inside, it showed where the picture has a clear line; out to the sides of the
    crop, it covered too much of the picture around a small selection)."""
    sel = bbox or region
    radius = fillmask.room(mask.size, region, sel, imaging.feather_radius(sel.w, sel.h, req.feather_pct))
    return imaging.outer_feather(mask.crop(region.pil()), radius)


def soft_layer_mask(req: "Request", wf_paths: list, mask: "Image.Image", region: "imaging.Box",
                    bbox: "imaging.Box | None") -> "Image.Image":
    """The soft layer mask of a result, the size of `region` (the run and the feather preview use this one function)."""
    if is_editor(wf_paths):
        # an editor that regenerated the whole crop and never saw the mask (Qwen, Fibo): feather by a share of
        # the selection's size (a feather already set in PhotoCraft is kept as it is)
        sel = bbox or region
        radius = imaging.feather_radius(sel.w, sel.h, req.feather_pct)
        if req.mode == "inpaint" and not req.remove:
            # Fill: opaque over the selection and Edge feather around it, then a smooth fade that reaches 0 exactly at
            # the crop's sides inside the picture, none towards the canvas edge (Fill mask test round 30.10.: most
            # often good with Qwen and Fibo, clean at the crop's side; the narrow edge cut off the fill and its shadow)
            W, H = mask.size
            inner = (region.x > 0, region.y > 0, region.x + region.w < W, region.y + region.h < H)
            return fillmask.crop_fade(mask.crop(region.pil()), radius, inner)
        return imaging.auto_feather(mask.crop(region.pil()), radius)
    # the same soft mask the model got: the result blends exactly where the model blended it
    return imaging.prepare_mask(mask.crop(region.pil()), req.mask_grow, req.mask_blur)


NO_START_IMAGE = "Image to image needs a picture: open one in PhotoCraft, or set Denoise to 1.0."
NO_START_GRAPH = "This workflow cannot start from a picture (no sampler with a latent input): set Denoise to 1.0."
NO_LAYOUT_GRAPH = "This workflow cannot take a layout (no text encoder and empty latent at its sampler)."


def starts_from_image(req: "Request") -> bool:
    """Text to image with Denoise below 1.0: the picture is the start (image to image, user 26.11.)."""
    try:
        return req.mode == "txt2img" and float(req.start_denoise) < 1.0 - 1e-6
    except (TypeError, ValueError):
        return False


def hires_on(req: "Request") -> bool:
    """SDXL Text to image with the Hires fix ticked (a factor above 1; not with image to image). Never for an SD 1.5 file
    (user 9.12.: "lassen wir hiresfix für sd 1.5 weg")."""
    if str((getattr(req, "custom", None) or {}).get("family", "")) == "sd15":
        return False
    try:
        return req.mode == "txt2img" and float(getattr(req, "hires", 0) or 0) > 1.0 and not starts_from_image(req)
    except (TypeError, ValueError):
        return False


def opens_new_document(req: "Request") -> bool:
    """The result opens as a new document in its own size, not as a layer: Upscale, MiniMax without "Downsize to canvas"
    (gen_mp with new_document) and the Hires fix (user 9.12.: "dann wäre ein neues dokument besser")."""
    if req.mode == "upscale" or hires_on(req):
        return True
    return req.mode in ("txt2img", "edit") and getattr(req, "gen_mp", 0) > 0 and bool(getattr(req, "new_document", False))


def gp_batch(p) -> int:
    try:
        return max(1, int(getattr(p, "batch", 1) or 1))
    except (TypeError, ValueError):
        return 1


def is_editor(wf_paths: list) -> bool:
    """An instruction-based editor (Fibo) that never sees the mask."""
    return bool(wf_paths[0]) and not any(mask_is_used(workflows.read_graph(w)) for w in wf_paths)


def _where(sel: "imaging.Box", crop: "imaging.Box") -> tuple[str, int]:
    """Where the selection lies inside the crop in words, and the share of the crop it covers in percent."""
    cx = (sel.center[0] - crop.x) / max(1, crop.w)
    cy = (sel.center[1] - crop.y) / max(1, crop.h)
    horiz = "left" if cx < 0.38 else "right" if cx > 0.62 else "centre"
    vert = "upper" if cy < 0.38 else "lower" if cy > 0.62 else "middle"
    where = "centre" if (horiz == "centre" and vert == "middle") else f"{vert} {horiz}".replace("middle left", "left").replace("middle right", "right").replace("upper centre", "top centre").replace("lower centre", "bottom centre")
    return where, round(100 * sel.w * sel.h / max(1, crop.w * crop.h))


def placement_hint(sel: "imaging.Box", crop: "imaging.Box") -> str:
    """Where the selection lies inside the crop, in words, for instruction-based editors that only see the crop."""
    where, share = _where(sel, crop)
    return f" (Apply this only at the {where} of the image, in an area of roughly {share}% of the image; leave everything else as it is.)"


# Live test (Fibo 2 Edit Turbo, dragon on a meadow, 3 seeds): "Erase the main subject inside the red rectangle completely,
# as if it had never been there, and paint the empty scenery behind it" removed it every time. Failed: "Remove the object
# marked by the red outline ...", "... inside the red frame ... the red frame must not appear" (the model removed the
# frame and kept the subject). What works is a command to erase and to paint the scenery behind.
# Multi-part figure (knight with weapon, tight frame): "Erase the main subject ..." left head-less legs standing; naming
# "every part of it, its limbs, clothing, accessories and anything it holds" removed all of it in one pass (2 seeds).
REMOVE_PROMPT = ("Erase everything inside the red {shape} completely: the whole subject from top to bottom, including "
                 "every part of it, its limbs, clothing, accessories and anything it holds. Paint the empty scenery "
                 "behind it. Also remove the red {shape} itself.")


# Second wording, used for the second try: on a big table with food on it (tight frame) the first one changed nothing,
# this one removed the table and most of what stood on it (but it left the legs of a knight standing). Neither wording
# works everywhere, so the tries alternate A, B, A.
REMOVE_PROMPT_ALT = ("Erase everything inside the red {shape} completely: the whole object including everything standing "
                     "or lying on it and everything attached to it. Paint the empty scenery behind it, continuing the "
                     "surroundings. Also remove the red {shape} itself.")


# With a name for the object (an optional text, Flux Klein): the model is told WHAT to remove, not only where.
REMOVE_TARGET_PROMPT = ("Remove {target} that is inside the red {shape}, including every part of it and anything it holds or "
                        "stands on. Paint the empty scenery behind it, continuing the surroundings. Also remove the red {shape} itself.")
REMOVE_TARGET_PROMPT_ALT = ("Delete {target} inside the red {shape} completely and fill that area with the background that would be "
                            "behind it. Keep everything outside the red {shape} as it is. Also remove the red {shape} itself.")


def remove_prompt(mask: "Image.Image", attempt: int = 0, target: str = "") -> str:
    """The removal instruction; "rectangle" for a rectangular selection (tested), otherwise "outline". With a `target`
    (the name of the object) the instruction names it; a leading "remove" and a clause after a comma are handled by
    split_remove_text (T1 5.12.)."""
    target, keep = split_remove_text(target)
    if target:
        tpl = REMOVE_TARGET_PROMPT_ALT if attempt % 2 else REMOVE_TARGET_PROMPT
        return with_keep(tpl.format(target=target, shape=_shape(mask)), keep)
    return (REMOVE_PROMPT_ALT if attempt % 2 else REMOVE_PROMPT).format(shape=_shape(mask))


# Remove with a named object, Flux 3 / Flux 2 / Fibo (user 16.11., docs/tests/remove-name-ergebnis.md; Qwen keeps
# remove_prompt). Sentence D: objects that only partly reach into the selection stay (they were removed too with C).
REMOVE_NAMED_PROMPT = ("Remove {target} inside the red {shape} completely, including every part of it and anything it holds. "
                       "Paint the empty scenery behind it, continuing the surroundings. Keep every other object that only "
                       "partly reaches into the red {shape} exactly as it is. Also remove the red {shape} itself.")
# Empty field: the model's text model names the object inside the red outline (question a of the test, 2 to 5 words)
REMOVE_NAME_QUESTION = ("What is the main object inside the red outline? Answer with 2 to 5 English words, like \"the brown goat\". "
                        "Only the words, no sentence.")
# E (Flux 3): its upsampler writes the instruction for the user's words, with the crop Remove sends; a fixed end makes sure
# the red line goes too (user 16.11.: "Ganzer Satz, fester Schluss"; E against F 5:0)
REMOVE_WRITE_QUESTION = ("The user wants to remove this from the picture: \"{text}\". The object is marked with a red outline. "
                         "Write one or two short English sentences for an image editor that remove exactly this object completely, "
                         "with every part of it and anything it holds, and paint the empty scenery behind it. Describe the object "
                         "precisely (kind, colour, position) so that no other object is confused with it, and name objects nearby "
                         "that must stay. Only the sentences, no explanation.")
REMOVE_WRITE_END = " Also remove the red {shape} itself."
REMOVE_NAME_WORDS = 8          # at most this many words of a name the text model gave


_REMOVE_VERB = re.compile(r"^(please\s+)?(remove|delete|erase|get rid of|take out|take away)\b[\s:]*", re.I)
_REMOVE_CLAUSE = re.compile(r"\s*[,;]\s*|\s+(?:but|and)\s+(?=(?:keep|preserve|leave|do not|don't)\b)", re.I)


def split_remove_text(text: str) -> tuple[str, str]:
    """The Remove field split into (what to remove, a sentence about what stays): "remove the plant, preserve the railing"
    gave "Remove the remove the plant, preserve the railing inside ..." (T1 5.12.). A leading verb goes, the part after
    the first comma (or "and keep ...") becomes its own sentence ("Preserve the railing.")."""
    t = " ".join(text.split()).strip().rstrip(".!")
    t = _REMOVE_VERB.sub("", t).strip()
    parts = _REMOVE_CLAUSE.split(t, maxsplit=1)
    name = parts[0].strip().rstrip(".!,;")
    rest = parts[1].strip().rstrip(".!,;") if len(parts) > 1 else ""
    keep = (rest[0].upper() + rest[1:] + ".") if rest else ""
    return name, keep


def with_keep(prompt: str, keep: str) -> str:
    """The removal sentence with the user's "what stays" sentence before its last sentence (the red line goes)."""
    if not keep:
        return prompt
    mark = " Also remove the red "
    i = prompt.rfind(mark)
    return prompt[:i] + " " + keep + prompt[i:] if i >= 0 else prompt.rstrip() + " " + keep


def remove_user_name(text: str) -> str:
    """(F) The user's words as the name in sentence D: without a leading "remove" and without a clause after a comma
    (split_remove_text), only "the" in front when they have no article."""
    t, _keep = split_remove_text(text)
    if not t:
        return ""
    return t if t.split()[0].lower() in ("the", "a", "an") else "the " + t


def clean_remove_name(text: str) -> str:
    """The text model's answer to REMOVE_NAME_QUESTION as a name: only up to the first full stop or line break, without
    "inside the red outline", no quotes, no part of the picture that has to stay ("held in the hand" removed the hand,
    Flux 3, 16.11.), "the" in front unless it has an article, at most REMOVE_NAME_WORDS words."""
    t = " ".join(text.replace("\n", ". ").split()).strip().strip("\"'“”")
    t = re.split(r"(?<=\w)[.!?;](\s|$)", t, maxsplit=1)[0]
    t = re.sub(r"\s*\b(inside|within|in) the red(-| )?(outlined?|rectangle|frame|area)( area)?\b", "", t, flags=re.I)
    t = t.strip().strip("\"'“”,:").strip()
    t = re.sub(r"\s+(held|holding|carried|resting|lying|standing|placed)\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s+(in|on|at|across|under|next to) (the|a|an|his|her|their) (hands?|table|desk|floor|ground|foreground|"
               r"background)\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s+on (table|desk|floor|ground)$", "", t, flags=re.I)
    if not t:
        return ""
    words = t.split()[:REMOVE_NAME_WORDS]
    if words[0].lower() in ("the", "a", "an"):
        words[0] = words[0].lower()
    else:
        words.insert(0, "the")
    return " ".join(words).rstrip(",.:")


def clean_remove_writing(text: str) -> str:
    """(E) The upsampler's answer as it goes to the image model: one line, no quotes, no talk about the task (sentences that
    start "Here", "Note", "The user", "Only", "Sure"), at most three sentences, ending in a full stop."""
    t = " ".join(text.replace("\n", " ").split()).strip().strip("\"'“”")
    t = re.sub(r"^(here\b|sure\b|okay\b)[^:.!?]*:\s*", "", t, flags=re.I).strip("\"'“” ")   # "Here is the instruction: ..."
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]
    parts = [s for s in parts if not re.match(r"(here|note|the user|only|sure|okay|ok)\b", s, flags=re.I)][:3]
    t = " ".join(parts).strip("\"'“” ")
    if t and t[-1] not in ".!?":
        t += "."
    return t


def remove_named_prompt(mask: "Image.Image", name: str, keep: str = "") -> str:
    """Sentence D with a name ("the tree in the background"); `keep` (split_remove_text) before its last sentence."""
    return with_keep(REMOVE_NAMED_PROMPT.format(target=name, shape=_shape(mask)), keep)


def remove_written_prompt(mask: "Image.Image", written: str) -> str:
    """(E) The upsampler's instruction plus the fixed end."""
    return written.rstrip() + REMOVE_WRITE_END.format(shape=_shape(mask))


def _shape(mask: "Image.Image") -> str:
    box = imaging.mask_bbox(mask)
    rect = bool(box) and (np.asarray(mask.convert("L")) > 127).sum() >= 0.97 * box.w * box.h
    return "rectangle" if rect else "outline"


# Fill Selection with an instruction editor (Fibo ignores the mask): the selection is drawn into the picture as a red
# outline and this fixed sentence wraps the typed text. Live test (meadow + lake, "a red fox", "a campfire with a pot",
# "a rowing boat", "a heron"): the objects appeared at the marked spot; without the outline they appeared anywhere.
FILL_PROMPT = ("{text}. Place it only inside the red {shape}, scaled to fit it and blended into the scene "
               "(light, shadows, perspective). Do not change anything outside the red {shape}. "
               "Also remove the red {shape} itself.")


# Qwen Image 2.1 Edit read "scaled to fit it" as "small enough to fit": in the test round of 28.10. its boat and shark
# came out at a realistic size far inside the outline, where Fibo filled it. Qwen gets its own first sentence.
FILL_PROMPT_LARGE = ("{text}. Make it as large as the red {shape}, filling it from edge to edge, and blend it into "
                     "the scene (light, shadows, perspective). Do not change anything outside the red {shape}. "
                     "Also remove the red {shape} itself.")


# Flux 2 Klein: Qwen's sentence plus "its natural shape" (approach C of the Flux Fill round 2, 10.11.: 8 of 8 good on the
# eight harder cases, Qwen's sentence alone 6 of 8; the user chose C; docs/tests/fill-flux-ergebnis.md). The red line was
# left in none of the pictures.
FILL_PROMPT_NATURAL = ("{text}. Make it as large as the red {shape}, filling it from edge to edge, and blend it into the scene "
                       "(light, shadows, perspective). Give it its natural shape: the red {shape} only marks the area, it is not "
                       "the shape of the object. Do not change anything outside the red {shape}. Also remove the red {shape} itself.")


def fill_prompt(text: str, mask: "Image.Image", workflow: str | None = None) -> str:
    """The instruction for Fill with an instruction editor; Qwen's workflows get the wording that asks for the full size,
    Flux 2's that wording plus the natural shape."""
    name = Path(workflow).name if workflow else ""
    tpl = FILL_PROMPT_NATURAL if name.startswith("flux2-klein") else FILL_PROMPT_LARGE if name.startswith("qwen-image") else FILL_PROMPT
    return tpl.format(text=text.strip().rstrip(".!"), shape=_shape(mask))


# Fill Selection with a text, Ideogram 4.6 (user 10.12., way A): the selection goes out in one flat colour like Fill with
# an empty field (imaging.empty_area), no red outline; the flat area is the mark and nothing red can stay behind.
FILL_FLAT_PROMPT = ("{text}. Place it in the empty area of one flat colour, filling that area, and blend it into the scene "
                    "(light, shadows, perspective); no flat colour may remain. Do not change anything outside that area.")
# the same with a reference image (G68, user 10.12.: it left red boxes too): the text names the image, it is scaled to the area
FILL_FLAT_REF_PROMPT = ("{text}. Place it in the empty area of one flat colour, scaled to fill that area and blended into the "
                        "scene (light, shadows, perspective); no flat colour may remain. Do not change anything outside that area.")


def fill_flat_prompt(text: str, ref: bool = False) -> str:
    """The instruction for Fill with a text where the selection went out flat (FILL_FLAT_PROMPT; with a reference image
    FILL_FLAT_REF_PROMPT)."""
    return (FILL_FLAT_REF_PROMPT if ref else FILL_FLAT_PROMPT).format(text=text.strip().rstrip(".!"))


# Fill Selection with a reference image (FR2, user 7.12.): the typed text names the image by its tag ("place the cup from
# image 2 on the table"); the crop gets the red outline like Fill and this sentence follows the text. Qwen and Flux 2: the
# form of FR0 (N7, red outline); Flux 3: the sentence of probe P2 (6 of 6 good, the place first, then the outline goes).
FILL_REF_PROMPT = ("{text}. Place it inside the red {shape}, scaled and blended into the scene (light, shadows, perspective). "
                   "Do not change anything outside the red {shape}. Also remove the red {shape} itself.")
FILL_REF_PROMPT_P2 = ("{text}. Place it inside the red {shape}, exactly where the {shape} is, scaled and blended into the scene "
                      "(light, shadows, perspective). Then remove the red {shape} completely, no red line may remain in the "
                      "result. Do not change anything outside the red {shape}.")
FILL_REF_NO_TEXT = "Add a prompt first: say what to do with the image, e.g. “place the cup from image 2 on the table”."


def fill_ref_prompt(text: str, mask: "Image.Image", workflow: str | None = None) -> str:
    """The instruction for Fill Selection with a reference image (FR2): Flux 3 the P2 sentence, the others FR0's."""
    name = Path(workflow).name if workflow else ""
    tpl = FILL_REF_PROMPT_P2 if name.startswith("flux3-klein") else FILL_REF_PROMPT
    return tpl.format(text=text.strip().rstrip(".!"), shape=_shape(mask))


# Fill Selection with an empty field: the selection continues its surroundings (user 7.12., docs/plan/fill-leer-neutral.md).
# "flat" (Qwen, q-E0 / q-EP): the place goes out in one flat colour with the red outline and this sentence; every second
# variant also asks for the blur and grain. "denoise" (Flux 3, I0): its Text to image graph as an inpaint from the photo.
BLEND_PROMPT = ("The area inside the red {shape} is empty, a flat colour. Fill it with the same material and texture as its "
                "surroundings, so that the background continues naturally; no new objects. Do not change anything outside "
                "the red {shape}. Also remove the red {shape} itself.")
BLEND_PRESERVE = " Preserve the blur, sharpness and grain of the surroundings."
BLEND_PHOTO_PROMPT = ("A photograph. The same material and texture as the surroundings continues seamlessly across the whole "
                      "picture; no objects.")
BLEND_WORKFLOWS = {"flux3-klein-edit.json": "flux3-klein-t2i.json"}     # "denoise": the Text to image graph of the model
BLEND_DENOISE = 0.75
BLEND_CONTEXT = 0.5     # Flux 3 with an empty field: the crop around the selection (Request.blend_context overrides it)
BLEND_STATUS = "No prompt: blending into the surroundings"
BLEND_WHOLE = ("There is nothing around the selection to blend into: select a smaller area, or describe what should appear.")


_DRIFT_LOCK = threading.Lock()


def drift_wanted() -> bool:
    """The working copy, not a release and not a test (Bridge._measure_drift)."""
    return not os.environ.get("PCCOMFY_HOME") and (Path(__file__).resolve().parent.parent / "docs" / "plan").is_dir()


def is_blend(req: "Request") -> bool:
    """Fill Selection with an empty field, with a model that can blend into the surroundings."""
    return bool(req.fill_empty and req.mode == "inpaint" and not req.remove and not (req.params.prompt or "").strip())


def blend_prompt(mask: "Image.Image", k: int = 0) -> str:
    """Qwen's sentence for variant k (from 0): q-E0, q-EP, q-E0 ..."""
    return BLEND_PROMPT.format(shape=_shape(mask)) + (BLEND_PRESERVE if k % 2 else "")


def blend_request(req: "Request") -> "Request":
    """The request of a blend run with the values of the tests: no writer, box or object mask, the layer mask at full
    density, the variants one after the other (Qwen's sentences differ)."""
    req = dataclasses.replace(req, enhance=False, fill_box=False, fill_object=False, one_by_one=True)
    if req.fill_empty == "flat":          # the size follows "Send canvas in original size" like every Fill (user 7.12.; rated at 2 MP)
        return req
    wf = Path(req.workflow or "")
    t2i = wf.with_name(BLEND_WORKFLOWS[wf.name]) if wf.name in BLEND_WORKFLOWS else None
    if t2i is None or not t2i.is_file():
        raise BridgeError("Fill Selection with an empty prompt needs the workflow flux3-klein-t2i.json beside "
                          "flux3-klein-edit.json. Or describe what should appear in the selection.")
    # way F (user 8.12.: "G ist schlecht, es macht zu harte übergänge, H hat zu wenig kontext. wir nehmen F"): the soft
    # edge outside, Edge feather 10 %, Context 0.5, the mask at full density like every layer mask
    return dataclasses.replace(req, workflow=str(t2i), context=req.blend_context or BLEND_CONTEXT)


def outline_width(gen_w: int, gen_h: int) -> int:
    """Half thickness of the red outline in the generated picture: visible, but thin."""
    return max(2, round(max(gen_w, gen_h) / 300))


def _margin_sides(keep: "imaging.Box", canvas: tuple[int, int]) -> str:
    """Where the new canvas is: "left", "top and right", "left, top and bottom" ..."""
    W, H = canvas
    sides = [name for name, added in (("left", keep.x > 0), ("top", keep.y > 0),
                                      ("right", keep.x + keep.w < W), ("bottom", keep.y + keep.h < H)) if added]
    return ", ".join(sides[:-1]) + " and " + sides[-1] if len(sides) > 1 else (sides[0] if sides else "")


def outpaint_hint(keep: "imaging.Box", canvas: tuple[int, int]) -> str:
    """For instruction-based editors (Qwen, Flux), which ignore the mask: say what the white margin is."""
    return (f" (The white margin on the {_margin_sides(keep, canvas)} of the image is empty canvas. Extend the scene seamlessly into it, "
            "continuing what is visible at its edge, and leave no white. Keep the existing picture unchanged.)")


# Fibo's own wording (A/B test 28.10., 80 runs: margin filled in 30 of 30 runs on every side and on two sides, the old
# wording above in 11 of 26; the existing picture changed no more than with it)
# Krea 2 / MOSS Expand: the question for the Describe button. A/B test 29.10. (docs/tests/krea-moss-expand-ab.md): with an
# empty prompt ~22 of 24 margins got unrelated things, a description naming the main subject painted it twice in ~12 of 24,
# this description of the surroundings only fitted in 24 of 24.
SCENE_QUESTION = ("Describe only the setting and the background of this picture in one sentence: the place, the surfaces, "
                  "the style and the light. Do not mention the main subject (people, animals or the central object).")

# Flux 3 Expand (flux3-klein-outpaint.json): the outpaint LoRA's own first sentence, the typed text after "Scene:"; the
# margin is mid grey, the colour the LoRA was trained on (Pixaroma's "14. Flux 3 Klein - Outpaint")
FLUX3_OUTPAINT_PROMPT = ("Outpaint the image: replace the solid gray areas with a seamless continuation of the scene, "
                         "keeping the existing picture unchanged.")
GREY_OUTPAINT = (128, 128, 128)
# MiniMax Expand (minimax-h3-image-outpaint.json, user 4.12.): the sentence ausboss' MiniMax outpaint LoRA was trained on
MINIMAX_OUTPAINT_PROMPT = ("Outpaint <Picture 1>: replace the solid gray areas with a seamless continuation of the scene, "
                           "keeping the existing picture unchanged.")
_GREY_OUTPAINT_GRAPHS = {"flux3-klein-outpaint": FLUX3_OUTPAINT_PROMPT, "minimax-h3-image-outpaint": MINIMAX_OUTPAINT_PROMPT}


def _grey_sentence(workflow: str | None) -> str:
    name = Path(workflow).name if workflow else ""
    return next((s for stem, s in _GREY_OUTPAINT_GRAPHS.items() if name.startswith(stem)), "")


def grey_outpaint(workflow: str | None) -> bool:
    """The workflow wants a grey margin and the LoRA's sentence (Flux 3 and MiniMax Expand), not white and the hint."""
    return bool(_grey_sentence(workflow))


FIBO_OUTPAINT_PROMPT = ("Replace the white area on the {where} with a seamless continuation of the scene{text}. "
                        "Keep the existing picture unchanged.")


def outpaint_prompt(prompt: str, enhance: bool, keep: "imaging.Box", canvas: tuple[int, int], workflow: str | None = None) -> str:
    """The instruction for an outpaint with an instruction editor: the typed description, "replace white" (live test:
    Fibo needs these words) and the explanation of what the white margin is. Live test, enhancement off: the short
    suffix alone did not fill the margin, the explanation has to stay. `enhance` is unused on purpose: both paths get
    the same text, so a workflow without a text model (whose checkbox keeps its value) behaves the same.
    Fibo's workflows get FIBO_OUTPAINT_PROMPT instead, with the typed description inside the sentence."""
    prompt = prompt.strip()
    if grey_outpaint(workflow):
        return _grey_sentence(workflow) + (f" Scene: {prompt}" if prompt else "")
    if workflow and Path(workflow).name.startswith("fibo"):
        text = prompt.rstrip(".!")
        return FIBO_OUTPAINT_PROMPT.format(where=_margin_sides(keep, canvas), text=f", {text}" if text else "")
    if "replace white" not in prompt.lower():
        prompt += ", replace white" if prompt else "Replace white"
    return prompt + outpaint_hint(keep, canvas)


def after_prompt_nodes(graph: dict) -> set[str]:
    """Ids of the nodes that consume the written prompt (text encoder, sampler, decode, output ...)."""
    done = workflows.writer_chain(graph)
    if not done:
        return set()
    after: set[str] = set()
    changed = True
    while changed:
        changed = False
        for nid, n in graph.items():
            if nid in after or nid in done:
                continue
            links = [v[0] for v in n.get("inputs", {}).values() if isinstance(v, list) and v and isinstance(v[0], str)]
            if any(l in done or l in after for l in links):
                after.add(nid)
                changed = True
    return after


@dataclass
class Job:
    """What process_image works on and what placing the results needs (Bridge._plan): the picture, the crop that is
    generated and its size, and how a Fill / Remove / BBOX run is set up. All boxes in document pixels."""
    src: "Image.Image | None"                 # the whole picture as the model should see it (Expand: margin white/grey/clear)
    mask: "Image.Image | None"                # the selection (L, white = selected); None without one (and with BBOX)
    canvas: tuple[int, int]                   # the document's width and height
    region: "imaging.Box"                     # the crop that goes to the model and where the result goes back
    size: tuple[int, int]                     # the size the model draws (gw, gh)
    wf_paths: list                            # the workflow(s); [None] = the built-in graph
    editor: bool = False                      # an instruction editor (no mask node used)
    has_sel: bool = False                     # the selection counts in this mode
    keep: "imaging.Box | None" = None         # Expand: where the original lies in the extended canvas
    bbox: "imaging.Box | None" = None         # Fill / Expand: the selection's box
    obj_box: "imaging.Box | None" = None      # BBOX: the selection's box (<obj_1>)
    layout: "tuple | None" = None             # BBOX / Flux 3 Fill: the layout box for the graph
    found: "scribble.Found | None" = None     # Scribble on photo: where the scribble is
    removal: str = ""                         # "remove": Remove with an instruction editor (Bridge._kind)
    fill: bool = False                        # Fill with an instruction editor: the marked area plus a wrapper around the text
    fill_box: bool = False                    # Flux 3 Fill: the selection's box as <obj_1>, no red mark
    fill_flat: bool = False                   # Ideogram 4.6 Fill with a text: the selection flat, no red mark (FILL_FLAT_PROMPT)
    marked: bool = False                      # the crop gets the red outline
    blend: str = ""                           # Fill with an empty field: "flat" or "denoise" (blend_request)
    orig: int = 0                             # the document's index and name when the picture was taken (_run_take)
    orig_name: str = ""


@dataclass
class Processed:
    """What process_image gives back: the results per workflow [(label, [images])] in the size the model drew them (the
    Detail mix of Upscale / Refine / Edit already done), the crop as sent without a mark, and the plan and request used."""
    results: list
    crop_plain: "Image.Image | None"
    job: Job
    req: "Request"


from .bridge_tools import BridgeToolsMixin  # noqa: E402  (after the names it takes from here, see bridge_tools.py)


class Bridge(BridgeToolsMixin):
    def __init__(self, pc: PhotoCraft, comfy: ComfyUI, exchange_dir: str | Path, keep_files: bool = False):
        self._seq_src = None     # (picture, mask) of the first variant while variants run one after the other
        self._variant_no = None  # (k from 1, n) of the variant that runs now in that case; sent to ComfyUI (queue windows)
        # the same run, one entry per variant (user 24.11. evening, choice C): {"status": waiting|running|done|cancelled|error,
        # "t0", "t1"}; the queue window shows a row for each, and its ✕ on a waiting one skips that variant (skip_variant)
        self.seq_rows: list[dict] = []
        self._seq_written = ""   # what the writer wrote for variant 1: the later variants take it (user 24.11.: "nur 1x")
        # variant 1's selection state for the later ones (Fill, Remove, Expand ×n, user 28.11.): its result is placed by then,
        # Expand's empty area is covered and its selection gone: {"has_sel", "keep", "named"}
        self._seq_take: dict | None = None
        self.pc = pc
        self.comfy = comfy
        try:     # the connection log (comfy.ComfyUI._log) lives next to runs.jsonl
            comfy.log_file = Path(exchange_dir).expanduser() / "comfy-net.log"
        except (AttributeError, TypeError):
            pass
        self.exchange = Path(exchange_dir).expanduser()
        self.exchange.mkdir(parents=True, exist_ok=True)
        self.keep_files = keep_files
        self.pipeline = ""
        self.last_vgl = ""
        # the prompts the writer wrote (writer_key -> text), user 20.11.: the same request, picture, text model and writer seed
        # send the kept text, so a run of another graph in between (ComfyUI keeps only the last graph's results) does not
        # make the writer write again; "Reroll prompt" (a new seed) gives a new key. Kept while the plugin runs.
        self._written: dict[str, str] = {}
        self._scribble_layer = None      # Scribble on photo: the id of the scribble layer found on top (hidden after the run)
        self._cancel = threading.Event()
        # one at a time talks to PhotoCraft's documents (docs/plan/generate-queue.md): the run's export and placing, and the
        # queue's snapshot of a picture taken while a run is on (jobqueue.QueueRunner uses this lock); not held at ComfyUI
        self.pc_lock = threading.RLock()
        self._cancel_all = threading.Event()    # "Cancel all": stops the variants and comparison runs that would follow too
        self.on_preview = None                  # the window's callback for live preview frames (PIL images), see Request.preview
        self.running_prompt: str | None = None  # the prompt id this bridge waits for at ComfyUI now (stop_at_comfy, user 25.11.)
        self.on_taken = None                    # called once with (picture, index, name) when a run has exported its picture
        self._tmp: list[Path] = []
        self._snap: dict | None = None          # history snapshot taken before the last generation (for "Undo AI edit")
        self._snap_error = ""
        self._redo: dict | None = None          # snapshot of the state before an undo, for "Redo AI edit"
        self._batch_snaps: dict[str, dict] = {}  # document name -> snapshot before the latest batch that placed a result in it
        self._last_expand: dict | None = None   # the last Expand: document, canvas size, where the original lies, result layers
        self._preview: dict | None = None       # the feather preview while it is shown: document, saved selection, mask
        self._last_models: frozenset | None = None   # model files of the last graph queued (None = none yet): see FREE_BEFORE
        self.freed = 0                          # how often the GPU memory was freed before a run (tests, runs.jsonl)

    def cancel(self) -> None:
        """Cancel the run that is on now; variants / comparison runs that follow one after the other still go on."""
        self._cancel.set()

    def skip_variant(self, k: int) -> bool:
        """✕ on a waiting variant in the queue window (user 24.11. evening, choice C): variant k (from 1) of the run that
        goes one after the other does not start; the others go on. False when it is not waiting (any more)."""
        rows = getattr(self, "seq_rows", None) or []
        if 1 <= k <= len(rows) and rows[k - 1]["status"] == "waiting":
            rows[k - 1]["status"] = "cancelled"
            return True
        return False

    def cancel_all(self) -> None:
        """Cancel the run that is on now and every one that follows it."""
        self._cancel_all.set()
        self._cancel.set()

    def stop_at_comfy(self) -> bool:
        """The window closes during a run (user 25.11.): stop the run now and the ones that would follow, and tell ComfyUI
        at once (by its prompt id only, never a bare /interrupt), because the worker thread ends with the process before
        it could. True when a prompt was stopped at ComfyUI."""
        self._cancel.set()
        self._cancel_all.set()
        pid = self.running_prompt
        if not pid:
            return False
        try:
            self.comfy.interrupt(pid)
        except Exception:
            return False
        return True

    def cancel_all_requested(self) -> bool:
        return self._cancel_all.is_set()

    def reset_cancel_all(self) -> None:
        """A new Generate starts: an earlier "Cancel all" no longer counts."""
        self._cancel_all.clear()

    # ---------- main operation ----------

    def run(self, req: Request, progress: Progress | None = None) -> dict:
        progress = progress or (lambda f, m, **kw: None)
        self._cancel.clear()
        req, p, tag = self.begin(req)
        self._plan_take, self._plan_written, self.last_plan = None, "", None
        first_seed, n = p.seed, max(1, int(req.variants or 1))
        # G30 (user 4.12.): only a run started with Generate is checked for "the same as the last run" (the hint and the
        # second click belong to the click); a queued job and ↻ (a variant made again on purpose) are not
        self._same_check_on = True
        try:
            if (req.mode in SCALE_MODES or req.one_by_one) and int(req.variants) > 1:
                return self._run_sequence(req, p, tag, progress)
            return self._run(req, p, tag, progress)
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._same_check_on = False
            self.last_plan = self._make_plan(first_seed, n)
            self._cleanup()

    def _make_plan(self, first_seed, n: int) -> dict | None:
        """What ↻ needs to make one variant of the run that just ended again (user 28.11.): the request, the params and the
        planned job (picture, mask, scribble, Expand area, region, canvas) the run took from PhotoCraft, its document and
        canvas size, the first seed and the text the writer wrote. None when the run took nothing (an error before)."""
        take = getattr(self, "_plan_take", None)
        self._plan_take = None
        if take is None:
            return None
        req, p, job = take
        try:
            size = tuple(int(v) for v in job.canvas)
        except (AttributeError, TypeError, ValueError):
            return None
        written = getattr(self, "_plan_written", "") or getattr(self, "last_vgl", "") or ""
        return {"req": req, "p": p, "job": job, "doc": str(getattr(job, "orig_name", "") or ""), "size": size,
                "first_seed": int(first_seed if first_seed is not None else p.seed), "n": max(1, int(n)), "written": written}

    def process_plan(self, plan: dict, k: int, tag: str, progress: Progress | None = None):
        """Variant k (from 0) of a run that ended, from its plan (_make_plan), ComfyUI only: its own seed (first + 7919 * k,
        as _run_sequence gives it), the picture, mask and scribble of that run, the text its writer wrote. Placing is up to
        the caller (the queue, jobqueue.QueueRunner). Returns (request, params, Processed)."""
        req = dataclasses.replace(plan["req"], variants=1)
        p = dataclasses.replace(plan["p"], seed=(int(plan["first_seed"]) + 7919 * int(k)) % (2**31), batch=1)
        self._retry_written = str(plan.get("written") or "")
        self._variant_no = (int(k) + 1, int(plan["n"])) if int(plan["n"]) > 1 else None
        try:
            return req, p, self.process_image(req, p, plan["job"].src, tag=tag, progress=progress, job=plan["job"])
        finally:
            self._retry_written = ""
            self._variant_no = None

    def begin(self, req: Request) -> tuple[Request, workflows.GenParams, str]:
        """A run starts: the request checked and made ready (Remove as Fill, the prompt without the placeholder, a seed, the
        batch size; req.params is changed in place) and a tag for the file names. run() and a job without PhotoCraft
        (process_image, the batch of docs/plan/speichern-queue-batch.md) both start here."""
        if req.mode not in MODES:
            raise BridgeError(f"Unknown mode: {req.mode}")
        if req.mode == "remove":
            req = dataclasses.replace(req, mode="inpaint", remove=True)
        p = req.params
        for old in models.OLD_REF_MARKS:     # a prompt saved before 22.11.
            p.prompt = (p.prompt or "").replace(old, models.REF_MARK)
        if req.scribble and req.refs and models.REF_MARK in (p.prompt or ""):
            # Reference at scribble: the object was not typed in (user 15.11.); checked before sketch_text, which would turn
            # the mark (SUBJECT, the same as Scribble on photo since 22.11.) into "what they show"
            raise BridgeError(models.REF_MARK_LEFT)
        p.prompt = strip_placeholder(sketch_text(p.prompt))   # the unedited "<DESCRIBE THE IMAGE>" of a preset is no instruction
        if req.scribble and req.mode != "edit":
            raise BridgeError("Scribble on photo runs as a whole-picture edit.")
        if p.seed is None or p.seed < 0:
            p.seed = random.randint(0, 10**8 - 1)      # at most 8 digits: it fits the seed field
        if p.writer_seed is None or p.writer_seed < 0:
            p.writer_seed = random.randint(0, 10**8 - 1)
        p.batch = max(1, int(req.variants))
        tag = uuid.uuid4().hex[:8]
        if req.refs and req.mode == "inpaint" and not (p.prompt or "").strip():
            raise BridgeError(FILL_REF_NO_TEXT)        # an image but no words: the window holds Generate back too (FR1)
        if is_blend(req):
            req = blend_request(req)
        _wfs = workflows.resolve(req.workflow) if req.workflow else [None]
        self.last_vgl = ""
        self._scribble_layer = None
        if req.refs:
            if req.mode not in REF_MODES:
                raise BridgeError("Reference images work in the mode Multi image edit.")
            if req.tag_style:          # "image 2" typed for MiniMax becomes "<Picture 2>" (T1 5.12.)
                p.prompt = refslots.to_style(p.prompt, req.tag_style)
            slots = [workflows.ref_slot_count(workflows.load_template(w)) for w in _wfs if w]
            if not req.workflow or not slots or min(slots) < len(req.refs):
                raise BridgeError(f"This model's workflow has room for {min(slots) if slots else 0} reference image(s), "
                                  f"{len(req.refs)} are in the slots.")
        if req.mode in SCALE_MODES:
            if not (req.workflow and all(workflows.has_upscale_slot(workflows.load_template(w)) for w in _wfs)):
                raise BridgeError("Upscale and Refine Image need a workflow that sets the result's size (a node titled "
                                  "pc:upscale), e.g. flux3-klein-upscale.json.")
            if req.mode == "upscale" and not 1.0 <= float(req.scale) <= 8.0:
                raise BridgeError("Upscale factor: between 1 and 8.")
        if req.enhance and req.mode not in SCALE_MODES and not p.prompt.strip() and not self._kind(req, p, _wfs):
            for w in _wfs:
                if w and prompt_phase_nodes(workflows.read_graph(w)):
                    raise BridgeError("Type an instruction first: this workflow's text model writes the prompt from it "
                                      "(e.g. \"a large helicopter on the meadow\"). An empty one gives an arbitrary image.")
        return req, p, tag

    def _run_sequence(self, req: Request, p: workflows.GenParams, tag: str, progress: Progress) -> dict:
        """Upscale and Refine with several variants (user 2.11.), and Sketch, Scribble and Multi Edit (user 24.11., choice A:
        "nacheinander"): one after the other, each with its own seed, instead of one batch (the tiled graphs have no batch
        and a batch would need the VRAM n times). Variant 2 and later take the picture, selection and scribble of variant 1. Every result is placed in PhotoCraft as
        soon as it is done: Upscale opens it as a new document, Refine puts it on top as a layer (the one before is hidden).
        After the last one the layers go into one group, as with the other functions."""
        n = max(1, int(req.variants))
        first_seed = p.seed
        sess = self.pc.connect().session()
        orig_name = sess["documents"][sess["active"]]["name"] if sess.get("active") is not None else ""
        self._seq_src = None
        self._seq_written = ""
        self._seq_take = None
        if req.choose:
            self._choice = None         # the variants of this run gather here for the picker window (_place)
        rows = self.seq_rows = [{"status": "waiting", "t0": None, "t1": None} for _ in range(n)]
        results: list[dict] = []
        layers: list = []          # newest first (the top of the stack)
        try:
            skipped = 0
            for v in range(n):
                if self._cancel_all.is_set():
                    for r in rows[v:]:
                        if r["status"] == "waiting":
                            r["status"] = "cancelled"
                    raise Cancelled()
                if rows[v]["status"] == "cancelled":     # its ✕ in the queue window: this variant is left out
                    skipped += 1
                    if v == n - 1 and not results:
                        raise Cancelled()
                    continue
                self._cancel.clear()      # "Cancel" only ends the variant that was on: the next one starts normally

                def sub(f, msg="", v=v, **kw):
                    progress((v + min(max(float(f), 0.0), 1.0)) / n, f"Variant {v + 1}/{n}: {msg}" if msg else msg, **kw)

                if v and orig_name:      # Upscale opened a new document: the next variant starts from the original one again
                    self._activate_doc(orig_name)
                pv = dataclasses.replace(p, seed=(first_seed + 7919 * v) % (2**31), batch=1)
                self._variant_no = (v + 1, n)    # "variant k of n" in every queue window (process_image sends it)
                rows[v].update(status="running", t0=time.time())
                try:
                    res = self._run(dataclasses.replace(req, variants=1), pv, f"{tag}{v}", sub, seq=(v, n))
                except Cancelled:
                    rows[v].update(status="cancelled", t1=time.time())
                    if self._cancel_all.is_set() or v == n - 1 and not results:
                        raise
                    skipped += 1          # this variant is dropped, the others go on
                    continue
                except Exception:
                    rows[v].update(status="error", t1=time.time())
                    raise
                rows[v].update(status="done", t1=time.time())
                if not self._seq_written:
                    self._seq_written = self.last_vgl or ""
                    self._plan_written = self._seq_written
                results.append(res)
                if v and layers and res["layers"]:
                    self._try("layer.hideLayers", {"layer": layers[0]})    # the new result is the visible one on top
                layers = list(res["layers"]) + layers
        finally:
            self._seq_src = None
            self._seq_written = ""
            self._seq_take = None
            self._variant_no = None
            for r in rows:                  # an error ended the run: what had not started does not start any more
                if r["status"] == "waiting":
                    r["status"] = "cancelled"
            group = None
            if len(layers) > 1 and req.mode != "upscale":        # Upscale: new documents, nothing to group
                group = self._group(layers, group_title(req, f"AI {req.mode} variants"))
            if req.mode == "outpaint" and getattr(self, "_last_expand", None) and layers:     # Expand again hides all of them, not the last one
                self._last_expand = dict(self._last_expand, layers=list(layers))
        last = results[-1] if results else {}
        choose = 0
        if req.choose:
            choose, layer = self.variant_finish()
            layers = [layer] if layer is not None else layers
        out = dict(last, seed=first_seed, layers=layers, group=group, choose=choose or None,
                   zoomed=[z for r in results for z in (r.get("zoomed") or [])])      # each variant's own (seq numbers)
        if req.mode == "upscale":
            out["documents"] = sum(r.get("documents", 0) for r in results)
        progress(1.0, f"Done: {n - skipped} variants (seed {first_seed})" if skipped else f"Done: {n} variants (seed {first_seed})", phase="place")
        return out

    @staticmethod
    def _kind(req: Request, p, wfs: list) -> str:
        """"remove": Remove, only with an instruction editor (a workflow that does not use the mask, i.e. Fibo): the
        selection is drawn into the picture as a red outline and a fixed instruction says what to do. "" = a normal run.
        Fill Selection with an editor and no text is an error, unless the model blends into the surroundings (is_blend)."""
        if req.mode != "inpaint" or not wfs or not wfs[0]:
            if req.remove:
                raise BridgeError("Remove Selection needs an instruction-editor workflow (Fibo, Qwen, Flux Klein).")
            return ""
        editor = not any(mask_is_used(workflows.read_graph(w)) for w in wfs)
        if req.remove:
            if not editor:
                raise BridgeError("Remove Selection needs an instruction-editor workflow, this one uses the mask to inpaint.")
            return "remove"
        if editor and not p.prompt.strip() and not is_blend(req):
            raise BridgeError("Fill Selection needs a text with this model: describe what should appear in the selection "
                              "(\"a helicopter on the meadow\"). Qwen Image 2.1 and Flux 3 also take an empty prompt and "
                              "blend into the surroundings. To take something away use \"Remove Selection\".")
        return ""

    def _remove_named(self, req: Request, crop: "Image.Image", sel: "Image.Image", progress: Progress) -> str:
        """Remove with a named object (Flux 3 E, Flux 2 / Fibo F; user 16.11.): the instruction for this run. `crop` is the
        picture the model gets (red outline), `sel` the selection in the crop. Typed words: F puts them into sentence D, E
        lets the writer write the instruction (fixed end). Empty field: the writer names the object, sentence D. "" (the
        old sentence without a name) when the writer is missing or gives nothing usable."""
        typed = req.remove_target.strip()
        if typed and req.remove_style == "F":
            return remove_named_prompt(sel, remove_user_name(typed), split_remove_text(typed)[1])
        if not req.remove_writer:
            return remove_named_prompt(sel, remove_user_name(typed), split_remove_text(typed)[1]) if typed else ""
        say = (lambda f, m, **kw: progress(0.12, "Writing the removal instruction" if typed else "Naming the object", phase="prepare"))
        if typed:          # E
            text = clean_remove_writing(self._describe(crop, say, REMOVE_WRITE_QUESTION.format(text=typed.replace('"', "'")),
                                                       clip=req.remove_writer))
            return remove_written_prompt(sel, text) if text else remove_named_prompt(sel, remove_user_name(typed),
                                                                                     split_remove_text(typed)[1])
        name = clean_remove_name(self._describe(crop, say, REMOVE_NAME_QUESTION, clip=req.remove_writer))
        return remove_named_prompt(sel, name) if name else ""

    # ---------- waiting for ComfyUI, with separate prompt / image phases ----------

    def _timings_file(self) -> Path:
        return self.exchange / "timings.json"

    def _load_timings(self) -> dict:
        try:
            return json.loads(self._timings_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_timing(self, key: str, seconds: float) -> None:
        t = self._load_timings()
        t[key] = round(seconds, 1)
        try:
            self._timings_file().write_text(json.dumps(t, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _queue_wait(self, graph, wf, progress):
        """Queue a small job (cut-out, description) and wait for it; the websocket is open before the job is queued and
        closed whatever happens."""
        ws = self.comfy.open_events()
        try:
            prompt_id = self.comfy.queue(graph)
            self._last_models = graph_models(graph)
            return self._wait(prompt_id, graph, str(wf), 0.1, 0.85, "", progress, ws=ws)
        finally:
            self.comfy.close_events(ws)

    def _wait(self, prompt_id, graph, wf, start, span, suffix, progress, on_preview=None, ws=None, on_output=None):
        """comfy.wait with the work split in "prompt" (text model) and "image" (the image model), each with its
        own fraction, elapsed time and, once a run has been timed, an estimate for the text phase."""
        self.running_prompt = prompt_id         # what stop_at_comfy stops when the window closes during the run
        try:
            return self._wait_inner(prompt_id, graph, wf, start, span, suffix, progress, on_preview, ws, on_output)
        finally:
            if self.running_prompt == prompt_id:
                self.running_prompt = None

    def _wait_inner(self, prompt_id, graph, wf, start, span, suffix, progress, on_preview=None, ws=None, on_output=None):
        writer = prompt_phase_nodes(graph)
        after = after_prompt_nodes(graph)
        key = (Path(wf).stem if wf else "builtin") + ":prompt"
        expected = self._load_timings().get(key)
        t0 = time.monotonic()
        marks = {"phase": None, "since": t0, "prompt_secs": None, "node": None, "node_since": t0, "tiles": 0}
        sampler = workflows.main_sampler(graph)

        trail = []          # the nodes ComfyUI reported, in order, with how often in a row: "403x40 8 10x21" (comfy-net.log)

        def on(f, msg, node=None):
            now = time.monotonic()
            if trail and trail[-1][0] == node:
                trail[-1][1] += 1
            else:
                trail.append([node, 1])
            if node != marks["node"]:                 # ComfyUI moved on to another node
                marks["node"], marks["node_since"] = node, now
            if f >= 0 and node is not None and sampler is not None and _root_id(node) == sampler:
                # a new tile only when the sampler starts again from the beginning (its step falls back): every tile of
                # a tiled upscale does; a node that reports in between does not ("tile 2" in Qwen Sketch, user 25.11.)
                if marks.get("sf") is None or f < marks["sf"]:
                    marks["tiles"] += 1
                marks["sf"] = f
            stage = stage_label(graph, node) if now - marks["node_since"] >= STAGE_AFTER_S else ""
            if writer and node in after and marks["prompt_secs"] is None:
                marks["prompt_secs"] = now - t0
                self._save_timing(key, marks["prompt_secs"])
            phase = "prompt" if (writer and marks["prompt_secs"] is None) else "image"
            if phase != marks["phase"]:
                marks["phase"], marks["since"] = phase, now
            elapsed = now - marks["since"] if phase == "prompt" else now - t0 - (marks["prompt_secs"] or 0)
            if phase == "prompt":
                pf = min(0.95, elapsed / expected) if expected else -1.0
                text = f"Expanding Prompt… {elapsed:.0f} s" + (f" (usually ~{expected:.0f} s)" if expected else "")
                overall = start + span * 0.3 * (pf if pf >= 0 else 0)
            else:
                if f >= 0:
                    marks["img_f"] = f
                    marks["img_msg"] = msg
                # between two sampler steps ComfyUI is silent: keep the last real value instead of flipping
                # the bar back to "unknown" (that made it blink)
                pf = marks.get("img_f", -1.0)
                text = (marks.get("img_msg") or "Generating the image…") if pf >= 0 else f"Generating the image… {elapsed:.0f} s"
                share = 0.3 if writer else 0.0
                overall = start + span * (share + (1 - share) * pf) if pf >= 0 else -1
            if phase == "image" and pf >= 0 and marks["tiles"] > 1:
                text = f"tile {marks['tiles']} · {text}"
            if phase == "image" and stage and not (node is not None and sampler is not None and _root_id(node) == sampler):
                progress(-1, stage + suffix, phase="stage", phase_fraction=-1.0, elapsed=now - marks["node_since"])
                return
            progress(overall, text + suffix, phase=phase, phase_fraction=pf, elapsed=elapsed)

        kw = {"on_preview": on_preview} if on_preview is not None else {}
        if ws is not None:
            kw["ws"] = ws
        if on_output is not None and _accepts(self.comfy.wait, "on_output"):     # (a test's fake ComfyUI may not take it)
            kw["on_output"] = on_output
        try:
            return self.comfy.wait(prompt_id, on_progress=on, cancelled=self._cancel.is_set, **kw)
        finally:
            # which nodes reported in which order, and the tile count: to find where a "tile 2" without tiles comes from
            # (Qwen Sketch after a stopped run, window test 25.11.)
            log = getattr(self.comfy, "_log", None)
            if callable(log):
                try:
                    log("wait_nodes", prompt=str(prompt_id)[:8], sampler=sampler, tiles=marks["tiles"],
                        nodes=" ".join(f"{n}x{c}" if c > 1 else str(n) for n, c in trail[-60:]))
                except Exception:
                    pass

    @staticmethod
    def _auto_stages(req: Request, wf: str, mp: float) -> Request:
        """A stage with `auto_on_above_mp` (pc_stage_off) is switched on when the result is larger than that, and the stages it
        excludes are switched off: the result is too big for one pass (Fibo Upscale: Tiles above 3 MP, without the model stage)."""
        info = workflows.stage_info(workflows.load_template(wf))
        auto = next((st for st in info if st["auto_mp"] and mp > st["auto_mp"]), None)
        if auto is None:
            return req
        stage_on = req.stage_on and (not info or info[0]["id"] == auto["id"] or info[0]["id"] not in auto["excludes"])
        off = {str(x) for x in req.stages_off} - {auto["id"]}
        off |= {st["id"] for st in info[1:] if st["id"] in auto["excludes"]}
        return dataclasses.replace(req, stage_on=stage_on, stages_off=sorted(off))

    def _run(self, req: Request, p: workflows.GenParams, tag: str, progress: Progress, seq: tuple | None = None) -> dict:
        """seq = (k, n): this is variant k (from 0) of n that run one after the other (_run_sequence).
        Three parts (docs/plan/speichern-queue-batch.md, step 2): the picture and the selection from PhotoCraft (here),
        process_image (ComfyUI only, also usable without PhotoCraft) and _place (the results back into PhotoCraft).
        The PhotoCraft parts hold pc_lock (a picture queued meanwhile is taken between them, never in the middle)."""
        lock = self._pc_lock()
        t0 = time.monotonic()
        with lock:
            req, p, job = self._run_take(req, p, tag, progress, seq)
        t0 = self._tlog("take", t0, seq=seq[0] if seq else "-")
        if not seq or getattr(self, "_plan_take", None) is None:     # ↻ later: the first variant that took its picture
            self._plan_take = (req, p, job)
        out = self.process_image(req, p, job.src, tag=tag, progress=progress, job=job)
        t0 = self._tlog("process", t0)
        with lock:
            t0 = self._tlog("lock_wait", t0)
            try:
                return self._place(req, p, out, job.orig, job.orig_name, tag, progress, seq)
            finally:
                self._tlog("place", t0)

    def _tlog(self, step: str, t0: float, **fields) -> float:
        """How long a step of the run took, as one line in comfy-net.log (user 8.12.: "placing the result" after ×3 took
        very long on a 12 MP picture; measured before anything is changed). Returns the new start time."""
        now = time.monotonic()
        log = getattr(getattr(self, "comfy", None), "_log", None)
        if log is not None:
            log("step", name=step, ms=int((now - t0) * 1000), **fields)
        return now

    def _pc_lock(self):
        lock = getattr(self, "pc_lock", None)
        if lock is None:            # a Bridge made without __init__ (tests)
            lock = self.pc_lock = threading.RLock()
        return lock

    def _run_take(self, req: Request, p: workflows.GenParams, tag: str, progress: Progress, seq: tuple | None):
        """The first part of _run: the picture, the selection and the scribble from PhotoCraft, planned for process_image."""
        pc = self.pc.connect()
        if self._preview:   # the feather preview is still shown: the user's own selection comes back before the run
            self.hide_feather()
        quick = self._quick_mask_off()      # before the snapshot and the selection checks: the selection is what the run uses
        sess = pc.session()
        orig = sess.get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        orig_name = sess["documents"][orig]["name"]
        if req.mode != "upscale" and not (seq and seq[0]):   # Upscale only opens a new document: nothing to undo in this one; one snapshot for all variants
            self._snapshot(orig_name)   # one click back to here, however many history steps the run adds
        doc = pc.document()
        if req.bbox and req.mode == "edit" and not doc.get("hasSelection"):
            raise BridgeError(BBOX_NO_SELECTION)       # Insert reference without a selection: no run (user 23.11.; was a plain edit)
        box_sel = bool(req.bbox and req.mode == "edit" and doc.get("hasSelection"))   # BBOX: the selection stays, it is the box
        if req.mode in ("edit", "txt2img") and doc.get("hasSelection") and not box_sel:
            pc.execute("select.all")     # these work on the whole picture: show it (the selection is then the whole canvas)

        later = bool(seq and seq[0] and getattr(self, "_seq_take", None) is not None)    # variant 2 and later of Fill, Remove, Expand ×n
        keep = None  # outpaint: where the original image lies in the extended canvas
        if req.mode == "outpaint" and later:
            keep = self._seq_take["keep"]          # variant 1's result covers the empty area now
        elif req.mode == "outpaint":
            progress(0.02, "Finding the empty canvas area", phase="prepare")
            keep = self._select_new_area(req, orig, tag)
            doc = pc.document()

        W, H = doc["width"], doc["height"]
        has_sel = bool(doc.get("hasSelection")) and req.mode not in ("edit", "txt2img", "refine", "upscale")   # these work on the whole canvas, a selection is ignored (Refine since 1.11., Upscale since 6.11., user)
        if later:
            has_sel = self._seq_take["has_sel"]
        elif seq and req.mode in ("inpaint", "outpaint"):
            self._seq_take = {"has_sel": has_sel, "keep": keep, "named": None}
        if req.mode == "inpaint" and not has_sel:
            raise BridgeError(QUICK_MASK_NO_SELECTION if quick else NO_SELECTION)
        wf_paths = workflows.resolve(req.workflow) if req.workflow else [None]
        editor = self._check_mode(req, p, wf_paths)

        src = mask = found = None
        if req.mode != "txt2img" or has_sel or starts_from_image(req):
            if seq and seq[0] and self._seq_src is not None:
                src, mask = self._seq_src[:2]  # variant 2 and later: the picture of variant 1, not one with its result in it
            else:
                progress(0.05, "Exporting the image from PhotoCraft", phase="prepare")
                src, mask = self._export(orig, tag, need_mask=has_sel or box_sel)
                self._seq_src = (src, mask) if seq else None
                taken, self.on_taken = getattr(self, "on_taken", None), None
                if taken is not None:       # the variants of this run in the queue take this picture (no second export)
                    try:
                        taken(src, orig, orig_name)
                    except Exception:
                        pass
            if req.scribble and seq and seq[0] and self._seq_src is not None and len(self._seq_src) > 2:
                found = self._seq_src[2]       # variant 2 and later: variant 1's result is on top now, not the scribble
                self._scribble_layer = self._seq_src[3]
            elif req.scribble:
                progress(0.07, "Finding the scribble", phase="prepare")
                found = self._find_scribble(orig, tag, src)
                if found is None:
                    raise BridgeError(models.NO_SCRIBBLE)
                if seq and self._seq_src is not None:
                    self._seq_src = (*self._seq_src[:2], found, self._scribble_layer)
        req, job = self._plan(req, p, src, mask, (W, H), wf_paths, editor, has_sel, box_sel=box_sel, keep=keep, found=found)
        job.orig, job.orig_name = orig, orig_name
        return req, p, job

    @staticmethod
    def _check_mode(req: Request, p: workflows.GenParams, wf_paths: list) -> bool:
        """Edit and Text to image need a prompt (Edit an instruction editor); an editor always runs at denoise 1.0.
        Returns whether the workflow is an instruction editor."""
        # an instruction-based editor (Fibo) never sees the mask: it gets the white margin as it is plus a sentence
        # saying what it is; a smeared edge fill would look finished to it and come back unchanged
        editor = is_editor(wf_paths)

        if req.mode == "edit" and not (wf_paths[0] and editor):
            raise BridgeError("Edit Image needs an instruction-based edit workflow (Fibo, Qwen Image 2.1 Edit, Flux 2/3 Klein edit).")
        if req.mode == "edit" and not p.prompt.strip():
            raise BridgeError("Describe the edit in the prompt (it applies to the whole picture).")
        if req.mode == "txt2img" and not p.prompt.strip():
            raise BridgeError("Describe the picture in the prompt.")
        if editor and p.denoise != 1.0:
            # live test (Image → image at 0.6): an instruction editor starts from an empty latent, so a denoise below 1.0
            # gives a broken picture (a whole creek of ducks); at 1.0 the same instruction edits the picture correctly
            p.denoise = 1.0
        return editor

    def _plan(self, req: Request, p: workflows.GenParams, src: "Image.Image | None", mask: "Image.Image | None",
              canvas: tuple[int, int], wf_paths: list, editor: bool, has_sel: bool, box_sel: bool = False,
              keep: "imaging.Box | None" = None, found: "scribble.Found | None" = None) -> "tuple[Request, Job]":
        """From the picture and the selection (both in document size) to what process_image needs: the crop, the size the
        model draws, the kind of Fill / Remove, the BBOX layout. No PhotoCraft here. Sets p.width / p.height (and the
        megapixels of Upscale / Refine); the request comes back changed when a stage switches on by itself (_auto_stages)."""
        W, H = canvas
        layout = obj_box = None      # BBOX: (box in document pixels, document size); the mask itself is not used further
        if req.mode != "txt2img" or has_sel:
            if box_sel:
                obj = imaging.mask_bbox(mask)
                mask = None
                if obj is None:
                    raise BridgeError("The selection is empty.")
                layout = ((obj.x, obj.y, obj.w, obj.h), (W, H))
                obj_box = obj
            if keep is not None:
                if editor:
                    grey = any(grey_outpaint(w) for w in wf_paths)
                    src = imaging.white_outside(src, keep, GREY_OUTPAINT if grey else (255, 255, 255))
                else:
                    src = imaging.clear_outside(src, keep)
                # soft only towards the original, 0 along the original's edges where no canvas was added (MOSS / Krea 2 use
                # it for the model and the layer mask; 28.10.: a band of ~24 px there was painted anew, darker with Krea 2)
                mask = imaging.outpaint_mask(keep, (W, H), req.overlap)

        bbox = None
        if req.mode in ("inpaint", "outpaint"):
            bbox = imaging.mask_bbox(mask)
            if bbox is None:
                raise BridgeError("The selection is empty.")
            region = imaging.grow_box(bbox, (W, H), req.context)
        elif has_sel:
            region = imaging.mask_bbox(mask) or imaging.Box(0, 0, W, H)
        else:
            region = imaging.Box(0, 0, W, H)
        if found is not None:       # Scribble on photo: only the crop around the scribble is generated (decided 9.11.)
            region = scribble.region(found, (W, H))

        removal = self._kind(req, p, wf_paths)
        # the whole picture selected = a fresh picture from the text, not a fill: the red outline would end up as a frame
        whole = bool(mask is not None and req.mode == "inpaint" and not removal
                     and (np.asarray(mask.convert("L").crop(region.pil())) > 127).mean() > 0.97)
        blend = req.fill_empty if is_blend(req) else ""
        if blend and whole:
            raise BridgeError(BLEND_WHOLE)
        fill = bool(editor and req.mode == "inpaint" and has_sel and not removal and not whole
                    and (p.prompt.strip() or blend == "flat"))
        marked = bool(removal) or fill
        fill_box = bool(fill and req.fill_box and not req.refs)   # Flux 3: the selection's box is <obj_1> in the crop, no red mark; with a reference image the red outline (FR2)
        # Ideogram 4.6 (user 10.12.): it left the red outline in the picture, Snapback even put half-painted red back;
        # the selection goes out flat as with an empty field, the flat area is the mark; with a reference image too (G68)
        fill_flat = bool(fill and req.fill_flat and not blend and p.prompt.strip())
        if fill_box or fill_flat:
            marked = False
            layout = ((bbox.x - region.x, bbox.y - region.y, bbox.w, bbox.h), (region.w, region.h), box_fill_text(p.prompt))
        if req.mode in SCALE_MODES:   # the picture goes in at its own size, the workflow sets the size of the result
            gw, gh = region.w, region.h
            factor = float(req.scale) if req.mode == "upscale" else 1.0
            mp = region.w * region.h * factor * factor / 1e6
            if mp > MAX_SCALE_MP + 1e-9:
                raise BridgeError(f"The result would be {mp:.1f} megapixels ({region.w * factor:.0f}×{region.h * factor:.0f}); "
                                  f"the limit is {MAX_SCALE_MP:.0f}. Use a smaller factor or a smaller picture.")
            p.extra["megapixels"] = mp
            if req.mode == "upscale" and wf_paths[0]:
                req = self._auto_stages(req, wf_paths[0], mp)       # a stage that takes over above a size (Fibo: Tiles above 3 MP)
        elif req.full_size:
            mult = max(workflows.size_multiple(workflows.load_template(w)) for w in wf_paths if w) if wf_paths[0] else 16
            gw, gh = (max(mult, round(v / mult) * mult) for v in (region.w, region.h))     # the nearest multiple, no scaling
            mp = gw * gh / 1e6
            if mp > MAX_RESULT_MP:
                raise BridgeError(f"The picture is {mp:.0f} megapixels; the limit is {MAX_RESULT_MP:.0f}. Select a smaller area.")
        else:
            mult = max(workflows.size_multiple(workflows.load_template(w)) for w in wf_paths if w) if wf_paths[0] else 16
            if req.mode in ("txt2img", "edit") and req.gen_mp > 0:     # MiniMax: the chosen area in the canvas' aspect ratio (PLAN 2.0b; Edit scales the picture to it)
                gw, gh = imaging.area_size(region.w, region.h, req.gen_mp, multiple=max(32, mult))
            elif blend == "denoise":      # rated at about 1 MP, a small crop scaled up to it too (gen_size would stop earlier);
                # "Send selection in original size" on: the crop's own size, up to its limit, never above it (user 8.12.: test it)
                mp = max(1.0, min(req.native_mp, region.w * region.h / 1e6) / 1.048576) if req.native else 1.0   # area_size: MP of 1024²
                gw, gh = imaging.area_size(region.w, region.h, mp, multiple=mult)
            elif req.mode == "txt2img" and (sizes := workflows.size_list(workflows.load_template(wf_paths[0])) if wf_paths[0] else []):
                gw, gh = workflows.snap_size(region.w, region.h, sizes)     # SDXL (SX3): the trained size nearest the canvas shape
            elif req.mode == "txt2img":      # always the canvas size, at most native_mp, never scaled up (user 4.11.)
                gw, gh = imaging.canvas_size(region.w, region.h, req.native_mp, multiple=mult)
            else:
                base = imaging.native_base(region.w, region.h, req.base_res, req.native_mp) if req.native else req.base_res
                gw, gh = imaging.gen_size(region.w, region.h, base, multiple=mult)
        p.width, p.height = gw, gh
        return req, Job(src=src, mask=mask, canvas=(W, H), region=region, size=(gw, gh), wf_paths=wf_paths, editor=editor,
                        has_sel=has_sel, keep=keep, bbox=bbox, obj_box=obj_box, layout=layout, found=found, removal=removal,
                        fill=fill, fill_box=fill_box, marked=marked, blend=blend, fill_flat=fill_flat)

    def process_image(self, req: Request, p: workflows.GenParams, src: "Image.Image | None", *,
                      mask: "Image.Image | None" = None, tag: str | None = None, progress: Progress | None = None,
                      job: "Job | None" = None) -> "Processed":
        """The middle part of a run, ComfyUI only: upload the crop (and mask, reference images), build the graph of every
        workflow, queue it, wait, fetch the results. Nothing here talks to PhotoCraft, so a picture from a file can go
        through it too (the queue and batch of docs/plan/speichern-queue-batch.md).
        Without `job`: `src` is the whole picture (Refine, Upscale, Edit; Text to image takes only its size), `mask` the
        selection in its size (white = selected) for the modes that use one; `req` and `p` as begin() returns them.
        With `job` (from _run): its picture and plan are used, `src` and `mask` are ignored."""
        progress = progress or (lambda f, m, **kw: None)
        tag = tag or uuid.uuid4().hex[:8]
        if job is None:
            if req.mode == "outpaint" or req.scribble:
                raise BridgeError("Expand Image and Scribble on photo find their area in the PhotoCraft document: they run from PhotoCraft only.")
            if src is None:
                raise BridgeError("process_image needs a picture.")
            wf_paths = workflows.resolve(req.workflow) if req.workflow else [None]
            has_sel = mask is not None and req.mode not in ("edit", "txt2img", "refine", "upscale")
            if req.mode == "inpaint" and not has_sel:
                raise BridgeError(NO_SELECTION)
            editor = self._check_mode(req, p, wf_paths)
            box_sel = bool(req.bbox and req.mode == "edit" and mask is not None)
            mask = mask.convert("L") if (mask is not None and (has_sel or box_sel)) else None
            req, job = self._plan(req, p, src, mask, src.size, wf_paths, editor, has_sel, box_sel=box_sel)
        src, mask, region, wf_paths, editor, has_sel = job.src, job.mask, job.region, job.wf_paths, job.editor, job.has_sel
        (W, H), (gw, gh), keep, bbox, layout = job.canvas, job.size, job.keep, job.bbox, job.layout
        removal, fill, fill_box, marked = job.removal, job.fill, job.fill_box, job.marked
        blend = job.blend
        progress(0.1, BLEND_STATUS if blend else f"Sending to ComfyUI ({gw}×{gh})", phase="prepare")

        image_name = mask_name = None
        if req.mode == "txt2img" and wf_paths[0] and any(has_tag(workflows.read_graph(w), "image") for w in wf_paths):
            # an instruction editor (Qwen) as text-to-image: it needs a picture, an empty white canvas of the result's size,
            # not the document (it would copy things from it)
            image_name = self.comfy.upload_image(Image.new("RGB", (gw, gh), "white"), f"pcc-{tag}-image.png")
        start_name = None
        if starts_from_image(req) and src is not None:
            # image to image: the whole picture, at the size the model draws, is the start (user 26.11.)
            first = imaging.to_rgb(src.crop(region.pil())).resize((gw, gh), Image.LANCZOS)
            start_name = self.comfy.upload_image(first, f"pcc-{tag}-start.png")
        elif starts_from_image(req):
            raise BridgeError(NO_START_IMAGE)
        crop_full = crop_plain = None
        if req.mode != "txt2img":
            crop_full = src.crop(region.pil())
            crop = imaging.to_rgb(crop_full).resize((gw, gh), Image.LANCZOS)
            crop_plain = crop
            if blend == "flat" or job.fill_flat:
                crop = imaging.empty_area(src, mask).crop(region.pil()).resize((gw, gh), Image.LANCZOS)
            if marked:
                crop = imaging.mark_outline(crop, mask.crop(region.pil()).resize((gw, gh), Image.NEAREST), outline_width(gw, gh))
            image_name = self.comfy.upload_image(crop, f"pcc-{tag}-image.png")
        take = getattr(self, "_seq_take", None)
        if removal and req.remove_style and take is not None and take.get("named") is not None:
            named = take["named"]       # Remove ×n: variant 1 named the object, the others take it
        else:
            named = self._remove_named(req, crop, mask.crop(region.pil()), progress) if (removal and req.remove_style) else ""
            if take is not None and removal and req.remove_style:
                take["named"] = named
        ref_name = None
        if req.refs:
            mult = max(workflows.size_multiple(workflows.load_template(w)) for w in wf_paths if w)
            ref_mp = req.ref_mp if req.ref_native else None       # original size: each image on its own, up to ref_mp megapixels
            ref_name = [self.comfy.upload_image(refslots.prepare_image(im, mult, req.ref_side, max_mp=ref_mp), f"pcc-{tag}-ref{n + 1}.png")
                        for n, im in enumerate(req.refs)]
        # a workflow without a pc:mask node (the Flux 2/3 Klein edit ones) gets the instruction only, no mask
        wf_mask_node = (not wf_paths[0]) or any(has_tag(workflows.read_graph(w), "mask") for w in wf_paths if w)
        if req.mode in ("inpaint", "outpaint") and wf_mask_node:
            m = imaging.prepare_mask(mask.crop(region.pil()), req.mask_grow, req.mask_blur)
            m = m.resize((gw, gh), Image.BILINEAR)
            mask_name = self.comfy.upload_image(m.convert("RGB"), f"pcc-{tag}-mask.png")

        noise_name = None
        if blend == "denoise":        # the crop is the start picture, the selection with a soft ramp the noise mask
            nm = imaging.blend_noise_mask(mask.crop(region.pil()), (gw, gh))
            start_name, noise_name = image_name, self.comfy.upload_image(nm.convert("RGB"), f"pcc-{tag}-noise.png")
            image_name = None         # its Text to image graph has no picture input of its own

        hint = placement_hint(bbox, region) if (req.mode == "inpaint" and has_sel and bbox) else ""
        n_wf = len(wf_paths)
        results: list[tuple[str, list[Image.Image]]] = []
        for k, wf in enumerate(wf_paths):
            # several workflows (a group) run one after another with the same crop, mask and seed
            label = Path(wf).stem.split("-")[-1] if (wf and n_wf > 1) else ""
            suffix = f" [{label}]" if label else ""
            self.pipeline = "workflow" if wf else req.mode
            gp = p
            if layout and wf and "<obj_1>" not in p.prompt:
                gp = dataclasses.replace(p, prompt=bbox_prompt(p.prompt))
            if keep is not None and editor:
                gp = dataclasses.replace(p, prompt=outpaint_prompt(p.prompt, req.enhance, keep, (W, H), wf))
            if removal:   # fixed instruction, the text model is bypassed
                gp = dataclasses.replace(p, prompt=named or remove_prompt(mask.crop(region.pil()), 0, req.remove_target))
            elif blend == "flat":
                gp = dataclasses.replace(p, prompt=blend_prompt(mask.crop(region.pil()), (getattr(self, "_variant_no", None) or (1, 1))[0] - 1))
            elif blend:
                gp = dataclasses.replace(p, prompt=BLEND_PHOTO_PROMPT)
            elif fill:    # marked area + fixed wrapper around the typed text; goes through the text model only when the
                #           workflow has one and "Enhance" is on (live test: the same placement, ~25 s slower, fewer
                #           doubled objects in 1 of 5 pictures), otherwise it is sent as it is
                gp = dataclasses.replace(p, prompt=box_fill_prompt(p.prompt) if fill_box
                                         else fill_flat_prompt(p.prompt, bool(req.refs)) if job.fill_flat
                                         else fill_ref_prompt(p.prompt, mask.crop(region.pil()), wf) if req.refs
                                         else fill_prompt(p.prompt, mask.crop(region.pil()), wf))
            if hint and wf and req.enhance and not removal and not fill and prompt_phase_nodes(workflows.load_template(wf)):
                gp = dataclasses.replace(p, prompt=p.prompt.strip() + hint)  # text-model workflows only
            start, span = 0.15 + 0.75 * k / n_wf, 0.75 / n_wf
            tries = max(1, int(req.remove_tries)) if removal == "remove" else 1
            sel = mask.crop(region.pil()).resize((gw, gh), Image.NEAREST) if removal else None
            best = None   # (score, images, seed): the try that changed the selection most
            for attempt in range(tries):
                if attempt:   # the object is still there: same picture, new seed and the other wording
                    gp = dataclasses.replace(gp, seed=(gp.seed + 7919 * attempt) % (2**31),
                                             prompt=named or remove_prompt(mask.crop(region.pil()), attempt, req.remove_target))
                    p.seed = gp.seed
                graph, out_node = self._graph(req, gp, image_name, mask_name, wf, ref_name, start_name=start_name, noise_name=noise_name, force_plain=bool(blend) or marked and not (fill and req.enhance and prompt_phase_nodes(workflows.load_template(wf))), layout=layout)
                wkey = workflows.writer_key(graph, getattr(self.comfy, "upload_hashes", None)) if req.enhance else ""
                kept = self._written.get(wkey) if wkey else None
                if kept is None and wkey and (getattr(self, "_variant_no", None) or (1, 1))[0] > 1 and getattr(self, "_seq_written", ""):
                    # variant 2 and later of ×n (user 24.11.: "es soll nur 1x geschrieben werden"): the text variant 1's writer
                    # wrote, even when the key missed (the window test of 24.11. wrote three times)
                    kept = self._seq_written
                if kept is None and wkey and getattr(self, "_retry_written", ""):
                    kept = self._retry_written      # ↻ of a variant (user 28.11.): the text of its run, no new writing
                if kept is not None:          # written before for the same key: no writing again (user 20.11.)
                    graph = workflows.use_written(graph, kept)
                rkey = ""
                if not attempt and k == 0:      # every run keeps its key; only a Generate click is checked (G30)
                    rkey = self._same_run_check(graph, getattr(self, "_same_check_on", False))
                self._save_graph(graph)
                self._log_run(req, gp, wf, attempt)
                if not attempt:
                    self._free_if_needed(req, (gw, gh), wf, graph, progress, start)
                live = req.preview and self.on_preview is not None
                # "taesd": the model's TAESD file when it is installed, else ComfyUI's coarse latent2rgb colours;
                # "latent2rgb" for a model whose TAE file can break the run (MiniMax, models.Model.preview)
                def send(graph=graph, gp=gp, attempt=attempt, wkey=wkey, kept=kept, start=start, span=span, live=live):
                    ws = self.comfy.open_events()      # before the job is queued: no early message is lost
                    try:
                        # the number of pictures goes along: every queue window on the network shows it (18.11.)
                        info = getattr(self.comfy, "run_info", None)
                        with (info(images=int(gp.batch or 1), variant=getattr(self, "_variant_no", None)) if info
                              else contextlib.nullcontext()):
                            prompt_id = self.comfy.queue(graph, preview=req.preview_method or "taesd") if live else self.comfy.queue(graph)
                        self._last_models = graph_models(graph)
                        progress(start, BLEND_STATUS if blend else f"Queued in ComfyUI ({self.pipeline}{suffix})" if not attempt
                                 else f"Object still there, trying again ({attempt + 1}/{tries})", phase="prepare")
                        early: dict[str, str] = {}
                        vgl_ids = self._vgl_nodes(graph) if (wkey and kept is None) else set()

                        def on_output(node, out):
                            if node in vgl_ids and out.get("text"):
                                early["vgl"] = "\n".join(str(t) for t in out["text"])

                        try:
                            return self._wait(prompt_id, graph, wf, start, span, suffix, progress,
                                              on_preview=self.on_preview if live else None, ws=ws,
                                              on_output=on_output if vgl_ids else None)
                        except Cancelled:
                            # stopped after the writer was done (user 25.11.): its text is kept all the same, so the
                            # next variant and a new run with the same picture and request do not write again
                            if early.get("vgl"):
                                self._keep_written(wkey, early["vgl"])
                                if getattr(self, "_variant_no", None) and not getattr(self, "_seq_written", ""):
                                    self._seq_written = early["vgl"]
                            raise
                    finally:
                        self.comfy.close_events(ws)

                hist = self._retry_after_oom(send, progress, start)
                vgl = kept if kept is not None else self._vgl_text(graph, hist)
                if vgl:
                    self.last_vgl = vgl
                    if wkey and kept is None:
                        self._keep_written(wkey, vgl)
                t_out = time.monotonic()
                ims = self.comfy.output_images(hist, out_node)[: max(1, req.variants)]
                self._tlog("output_images", t_out)
                if rkey and ims:
                    self.last_run_key = rkey      # G30: the next run with this key is "the same as the last run"
                if tries == 1 or not ims:
                    break
                score = imaging.removal_score(crop_plain, ims[0], sel, outline_width(gw, gh))
                if best is None or score > best[0]:
                    best = (score, ims, gp.seed)
                if score >= imaging.REMOVAL_MIN:
                    break
            if best is not None and best[1] is not ims:   # the last try was not the best one: keep the best
                ims, p.seed = best[1], best[2]
            results.append((label, ims))

        if req.mode in SCALE_MODES + ("edit",) and req.detail < 0.999:
            # tame an over-sharp result: mix it with the plainly (Lanczos) scaled original (Edit: Fibo Refine runs as one;
            # the window sends a mix only for Upscale and Refine)
            plain = imaging.to_rgb(crop_full)
            results = [(lb, [Image.blend(plain.resize(im.size, Image.LANCZOS), im.convert("RGB"), max(0.0, req.detail)) for im in ims])
                       for lb, ims in results]
        self._autosave(req, p, results, progress)
        return Processed(results=results, crop_plain=crop_plain, job=job, req=req)

    def _autosave(self, req: Request, p, results, progress=None) -> None:
        """Every result of a run with ``req.autosave`` as a file in the save folder, the run's settings inside (user 4.12.,
        docs/plan/ausgabe-speichern.md). A file that cannot be written never stops the run: the error goes to the status."""
        meta = req.autosave
        if not meta:
            return
        from . import imagemeta, savefile
        self.autosaved = getattr(self, "autosaved", [])
        for _label, ims in results:
            for im in ims:
                data = dict(meta, settings=dict(meta.get("settings") or {}, seed=p.seed))
                try:
                    path = savefile.save_image(im, name=str(meta.get("doc") or ""), seed=p.seed, meta={k: v for k, v in data.items() if k != "doc"},
                                               function=savefile.function_label(meta.get("function")),
                                               model=str(meta.get("model_label") or ""), suffix=savefile.AUTO_SUFFIX)
                    self.autosaved.append(str(path))
                except OSError as e:
                    if progress:
                        progress(1.0, f"The image could not be saved: {e}", phase="place")

    def _same_run_check(self, graph: dict, check: bool = True) -> str:
        """G30 (user 4.12.): a run whose graph and pictures are those of the last finished run would give the same picture:
        the first time it stops with SAME_RUN, a second Generate right after runs it anyway. Returns the run's key
        (`check` False: only the key)."""
        key = workflows.run_key(graph, getattr(self.comfy, "upload_hashes", None))
        if not check:
            return key
        if key != getattr(self, "last_run_key", ""):
            self._same_once = ""
            return key
        if getattr(self, "_same_once", "") == key:        # the second click: run it
            self._same_once = ""
            return key
        self._same_once = key
        raise SameRun(SAME_RUN)

    def _retry_after_oom(self, send, progress: Progress, start: float) -> dict:
        """send() once more after ComfyUI ran out of GPU memory (user 25.11., "alles"): first ComfyUI's /free and a short
        pause, then the same graph again. A second OOM, a failed /free or Stop end the run as before."""
        try:
            return send()
        except ComfyError as e:
            log = getattr(self.comfy, "_log", None) or (lambda *a, **k: None)
            log("run_error", oom=is_oom(e), cancel=self._cancel.is_set(), error=str(e)[:120].replace("\n", " "))
            if not is_oom(e) or self._cancel.is_set():
                raise
            progress(start, OOM_RETRY, phase="prepare")
            try:
                self.comfy.free_memory()
            except Exception as f:      # noqa: BLE001 (no /free: the error of the run is the one to show)
                log("oom_free_failed", error=repr(f)[:160])
                raise e from None
            log("oom_retry")
            self._last_models = frozenset()
            self.oom_retries = getattr(self, "oom_retries", 0) + 1
            end = time.monotonic() + FREE_PAUSE_S
            while time.monotonic() < end and not self._cancel.is_set():
                time.sleep(0.1)
            if self._cancel.is_set():
                raise Cancelled() from None
            return send()

    def _free_if_needed(self, req: Request, size: tuple[int, int], wf, graph: dict, progress: Progress, start: float) -> bool:
        """Choice C of 2a (user 13.11.): before a Fibo run, ComfyUI's /free when other models may still be loaded AND the job
        is large (FREE_BEFORE). A failure only costs the freeing: the run goes on as before."""
        if not frees_memory(wf) or not big_job(req, size):
            return False
        last = self._last_models
        if last is not None and not (last - graph_models(graph)):
            return False          # the run before loaded nothing this graph does not need
        progress(start, "Freeing GPU memory for Fibo", phase="prepare")
        try:
            self.comfy.free_memory()
        except Exception as e:     # noqa: BLE001 (an old ComfyUI without /free, a hiccup): the run itself still tries
            print(f"[pccomfy] /free failed: {e}", flush=True)
            return False
        self._last_models = frozenset()
        self.freed += 1
        end = time.monotonic() + FREE_PAUSE_S
        while time.monotonic() < end and not self._cancel.is_set():
            time.sleep(0.1)
        if self._cancel.is_set():
            raise Cancelled()
        return True

    def _place(self, req: Request, p: workflows.GenParams, out: "Processed", orig: int, orig_name: str, tag: str,
               progress: Progress, seq: tuple | None = None) -> dict:
        """The last part of a run: the results of process_image into PhotoCraft (layers with their masks and a group, or
        new documents for Upscale and MiniMax at full size)."""
        job, results, crop_plain = out.job, out.results, out.crop_plain
        src, mask, region, wf_paths, editor, has_sel = job.src, job.mask, job.region, job.wf_paths, job.editor, job.has_sel
        (W, H), (gw, gh), keep, bbox, obj_box, found, fill_box = job.canvas, job.size, job.keep, job.bbox, job.obj_box, job.found, job.fill_box
        progress(0.92, "Placing the result in PhotoCraft", phase="place")
        if req.mode == "upscale":
            return self._open_upscaled(results, orig, orig_name, region, p, tag, progress, req, seq)
        if opens_new_document(req):   # MiniMax without "Downsize to canvas", the Hires fix: full size
            return self._open_upscaled(results, orig, orig_name, region, p, tag, progress, req, seq,
                                       word="generated" if req.mode == "txt2img" else "edited")
        orig = self._find_doc(orig, orig_name)
        base = (p.prompt.strip() or ("object" if req.remove else req.mode))[:40]
        mode_name = "remove" if req.remove else req.mode
        t0 = time.monotonic()
        self._measure_drift(req, p, out)
        t0 = self._tlog("place_drift_start", t0)
        layer_mask = None
        hard_sel = False        # "hard (from selection)": the run's mask stays exactly as it is (no object mask)
        lm_mode = effective_layer_mask(req.layer_mask, req.mode, editor, has_sel or obj_box is not None)
        if job.blend and req.layer_mask == "auto":
            lm_mode = "soft"
        if lm_mode == "soft" and (job.blend == "flat" or job.fill_flat or req.remove or (job.blend and req.blend_outside)):
            # Remove (kanten-1B, user 8.12., test rounds 2 and 3 way C8): opaque over the selection, the soft edge outside it.
            # The variants of one ×n share the mask: made once (user 8.12.: 2.3 s each on a 2560 x 3840 crop)
            key = (id(mask), region.pil(), bbox.pil() if bbox else None, req.feather_pct)
            cached = getattr(self, "_flat_mask", None)
            if cached is not None and cached[0] == key and cached[1] is mask:
                layer_mask = cached[2]
            else:
                layer_mask = flat_layer_mask(req, mask, region, bbox)
                self._flat_mask = (key, mask, layer_mask)
        elif lm_mode == "soft" and job.blend:    # Flux 3 with an empty field: 10 % soft, mostly inside the selection (user 7.12.)
            layer_mask = imaging.blend_mask(mask, region)
        elif lm_mode == "soft" and obj_box is not None:
            # BBOX: Flux 3 changes the rest of the picture a little; the result only counts inside the box plus a margin
            layer_mask = imaging.box_margin_mask(obj_box, (W, H), BBOX_MARGIN, req.feather_pct, outside=True)   # soft edge outside (16.11.)
        elif lm_mode == "soft" and fill_box and req.fill_mask == "qwen":     # probe 8.12.: Qwen's Fill mask for Flux 3
            W0, H0 = mask.size
            inner = (region.x > 0, region.y > 0, region.x + region.w < W0, region.y + region.h < H0)
            sel0 = bbox or region
            layer_mask = fillmask.crop_fade(mask.crop(region.pil()), imaging.feather_radius(sel0.w, sel0.h, req.feather_pct), inner)
        elif lm_mode == "soft" and fill_box:     # Flux 3 Fill: like Insert reference, the box plus a margin (in the crop)
            layer_mask = imaging.box_margin_mask(bbox, (W, H), BBOX_MARGIN, req.feather_pct).crop(region.pil())
        elif lm_mode == "soft":
            layer_mask = soft_layer_mask(req, wf_paths, mask, region, bbox)
        elif lm_mode == "selection" and mask is not None:
            # the hard edge always comes from the run's own mask, never from the selection PhotoCraft has at the end: ↻ of a
            # variant (user 28.11.: it may be another one by now), and every run (user 8.12.: the selection was changed while
            # the run was on and the result got no layer mask; "auch in dem fall soll die ebenenmaske erzeugt werden!")
            lm_mode, layer_mask = "soft", mask.crop(region.pil()).point(lambda v: 255 if v >= 128 else 0)
            hard_sel = True
        place = region      # where the layers go: the crop, or the whole canvas for Scribble on photo
        if found is not None:   # the layer is the whole canvas with the crop in it; the mask fades out to the crop's sides
            place, lm_mode = imaging.Box(0, 0, W, H), "soft"
            layer_mask = scribble.fade_mask((W, H), found.box, region)
        mode = lm_mode
        n_results = sum(len(ims) for _label, ims in results)
        # (the window runs ×n one after the other: each _place then has one result of seq[1])
        pick = bool(req.choose) and (n_results > 1 or bool(seq and seq[1] > 1)) and found is None     # the picker window places them later, one at a time
        if pick and mode == "selection" and mask is not None:
            # the document's selection may be another one when a variant is shown: the hard edge comes from the run's mask
            mode, layer_mask = "soft", mask.crop(region.pil()).point(lambda v: 255 if v >= 128 else 0)
        picks: list[dict] = []
        t0 = self._tlog("place_layer_mask", t0, mode=lm_mode)
        # every layer mask goes in at full density (user 8.12.: the Mask density slider is gone, "maskendichte entfernen")
        outside_small = None   # BBOX: the part of the picture beyond the layer mask, in the size the model drew it (colour reference)
        if obj_box is not None and results and results[0][1]:
            far = imaging.box_margin_mask(obj_box, (W, H), BBOX_MARGIN + 0.1, 0.0)
            outside_small = far.resize(results[0][1][0].size, Image.NEAREST).point(lambda v: 255 if v < 128 else 0)
        elif fill_box and results and results[0][1]:      # Flux 3 Fill redraws the crop with slightly other colours too
            far = imaging.box_margin_mask(bbox, (W, H), BBOX_MARGIN + 0.1, 0.0).crop(region.pil())
            outside_small = far.resize(results[0][1][0].size, Image.NEAREST).point(lambda v: 255 if v < 128 else 0)
        seam_mask = None   # seam correction: the new area in the size the model drew it (white = new)
        if (req.seam or req.seam_fixed) and req.mode in ("inpaint", "outpaint") and mask is not None and results and results[0][1]:
            seam_mask = mask.crop(region.pil()).resize(results[0][1][0].size, Image.BILINEAR)
        seam = None        # the tone jump at the seam of #1 in levels, before and after: (before, after)
        items = [(label, i, im, len(ims)) for label, ims in results for i, im in enumerate(ims)]
        zoomed = []     # Insert reference: the variants (1-based) where the picture beyond the box moved (T1 N5, user 5.12.)
        if obj_box is not None and outside_small is not None:
            for g, (_label, _i, raw, _c) in enumerate(items):
                if imaging.outside_changed(raw.convert("RGB"), crop_plain, outside_small) > imaging.ZOOM_LIMIT:
                    zoomed.append(seq[0] + 1 if seq else g + 1)
        if seq:        # one variant of several: its number and the total in the names
            items = [(label, seq[0], im, seq[1]) for label, _i, im, _c in items]
        layers = []
        # the new layers go on top of the stack, whichever layer was active (else they can sit under it); also with the hard
        # mask, else after a run with variants (#1 active, inside its group) the next result went into that group.
        # With a group on top PhotoCraft copies INTO it (live finding): the first result is moved out, above it.
        above = None
        try:
            if pick:
                raise KeyError      # the picker window places them later: no PhotoCraft call for each variant (user 8.12.)
            top = self.pc.document()["layers"][0]
            self._try("layer.select", {"layer": top["id"]})
            above = top["id"] if top.get("kind") == "Group" else None
        except (KeyError, IndexError, TypeError, PhotoCraftError):
            pass
        # last item first: #1 ends up on top, visible and active, the others hidden below it
        with self._keep_selection(tag, on=(mode == "soft" and layer_mask is not None and not pick)) as kept:
            for n, g in enumerate(reversed(range(len(items)))):
                label, i, raw, count = items[g]
                # Edit keeps real transparency (issue pxc #10); the ways that blend with the photo below need RGB
                clear_ok = req.mode == "edit" and found is None and outside_small is None
                rgb = imaging.edit_result(raw) if clear_ok else raw.convert("RGB")
                if outside_small is not None:     # BBOX: Flux 3 redraws the whole picture with slightly different colours
                    rgb = imaging.match_outside(rgb, crop_plain, outside_small)
                # A/B: the raw result first (it ends up hidden below), then the corrected one on top of it;
                # always on: only the corrected one, named as a plain result
                pairs = [("", rgb)]
                if seam_mask is not None:
                    fixed = imaging.seam_correct(rgb, crop_plain, seam_mask)
                    pairs = [("", fixed)] if req.seam_fixed else [("raw", rgb), ("seam fix", fixed)]
                    if g == 0:
                        seam = (imaging.seam_jump(rgb, crop_plain, seam_mask), imaging.seam_jump(fixed, crop_plain, seam_mask))
                label = " ".join(x for x in (label, req.label) if x)
                for k, (ab, out) in enumerate(pairs):
                    im = out.resize((region.w, region.h), Image.LANCZOS)
                    # Qwen moves the picture a few px: back onto the photo (user 7.12.); Remove too (kanten-1B, 8.12.)
                    if (job.blend == "flat" or job.fill_flat or (req.remove and req.remove_fix) or (req.mode == "inpaint" and req.fill_fix)) and mask is not None:
                        ref, new = imaging.to_rgb(src).crop(region.pil()), mask.crop(region.pil())
                        drift = imaging.outside_drift(out, ref, new)
                        if drift is not None:
                            im = imaging.undo_drift(im, drift, out.size)
                        # and it draws everything a little too dark (user 7.12.: "das inpaint ist dunkler als rundherum")
                        tone = imaging.tone_offset(out, ref, new)
                        if tone is not None and not (req.seam or req.seam_fixed):
                            im = imaging.add_tone(im, tone)
                    lm = layer_mask
                    if found is not None:      # colour matched to the photo around the scribble, pasted into the canvas
                        im, _m = scribble.put_back(imaging.to_rgb(src), im, found, region)
                        # Reference at scribble (window test 15.11.) and MiniMax (user 21.11.: it draws larger than the
                        # scribble, the fade from the box left soft edges): the mask follows the object
                        if req.refs or req.scribble_object:
                            lm = scribble.object_mask(imaging.to_rgb(src), im, found, region)
                    elif req.fill_object and lm is not None and bbox is not None and mode == "soft" and not hard_sel:
                        # Qwen Fill (user 21.11.): it often draws the object larger than the selection; the mask follows it
                        lm = scribble.change_mask(imaging.to_rgb(src).crop(region.pil()), im, bbox, region, (W, H), lm)
                    lab = " ".join(x for x in (label, ab) if x)
                    if req.preset:
                        name = f"{req.preset} #{req.run_no}" + (f".{i + 1}" if count > 1 else "") + (f" [{lab}]" if lab else "")
                    else:
                        name = (f"AI {mode_name}" + (f" [{lab}]" if lab else "") + f": {base} [{p.seed}]"
                                + (f" #{i + 1}" if count > 1 else ""))
                    top_one = k == len(pairs) - 1     # the corrected one (or the only one) of this result
                    t0 = self._tlog("place_result", t0, n=g)
                    if pick:       # kept for the picker window, no layer yet (user 5.12.: "davor keine ebenen einfügen")
                        if top_one:
                            picks.append({"i": i if seq else g, "name": name, "im": im, "lm": lm})
                        continue
                    first = n == 0 and k == 0
                    layers.insert(0, self._import(orig, im, place, mode, name, tag, g * 2 + k, first=first,
                                                  hidden=(g > 0 or not top_one), layer_mask=lm,
                                                  above=above if first else None))
        if pick:
            picks.sort(key=lambda d: d["i"])
            if seq and getattr(self, "_choice", None):
                picks = self._choice["items"] + picks
            self._choice = {"doc": orig_name, "orig": orig, "place": place, "mode": mode, "items": picks,
                         "shown": None, "size": (W, H), "title": group_title(req, f"AI {mode_name} variants")}
            progress(1.0, f"Done (seed {p.seed})" + ("" if seq else ": pick a variant"), phase="place")
            return {"seed": p.seed, "vgl": self.last_vgl, "layers": [], "region": region.__dict__, "size": [gw, gh],
                    "pipeline": self.pipeline, "group": None, "seam": None, "scribble": "", "scribble_layer": None,
                    "choose": len(picks), "zoomed": zoomed}
        group = self._group(layers, group_title(req, f"AI {mode_name} variants")) if len(layers) > 1 else None
        if req.mode == "outpaint":
            self._last_expand = {"doc": orig_name, "size": (W, H), "keep": keep, "layers": list(layers)}
            if self.pc.document().get("hasSelection"):    # (PhotoCraft prints "no selection" in its status bar otherwise)
                self._try("select.deselect")   # the new-area selection is not needed any more; a rerun finds the area again
        elif has_sel and not kept and mode == "selection":
            self._try("select.reselect")  # the layer mask used the selection up: it comes back, ready for another generation
        if seam is not None:
            self._log_seam(req, p.seed, seam)
        if found is not None and found.how == "layer" and self._scribble_layer is not None:
            # the scribble layer is hidden after the run (user 9.11.); only when it still shows: hideLayers may toggle, and
            # the second of two queued Scribble jobs on the same scribble finds it hidden already (generate-queue step 4)
            if self._layer_states(self.pc.document().get("layers")).get(self._scribble_layer) is not False:
                self._try("layer.hideLayers", {"layer": self._scribble_layer})
        progress(1.0, f"Done (seed {p.seed})", phase="place")
        return {"seed": p.seed, "vgl": self.last_vgl, "layers": layers, "region": region.__dict__, "size": [gw, gh], "pipeline": self.pipeline,
                "group": group, "seam": None if req.seam_fixed else seam, "scribble": found.how if found is not None else "",   # always on: the number only in runs.jsonl
                # the scribble layer hidden above: the window's Undo of this result shows it again (user 23.11.)
                "scribble_layer": self._scribble_layer if found is not None and found.how == "layer" else None,
                "zoomed": zoomed}

    # ---------- ComfyUI ----------

    @staticmethod
    def _vgl_text(graph: dict, hist: dict) -> str:
        """Text produced by nodes titled pc:vgl (a PreviewAny after the prompt writer), for display in the GUI."""
        for nid in Bridge._vgl_nodes(graph):
            text = (hist.get("outputs", {}).get(nid) or {}).get("text")
            if text:
                return "\n".join(str(t) for t in text)
        return ""

    @staticmethod
    def _vgl_nodes(graph: dict) -> list[str]:
        """The ids of the nodes titled pc:vgl (the preview of what the prompt writer wrote), in graph order."""
        import re
        return [str(nid) for nid, n in graph.items() if isinstance(n, dict)
                and "vgl" in re.findall(r"pc:\s*([a-z]+)", n.get("_meta", {}).get("title", "").lower())]

    def _keep_written(self, wkey: str, text: str) -> None:
        """Remember what the prompt writer wrote for `wkey` (writer_key; user 20.11.), at most 64 keys."""
        if not wkey or not text:
            return
        if wkey not in self._written and len(self._written) >= 64:
            self._written.pop(next(iter(self._written)))
        self._written[wkey] = text

    def _real_lora_names(self, tpl: dict) -> dict:
        """The LoRA files of the workflow under the names this ComfyUI lists (Windows: "Moss\\x.safetensors"); a file the
        server does not have stops the run with its name instead of ComfyUI's "value not in list"."""
        try:
            available = self.comfy.loras()
        except Exception:
            return tpl
        if not available:
            return tpl
        links = config.model_map()       # a LoRA the user linked in the settings window (another file name) counts as there

        def find(name, avail):
            f = manifest.FILES.get(name)
            return inventory.resolve(name, list(avail), links, f.aliases if f else ())
        tpl, missing = workflows.fix_lora_names(tpl, available, find)
        if missing:
            raise BridgeError("ComfyUI does not list this LoRA file: " + ", ".join(missing)
                              + ". Put it in the LoRA folder and restart ComfyUI (it only re-reads the folder at start), or switch the LoRA off.")
        return tpl

    def _graph(self, req: Request, p, image_name, mask_name, wf: str | None = None, ref_name: "str | list[str] | None" = None,
               force_plain: bool = False, layout: tuple | None = None, start_name: str | None = None,
               noise_name: str | None = None):
        if wf:
            tpl = workflows.load_template(wf)
            suffix = ""
            if req.scribble and ref_name:
                # Reference at scribble: the sentence with the reference's tag goes past the prompt writer (user 15.11.)
                request, suffix = ref_scribble_split(p.prompt)
                writer = req.enhance and not force_plain and bool(workflows.prompt_writers(tpl))
                p = dataclasses.replace(p, prompt=request if (writer and suffix) else " ".join(x for x in (request, suffix) if x))
                if not writer:
                    suffix = ""
            if not req.enhance or force_plain:
                # first: without the text model, a picture it alone needed (Text to image) is not required either
                tpl = workflows.bypass_prompt_writer(tpl, workflows.tagged_for_writer_off(tpl, p.prompt))
            variant = variants.get(req.variant)
            if variant is not None and variant.base not in variants.unet_names(tpl):
                variant = None           # a variant of another model's file (the window switched models): not this workflow
            if variant is not None and variant.negative:      # Z-Image Base: a real negative instead of the empty one
                tpl = json.loads(json.dumps(tpl))
                workflows.real_negative(tpl)
            # no speed LoRA in the workflow (Fibo): the Turbo tick means nothing, the variant runs with its own values, as
            # the window shows them (gui_modes: speed = turbo or no LoRA switch); 20.11., Fibo Dev ran with 4 steps, CFG 1
            speed = bool(req.turbo) or not workflows.lora_switches(tpl)
            if not req.turbo or (variant is not None and variant.lora_off):
                tpl = workflows.bypass_lora(tpl)
            elif req.lora_strength is not None:
                tpl = workflows.set_lora_strength(tpl, req.lora_strength)
            if req.stage_strengths:
                tpl = workflows.set_stage_strengths(tpl, req.stage_strengths)
            off = [str(x) for x in req.stages_off]
            if not req.stage_on:
                first = next((nid for nid, _ in workflows.stage_switches(tpl)), None)
                if first is not None:
                    off.append(first)
            if off:
                tpl = workflows.bypass_stage(tpl, off)
            if variant is not None:      # the variant's own values first (they stand in the window's fields too)
                tpl = workflows.set_sampler(tpl, **variants.sampler_values(variant, speed))
            if req.sampler_override:
                tpl = workflows.set_sampler(tpl, **{k: v for k, v in req.sampler_override.items() if k in ("steps", "cfg", "denoise", "sampler", "scheduler")})
            if req.custom and custom_model.is_custom(tpl):     # Custom model (CM4): the loaders fitted to the file
                c = req.custom
                info = custom_model.Info(str(c.get("family", "")), bool(c.get("encoders")), bool(c.get("vae")))
                tpl = custom_model.fill_loaders(tpl, str(c.get("folder", "checkpoints")), str(c.get("name", "")), info,
                                                c.get("parts") or {})
                if c.get("guidance"):
                    tpl = custom_model.set_guidance(tpl, float(c["guidance"]))
            if workflows.is_sdxl(tpl):      # SDXL (SX1): clip skip, prediction, the LoRAs as a LoraLoader chain (model + CLIP)
                tpl = workflows.fill_sdxl(tpl, req.clip_skip, req.prediction, req.loras, rescale=req.rescale)
            elif req.loras:
                tpl = workflows.add_loras(tpl, req.loras)
            names = getattr(self, "_real_lora_names", None)
            if names:
                tpl = names(tpl)
            graph, out = workflows.apply_template(tpl, p, image_name, mask_name, ref_name, ref_first=False)
            # Qwen's Sketch writer (16.11. evening): nothing written = the typed request; thinking only in Sketch to image
            workflows.add_empty_fallback(graph)
            if not req.scribble:
                workflows.set_sketch_inputs(graph)
            if suffix:
                workflows.append_to_writer(graph, suffix)
                first = ref_name[0] if isinstance(ref_name, list) else ref_name
                ref_ids = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == "LoadImage"
                           and n.get("inputs", {}).get("image") == first]
                if ref_ids:      # the writer gets a description of the reference (user 15.11., "A: Referenz beschreiben")
                    workflows.describe_reference(graph, ref_ids[0], ref_scribble_object(request) or "object")
            if layout:
                workflows.add_layout(graph, *layout)
            if req.box_layout and req.box_layout.get("boxes") and req.layout_builder:
                if not workflows.add_box_layout(graph, req.box_layout, req.layout_builder, compact=req.layout_compact):
                    raise BridgeError(NO_LAYOUT_GRAPH)
            sigmas = variants.sigmas_for(variant, req.mode)
            if sigmas and "steps" not in req.sampler_override:
                nid = workflows.main_sampler(graph)        # a fixed sigma schedule (Qwen Turbo), only at full denoise
                if nid is not None:
                    variants.use_manual_sigmas(graph, nid, sigmas)
            if start_name and noise_name:      # Fill with an empty field (Flux 3): from the photo, only the selection
                if not workflows.inpaint_from_image(graph, start_name, noise_name, BLEND_DENOISE):
                    raise BridgeError(NO_START_GRAPH)
            elif start_name:     # image to image (user 26.11.): after the sigma schedule, which it then cuts to the denoise
                if not workflows.start_from_image(graph, start_name, req.start_denoise, batch=int(gp_batch(p)),
                                                  shift=workflows.I2I_SHIFT.get(Path(wf).name)):
                    raise BridgeError(NO_START_GRAPH)
            if hires_on(req) and workflows.is_sdxl(tpl):     # SD 1.5 / SDXL: a second pass, larger (user 9.12.)
                workflows.add_hires(graph, req.hires, req.hires_denoise, req.hires_method)
            workflows.set_writer_seed(graph, p.writer_seed if p.writer_seed is not None and p.writer_seed >= 0 else 0)
            return graph, out
        if not p.checkpoint:
            raise BridgeError("Pick a model (checkpoint) or a custom workflow.")
        if req.mode == "txt2img":
            return workflows.txt2img(p), "out"
        if req.mode == "img2img":
            return workflows.img2img(p, image_name), "out"
        self.pipeline = "inpaint"
        return workflows.inpaint(p, image_name, mask_name), "out"

    # ---------- PhotoCraft ----------

    def _log_run(self, req: Request, gp, wf, attempt: int = 0):
        """One line per graph sent to ComfyUI (exchange folder, runs.jsonl, the last 100): when, which function and workflow, the
        seed, the size and the prompt really sent - to see afterwards what a run that "did not work" was given."""
        try:
            f = self.exchange / "runs.jsonl"
            old = f.read_text(encoding="utf-8").splitlines()[-99:] if f.exists() else []
            rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "version": __version__, "mode": ("remove" if req.remove else req.mode), "attempt": attempt,
                   "workflow": Path(wf).name if wf else "builtin", "seed": gp.seed, "writer_seed": gp.writer_seed, "size": [gp.width, gp.height],
                   "turbo": req.turbo, "enhance": req.enhance, "layer_mask": req.layer_mask, "base_res": req.base_res,
                   "native": req.native, "native_mp": req.native_mp, "start_denoise": req.start_denoise, "gen_mp": req.gen_mp, "new_document": req.new_document, "hires": [req.hires, req.hires_denoise, req.hires_method] if hires_on(req) else None,
                   "ref_native": req.ref_native, "ref_mp": req.ref_mp, "ref_side": req.ref_side,
                   "context": req.context, "sampler": req.sampler_override, "variant": req.variant, "prompt": (gp.prompt or "")[:600]}
            if wf and (req.custom or workflows.is_sdxl(workflows.load_template(wf))):     # which file and its settings
                rec.update(checkpoint=gp.checkpoint, clip_skip=req.clip_skip, prediction=req.prediction, rescale=req.rescale)
                if req.custom:
                    rec.update(family=req.custom.get("family", ""), guidance=req.custom.get("guidance", 0.0))
            f.write_text("\n".join(old + [json.dumps(rec, ensure_ascii=False)]) + "\n", encoding="utf-8")
        except (OSError, TypeError, ValueError):
            pass

    def _log_seam(self, req: Request, seed: int, seam: tuple[float, float]):
        """The seam correction's measurement as a line of its own in runs.jsonl: the tone jump of #1 before and after."""
        try:
            f = self.exchange / "runs.jsonl"
            old = f.read_text(encoding="utf-8").splitlines()[-99:] if f.exists() else []
            rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": ("remove" if req.remove else req.mode), "seed": seed,
                   "seam": "on" if req.seam_fixed else "ab", "seam_before": round(seam[0], 1), "seam_after": round(seam[1], 1)}
            f.write_text("\n".join(old + [json.dumps(rec, ensure_ascii=False)]) + "\n", encoding="utf-8")
        except (OSError, TypeError, ValueError):
            pass

    def _measure_drift(self, req: Request, p: workflows.GenParams, out: "Processed") -> "threading.Thread | None":
        """Does the model move the picture around the part it was to change (user 7.12.: "ja, mitmessen", before 1.3.0)? One
        line per picture in drift.jsonl (exchange folder, the last 500), measured in the background; the result is not
        touched. Only in the working copy: the release has no docs/plan, the tests have a PCCOMFY_HOME of their own."""
        job, ref = out.job, out.crop_plain
        if ref is None or not drift_wanted():
            return None
        fn = ("insert" if job.obj_box is not None else "scribble" if job.found is not None else "remove" if req.remove
              else req.mode if req.mode in ("inpaint", "remove", "outpaint") else "")
        box = job.obj_box or (job.found.box if job.found is not None else None)
        if not fn or (box is None and job.mask is None):
            return None
        region, mask, canvas = job.region, job.mask, job.canvas
        seed, pictures = p.seed, [im for _label, ims in out.results for im in ims]
        for im in pictures:      # ComfyUI's pictures are read lazily: two threads reading one at once broke the run (7.12.)
            im.load()
        name = Path(job.wf_paths[0]).name if job.wf_paths and job.wf_paths[0] else "builtin"

        def work():
            try:
                new = mask
                if box is not None:
                    new = Image.new("L", canvas, 0)
                    new.paste(255, box.pil())
                new = new.crop(region.pil())
                lines = []
                for im in pictures:
                    fit = imaging.drift_fit(im.convert("RGB"), ref, new)
                    rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "fn": fn, "workflow": name, "empty": job.blend, "seed": seed,
                           "size": list(im.size), "crop": [region.w, region.h], "state": fit["state"], "tiles": fit["tiles"]}
                    if "px" in fit:
                        rec.update(px=round(fit["px"], 2), left=round(fit["left"], 2),
                                   move=[round(float(v), 5) for v in (*fit["cx"], *fit["cy"])])
                    lines.append(json.dumps(rec))
                with _DRIFT_LOCK:
                    f = self.exchange / "drift.jsonl"
                    old = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
                    f.write_text("\n".join((old + lines)[-500:]) + "\n", encoding="utf-8")
            except Exception as e:     # noqa: BLE001 (only a measurement: never in the way of a run)
                print(f"[pccomfy] drift not measured: {e}", flush=True)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t

    def _save_graph(self, graph: dict):
        """The last workflow sent to ComfyUI (exchange folder, last-graph.json): what it really got - prompt, LoRAs, steps."""
        try:
            (self.exchange / "last-graph.json").write_text(json.dumps(graph, indent=1, ensure_ascii=False), encoding="utf-8")
        except (OSError, TypeError, ValueError):
            pass

    def _path(self, tag: str, suffix: str) -> tuple[str, Path]:
        name = f"pcc-{tag}-{suffix}.png"
        full = self.exchange / name
        self._tmp.append(full)
        return name, full

    def _wait_file(self, full: Path, timeout: float = 30) -> Image.Image:
        # app.save waits for the write, but wait for the file too, just in case
        end = time.monotonic() + timeout
        while not full.exists() and time.monotonic() < end:
            time.sleep(0.1)
        if not full.exists():
            raise BridgeError(f"PhotoCraft did not save the picture within {timeout:.0f} s. Start again.")
        for attempt in range(2):        # a file still being written fails to load once: try again shortly after (issue pxc #7)
            try:
                im = Image.open(full)
                im.load()
                return im
            except (OSError, SyntaxError) as e:      # PIL raises OSError (truncated) or SyntaxError (broken header)
                if attempt:
                    raise BridgeError(f"PhotoCraft saved a picture that cannot be read ({e}). Start again.") from e
                time.sleep(0.5)
        raise AssertionError("unreachable")

    def canvas_image(self) -> Image.Image:
        """Copy canvas to clipboard: what is visible in the active document as one picture (the export a run makes)."""
        pc = self.pc.connect()
        orig = pc.session().get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        img, _ = self._export(orig, uuid.uuid4().hex[:8], need_mask=False)
        return img

    def _find_scribble(self, orig: int, tag: str, src: Image.Image) -> "scribble.Found | None":
        """Scribble on photo (docs/archiv/sketch-plan.md, 9d): the top layer when it holds only scribble strokes, else bright green,
        then red in the visible picture. The top layer's content is what changes when it is left out: the visible picture
        against the one without it (no layer export with transparency needed); a hidden top layer or a group does not count."""
        self._scribble_layer = None
        layers = [l for l in self.pc.document().get("layers", []) if isinstance(l, dict)]
        top_layer = None
        if len(layers) > 1 and layer_visible(layers[0]) is not False and layers[0].get("kind") != "Group":
            below = self._export(orig, tag + "b", need_mask=False, skip_top=True)[0]
            a, b = np.asarray(imaging.to_rgb(src)).astype(int), np.asarray(imaging.to_rgb(below)).astype(int)
            if a.shape == b.shape:
                diff = (np.abs(a - b).sum(-1) > 24).astype(np.uint8) * 255
                top_layer = imaging.to_rgb(src).convert("RGBA")
                top_layer.putalpha(Image.fromarray(diff))
        hit = scribble.find(imaging.to_rgb(src), top_layer)
        if hit is not None and hit.how == "layer":
            self._scribble_layer = layers[0].get("id")
        return hit

    def _quick_mask_off(self, doc: dict | None = None) -> bool:
        """PhotoCraft's Quick Mask left on (by the user, or a feather preview whose window was closed): the run's export
        then wrote the black and white selection mask into the user's document as a layer, and Fill and Remove got a
        wrong mask (user 24.11.). Switched off before every export, which also turns a painted Quick Mask into the
        selection the run uses; never while this window's own feather preview is shown. True when it was on."""
        if getattr(self, "_preview", None):
            return False
        try:
            on = bool((doc if doc is not None else self.pc.document()).get("quickMask"))
        except (PhotoCraftError, AttributeError, TypeError):
            return False
        if on:
            self._try("select.editInQuickMaskMode", {"on": False})
        return on

    def _export(self, orig: int, tag: str, need_mask: bool, skip_top: bool = False) -> tuple[Image.Image, Image.Image | None]:
        """The picture (and the selection as a mask) from a throw-away duplicate."""
        pc = self.pc
        doc0 = pc.document()
        if self._quick_mask_off(doc0):
            doc0 = pc.document()
        # the picture the model sees is what is VISIBLE: layers that are switched off must not be in it. With any of them
        # present the duplicate keeps its layers, drops the hidden ones and is flattened (the plain merged copy may include
        # them). The duplicate has its own layer ids: the hidden layers are found again by their position in the stack.
        layers0 = [l for l in doc0.get("layers", []) if isinstance(l, dict)]
        # skip_top: the picture without the top layer (Scribble on photo compares it with the visible one)
        hidden_at = [i for i, l in enumerate(layers0) if layer_visible(l) is False or (skip_top and i == 0)]
        # PhotoCraft 0.24 starts the duplicate without a selection (issue pxc #5): the selection goes along as a channel
        # (alpha channels are copied) and is loaded in the copy only when the copy has none; 0.23.1 keeps it as before
        chan = f"pccomfy-sel-{tag}" if need_mask and doc0.get("hasSelection") else None
        if chan:
            pc.execute("select.saveSelection", {"name": chan})
        try:
            self._duplicate_with_selection(orig, tag, chan, merged=not hidden_at)
        except Exception:
            if chan:
                self._try("channel.delete", {"channel": chan})
            raise
        try:
            if hidden_at:
                dup = [l for l in pc.document().get("layers", []) if isinstance(l, dict)]
                if len(dup) == len(layers0):
                    ids = [dup[i]["id"] for i in hidden_at if "id" in dup[i]]
                else:   # the stack differs (should not happen): by name
                    names = {layers0[i].get("name") for i in hidden_at}
                    ids = [l["id"] for l in dup if l.get("name") in names and "id" in l]
                for lid in ids:
                    pc.execute("layer.delete", {"layer": lid})
                self._try("layer.flattenImage")
            src_name, src_full = self._path(tag, "src")
            pc.save(src_name)
            mask = None
            if need_mask:
                bottom = pc.document()["layers"][-1]["id"]
                pc.execute("layer.new.layer", {"name": "mask"})
                pc.execute("edit.fill", {"contents": "white"})
                pc.execute("select.deselect")
                pc.execute("layer.select", {"layer": bottom})
                pc.execute("edit.fill", {"contents": "black"})
                pc.execute("layer.flattenImage")  # avoids the "layers flattened" warning on PNG save
                mask_name, mask_full = self._path(tag, "mask")
                pc.save(mask_name)
                mask = self._wait_file(mask_full).convert("L")
            src = self._wait_file(src_full)
        finally:
            pc.close_active()
            pc.activate(orig)
            if chan:
                self._try("channel.delete", {"channel": chan})
        return src, mask

    def _duplicate_with_selection(self, orig: int, tag: str, chan: str | None, merged: bool) -> None:
        """image.duplicate; with `chan` (the selection saved as a channel in `orig`) the copy has the selection afterwards.
        PhotoCraft 0.24's copy starts without one: it is loaded from the channel. Should the flat copy (mergedOnly) not
        carry the channel, the full copy does, flattened."""
        pc = self.pc
        pc.execute("image.duplicate", {"name": f"pccomfy-{tag}", "mergedOnly": merged})
        if not chan or pc.document().get("hasSelection"):
            return
        try:
            pc.execute("select.loadSelection", {"channel": chan})
            return
        except PhotoCraftError:
            if not merged:
                pc.close_active()
                pc.activate(orig)
                raise BridgeError("PhotoCraft lost the selection in the copy of the picture. Please report this "
                                  "(PhotoCraft version, function).") from None
        pc.close_active()       # the flat copy has no channels: the full copy, flattened
        pc.activate(orig)
        pc.execute("image.duplicate", {"name": f"pccomfy-{tag}", "mergedOnly": False})
        self._try("layer.flattenImage")
        try:
            pc.execute("select.loadSelection", {"channel": chan})
        except PhotoCraftError:
            pc.close_active()
            pc.activate(orig)
            raise BridgeError("PhotoCraft lost the selection in the copy of the picture. Please report this "
                              "(PhotoCraft version, function).") from None

    def _place_png(self, orig: int, im: Image.Image, region: imaging.Box, tag: str, suffix: str) -> int:
        """Image → a new layer in document `orig`, its top left corner at the region's: save PNG, open it, copy its layer
        straight across (layer.copyToDocument), close it. PhotoCraft's clipboard is not touched, so what the user
        copied is still there after a run. The copy is a pixel layer above the active one (also with an adjustment
        layer active, which once took a paste into its mask) and becomes the active layer.
        Live finding (0.15.1 and 0.16): the copy makes the DESTINATION active, so the PNG is activated again before it
        is closed; a plain close would have closed the user's picture."""
        pc = self.pc
        name, full = self._path(tag, suffix)
        im.save(full, compress_level=1)     # a file PhotoCraft opens once: fast over small (user 8.12.: 0.6 → 0.2 s at 9.8 MP)
        pc.open(name)
        src = pc.session().get("active")
        if src is None or src == orig:
            raise BridgeError(f"PhotoCraft did not open the result file {name}.")
        try:
            res = pc.execute("layer.copyToDocument", {"document": orig, "source": src, "offset": [region.x, region.y]})
        finally:
            pc.activate(src)
            pc.close_active()
            pc.activate(orig)
        try:
            return res["layers"][0]
        except (KeyError, IndexError, TypeError):
            raise BridgeError(f"PhotoCraft gave no layer for the result (answer: {json.dumps(res, default=str)[:200]})") from None

    def _import(self, orig: int, im: Image.Image, region: imaging.Box, mode: str, layer_name: str, tag: str, i: int,
                first: bool = True, hidden: bool = False, layer_mask: Image.Image | None = None, above: "int | None" = None) -> int:
        pc = self.pc
        if mode == "selection" and not first:   # the mask of the variant before used the selection up: bring it back
            pc.execute("select.reselect")
        t0 = time.monotonic()
        layer = self._place_png(orig, im, region, tag, f"result{i}")
        t0 = self._tlog("import_layer", t0, px=im.size[0] * im.size[1])
        if above is not None:   # it went into a group (see _run): out of it, above it
            self._try("layer.moveTo", {"layer": layer, "target": above, "position": "above"})
        if mode == "selection":
            pc.execute("layer.layerMask.revealSelection", {"layer": layer})
        elif mode == "soft" and layer_mask is not None:
            # soft, editable layer mask: the mask as the transparency of a helper layer, loaded as a selection and turned
            # into the layer's mask (exact to the grey value, checked in both versions); the helper is deleted again.
            # The user's selection is saved before and restored after all variants (_keep_selection).
            helper_im = Image.new("RGBA", layer_mask.size, (255, 255, 255, 0))
            helper_im.putalpha(layer_mask.convert("L"))
            helper = self._place_png(orig, helper_im, region, tag, f"lmask{i}")
            try:
                pc.execute("select.loadSelection", {"channel": "transparency", "layer": helper})
            finally:
                self._try("layer.delete", {"layer": helper})
            pc.execute("layer.layerMask.revealSelection", {"layer": layer})
        t0 = self._tlog("import_mask", t0, mode=mode)
        self._try("layer.select", {"layer": layer})     # the next variant goes on top of this one, not on the layer below
        self._try("layer.renameLayer", {"layer": layer, "name": layer_name})
        if hidden:
            self._try("layer.hideLayers", {"layer": layer})
        self._tlog("import_name", t0)
        return layer

    # ---------- the picker window of Fill and Remove (user 5.12., docs/plan/ergebnis-vorschau.md WF1) ----------

    def variant_items(self) -> list:
        """The variants of the last Fill / Remove run that wait for the picker: [{"i", "name", "im"}, ...]; [] when none."""
        pk = getattr(self, "_choice", None)
        return list(pk["items"]) if pk else []

    def variant_shown(self) -> "int | None":
        """The number (from 0) of the variant that is in PhotoCraft now, or None."""
        pk = getattr(self, "_choice", None)
        return pk["shown"][0] if pk and pk["shown"] else None

    def variant_show(self, k: int) -> int:
        """Variant k as the only visible one in its document. The first time it becomes a layer on top; after that its
        layer is only shown and the others hidden (user 7.12.: "es springt viel herum": placing opens two files as
        documents). The one shown before goes last, so the picture without a variant never flashes up."""
        pk = getattr(self, "_choice", None)
        if not pk or not 0 <= k < len(pk["items"]):
            raise BridgeError("There is no variant to show.")
        placed = pk.setdefault("placed", {})
        with self._pc_lock():
            orig = self._find_doc(pk["orig"], pk["doc"])
            pk["orig"] = orig
            if self.pc.session().get("active") != orig:     # the layer ids below belong to this document
                self.pc.activate(orig)
            there = self._layer_states(self.pc.document().get("layers"))
            for i in [i for i, lid in placed.items() if lid not in there]:       # deleted by hand meanwhile
                del placed[i]
            if pk["shown"] is not None and pk["shown"][0] not in placed:
                pk["shown"] = None
            layer = placed.get(k)
            try:
                if layer is None:
                    layer = placed[k] = self._variant_place(pk, k, orig)
                elif not self._set_visible(self.pc, layer, True):
                    raise BridgeError(f"PhotoCraft did not show variant {k + 1}.")
                for i, lid in placed.items():
                    if i != k:
                        self._set_visible(self.pc, lid, False)
                self._try("layer.select", {"layer": layer})
            except PhotoCraftError as e:
                raise BridgeError(str(e)) from None
            pk["shown"] = (k, layer)
            return layer

    def variant_place_all(self) -> int:
        """Every variant as a layer at once, #1 on top and visible, the others hidden below it (user 7.12.: "füge gleich alle
        ebenen in photocraft ein": afterwards a click only shows and hides). Returns how many there are."""
        with self._pc_lock():
            pk = getattr(self, "_choice", None)
            if not pk:
                raise BridgeError("There is no variant to show.")
            placed = pk.setdefault("placed", {})
            orig = pk["orig"] = self._find_doc(pk["orig"], pk["doc"])
            if self.pc.session().get("active") != orig:
                self.pc.activate(orig)
            t0 = time.monotonic()
            soft = pk["mode"] == "soft" and any(it["lm"] is not None for it in pk["items"])
            try:
                # the user's selection is saved once for all variants, not once each (user 8.12.: placing took very long)
                with self._keep_selection(uuid.uuid4().hex[:8], on=soft):
                    for k in reversed(range(len(pk["items"]))):
                        if k not in placed:
                            placed[k] = self._variant_place(pk, k, orig, hidden=k > 0, keep=False)
            except PhotoCraftError as e:
                raise BridgeError(str(e)) from None
            t0 = self._tlog("variant_place_all", t0, n=len(pk["items"]))
            self.variant_show(0)
            t0 = self._tlog("variant_show", t0)
            self._variant_hide_selection(pk)
            self._tlog("variant_hide_selection", t0)
            return len(pk["items"])

    def _variant_hide_selection(self, pk: dict) -> None:
        """No marching ants while the user chooses (user 7.12.): the selection waits in a channel until the choice is made."""
        try:
            if pk.get("sel") or not self.pc.document().get("hasSelection"):
                return
            name = f"pccomfy-sel-{uuid.uuid4().hex[:8]}"
            self.pc.execute("select.saveSelection", {"name": name})
            pk["sel"] = name
            self.pc.execute("select.deselect")
        except PhotoCraftError:
            pass              # it stays visible: no reason to stop the choice

    def _variant_selection_back(self, name: "str | None") -> None:
        """The selection of _variant_hide_selection, in its document (the active one); one drawn meanwhile stays instead."""
        if not name:
            return
        try:
            if not self.pc.document().get("hasSelection"):
                self.pc.execute("select.loadSelection", {"channel": name})
        except PhotoCraftError:
            return            # (the channel stays: the selection is not lost)
        self._try("channel.delete", {"channel": name})

    def variant_keep_all(self) -> "int | None":
        """Keep every variant as a layer, in one group as without the window; the shown one stays the visible one. Returns the
        group (or #1 when PhotoCraft did not group them)."""
        with self._pc_lock():
            pk = getattr(self, "_choice", None)
            if not pk or not pk["shown"]:
                return None
            shown = pk["shown"][0]
            placed = pk.setdefault("placed", {})
            orig = self._find_doc(pk["orig"], pk["doc"])
            if self.pc.session().get("active") != orig:
                self.pc.activate(orig)
            for k in range(len(pk["items"])):        # one that was never placed, or was deleted by hand
                self.variant_show(k)
            self.variant_show(shown)
            layers = [placed[k] for k in sorted(placed)]
            self._choice = None
            group = self._group(layers, pk.get("title") or "AI variants") if len(layers) > 1 else None
            self._variant_selection_back(pk.get("sel"))
            return group or layers[0]

    def _variant_place(self, pk: dict, k: int, orig: int, hidden: bool = False, keep: bool = True) -> int:
        """keep=False: the caller has saved the user's selection already (variant_place_all, once for all of them)."""
        t0 = time.monotonic()
        try:
            return self._variant_place_one(pk, k, orig, hidden, keep)
        finally:
            self._tlog("variant_place", t0, k=k)

    def _variant_place_one(self, pk: dict, k: int, orig: int, hidden: bool, keep: bool) -> int:
        it = pk["items"][k]
        tag = uuid.uuid4().hex[:8]
        above = None
        try:
            top = self.pc.document()["layers"][0]
            self._try("layer.select", {"layer": top["id"]})
            above = top["id"] if top.get("kind") == "Group" else None
        except (KeyError, IndexError, TypeError, PhotoCraftError):
            pass
        try:
            with self._keep_selection(tag, on=(keep and pk["mode"] == "soft" and it["lm"] is not None)):
                return self._import(orig, it["im"], pk["place"], pk["mode"], it["name"], tag, k, first=True, hidden=hidden,
                                    layer_mask=it["lm"], above=above)
        finally:
            self._cleanup()

    def variant_finish(self) -> "tuple[int, int | None]":
        """The run is over (also stopped or failed half-way): (how many variants wait for the picker, None); a single one
        needs no choice and goes into PhotoCraft at once: (0, its layer)."""
        n = len(self.variant_items())
        if n != 1:
            return n, None
        self.variant_show(0)
        return 0, self.variant_apply()

    def variant_apply(self) -> "int | None":
        """Keep the variant that is shown (it stays as a normal layer); the others are dropped. Returns its layer. The
        hidden layers of the others wait for variant_tidy (PhotoCraft may be slow or busy with a run)."""
        pk, self._choice = getattr(self, "_choice", None), None
        if not pk or not pk["shown"]:
            return None
        k, layer = pk["shown"]
        self._leave_variants(pk, [lid for i, lid in pk.get("placed", {}).items() if i != k])
        return layer

    def variant_discard(self) -> None:
        """No variant wanted: the layers of all that were looked at are deleted again."""
        with self._pc_lock():         # (variant_place_all may still be at it: its layers go too)
            pk, self._choice = getattr(self, "_choice", None), None
            if pk:
                self._leave_variants(pk, list(pk.get("placed", {}).values()))
                self.variant_tidy()

    def _leave_variants(self, pk: dict, layers: list) -> None:
        if layers or pk.get("sel"):
            self._choice_left = getattr(self, "_choice_left", []) + [(pk["orig"], pk["doc"], layers, pk.get("sel"))]

    def variant_tidy(self) -> None:
        """Delete the layers of variants that were not kept and bring the selection back, in their document; the active
        document stays the active one."""
        with self._pc_lock():
            left, self._choice_left = getattr(self, "_choice_left", []), []
            for index, name, layers, sel in left:
                try:
                    orig = self._find_doc(index, name)
                except BridgeError:
                    continue          # its document is closed: nothing to take away
                active = self.pc.session().get("active")
                if active != orig:
                    self.pc.activate(orig)
                try:
                    for lid in layers:
                        self._try("layer.delete", {"layer": lid})
                    self._variant_selection_back(sel)
                finally:
                    if active is not None and active != orig:
                        self.pc.activate(active)

    def _group(self, layers: list, name: str) -> "int | None":
        """Put the result layers (#1 first, on top) into one new layer group, in their order and with their visibility;
        #1 is the active layer again afterwards. Best effort: when PhotoCraft refuses a step the layers stay loose, as
        before (a half selection is never grouped)."""
        pc = self.pc
        try:
            pc.execute("layer.select", {"layer": layers[0]})
            for lid in layers[1:]:
                pc.execute("layer.select", {"layer": lid, "mode": "add"})
            res = pc.execute("layer.new.groupFromLayers", {"name": name})
        except PhotoCraftError:
            return None
        finally:
            self._try("layer.select", {"layer": layers[0]})
        return res.get("layer") if isinstance(res, dict) else None

    @contextlib.contextmanager
    def _keep_selection(self, tag: str, on: bool):
        """The soft layer mask is made through a selection: save the user's selection in a channel of its own before and
        load it back afterwards (also when the run breaks off), then delete the channel. Yields True when it did so."""
        name = f"pccomfy-sel-{tag}"
        t0 = time.monotonic()
        saved = bool(on and self.pc.document().get("hasSelection"))
        if saved:   # no _try: without the saved copy the user's selection would be lost, better stop here
            self.pc.execute("select.saveSelection", {"name": name})
        self._tlog("selection_save", t0, saved=saved)
        try:
            yield saved
        finally:
            if saved:
                t0 = time.monotonic()
                self._try("select.loadSelection", {"channel": name})
                self._try("channel.delete", {"channel": name})
                self._tlog("selection_back", t0)

    def _open_upscaled(self, results, orig: int, orig_name: str, region: "imaging.Box", p, tag: str, progress, req: Request | None = None, seq: tuple | None = None,
                       word: str = "upscaled") -> dict:
        """Upscale: every result becomes a new document (like Photoshop's Image Size into a new file); the original
        stays as it is. The first result is opened last, so it is the active one. seq = (k, n): variant k of n, opened as
        soon as it is done (the numbering follows it). MiniMax Text to image without "Downsize to canvas" opens its
        results the same way, named "<document> generated WxH" (`word`)."""
        import re
        pc = self.pc
        stem = re.sub(r"[^\w .()+-]", "_", Path(orig_name).stem).strip() or "image"
        items = [im for _, ims in results for im in ims]
        sizes = []
        for n, im in enumerate(reversed(items)):
            k = seq[0] + 1 if seq else len(items) - n
            w, h = im.size
            tag_txt = re.sub(r"[^\w .()+-]", "_", req.doc_tag if req else "").strip()
            name = f"{stem} {tag_txt + ' ' if tag_txt else ''}{word} {w}x{h}" + (f" #{k}" if (seq[1] if seq else len(items)) > 1 else "") + ".png"
            full = self.exchange / name
            self._tmp.append(full)
            im.convert("RGB").save(full)
            pc.open(name)
            sizes.append([w, h])
        progress(1.0, f"Done: opened as a new document (seed {p.seed})", phase="place")
        return {"seed": p.seed, "vgl": self.last_vgl, "layers": [], "region": region.__dict__, "size": sizes[-1],
                "pipeline": self.pipeline, "documents": len(items)}

    def _select_new_area(self, req: Request, orig: int, tag: str) -> "imaging.Box":
        """Outpaint: select the empty (transparent or white) canvas plus an overlap onto the existing image.

        The canvas is opened by the user (Crop tool, which fills it with white); the empty bands are found in the
        merged image. Returns where the original image lies.
        Explicit pixel amounts (command line, tests) are applied first with Canvas Size instead.
        """
        if any(max(0, int(v)) for v in req.outpaint):
            keep = self._expand_canvas(req)
        else:
            src, _ = self._export(orig, f"{tag}-probe", need_mask=False)
            keep = imaging.content_box(src)
            if keep is None:
                keep = self._rerun_expand(orig)   # the last result fills the margin: run the same expand again
            if keep is None:
                raise BridgeError("No empty canvas area found. Extend the canvas first (Crop tool, confirm with Enter), "
                                  "then generate again.")
        doc = self.pc.document()
        x0, y0, x1, y1 = imaging.new_area_rect(keep, (doc["width"], doc["height"]), req.overlap)
        self.pc.execute("select.all")
        if x1 > x0 and y1 > y0:
            # feather only the edge against the original (feathering the whole selection would round the canvas corners).
            # The mask that goes on is built by imaging.outpaint_mask: PhotoCraft cuts the rectangle at the canvas edge
            # before feathering, which half-selected the original's edges where no canvas was added.
            self.pc.execute("select.rect", {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                                            "mode": "subtract", "feather": max(0, int(req.overlap) // 2)})
        return keep

    @staticmethod
    def _snapshot_id(res):
        """The id PhotoCraft gives a new snapshot (a number or text, or inside a dict under a common key)."""
        if isinstance(res, (int, str)) and not isinstance(res, bool):
            return res
        if isinstance(res, dict):
            for key in ("id", "snapshot", "snapshotId", "snapshot_id", "index"):
                if isinstance(res.get(key), (int, str)) and not isinstance(res.get(key), bool):
                    return res[key]
            for v in res.values():   # one level deeper, e.g. {"snapshot": {"id": 3}}
                if isinstance(v, dict):
                    found = Bridge._snapshot_id(v)
                    if found is not None:
                        return found
        return None

    def _snapshot(self, doc_name: str) -> None:
        """History snapshot before the run starts. The run adds several history steps (paste, rename, mask, ...) and
        PhotoCraft has no way to group them; the snapshot is the single step back (`undo_last`). Only the latest one
        is kept. Best effort: a failure is remembered and reported when the user tries to undo.
        PhotoCraft selects and deletes a snapshot by its id, which new-snapshot returns."""
        stamp = time.strftime("Before AI %H:%M:%S")
        if self._snap and self._snap.get("id") is not None:
            self._try("history.deleteSnapshot", {"snapshot": self._snap["id"]})
        self._snap = None
        self._drop_redo()   # a new run ends the redo chain
        try:
            res = self.pc.execute("history.newSnapshot", {"name": stamp})
        except PhotoCraftError as e:
            self._snap_error = str(e)
            return
        sid = self._snapshot_id(res)
        if sid is None:
            self._snap_error = f"history.newSnapshot gave no id (answer: {json.dumps(res, default=str)[:200]})"
            return
        self._snap, self._snap_error = {"name": stamp, "doc": doc_name, "id": sid}, ""
        self._snap_tick = self._tick()   # newer or older than a batch snapshot of the same document (_undo_target)

    def _tick(self) -> int:
        """A counter that orders the run snapshot and the batch snapshots by when they were taken."""
        self._ticks = getattr(self, "_ticks", 0) + 1
        return self._ticks

    def _batch_snap_map(self) -> dict:
        snaps = getattr(self, "_batch_snaps", None)
        if snaps is None:          # a Bridge made without __init__ (tests)
            snaps = self._batch_snaps = {}
        return snaps

    def batch_snapshot(self, doc_name: str) -> bool:
        """History snapshot of the ACTIVE document before a batch (jobqueue.QueueRunner) places its first result in it.
        One per document: "Undo AI edit" on that document goes back to it (_undo_target). The previous batch snapshot of
        the same document is deleted (only the latest is kept, as for a run); the run snapshot (_snap) stays. A new batch
        result ends the redo chain like a new run. Best effort: False when PhotoCraft gave no snapshot id."""
        snaps = self._batch_snap_map()
        old = snaps.pop(doc_name, None)
        if old and old.get("id") is not None:
            self._try("history.deleteSnapshot", {"snapshot": old["id"]})
        self._drop_redo()
        stamp = time.strftime("Before batch %H:%M:%S")
        try:
            sid = self._snapshot_id(self.pc.execute("history.newSnapshot", {"name": stamp}))
        except PhotoCraftError:
            return False
        if sid is None:
            return False
        snaps[doc_name] = {"name": stamp, "doc": doc_name, "id": sid, "tick": self._tick(), "batch": True}
        return True

    def batch_undo_docs(self) -> list[str]:
        """The documents that "Undo AI edit" can take back to their state before a batch."""
        return sorted(self._batch_snap_map())

    def can_undo(self, doc_name: str | None = None) -> bool:
        """True when "Undo AI edit" has something to go back to. Without a name: any snapshot. With the name of the
        active document: the last run (that one goes back in its own document, as before) or a batch in this document."""
        if self._snap:
            return True
        snaps = self._batch_snap_map()
        return bool(snaps) if doc_name is None else doc_name in snaps

    def can_redo(self) -> bool:
        return bool(getattr(self, "_redo", None))

    def _undo_target(self) -> dict | None:
        """What "Undo AI edit" goes back to. Without batch snapshots: the run snapshot, exactly as before (no PhotoCraft
        call). Otherwise the active document decides: when a batch placed a result in it, its batch snapshot, unless the
        last run was in this document after the batch (then that run is the step back); else the run snapshot."""
        snaps = self._batch_snap_map()
        if not snaps:
            return self._snap
        try:
            sess = self.pc.connect().session()
            active = next((d.get("name") for d in sess.get("documents") or [] if d.get("index") == sess.get("active")), None)
        except PhotoCraftError:
            active = None
        bs = snaps.get(active) if active is not None else None
        if bs is None:
            return self._snap
        if self._snap and self._snap.get("doc") == active and getattr(self, "_snap_tick", 0) > bs["tick"]:
            return self._snap
        return bs

    def _drop_redo(self) -> None:
        redo, self._redo = getattr(self, "_redo", None), None
        if redo and redo.get("id") is not None:
            self._try("history.deleteSnapshot", {"snapshot": redo["id"]})

    def _activate_doc(self, name: str):
        pc = self.pc.connect()
        docs = pc.session().get("documents", [])
        match = next((d["index"] for d in docs if d["name"] == name), None)
        if match is None:
            raise BridgeError(f"Document \u201c{name}\u201d not found \u2013 was it closed?")
        pc.activate(match)
        return pc

    def undo_last(self) -> str:
        """Go back to the snapshot taken before the last generation (one history step for the whole run). The state
        that is left is kept as a snapshot too, so "Redo" can bring it back. After a batch over open documents the
        active document decides (_undo_target): one that got a batch result goes back to its state before the batch."""
        snap = self._undo_target()
        if not snap:
            raise BridgeError("Nothing to undo yet." + (f" (No snapshot could be made: {self._snap_error})" if self._snap_error else ""))
        pc = self._activate_doc(snap["doc"])
        self._drop_redo()
        stamp = time.strftime("After AI %H:%M:%S")
        try:   # best effort: without it undo still works, redo does not
            sid = self._snapshot_id(pc.execute("history.newSnapshot", {"name": stamp}))
            if sid is not None:
                self._redo = {"name": stamp, "doc": snap["doc"], "id": sid}
        except PhotoCraftError:
            pass
        try:
            pc.execute("history.selectSnapshot", {"snapshot": snap["id"]})
        except PhotoCraftError as e:
            raise BridgeError(f"Could not go back to the snapshot: {e}") from None
        if snap.get("batch"):
            return f"Back to the state before the batch in \u201c{snap['doc']}\u201d ({snap['name']})."
        return f"Back to the state before the last AI edit ({snap['name']})."

    def redo_last(self) -> str:
        """Bring back the result that the last undo left (until the next generation)."""
        redo = getattr(self, "_redo", None)
        if not redo:
            raise BridgeError("Nothing to redo (redo is possible right after an undo, until the next generation).")
        pc = self._activate_doc(redo["doc"])
        try:
            pc.execute("history.selectSnapshot", {"snapshot": redo["id"]})
        except PhotoCraftError as e:
            raise BridgeError(f"Could not redo: {e}") from None
        return f"Redone: the AI edit is back ({redo['name']})."

    @staticmethod
    def _layer_states(layers) -> dict:
        """Every layer of a document (groups and what is in them) as id -> visible."""
        out = {}
        for lay in layers or ():
            if isinstance(lay, dict) and lay.get("id") is not None:
                out[lay["id"]] = bool(lay.get("visible", True))
                out.update(Bridge._layer_states(lay.get("children")))
        return out

    def set_result_visible(self, entry: dict, visible: bool) -> str:
        """Undo / Redo of a queued result (docs/plan/generate-queue.md, choice B): hide or show its layer (or its group) in
        its document. entry: {"doc": document name, "layer": layer or group id, "scribble": the scribble layer of a queued
        Scribble on photo, shown on Undo and hidden on Redo (optional)}. Returns "ok", "already" (it was hidden /
        shown already: by hand), "gone" (the layer is no longer there: deleted or merged) or "closed" (no such document).
        PhotoCraft's layer.hideLayers may toggle; the state is read back, and showing falls back to it."""
        with self._pc_lock():
            try:
                pc = self._activate_doc(entry["doc"])
            except (BridgeError, PhotoCraftError):
                return "closed"
            lid = entry.get("layer")
            states = self._layer_states(pc.document().get("layers"))
            if lid not in states:
                return "gone"
            if states[lid] == visible:
                return "already"
            if not self._set_visible(pc, lid, visible):
                raise BridgeError("PhotoCraft did not " + ("show" if visible else "hide") + f" the layer “{entry.get('name') or lid}”.")
            sl = entry.get("scribble")      # Scribble on photo: its scribble layer the other way round (shown again on Undo)
            if sl is not None and sl in self._layer_states(pc.document().get("layers")):
                try:
                    self._set_visible(pc, sl, not visible)
                except PhotoCraftError:
                    pass                    # the result is done; the scribble layer is a courtesy
            return "ok"

    def _set_visible(self, pc, lid, visible: bool) -> bool:
        """Show or hide one layer and read it back (layer.hideLayers may toggle; showing falls back to it). True when it
        is as wanted (also when it was already)."""
        if self._layer_states(pc.document().get("layers")).get(lid) == visible:
            return True
        for cmd in (("layer.showLayers", "layer.hideLayers") if visible else ("layer.hideLayers",)):
            self._try(cmd, {"layer": lid})
            if self._layer_states(pc.document().get("layers")).get(lid) == visible:
                return True
        return False

    def _rerun_expand(self, orig: int) -> "imaging.Box | None":
        """Expand again right after an Expand whose result is not wanted: the margin is covered by that result, so no
        empty band is found any more. Same document and canvas size as the last Expand: reuse where the original lies
        and hide the previous result layers (they stay in the document, just below the new result)."""
        last = self._last_expand
        if not last:
            return None
        doc = self.pc.document()
        name = self.pc.session()["documents"][orig]["name"]
        if last["doc"] != name or tuple(last["size"]) != (doc["width"], doc["height"]):
            return None
        for layer in last["layers"]:
            self._try("layer.hideLayers", {"layer": layer})
        return last["keep"]

    def _expand_canvas(self, req: Request) -> "imaging.Box":
        """Add the requested pixels around the image; returns where the original now lies."""
        left, top, right, bottom = (max(0, int(v)) for v in req.outpaint)
        doc = self.pc.document()
        W0, H0 = doc["width"], doc["height"]
        for amount, size, anchor in ((left, "width", "right"), (right, "width", "left"),
                                     (top, "height", "bottom"), (bottom, "height", "top")):
            if amount:
                params = {"width": 0, "height": 0, "relative": True, "anchor": anchor, "extensionColor": "transparent"}
                params[size] = amount
                self.pc.execute("image.canvasSize", params)
        return imaging.Box(left, top, W0, H0)

    def _find_doc(self, index: int, name: str) -> int:
        """The user may have opened/closed tabs meanwhile – find the document by name."""
        docs = self.pc.session().get("documents", [])
        if index < len(docs) and docs[index]["name"] == name:
            return index
        for d in docs:
            if d["name"] == name:
                return d["index"]
        raise BridgeError(f"Document “{name}” not found – was it closed?")

    def _try(self, command: str, params: dict | None = None):
        try:
            return self.pc.execute(command, params)
        except PhotoCraftError:
            return None

    def _cleanup(self) -> None:
        if not self.keep_files:
            for f in self._tmp:
                try:
                    os.remove(f)
                except OSError:
                    pass
        self._tmp.clear()
