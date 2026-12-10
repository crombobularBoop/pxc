"""Manual check (not part of run_all.py): ZI2b, two system prompts for the Z-Image Turbo writer (docs/plan/z-image.md; user
3.12.: "A und B testen ... provoziere die probleme mit entsprechenden prompts, dann sehen wir was besser ist"). In ZI2 the
writer added "An illustration of" to a prompt without a medium and wrote one Chinese word into an English caption. Both
passes run the shipped graph workflows/z-image-t2i.json with the writer on; only the writer's system prompt differs:

    A  no medium named -> "A photograph of ..."; a named medium stays; only English words
    B  the medium sentence is gone (start with the subject); only English words

Six prompts provoke the two faults (no medium, misty or Chinese scenes, text in the picture) and one checks that a named
illustration stays one. Same seed everywhere.

    python tests\\live_zimage_zi2b.py run --dry
    python tests\\live_zimage_zi2b.py run          (12 pictures, about 8 min on PC B)
    python tests\\live_zimage_zi2b.py view [folder]

Output: data\\zimage-probe\\zi2b-<time>\\ (bilder\\, key.json, vergleich.html: prompts in rows, A / B in columns).
"""
from __future__ import annotations

import argparse
import html
import json
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import live_zimage_probe as zi1  # noqa: E402
import live_zimage_zi2 as zi2  # noqa: E402
from pccomfy import workflows  # noqa: E402

WF = zi2.WF
BASE = zi1.BASE
URL = zi1.URL
SEED = 1234
SIZE = (1024, 1024)

OLD_MEDIUM = 'Start with the medium and the subject ("A photograph of ...", "An illustration of ...").'
ENGLISH = (" Write only English words: never Chinese or any other language, except text that must appear in the picture"
           " exactly as the user gives it.")
VARIANTS = {
    "A": ('Start with the medium and the subject. If the user names no medium, the picture is a photograph: begin with '
          '"A photograph of ...". Keep any medium the user names (illustration, painting, 3D render ...).' + ENGLISH),
    "B": "Start with the subject." + ENGLISH,
}
VAR_NAME = {"A": "A: ohne Medium Foto, nur Englisch", "B": "B: kein Medium-Satz, nur Englisch"}

SUBJECTS = {   # key: (what, prompt)
    "schild": ("Schild ohne Medium (Fall aus ZI2)",
               'A hand-painted wooden sign outside a small bakery that reads "FRESH BREAD DAILY" and below it '
               '"since 1987", morning sunlight.'),
    "teehaus": ("Teehaus im Nebel (Chinesisch provozieren)",
                "A cozy tea house in a misty mountain village, red lanterns glowing at dusk, steam rising from the cups."),
    "reis": ("Reisterrassen im Dunst (Chinesisch provozieren)",
             "Hazy dawn over terraced rice fields in Yunnan, farmers in conical hats walking along the edges."),
    "tasse": ("Produkt mit Text, ohne Medium",
              'A ceramic coffee mug with the words "GOOD MORNING" printed on it, on a wooden kitchen table.'),
    "fuchs": ("ganz kurz, ohne Medium", "A fox in a snowy forest."),
    "leuchtturm": ("Illustration genannt (muss Illustration bleiben)",
                   "A watercolor illustration of a lighthouse on a cliff during a storm."),
}


def system_prompt(variant: str) -> str:
    g = workflows.load_template(WF)
    text = next(n["inputs"]["value"] for n in g.values()
                if n.get("class_type") == "PrimitiveStringMultiline" and "upsampler" in str(n["inputs"].get("value")))
    old = OLD_MEDIUM if OLD_MEDIUM in text else VARIANTS["A"]     # A is shipped since 4.12. (user: "machen wir A")
    assert old in text, "the shipped system prompt changed; update OLD_MEDIUM"
    return text.replace(old, VARIANTS[variant])


def build_graph(variant: str, key: str) -> dict:
    g = workflows.load_template(WF)
    for n in g.values():
        if n.get("class_type") == "PrimitiveStringMultiline" and "upsampler" in str(n["inputs"].get("value")):
            n["inputs"]["value"] = system_prompt(variant)
    _nid, gen = zi2._node(g, "TextGenerate")
    gen["inputs"]["prompt"] = SUBJECTS[key][1]
    gen["inputs"]["sampling_mode.seed"] = SEED
    _nid, lat = zi2._node(g, "EmptySD3LatentImage")
    lat["inputs"].update(width=SIZE[0], height=SIZE[1])
    _nid, ks = zi2._node(g, "KSampler")
    ks["inputs"]["seed"] = SEED
    return {nid: {"class_type": n["class_type"], "inputs": n["inputs"]} for nid, n in g.items()}


def jobs() -> list:
    return [(f"{v}-{k}", v, k) for v in VARIANTS for k in SUBJECTS]


def cmd_run(a) -> int:
    graphs = {fid: build_graph(v, k) for fid, v, k in jobs()}
    if a.dry:
        info = {}
        for c in {n["class_type"] for g in graphs.values() for n in g.values()}:
            info.update(zi1.get_json(a.url, f"/object_info/{c}"))
        bad = {fid: zi1.check_graph(g, info) for fid, g in graphs.items()}
        for fid, b in bad.items():
            print(f"{fid}: {len(graphs[fid])} nodes " + ("ok" if not b else "PROBLEM: " + "; ".join(b)), flush=True)
        print(f"\nDRY RUN: {len(graphs)} graphs, {sum(map(bool, bad.values()))} with problems", flush=True)
        return sum(map(bool, bad.values()))
    from pccomfy.comfy import ComfyUI
    host, port = a.url.split("//")[-1].split(":")[0], int(a.url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({a.url}). Start it first.")
    comfy = ComfyUI(a.url)
    out = Path(a.into) if a.into else BASE / ("zi2b-" + time.strftime("%Y%m%d-%H%M%S"))
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    kf = out / "key.json"
    items = json.loads(kf.read_text(encoding="utf-8")).get("items", {}) if kf.exists() else {}
    failed, t_start = 0, time.time()
    for i, (fid, v, k) in enumerate(jobs(), 1):
        if fid in items:
            continue
        g = graphs[fid]
        t0 = time.time()
        try:
            hist = comfy.wait(comfy.queue(g), timeout=1800)
            im = comfy.output_images(hist, zi2.out_node(g))[0].convert("RGB")
        except Exception as e:
            failed += 1
            items[fid] = {"variant": v, "subject": k, "error": f"{type(e).__name__}: {e}"}
            print(f"{i}/{len(graphs)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
            continue
        im.save(out / "bilder" / f"{fid}.png")
        wn = zi2.writer_node(g)
        written = "\n".join(map(str, hist.get("outputs", {}).get(wn, {}).get("text", []))) if wn else ""
        items[fid] = {"variant": v, "subject": k, "secs": round(time.time() - t0, 1), "prompt": SUBJECTS[k][1],
                      "written": written, "non_ascii": sorted({c for c in written if ord(c) > 0x2FFF})}
        kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(graphs)} {fid}: {items[fid]['secs']} s", flush=True)
    write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(graphs)} pictures, {failed} failed, in {out}\n"
          f"View: {(out / 'vergleich.html').as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    items = json.loads((out / "key.json").read_text(encoding="utf-8"))["items"]
    rows = []
    for k, (what, prompt) in SUBJECTS.items():
        cells = []
        for v in VARIANTS:
            it = items.get(f"{v}-{k}")
            if not it:
                cells.append("<td>–</td>")
            elif "error" in it:
                cells.append(f"<td class=err>{html.escape(it['error'])}</td>")
            else:
                src = f"bilder/{v}-{k}.png"
                first = it["written"].split(",")[0].split(".")[0][:90]
                flag = f" <b class=err>fremde Zeichen: {html.escape(''.join(it['non_ascii']))}</b>" if it["non_ascii"] else ""
                note = (f"{it['secs']} s · Anfang: „{html.escape(first)}“{flag}"
                        f"<details><summary>Schreiber-Prompt</summary>{html.escape(it['written'])}</details>")
                cells.append(f"<td><a href='{src}' target=_blank><img src='{src}'></a><div>{note}</div></td>")
        rows.append(f"<tr><th>{html.escape(what)}<p>{html.escape(prompt)}</p></th>{''.join(cells)}</tr>")
    head = "".join(f"<th>{html.escape(VAR_NAME[v])}</th>" for v in VARIANTS)
    page = (f"<!doctype html><meta charset=utf-8><title>Z-Image ZI2b</title><style>"
            "body{font:14px system-ui;background:#1b1b1b;color:#ddd;margin:16px}table{border-collapse:collapse}"
            "td,th{border:1px solid #444;padding:6px;vertical-align:top}th{text-align:left;width:220px}"
            "td img{width:520px;display:block}td div{font-size:12px;color:#aaa;max-width:520px}th p{font-weight:normal;"
            "color:#aaa}.err{color:#f77}</style><h1>Z-Image Turbo, ZI2b: Schreiber-Anweisung A gegen B</h1>"
            f"<p>Schreiber an, fp8-Encoder, Seed {SEED}, {SIZE[0]}×{SIZE[1]}. Klick aufs Bild: 100 %.</p>"
            f"<table><tr><th></th>{head}</tr>{''.join(rows)}</table>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true")
    r.add_argument("--into")
    r.add_argument("--url", default=URL)
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    folder = Path(a.folder) if a.folder else max(BASE.glob("zi2b-*"), key=lambda p: p.name)
    print(write_view(folder).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
