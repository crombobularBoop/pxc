r"""Manual check (not part of run_all.py): LP5, Fill without a prompt = a neutral fill (docs/plan/fill-inpaint-lanpaint.md,
section 5; user 5.12. evening: "pxc muss es dem user verlässlich ermöglichen, eine störung in einem bild einfach zu
markieren und dort etwas zu generieren, das sich neutral einfügt"; "fill selection ohne prompt sollte das leisten").

The cases: the 10 Remove cases of MiniMax round 2 (data\minimax-fill-multi\r2: the photos at 2 MP and his drawn selections,
R01 woman on the far right ... R10 suit of armour). The disturbance is the marked object; it should vanish neutrally.
Variants (his choice 5.12.), one seed:
  f3    Flux 3 Remove with an empty name, as the plugin does it today (his LP0: "flux 3 remove ohne prompt ist super")
  f3p   the same plus "Preserve contrast, preserve blur." (LP0: helped against too bright and too sharp)
  qp1   Qwen Fill with an empty field and the fixed instruction P1 (red outline)
  qlp   Qwen Fill with LanPaint (Image First, 2 thinking steps), P1 without an outline (LanPaint sees the mask)

    python tests\live_lp5.py list
    python tests\live_lp5.py run --dry       every graph built against a fake ComfyUI, nothing queued
    python tests\live_lp5.py run             the GPU run (remind the user first), about 40 pictures
    python tests\live_minimax_fill_multi.py rate <folder>     blind rating (G / S, faults 1 to 6)

Output: data\minimax-fill-multi\lp5-<time>\ (eingabe\, bilder\, key.json, index.html).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import random
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_minimax_fill_multi as mm  # noqa: E402  (round 2 cases, window_request, outlined, page; imports isolate nothing)
import live_fill_flux as lff  # noqa: E402  (lanpaint_workflow)
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator and FakeComfy)
from PIL import Image  # noqa: E402
from pccomfy import bridge  # noqa: E402
from pccomfy import config as cfgmod  # noqa: E402
from pccomfy.bridge import Bridge  # noqa: E402

SEED = 11
VARIANTS = ("f3", "f3p", "qp1", "qlp")
MODEL = {"f3": "flux3", "f3p": "flux3", "qp1": "qwen", "qlp": "qwen"}
MODE = {"f3": "remove", "f3p": "remove", "qp1": "inpaint", "qlp": "inpaint"}
NAMES = {"f3": "Flux 3 Remove, leer", "f3p": "Flux 3 Remove, leer + preserve", "qp1": "Qwen Fill, feste Anweisung",
         "qlp": "Qwen LanPaint, Bild zuerst"}
PRESERVE = "Preserve contrast, preserve blur."
P1_OUTLINE = ("Fill the area inside the red {shape} with the same material and texture as its surroundings, so that the "
              "background continues naturally; no new objects. Do not change anything outside the red {shape}. Also "
              "remove the red {shape} itself.")
P1_PLAIN = ("Fill this area with the same material and texture as its surroundings, so that the background continues "
            "naturally; no new objects.")
LANPAINT_STEPS = 2


def cases() -> list[dict]:
    mm.R["round"] = 2
    return [c for c in mm.a_cases() if c["id"].startswith("R")]


def jobs() -> list[tuple]:
    """(variant, case id); model after model, so each loads once."""
    return [(v, c["id"]) for v in VARIANTS for c in cases()]


class Preserve(Bridge):
    """f3p: the sentence the model gets ends with PRESERVE."""
    def _graph(self, req, p, *a, **k):
        return super()._graph(req, replace(p, prompt=p.prompt.rstrip() + " " + PRESERVE), *a, **k)


class NoMark(Bridge):
    """qlp: the crop goes to the model without the red outline (LanPaint sees the mask itself)."""
    def _plan(self, *a, **k):
        req, job = super()._plan(*a, **k)
        return req, dataclasses.replace(job, marked=False)


def run_one(comfy, app, variant: str, c: dict) -> tuple[Image.Image, Image.Image]:
    with Image.open(c["file"]) as im:
        pic = im.convert("RGB")
    sel = mm.a_selection(pic, c)
    req = mm.window_request(app, MODEL[variant], MODE[variant])
    if MODE[variant] == "remove":
        req.remove_target = ""             # an empty name, as in his LP0
        req.remove_tries = 1
    else:
        req.enhance = False                # the fixed instruction goes as it is
    if variant == "qlp":
        req.workflow = lff.lanpaint_workflow(LANPAINT_STEPS)
    # Fill with an editor refuses an empty field today (Bridge._kind); the fixed instruction replaces the text anyway
    # (the LanPaint graph uses the mask, so the bridge sends the field as it is: P1 goes in directly)
    text = "" if MODE[variant] == "remove" else P1_PLAIN if variant == "qlp" else "(empty)"
    req.params = replace(req.params, prompt=text, seed=SEED)
    T.W, T.H = pic.size
    tmp = tempfile.mkdtemp(prefix="lp5-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
    keep = bridge.fill_prompt
    if variant == "qp1":
        bridge.fill_prompt = lambda text, mask, workflow=None: P1_OUTLINE.format(shape=bridge._shape(mask))
    elif variant == "qlp":
        bridge.fill_prompt = lambda text, mask, workflow=None: P1_PLAIN
    cls = Preserve if variant == "f3p" else NoMark if variant == "qlp" else Bridge
    try:
        cls(pc, comfy, tmp).run(req)
    finally:
        bridge.fill_prompt = keep
        shutil.rmtree(tmp, ignore_errors=True)
    return pc.composite(pc.doc), mm.outlined(pic, sel)


def task(c: dict) -> str:
    return f"neutral füllen (ohne Prompt): {c['text']} soll verschwinden, die Umgebung geht weiter"


def check_dry(app) -> None:
    for variant, cid in jobs():
        c = next(x for x in cases() if x["id"] == cid)
        fake = T.FakeComfy()
        run_one(fake, app, variant, c)
        g = fake.graphs[-1]
        kinds = {n.get("class_type") for n in g.values() if isinstance(n, dict)}
        unets = [n["inputs"].get("unet_name", "") for n in g.values() if isinstance(n, dict) and n.get("class_type") == "UNETLoader"]
        text = mm.sent(g)
        main = next((v for k, v in fake.uploads.items() if k.endswith("-image.png")), None)
        red = mm.red_share(main) if main else 0.0
        info = f"{variant} {cid}: {', '.join(unets)[:50]}; crop {main.size if main else '-'}; rot {red:.3f}"
        if variant == "qlp":
            assert "LanPaint_KSampler" in kinds and "KSampler" not in kinds, (info, kinds)
            assert red < 0.001 and "red" not in text and "same material" in text, (info, text[:120])
            assert any(k.endswith("-mask.png") for k in fake.uploads), (info, list(fake.uploads))
        if variant == "qp1":
            assert red > 0.001 and "same material" in text, (info, text[:120])
        if variant == "f3p":
            assert PRESERVE in text, (info, text[-120:])
        print(info + f"; Text: {text[:140]!r}", flush=True)
    print(f"ok: {len(jobs())} graphs build")


def cmd_run(a):
    missing = [c["id"] for c in cases() if not c["maskfile"].exists() or not c["file"].exists()]
    if missing:
        sys.exit(f"No photo or selection for {', '.join(missing)} (live_minimax_fill_multi.py open2 / grab2)")
    url = a.url or cfgmod.load()["comfyui"]["url"]
    app = mm.base.make_app("http://127.0.0.1:1" if a.dry else url)
    try:
        if a.dry:
            check_dry(app)
            return
        mm.NAME.update(NAMES)
        out = mm.BASE / ("lp5-" + time.strftime("%Y%m%d-%H%M%S"))
        for sub in ("bilder", "eingabe"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        from live_expand_remote import Timed
        comfy = Timed(url)
        key, js = {}, jobs()
        for i, (variant, cid) in enumerate(js, 1):
            c = next(x for x in cases() if x["id"] == cid)
            fid = f"{cid}_{variant}"
            t0 = time.time()
            try:
                res, inp = run_one(comfy, app, variant, c)
            except Exception as e:      # noqa: BLE001  one failed picture must not stop the round
                msg = str(e).splitlines()[-1][:300] if str(e) else type(e).__name__
                print(f"{i}/{len(js)} {fid} failed: {msg}", flush=True)
                continue
            secs = round(time.time() - t0)
            res.save(out / "bilder" / f"{fid}.png")
            if not (out / "eingabe" / f"{cid}.jpg").exists():
                inp.save(out / "eingabe" / f"{cid}.jpg", quality=92)
            key[fid] = {"variant": variant, "case": cid, "seed": SEED, "text": task(c), "input": f"{cid}.jpg", "secs": secs}
            order = list(key)
            random.Random(2111).shuffle(order)
            json.dump({"items": key, "order": order, "names": NAMES}, open(out / "key.json", "w", encoding="utf-8"),
                      indent=1, ensure_ascii=False)
            mm.page(out, key)
            print(f"{i}/{len(js)} {fid}: {secs} s", flush=True)
        print(f"\nDONE: {len(key)} pictures in {out}\nNext: python tests\\live_minimax_fill_multi.py rate \"{out}\"", flush=True)
    finally:
        app.root.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true")
    r.add_argument("--url", default="")
    a = ap.parse_args()
    if a.cmd == "list":
        for v, cid in jobs():
            c = next(x for x in cases() if x["id"] == cid)
            print(f"{NAMES[v]:<34} {cid} {c['text']}")
        print(f"{len(jobs())} pictures")
        return
    cmd_run(a)


if __name__ == "__main__":
    main()
