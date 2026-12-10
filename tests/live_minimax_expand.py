r"""Manual check (not part of run_all.py): MiniMax Expand with ausboss' outpaint LoRA against Flux 3 Expand (user 4.12.:
"ohne AusBoss nodes testen, wenn das nicht funktioniert, vergessen").

The photos of the Expand round of 5.11. (fotos.json in the folder, "2MP" and "2MP-beschnitten", made by
tests/live_expand_remote.py prepare), two kinds per photo as there:

    A  the 2 MP photo, 20 % of its width to the right and 20 % of its height to the bottom
    B  the cut photo (70 % of the width), 20 % of its width to the right

Both models with the window's own Expand start values (Flux 3: ~1 MP; MiniMax: ~4 MP), empty prompt, one seed, through the
plugin's real bridge (Bridge.run) against the PhotoCraft simulator and the local ComfyUI. Then a page with the canvas and
both results side by side, plus the time of each run.

    python tests\live_minimax_expand.py --folder "C:\programs\testpics magnific" [--photos 01 02] [--kinds A B]

Output: data\minimax-expand\<time>\ (bilder\, records.json, vergleich.html).
"""
import argparse
import html
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("PCCOMFY_ALLOW_REAL_COMFY", "1")       # this probe talks to the user's ComfyUI on purpose

import live_expand_remote as R  # noqa: E402
import live_style_test as base  # noqa: E402
from pccomfy import config as cfgmod, inventory  # noqa: E402

MODELS = ("flux3", "minimax")
OUT = ROOT / "data" / "minimax-expand"


def page(out: Path, records: list, labels: dict):
    rows = []
    by = {}
    for r in records:
        by.setdefault((r["photo"], r["kind"]), {})[r["model"]] = r
    for (photo, kind), d in sorted(by.items()):
        cells = []
        for m in MODELS:
            r = d.get(m)
            if not r:
                cells.append("<td>–</td>")
            elif r.get("error"):
                cells.append(f"<td class=err>{html.escape(r['error'])}</td>")
            else:
                cells.append(f"<td><a href='bilder/{r['token']}.png'><img src='bilder/{r['token']}.png'></a>"
                             f"<div>{labels[m]}: {r['gen_seconds']} s</div></td>")
        canvas = d.get(MODELS[0], {}).get("canvas_token")
        rows.append(f"<tr><th>{photo} {kind}</th><td><img src='bilder/{canvas}.png'><div>canvas</div></td>{''.join(cells)}</tr>")
    (out / "vergleich.html").write_text(
        "<!doctype html><meta charset=utf-8><title>MiniMax Expand</title><style>body{font:14px sans-serif;background:#222;color:#eee}"
        "img{max-width:31vw;display:block}td,th{padding:6px;vertical-align:top}.err{color:#f66}a{color:#9cf}</style>"
        f"<h2>Expand: canvas | {labels['flux3']} | {labels['minimax']}</h2><table>{''.join(rows)}</table>", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", required=True)
    ap.add_argument("--photos", nargs="+")
    ap.add_argument("--kinds", nargs="+", default=["A", "B"], choices=("A", "B"))
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=MODELS, help="only these models (user 4.12.: MiniMax alone)")
    ap.add_argument("--into", help="continue this round folder: its finished runs stay")
    a = ap.parse_args()
    folder = Path(a.folder)
    R.PHOTOS = tuple(a.photos or ())
    meta = R.load_meta(folder)
    url = cfgmod.load()["comfyui"]["url"]
    out = Path(a.into) if a.into else OUT / time.strftime("%Y%m%d-%H%M%S")
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    comfy = R.Timed(url)
    inv = inventory.fetch(comfy, cfgmod.model_map())
    comfy.name_fixer = inv.apply_names     # as the window does: a variant or linked file gets its real name
    app = base.make_app(url)
    app.inv = inv                          # so the request names the variant this PC has (PC B: MiniMax w4a8)
    reqs = {m: R.expand_request(app, m) for m in MODELS}
    from pccomfy import variants, workflows
    for m in MODELS:
        v = variants.in_use(workflows.load_template(reqs[m][0].workflow), inv.found)
        reqs[m][0].variant = v.file if v else ""
        print(f"{m}: variant {reqs[m][0].variant or '(our file)'}", flush=True)
    labels = {m: reqs[m][1] for m in MODELS}
    for m in MODELS:
        st = inv.tab_status(m)
        print(f"{labels[m]}: {st.state}", flush=True)
    rfile = out / "records.json"
    records = [r for r in (json.load(open(rfile, encoding="utf-8")) if rfile.exists() else []) if r.get("token")]
    print(f"Round: {out}", flush=True)
    for m in a.models:                     # model after model: each model loads once
        for e in meta:
            for kind in a.kinds:
                if any(r["model"] == m and r["photo"] == e["id"] and r["kind"] == kind for r in records):
                    continue                   # done in an earlier part of this round
                rec = {"model": m, "photo": e["id"], "kind": kind}
                src = folder / ("2MP-beschnitten" if kind == "B" else "2MP") / e["file"]
                from PIL import Image
                with Image.open(src) as im:
                    c = R.canvas_for(kind, im.convert("RGB"))
                ctoken = f"canvas-{e['id']}-{kind}"
                if not (out / "bilder" / f"{ctoken}.png").exists():
                    bg = Image.new("RGBA", c.size, (200, 200, 200, 255))
                    Image.alpha_composite(bg, c).convert("RGB").save(out / "bilder" / f"{ctoken}.png")
                rec["canvas_token"] = ctoken
                token = f"{m}-{e['id']}-{kind}"
                t0 = time.time()
                try:
                    img, secs = run_case(comfy, reqs[m][0], src, kind)
                    img.convert("RGB").save(out / "bilder" / f"{token}.png")
                    rec.update(token=token, seconds=round(secs, 1), gen_seconds=round(comfy.t_done - comfy.t_queued, 1),
                               got=list(img.size))
                except Exception as ex:
                    rec.update(error=f"{type(ex).__name__}: {ex}"[:300], seconds=round(time.time() - t0, 1))
                records.append(rec)
                json.dump(records, open(out / "records.json", "w", encoding="utf-8"), indent=1)
                page(out, records, labels)
                print(f"{m} {e['id']} {kind}: {rec.get('gen_seconds', rec.get('error'))}", flush=True)
    print(f"DONE -> {(out / 'vergleich.html').resolve().as_uri()}", flush=True)
    app.root.destroy()


def run_case(comfy, req0, src: Path, kind: str):
    """One Expand run with the window's start values (no "Original size" cap)."""
    import copy
    import tempfile
    from dataclasses import replace
    from PIL import Image
    import test_reference_mode as T
    from pccomfy.bridge import Bridge
    with Image.open(src) as im:
        c = R.canvas_for(kind, im.convert("RGB"))
    T.W, T.H = c.size
    tmp = tempfile.mkdtemp(prefix="minimax-expand-")
    pc = T.FakePC(tmp)
    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": c, "visible": True}], None))
    b = Bridge(pc, comfy, tmp)
    req = copy.deepcopy(req0)
    req.params = replace(req.params, prompt="", seed=R.SEED)
    t0 = time.time()
    b.run(req)
    return pc.composite(pc.doc), time.time() - t0


if __name__ == "__main__":
    main()
