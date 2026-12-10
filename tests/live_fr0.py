r"""Manual check (not part of run_all.py): FR0, the test before Fill with reference is built (docs/plan/fill-mit-referenz.md,
"Test zuerst"; user 5.12. evening: "Claude wählt aus" for the pictures, 2C: Qwen's Fill sentence "fit" on more cases).

    python tests\live_fr0.py list [--only F,Q] [--seeds 1]    the cases and the GPU time
    python tests\live_fr0.py run --dry                         every graph built against a fake ComfyUI, nothing queued
    python tests\live_fr0.py run [--into <folder>] [--only F] [--seeds 1]    the GPU run (remind the user first)
    python tests\live_teststrecke.py rate <folder>             rating page

Same machinery as tests/live_t1_nachtest.py (photos of T1 in D:\testpics\testpics8 hires, data\teststrecke-t1), at 2 MP.

Parts:
  F  Fill with reference, 6 cases x 5 forms x seeds:
       flux3-box   Flux 3 as today's Insert reference (the box, BBOX)
       flux3-rot   Flux 3 with a red outline in the picture, run as Multi (does it avoid the zoom of N5?)
       qwen-rot, flux2-rot   the red outline as in N7
       minimax-rot  the red outline in MiniMax's official prompt form ("<Picture 2> shows ...")
  Q  Qwen Fill without a reference: today's size sentence (edge to edge) against "scaled to fit it", on the 6 boxes as
     selections and the three Fill cases of N6 (p01, p10, p11), x seeds
  P  only with --only P (user 5.12. evening, after FR0: the red line stayed in 9 of 12 Flux 3 pictures): Flux 3 with
     the red outline, the order to remove the outline moved to the front of the prompt; 6 cases x seeds (--seeds 1 = 6)
  P2 only with --only P2 (user 5.12. evening, after P: the line was gone, but both cats sat somewhere else): the place
     first, then a firmer order to remove the outline; 6 cases x seeds

Cases of F: p03 armchair and p04 cat (T1), and four new ones Claude chose (no reference picture of a sign exists, so the
wall case is a clock): a woman sitting on the sofa (p17, a portrait of D:\testpics\testpics5 persons), a cat on the
cobblestones (p10), a mug on the coffee table (p02), a cuckoo clock on the wall (p03).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_t1_nachtest as nt  # noqa: E402  (imports live_teststrecke first: it isolates PCCOMFY_HOME)

from pccomfy import bridge  # noqa: E402

t1 = nt.t1
SEED = nt.SEED
SIZE = "2"
PERSONS = Path(r"D:\testpics\testpics5 persons")
# reference pictures that are no T1 object
EXTRA = {"fr0-woman": {"id": "fr0-woman", "name": "woman", "src": str(PERSONS / "christina-wocintechchat-com-m-0Zx1bDv5BNY-unsplash.jpg")}}
# (case, photo id, box (fractions), reference id, the object as typed, the object for MiniMax, where it goes)
NEW = (
    ("woman", "taan-huyn-cNEPyUGNnPM-unsplash", (0.45, 0.30, 0.70, 0.62), "fr0-woman",
     "the woman from image 2 sitting on the sofa", "the woman", "she sits on the sofa"),
    ("cat", "michelle-mason-DvBNqZO87sE-unsplash", (0.62, 0.80, 0.80, 0.93), "s1-15-cat",
     "the cat from image 2 sitting on the cobblestones", "the cat", "the cat sits on the cobblestones in front of the car"),
    ("mug", "alef-morais-xVP_8RVbNvA-unsplash", (0.56, 0.49, 0.64, 0.59), "s1-18-ceramic-mug",
     "the mug from image 2 standing on the coffee table", "the ceramic mug", "the mug stands on the coffee table"),
    ("clock", "de-an-sun-Q5MKKu9X3K0-unsplash", (0.30, 0.22, 0.52, 0.42), "s2-14-cuckoo-clock",
     "the cuckoo clock from image 2 hanging on the wall", "the cuckoo clock", "the clock hangs on the wall above the cabinet"),
)
# the two insert cases of T1 (the object for MiniMax and where it goes; the typed text is T1's)
T1_CASES = {"p03": ("the armchair", "the armchair stands on the floor"), "p04": ("the cat", "the cat sits on the ground")}
OUTLINE = ("Place {obj} inside the red outline, scaled and blended into the scene (light, shadows, perspective). "
           "Do not change anything outside the red outline. Also remove the red outline itself.")      # as N7
OUTLINE_FIRST = ("Remove the red outline completely, no red line may remain in the result. Place {obj} where the red "
                 "outline was, scaled and blended into the scene (light, shadows, perspective). Do not change anything "
                 "outside that area.")                                                       # part P
OUTLINE_MIXED = ("Place {obj} inside the red outline, exactly where the outline is, scaled and blended into the scene "
                 "(light, shadows, perspective). Then remove the red outline completely, no red line may remain in the "
                 "result. Do not change anything outside the red outline.")                  # part P2
MINIMAX_OUTLINE = ("<Picture 1> is the base photo with a red outline; <Picture 2> shows {obj}. In <Picture 1>, {task}, inside "
                   "the red outline, using the object from <Picture 2> with its shape, colour, material and proportions "
                   "unchanged. It is lit and scaled to match the light and perspective of <Picture 1>, with natural contact "
                   "shadows. The red outline is gone. Everything else in <Picture 1> stays unchanged, including the camera "
                   "position and the framing.")


def article(obj: str) -> str:
    """ "the armchair" -> "an armchair": the object as a Fill text without a reference."""
    rest = obj.split(" ", 1)[1]
    return ("an " if rest[:1].lower() in "aeiou" else "a ") + rest


def fill_cases(js: list, src: dict) -> list[tuple]:
    """(case, job at 2 MP as "insert", object for MiniMax, task) for the six cases of part F."""
    photos = {p["id"]: (n, p) for n, p in enumerate(src["photos"], 1)}
    out = []
    for ph, (mobj, task) in T1_CASES.items():
        j = nt.base_job(js, ph, "insert")
        out.append((f"{ph}-{'armchair' if ph == 'p03' else 'cat'}", (j[0], j[1], j[2], SIZE, "insert", j[5]), mobj, task))
    for case, pid, box, ref, typed, mobj, task in NEW:
        n, p = photos[pid]
        x = {"on": True, "prompt": typed, "objects": [ref], "box": list(box)}
        out.append((f"p{n:02d}-{case}", (f"p{n:02d}-{SIZE}-insert-fr0", "", p, SIZE, "insert", x), mobj, task))
    return out


def make_cases(js: list, src: dict, seeds: int = 3, probe: bool = False, probe2: bool = False) -> list[dict]:
    out = []

    def add(part, tag, mk, job, prompt, k, **kw):
        out.append(dict(id=f"{part}-{tag}-{mk}-s{k + 1}", part=part, mk=mk, job=job, prompt=prompt, seed=SEED + k, **kw))

    fc = fill_cases(js, src)
    for case, job, mobj, task in fc:                                                         # F
        typed = job[5]["prompt"]
        obj = bridge.box_fill_text(typed)
        for k in range(seeds):
            add("F", f"{case}-box", "flux3", job, typed, k, what="Fill with reference: Kasten (Insert reference heute)")
            for mk in ("flux3", "qwen", "flux2"):
                add("F", f"{case}-rot", mk, job, OUTLINE.format(obj=obj), k, outline=True,
                    what="Fill with reference: rote Umrandung (wie N7)")
            add("F", f"{case}-rot", "minimax", job, MINIMAX_OUTLINE.format(obj=mobj, task=task), k, outline=True,
                what="Fill with reference: rote Umrandung, offizielle MiniMax-Form")
        if probe:                                                                            # P
            for k in range(seeds):
                add("P", f"{case}-vorne", "flux3", job, OUTLINE_FIRST.format(obj=obj), k, outline=True,
                    what="Flux 3, rote Umrandung, Satz zum Entfernen vorne")
        if probe2:                                                                           # P2
            for k in range(seeds):
                add("P2", f"{case}-gemischt", "flux3", job, OUTLINE_MIXED.format(obj=obj), k, outline=True,
                    what="Flux 3, rote Umrandung, erst der Ort, dann Entfernen")
    fills = []                                                                              # Q
    for case, job, mobj, _task in fc:
        x = job[5]
        b = x["box"]
        shape = {"type": "rect", "pts": [[b[0], b[1]], [b[2], b[3]]]}
        fills.append((case, (job[0], "", job[2], SIZE, "fill", {"on": True, "prompt": article(mobj),
                                                                  "shape": shape})))
    for ph in ("p01", "p10", "p11"):
        j = nt.base_job(js, ph, "fill")
        fills.append((f"{ph}-n6", (j[0], j[1], j[2], SIZE, "fill", j[5])))
    for case, job in fills:
        for k in range(seeds):
            add("Q", f"{case}-heute", "qwen", job, job[5]["prompt"], k, what="Qwen Fill, heutiger Größensatz (edge to edge)")
            add("Q", f"{case}-fit", "qwen", job, job[5]["prompt"], k, fill_tpl=bridge.FILL_PROMPT,
                what="Qwen Fill, Satz „scaled to fit it“")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "run"):
        s = sub.add_parser(name)
        s.add_argument("--only", help="parts, e.g. F or Q")
        s.add_argument("--seeds", type=int, default=3, help="seeds per case and form (3 = as the window's x3)")
        if name == "run":
            s.add_argument("--dry", action="store_true")
            s.add_argument("--into")
    a = ap.parse_args()
    parts = {x.strip().upper() for x in (a.only or "").split(",")}
    mk = lambda js, src: make_cases(js, src, a.seeds, "P" in parts, "P2" in parts)      # noqa: E731
    sys.exit(nt.cmd_list(a, mk) if a.cmd == "list" else nt.cmd_run(a, mk, EXTRA, tag="fr0"))


if __name__ == "__main__":
    main()
