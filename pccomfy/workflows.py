"""ComfyUI graphs in API format.

1) Built-in – work with any SD1.5/SDXL checkpoint (core ComfyUI nodes only):
   txt2img, img2img, inpaint (InpaintModelConditioning + DifferentialDiffusion).

2) Custom – a JSON file exported from ComfyUI with "Export (API)". The bridge fills in values
   on nodes whose TITLE starts with "pc:" (right-click a node → Title):

     pc:image     LoadImage              ← the image crop from PhotoCraft
     pc:mask      LoadImage              ← the mask (white = generate); follow with e.g. ImageToMask
     pc:prompt    node with a `text` field ← prompt
     pc:negative  node with a `text` field ← negative prompt
     pc:sampler   KSampler/RandomNoise/… ← seed / noise_seed, denoise (whichever it has)
     pc:latent    EmptyLatentImage/…     ← width, height, batch_size
     pc:size      anything with width/height ← width, height
     pc:output    SaveImage/PreviewImage ← the result is taken from here (else: first node with images)
     pc:checkpoint CheckpointLoaderSimple ← the checkpoint (GenParams.checkpoint; SDXL, docs/plan/sdxl-varianten.md)
     pc:upscale   node with a `megapixels` field ← size of the result (Upscale and Refine modes: the bridge computes it
                  from the picture and the factor; the picture itself goes to the workflow at its own size)

   Model, steps, CFG and sampler stay as saved in the workflow – it is the "recipe" for that model
   (Flux wants CFG 1 and FluxGuidance 30, SDXL something else entirely).

   That way Flux Fill, Qwen-Image-Edit, ControlNet etc. plug in without code changes.

   Two optional fields in a node's `_meta` (next to the title) let a workflow describe its model:
     pc_default_prompt  on the pc:prompt node: the prompt that is used when nothing is typed (Upscale / Refine).
     pc_image_tag   on the pc:prompt node: how the model names the picture in its prompt ("<image1>" for Qwen Image 2.1,
                    "<ref_image_0>" for FLUX.3 Klein). The bridge puts it in front of the typed text.
     pc:lora        (a title tag) on a speed/turbo LoRA loader the window can switch off; the pc:sampler node's
                    `pc_no_lora` ({"steps": 25}) says what the sampler needs without it.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GenParams:
    prompt: str = ""
    negative: str = ""
    checkpoint: str = ""
    steps: int = 25
    cfg: float = 6.0
    sampler: str = "dpmpp_2m"
    scheduler: str = "karras"
    seed: int = -1
    writer_seed: int = 0      # the prompt writer's seed (user 17.11.); -1 = a new one each run
    denoise: float = 1.0
    clip: str = ""            # text model for nodes tagged pc:clip (e.g. the VGL writer); empty = the workflow's own
    width: int = 1024
    height: int = 1024
    batch: int = 1
    differential_diffusion: bool = True
    extra: dict = field(default_factory=dict)


# ---------- wbudowane ----------

def _base(p: GenParams) -> dict:
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": p.checkpoint},
                 "_meta": {"title": "pc:model"}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": p.prompt, "clip": ["ckpt", 1]}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": p.negative, "clip": ["ckpt", 1]}},
        "sampler": {"class_type": "KSampler", "inputs": {
            "seed": p.seed, "steps": p.steps, "cfg": p.cfg, "sampler_name": p.sampler,
            "scheduler": p.scheduler, "denoise": p.denoise,
            "model": ["ckpt", 0], "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": None}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["ckpt", 2]}},
        "out": {"class_type": "PreviewImage", "inputs": {"images": ["decode", 0]}, "_meta": {"title": "pc:output"}},
    }


def txt2img(p: GenParams) -> dict:
    g = _base(p)
    g["latent"] = {"class_type": "EmptyLatentImage", "inputs": {"width": p.width, "height": p.height, "batch_size": p.batch}}
    g["sampler"]["inputs"]["latent_image"] = ["latent", 0]
    g["sampler"]["inputs"]["denoise"] = 1.0
    return g


def img2img(p: GenParams, image_name: str) -> dict:
    g = _base(p)
    g["load"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
    g["encode"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["load", 0], "vae": ["ckpt", 2]}}
    g["batch"] = {"class_type": "RepeatLatentBatch", "inputs": {"samples": ["encode", 0], "amount": p.batch}}
    g["sampler"]["inputs"]["latent_image"] = ["batch", 0]
    return g


def inpaint(p: GenParams, image_name: str, mask_name: str) -> dict:
    g = _base(p)
    g["load"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
    g["load_mask"] = {"class_type": "LoadImage", "inputs": {"image": mask_name}}
    g["mask"] = {"class_type": "ImageToMask", "inputs": {"image": ["load_mask", 0], "channel": "red"}}
    g["cond"] = {"class_type": "InpaintModelConditioning", "inputs": {
        "positive": ["pos", 0], "negative": ["neg", 0], "vae": ["ckpt", 2],
        "pixels": ["load", 0], "mask": ["mask", 0], "noise_mask": True}}
    g["batch"] = {"class_type": "RepeatLatentBatch", "inputs": {"samples": ["cond", 2], "amount": p.batch}}
    s = g["sampler"]["inputs"]
    s.update(positive=["cond", 0], negative=["cond", 1], latent_image=["batch", 0])
    if p.differential_diffusion:
        # soft mask edges = gradual denoising (better blending)
        g["diff"] = {"class_type": "DifferentialDiffusion", "inputs": {"model": ["ckpt", 0]}}
        s["model"] = ["diff", 0]
    return g


# ---------- custom (templates) ----------

DESCRIBE_WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "describe-image.json"   # reference slots: Qwen 3.5 9B describes the picture
BIREFNET_WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "birefnet-remove-bg.json"   # reference slots: cut out the background
RMBG2_WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "rmbg2-remove-bg.json"   # the same graph with the RMBG-2.0 file (BiRefNet-based, Bria)
RMBG3_WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "rmbg3-remove-bg.json"   # Bria RMBG 3.0 on Fibo 2 (ComfyUI 0.46, docs/plan/rmbg3.md)
# The background-removal models of the Cut out window (user 30.11.: one window, the tabs BiRefNet, RMBG-2.0, SAM 3, RMBG-3.0):
# key, tab text, main model file, workflow. SAM 3 is no background remover: its tab is the click picking of sampick.
CUTOUT_MODELS = (
    ("birefnet", "BiRefNet", "birefnet.safetensors", BIREFNET_WORKFLOW),
    ("rmbg2", "RMBG-2.0", "rmbg-2.0.safetensors", RMBG2_WORKFLOW),
    ("rmbg3", "RMBG-3.0", "rmbg3_int8_convrot.safetensors", RMBG3_WORKFLOW),
)
CUTOUT_FILES = {        # every file a model needs (RMBG-3.0 also its text encoder and VAE, which Fibo uses too)
    "birefnet": ("birefnet.safetensors",),
    "rmbg2": ("rmbg-2.0.safetensors",),
    "rmbg3": ("rmbg3_int8_convrot.safetensors", "qwen3vl_4b_int8_convrot.safetensors", "flux2-vae.safetensors"),
}
CUT_TABS = ("sam3", "birefnet", "rmbg2", "rmbg3")       # the order of the tabs (user 30.11. afternoon: the two RMBG together, at the right)
CUT_START = "birefnet"      # the tab the window opens on, when it can be used (user 30.11.)


def cutout_model(key: str) -> tuple:
    """(key, tab text, file, workflow) of a cut-out model; an unknown key is an error."""
    for m in CUTOUT_MODELS:
        if m[0] == key:
            return m
    raise ValueError(f"Unknown cut-out model: {key}")


def cutout_nodes(key: str) -> list[str]:
    """The node types the model's workflow uses (RMBG-3.0 needs ComfyUI 0.46: missing ones grey its tab)."""
    return sorted({n["class_type"] for n in load_template(cutout_model(key)[3]).values()})


def rmbg3_options(graph: dict, note: str = "", hard: bool = False) -> dict:
    """RMBG-3.0's two choices in its graph (in place): a note about the subject switches the Qwen3-VL writer on, which
    writes the matte instruction from the picture and the note (slower); without one the fixed instruction is used.
    `hard`: the matte is cut at 0.5 (no soft edge)."""
    note = " ".join((note or "").split())
    for n in graph.values():
        title = (n.get("_meta") or {}).get("title")
        if title == "rmbg3:note":
            n["inputs"]["value"] = note
        elif title == "rmbg3:writer":
            n["inputs"]["switch"] = bool(note)
        elif title == "rmbg3:hard":
            n["inputs"]["switch"] = bool(hard)
    return graph


# TextGenerate with sampling on, as in the text-to-image workflows (temperature 0.7 ...): a new seed gives new words
TEXT_SAMPLING = {"sampling_mode": "on", "sampling_mode.temperature": 0.7, "sampling_mode.top_k": 64,
                 "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.05,
                 "sampling_mode.presence_penalty": 0.0}


def text_sampling(graph: dict, seed: int) -> dict:
    """Every TextGenerate of the graph samples with `seed` instead of taking always the likeliest words ("off"): the
    describe workflow then writes a different description for each seed."""
    for n in graph.values():
        if n.get("class_type") == "TextGenerate":
            n["inputs"].update(TEXT_SAMPLING, **{"sampling_mode.seed": int(seed)})
    return graph


WRITER_CLASSES = ("TextGenerate", "TextGenerateV2")


def _sampling_writers(graph: dict) -> list[dict]:
    """The text-model nodes of a run graph that sample ("sampling_mode": "on"): the prompt writer and, in Scribble with
    reference, its reference description. Fibo's writer takes the likeliest words ("off") and is not among them."""
    return [n for n in graph.values() if isinstance(n, dict) and n.get("class_type") in WRITER_CLASSES
            and n.get("inputs", {}).get("sampling_mode") == "on"]


def writer_samples(graph: dict) -> bool:
    """True when the graph's prompt writer samples, so its seed decides the words (the "Prompt writer seed" field)."""
    sampling = [id(n) for n in _sampling_writers(graph)]
    return any(id(graph[x]) in sampling for nid in prompt_writers(graph) for x in _upstream(graph, writer_end(graph, nid)))


def set_writer_seed(graph: dict, seed: int) -> dict:
    """Prompt writer seed (user 17.11., choice A): every sampling text model of the run graph writes with `seed`. The same seed,
    picture and request give the same prompt again, while the image seed changes. In place."""
    for n in _sampling_writers(graph):
        n["inputs"]["sampling_mode.seed"] = int(seed)
    return graph


_TEXT_CACHE: dict[str, tuple[int, int, str]] = {}      # path -> (mtime_ns, size, text)


def _cached_text(path: str | Path) -> str:
    """The file's text, read from disk only when it is new or changed (time or size; tempo plan P1, 24.11.: the window read
    the same workflow hundreds of times per function switch). Raises OSError like read_text."""
    p = Path(path)
    st = p.stat()
    key = str(p)
    hit = _TEXT_CACHE.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    text = p.read_text(encoding="utf-8")
    _TEXT_CACHE[key] = (st.st_mtime_ns, st.st_size, text)
    return text


def read_graph(path: str | Path) -> dict:
    """The JSON of a workflow file as a new dict (the caller may change it), without the checks of load_template."""
    return json.loads(_cached_text(path))


def load_template(path: str | Path) -> dict:
    data = read_graph(path)
    if "nodes" in data and "links" in data:
        raise ValueError(f"{Path(path).name}: this is a UI-format save. In ComfyUI use Workflow → Export (API).")
    if not all(isinstance(v, dict) and "class_type" in v for v in data.values()):
        raise ValueError(f"{Path(path).name}: this doesn't look like an API-format workflow.")
    return data


def resolve(path: str | Path) -> list[str]:
    """A normal workflow is itself; a `*.group.json` ({"workflows": [...]}) expands to several, run one after another."""
    p = Path(path)
    if p.name.lower().endswith(".group.json"):
        data = json.loads(p.read_text(encoding="utf-8"))
        names = data.get("workflows") if isinstance(data, dict) else None
        if not names:
            raise ValueError(f"{p.name}: a group file needs a non-empty \"workflows\" list.")
        return [str(p.parent / n) for n in names]
    return [str(p)]


def apply_template(graph: dict, p: GenParams, image_name: str | None, mask_name: str | None,
                   ref_name: "str | list[str] | None" = None, ref_first: bool = True) -> tuple[dict, str | None]:
    """Fill parameters into `pc:*` nodes. Returns (graph, output node id or None).

    A title may carry several tags (e.g. "pc:prompt pc:size" for one node that takes the prompt and the size).
    `pc:prompt` fills the field `pc_prompt_key` of its _meta names (MiniMax: "replace" of the StringReplace that puts the
    typed text into the writer's task prompt), else the node's `text` field, else its `prompt` field
    (TextGenerate, TextEncodeFibo2, ...).
    `pc:ref` is the slot for a reference image (a LoadImage feeding TextEncodeFibo2's `images.image_2`). The slot is
    always in the workflow; with no reference (`ref_name` None) the node and the links to it are dropped, so the run
    is exactly the one-image run. With a reference it becomes `image_1` and the picture `image_2` (reference_first).
    Several references (Multi Image Edit): `ref_name` is a list; slot n (`pc_slot` in the _meta of the nodes of one slot,
    1 when missing) gets the n-th name, the slots that stay empty are dropped (drop_ref_slot). The picture stays first.
    """
    g = json.loads(json.dumps(graph))  # deep copy
    refs = [ref_name] if isinstance(ref_name, str) else [r for r in (ref_name or []) if r]
    if len(refs) > ref_slot_count(g) and refs:
        raise ValueError(f"The workflow has room for {ref_slot_count(g)} reference image(s), {len(refs)} were given."
                         if ref_slot_count(g) else "The workflow has no reference slot (a LoadImage node titled pc:ref).")
    out_node = None
    seen = set()
    for nid, node in g.items():
        title = node.get("_meta", {}).get("title", "").strip().lower()
        tags = re.findall(r"pc:\s*([a-z]+)", title)
        if not tags:
            continue
        inp = node.setdefault("inputs", {})
        for tag in tags:
            seen.add(tag)
            if tag == "image":
                if image_name is not None:
                    inp["image"] = image_name
            elif tag == "mask":
                if mask_name is not None:
                    inp["image"] = mask_name
            elif tag == "prompt":
                key = str(node.get("_meta", {}).get("pc_prompt_key", "")) or next((k for k in ("text", "prompt") if k in inp), "prompt")
                inp[key] = with_image_tag(p.prompt.strip() and p.prompt or default_prompt(node) or p.prompt, node)
            elif tag == "negative":
                key = "text" if "text" in inp else "negative_prompt"
                if p.negative.strip():          # an empty box keeps the workflow's own negative text (MOSS has a ready-made one)
                    inp[key] = p.negative
            elif tag == "sampler":
                for k, v in (("seed", p.seed), ("noise_seed", p.seed), ("denoise", p.denoise)):
                    if k in inp and not isinstance(inp[k], list):
                        inp[k] = v
                if node.get("class_type") == "PrimitiveInt" and "value" in inp:   # a plain seed node (Flux 3 upscale, standard nodes)
                    inp["value"] = p.seed
            elif tag in ("latent", "size"):
                for k, v in (("width", p.width), ("height", p.height), ("batch_size", p.batch), ("amount", p.batch)):
                    if k in inp and not isinstance(inp[k], list):
                        inp[k] = v
                rkey = str(node.get("_meta", {}).get("pc_ratio_key", ""))
                if rkey and rkey in inp and not isinstance(inp[rkey], list):   # Ideogram's writer: "W:H" of the picture
                    inp[rkey] = ratio_text(p.width, p.height)
            elif tag == "clip":
                if p.clip and "clip_name" in inp:
                    inp["clip_name"] = p.clip
            elif tag == "checkpoint":       # SDXL (SX1) and Custom model: the file the user picked; empty keeps the workflow's own
                for k in ("ckpt_name", "unet_name"):
                    if p.checkpoint.strip() and k in inp:
                        inp[k] = p.checkpoint.strip()
            elif tag == "upscale":
                if "megapixels" in p.extra and "megapixels" in inp and not isinstance(inp["megapixels"], list):
                    inp["megapixels"] = round(float(p.extra["megapixels"]), 4)
            elif tag == "output":
                out_node = nid
            elif tag == "ref" and node.get("class_type") == "LoadImage":
                if 1 <= slot_of(node) <= len(refs):
                    inp["image"] = refs[slot_of(node) - 1]
    if image_name is not None and "image" not in seen:
        raise ValueError("The workflow has no LoadImage node titled pc:image.")
    if mask_name is not None and "mask" not in seen:
        raise ValueError("The workflow has no mask node titled pc:mask.")
    if refs and "ref" not in seen:
        raise ValueError("The workflow has no reference slot (a LoadImage node titled pc:ref).")
    if image_name is None and "image" in seen and not drop_empty_slot(g, "image", only_keys="images."):
        raise ValueError("The workflow has a pc:image node, but this mode sends no image.")
    if mask_name is None and "mask" in seen and not drop_empty_slot(g, "mask"):
        raise ValueError("The workflow has a pc:mask node, but this mode has no mask (selection).")
    drop_ref_slot(g, len(refs) + 1)     # the slots without a picture (all of them when there is no reference)
    if refs and ref_first and len(refs) == 1:
        reference_first(g)
    return g, out_node


def add_layout(graph: dict, box: tuple[int, int, int, int], canvas: tuple[int, int], desc: str = "") -> dict:
    """Flux 3 Klein: the box ``box`` = (x, y, width, height) in pixels of a canvas of ``canvas`` = (width, height) becomes
    <obj_1> of the prompt. Two core nodes are added in front of the prompt node(s) (titled pc:prompt, CLIPTextEncode): Create
    Bounding Boxes (the box as JSON through its ``bboxes`` input; ``editor_state`` has to be {"__value__": []}) and FLUX 3
    Image Layout Prompt, which appends the box table to the prompt text. Changes ``graph`` and returns it."""
    x, y, w, h = (int(v) for v in box)
    meta = {"type": "obj", "text": "", "desc": desc, "palette": []}
    boxes = json.dumps([{"x": x, "y": y, "width": w, "height": h, "metadata": meta}])
    for nid in [k for k, n in graph.items() if "pc:prompt" in n.get("_meta", {}).get("title", "").lower()
                and n.get("class_type") == "CLIPTextEncode" and "text" in n.get("inputs", {})]:
        top = max((int(k) for k in graph if str(k).isdigit()), default=0)
        bb, lay = str(top + 1), str(top + 2)
        graph[bb] = {"class_type": "CreateBoundingBoxes", "_meta": {"title": "Box (the selection)"},
                     "inputs": {"width": int(canvas[0]), "height": int(canvas[1]), "editor_state": {"__value__": []}, "bboxes": boxes}}
        graph[lay] = {"class_type": "Flux3LayoutPrompt", "_meta": {"title": "Layout prompt"},
                      "inputs": {"prompt": graph[nid]["inputs"]["text"], "element": [bb, 2]}}
        graph[nid]["inputs"]["text"] = [lay, 0]
    return graph


def add_box_layout(graph: dict, layout: dict, builder: str, compact: bool = True) -> bool:
    """Layout to Image (LB1, user 30.11.): the KJNodes prompt builder `builder` (MossImagePromptBuilderKJ) goes in front of
    the text encoder of the main sampler's positive input. It gets the typed prompt as the description of the whole picture,
    the boxes as text (`elements_data`, pccomfy/layout.py) and the size of the empty latent (the boxes are placed in its
    pixels); its prompt replaces the encoder's text. Nothing else of the graph changes (user 30.11.: 8A). `compact` False: the
    builder writes indented JSON (Output ▾, user 1.12. evening). Flux 3 Klein (LB2b): Flux3PromptBuilderKJ with its own
    inputs and box ids (layout.flux3_boxes). Changes `graph`;
    False when the graph has no such encoder or latent (the caller stops the run)."""
    from . import layout as _layout
    own = [k for k, n in graph.items() if isinstance(n, dict) and n.get("class_type") == builder]
    if own:      # Ideogram 4 (LB3): the builder is the graph's own JSON prompt; only the boxes go in (width/height: pc:size)
        graph[own[-1]]["inputs"]["elements_data"] = _layout.elements_data(_layout.clean(layout))
        if "output_format" in graph[own[-1]]["inputs"]:
            graph[own[-1]]["inputs"]["output_format"] = "compact" if compact else "pretty"
        return True
    nid = main_sampler(graph)
    if nid is None:
        return False
    ins = graph[nid].get("inputs", {})
    pos, lat = ins.get("positive"), ins.get("latent_image")
    enc = graph.get(str(pos[0])) if isinstance(pos, list) and pos else None
    latent = graph.get(str(lat[0])) if isinstance(lat, list) and lat else None
    if not enc or "text" not in enc.get("inputs", {}) or not latent:
        return False
    w, h = latent.get("inputs", {}).get("width"), latent.get("inputs", {}).get("height")
    if not isinstance(w, int) or not isinstance(h, int):
        return False
    lay = _layout.clean(layout)
    top = max((int(k) for k in graph if str(k).isdigit()), default=0)
    new = str(top + 1)
    if builder == _layout.FLUX3_BUILDER:
        # Flux 3 Klein (LB2b, probe LB2a variant A): the scene text and the box table straight into the text encoder; the
        # writer stays off (Layout to Image has no Enhance row), no tags, no colours, no output format
        graph[new] = {"class_type": builder, "_meta": {"title": "Layout prompt (KJNodes FLUX.3)"},
                      "inputs": {"width": w, "height": h, "prompt": enc["inputs"]["text"],
                                 "elements_data": _layout.flux3_elements(lay), "bg_brightness": 25,
                                 "import_mode": "when empty"}}
        enc["inputs"]["text"] = [new, 0]
        return True
    graph[new] = {"class_type": builder, "_meta": {"title": "Layout prompt (KJNodes)"},
                  "inputs": {"width": w, "height": h, "prompt": enc["inputs"]["text"], "meta": lay["meta"],
                             "canvas": _layout.BUILDER_CANVAS, "elements_data": _layout.elements_data(lay), "style_palette_data": "[]",
                             "bg_brightness": 25, "import_mode": "when empty",
                             "output_format": "compact" if compact else "pretty"}}
    enc["inputs"]["text"] = [new, 0]
    return True


def ratio_text(width: int, height: int) -> str:
    """The picture's aspect ratio as "W:H" in its smallest whole numbers (1024 x 768 -> "4:3"); "1:1" for a missing size.
    Ideogram's writer copies it into the JSON (aspect_ratio) and places its boxes for it (user 1.12., C1b)."""
    import math
    try:
        w, h = int(width), int(height)
    except (TypeError, ValueError):
        return "1:1"
    if w <= 0 or h <= 0:
        return "1:1"
    d = math.gcd(w, h)
    return f"{w // d}:{h // d}"


def has_upscale_slot(graph: dict) -> bool:
    """True when the workflow can enlarge or refine a picture (a node titled pc:upscale sets the result's size)."""
    return any("upscale" in _tags(n) for n in graph.values() if isinstance(n, dict))


def default_prompt(node: dict) -> str:
    """What a pc:prompt node asks for when nothing is typed: the `pc_default_prompt` field in its _meta (the Flux 2
    Klein upscale: a description of a clean photo). Empty = the workflow has none."""
    return str(node.get("_meta", {}).get("pc_default_prompt", "")).strip()


def size_multiple(graph: dict) -> int:
    """The multiple the picture sent to the model must be a multiple of: `pc_size_multiple` in the _meta of a node
    (Qwen Image 2.1 keeps reference images at multiples of 32; any other size shifts the edit). Default 16."""
    vals = [int(n.get("_meta", {}).get("pc_size_multiple", 0) or 0) for n in graph.values() if isinstance(n, dict)]
    return max([16] + vals)


def image_tag(node: dict) -> str:
    """How the model names the picture in its prompt ("<image1>", "<ref_image_0>"): the `pc_image_tag` field in the
    _meta of the pc:prompt node. Empty = the model needs none (Fibo)."""
    return str(node.get("_meta", {}).get("pc_image_tag", "")).strip()


def with_image_tag(prompt: str, node: dict) -> str:
    """The prompt with the picture's tag in front. Left alone when the workflow names no tag, when there is no text,
    or when the text already mentions the tag (typed by hand)."""
    tag, text = image_tag(node), prompt.strip()
    if not tag or not text or tag.lower() in text.lower():
        return prompt
    return f"{tag} {text}"


def tagged_for_writer_off(graph: dict, prompt: str) -> str:
    """Prompt writer off: the typed text goes straight into the model's conditioning node, which has no pc_image_tag of its
    own. A prompt writer node (the pc:prompt text model, e.g. MiniMax' StringReplace) may carry `pc_image_tag`; the text gets
    that tag in front here, as with_image_tag does for a plain text encoder."""
    for nid in prompt_writers(graph):
        if image_tag(graph[nid]):
            return with_image_tag(prompt, graph[nid])
    return prompt


def has_ref_slot(graph: dict) -> bool:
    """True when the workflow has a reference-image slot (a node titled pc:ref)."""
    return any("ref" in _tags(n) for n in graph.values() if isinstance(n, dict))


def reference_first(graph: dict) -> None:
    """Fibo 2 Edit composes best with the subject first and the scene second ("Place the subject from <image_1> into
    <image_2>", Bria's own example): with the scene first the model redraws the reference as the result and ignores
    the scene. A node that takes both the picture (pc:image) and the reference (pc:ref) gets them swapped."""
    pic = {nid for nid, n in graph.items() if "image" in _tags(n)}
    ref = {nid for nid, n in graph.items() if "ref" in _tags(n)}
    for n in graph.values():
        inp = n.get("inputs", {})
        a = [k for k, v in inp.items() if isinstance(v, list) and v and str(v[0]) in pic]
        b = [k for k, v in inp.items() if isinstance(v, list) and v and str(v[0]) in ref]
        if len(a) == 1 and len(b) == 1:
            inp[a[0]], inp[b[0]] = inp[b[0]], inp[a[0]]


def drop_empty_slot(graph: dict, tag: str, only_keys: str = "") -> bool:
    """A slot (pc:image / pc:mask) this mode cannot fill: remove its nodes and the inputs linked to them, but only when
    that is harmless: nothing links to the mask at all (Fibo loads it and ignores it), and the picture is only linked
    into optional inputs starting with `only_keys` (Fibo's `images.image_N`, which may stay empty). False = untouched."""
    ids = {nid for nid, n in graph.items() if tag in _tags(n)}
    uses = [(nid, k) for nid, n in graph.items() if nid not in ids
            for k, v in n.get("inputs", {}).items() if isinstance(v, list) and v and str(v[0]) in ids]
    if any(not (only_keys and k.startswith(only_keys)) for _, k in uses):
        return False
    for nid in ids:
        del graph[nid]
    for nid, k in uses:
        del graph[nid]["inputs"][k]
    return True


def slot_of(node: dict) -> int:
    """The reference slot a node belongs to: `pc_slot` in its _meta (every node of one slot carries it, e.g. the
    LoadImage and the ReferenceLatent nodes behind it), else 1 for a node titled pc:ref, else 0 (no slot)."""
    meta = node.get("_meta", {}) if isinstance(node, dict) else {}
    if "pc_slot" in meta:
        return int(meta["pc_slot"])
    return 1 if "ref" in _tags(node) else 0


def ref_slot_count(graph: dict) -> int:
    """How many reference images the workflow takes (the number of different slots)."""
    return len({slot_of(n) for n in graph.values() if isinstance(n, dict) and slot_of(n) > 0})


def drop_ref_slot(graph: dict, from_slot: int = 1) -> None:
    """Remove the nodes of the reference slots `from_slot` and up, and every input that was linked to them (in place).
    A removed node with `pc_pass` in its _meta (the name of one of its inputs, e.g. a ReferenceLatent's "conditioning")
    is passed through: whatever linked to it links to that input's source instead, so a chain stays closed."""
    ids = {nid for nid, n in graph.items() if isinstance(n, dict) and slot_of(n) >= from_slot > 0}
    gone = {nid: graph[nid] for nid in ids}

    def resolve(v):
        while isinstance(v, list) and v and str(v[0]) in gone:
            node = gone[str(v[0])]
            key = node.get("_meta", {}).get("pc_pass")
            v = node.get("inputs", {}).get(key) if key else None
        return v

    for nid in ids:
        del graph[nid]
    for n in graph.values():
        inp = n.get("inputs", {})
        for k in [k for k, v in inp.items() if isinstance(v, list) and v and str(v[0]) in gone]:
            v = resolve(inp[k])
            if v is None:
                del inp[k]
            else:
                inp[k] = v


TEXT_ENCODERS = ("TextEncode", "CLIPTextEncode", "AUSBOSS_NODES_Text",
                 "Ideogram4PromptBuilderKJ",   # plain text holders: not a text model (Ideogram 4: the JSON builder, LB3)
                 "MiniMaxH3ImageConditioning")   # MiniMax Expand takes the prompt there directly (no writer, user 4.12.)


def _tags(node: dict) -> list[str]:
    return re.findall(r"pc:\s*([a-z]+)", node.get("_meta", {}).get("title", "").lower())


def prompt_writers(graph: dict) -> list[str]:
    """Ids of the text-model nodes that write the prompt: pc:prompt nodes that are not a plain text encoder."""
    return [nid for nid, n in graph.items()
            if "prompt" in _tags(n) and not n.get("class_type", "").startswith(TEXT_ENCODERS)]


def _upstream(graph: dict, nid: str) -> set[str]:
    """The node and every node it reads from, directly or further up."""
    seen: set[str] = set()
    todo = [str(nid)]
    while todo:
        cur = todo.pop()
        if cur in seen or cur not in graph:
            continue
        seen.add(cur)
        for v in graph[cur].get("inputs", {}).values():
            if isinstance(v, list) and v and isinstance(v[0], (str, int)):
                todo.append(str(v[0]))
    return seen


def writer_end(graph: dict, nid: str) -> str:
    """The node whose output is the written prompt: `pc_prompt_out` in the writer's _meta, else the writer itself.
    MiniMax H3 Image writes in three nodes: the pc:prompt node is a StringReplace that puts the typed text into the
    official task prompt, a TextGenerateV2 writes JSON, and a JsonExtractString (the end) takes "expanded_caption" out."""
    end = str(graph.get(str(nid), {}).get("_meta", {}).get("pc_prompt_out", "") or nid)
    return end if end in graph else str(nid)


def writer_chain(graph: dict) -> set[str]:
    """Every node between a prompt writer and its end (both included): the nodes that drop out when the writer is off."""
    out: set[str] = set()
    for w in (str(x) for x in prompt_writers(graph)):
        end = writer_end(graph, w)
        out |= {n for n in _upstream(graph, end) if w in _upstream(graph, n)}
    return out


def bypass_prompt_writer(graph: dict, prompt: str) -> dict:
    """Prompt enhancement off: whatever consumed the text model's output gets the typed prompt itself.

    The text model (with the nodes up to its end, `writer_end`), the pc:vgl preview and (because ComfyUI only runs what
    an output needs) everything that only fed the text model drop out of the run. Graphs without a text model are
    returned unchanged.
    """
    g = json.loads(json.dumps(graph))
    chain = writer_chain(g)
    if not chain:
        return g

    def uses_writer(node):
        return any(isinstance(v, list) and v and str(v[0]) in chain for v in node.get("inputs", {}).values())

    for nid in [nid for nid, n in g.items() if nid not in chain and "vgl" in _tags(n) and uses_writer(n)]:
        del g[nid]
    for nid, n in g.items():
        if nid in chain:
            continue
        inp = n.get("inputs", {})
        for k, v in inp.items():
            if isinstance(v, list) and v and str(v[0]) in chain:
                inp[k] = prompt
    for w in chain:
        g.pop(w, None)
    return g


def writer_key(graph: dict, hashes: dict | None = None) -> str:
    """The key of what the prompt writer will write (user 20.11.): a hash of every node the writer's end reads from (typed
    request, text model file, seed, settings), a loaded picture by its content (`hashes`: uploaded name -> sha256) instead of
    its name. "" when the graph has no writer, more than one, or its pc:vgl preview does not show the writer's end directly
    (Reference at scribble appends a sentence behind it): then nothing is kept."""
    import hashlib
    writers = [str(x) for x in prompt_writers(graph)]
    if len(writers) != 1:
        return ""
    end = writer_end(graph, writers[0])
    vgl = [n for n in graph.values() if isinstance(n, dict) and "vgl" in _tags(n)]
    if not vgl or any([str(v[0]) for v in n.get("inputs", {}).values() if isinstance(v, list) and v] != [end] for n in vgl):
        return ""
    hashes = hashes or {}
    part = {}
    for nid in sorted(_upstream(graph, end)):
        n = graph[nid]
        inp = dict(n.get("inputs", {}))
        if n.get("class_type") == "LoadImage" and isinstance(inp.get("image"), str):
            inp["image"] = hashes.get(inp["image"], inp["image"])
        part[nid] = [n.get("class_type"), inp]
    return hashlib.sha256(json.dumps([end, part], sort_keys=True, default=str).encode("utf-8")).hexdigest()


def run_key(graph: dict, hashes: dict | None = None) -> str:
    """The key of a whole run (G30, user 4.12.): a hash of the graph as ComfyUI gets it, every uploaded picture by its
    content (`hashes`: uploaded name -> sha256) instead of its name, which changes each run. Two runs with the same key
    give the same picture."""
    import hashlib
    hashes = hashes or {}
    part = {}
    for nid, n in graph.items():
        if not isinstance(n, dict):
            continue
        inp = {k: (hashes.get(v, v) if isinstance(v, str) else v) for k, v in dict(n.get("inputs", {})).items()}
        part[str(nid)] = [n.get("class_type"), inp]
    return hashlib.sha256(json.dumps(part, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def use_written(graph: dict, text: str) -> dict:
    """The prompt the writer wrote before for the same key (writer_key): every node that read the writer's end gets the text
    itself, the writer and its preview drop out of the run (as with the writer off). Returns a new graph."""
    return bypass_prompt_writer(graph, text)


def append_to_writer(graph: dict, text: str) -> dict:
    """Reference at scribble (user 15.11.): `text` is appended to what the prompt writer wrote, through ComfyUI's
    StringConcatenate behind the writer's end (the way of the round, tests/live_ref_scribble.py `tagged`). Everything that read
    the writer's text reads the joined text, the pc:vgl preview too (the history then holds what was really sent). In place."""
    for w in [str(x) for x in prompt_writers(graph)]:
        end = writer_end(graph, w)
        cat = str(max((int(k) for k in graph if str(k).isdigit()), default=0) + 1)
        users = [(n, k) for n in graph.values() if isinstance(n, dict)
                 for k, v in n.get("inputs", {}).items() if isinstance(v, list) and len(v) == 2 and str(v[0]) == end and v[1] == 0]
        graph[cat] = {"class_type": "StringConcatenate", "_meta": {"title": "Written prompt + reference sentence"},
                      "inputs": {"string_a": [end, 0], "string_b": text, "delimiter": " "}}
        for n, k in users:
            n["inputs"][k] = [cat, 0]
    return graph


FALLBACK_MARK = "<<PXC-TYPED-REQUEST>>"


def add_empty_fallback(graph: dict) -> dict:
    """Qwen's Sketch writer (user 16.11. evening, way A): when the text model writes nothing (its thinking used up
    max_length in writer round 3), the typed request goes to the image model instead. For every writer whose _meta has
    `pc_empty_fallback` and whose request is plain text: three ComfyUI core nodes behind its end, "written <<mark>> typed"
    (StringConcatenate), then RegexReplace drops a leading mark (written text empty: the typed text stays) and a second one
    drops the mark with everything after it (written text there). The last one becomes the writer's end (`pc_prompt_out`),
    so append_to_writer, the pc:vgl preview and the LLM switch follow it. Call it before describe_reference. In place."""
    for w in [str(x) for x in prompt_writers(graph)]:
        node = graph[w]
        meta = node.setdefault("_meta", {})
        request = node.get("inputs", {}).get("prompt")
        if not meta.get("pc_empty_fallback") or not isinstance(request, str) or not request.strip():
            continue
        end = writer_end(graph, w)
        top = max((int(k) for k in graph if str(k).isdigit()), default=0)
        cat, empty, keep = str(top + 1), str(top + 2), str(top + 3)
        users = [(n, k) for n in graph.values() if isinstance(n, dict)
                 for k, v in n.get("inputs", {}).items() if isinstance(v, list) and len(v) == 2 and str(v[0]) == end and v[1] == 0]
        graph[cat] = {"class_type": "StringConcatenate", "_meta": {"title": "Written prompt + typed request"},
                      "inputs": {"string_a": [end, 0], "string_b": request, "delimiter": FALLBACK_MARK}}
        graph[empty] = {"class_type": "RegexReplace", "_meta": {"title": "Nothing written: the typed request"},
                        "inputs": {"string": [cat, 0], "regex_pattern": r"^\s*" + re.escape(FALLBACK_MARK), "replace": "",
                                   "case_insensitive": False, "multiline": False, "dotall": True, "count": 1}}
        graph[keep] = {"class_type": "RegexReplace", "_meta": {"title": "Written: without the typed request"},
                       "inputs": {"string": [empty, 0], "regex_pattern": r"\s*" + re.escape(FALLBACK_MARK) + r".*$",
                                  "replace": "", "case_insensitive": False, "multiline": False, "dotall": True, "count": 1}}
        for n, k in users:
            n["inputs"][k] = [keep, 0]
        meta["pc_prompt_out"] = keep
    return graph


def set_sketch_inputs(graph: dict) -> dict:
    """Sketch to image (not Scribble on photo): the writer inputs in `pc_sketch_inputs` of its _meta (Qwen: thinking on,
    max_length 8192; user 16.11. evening). In place."""
    for w in [str(x) for x in prompt_writers(graph)]:
        for k, v in (graph[w].get("_meta", {}).get("pc_sketch_inputs") or {}).items():
            graph[w].setdefault("inputs", {})[k] = v
    return graph


REF_DESCRIBE_SYSTEM = (
    "You describe the main object of a reference picture for an image editing model. Write two or three plain English "
    "sentences about how it looks: what it is, its shape, colours, materials and patterns, any printed text or logo, and for a "
    "person or animal the face, hair or fur, build and clothing. Describe only that object, not the background or the "
    "lighting. Leave out its pose, posture and where it looks or stands: the edit decides those. No lead-in, no guesses.")
# (the pose sentence: window test 15.11., Qwen took the standing pose of the reference instead of the scribble's)


def describe_reference(graph: dict, ref_id: str, name: str) -> dict:
    """Reference at scribble (user 15.11., choice "A: Referenz beschreiben"): the prompt writer does not see the reference
    and made up a look of its own (window test: a "dark navy" book for a white one). The same text model first describes the
    object in the reference picture (a second TextGenerate on node `ref_id`), and the writer gets its request plus that
    description through ComfyUI's StringConcatenate. Writers whose request is not plain text are left alone. In place."""
    for w in [str(x) for x in prompt_writers(graph)]:
        node = graph[w]
        request = node.get("inputs", {}).get("prompt")
        if node.get("class_type") != "TextGenerate" or not isinstance(request, str):
            continue
        top = max((int(k) for k in graph if str(k).isdigit()), default=0)
        sysid, gen, cat = str(top + 1), str(top + 2), str(top + 3)
        graph[sysid] = {"class_type": "PrimitiveStringMultiline", "_meta": {"title": "Text (System prompt, reference)"},
                        "inputs": {"value": REF_DESCRIBE_SYSTEM}}
        inputs = json.loads(json.dumps(node["inputs"]))
        inputs.update({"system_prompt": [sysid, 0], "prompt": f"Describe the {name} in this picture.",
                       "image": [str(ref_id), 0], "max_length": 512, "thinking": False})
        graph[gen] = {"class_type": "TextGenerate", "_meta": {"title": "Reference description (text model)"}, "inputs": inputs}
        graph[cat] = {"class_type": "StringConcatenate", "_meta": {"title": "Request + reference description"},
                      "inputs": {"string_a": request, "string_b": [gen, 0],
                                 "delimiter": f" The {name} in the reference picture looks like this: "}}
        node["inputs"]["prompt"] = [cat, 0]
    return graph


def lora_switches(graph: dict) -> list[str]:
    """Ids of the nodes titled pc:lora: speed (turbo) LoRAs the window can switch off."""
    return [nid for nid, n in graph.items() if isinstance(n, dict) and "lora" in _tags(n)]


def bypass_lora(graph: dict) -> dict:
    """Turbo LoRA off: the pc:lora loaders drop out of the graph (whatever read their model gets the model they were
    given) and every pc:sampler takes the values its `pc_no_lora` field lists (e.g. 25 steps instead of 10).
    Graphs without a pc:lora node are returned unchanged."""
    g = json.loads(json.dumps(graph))
    loras = {str(i) for i in lora_switches(g)}
    if not loras:
        return g

    def source(nid: str):
        link = g[nid].get("inputs", {}).get("model")
        while isinstance(link, list) and link and str(link[0]) in loras:   # two LoRAs in a row
            link = g[str(link[0])].get("inputs", {}).get("model")
        return link

    for n in g.values():
        for k, v in n.get("inputs", {}).items():
            if isinstance(v, list) and v and str(v[0]) in loras:
                n["inputs"][k] = source(str(v[0]))
    for nid in loras:
        del g[nid]
    for n in g.values():
        if "sampler" in _tags(n):
            inp = n.get("inputs", {})
            for k, v in (n.get("_meta", {}).get("pc_no_lora") or {}).items():
                if k in inp and not isinstance(inp[k], list):
                    inp[k] = v
    return g


SAMPLING_NODES = ("KSampler", "KSamplerAdvanced", "CFGGuider", "DualCFGGuider", "SamplerCustom", "BasicGuider")


def _model_root(g: dict, link) -> str:
    """Title of the loader a model link starts from (follows LoRA / patch nodes upstream)."""
    seen = 0
    while isinstance(link, list) and link and str(link[0]) in g and seen < 40:
        node = g[str(link[0])]
        nxt = node.get("inputs", {}).get("model")
        if not isinstance(nxt, list):
            return str(node.get("_meta", {}).get("title", ""))
        link, seen = nxt, seen + 1
    return ""


def add_loras(graph: dict, loras: list) -> dict:
    """Extra LoRAs the user picked: [(file name, strength), ...] are chained in front of every sampler / guider that
    takes a model - except one fed by a helper model (a loader titled SeedVR2). A copy is returned."""
    g = json.loads(json.dumps(graph))
    loras = [(str(n), float(st)) for n, st in loras or [] if n]
    if not loras:
        return g
    sinks = [(nid, n) for nid, n in g.items() if isinstance(n, dict) and n.get("class_type") in SAMPLING_NODES
             and isinstance(n.get("inputs", {}).get("model"), list) and "seedvr" not in _model_root(g, n["inputs"]["model"]).lower()]
    made: dict[tuple, list] = {}
    for nid, n in sinks:
        src = n["inputs"]["model"]
        key = (str(src[0]), src[1])
        if key not in made:
            link = list(src)
            for i, (name, st) in enumerate(loras):
                new = f"pcx{len(g)}_{i}"
                while new in g:
                    new += "_"
                g[new] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": name, "strength_model": round(st, 3), "model": link},
                          "_meta": {"title": f"Extra LoRA {name}"}}
                link = [new, 0]
            made[key] = link
        n["inputs"]["model"] = made[key]
    return g


# ---------- SDXL: any SDXL checkpoint, Text to image (SX1, user 30.11.; docs/plan/sdxl-varianten.md) ----------
# workflows/sdxl-t2i.json: CheckpointLoaderSimple (pc:checkpoint) -> CLIPSetLastLayer (clip skip) and ModelSamplingDiscrete
# (v-prediction) -> CLIPTextEncode pc:prompt / pc:negative -> EmptyLatentImage pc:latent -> KSampler pc:sampler -> VAEDecode
# -> pc:output; core nodes only. The nodes fill_sdxl changes carry `pc_sdxl` in their _meta (checkpoint, clip_skip, prediction).
SDXL_SIZES = ((1024, 1024), (1152, 896), (896, 1152), (1216, 832), (832, 1216), (1344, 768), (768, 1344), (1536, 640),
              (640, 1536))      # the sizes SDXL was trained on (note of the official ComfyUI example)
SDXL_PREDICTIONS = ("auto", "v-prediction")     # auto: ComfyUI reads the file's marks (v_pred, ztsnr); v-prediction: forced
CLIP_SKIP_MIN, CLIP_SKIP_OFF = -24, -1           # CLIPSetLastLayer's range; -1 = off (fill_sdxl drops the node)


def _sdxl_node(graph: dict, role: str) -> str | None:
    """Id of the node whose _meta says `pc_sdxl: role` (None when the graph has none)."""
    return next((nid for nid, n in graph.items() if isinstance(n, dict) and n.get("_meta", {}).get("pc_sdxl") == role), None)


def is_sdxl(graph: dict) -> bool:
    """True for a graph built like workflows/sdxl-t2i.json (its checkpoint loader is marked `pc_sdxl: checkpoint`)."""
    return _sdxl_node(graph, "checkpoint") is not None


def clip_skip_value(value) -> int:
    """A clip skip as CLIPSetLastLayer takes it: a whole number from -24 to -1; anything else (or a positive "2" as other
    programs write it) becomes the matching negative value, a broken one -1 (off)."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return CLIP_SKIP_OFF
    if v > 0:
        v = -v                   # "Clip skip 2" elsewhere = -2 here
    return max(CLIP_SKIP_MIN, min(CLIP_SKIP_OFF, v)) if v else CLIP_SKIP_OFF


def _relink(graph: dict, old: list, new: list, skip: set = frozenset()) -> None:
    """Every input that reads output `old` ([id, slot]) reads `new` instead (nodes in `skip` keep theirs)."""
    for nid, n in graph.items():
        if nid in skip or not isinstance(n, dict):
            continue
        for k, v in n.get("inputs", {}).items():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(old[0]) and v[1] == old[1]:
                n["inputs"][k] = list(new)


def fill_sdxl(graph: dict, clip_skip=CLIP_SKIP_OFF, prediction: str = "auto", loras=(), zsnr: bool = False,
              rescale: float = 0.0) -> dict:
    """The SDXL graph with the settings of one checkpoint (a copy; the checkpoint name itself goes in through pc:checkpoint):
    `clip_skip` into CLIPSetLastLayer (-1 = off drops the node: SDXL's own penultimate layer), `prediction` "auto" drops ModelSamplingDiscrete (ComfyUI decides from the file) and
    "v-prediction" keeps it (v_prediction, `zsnr`), `loras` [(file, strength), ...] become a LoraLoader chain (model and
    CLIP, as SDXL LoRAs want) right behind the checkpoint, `rescale` > 0 puts a RescaleCFG node (core) right before the
    sampler (the v-prediction preset, SX8). A graph that is no SDXL graph comes back unchanged."""
    g = json.loads(json.dumps(graph))
    ckpt = _sdxl_node(g, "checkpoint")
    if ckpt is None:
        return g
    skip = _sdxl_node(g, "clip_skip")
    if skip is not None:
        value = clip_skip_value(clip_skip)
        if value == CLIP_SKIP_OFF:
            # off: out of the graph. CLIPSetLastLayer -1 is no "off" on SDXL: it moves both text encoders to their last
            # layer, while SDXL reads the one before it (ComfyUI's default without the node). Anime checkpoints gave
            # colour blobs with -1 (sdxl-fix, 3.12.; docs/plan/sdxl-varianten.md)
            _relink(g, [skip, 0], g[skip]["inputs"]["clip"])
            del g[skip]
        else:
            g[skip]["inputs"]["stop_at_clip_layer"] = value
    pred = _sdxl_node(g, "prediction")
    if pred is not None:
        if prediction in ("v-prediction", "v_prediction"):
            g[pred]["inputs"].update(sampling="v_prediction", zsnr=bool(zsnr))
        else:                    # auto (and anything unknown): out of the graph, its readers take the model it was given
            _relink(g, [pred, 0], g[pred]["inputs"]["model"])
            del g[pred]
    rows = [(str(n), float(st)) for n, st in (loras or ()) if n]
    if rows:
        # the text encoder: the checkpoint's own, or a separate loader (Custom model, an SD 1.5 model file; pc_custom: clip)
        sep = next((nid for nid, n in g.items() if isinstance(n, dict) and n.get("_meta", {}).get("pc_custom") == "clip"), None)
        clip_src = [sep, 0] if sep is not None else [ckpt, 1]
        model, clip, made = [ckpt, 0], list(clip_src), set()
        for i, (name, st) in enumerate(rows):
            nid = f"pcsdxl_lora_{i}"
            while nid in g:
                nid += "_"
            g[nid] = {"class_type": "LoraLoader", "inputs": {"lora_name": name, "strength_model": round(st, 3),
                                                              "strength_clip": round(st, 3), "model": model, "clip": clip},
                      "_meta": {"title": f"Extra LoRA {name}"}}
            made.add(nid)
            model, clip = [nid, 0], [nid, 1]
        _relink(g, [ckpt, 0], model, made)
        _relink(g, clip_src, clip, made)
    ks = main_sampler(g)
    if rescale and float(rescale) > 0 and ks is not None:
        nid = "pcsdxl_rescale"
        while nid in g:
            nid += "_"
        g[nid] = {"class_type": "RescaleCFG", "inputs": {"model": g[ks]["inputs"]["model"], "multiplier": round(float(rescale), 3)},
                  "_meta": {"title": "RescaleCFG"}}
        g[ks]["inputs"]["model"] = [nid, 0]
    return g


# Hires fix (SD 1.5 / SDXL Text to image, user 9.12.): the picture is drawn at the trained size, made larger by the factor and
# drawn a second time at a low denoise. Two ways, compared in tests/live_hires_probe.py before one is chosen: "pixel" (VAE
# decode, Lanczos, VAE encode) and "latent" (LatentUpscaleBy). Core nodes only.
HIRES_FACTORS = (1.5, 2.0)
HIRES_METHODS = ("pixel", "latent", "model")
HIRES_DENOISE = 0.5          # user 9.12. (with 4x-UltraSharp)
# "model": an upscale model instead of Lanczos (user 9.12.: "upscale weg mit 4x ultra sharp ... testen"), then Lanczos down to
# the factor; the model enlarges by HIRES_MODEL_SCALE
HIRES_MODEL, HIRES_MODEL_SCALE = "4x-UltraSharpV2.safetensors", 4


def add_hires(graph: dict, factor: float, denoise: float = HIRES_DENOISE, method: str = "pixel",
              upscale_model: str = HIRES_MODEL, model_scale: float = HIRES_MODEL_SCALE) -> bool:
    """A second sampler behind the main one, on its result made `factor` times larger (in place, after apply_template, so
    it copies the filled seed, steps, CFG, sampler and scheduler). The decoder that read the first result reads the second.
    False when the graph has no main KSampler or no decoder behind it (nothing changed)."""
    ks = main_sampler(graph)
    if ks is None or graph[ks].get("class_type") != "KSampler" or float(factor) <= 1.0:
        return False
    dec = next((nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == "VAEDecode"
                and n.get("inputs", {}).get("samples") == [ks, 0]), None)
    if dec is None:
        return False
    vae = list(graph[dec]["inputs"]["vae"])

    def new_id(base: str) -> str:
        nid = base
        while nid in graph:
            nid += "_"
        return nid

    scale = round(float(factor), 3)
    if method == "latent":
        up = new_id("pchires_upscale")
        graph[up] = {"class_type": "LatentUpscaleBy", "inputs": {"upscale_method": "nearest-exact", "scale_by": scale,
                                                                  "samples": [ks, 0]},
                     "_meta": {"title": "Hires fix: latent larger"}}
        start = [up, 0]
    else:
        first, up, enc = new_id("pchires_decode"), new_id("pchires_upscale"), new_id("pchires_encode")
        graph[first] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": vae},
                        "_meta": {"title": "Hires fix: first picture"}}
        image, by = [first, 0], scale
        if method == "model":        # the upscale model makes it model_scale times larger, Lanczos brings it to the factor
            loader, big = new_id("pchires_model"), new_id("pchires_model_up")
            graph[loader] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": upscale_model},
                             "_meta": {"title": "Hires fix: upscale model"}}
            graph[big] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": [loader, 0], "image": image},
                          "_meta": {"title": "Hires fix: upscale model larger"}}
            image, by = [big, 0], round(float(factor) / float(model_scale), 4)
        graph[up] = {"class_type": "ImageScaleBy", "inputs": {"upscale_method": "lanczos", "scale_by": by, "image": image},
                     "_meta": {"title": "Hires fix: larger"}}
        graph[enc] = {"class_type": "VAEEncode", "inputs": {"pixels": [up, 0], "vae": vae},
                      "_meta": {"title": "Hires fix: back to latent"}}
        start = [enc, 0]
    second = new_id("pchires_sampler")
    inputs = dict(graph[ks]["inputs"])
    inputs.update(latent_image=start, denoise=round(max(0.05, min(1.0, float(denoise))), 3))
    graph[second] = {"class_type": "KSampler", "inputs": inputs, "_meta": {"title": "Hires fix: second pass"}}
    graph[dec]["inputs"]["samples"] = [second, 0]
    return True


def size_list(graph: dict) -> list[tuple[int, int]]:
    """The sizes a workflow draws at (`pc_sizes` in a node's _meta, e.g. SDXL's list); [] = any size."""
    for n in graph.values():
        raw = n.get("_meta", {}).get("pc_sizes") if isinstance(n, dict) else None
        if isinstance(raw, list):
            out = [(int(w), int(h)) for w, h in (x for x in raw if isinstance(x, (list, tuple)) and len(x) == 2)]
            if out:
                return out
    return []


def snap_size(width: int, height: int, sizes) -> tuple[int, int]:
    """The size of `sizes` whose shape is nearest to width × height (the aspect ratio, compared as a logarithm, so 2:1 and
    1:2 are equally far from 1:1); `sizes` empty: the size itself."""
    sizes = list(sizes)
    if not sizes or width <= 0 or height <= 0:
        return int(width), int(height)
    want = math.log(width / height)
    return min(sizes, key=lambda s: (abs(math.log(s[0] / s[1]) - want), -s[0] * s[1]))


def writer_model(graph: dict) -> str:
    """Which text model writes the prompt: `pc_llm_tip` of the writer node, else the file name of the text model it reads
    (the clip loader it is wired to, or a model name set on the node itself). "" = no text model in the workflow."""
    for nid in prompt_writers(graph):
        node = graph[nid]
        tip = str(node.get("_meta", {}).get("pc_llm_tip", "")).strip()
        if tip:
            return tip
        inp = node.get("inputs", {})
        link = inp.get("clip")
        if isinstance(link, list) and link and str(link[0]) in graph:
            name = graph[str(link[0])].get("inputs", {}).get("clip_name")
            if isinstance(name, str):
                return name
        for k in ("model", "model_name", "clip_name", "llm"):
            if isinstance(inp.get(k), str):
                return inp[k]
    return ""


def writer_name(graph: dict) -> str:
    """The short name of the text model that writes the prompt, for the checkbox ("LLM prompt enhancement (Qwen 3.5 9B)"):
    `pc_llm_name` of the writer node, else the model's file name without its extension. "" = no text model."""
    for nid in prompt_writers(graph):
        name = str(graph[nid].get("_meta", {}).get("pc_llm_name", "")).strip()
        if name:
            return name
    raw = writer_model(graph)
    if not raw or " " in raw.strip():     # a sentence (pc_llm_tip) is not a name
        return ""
    return re.sub(r"\.(safetensors|gguf)$", "", raw.strip())


def main_sampler(graph: dict) -> str | None:
    """Id of the sampler that draws the picture: a KSampler / KSamplerAdvanced titled pc:sampler, else the last one that is
    not fed by a helper model (SeedVR2). None when the workflow has none (or sets its values another way)."""
    nodes = [(nid, n) for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") in ("KSampler", "KSamplerAdvanced")
             and "seedvr" not in _model_root(graph, n.get("inputs", {}).get("model")).lower()]
    tagged = [nid for nid, n in nodes if "sampler" in _tags(n) and isinstance(n.get("inputs", {}).get("steps"), (int, float))]
    if tagged:
        return tagged[-1]
    return nodes[-1][0] if nodes else None


def sampler_values(graph: dict) -> dict:
    """What the main sampler is set to: {steps, cfg, denoise, sampler, scheduler} (a key is missing when the workflow
    wires it from elsewhere). Apply `bypass_lora` first to get the values without the speed LoRA."""
    nid = main_sampler(graph)
    out = {}
    if nid is None:
        return _custom_values(graph)
    inp = graph[nid].get("inputs", {})
    for key, name in (("steps", "steps"), ("cfg", "cfg"), ("denoise", "denoise"), ("sampler", "sampler_name"), ("scheduler", "scheduler")):
        v = inp.get(name)
        if v is not None and not isinstance(v, list):
            out[key] = v
    return out


def cfg_fixed(graph: dict) -> bool:
    """True when the main sampler's _meta carries `pc_cfg_fixed`: the model runs only at its own CFG (Z-Image Turbo: CFG 1, no
    negative; user 3.12.: the CFG field "grau"). The window greys the CFG field out and sends no CFG of its own."""
    nid = main_sampler(graph)
    if nid is None:     # a SamplerCustomAdvanced graph: the mark sits on its guider (Ideogram 4.6, user 9.12.)
        nid = _custom_nodes(graph).get("guider")
    return bool(nid is not None and graph[nid].get("_meta", {}).get("pc_cfg_fixed"))


def real_negative(graph: dict) -> bool:
    """The empty negative of a CFG-1 graph (ConditioningZeroOut at the main sampler's negative) becomes a text encode titled
    pc:negative with the positive's text encoder, so a negative prompt goes in (Z-Image Base, user 9.12.). In place; False
    when the graph has no such node."""
    ks = main_sampler(graph)
    if ks is None:
        return False
    link = graph[ks].get("inputs", {}).get("negative")
    if not (isinstance(link, list) and graph.get(str(link[0]), {}).get("class_type") == "ConditioningZeroOut"):
        return False
    pos = graph[ks]["inputs"].get("positive")
    enc = graph.get(str(pos[0])) if isinstance(pos, list) else None
    clip = enc.get("inputs", {}).get("clip") if isinstance(enc, dict) else None
    if clip is None:
        return False
    graph[str(link[0])] = {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": list(clip)},
                           "_meta": {"title": "pc:negative Negative prompt"}}
    return True


SAMPLERS_CUSTOM = ("SamplerCustomAdvanced", "SamplerCustom")


def _decode_vae(graph: dict, sampler_id: str):
    """The VAE link of the VAEDecode that turns this sampler's result into the picture (None when there is none)."""
    for n in graph.values():
        if isinstance(n, dict) and n.get("class_type") in ("VAEDecode", "VAEDecodeTiled"):
            inp = n.get("inputs", {})
            if isinstance(inp.get("samples"), list) and str(inp["samples"][0]) == str(sampler_id) and isinstance(inp.get("vae"), list):
                return list(inp["vae"])
    return None


# Image to image with a shift of its own (G32 rest, user 4.12.: "Convert Qwen"): ComfyUI runs Qwen Image with shift 1.15, so
# Denoise 0.9 left 90 % noise and the photo hardly changed (Z-Image, shift 3: 96 %, "passt"). Only below Denoise 1.0; ComfyUI's
# own Qwen Image templates use about 3.1. Keyed by the Text to image workflow's file name.
I2I_SHIFT = {"qwen-image-21-t2i.json": 3.0}


def start_from_image(graph: dict, image_name: str, denoise: float, batch: int = 1, shift: float | None = None) -> bool:
    """Image to image (user 26.11., docs/plan/image-to-image.md): the main sampler starts from ``image_name`` (uploaded at
    the size the model draws), encoded with the VAE that decodes its result, instead of the empty latent; it runs at
    ``denoise``. A KSampler becomes a KSamplerAdvanced with a start step (G32: no jump at 0.9 on short samplers);
    a SamplerCustom(Advanced) (Flux 2 Klein, a fixed sigma schedule)
    keeps its schedule and runs only its last part (SplitSigmasDenoise). In place; False (graph unchanged) when the
    workflow has no such sampler or no VAEDecode after it."""
    denoise = max(0.0, min(1.0, float(denoise)))
    sid = main_sampler(graph)
    if sid is None:
        ids = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") in SAMPLERS_CUSTOM]
        sid = next((nid for nid in reversed(ids) if _decode_vae(graph, nid)), None)
    if sid is None or not isinstance(graph[sid].get("inputs", {}).get("latent_image"), list):
        return False
    vae = _decode_vae(graph, sid)
    if vae is None:
        return False
    node = graph[sid]
    inp = node["inputs"]
    if node["class_type"] in SAMPLERS_CUSTOM and not isinstance(inp.get("sigmas"), list):
        return False
    load, enc = f"{sid}_pci2i_load", f"{sid}_pci2i_enc"
    graph[load] = {"class_type": "LoadImage", "inputs": {"image": image_name}, "_meta": {"title": "Start picture (image to image)"}}
    graph[enc] = {"class_type": "VAEEncode", "inputs": {"pixels": [load, 0], "vae": vae}, "_meta": {"title": "Start latent"}}
    latent = [enc, 0]
    if batch > 1:
        rep = f"{sid}_pci2i_rep"
        graph[rep] = {"class_type": "RepeatLatentBatch", "inputs": {"samples": latent, "amount": int(batch)},
                      "_meta": {"title": "Start latent (variants)"}}
        latent = [rep, 0]
    inp["latent_image"] = latent
    if node["class_type"] in SAMPLERS_CUSTOM:
        split = f"{sid}_pci2i_split"
        graph[split] = {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": inp["sigmas"], "denoise": denoise},
                        "_meta": {"title": "Denoise (image to image)"}}
        inp["sigmas"] = [split, 1]          # low_sigmas: the last part of the schedule
    elif node["class_type"] == "KSampler":
        if shift:          # the model's own shift replaced for this run (I2I_SHIFT)
            ms = f"{sid}_pci2i_shift"
            graph[ms] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": inp["model"], "shift": float(shift)},
                         "_meta": {"title": "Shift (image to image)"}}
            inp["model"] = [ms, 0]
        graph[sid] = ksampler_advanced_start(node, denoise)
    else:
        inp["denoise"] = denoise
    return True


def inpaint_from_image(graph: dict, image_name: str, mask_name: str, denoise: float) -> bool:
    """Fill Selection with an empty field (Flux 3, 7.12.): a Text to image graph as an inpaint, the way InvokeAI does it: it
    starts from the picture (start_from_image), noise only where the grey mask is (SetLatentNoiseMask), the model through
    DifferentialDiffusion. In place; False (graph unchanged) when the workflow has no KSampler to do it with."""
    sid = main_sampler(graph)
    if sid is None or graph[sid].get("class_type") != "KSampler" or not start_from_image(graph, image_name, denoise):
        return False
    inp = graph[sid]["inputs"]
    load, msk, lat, dd = (f"{sid}_pcblend_{k}" for k in ("load", "mask", "latent", "model"))
    graph[load] = {"class_type": "LoadImage", "inputs": {"image": mask_name}, "_meta": {"title": "Selection"}}
    graph[msk] = {"class_type": "ImageToMask", "inputs": {"image": [load, 0], "channel": "red"}, "_meta": {"title": "Selection as a mask"}}
    graph[lat] = {"class_type": "SetLatentNoiseMask", "inputs": {"samples": inp["latent_image"], "mask": [msk, 0]},
                  "_meta": {"title": "Only the selection"}}
    graph[dd] = {"class_type": "DifferentialDiffusion", "inputs": {"model": inp["model"], "strength": 1.0},
                 "_meta": {"title": "Soft edge (Differential Diffusion)"}}
    inp["latent_image"], inp["model"] = [lat, 0], [dd, 0]
    return True


def advanced_start_steps(steps: int, denoise: float) -> tuple[int, int]:
    """(total, start_at_step) for ``steps`` steps run at ``denoise`` (G32, user 4.12.: "B"). ComfyUI's KSampler runs
    int(steps / denoise) and keeps the last ``steps``: at 8 steps 0.9 gives int(8.9) = 8, a full run (a new picture).
    Rounded instead, and always one step more than it runs, so every value below 1.0 starts from the picture."""
    steps = max(1, int(steps))
    d = max(0.01, min(1.0, float(denoise)))
    total = max(steps + 1, round(steps / d))
    return total, total - steps


def ksampler_advanced_start(node: dict, denoise: float) -> dict:
    """The KSampler ``node`` as a KSamplerAdvanced that runs its steps from the step ``denoise`` gives (title and links kept)."""
    inp = node["inputs"]
    total, start = advanced_start_steps(inp.get("steps", 20), denoise)
    new = {k: v for k, v in node.items() if k not in ("class_type", "inputs")}
    new["class_type"] = "KSamplerAdvanced"
    new["inputs"] = {"model": inp["model"], "add_noise": "enable", "noise_seed": inp.get("seed", 0), "steps": total,
                     "cfg": inp.get("cfg", 1.0), "sampler_name": inp.get("sampler_name", "euler"),
                     "scheduler": inp.get("scheduler", "simple"), "positive": inp["positive"], "negative": inp["negative"],
                     "latent_image": inp["latent_image"], "start_at_step": start, "end_at_step": 10000,
                     "return_with_leftover_noise": "disable"}
    return new


FLUX2_SCHEDULER = "Flux2Scheduler"      # what a Flux 2 Klein workflow runs when no other scheduler is picked
# Ideogram 4 (LB3, user 30.11.: "Auswahl Quality/Default/Turbo"): the presets of the Comfy template, (steps, mu, std); they stand
# in the Scheduler field of the Advanced settings, a preset sets the steps too (a typed Steps value wins)
IDEOGRAM_PRESETS = {"Quality": (48, 0.0, 1.5), "Default": (20, 0.0, 1.75), "Turbo": (12, 0.5, 1.75)}
IDEOGRAM_SCHEDULER = "Ideogram4Scheduler"


def _custom_nodes(graph: dict) -> dict:
    """The parts of a SamplerCustomAdvanced workflow (Flux 2 Klein): {select, guider, sched} node ids (missing ones are absent)."""
    out = {}
    for key, cls in (("select", ("KSamplerSelect",)), ("guider", ("CFGGuider", "DualModelGuider")), ("sched", ("Flux2Scheduler", "BasicScheduler", IDEOGRAM_SCHEDULER))):
        ids = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") in cls]
        if ids:
            out[key] = ids[-1]
    return out


def _custom_values(graph: dict) -> dict:
    parts, out = _custom_nodes(graph), {}
    def plain(nid, name):
        v = graph[nid].get("inputs", {}).get(name)
        return v if v is not None and not isinstance(v, list) else None
    if "select" in parts and isinstance(plain(parts["select"], "sampler_name"), str):
        out["sampler"] = plain(parts["select"], "sampler_name")
    if "guider" in parts and isinstance(plain(parts["guider"], "cfg"), (int, float)):
        out["cfg"] = plain(parts["guider"], "cfg")
    if "sched" in parts:
        n = graph[parts["sched"]]
        if isinstance(plain(parts["sched"], "steps"), (int, float)):
            out["steps"] = plain(parts["sched"], "steps")
        out["scheduler"] = (FLUX2_SCHEDULER if n["class_type"] == "Flux2Scheduler" else ideogram_preset(n.get("inputs", {}))
                            if n["class_type"] == IDEOGRAM_SCHEDULER else plain(parts["sched"], "scheduler"))
    return {k: v for k, v in out.items() if v is not None}


def _set_custom(g: dict, steps, cfg, sampler, scheduler) -> None:
    parts = _custom_nodes(g)
    if "select" in parts and sampler and "sampler_name" in g[parts["select"]]["inputs"]:
        g[parts["select"]]["inputs"]["sampler_name"] = sampler
    if "guider" in parts and cfg is not None and not isinstance(g[parts["guider"]]["inputs"].get("cfg"), list):
        g[parts["guider"]]["inputs"]["cfg"] = cfg
    if "sched" in parts:
        node = g[parts["sched"]]
        if steps is not None and not isinstance(node["inputs"].get("steps"), list):
            node["inputs"]["steps"] = int(steps)
        if node["class_type"] == IDEOGRAM_SCHEDULER:
            if scheduler in IDEOGRAM_PRESETS and ideogram_preset(node["inputs"]) is not None:    # not Ideogram 4.6
                n_steps, mu, std = IDEOGRAM_PRESETS[scheduler]
                node["inputs"].update(mu=mu, std=std)
                if steps is None and not isinstance(node["inputs"].get("steps"), list):
                    node["inputs"]["steps"] = n_steps
        elif scheduler and scheduler != FLUX2_SCHEDULER:
            if node["class_type"] == "Flux2Scheduler" and "guider" in parts:     # another scheduler: a plain one in its place
                model = g[parts["guider"]]["inputs"].get("model")
                g[parts["sched"]] = {"class_type": "BasicScheduler", "_meta": node.get("_meta", {}),
                                     "inputs": {"model": model, "scheduler": scheduler, "steps": node["inputs"].get("steps", 4), "denoise": 1.0}}
            elif node["class_type"] == "BasicScheduler":
                node["inputs"]["scheduler"] = scheduler


def ideogram_preset(inputs: dict) -> str | None:
    """The name of the Ideogram 4 preset an Ideogram4Scheduler's mu and std belong to ("Default" when none fits). None for
    Ideogram 4.6 (its scheduler has the input alpha): its own values of the template, no presets (the field is grey)."""
    if "alpha" in inputs:
        return None
    for name, (_steps, mu, std) in IDEOGRAM_PRESETS.items():
        if abs(float(inputs.get("mu", 0)) - mu) < 1e-6 and abs(float(inputs.get("std", 0)) - std) < 1e-6:
            return name
    return "Default"


def _sampler_select(graph: dict) -> str | None:
    """Id of the KSamplerSelect node (the sampler name of a SamplerCustomAdvanced workflow), None when there is none."""
    ids = [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == "KSamplerSelect"]
    return ids[-1] if ids else None


def set_sampler(graph: dict, steps=None, cfg=None, denoise=None, sampler=None, scheduler=None) -> dict:
    """The main sampler runs with these values (None = leave as the workflow has it). A copy is returned."""
    g = json.loads(json.dumps(graph))
    nid = main_sampler(g)
    if nid is None:
        _set_custom(g, steps, cfg, sampler, scheduler)
        return g
    inp = g[nid].get("inputs", {})
    for name, v in (("sampler_name", sampler), ("scheduler", scheduler)):
        if v and name in inp and not isinstance(inp[name], list):
            inp[name] = v
    for name, v in (("steps", steps), ("cfg", cfg), ("denoise", denoise)):
        if v is not None and name in inp and not isinstance(inp[name], list):
            inp[name] = v
    return g


def lora_strength(graph: dict) -> float | None:
    """The strength the workflow's pc:lora loader is set to (LoraLoaderModelOnly, or AusBoss' LoRA list), None without one."""
    for nid in lora_switches(graph):
        inp = graph[nid].get("inputs", {})
        if isinstance(inp.get("strength_model"), (int, float, str)) and not isinstance(inp.get("strength_model"), list):
            try:
                return float(inp["strength_model"])
            except ValueError:
                pass
        if isinstance(inp.get("loras"), str):
            try:
                items = json.loads(inp["loras"])
                return float(items[0]["strength"])
            except (ValueError, KeyError, IndexError, TypeError):
                pass
    return None


def set_lora_strength(graph: dict, value: float) -> dict:
    """The pc:lora loaders run at `value` (a copy of the graph is returned)."""
    g = json.loads(json.dumps(graph))
    for nid in lora_switches(g):
        inp = g[nid].get("inputs", {})
        if "strength_model" in inp and not isinstance(inp["strength_model"], list):
            inp["strength_model"] = round(float(value), 3)
        if isinstance(inp.get("loras"), str):
            try:
                items = json.loads(inp["loras"])
                for it in items:
                    it["strength"] = round(float(value), 3)
                inp["loras"] = json.dumps(items, separators=(",", ":"))
            except (ValueError, TypeError):
                pass
    return g


def stage_switches(graph: dict) -> list[tuple[str, str]]:
    """(node id, label) of the stages the window can switch off: a node whose _meta has `pc_stage_off`
    ({"label": ..., "set": {input: link}, "set_nodes": {node id: {input: link}}, "remove": [node ids], "rewire": [node ids], "default_on": bool}) - e.g. the
    SeedVR2 pre-cleaning of the Flux 3 upscale, or an optional LoRA / skip-layer patch of MOSS (`rewire`: the node
    drops out and whatever read its model reads the model it was given)."""
    return [(nid, str(n["_meta"]["pc_stage_off"].get("label", "Stage"))) for nid, n in graph.items()
            if isinstance(n, dict) and isinstance(n.get("_meta", {}).get("pc_stage_off"), dict)]


def stage_info(graph: dict) -> list[dict]:
    """The switchable stages of a workflow, in order: {id, label, tip, default_on, strength, excludes, auto_mp, advanced} (advanced: the checkbox sits at the top of the Advanced settings, MOSS' skip-layer guidance; tip: `tip` in
    pc_stage_off; auto_mp: `auto_on_above_mp`, the result size above which the stage switches itself on)."""
    out = []
    for nid, label in stage_switches(graph):
        spec = graph[nid]["_meta"]["pc_stage_off"]
        strength = None
        if spec.get("strength"):    # a stage that is a LoRA loader: the window shows a strength slider for it
            v = graph[nid].get("inputs", {}).get("strength_model")
            strength = float(v) if isinstance(v, (int, float)) else 1.0
        out.append({"id": nid, "label": label, "tip": str(spec.get("tip", "")), "default_on": bool(spec.get("default_on", True)),
                    "strength": strength, "advanced": bool(spec.get("advanced")), "auto_mp": float(spec.get("auto_on_above_mp", 0) or 0),
                    "excludes": [str(x) for x in spec.get("excludes", [])]})
    return out


def set_stage_strengths(graph: dict, values: dict) -> dict:
    """{stage node id: strength}: the LoRA loaders of those stages run at that strength (a copy is returned)."""
    g = json.loads(json.dumps(graph))
    for nid, v in (values or {}).items():
        inp = g.get(str(nid), {}).get("inputs", {})
        if "strength_model" in inp and not isinstance(inp["strength_model"], list):
            inp["strength_model"] = round(float(v), 3)
    return g


def stage_subgraph(graph: dict, nid: str) -> dict:
    """The nodes one switchable stage owns: itself and the nodes it removes or rewires (SeedVR2's loaders and nodes, a LoRA)."""
    spec = graph.get(nid, {}).get("_meta", {}).get("pc_stage_off", {})
    ids = {str(nid)} | {str(r) for r in spec.get("remove", [])} | {str(r) for r in spec.get("rewire", [])}
    return {i: graph[i] for i in ids if i in graph}


def lora_subgraph(graph: dict) -> dict:
    """The speed LoRA loaders the window can switch off (pc:lora)."""
    return {str(i): graph[str(i)] for i in lora_switches(graph)}


def lora_tip(graph: dict) -> str:
    """The hint of the workflow's pc:lora loader (`pc_lora_tip` in its _meta): what the LoRA does and its best strength."""
    for nid in lora_switches(graph):
        tip = str(graph[nid].get("_meta", {}).get("pc_lora_tip", "")).strip()
        if tip:
            return tip
    return ""


def stage_default_on(graph: dict, nid: str) -> bool:
    """Does the stage start switched on? (`default_on` in its pc_stage_off, default true)"""
    return bool(graph.get(nid, {}).get("_meta", {}).get("pc_stage_off", {}).get("default_on", True))


def bypass_stage(graph: dict, only=None) -> dict:
    """Stage switched off: the nodes it lists are removed and the inputs it lists are set (a copy is returned).
    `only` = the node ids of the stages to switch off (None = all of them). Two passes: first every stage sets its inputs and
    removes its nodes (inputs that still link to a removed node are dropped), then the `rewire` nodes drop out: whatever
    read their output reads the `model` they were given, else the `image` (an upscale model node of the Flux 3 Upscale)."""
    g = json.loads(json.dumps(graph))
    off = [nid for nid, _ in stage_switches(g) if only is None or nid in {str(o) for o in only}]
    specs = {nid: g[nid]["_meta"]["pc_stage_off"] for nid in off}
    gone = set()
    for nid in off:
        g[nid]["inputs"].update(specs[nid].get("set", {}))
        for other, ins in specs[nid].get("set_nodes", {}).items():     # inputs of OTHER nodes (Fibo Upscale: the size and the reference read the picture again)
            if str(other) in g:
                g[str(other)]["inputs"].update(ins)
    for nid in off:
        for r in specs[nid].get("remove", []):
            if g.pop(str(r), None) is not None:
                gone.add(str(r))
    if gone:
        for other in g.values():
            inp = other.get("inputs", {})
            for k in [k for k, v in inp.items() if isinstance(v, list) and v and str(v[0]) in gone]:
                del inp[k]
    for nid in off:
        for r in specs[nid].get("rewire", []):
            r = str(r)
            node = g.get(r)
            if node is None:
                continue
            inp = node.get("inputs", {})
            src = inp.get("model", inp.get("image"))
            for other in g.values():
                for k, v in other.get("inputs", {}).items():
                    if isinstance(v, list) and v and str(v[0]) == r:
                        other["inputs"][k] = src
            g.pop(r, None)
    return g


def lora_file(name: str, available) -> str | None:
    """The name ComfyUI lists for a LoRA file, whatever the folder separator / case in the workflow ("Moss/x" vs "Moss\\x")."""
    key = lambda n: str(n).replace("\\", "/").lower()
    by_key = {key(a): a for a in available}
    if key(name) in by_key:
        return by_key[key(name)]
    tail = key(name).rsplit("/", 1)[-1]       # same file name in another folder
    hits = [a for k, a in by_key.items() if k.rsplit("/", 1)[-1] == tail]
    return hits[0] if len(hits) == 1 else None


def fix_lora_names(graph: dict, available, find=None) -> tuple[dict, list[str]]:
    """Every LoRA loader gets the file name the ComfyUI server lists (Windows: "Moss\\lenovo_moss.safetensors"). Returns
    (graph, names that were not found). ``find(name, available)`` looks a name up; the bridge passes one that also knows
    the files the user linked in the settings window (inventory.resolve); the default is lora_file."""
    find = find or lora_file
    g = json.loads(json.dumps(graph))
    missing = []
    for n in g.values():
        inp = n.get("inputs", {}) if isinstance(n, dict) else {}
        if n.get("class_type") in ("LoraLoader", "LoraLoaderModelOnly") if isinstance(n, dict) else False:
            name = inp.get("lora_name")
            if isinstance(name, str):
                real = find(name, available)
                if real:
                    inp["lora_name"] = real
                else:
                    missing.append(name)
        elif isinstance(inp.get("loras"), str):        # AusBoss' LoRA Loader: a JSON list of rows {name, strength, enabled}
            try:
                rows = json.loads(inp["loras"])
            except ValueError:
                continue
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and row.get("enabled", True) and row.get("name"):
                    real = find(str(row["name"]), available)
                    if real:
                        row["name"] = real
                    else:
                        missing.append(str(row["name"]))
            inp["loras"] = json.dumps(rows, separators=(",", ":"))
    return g, missing


def list_templates(folder: str | Path) -> list[Path]:
    folder = Path(folder).expanduser()
    return sorted(folder.glob("*.json")) if folder.is_dir() else []
