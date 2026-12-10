r"""Manual check (not part of run_all.py): Ideogram 4.6 Fill Selection with a text, way A (user 10.12.).

Ideogram 4.6 often left the red outline of Fill in the picture. Way A sends the selection flat (as with an empty field)
and no outline (bridge.FILL_FLAT_PROMPT). This probe runs the eight cases of the Fill Flux round 1 (live_fill_flux.CASES)
through the real bridge against the PhotoCraft simulator, with the window's factory settings, twice with the same seed:

    A  way A (today's plugin): flat selection, no outline
    R  as before 10.12.: the red outline and FILL_PROMPT (Request.fill_flat off)

    python tests\live_ideogram_fill.py run --images "<testpics magnific>\2MP" [--dry] [--seeds 1]
    python tests\live_ideogram_fill.py view <folder>

Output: data\ideogram-fill\<time>\ (eingabe\, bilder\, records.json, vergleich.html). Needs the GPU: remind the user first.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_teststrecke as ts  # noqa: E402  (isolates PCCOMFY_HOME; window_request, run_one)

from PIL import Image  # noqa: E402

import live_fill_flux as lff  # noqa: E402
import test_reference_mode as T  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

OUT = ts.ROOT / "data" / "ideogram-fill"
FORMS = (("A", True, "Weg A: flache Fläche, kein Rechteck"), ("R", False, "bisher: rotes Rechteck"))


def cmd_run(a) -> int:
    if not ts.comfy_up():
        sys.exit(f"ComfyUI is not running ({ts.URL}).")
    real = ComfyUI(ts.URL)
    app = ts.base.make_app(ts.URL)
    app.inv = ts.make_inventory(real)
    out = (OUT / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S"))).resolve()
    for sub in ("eingabe", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    recs, failed, t0 = {}, 0, time.time()
    jobs = [(c, k, f) for c in range(len(lff.CASES)) for k in range(a.seeds) for f in FORMS]
    for i, (c, k, (form, flat, what)) in enumerate(jobs, 1):
        name, prompt, shape, *box = lff.CASES[c]
        pic = Image.open(Path(a.images) / name).convert("RGB")
        sel = lff.selection(pic.size, shape, tuple(box))
        req = ts.window_request(app, "ideogram46", "inpaint", prompt)
        req.params = replace(req.params, seed=ts.SEED + k)
        req.variants, req.fill_flat = 1, flat
        jid = f"c{c + 1:02d}-s{k + 1}-{form}"
        if form == "A" and k == 0:
            pic.save(out / "eingabe" / f"c{c + 1:02d}.png")
            sel.save(out / "eingabe" / f"c{c + 1:02d}-auswahl.png")
        comfy = T.FakeComfy() if a.dry else real
        t1 = time.time()
        try:
            res, _ = ts.run_one(comfy, req, pic, sel)
        except Exception as e:                   # noqa: BLE001  one failing picture must not stop the round
            failed += 1
            recs[jid] = {"error": f"{type(e).__name__}: {e}"}
            print(f"{i}/{len(jobs)} {jid}: FAILED {recs[jid]['error']}", flush=True)
            continue
        recs[jid] = dict(case=c + 1, seed=k + 1, form=form, what=what, prompt=prompt, file=name,
                         seconds=round(time.time() - t1, 1))
        if a.dry:
            sent = [v for g in comfy.graphs for n in g.values() for v in n.get("inputs", {}).values()
                    if isinstance(v, str) and prompt.rstrip(".") in v]
            print(f"{i}/{len(jobs)} {jid}: {len(comfy.graphs)} graph(s); {sent[:1]}", flush=True)
            continue
        res.save(out / "bilder" / f"{jid}.png")
        (out / "records.json").write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        left = (time.time() - t0) / i * (len(jobs) - i) / 60
        print(f"{i}/{len(jobs)} {jid}: {recs[jid]['seconds']} s (noch etwa {left:.0f} min)", flush=True)
    app.root.destroy()
    if a.dry:
        print(f"DRY: {len(jobs)} runs, {failed} failed")
        return failed
    page = write_view(out)
    print(f"\nDONE in {(time.time() - t0) / 60:.1f} min, {failed} failed\nView: {page.as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    """Per case: the photo with its selection, then A and R side by side; click a picture for 100 %."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    cases = sorted({r["case"] for r in recs.values() if "case" in r})
    rows = []
    for c in cases:
        cid = f"c{c:02d}"
        rr = [(k, r) for k, r in sorted(recs.items()) if r.get("case") == c]
        prompt = html.escape(rr[0][1]["prompt"]) if rr else ""
        cells = [f'<div class="cell"><a href="eingabe/{cid}.png"><img src="eingabe/{cid}.png"></a>'
                 f'<div class="meta">Original · Auswahl: <a href="eingabe/{cid}-auswahl.png">Maske</a></div></div>']
        for k, r in rr:
            cells.append(f'<div class="cell"><a href="bilder/{k}.png"><img src="bilder/{k}.png"></a>'
                         f'<div class="meta"><b>{r["form"]}</b> {html.escape(r["what"])} · Seed {r["seed"]} · {r["seconds"]} s</div></div>')
        rows.append(f"<h2>Fall {c}: {prompt}</h2><div class=\"row\">{''.join(cells)}</div>")
    page = out / "vergleich.html"
    page.write_text(f"<!doctype html><meta charset=utf-8><title>Ideogram 4.6 Fill</title><style>{ts.CSS}</style>"
                    f"<h1>Ideogram 4.6 Fill mit Text: A (flach) gegen R (rotes Rechteck)</h1>{''.join(rows)}", encoding="utf-8")
    return page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--images", required=True)
    r.add_argument("--dry", action="store_true")
    r.add_argument("--seeds", type=int, default=1)
    v = sub.add_parser("view")
    v.add_argument("folder")
    a = ap.parse_args(argv)
    if a.cmd == "view":
        print(write_view(Path(a.folder)).as_uri())
        return 0
    return cmd_run(a)


if __name__ == "__main__":
    sys.exit(main())
