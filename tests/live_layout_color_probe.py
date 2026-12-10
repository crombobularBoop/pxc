"""Manual check (not part of run_all.py): does the box colour reach the picture? (user 4.12.: "bitte testen wir das mit
3 bildern je modell (moss/ideogram), einmal mit und einmal ohne mitgesendete farbe. dann sehen wir ob es wirkt.")

Three layouts whose descriptions name no colour; one or two boxes get an unusual colour from the swatch (the box
"palette"). Each layout runs with MOSS Image and Ideogram 4 in Layout to Image, once with the colour sent ("mit") and
once with the palette emptied ("ohne"), same seed: 3 x 2 x 2 = 12 pictures. Not blind: the view shows the layout (boxes
in their colours) beside both results, so one sees at once whether the object takes the colour.

    python tests\\live_layout_color_probe.py run [--models moss ideogram] [--into <folder>] [--dry] [--free] [--url ...]
    python tests\\live_layout_color_probe.py view [folder]      (writes vergleich.html)

Output: data\\layout-probe\\farbe-<time>\\ (eingabe\\, bilder\\, records.json, vergleich.html).
"""
import argparse
import copy
import html
import json
import shutil
import socket
import sys
import time
from dataclasses import replace
from pathlib import Path

import live_layout_probe as llp          # sets PCCOMFY_HOME (via live_minimax_edit) before the plugin is imported
from PIL import Image

lme = llp.lme
box = llp.box
SEED = 1234
MODELS = {"moss": ("MOSS Image", "MossImagePromptBuilderKJ"), "ideogram": ("Ideogram 4", "Ideogram4PromptBuilderKJ")}

# key -> (canvas size, scene text, boxes, what to look for); the descriptions name no colour
LAYOUTS = {
    "auto": ((1536, 864), "A car parked on a city street.", [
        box(0.0, 0.6, 1.0, 0.4, "object", "a city street"),
        box(0.2, 0.35, 0.55, 0.45, "object", "a car", palette=("#E0119D",)),
        box(0.85, 0.05, 0.06, 0.75, "object", "a street lamp")],
        "Auto pink (#E0119D)"),
    "sessel": ((1024, 1024), "A reading corner in a living room.", [
        box(0.2, 0.3, 0.5, 0.6, "object", "an armchair", palette=("#F2C200",)),
        box(0.75, 0.1, 0.15, 0.75, "object", "a reading lamp"),
        box(0.05, 0.8, 0.9, 0.2, "object", "a rug", palette=("#1E5BD8",))],
        "Sessel gelb (#F2C200), Teppich blau (#1E5BD8)"),
    "laden": ((1024, 1536), "A woman standing in front of a shop window with a sign.", [
        box(0.05, 0.05, 0.9, 0.5, "object", "a shop window with clothes on display"),
        box(0.3, 0.12, 0.4, 0.14, "text", "sign in the shop window", "SALE", palette=("#12A150",)),
        box(0.28, 0.45, 0.44, 0.53, "character", "a woman wearing a dress", palette=("#FF6A00",))],
        "Schild SALE grün (#12A150), Kleid orange (#FF6A00)"),
}
VARIANTS = ("ohne", "mit")


def layout_of(key: str, variant: str) -> dict:
    _size, _scene, boxes, _look = LAYOUTS[key]
    out = {"canvas": "none", "meta": "", "boxes": copy.deepcopy(boxes)}
    if variant == "ohne":
        for b in out["boxes"]:
            b["palette"] = []
    return out


def jobs(models) -> list:
    return [(f"{k}-{m}-{v}", k, m, v) for k in LAYOUTS for m in models for v in VARIANTS]


def request(app, model: str, layout: dict, scene: str):
    """The Request the window sends in Layout to Image with the model's start settings, this layout and scene text."""
    app.v_model.set(model)
    app.v_mode.set("layout")
    app._factory = True
    try:
        app._on_model()
        app._on_mode()
    finally:
        app._factory = False
    app._ly_layout = copy.deepcopy(layout)
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", scene)
    req = app._request()
    req.params = replace(req.params, seed=SEED)
    return req


def check(model: str, layout: dict, req) -> list:
    """Dry run: Layout to Image with the boxes, and the builder gets the palette exactly in the "mit" variant."""
    bad = []
    if len((req.box_layout or {}).get("boxes") or []) != len(layout["boxes"]):
        bad.append("boxes missing in the request")
    g = llp._COMFY.graphs[-1] if getattr(llp._COMFY, "graphs", None) else {}
    builders = [n for n in g.values() if isinstance(n, dict) and n.get("class_type") == MODELS[model][1]]
    if len(builders) != 1:
        return bad + [f"{len(builders)} builders {MODELS[model][1]} in the graph"]
    sent = [b.get("palette") or [] for b in json.loads(builders[0]["inputs"]["elements_data"])]
    want = [b["palette"] for b in layout["boxes"]]
    if sent != want:
        bad.append(f"palette sent {sent}, wanted {want}")
    return bad


def cmd_run(a):
    js = jobs(a.models)
    out = lme.BASE / ("dry-farbe-" + time.strftime("%Y%m%d-%H%M%S")) if a.dry else (
        Path(a.into) if a.into else lme.BASE / ("farbe-" + time.strftime("%Y%m%d-%H%M%S")))
    for sub in ("bilder", "eingabe", "xch"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for k, (size, _s, _b, _l) in LAYOUTS.items():
        llp.draw_layout(size, layout_of(k, "mit")).save(out / "eingabe" / f"{k}.png")
    rf = out / "records.json"
    recs = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else {}
    if a.dry:
        comfy = lme.tr.FakeComfy()
    else:
        url = a.url or lme.cfgmod.load()["comfyui"]["url"]
        host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
        try:
            socket.create_connection((host, port), timeout=2).close()
        except OSError:
            sys.exit(f"ComfyUI is not running ({url}). Start it first.")
        comfy = lme.ComfyUI(url)
    app = lme.lsr.live_sketch.make_app("http://127.0.0.1:1" if a.dry else (a.url or lme.cfgmod.load()["comfyui"]["url"]))
    failed, t_start = 0, time.time()
    for i, (fid, k, m, v) in enumerate(js, 1):
        if fid in recs:
            continue
        size, scene, _boxes, _look = LAYOUTS[k]
        layout = layout_of(k, v)
        req = request(app, m, layout, scene)
        t0 = time.time()
        try:
            im, _res = lme.run_one(comfy, req, Image.new("RGB", size), out / "xch")
        except Exception as e:            # one failing run must not stop the round
            failed += 1
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        if a.dry:
            bad = check(m, layout, req)
            failed += bool(bad)
            print(f"{i}/{len(js)} {fid}: " + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
            continue
        im.save(out / "bilder" / f"{fid}.png")
        recs[fid] = {"layout": k, "model": m, "variant": v, "secs": round(time.time() - t0, 1), "size": list(im.size)}
        rf.write_text(json.dumps(recs, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(js)} {fid}: {recs[fid]['secs']} s", flush=True)
        if a.free:
            lme.lsr.free_memory(comfy)
    app.root.destroy()
    if a.dry:
        shutil.rmtree(out, ignore_errors=True)
    else:
        print(write_view(out).as_uri())
    print(f"\n{'DRY RUN' if a.dry else 'DONE'} in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, "
          f"{failed} failed" + ("" if a.dry else f", in {out}"), flush=True)
    return failed


CSS = ("body{font:14px system-ui;margin:16px;background:#1b1b1b;color:#ddd}h2{margin:24px 0 4px}.row{display:flex;"
       "gap:12px;flex-wrap:wrap}.cell{flex:1 1 300px;max-width:520px}.cell img{width:100%;cursor:zoom-in}"
       ".meta{color:#999;font-size:12px;margin:4px 0}")


def write_view(out: Path) -> Path:
    """vergleich.html: per layout and model a row: the layout (boxes in their colours), without the colour, with it."""
    recs = json.loads((out / "records.json").read_text(encoding="utf-8"))
    rows = []
    for k, (size, scene, _b, look) in LAYOUTS.items():
        for m in MODELS:
            if not any(r["layout"] == k and r["model"] == m for r in recs.values()):
                continue
            cells = [f"<div class=cell><div class=meta>Layout (Rahmen in der Kastenfarbe)</div>"
                     f"<a href='eingabe/{k}.png'><img src='eingabe/{k}.png'></a></div>"]
            for v in VARIANTS:
                fid = f"{k}-{m}-{v}"
                head = "ohne Farbe" if v == "ohne" else "mit Farbe"
                if fid not in recs:
                    cells.append(f"<div class=cell><div class=meta>{head}</div>–</div>")
                    continue
                cells.append(f"<div class=cell><div class=meta><b>{head}</b>, {recs[fid]['secs']} s</div>"
                             f"<a href='bilder/{fid}.png'><img src='bilder/{fid}.png' loading=lazy></a></div>")
            rows.append(f"<h2>{html.escape(MODELS[m][0])} · {html.escape(k)}</h2><p class=meta>Szene: "
                        f"{html.escape(scene)} · Achte auf: {html.escape(look)}</p><div class=row>{''.join(cells)}</div>")
    page = (f"<!doctype html><html lang=de><head><meta charset=utf-8><meta name=viewport "
            f"content='width=device-width,initial-scale=1'><title>Kastenfarbe: wirkt sie?</title><style>{CSS}</style>"
            f"</head><body><h1>Layout to Image: Kastenfarbe mit und ohne</h1><p class=meta>Seed {SEED}, gleiche Kästen, "
            f"nur die Farbe aus dem Farbfeld fehlt bei „ohne“. Klick: Bild in voller Größe. Ordner: "
            f"{html.escape(str(out))}</p>{''.join(rows)}</body></html>")
    f = out / "vergleich.html"
    f.write_text(page, encoding="utf-8")
    return f


def main():
    llp.setup()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    r.add_argument("--into", help="resume in this folder")
    r.add_argument("--dry", action="store_true", help="the whole bridge against a fake ComfyUI, no GPU")
    r.add_argument("--free", action="store_true", help="ask ComfyUI to free memory after every run")
    r.add_argument("--url", help="the ComfyUI address (default: config of PCCOMFY_HOME)")
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args()
    if a.cmd == "run":
        sys.exit(1 if cmd_run(a) else 0)
    out = Path(a.folder) if a.folder else max(lme.BASE.glob("farbe-*"))
    print(write_view(out).as_uri())


if __name__ == "__main__":
    main()
