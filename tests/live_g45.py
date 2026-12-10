r"""Manual check (not part of run_all.py): G45, Qwen Fill Selection with a reference image draws too dark (user 8.12.:
"qwen fill selection mit image macht wieder zu dunkle flecken. wie optimieren?", choice C: probe first, then decide).

Every case runs twice with the same seed: A as the window does today, B with the shift and tone fix that Qwen Fill with an
empty field and Remove already get (bridge.Request.fill_fix). B is a run of its own (ComfyUI did not answer it from its cache, 8.12.). Rate blind on the rating page.

    python tests\live_g45.py list [--seeds 2] [--text]      --text: Fill with a text, Qwen and Flux 3 (user 8.12.)
    python tests\live_g45.py run --dry                      every graph built against a fake ComfyUI, nothing queued
    python tests\live_g45.py run [--into <folder>] [--seeds 2]    the GPU run (remind the user first)
    python tests\live_teststrecke.py rate <folder>          rating page
    python tests\live_g45.py blind <folder>                 the blind page as in the edges rounds (user 8.12.: "mit
                                                         leertaste zwischen original und ergebnis switchen"), then
    python tests\live_minimax_fill_multi.py webrate <folder>\blind --port 8775

With --text (user 8.12.: "für fill mit text testen, auch bei flux", by script): the same six places as Fill Selection with
a text ("a ceramic mug", FR0 part Q's form), no image, with Qwen and Flux 3. Flux 3 already fits brightness and contrast to
the outside of the box (imaging.match_outside); its B adds the shift and tone fix on top.

With --hard (user 8.12., with --text): C = Layer mask "hard (from selection)" (his "hard edge"; Edge feather 0 % changed
nothing for Qwen, pixel for pixel), D = that plus the fix. The layer mask never reaches the graph: C and D take ComfyUI's picture of the same case once (a memo per case, model and seed), so
they cost the GPU of one picture. Run them --into the folder of the --text run, it skips A and B and adds C and D.

With --empty (user 8.12.: "die weiche kante bei flux 3 auch wie bei qwen machen, und nochmal testen. wichtig ist:
keine kanten"): Flux 3 Fill with an empty field at the same six places; one picture each, put in three ways: E = the edge
from 10 % inside (till 8.12.), F = outside like Qwen with Flux 3's Edge feather 10 %, G = outside with Qwen's 4 %.

Cases: the six of FR0 part F (docs/plan/fill-mit-referenz.md), as Fill Selection with the reference image in its slot and
the prompt in the window's form ("the mug from image 2 standing on the coffee table"), at 2 MP. Only PC A (photos on D:).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_fr0 as fr0  # noqa: E402  (imports live_teststrecke first: it isolates PCCOMFY_HOME)

from PIL import Image  # noqa: E402

from pccomfy import models  # noqa: E402

nt, ts = fr0.nt, fr0.nt.ts
# the two T1 cases in the window's form (FR0's NEW cases already are)
T1_TEXT = {"p03-armchair": "the armchair from image 2 standing on the floor", "p04-cat": "the cat from image 2 sitting on the ground"}


def make_cases(js: list, src: dict, seeds: int = 2, text: bool = False, hard: bool = False, empty: bool = False) -> list[dict]:
    out = []
    for case, job, mobj, _task in fr0.fill_cases(js, src):
        if empty:
            b = job[5]["box"]
            shape = {"type": "rect", "pts": [[b[0], b[1]], [b[2], b[3]]]}
            fjob = (job[0], "", job[2], fr0.SIZE, "fill", {"on": True, "prompt": "", "shape": shape})
            for k in range(seeds):
                for form, outside, feather, what in (("E", False, None, "Kante ab 10 % innen (bisher)"),
                                                     ("F", True, None, "Kante außen, Edge feather 10 %"),
                                                     ("G", True, 4.0, "Kante außen, Edge feather 4 % (Qwen)")):
                    out.append(dict(id=f"G45E-{case}-flux3-s{k + 1}-{form}", part="G45E", mk="flux3", job=fjob, prompt="",
                                    seed=fr0.SEED + k, outside=outside, feather=feather, memo=f"empty-{case}-{k}",
                                    what=f"Flux 3 Fill leer, {what}"))
            continue
        x = job[5]
        b = x["box"]
        shape = {"type": "rect", "pts": [[b[0], b[1]], [b[2], b[3]]]}
        if text:
            words = fr0.article(mobj)
            fjob = (job[0], "", job[2], fr0.SIZE, "fill", {"on": True, "prompt": words, "shape": shape})
            for mk in ("qwen", "flux3"):
                for k in range(seeds):
                    forms = (("C", False, True), ("D", True, True)) if hard else (("A", False, False), ("B", True, False))
                    for form, fix, hard_edge in forms:
                        what = ("harte Maske (Auswahl)" + (" + " if fix else ", ohne ") + "Helligkeitsausgleich") if hard_edge else (
                            "mit Helligkeitsausgleich" if fix else "wie heute")
                        out.append(dict(id=f"G45T-{case}-{mk}-s{k + 1}-{form}", part="G45T", mk=mk, job=fjob, prompt=words,
                                        seed=fr0.SEED + k, fix=fix, hard=hard_edge, memo=f"{case}-{mk}-{k}",
                                        what=f"{models.BY_KEY[mk].label} Fill mit Text, {what}"))
            continue
        words = T1_TEXT.get(case, x["prompt"])
        fjob = (job[0], "", job[2], fr0.SIZE, "fill", {"on": True, "prompt": words, "shape": shape,
                                                       "objects": list(x.get("objects") or [])[:1]})
        for k in range(seeds):
            for form, fix in (("A", False), ("B", True)):
                out.append(dict(id=f"G45-{case}-s{k + 1}-{form}", part="G45", mk="qwen", job=fjob, prompt=words,
                                seed=fr0.SEED + k, fill_ref=True, fix=fix,
                                what="Qwen Fill mit Bild, " + ("mit Helligkeitsausgleich" if fix else "wie heute")))
    return out


_build = nt.build


def build(app, c: dict, objs: dict):
    """The Fill request of the harness, plus the reference image in Fill's slot as the window sends it."""
    req, pic, sel, prev = _build(app, c, objs)
    req.fill_fix = bool(c.get("fix"))
    if c.get("hard"):
        req.layer_mask = "selection"   # Layer mask "hard (from selection)" (user 8.12.)
    MEMO["key"] = c.get("memo")
    if "outside" in c:
        req.blend_outside = bool(c["outside"])
        if c.get("feather") is not None:
            req.feather_pct = c["feather"]
    if c.get("fill_ref"):
        ids = list(c["job"][5].get("objects") or [])[:1]
        req.refs = [ts.load(Path(objs[i]["src"])) for i in ids]
        m = models.BY_KEY[c["mk"]]
        req.ref_side = m.ref_side
        req.tag_style = m.tag_style or ""
    return req, pic, sel, prev


nt.build = build        # nt.cmd_run calls it by its module name

# ComfyUI's picture once per memo key (case, model, seed): C and D differ only after ComfyUI (layer mask, fix)
MEMO: dict = {"key": None, "pics": {}}
_queue, _wait, _out = ts.ComfyUI.queue, ts.ComfyUI.wait, ts.ComfyUI.output_images


def _m_queue(self, graph, *a, **k):
    key = MEMO["key"]
    if key and key in MEMO["pics"]:
        return f"memo:{key}"
    return _queue(self, graph, *a, **k)


def _m_wait(self, prompt_id, *a, **k):
    if str(prompt_id).startswith("memo:"):
        return {"memo": str(prompt_id)[5:]}
    return _wait(self, prompt_id, *a, **k)


def _m_out(self, hist, *a, **k):
    if "memo" in hist:
        return [im.copy() for im in MEMO["pics"][hist["memo"]]]
    pics = _out(self, hist, *a, **k)
    if MEMO["key"]:
        MEMO["pics"][MEMO["key"]] = [im.copy() for im in pics]
    return pics


ts.ComfyUI.queue, ts.ComfyUI.wait, ts.ComfyUI.output_images = _m_queue, _m_wait, _m_out


FORMS = {"A": "wie heute", "B": "Helligkeitsausgleich", "C": "harte Maske (Auswahl)", "D": "harte Maske + Ausgleich",
         "E": "leer: Kante innen (bisher)", "F": "leer: Kante außen 10 %", "G": "leer: Kante außen 4 %"}
CROP_PAD = 1.0          # the rating shows the selection's box grown by this share on every side


def cmd_blind(a):
    """The pictures of a run as the blind page of the edges rounds: a crop around the selection, the input with the
    selection in red, the whole picture (V), random names; the forms of one case and seed one after the other, shuffled."""
    import json
    import random
    import live_minimax_fill_multi as mm
    src_dir = Path(a.folder)
    recs = json.loads((src_dir / "records.json").read_text(encoding="utf-8"))
    out = src_dir / "blind"
    for sub in ("eingabe", "bilder", "voll", "voll-orig"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    order_, src = nt.t1.load_order()
    js = nt.t1.jobs(order_, src)[0]
    objs = {**nt.t1.objects_by_id(src), **fr0.EXTRA}
    text = any(k.startswith("G45T-") for k in recs)
    empty = any(k.startswith("G45E-") for k in recs)
    cs = {c["id"]: c for c in (make_cases(js, src, 2, empty=True) if empty else
                               make_cases(js, src, 2, text) + (make_cases(js, src, 2, text, True) if text else []))}
    app = ts.base.make_app(ts.URL)
    rnd = random.Random(845)
    items, groups, seen = {}, {}, {}
    try:
        for n, cid in enumerate(sorted(recs), 1):
            c = cs.get(cid)
            f = src_dir / "bilder" / f"{cid}.png"
            if c is None or not f.exists():
                continue
            base = cid[:-2]                                    # without "-A"
            if base not in seen:
                _req, pic, sel, _prev = build(app, c, objs)
                box = sel.getbbox()
                bw, bh = box[2] - box[0], box[3] - box[1]
                W, H = pic.size
                view = (max(0, int(box[0] - bw * CROP_PAD)), max(0, int(box[1] - bh * CROP_PAD)),
                        min(W, int(box[2] + bw * CROP_PAD)), min(H, int(box[3] + bh * CROP_PAD)))
                inp = f"{base}.jpg"
                full = mm.outlined(pic.convert("RGB"), sel)
                full.crop(view).save(out / "eingabe" / inp, quality=92)
                v = full.copy()
                v.thumbnail((2400, 2400), Image.LANCZOS)
                v.save(out / "voll-orig" / inp, quality=90)
                seen[base] = (view, inp, len(seen) + 1)
            view, inp, k = seen[base]
            fid = f"{k:02d}{rnd.randrange(1000, 9999)}"
            with Image.open(f) as im:
                im = im.convert("RGB")
                im.crop(view).save(out / "bilder" / f"{fid}.png")
                v = im.copy()
                v.thumbnail((2400, 2400), Image.LANCZOS)
                v.save(out / "voll" / f"{fid}.jpg", quality=90)
            form = cid[-1]
            items[fid] = {"variant": form, "case": base, "model": c["mk"], "name": cid, "seed": c["seed"], "secs": 0,
                          "input": inp, "text": f"Bild {k}: Fill: {c['prompt']}"}
            groups.setdefault(base, []).append(fid)
    finally:
        app.root.destroy()
    order = []
    for base in sorted(groups, key=lambda b: seen[b][2]):
        g = groups[base]
        rnd.shuffle(g)
        order += g
    (out / "key.json").write_text(json.dumps({"items": items, "order": order, "names": FORMS, "folder": str(src_dir)},
                                             indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(items)} pictures of {len(groups)} cases in {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "run"):
        s = sub.add_parser(name)
        s.add_argument("--seeds", type=int, default=2, help="seeds per case")
        s.add_argument("--only", help="(unused, for the shared machinery)")
        s.add_argument("--text", action="store_true", help="Fill with a text, Qwen and Flux 3")
        s.add_argument("--hard", action="store_true", help="with --text: C hard edge, D hard edge + fix")
        s.add_argument("--empty", action="store_true", help="Flux 3 Fill with an empty field: E inside, F/G outside")
        if name == "run":
            s.add_argument("--dry", action="store_true")
            s.add_argument("--into")
    b = sub.add_parser("blind")
    b.add_argument("folder")
    a = ap.parse_args()
    if a.cmd == "blind":
        return cmd_blind(a)
    mk = lambda js, src: make_cases(js, src, a.seeds, a.text, a.hard, a.empty)      # noqa: E731
    sys.exit(nt.cmd_list(a, mk) if a.cmd == "list" else nt.cmd_run(a, mk, fr0.EXTRA, tag="g45e" if a.empty else "g45t" if a.text else "g45"))


if __name__ == "__main__":
    main()
