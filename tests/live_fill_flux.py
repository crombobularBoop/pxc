"""Manual check (not part of run_all.py): Fill for Flux 3 and Flux 2 (user 9.11.; PLAN.md 2.3, point 2a).

Flux 3 and Flux 2 have no Fill. Their Remove already runs the way Fill runs for Fibo and Qwen: a crop around the selection
(Context 40 %), the selection drawn into it as a red outline, the model's Edit workflow, a soft layer mask back. This round
runs Fill for the two Flux models exactly that way, directly in ComfyUI (no PhotoCraft, nothing in the plugin changes),
with the two Fill sentences the plugin already has:

    fit     bridge.FILL_PROMPT        "... scaled to fit it ..."          (Fibo's wording)
    large   bridge.FILL_PROMPT_LARGE  "... as large as the red outline"   (Qwen's wording)

Qwen Image 2.1 Fill runs alongside as the reference, with its own start values and its own wording (large).
8 cases (4 photos x 2 objects, the user approved the selections on 9.11.), 2 seeds:
Flux 3 and Flux 2 x 2 wordings x 8 x 2 = 64, Qwen 8 x 2 = 16, together 80 pictures (about 30 to 40 minutes).

    python tests\\live_fill_flux.py preview --images <folder>   (the selections and what the model gets; no ComfyUI)
    python tests\\live_fill_flux.py run --images <folder> [--dry]   (--dry: everything but ComfyUI, the crop comes back as it is)
    python tests\\live_fill_flux.py run --images <folder> --round 2   (round 2: approaches A, C, D, E on 12 cases, 216
                                                                       pictures, about 45 min; docs/archiv/tests/fill-flux-runde2-plan.md)
    python tests\\live_fill_flux.py run --images <folder> --round 4 [--url http://<ip>:8188]   (round 4: Flux 2, C against C+, 16 pictures)
    python tests\\live_fill_flux.py run --images <folder> --round 5   (round 5: Flux 3 with the box <obj_1> and no red mark,
                                                                       crop or whole picture, "Add" or "Place"; Flux 2 C as the
                                                                       yardstick; 8 cases, 40 pictures; plan B step 4)
    python tests\\live_fill_flux.py run ... --models flux2 --seeds 11 --cases 1,3,6,7,9,10,11   (a cut round; also
                                                                       --approaches; user 10.11. for PC B's 8 GB card)
    python tests\\live_fill_flux.py run --images <folder> --round 6   (round 6: the soft edge; Flux 2 C and Flux 3 B2 on 7 cases,
                                                                       14 pictures, raw results kept; docs/archiv/tests/fill-rand-testplan.md)
    python tests\\live_fill_flux.py edges --images <folder> [<round 6 folder>]   (no GPU: each raw result laid back with
                                                                       every edge variant, 56 pictures; then rate and summary)
    python tests\\live_fill_flux.py run --images "<testpics magnific 3>\\2MP" --round 7   (round 7: new photos, Flux 3 B2 on 13
                                                                       cases x 2 seeds, Flux 2 C, Qwen, Fibo on 7; 47 pictures;
                                                                       then "edges": Flux 3 heute + groesser, the others heute,
                                                                       73 pictures; docs/archiv/tests/fill-runde7-testplan.md)
    python tests\\live_fill_flux.py run --images "<testpics magnific>\\2MP" --round 8 [--dry]   (round 8, REPLACING
                                                                       objects: 10 cases x Qwen, Flux 2, Flux 3 x H (the plugin's
                                                                       sentence today) and R (replace-aware), 60 pictures; then
                                                                       "edges", "rate", "summary"; docs/plan/fill-inpaint-lanpaint.md)
    python tests\\live_fill_flux.py run --images "<testpics magnific>\\2MP" --round 9 [--dry]   (round 9, LanPaint LP2:
                                                                       the 10 cases of round 8, Qwen with R against LanPaint
                                                                       with 2 and 5 thinking steps (L2, L5), 30 pictures;
                                                                       needs ComfyUI-LanPaint 2.2.0)
    python tests\\live_fill_flux.py open9 --images "<testpics magnific>\\2MP"   (each case of rounds 8 and 9 as its own PhotoCraft
                                                                       document, named after what to mark: lp-C01_Kopf-des-Mannes;
                                                                       user 5.12.: the script's lassos were poor, he draws them)
    python tests\\live_fill_flux.py grab9                         (reads his selections into data\\fill-flux-test\\r9-masken;
                                                                       from then on rounds 8 and 9 take them; names the missing)
Case 12 (the oak) is left out of every run since 11.11. (DROPPED_CASES, user; not in round 7, which has its own cases).
    python tests\\live_fill_flux.py merge <folder> <folder> ...   (several runs as one folder, for one blind rating)
    python tests\\live_fill_flux.py rate        (blind, one at a time: G good, S bad, 1 to 8 faults, also on good ones)
    python tests\\live_fill_flux.py summary     (tables, also written to ergebnis.md)

<folder> is the folder with the 2 MP test photos of the sketch rounds (05_full-shot-kid.png, 09_..., 10_..., 11_...).
Output: data\\fill-flux-test\\<time>\\ (bilder, eingabe, key.json, bewertung.json, ergebnis.md). Needs the GPU: before
the run, remind the user not to use ComfyUI or other GPU programs meanwhile.
"""
import argparse
import dataclasses
import json
import math
import random
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from pccomfy import config as cfgmod, fillmask, imaging, models, workflows  # noqa: E402
from pccomfy.bridge import (BBOX_MARGIN, FILL_PROMPT, FILL_PROMPT_LARGE, Bridge, Request, _shape, box_fill_prompt,  # noqa: E402
                            box_fill_text, fill_prompt, has_tag, outline_width, prompt_phase_nodes, soft_layer_mask)

BASE = cfgmod.CONFIG_DIR / "fill-flux-test"
GOOD, BAD = "gut", "schlecht"
SEEDS = (11, 12)
CONTEXT = 0.4

# (photo, what goes in, selection shape, x0, y0, x1, y1 as shares of the photo); approved by the user on 9.11.
CASES = [
    ("05_full-shot-kid.png", "a brown dog sitting in the grass", "lasso", 0.53, 0.68, 0.71, 0.98),
    ("05_full-shot-kid.png", "a straw hat lying in the grass", "rect", 0.04, 0.83, 0.16, 0.95),
    ("10_trees-growing-forest.png", "a deer standing between the trees", "lasso", 0.40, 0.55, 0.60, 0.88),
    ("10_trees-growing-forest.png", "a fallen tree trunk lying on the ground", "rect", 0.62, 0.82, 0.95, 0.96),
    ("09_students-working-study.png", "an open laptop", "rect", 0.08, 0.30, 0.25, 0.52),
    ("09_students-working-study.png", "a cup of coffee", "lasso", 0.14, 0.14, 0.21, 0.24),
    ("11_view-modern-construction.png", "a yellow excavator", "rect", 0.68, 0.50, 0.95, 0.90),
    ("11_view-modern-construction.png", "a construction worker in an orange vest", "lasso", 0.02, 0.10, 0.11, 0.42),
]
WORDINGS = {"fit": FILL_PROMPT, "large": FILL_PROMPT_LARGE}

# Round 2 (user 9.11., "wie vorgeschlagen", docs/archiv/tests/fill-flux-runde2-plan.md): new prompt approaches against round 1's
# faults (red line left, large objects too small, the object takes the selection's shape, doubled parts), on the 8 cases
# of round 1 plus 4 large objects (approved by the user on 9.11.)
CASES2 = CASES + [
    ("11_view-modern-construction.png", "a red pickup truck", "rect", 0.62, 0.30, 0.97, 0.58),
    ("02_environmental-pollution-industry.png", "a hot air balloon", "lasso", 0.74, 0.03, 0.96, 0.40),
    ("10_trees-growing-forest.png", "a hiker walking on the forest floor", "lasso", 0.32, 0.40, 0.44, 0.94),
    ("06_happy-family-park.png", "a large old oak tree", "rect", 0.02, 0.00, 0.27, 0.34),
]
# A   round 1's better sentence ("large"), as the reference
# C   round 1's "large" sentence plus "its natural shape, not the outline's" (user 10.11.: C alone instead of BC,
#     an image model hardly turns "60 % of the height" into size)
# D   the "large" sentence goes to BFL's prompt upsampler, which sees the marked crop (the Sketch workflows of the plugin)
# E   a see-through red area instead of the outline, "replace the red area" (like "Scribble on photo", 16/16 there)
SHAPE_PROMPT = ("{text}. Make it as large as the red {shape}, filling it from edge to edge, and blend it into the scene "
                "(light, shadows, perspective). Give it its natural shape: the red {shape} only marks the area, it is not the "
                "shape of the object. Do not change anything outside the red {shape}. Also remove the red {shape} itself.")
AREA_PROMPT = ("{text}. Replace the red area with it, as large as the red area and filling it from edge to edge, with its "
               "natural shape, blended into the scene (light, shadows, perspective). Do not change anything outside the "
               "red area. No red may remain.")
APPROACHES = ("A", "C", "D", "E")
RUNS2 = [(m, ap) for m in ("flux3", "flux2") for ap in APPROACHES] + [("qwen", "A")]
# Round 3 (user 10.11.): Flux 3 failed on large objects with A and C (the pickup came back empty, the line removed, as
# in Remove); E and D never ran (round 2 was cut). "+" puts a verb in front of the subject: "Add a red pickup truck."
# instead of "a red pickup truck." (idea of the user). On the hard cases: --cases 4,5,7,9,12
RUNS3 = [("flux3", ap) for ap in ("A", "A+", "E", "E+")]
ADD_VERB = "Add "
# Round 4 (user 11.11.): "Add" for Flux 2 too, C against C+, on the 8 cases and the seed Flux 2 had in round 2 (so C is
# comparable with round 2): --round 4 = 8 cases x 1 seed x 2 approaches = 16 pictures
RUNS4 = [("flux2", ap) for ap in ("C", "C+")]
ROUND4_CASES = (0, 2, 5, 6, 8, 9, 10, 11)            # cases 1, 3, 6, 7, 9, 10, 11, 12 (counted from 1 in the rating)
ROUND4_SEEDS = (11,)
# Round 5 (user 11.11., plan B step 4, docs/archiv/plan-edit-sketch-stile.md "Fill über die Box"): can Flux 3 fill a selection
# through its own layout input, the box <obj_1> (as Insert reference does), without a reference picture? No red mark: the
# selection's bounding box becomes <obj_1> (the typed text also as the box's description), the sentence names the box.
#   B1  crop around the selection (Context 40 %), "Add ..."      B2  crop, "Place ..."
#   B3  the whole picture (like Insert reference today), "Add"   B4  the whole picture, "Place ..."
#   C   Flux 2 with its built-in Fill sentence, as the yardstick
# Back onto the photo like Insert reference: the box grown by bridge.BBOX_MARGIN (15 %) with a soft edge (Edge feather of
# Remove, 10 %), colours outside matched (imaging.match_outside). 5 hard cases (4, 5, 7, 9, 12) + 3 easy ones (1, 2, 6),
# one seed: 8 x 5 = 40 pictures (about 30 min on PC B's 8 GB card).
BOX_PROMPT = "{verb} {text} in <obj_1>. Keep everything else unchanged."
BOX_APPROACHES = {"B1": ("Add", False), "B2": ("Place", False), "B3": ("Add", True), "B4": ("Place", True)}
RUNS5 = [("flux3", ap) for ap in BOX_APPROACHES] + [("flux2", "C")]
ROUND5_CASES = (0, 1, 3, 4, 5, 6, 8, 11)            # cases 1, 2, 4, 5, 6, 7, 9, 12
ROUND5_SEEDS = (11,)
# Round 6 (user 11.11., docs/archiv/tests/fill-rand-testplan.md): the soft edge seen when the result is laid back ("mask too
# small?" in rounds 4 and 5). The two Fill ways the plugin has now, Flux 2 C (red outline) and Flux 3 B2 (box in the crop,
# "Place"), on the cases of round 5 without the oak, one seed: 7 x 2 = 14 pictures. Each raw result is kept (roh/), so
# the command "edges" lays it back with several edges afterwards without the GPU (EDGE_VARIANTS).
RUNS6 = [("flux2", "C"), ("flux3", "B2")]
ROUND6_CASES = ROUND5_CASES
ROUND6_SEEDS = (11,)
# name: (factor on the model's Edge feather, extra growth of the selection or box as a share of its size,
#        colour match switched against today: Flux 3 matches today (match_box), Flux 2 does not)
EDGE_VARIANTS = {"heute": (1.0, 0.0, False), "weich": (2.0, 0.0, False), "groesser": (1.0, 0.15, False),
                 "farbe": (1.0, 0.0, True)}
# Round 7 (user 12.11., docs/archiv/tests/fill-runde7-testplan.md): before Flux 3 Fill gets the larger box (+ 30 %, "groesser" in
# round 6: 7/7 against 5/7), the same question on new photos (testpics magnific 3\2MP, the user's pictures scaled to
# 2 MP; cases approved by the user on 12.11.). Part A: Flux 3 B2 on all 13 cases x 2 seeds; "edges" lays each back with
# "heute" and "groesser". Part B, the yardstick: the other Fill models the way the plugin runs them (Flux 2 C, Qwen with
# the "large" sentence, Fibo with the "fit" sentence and its Fill start values) on 7 of the cases, one seed, today's edge.
CASES7 = [
    ("01_accident-warehouse-man.png", "an orange traffic cone", "lasso", .72, .66, .82, .86),
    ("02_aegean-sea-coast.png", "a wooden deck chair", "rect", .03, .62, .25, .84),
    ("03_beautiful.png", "a white sailing boat", "lasso", .031, .377, .269, .734),
    ("04_clean-empty-library.png", "a student walking toward the camera with books in his arms", "lasso", .31, .30, .53, .88),
    ("06_fiave-italy.png", "a red tractor", "rect", .40, .50, .686, .734),
    ("07_herd-cows-grazing.png", "a brown horse grazing", "lasso", .10, .70, .26, .90),
    ("08_high-mountains-hills.png", "a small wooden hut", "rect", .68, .62, .96, .90),
    ("09_man-sportswear-running.png", "a red bicycle lying on the road", "rect", .06, .45, .30, .75),
    ("10_modern-multistory-office.png", "a car facing the camera", "rect", .66, .74, .90, .98),
    ("11_modern-university-lecture.png", "a stack of books", "rect", .175, .70, .475, .96),
    ("15_student-learns-task.png", "a backpack lying in the grass", "lasso", .106, .60, .274, .84),
    ("17_vertical-high-angle.png", "a red car", "rect", .55, .87, .72, .97),
    ("18_young-people-skateboarding.png", "a rocket", "lasso", .218, .492, .672, .738),
]
ROUND7_SAMPLE = (0, 2, 3, 4, 7, 10, 12)                # cases 1, 3, 4, 5, 8, 11, 13 for the other models
# (model, approach): (cases, seeds); the order is the run order, one model after the other
RUNS7 = {("flux3", "B2"): (tuple(range(len(CASES7))), (11, 12)),
         ("flux2", "C"): (ROUND7_SAMPLE, (11,)),
         ("qwen", "A"): (ROUND7_SAMPLE, (11,)),
         ("fibo", "fit"): (ROUND7_SAMPLE, (11,))}
ROUND7_EDGES = ("heute", "groesser")                  # "edges" in round 7: Flux 3 (box) with both, the others "heute" only
# Round 8 (user 4.12., docs/plan/fill-inpaint-lanpaint.md, block LP1a): REPLACING what is in the selection, the main use of
# Fill ("replace the woman with a blonde woman", head selected). Every earlier round placed a new object into an empty
# place. Two findings from reading the plugin's code, which this round checks:
#   * Qwen and Flux 2 wrap the typed text as "<text>. Make it as large as the red outline, filling it from edge to edge ..."
#     (bridge.fill_prompt): for a replace text with a head selected that asks for the WHOLE new person at the size of the
#     head -> "too big".
#   * Flux 3's box sentence strips only the verbs add/place/put/insert (bridge.box_fill_text): "replace the man with ..."
#     becomes "Place replace the man with ... in <obj_1>".
# H = exactly what the plugin sends today; R = a replace-aware sentence (the new content keeps the scale of the picture,
# the outline or box only marks the area). One seed (11): 10 cases x 3 models x 2 = 60 pictures. The raw results are kept
# (roh/), so "edges" separates a visible edge from the size without the GPU.
# (photo, typed text, shape, x0, y0, x1, y1 as shares); the photos are the 2 MP set of "testpics magnific"
CASES8 = [
    ("03_father-with-little.png", "replace the man with a blonde woman", "lasso", .40, .19, .57, .44),         # head only (the user's case)
    ("03_father-with-little.png", "replace the boy with a girl with long blonde hair", "lasso", .22, .05, .55, .78),   # the whole child
    ("03_father-with-little.png", "replace the child with a girl with red hair", "lasso", .27, .05, .42, .30),        # the child's head only
    ("04_front-view-boy.png", "replace the boy with a girl with long black hair", "lasso", .43, .00, .68, .48),       # head, at the top edge
    ("04_front-view-boy.png", "replace the pencil with a paintbrush", "rect", .22, .44, .43, .84),                    # thin object
    ("04_front-view-boy.png", "replace the book with a laptop", "rect", .49, .71, .98, .93),                          # large object, other shape
    ("01_emotional-pet-having.png", "replace the cat with a dog", "lasso", .38, .22, .70, .70),                       # head only
    ("01_emotional-pet-having.png", "replace the cat with a small fox", "lasso", .33, .22, .73, .99),                 # the whole animal
    ("07_man-with-tablet.png", "replace the robot with a small potted plant", "lasso", .24, .27, .43, .75),            # smaller replacement
    ("07_man-with-tablet.png", "replace the tablet with a hardcover book", "rect", .51, .08, .89, .50),               # in a hand
]
# (model, approach): H = today's sentence, R = the replace-aware one; the Flux 3 ones work with the box (HB, RB)
RUNS8 = [("qwen", "H"), ("qwen", "R"), ("flux2", "H"), ("flux2", "R"), ("flux3", "HB"), ("flux3", "RB")]
ROUND8_SEEDS = (11,)
BOX8 = ("HB", "RB")
# Round 9 (LP2, 5.12. evening, docs/plan/fill-inpaint-lanpaint.md): the cases of round 8 with Qwen only. R is round 8's
# replace-aware sentence with the red outline (today's graph); L2 and L5 run the same Qwen graph with LanPaint: the mask goes
# into the latent (LanPaint_ImageEncode), the KSampler becomes LanPaint_KSampler with 2 or 5 thinking steps per step, the
# crop is sent WITHOUT the red outline (LanPaint keeps the unmasked pixels, an outline there would stay in the picture)
# and the sentence names no outline. Same seed, same Context, same soft layer mask back: only the sampler differs.
RUNS9 = [("qwen", "R"), ("qwen", "L2"), ("qwen", "L5")]
LANPAINT_PROMPT = ("{text}. Keep the new content in the same scale, pose and perspective as the rest of the picture and "
                   "blend it into the scene (light, shadows).")
LANPAINT_BASE = "qwen-image-21-edit.json"            # the graph LanPaint's is made from (Qwen's Fill workflow)
REPLACE_PROMPT = ("{text}, but only inside the red {shape}. Keep the new content in the same scale, pose and perspective as "
                  "the rest of the picture: the red {shape} only marks the area, it is not the size or the shape of the result. "
                  "Blend it into the scene (light, shadows). Do not change anything outside the red {shape}. "
                  "Also remove the red {shape} itself.")
REPLACE_BOX_PROMPT = ("{text}, only in <obj_1>. Keep the same scale, pose and perspective as the rest of the picture. "
                      "Keep everything else unchanged.")
OVERHANG_BANDS = ((0.0, 0.05), (0.05, 0.15), (0.15, 0.30))    # outside the selection, as shares of its shorter side
CHANGED = 24.0                                                  # mean RGB difference that counts as "changed by the model"
# Cases left out of every future run (counted from 1; they stay in CASES2 so the numbers of old ratings keep their
# meaning). 12, the oak at the top edge (user 11.11.): "the tree hardly ever looks real; a bad place for an edit, take the
# picture out of the test" (docs/tests/fill-flux-ergebnis.md, round 5). Round 4 is now 7 cases, round 5 also 7.
DROPPED_CASES = frozenset({12})


def is_box(approach: str) -> bool:
    return approach in BOX_APPROACHES or approach in BOX8


def lanpaint_steps(approach: str) -> int:
    """L2 -> 2, L5 -> 5 (LanPaint's thinking steps per sampler step); 0 for every other approach."""
    a = approach or ""
    return int(a[1:]) if a[:1] == "L" and a[1:].isdigit() else 0


def lanpaint_graph(num_steps: int) -> dict:
    """Qwen's Fill graph with LanPaint: the pc:mask picture (red channel) becomes the latent's noise mask through
    LanPaint_ImageEncode of the pc:image crop, and the pc:sampler KSampler becomes LanPaint_KSampler with the same
    seed, steps, cfg, sampler and scheduler (the bridge sets them by title as before)."""
    g = json.loads((ROOT / "workflows" / LANPAINT_BASE).read_text(encoding="utf-8"))
    by_title = {n.get("_meta", {}).get("title", ""): k for k, n in g.items()}
    img, msk, smp, lat = by_title["pc:image"], by_title["pc:mask"], by_title["pc:sampler"], by_title["pc:latent"]
    vae = next(k for k, n in g.items() if n["class_type"] == "VAELoader")
    g["lp_mask"] = {"class_type": "ImageToMask", "inputs": {"image": [msk, 0], "channel": "red"},
                    "_meta": {"title": "LanPaint mask"}}
    g["lp_encode"] = {"class_type": "LanPaint_ImageEncode", "inputs": {"image": [img, 0], "vae": [vae, 0], "mask": ["lp_mask", 0]},
                      "_meta": {"title": "LanPaint encode"}}
    g[lat]["inputs"]["samples"] = ["lp_encode", 0]
    g[smp] = {"class_type": "LanPaint_KSampler",
              "inputs": {**g[smp]["inputs"], "LanPaint_NumSteps": num_steps, "LanPaint_PromptMode": "Image First",
                         "LanPaint_Info": "LanPaint KSampler.", "Inpainting_mode": "\U0001f5bc\ufe0f Image Inpainting"},
              "_meta": {"title": "pc:sampler"}}
    return g


def lanpaint_workflow(num_steps: int) -> str:
    """The LanPaint graph as a file (the bridge loads workflows by path), next to the runs, never in workflows/."""
    path = BASE / "lanpaint-graphs" / f"qwen-image-21-edit-lanpaint-n{num_steps}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(lanpaint_graph(num_steps), indent=1, ensure_ascii=False), encoding="utf-8")
    return str(path)


def base(approach: str) -> str:
    """The approach without the "+" of the verb variant (A+ is A with "Add ...")."""
    return (approach or "").rstrip("+")
SKETCH_WF = {"flux3": "flux3-klein-sketch.json", "flux2": "flux2-klein-sketch.json"}
AREA_ALPHA = 0.55                     # how much red covers the selection in approach E
# Flux: the settings of its Remove (Edit workflow, base size of its Edit, Context 40 %, Edge feather 10 %);
# Qwen: its Fill start values as they are
FLUX_FILL = {"flux3": dict(models.BY_KEY["flux3"].modes["remove"].settings, feather_pct=10.0),
             "flux2": dict(models.BY_KEY["flux2"].modes["remove"].settings, feather_pct=10.0)}   # Remove itself: 4 % since 7.12.
RUNS = [("flux3", "fit"), ("flux3", "large"), ("flux2", "fit"), ("flux2", "large"), ("qwen", "large")]

FAULTS = (
    ("1", "line", "Rote Linie sichtbar"),
    ("2", "cut", "Abgeschnitten (Objekt oder Schatten an der Maskenkante)"),
    ("3", "edge", "Kante sichtbar (Rand, Schleier, Farb- oder Helligkeitssprung)"),
    ("4", "ghost", "Doppelt / Geist"),
    ("5", "soft", "Unscharf (weicher als das Foto)"),
    ("6", "fit", "Passt nicht (Größe, Licht, Perspektive)"),
    ("7", "wrong", "Objekt falsch oder fehlt"),
    ("8", "around", "Umgebung verändert (außerhalb der Auswahl)"),
    ("9", "size", "Größe falsch (zu groß / zu klein)"),          # round 8 (replace): size and edge counted apart
)


MASKS9 = BASE / "r9-masken"         # his drawn selections for the cases of rounds 8 and 9 (grab9), C01.png ...
R9_PREFIX = "lp-"
# what he marks in each case of CASES8 (the document's name; the comments at CASES8)
LABELS8 = ("Kopf-des-Mannes", "ganzes-Kind", "Kopf-des-Kindes", "Kopf-des-Jungen", "Bleistift", "Buch", "Kopf-der-Katze",
           "ganze-Katze", "Roboter", "Tablet")


def drawn_mask(rnd: int, case: int, size: tuple) -> "Image.Image | None":
    """His drawn selection of a case of round 8 or 9 (grab9), when there is one of the photo's size."""
    f = MASKS9 / f"C{case + 1:02d}.png"
    if rnd not in (8, 9) or not f.exists():
        return None
    with Image.open(f) as m:
        return m.convert("L") if m.size == tuple(size) else None


def case_mask(photo: Image.Image, rnd: int, case: int) -> Image.Image:
    """The selection of a case: his drawn one (rounds 8, 9) or the script's rectangle or lasso."""
    _, _, shape, *box = cases(rnd)[case]
    return drawn_mask(rnd, case, photo.size) or selection(photo.size, shape, box)


def selection(size: tuple, shape: str, box: tuple) -> Image.Image:
    """The selection: a rectangle, or a lasso (an ellipse with a little wobble, as drawn by hand)."""
    W, H = size
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    x0, y0, x1, y1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    if shape == "rect":
        d.rectangle([x0, y0, x1, y1], fill=255)
    else:
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        pts = [(cx + rx * (1 + 0.06 * math.sin(5 * t)) * math.cos(t), cy + ry * (1 + 0.06 * math.sin(5 * t)) * math.sin(t))
               for t in (i * 2 * math.pi / 72 for i in range(72))]
        d.polygon(pts, fill=255)
    return m


def settings(model: str) -> dict:
    return FLUX_FILL[model] if model in FLUX_FILL else dict(models.BY_KEY[model].modes["inpaint"].settings)


def workflow(model: str, approach: str = "") -> str:
    if lanpaint_steps(approach):
        return lanpaint_workflow(lanpaint_steps(approach))
    if base(approach) == "D":                                # the Sketch workflow: Edit + BFL's prompt upsampler
        return str(ROOT / "workflows" / SKETCH_WF[model])
    mode = "remove" if model in FLUX_FILL else "inpaint"      # Flux: the Edit workflow its Remove uses
    return str(ROOT / "workflows" / models.BY_KEY[model].modes[mode].workflow)


def cases(rnd: int = 1) -> list:
    return CASES8 if rnd in (8, 9) else CASES7 if rnd == 7 else CASES2 if rnd >= 2 else CASES


def jobs(rnd: int = 1, only_models=None, only_approaches=None, only_seeds=None, only_cases=None,
         keep_dropped: bool = False) -> list:
    """Every run: (case number, model, wording or approach, seed); one model after the other, so each is loaded once.
    The only_* filters cut the round (user 10.11.: on PC B's 8 GB card the full round 2 takes about two hours);
    only_cases counts from 1 like the case numbers in the rating. keep_dropped=True brings back DROPPED_CASES (a round
    exactly as it ran before 11.11.; --keep-dropped). Round 7 has its own cases (DROPPED_CASES do not apply) and its own
    cases and seeds per model (RUNS7)."""
    if rnd in (8, 9):
        return [(c, m, w, s) for m, w in (RUNS9 if rnd == 9 else RUNS8) for c in range(len(CASES8)) for s in ROUND8_SEEDS
                if (not only_models or m in only_models) and (not only_approaches or w in only_approaches)
                and (not only_seeds or s in only_seeds) and (not only_cases or c + 1 in only_cases)]
    if rnd == 7:
        return [(c, m, w, s) for (m, w), (cs, ss) in RUNS7.items() for c in cs for s in ss
                if (not only_models or m in only_models) and (not only_approaches or w in only_approaches)
                and (not only_seeds or s in only_seeds) and (not only_cases or c + 1 in only_cases)]
    case_list = {4: ROUND4_CASES, 5: ROUND5_CASES, 6: ROUND6_CASES}.get(rnd, range(len(cases(rnd))))
    case_list = [c for c in case_list if keep_dropped or c + 1 not in DROPPED_CASES]
    seed_list = {4: ROUND4_SEEDS, 5: ROUND5_SEEDS, 6: ROUND6_SEEDS}.get(rnd, SEEDS)
    return [(c, m, w, s) for m, w in {1: RUNS, 2: RUNS2, 3: RUNS3, 4: RUNS4, 5: RUNS5, 6: RUNS6}[rnd]
            for c in case_list for s in seed_list
            if (not only_models or m in only_models) and (not only_approaches or w in only_approaches)
            and (not only_seeds or s in only_seeds) and (not only_cases or c + 1 in only_cases)]


def shuffled(items: dict) -> list:
    order = list(items)
    random.Random(9).shuffle(order)
    return order


def merge(folders: list, out: Path) -> dict:
    """Several runs of one round (a cut run plus an aborted one) as one folder: pictures renumbered, one blind order.
    The case numbers stay, so the inputs (eingabe) of the first folder serve all."""
    for d in ("bilder", "eingabe", "gesendet"):
        (out / d).mkdir(parents=True)
    items = {}
    for k, f in enumerate(folders):
        f = Path(f)
        for fid, it in json.load(open(f / "key.json", encoding="utf-8"))["items"].items():
            if not (f / "bilder" / f"{fid}.png").exists():
                continue
            nid = f"{len(items) + 1:03d}"
            (out / "bilder" / f"{nid}.png").write_bytes((f / "bilder" / f"{fid}.png").read_bytes())
            items[nid] = dict(it, source=f"{f.name}/{fid}")
        for d in ("eingabe", "gesendet"):
            for p in (f / d).iterdir():
                if not (out / d / p.name).exists():
                    (out / d / p.name).write_bytes(p.read_bytes())
    key = {"items": items, "order": shuffled(items), "merged": [Path(f).name for f in folders]}
    json.dump(key, open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return key


def prompt_of(case: int, wording: str, mask: Image.Image, region: imaging.Box, rnd: int = 1, model: str = "") -> str:
    text, sel = cases(rnd)[case][1], mask.crop(region.pil())
    if rnd in (8, 9) and lanpaint_steps(wording):         # round 9: LanPaint sees the mask, no outline to name
        return LANPAINT_PROMPT.format(text=text.rstrip(".!"))
    if rnd in (8, 9):                                      # H: the plugin's own sentence, R: the replace-aware one
        if wording == "HB":
            return box_fill_prompt(text)
        if wording == "RB":
            return REPLACE_BOX_PROMPT.format(text=text.rstrip(".!"))
        if wording == "R":
            return REPLACE_PROMPT.format(text=text.rstrip(".!"), shape=_shape(sel))
        return fill_prompt(text, sel, workflow(model, wording))
    if is_box(wording):
        return BOX_PROMPT.format(verb=BOX_APPROACHES[wording][0], text=text)
    if wording.endswith("+"):                              # the verb variant: "Add a red pickup truck. ..."
        text, wording = ADD_VERB + text, wording[:-1]
    if wording == "C":
        return SHAPE_PROMPT.format(text=text, shape=_shape(sel))
    if wording == "E":
        return AREA_PROMPT.format(text=text)
    return WORDINGS["large" if wording in ("A", "D") else wording].format(text=text, shape=_shape(sel))


def mark_area(crop: Image.Image, sel: Image.Image) -> Image.Image:
    """Approach E: the selection covered with see-through red."""
    red = Image.new("RGB", crop.size, (255, 0, 0))
    a = sel.convert("L").point(lambda v: round(255 * AREA_ALPHA) if v > 127 else 0)
    return Image.composite(red, crop.convert("RGB"), a)


def prepare(photo: Image.Image, case: int, model: str, rnd: int = 1, approach: str = ""):
    """The crop as the bridge sends it: region, generation size, the crop with the red outline (or area), the selection."""
    _, _, shape, *box = cases(rnd)[case]
    st = settings(model)
    tpl = workflows.load_template(workflow(model, approach))
    mask = case_mask(photo, rnd, case)
    if is_box(approach) and BOX_APPROACHES.get(approach, ("", False))[1]:      # the whole picture, like Insert reference
        region = imaging.Box(0, 0, *photo.size)
    else:
        region = imaging.grow_box(imaging.mask_bbox(mask), photo.size, st.get("context", CONTEXT))
    gw, gh = imaging.gen_size(region.w, region.h, st.get("base_res", 1024), multiple=workflows.size_multiple(tpl))
    crop = imaging.to_rgb(photo.crop(region.pil())).resize((gw, gh), Image.LANCZOS)
    sel = mask.crop(region.pil()).resize((gw, gh), Image.NEAREST)
    if is_box(approach) or lanpaint_steps(approach):          # no red mark: the box (or LanPaint's mask) tells the model where
        marked = crop
    elif base(approach) == "E":
        marked = mark_area(crop, sel)
    else:
        marked = imaging.mark_outline(crop, sel, outline_width(gw, gh))
    return mask, region, (gw, gh), crop, marked


def box_layout(mask: Image.Image, region: imaging.Box, text: str) -> tuple:
    """The selection's bounding box in crop pixels on the crop as canvas, and the typed text as its description:
    the arguments of workflows.add_layout (Flux3 Layout Prompt scales it to 0..1000)."""
    sb = imaging.mask_bbox(mask)
    return (sb.x - region.x, sb.y - region.y, sb.w, sb.h), (region.w, region.h), text


def box_mask(mask: Image.Image, model: str) -> Image.Image:
    """Like Insert reference: the box grown by BBOX_MARGIN with a soft edge, on the whole photo."""
    return imaging.box_margin_mask(imaging.mask_bbox(mask), mask.size, BBOX_MARGIN, settings(model).get("feather_pct", 10.0))


def match_box(rgb: Image.Image, crop: Image.Image, mask: Image.Image, region: imaging.Box) -> Image.Image:
    """Like Insert reference: Flux 3 redraws the rest with slightly other colours; fit them to the photo beyond the box."""
    far = imaging.box_margin_mask(imaging.mask_bbox(mask), mask.size, BBOX_MARGIN + 0.1, 0.0).crop(region.pil())
    outside = far.resize(rgb.size, Image.NEAREST).point(lambda v: 255 if v < 128 else 0)
    return imaging.match_outside(rgb, crop.resize(rgb.size, Image.LANCZOS), outside)


def request(model: str, approach: str = "") -> Request:
    st = settings(model)
    return Request(mode="inpaint", workflow=workflow(model, approach), enhance=(base(approach) == "D") or st.get("enhance", True),
                   turbo=st.get("turbo", True), base_res=st.get("base_res", 1024), context=st.get("context", CONTEXT),
                   feather_pct=st.get("feather_pct", 2.0), mask_grow=st.get("mask_grow", 8), mask_blur=st.get("mask_blur", 8))


def put_back(photo: Image.Image, result: Image.Image, mask: Image.Image, region: imaging.Box, model: str,
             approach: str = "") -> Image.Image:
    """The picture as PhotoCraft shows it after the run: the result over the photo through the plugin's soft layer mask."""
    if is_box(approach):
        return fillmask.composite(photo, result, region, box_mask(mask, model).crop(region.pil()), 100)
    m = soft_layer_mask(request(model, approach), [workflow(model, approach)], mask, region, imaging.mask_bbox(mask))
    return fillmask.composite(photo, result, region, m, 100)


def grown(mask: Image.Image, share: float) -> Image.Image:
    """The selection grown by `share` of its shorter side on every side (0 = unchanged)."""
    if share <= 0:
        return mask
    sb = imaging.mask_bbox(mask)
    r = share * min(sb.w, sb.h)
    inside = np.asarray(mask.convert("L")) > 127
    return Image.fromarray(((fillmask._distance(inside) <= r) | inside).astype(np.uint8) * 255)


def edge_mask(mask: Image.Image, region: imaging.Box, model: str, approach: str, variant: str) -> Image.Image:
    """Round 6: the layer mask (crop size) of one edge variant; "heute" is exactly the plugin's mask (put_back)."""
    factor, grow, _ = EDGE_VARIANTS[variant]
    feather = settings(model).get("feather_pct", 10.0) * factor
    if is_box(approach):                                       # Flux 3: the box plus BBOX_MARGIN, soft edge
        return imaging.box_margin_mask(imaging.mask_bbox(mask), mask.size, BBOX_MARGIN + grow, feather).crop(region.pil())
    req = dataclasses.replace(request(model, approach), feather_pct=feather)
    sel = grown(mask, grow)
    return soft_layer_mask(req, [workflow(model, approach)], sel, region, imaging.mask_bbox(sel))


def lay_back(photo: Image.Image, raw: Image.Image, crop: Image.Image, mask: Image.Image, region: imaging.Box,
             model: str, approach: str, variant: str) -> Image.Image:
    """Round 6: the raw result back onto the photo with one edge variant (no GPU)."""
    match = is_box(approach) != EDGE_VARIANTS[variant][2]      # today Flux 3 (box) matches the colours, Flux 2 does not
    rgb = match_box(raw, crop, mask, region) if match else raw
    return fillmask.composite(photo, rgb, region, edge_mask(mask, region, model, approach, variant), 100)


def overhang(photo: Image.Image, raw: Image.Image, crop: Image.Image, mask: Image.Image, region: imaging.Box) -> dict:
    """How far the model changed the picture beyond the selection: per band outside it (OVERHANG_BANDS, shares of the
    selection's shorter side) the share of pixels it changed by more than CHANGED, in percent. The raw result is first
    colour-matched beyond the box, so a slightly other colour of the whole crop does not count."""
    rgb = match_box(raw, crop, mask, region).resize((region.w, region.h), Image.LANCZOS)
    a = np.asarray(rgb, dtype=np.float32)
    o = np.asarray(photo.convert("RGB").crop(region.pil()), dtype=np.float32)
    changed = np.abs(a - o).mean(axis=2) > CHANGED
    sel = np.asarray(mask.crop(region.pil()).convert("L")) > 127
    d = fillmask._distance(sel)
    sb = imaging.mask_bbox(mask)
    side = max(1, min(sb.w, sb.h))
    out = {}
    for lo, hi in OVERHANG_BANDS:
        band = (~sel) & (d > lo * side) & (d <= hi * side)
        out[f"{round(lo * 100)}-{round(hi * 100)}"] = round(100 * float(changed[band].mean()), 1) if band.any() else 0.0
    return out


def edges(folder: Path, pics: dict) -> Path:
    """Round 6: every raw result of `folder` laid back with each edge variant, as a new folder for one blind rating."""
    key = json.load(open(folder / "key.json", encoding="utf-8"))
    out = BASE / (folder.name + "-raender")
    for d in ("bilder", "eingabe"):
        (out / d).mkdir(parents=True)
    for p in (folder / "eingabe").iterdir():
        (out / "eingabe" / p.name).write_bytes(p.read_bytes())
    items = {}
    for fid, it in key["items"].items():
        raw_file = folder / "roh" / f"{fid}.png"
        if not raw_file.exists():
            continue
        rnd, case, model, approach = it.get("round", 6), it["case"] - 1, it["model"], it["wording"]
        photo = pics[it["photo"]]
        mask, region, size, crop, _ = prepare(photo, case, model, rnd, approach)
        raw = Image.open(raw_file).convert("RGB")
        reach = overhang(photo, raw, crop, mask, region)
        variants = EDGE_VARIANTS if rnd != 7 else ROUND7_EDGES if is_box(approach) else ("heute",)
        for variant in variants:
            nid = f"{len(items) + 1:03d}"
            lay_back(photo, raw, crop, mask, region, model, approach, variant).save(out / "bilder" / f"{nid}.png")
            items[nid] = dict(it, wording=f"{approach} {variant}", approach=approach, variant=variant,
                              source=f"{folder.name}/{fid}", ueberstand=reach)
    if not items:
        sys.exit(f"No raw results (roh/) in {folder}: only runs since round 6 keep them.")
    json.dump({"items": items, "order": shuffled(items), "edges_of": folder.name},
              open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return out


class _NoPhotoCraft:
    pass


def comfy_or_exit(url: str = ""):
    url = url or cfgmod.load()["comfyui"]["url"]
    host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({url}). Start it first.")
    from pccomfy.comfy import ComfyUI
    return ComfyUI(url)


def photos(folder: Path, rnd: int = 1) -> dict:
    need = sorted({c[0] for c in cases(rnd)})
    missing = [n for n in need if not (folder / n).exists()]
    if missing:
        sys.exit(f"Missing in {folder}: {', '.join(missing)}")
    return {n: Image.open(folder / n).convert("RGB") for n in need}


def view_box(region, size, grow=0.25):
    x, y, w, h = region
    dx, dy = round(w * grow), round(h * grow)
    return max(0, x - dx), max(0, y - dy), min(size[0], x + w + dx), min(size[1], y + h + dy)


def cmd_preview(a):
    pics = photos(Path(a.images))
    out = BASE / "vorschau"
    out.mkdir(parents=True, exist_ok=True)
    for i, (name, subject, shape, *_) in enumerate(CASES):
        mask, region, (gw, gh), _, marked = prepare(pics[name], i, "flux3")
        left = imaging.mark_outline(pics[name], mask, 5)
        ImageDraw.Draw(left).rectangle([region.x, region.y, region.x + region.w - 1, region.y + region.h - 1], outline=(0, 120, 255), width=6)
        left.thumbnail((900, 900))
        marked.thumbnail((600, 600))
        sheet = Image.new("RGB", (left.width + marked.width + 30, max(left.height, marked.height) + 40), "white")
        sheet.paste(left, (0, 40))
        sheet.paste(marked, (left.width + 30, 40))
        ImageDraw.Draw(sheet).text((6, 8), f"{i + 1}. \"{subject}\" ({shape}; Flux 3 {gw}x{gh})", fill="black")
        sheet.save(out / f"{i + 1:02d}.png")
    print(f"{len(CASES)} previews in {out}")


def cmd_run(a):
    rnd = a.round
    pics = photos(Path(a.images), rnd)
    b = None if a.dry else Bridge(_NoPhotoCraft(), comfy_or_exit(a.url), BASE / "xch")
    todo = jobs(rnd, _list(a.models), _list(a.approaches), [int(s) for s in _list(a.seeds)], [int(c) for c in _list(a.cases)],
                keep_dropped=a.keep_dropped)
    if not todo:
        sys.exit("The filters leave no picture to make.")
    cut = a.models or a.approaches or a.seeds or a.cases
    out = BASE / (time.strftime("%Y%m%d-%H%M%S") + (f"-r{rnd}" if rnd >= 2 else "") + ("-teil" if cut else "") + ("-dry" if a.dry else ""))
    for d in ("bilder", "eingabe", "gesendet"):
        (out / d).mkdir(parents=True)
    for i, (name, _, shape, *box) in enumerate(cases(rnd)):     # the input for the rating: the photo with the selection
        im = imaging.mark_outline(pics[name], selection(pics[name].size, shape, box), 3, (242, 140, 40))
        im.save(out / "eingabe" / f"{i + 1:02d}.png")
    items, t_start = {}, time.time()
    for n, (case, model, wording, seed) in enumerate(todo, 1):
        name = cases(rnd)[case][0]
        approach = wording if rnd >= 2 else ""
        mask, region, (gw, gh), crop, marked = prepare(pics[name], case, model, rnd, approach)
        prompt = prompt_of(case, wording, mask, region, rnd, model)
        box_text = box_fill_text(cases(rnd)[case][1]) if rnd in (8, 9) else cases(rnd)[case][1]     # round 8: as the plugin names the box
        layout = box_layout(mask, region, box_text) if is_box(approach) else None
        if seed == SEEDS[0]:                                        # what the model got, to look at afterwards
            shown = marked
            if layout:                                              # the box drawn in blue, only for looking (not sent)
                shown = marked.copy()
                (x, y, w, h), (cw, ch), _ = layout
                sx, sy = gw / cw, gh / ch
                ImageDraw.Draw(shown).rectangle([x * sx, y * sy, (x + w) * sx - 1, (y + h) * sy - 1], outline=(0, 120, 255), width=4)
            shown.save(out / "gesendet" / f"{case + 1:02d}-{model}-{wording}.jpg", quality=85)
        t0 = time.time()
        if b is None:
            rgb = crop
            if lanpaint_steps(approach):                            # dry: the LanPaint graph as the bridge builds it
                p = workflows.GenParams(prompt=prompt, seed=seed, width=gw, height=gh)
                graph, _ = Bridge(_NoPhotoCraft(), None, BASE / "xch")._graph(request(model, approach), p, "dry.png", "dry-mask.png",
                                                                              workflow(model, approach), force_plain=True)
                kinds = {n.get("class_type") for n in graph.values()}
                smp = next(n for n in graph.values() if n.get("class_type") == "LanPaint_KSampler")
                enc = next(n for n in graph.values() if n.get("class_type") == "LanPaint_ImageEncode")
                if not ({"LanPaint_KSampler", "LanPaint_ImageEncode", "ImageToMask"} <= kinds and "KSampler" not in kinds
                        and smp["inputs"]["seed"] == seed and smp["inputs"]["LanPaint_NumSteps"] == lanpaint_steps(approach)
                        and graph[enc["inputs"]["mask"][0]]["inputs"]["image"][0] in graph):
                    sys.exit(f"Dry run: the LanPaint graph of case {case + 1} {wording} is not as planned")
                with open(out / "gesendet" / f"{case + 1:02d}-{model}-{wording}.json", "w", encoding="utf-8") as fh:
                    json.dump(graph, fh, indent=1, ensure_ascii=False)
            if layout:                                              # dry: build the graph as the run would, check the box
                p = workflows.GenParams(prompt=prompt, seed=seed, width=gw, height=gh)
                graph, _ = Bridge(_NoPhotoCraft(), None, BASE / "xch")._graph(request(model, approach), p, "dry.png", None,
                                                                              workflow(model, approach), force_plain=True, layout=layout)
                kinds = {n.get("class_type") for n in graph.values()}
                refs = [k for k, n in graph.items() if "pc:ref" in n.get("_meta", {}).get("title", "").lower()]
                if not {"CreateBoundingBoxes", "Flux3LayoutPrompt"} <= kinds:
                    sys.exit(f"Dry run: the graph of case {case + 1} {wording} has no box")
                with open(out / "gesendet" / f"{case + 1:02d}-{model}-{wording}.json", "w", encoding="utf-8") as fh:
                    json.dump({"refs_left": refs, "graph": graph}, fh, indent=1)
        else:
            tag = f"fillflux-{model}-{time.time_ns() % 10**9}"
            iname = b.comfy.upload_image(marked, f"{tag}-image.png")
            wf = workflow(model, approach)
            tpl = workflows.load_template(wf)
            mname = None
            req = request(model, approach)
            if has_tag(tpl, "mask"):           # Qwen's workflow takes the mask too; the Flux Edit ones have none
                m = imaging.prepare_mask(mask.crop(region.pil()), req.mask_grow, req.mask_blur).resize((gw, gh), Image.BILINEAR)
                mname = b.comfy.upload_image(m.convert("RGB"), f"{tag}-mask.png")
            p = workflows.GenParams(prompt=prompt, seed=seed, width=gw, height=gh)
            graph, out_node = b._graph(req, p, iname, mname, wf, force_plain=not (req.enhance and prompt_phase_nodes(tpl)),
                                       layout=layout)
            hist = b._wait(b.comfy.queue(graph), graph, wf, 0, 1, "", lambda *x, **k: None)
            rgb = b.comfy.output_images(hist, out_node)[0].convert("RGB")
            if models.BY_KEY[model].seam == "on":
                rgb = imaging.seam_correct(rgb, crop, mask.crop(region.pil()).resize(rgb.size, Image.BILINEAR))
        fid = f"{n:03d}"
        (out / "roh").mkdir(exist_ok=True)
        rgb.save(out / "roh" / f"{fid}.png")                        # the model's crop before any colour match (round 6)
        if layout:
            rgb = match_box(rgb, crop, mask, region)
        put_back(pics[name], rgb, mask, region, model, approach).save(out / "bilder" / f"{fid}.png")
        items[fid] = {"case": case + 1, "round": rnd, "photo": name, "subject": cases(rnd)[case][1], "shape": "gezeichnet" if drawn_mask(rnd, case, pics[name].size) is not None else cases(rnd)[case][2], "model": model,
                      "wording": wording, "seed": seed, "prompt": prompt, "size": [gw, gh],
                      "region": [region.x, region.y, region.w, region.h], "secs": round(time.time() - t0, 1)}
        left = (time.time() - t_start) / n * (len(todo) - n)
        print(f"{n}/{len(todo)} {model} {wording} case {case + 1} seed {seed}: {time.time() - t0:.0f} s"
              f"  (about {left / 60:.0f} min left)", flush=True)
        json.dump({"items": items}, open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump({"items": items, "order": shuffled(items)}, open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min: {len(items)} pictures in {out}\n"
          f"Next: python tests\\live_fill_flux.py rate", flush=True)


def latest(folder):
    if folder:
        return Path(folder)
    runs = sorted(p for p in BASE.iterdir() if (p / "key.json").exists() and not p.name.endswith("-dry")) if BASE.exists() else []
    if not runs:
        sys.exit(f"No test round in {BASE}")
    return runs[-1]


def cmd_rate(a):
    """One result at a time beside its input (the photo with the selection); model, wording and seed stay hidden."""
    import tkinter as tk
    from PIL import ImageTk
    out = latest(a.folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))
    items = key["items"]
    order = key.get("order") or shuffled(items)          # an aborted run has no order yet
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    root = tk.Tk()
    root.title("Fill Flux bewerten (blind)")
    root.configure(bg="#282828")
    st = {"i": next((k for k, f in enumerate(order) if not data.get(f, {}).get("wahl")), 0), "loading": False, "whole": False}
    faults = {code: tk.BooleanVar() for _, code, _ in FAULTS}
    choice, note = tk.StringVar(), tk.StringVar()
    top = tk.Label(root, bg="#282828", fg="#e6e6e6", font=("Segoe UI", 12, "bold"))
    top.pack(pady=(8, 4))
    row = tk.Frame(root, bg="#282828")
    row.pack()
    pics = [tk.Label(row, bg="#282828") for _ in range(2)]
    for p in pics:
        p.pack(side="left", padx=6)
    side = tk.Frame(root, bg="#282828")
    side.pack(pady=6)
    kw = dict(bg="#282828", selectcolor="#535353", activebackground="#282828", activeforeground="#ffffff",
              font=("Segoe UI", 11), command=lambda: save())
    tk.Radiobutton(side, text="gut (G)", variable=choice, value=GOOD, fg="#7bd389", **kw).pack(side="left", padx=12)
    tk.Radiobutton(side, text="schlecht (S)", variable=choice, value=BAD, fg="#f07b7b", **kw).pack(side="left", padx=12)
    tk.Button(side, text="Ganzes Bild (V)", command=lambda: whole()).pack(side="left", padx=12)
    ff = tk.Frame(root, bg="#282828")
    ff.pack(pady=2)
    tk.Label(ff, text="Fehler ankreuzen (Tasten 1–8, auch bei „gut“):", bg="#282828", fg="#cfcfcf",
             font=("Segoe UI", 10)).grid(row=0, column=0, columnspan=4, sticky="w")
    for k, (digit, code, text) in enumerate(FAULTS):
        tk.Checkbutton(ff, text=f"{digit}  {text}", variable=faults[code], bg="#282828", fg="#f0c674", selectcolor="#535353",
                       activebackground="#282828", activeforeground="#ffffff", font=("Segoe UI", 10),
                       command=lambda: save()).grid(row=1 + k // 4, column=k % 4, sticky="w", padx=8)
    nf = tk.Frame(root, bg="#282828")
    nf.pack(pady=4)
    tk.Label(nf, text="Notiz:", bg="#282828", fg="#cfcfcf").pack(side="left")
    ent = tk.Entry(nf, textvariable=note, bg="#535353", fg="#ffffff", insertbackground="#ffffff", width=90)
    ent.pack(side="left", padx=6)
    nav = tk.Frame(root, bg="#282828")
    nav.pack(pady=4)
    tk.Button(nav, text="← Zurück", command=lambda: go(-1)).pack(side="left")
    tk.Button(nav, text="Weiter →", command=lambda: go(1)).pack(side="left", padx=8)
    status = tk.Label(nav, bg="#282828", fg="#9a9a9a")
    status.pack(side="left", padx=16)

    def count():
        status.configure(text=f"bewertet: {sum(1 for f in order if data.get(f, {}).get('wahl'))}/{len(order)}  ·  gespeichert in {fout}")

    def show():
        fid = order[st["i"]]
        it = items[fid]
        top.configure(text=f"Bild {st['i'] + 1}/{len(order)}  ·  „{it['subject']}“   (links Eingabe mit Auswahl, rechts Ergebnis)")
        side_px = min((root.winfo_screenwidth() - 60) // 2, root.winfo_screenheight() - 330)
        st["photos"] = []
        for lbl, path in zip(pics, (out / "eingabe" / f"{it['case']:02d}.png", out / "bilder" / f"{fid}.png")):
            im = Image.open(path).convert("RGB")
            if not st["whole"]:
                im = im.crop(view_box(it["region"], im.size))
            im.thumbnail((side_px, side_px))
            ph = ImageTk.PhotoImage(im)
            st["photos"].append(ph)
            lbl.configure(image=ph)
        st["loading"] = True
        rec = data.get(fid, {})
        choice.set(rec.get("wahl", ""))
        note.set(rec.get("notiz", ""))
        for code, var in faults.items():
            var.set(code in rec.get("fehler", []))
        st["loading"] = False
        count()

    def save():
        if st["loading"]:
            return
        fid = order[st["i"]]
        data[fid] = {"wahl": choice.get(), "notiz": note.get().strip(), "fehler": [c for _, c, _ in FAULTS if faults[c].get()]}
        fout.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        count()

    def go(step):
        st["i"] = max(0, min(len(order) - 1, st["i"] + step))
        show()

    def whole():
        st["whole"] = not st["whole"]
        show()

    def key_press(e):
        if root.focus_get() is ent:
            return
        if e.char.lower() in ("g", "s"):
            choice.set(GOOD if e.char.lower() == "g" else BAD)
            save()
            root.after(250, lambda: go(1))
        elif e.keysym in ("Right", "Left"):
            go(1 if e.keysym == "Right" else -1)
        elif e.char.lower() == "v":
            whole()
        elif e.char in {d for d, _, _ in FAULTS}:
            var = faults[next(c for d, c, _ in FAULTS if d == e.char)]
            var.set(not var.get())
            save()

    note.trace_add("write", lambda *x: save())
    root.bind("<Key>", key_press)
    root.bind("<Button-1>", lambda e: root.focus_set() if e.widget in pics else None)
    root.state("zoomed")
    show()
    root.mainloop()


def summarize(key: dict, data: dict) -> str:
    """Per group: good, good without any fault ticked (user 9.11.: he often rates a picture good despite a tick), faults."""
    items = key["items"]

    def table(title, key_of, only=None):
        lines = ["", title, "", "| Gruppe | gut | fehlerfrei gut | gut trotz Fehler | " + " | ".join(t.split(" (")[0] for _, _, t in FAULTS) + " |",
                 "|---|---|---|---|" + "---|" * len(FAULTS)]
        groups: dict = {}
        for fid, it in (items if only is None else only).items():
            r = data.get(fid, {})
            if not r.get("wahl"):
                continue
            g = groups.setdefault(key_of(it), {"n": 0, "gut": 0, "clean": 0, **{c: 0 for _, c, _ in FAULTS}})
            g["n"] += 1
            good = r["wahl"] == GOOD
            g["gut"] += good
            g["clean"] += good and not r.get("fehler")
            for c in r.get("fehler", []):
                g[c] = g.get(c, 0) + 1
        for name in sorted(groups):
            g = groups[name]
            lines.append(f"| {name} | {g['gut']}/{g['n']} | {g['clean']}/{g['n']} | {g['gut'] - g['clean']} | "
                         + " | ".join(str(g[c]) for _, c, _ in FAULTS) + " |")
        return lines

    rated = sum(1 for f in items if data.get(f, {}).get("wahl"))
    lines = ["# Fill für Flux 3 und Flux 2", "", f"Bewertet: {rated} von {len(items)} Bildern (blind)."]
    lines += table("Je Modell und Satz (fit = „scaled to fit“, large = „as large as the red outline“; Runde 2: A = large, "
                   "C = natürliche Form, D = BFL-Upsampler, E = rote Fläche; + = mit „Add …“ davor; Runde 5: B1/B2 = Box im Ausschnitt mit Add/Place, B3/B4 = Box im ganzen Bild mit Add/Place):", lambda it: f"{it['model']} · {it['wording']}")
    lines += table("Je Modell:", lambda it: it["model"])
    if any(it.get("variant") for it in items.values()):          # round 6: the edge variants
        lines += table("Je Rand-Variante (heute, weich = Edge feather doppelt, groesser = Auswahl/Box 15 % größer, "
                       "farbe = Farbangleich umgeschaltet):", lambda it: it["variant"])
        lines += overhang_table(items)
    lines += table("Je Fall und Modell:", lambda it: f"{it['case']} {it['subject']} · {it['model']}")
    if any(it.get("round") == 7 and it.get("variant") for it in items.values()):   # round 7: Flux 3 heute against groesser
        box = {f: it for f, it in items.items() if is_box(it.get("approach", ""))}
        lines += table("Runde 7, Flux 3 je Fall und Rand:", lambda it: f"{it['case']:02d} {it['subject']} · {it['variant']}", box)
        lines += table("Runde 7, Flux 3 je Seed und Rand:", lambda it: f"Seed {it['seed']} · {it['variant']}", box)
    secs = {}
    for it in items.values():
        secs.setdefault(it["model"], []).append(it["secs"])
    lines += ["", "Zeit je Bild: " + "; ".join(f"{m} {sum(v) / len(v):.0f} s" for m, v in secs.items())]
    notes = [(items[f], r["notiz"]) for f, r in data.items() if r.get("notiz") and f in items]
    if notes:
        lines += ["", "Notizen:"] + [f"- {it['model']} {it['wording']}, Fall {it['case']} ({it['subject']}), Seed {it['seed']}: {t}"
                                     for it, t in notes]
    return "\n".join(lines) + "\n"


def cmd_summary(a):
    out = latest(a.folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))
    data = json.loads((out / "bewertung.json").read_text(encoding="utf-8")) if (out / "bewertung.json").exists() else {}
    text = summarize(key, data)
    (out / "ergebnis.md").write_text(text, encoding="utf-8")
    print(text)


def overhang_table(items: dict) -> list:
    """Round 6: per case and model how much the model changed beyond the selection (one row each, not per variant)."""
    rows, seen = [], set()
    for it in sorted(items.values(), key=lambda it: (it["case"], it["model"])):
        k = (it["case"], it["model"])
        if it.get("ueberstand") and k not in seen:
            seen.add(k)
            if not rows:
                rows = ["", "Überstand: Anteil der Pixel in %, die das Modell außerhalb der Auswahl verändert hat, je Abstand "
                            "vom Auswahlrand (in % der kürzeren Seite der Auswahl):", "",
                        "| Fall · Modell | " + " | ".join(f"{b.replace('-', ' bis ')} %" for b in it["ueberstand"]) + " |",
                        "|---|" + "---|" * len(it["ueberstand"])]
            rows.append(f"| {it['case']} {it['subject']} · {it['model']} | " + " | ".join(str(v) for v in it["ueberstand"].values()) + " |")
    return rows


def cmd_edges(a):
    folder = latest(a.folder)
    key = json.load(open(folder / "key.json", encoding="utf-8"))
    rnd = max([it.get("round", 1) for it in key["items"].values()] or [1])
    out = edges(folder, photos(Path(a.images), rnd))
    n = len(json.load(open(out / "key.json", encoding="utf-8"))["items"])
    each = f"{len(EDGE_VARIANTS)} edges each" if rnd != 7 else "Flux 3 with " + " and ".join(ROUND7_EDGES) + ", the others heute"
    print(f"{n} pictures ({each}) in {out}\nNext: python tests\\live_fill_flux.py rate {out}")


def _list(text: str) -> list:
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def cmd_merge(a):
    folders = [Path(f) if Path(f).is_absolute() else BASE / f for f in a.folders]
    missing = [str(f) for f in folders if not (f / "key.json").exists()]
    if missing:
        sys.exit(f"No key.json in {', '.join(missing)}")
    out = BASE / (time.strftime("%Y%m%d-%H%M%S") + "-zusammen")
    key = merge(folders, out)
    print(f"{len(key['items'])} pictures in {out}\nNext: python tests\\live_fill_flux.py rate")


def cmd_open9(a):
    """Every case of rounds 8 and 9 as its own PhotoCraft document (the 2 MP photo as it is, so the selection fits it),
    named after what to mark: lp-C01_Kopf-des-Mannes.png (as live_minimax_fill_multi.py open2)."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    exchange.mkdir(parents=True, exist_ok=True)
    have = [str(d.get("name", "")) for d in pc.session().get("documents", [])]
    for i, (photo, text, *_rest) in enumerate(CASES8):
        name = f"{R9_PREFIX}C{i + 1:02d}_{LABELS8[i]}.png"
        if any(h.startswith(f"{R9_PREFIX}C{i + 1:02d}_") for h in have):
            print(f"{name}: already open", flush=True)
            continue
        with Image.open(Path(a.images) / photo) as im:
            im.convert("RGB").save(exchange / name)
            size = im.size
        pc.open(name)
        print(f"{name}: {size[0]}x{size[1]}  ({text})", flush=True)


def cmd_grab9(a):
    """Reads the selection of every open lp-C* document into data/fill-flux-test/r9-masken (as a run reads it)."""
    import live_remove_name as lrn
    pc, exchange = lrn.photocraft()
    br = Bridge(pc, None, exchange)
    MASKS9.mkdir(parents=True, exist_ok=True)
    for d in pc.session().get("documents", []):
        name = str(d.get("name", ""))
        if not name.startswith(R9_PREFIX + "C"):
            continue
        cid = name[len(R9_PREFIX):].split("_")[0]
        pc.activate(d.get("index"))
        try:
            _src, mask = br._export(d.get("index"), f"grab-{cid}", need_mask=True)
        except Exception as e:      # noqa: BLE001  PhotoCraft says "no selection": report it, go on with the others
            print(f"{cid}: no selection ({str(e)[-60:]}), nothing saved", flush=True)
            continue
        finally:
            br._cleanup()
        share = float((np.asarray(mask) > 127).mean())
        if share == 0 or share > 0.95:
            print(f"{cid}: no selection drawn (or all selected), nothing saved", flush=True)
            continue
        mask.point(lambda v: 255 if v > 127 else 0).save(MASKS9 / f"{cid}.png")
        print(f"{cid}: saved, {100 * share:.1f} % of the picture  ({name})", flush=True)
    missing = [f"C{i + 1:02d}" for i in range(len(CASES8)) if not (MASKS9 / f"C{i + 1:02d}.png").exists()]
    print("\nMissing: " + (", ".join(missing) if missing else "none"), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("preview", "run"):
        s = sub.add_parser(name)
        s.add_argument("--images", required=True, help="the folder with the 2 MP test photos")
        if name == "run":
            s.add_argument("--dry", action="store_true", help="everything but ComfyUI: the crop comes back unchanged")
            s.add_argument("--round", type=int, default=1, choices=(1, 2, 3, 4, 5, 6, 7, 8, 9), help="9: LanPaint (LP2), Qwen with R against LanPaint with 2 and 5 thinking steps on the cases of round 8, 30 pictures, needs ComfyUI-LanPaint; 8: REPLACING objects (LP1a), Qwen, Flux 2 and Flux 3 each with today's sentence (H) and a replace-aware one (R) on 10 cases, 60 pictures, raw results kept; 7: new photos (testpics magnific 3\\2MP), Flux 3 B2 on 13 cases x 2 seeds plus Flux 2 C, Qwen and Fibo on 7 cases, 47 pictures; 6: the soft edge, Flux 2 C and Flux 3 B2, 14 pictures, raw results kept for \"edges\"; 5: Flux 3 with the box <obj_1> (B1 to B4) and Flux 2 C, 35 pictures (40 with case 12); 4: Flux 2 with C and C+ on 7 cases (8 before case 12 was dropped), 14 pictures; 2: the new prompt approaches A, C, D, E; 3: Flux 3 with A, A+, E, E+ (+ = \"Add ...\")")
            s.add_argument("--url", default="", help="the ComfyUI address (default: config.toml of PCCOMFY_HOME), e.g. http://<ip of PC C>:8188")
            s.add_argument("--models", default="", help="only these models, e.g. flux2 or flux3,flux2")
            s.add_argument("--approaches", default="", help="only these approaches or wordings, e.g. A,C,D,E")
            s.add_argument("--seeds", default="", help="only these seeds, e.g. 11")
            s.add_argument("--cases", default="", help="only these cases (from 1), e.g. 1,3,6,7,9,10,11; case 12 is dropped (DROPPED_CASES)")
            s.add_argument("--keep-dropped", action="store_true", help="bring back the dropped cases (a round as it ran before 11.11.)")
    for name in ("rate", "summary"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    s = sub.add_parser("edges", help="round 6: lay the raw results back with every edge variant (no GPU), for one blind rating")
    s.add_argument("folder", nargs="?", help="the round 6 folder (default: the newest)")
    s.add_argument("--images", required=True, help="the folder with the 2 MP test photos")
    s = sub.add_parser("open9", help="rounds 8, 9: each case as a PhotoCraft document, he draws the selection")
    s.add_argument("--images", required=True, help="the folder with the 2 MP test photos")
    sub.add_parser("grab9", help="rounds 8, 9: read his selections into data\fill-flux-test\r9-masken")
    s = sub.add_parser("merge", help="several runs of one round as one folder, for one blind rating")
    s.add_argument("folders", nargs="+", help="the run folders (names in data\\fill-flux-test or full paths)")
    a = ap.parse_args()
    {"preview": cmd_preview, "run": cmd_run, "rate": cmd_rate, "summary": cmd_summary, "merge": cmd_merge, "edges": cmd_edges,
     "open9": cmd_open9, "grab9": cmd_grab9}[a.cmd](a)


if __name__ == "__main__":
    main()
