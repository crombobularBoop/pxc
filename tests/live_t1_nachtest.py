r"""Manual check (not part of run_all.py): the re-run of T1 (user 5.12., docs/tests/t1-extrem-ergebnis.md section 7):
the same photos and marks as tests/live_t1_extrem.py (data\teststrecke-t1\auftrag.json), one size each (4 MP where T1 had
it), with the fixes of 5.12. and the prompt variants to compare.

    python tests\live_t1_nachtest.py list               the cases
    python tests\live_t1_nachtest.py run --dry          every graph built against a fake ComfyUI, nothing queued
    python tests\live_t1_nachtest.py run [--into <folder>] [--only N3,N6]   the GPU run (remind the user first)
    python tests\live_teststrecke.py rate <folder>       rating page (tab "T1 Funktionen")

Parts:
  N1  Multi with the image names the model understands (fix 5.12.): Qwen, MiniMax
  N2  Multi: his text (A) against his improved text plus a size and perspective sentence (B); MiniMax also C, its
      official prompt form (MiniMax-H3-Image skill: picture roles, final state, "everything else stays")
  N3  Scribble with the sentence the window puts into the field (T1 sent only the bare word)
  N4  Edit with and without "keep the layout"
  N5  Insert reference p03 with three seeds (did Flux 3 zoom by chance?)
  N6  Fill: today's size sentence of the model against the other one (Qwen, Flux 2)
  N7  Multi with a selection for Qwen and Flux 2: a red outline in the picture, like Fill
  N8  MiniMax remove edits: plain text, with its prompt writer, and its official prompt form
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_t1_extrem as t1  # noqa: E402  (imports live_teststrecke first: it isolates PCCOMFY_HOME)
from PIL import ImageDraw  # noqa: E402

from pccomfy import bridge, models  # noqa: E402

ts = t1.ts
SEED = ts.SEED

MULTI_KEEP = (" Keep its real size and proportions and match the light and perspective of image 1, standing on the ground "
              "or on a surface. Do not change anything else in image 1.")
LAYOUT = " Keep the layout, the structure and the perspective of the picture."
# his own wording for the gnome (bewertung p05-8-multi-minimax) and better places for the others
BETTER = {
    "p05": "put the gnome from image 2 standing on the ground next to the door, on the right side of the door",
    "p17": "Put the striped sneakers from image 2 on the floor next to the lamp",
}
MINIMAX_MULTI = ("<Picture 1> is the base photo; <Picture 2> shows {obj}. In <Picture 1>, {task}, using the object from "
                 "<Picture 2> with its shape, colour, material and proportions unchanged. It is lit and scaled to match the "
                 "light and perspective of <Picture 1>, with natural contact shadows. Everything else in <Picture 1> stays "
                 "unchanged, including the camera position and the framing.")
MULTI_OBJ = {"p01": ("a brass telescope", "the brass telescope stands behind the fence"),
             "p05": ("a garden gnome", "the garden gnome stands on the ground to the right of the door"),
             "p13": ("a blue mug", "the blue mug stands where the ice cream cones were"),
             "p17": ("striped sneakers", "the striped sneakers stand on the floor next to the lamp")}
MINIMAX_REMOVE = ("<Picture 1> is the photo. In <Picture 1>, {what} gone and the places where {it} stood are filled with the "
                  "surrounding scene, so background, ground and textures continue naturally. Everything else in <Picture 1> "
                  "is unchanged: the same framing, the same canvas, the same people and objects.")
REMOVE_EDITS = {"p01": ("the fence is", "it"), "p07": ("all people and animals are", "they")}
RED = (225, 30, 30)


def base_job(js: list, photo: str, fid: str) -> tuple:
    """The T1 job of this photo and function at 4 MP, else the smallest size it had."""
    cand = [j for j in js if j[0].startswith(photo + "-") and j[4] == fid]
    if not cand:
        raise SystemExit(f"T1 has no {fid} on {photo}")
    return sorted(cand, key=lambda j: (j[3] != "4", t1.SIZES.index(j[3])))[0]


def cases(js: list) -> list[dict]:
    """Every case: id, part, model, the T1 job it copies, the prompt and the changes to the request."""
    out = []

    def add(part, tag, mk, job, prompt, **kw):
        jid = f"{part}-{job[0].split('-')[0]}-{tag}-{mk}"
        out.append(dict(id=jid, part=part, mk=mk, job=job, prompt=prompt, **kw))

    for ph in ("p01", "p05", "p10", "p13", "p17"):                           # N1
        j = base_job(js, ph, "multi")
        for mk in ("qwen", "minimax"):
            add("N1", "tags", mk, j, j[5]["prompt"], what="Multi, Bildname in der Form des Modells")
    for ph in ("p01", "p05", "p13", "p17"):                                  # N2
        j = base_job(js, ph, "multi")
        for mk in ("flux3", "flux2", "qwen", "minimax"):
            add("N2", "A", mk, j, j[5]["prompt"], what="Multi A: dein Text")
            if mk == "minimax":
                obj, task = MULTI_OBJ[ph]
                add("N2", "C", mk, j, MINIMAX_MULTI.format(obj=obj, task=task), what="Multi C: offizielle MiniMax-Form")
            else:
                add("N2", "B", mk, j, BETTER.get(ph, j[5]["prompt"]).rstrip(".") + "." + MULTI_KEEP,
                    what="Multi B: dein verbesserter Text + Größe/Perspektive")
    for ph in ("p02", "p03", "p08", "p10"):                                  # N3
        j = base_job(js, ph, "scribble")
        for mk in ("flux3", "flux2", "qwen", "fibo", "minimax"):
            add("N3", "satz", mk, j, models.SKETCH_SCRIBBLE.replace(models.SKETCH_MARK, j[5]["prompt"].strip().rstrip(".")),
                what="Scribble mit dem Satz aus dem Fenster")
    for ph in ("p04", "p16"):                                                # N4
        j = base_job(js, ph, "edit")
        for mk in ("flux3", "qwen", "minimax"):
            add("N4", "ohne", mk, j, j[5]["prompt"], what="Edit ohne Zusatz")
            add("N4", "layout", mk, j, j[5]["prompt"].rstrip().rstrip(".") + "." + LAYOUT, what="Edit + keep the layout")
    j = base_job(js, "p03", "insert")                                        # N5
    j2 = (j[0], j[1], j[2], "2", j[4], j[5])
    for k in range(3):
        add("N5", f"seed{k + 1}", "flux3", j2, j[5]["prompt"], seed=SEED + k, what=f"Insert reference, Seed {SEED + k}")
    for ph in ("p01", "p10", "p11"):                                         # N6
        j = base_job(js, ph, "fill")
        for mk in ("qwen", "flux2"):
            add("N6", "heute", mk, j, j[5]["prompt"], what="Fill, heutiger Größensatz (edge to edge)")
            add("N6", "fit", mk, j, j[5]["prompt"], fill_tpl=bridge.FILL_PROMPT, what="Fill, Satz „scaled to fit it“")
    for ph in ("p03", "p04"):                                                # N7
        j = base_job(js, ph, "insert")
        for mk in ("qwen", "flux2"):
            obj = j[5]["prompt"]
            add("N7", "rot", mk, j, f"Place {bridge.box_fill_text(obj)} inside the red outline, scaled and blended into the scene (light, shadows, "
                f"perspective). Do not change anything outside the red outline. Also remove the red outline itself.",
                outline=True, what="Multi mit Auswahl: rote Umrandung wie bei Fill")
    for ph, (what, it) in REMOVE_EDITS.items():                              # N8
        j = base_job(js, ph, "edit")
        add("N8", "A", "minimax", j, j[5]["prompt"], what="MiniMax Edit: Text wie getippt")
        add("N8", "writer", "minimax", j, j[5]["prompt"], enhance=True, what="MiniMax Edit: mit Prompt-Schreiber")
        add("N8", "C", "minimax", j, MINIMAX_REMOVE.format(what=what, it=it), what="MiniMax Edit: offizielle Form")
    return out


def build(app, c: dict, objs: dict):
    jid, _mk, ph, size, fid, x = c["job"]
    x = dict(x, prompt=c["prompt"])
    if c.get("outline"):                 # N7: the insert box as a red outline in the picture, run as Multi without a box
        fid = "multi"
    job = (jid, c["mk"], ph, size, fid, x)
    req, pic, sel, prev = t1.build_case(app, job, objs)
    if fid == "insert" or c.get("outline"):
        ids = list(x.get("objects") or [])[:1]
        req.refs = [ts.load(Path(objs[i]["src"])) for i in ids]
    if c.get("outline"):
        box = t1.box_mask(pic.size, x["box"]).getbbox()
        pic = pic.copy()
        w = max(3, round(max(pic.size) / 300))
        ImageDraw.Draw(pic).rectangle(box, outline=RED, width=w)
        prev = pic.copy()
        prev.thumbnail((t1.PREVIEW_MAX, t1.PREVIEW_MAX))
        req.bbox = False
        sel = None
    m = models.BY_KEY[c["mk"]]
    if req.refs:
        req.tag_style = m.tag_style or ""
    if "enhance" in c:
        req.enhance = c["enhance"]
    if "seed" in c:
        req.params = replace(req.params, seed=c["seed"])
    return req, pic, sel, prev


def run_case(comfy, c, req, pic, sel):
    if not c.get("fill_tpl"):
        return ts.run_one(comfy, req, pic, sel)
    old = bridge.fill_prompt
    tpl = c["fill_tpl"]
    bridge.fill_prompt = lambda text, mask, workflow=None: tpl.format(text=text.strip().rstrip(".!"), shape=bridge._shape(mask))
    try:
        return ts.run_one(comfy, req, pic, sel)
    finally:
        bridge.fill_prompt = old


def selected(a, all_cases):
    only = {p.strip().upper() for p in (a.only or "").split(",") if p.strip()}
    return [c for c in all_cases if not only or c["part"] in only]


def cmd_list(a, make_cases=None):
    """make_cases(js, src) -> cases: another script's cases on the same machinery (tests/live_fr0.py)."""
    order, src = t1.load_order()
    js = t1.jobs(order, src)[0]
    cs = selected(a, make_cases(js, src) if make_cases else cases(js))
    for c in cs:
        print(f"  {c['id']:28} {c['job'][3]:>4}  {c['what']}  | {c['prompt'][:90]}")
    secs = sum(t1.SECS.get(c["mk"], 30) * (2 if c.get("enhance") else 1) for c in cs)
    print(f"{len(cs)} pictures, about {secs / 60:.0f} min GPU")


def cmd_run(a, make_cases=None, extra_objs=None, tag="t1n"):
    """make_cases, extra_objs (reference pictures that are no T1 object) and the folder tag: for tests/live_fr0.py."""
    if not ts.comfy_up():
        sys.exit(f"ComfyUI is not running ({ts.URL}).")
    order, src = t1.load_order()
    js = t1.jobs(order, src)[0]
    cs = selected(a, make_cases(js, src) if make_cases else cases(js))
    objs = {**t1.objects_by_id(src), **(extra_objs or {})}
    real = ts.ComfyUI(ts.URL)
    app = ts.base.make_app(ts.URL)
    app.inv = ts.make_inventory(real)
    out = (Path(a.into) if a.into else ts.OUT / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S") + "-" + tag)).resolve()
    for sub in ("eingabe", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    cs.sort(key=lambda c: c["mk"])       # fewer model swaps
    failed, last = 0, None
    for i, c in enumerate(cs, 1):
        if c["id"] in recs and "error" not in recs[c["id"]]:
            continue
        rec = {"block": "T1", "model": models.BY_KEY[c["mk"]].label, "model_key": c["mk"], "part": c["part"],
               "function": f"{c['part']} · {c['what']} · {c['job'][2]['file']}", "prompt": c["prompt"], "t1": c["job"][0]}
        t0 = time.time()
        try:
            req, pic, sel, prev = build(app, c, objs)
            prev.save(out / "eingabe" / f"{c['id']}.png")
            comfy = ts.T.FakeComfy() if a.dry else real
            if not a.dry and last is not None and c["mk"] != last:
                ts.free_memory(real)
            last = c["mk"]
            res, run = run_case(comfy, c, req, pic, sel)
        except Exception as e:                   # noqa: BLE001  one failing picture must not stop the round
            failed += 1
            rec["error"] = f"{type(e).__name__}: {e}"
            recs[c["id"]] = rec
            rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{i}/{len(cs)} {c['id']}: FAILED {rec['error'][:300]}", flush=True)
            if not a.dry and not t1.wait_for_comfy():
                app.root.destroy()
                sys.exit(f"ComfyUI does not answer any more; go on with --into \"{out}\"")
            last = None
            continue
        rec.update(seconds=round(time.time() - t0, 1), got=list(res.size), sent=run.get("size"), in_size=list(pic.size))
        if a.dry:
            graphs = comfy.graphs
            texts = sorted({v for g in graphs for n in g.values() if isinstance(n, dict)
                            for v in n.get("inputs", {}).values() if isinstance(v, str) and len(v) > 25 and " " in v
                            and (n.get("_meta", {}).get("title", "").startswith("pc:") or "Layout" in n.get("class_type", ""))})
            print(f"{i}/{len(cs)} {c['id']}: {len(graphs)} graph(s), in {pic.size}, out {res.size} | {' || '.join(t[:160] for t in texts)}",
                  flush=True)
            continue
        res.save(out / "bilder" / f"{c['id']}.png")
        recs[c["id"]] = rec
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(cs)} {c['id']}: {res.size[0]}x{res.size[1]}, {rec['seconds']} s", flush=True)
    app.root.destroy()
    if a.dry:
        import shutil
        shutil.rmtree(out, ignore_errors=True)
    print(f"\nDONE: {len(cs)} cases, {failed} failed, in {out}")
    if not a.dry:
        print(f"Next: python tests\\live_teststrecke.py rate \"{out}\"")
    return failed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "run"):
        s = sub.add_parser(name)
        s.add_argument("--only", help="parts, e.g. N1,N3")
        if name == "run":
            s.add_argument("--dry", action="store_true")
            s.add_argument("--into")
    a = ap.parse_args()
    sys.exit(cmd_list(a) if a.cmd == "list" else cmd_run(a))


if __name__ == "__main__":
    main()
