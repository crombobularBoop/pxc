"""Manual check (not part of run_all.py): the ZI2 comparison of Z-Image Turbo (docs/plan/z-image.md, user 3.12.: "fp8,
promptschreiber aktivierbar (den fp8 mit 2 bildern vergleichen)"). It sends the shipped graph workflows/z-image-t2i.json
(text encoder qwen_3_4b_fp8_mixed) to ComfyUI: two prompts of the ZI1 probe (photo, text in the picture), each once with the
prompt writer off (the typed text straight into the encoder, as PxC sends it with Enhance off) and once with it on
(TextGenerate on the same fp8 file); the same seed for both. ZI1 ran the writer only on the bf16 file.

    python tests\\live_zimage_zi2.py run --dry     (builds the four graphs, checks them against /object_info, queues nothing)
    python tests\\live_zimage_zi2.py run           (four pictures, about 3 min on PC B; the writer adds about a minute each)
    python tests\\live_zimage_zi2.py view [folder]  (writes vergleich.html again)

Output: data\\zimage-probe\\zi2-<time>\\ (bilder\\, key.json with time, VRAM after each picture and the written prompt,
vergleich.html: prompts in rows, writer off / on in columns).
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

import live_zimage_probe as zi1  # noqa: E402  (the subjects, the object_info check, VRAM)
from pccomfy import workflows  # noqa: E402

WF = ROOT / "workflows" / "z-image-t2i.json"
BASE = zi1.BASE
URL = zi1.URL
SEED = 1234                        # the seed of ZI1's single-seed subjects
SUBJECTS = ("foto", "text")        # two prompts of ZI1: photo with a person, text in the picture
PASSES = ("off", "on")
PASS_NAME = {"off": "fp8, Schreiber aus", "on": "fp8, Schreiber an"}


def _node(g: dict, cls: str) -> tuple[str, dict]:
    (hit,) = [(nid, n) for nid, n in g.items() if n.get("class_type") == cls]
    return hit


def build_graph(pass_: str, key: str, seed: int = SEED) -> dict:
    """The shipped graph with the subject's prompt, size and seed; writer off = bypassed as PxC does with Enhance off."""
    _what, (w, h), prompt, _seeds = zi1.SUBJECTS[key]
    g = workflows.load_template(WF)
    if pass_ == "on":
        _nid, gen = _node(g, "TextGenerate")
        gen["inputs"]["prompt"] = prompt
        gen["inputs"]["sampling_mode.seed"] = int(seed)
    else:
        g = workflows.bypass_prompt_writer(g, prompt)
    _nid, lat = _node(g, "EmptySD3LatentImage")
    lat["inputs"].update(width=w, height=h)
    _nid, ks = _node(g, "KSampler")
    ks["inputs"]["seed"] = int(seed)
    return {nid: {"class_type": n["class_type"], "inputs": n["inputs"]} for nid, n in g.items()}


def out_node(g: dict) -> str:
    return _node(g, "PreviewImage")[0]


def writer_node(g: dict) -> str | None:
    hits = [nid for nid, n in g.items() if n["class_type"] == "PreviewAny"]
    return hits[0] if hits else None


def jobs() -> list:
    """(fid, pass, subject): writer off first, then on (the encoder stays loaded)."""
    return [(f"{p}-{k}", p, k) for p in PASSES for k in SUBJECTS]


def cmd_run(a) -> int:
    graphs = {fid: build_graph(p, k) for fid, p, k in jobs()}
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
    out = Path(a.into) if a.into else BASE / ("zi2-" + time.strftime("%Y%m%d-%H%M%S"))
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    kf = out / "key.json"
    items = json.loads(kf.read_text(encoding="utf-8")).get("items", {}) if kf.exists() else {}
    failed, t_start = 0, time.time()
    for i, (fid, p, k) in enumerate(jobs(), 1):
        if fid in items:
            continue
        g = graphs[fid]
        t0 = time.time()
        try:
            hist = comfy.wait(comfy.queue(g), timeout=1800)
            im = comfy.output_images(hist, out_node(g))[0].convert("RGB")
        except Exception as e:                # one failing run must not stop the round
            failed += 1
            items[fid] = {"pass": p, "subject": k, "seed": SEED, "error": f"{type(e).__name__}: {e}"}
            print(f"{i}/{len(graphs)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
            continue
        im.save(out / "bilder" / f"{fid}.png")
        wn = writer_node(g)
        written = "\n".join(map(str, hist.get("outputs", {}).get(wn, {}).get("text", []))) if wn else ""
        items[fid] = {"pass": p, "subject": k, "seed": SEED, "size": list(im.size), "secs": round(time.time() - t0, 1),
                      "vram_used_gb": zi1.vram_used_gb(a.url), "prompt": zi1.SUBJECTS[k][2], "written": written}
        kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(graphs)} {fid}: {items[fid]['secs']} s, VRAM {items[fid]['vram_used_gb']} GB", flush=True)
    write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(graphs)} pictures, {failed} failed, in {out}\n"
          f"View: {(out / 'vergleich.html').as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    """vergleich.html: one row per prompt, writer off / on in the columns; a click opens the picture at 100 %."""
    items = json.loads((out / "key.json").read_text(encoding="utf-8"))["items"]
    rows = []
    for k in SUBJECTS:
        what, size, prompt, _seeds = zi1.SUBJECTS[k]
        cells = []
        for p in PASSES:
            it = items.get(f"{p}-{k}")
            if not it:
                cells.append("<td>–</td>")
            elif "error" in it:
                cells.append(f"<td class=err>{html.escape(it['error'])}</td>")
            else:
                src = f"bilder/{p}-{k}.png"
                note = f"{it['secs']} s · VRAM {it['vram_used_gb']} GB"
                if it.get("written"):
                    note += f"<details><summary>Schreiber-Prompt</summary>{html.escape(it['written'])}</details>"
                cells.append(f"<td><a href='{src}' target=_blank><img src='{src}'></a><div>{note}</div></td>")
        rows.append(f"<tr><th>{html.escape(what)}<br><small>{size[0]}×{size[1]}, Seed {SEED}</small>"
                    f"<p>{html.escape(prompt)}</p></th>{''.join(cells)}</tr>")
    head = "".join(f"<th>{html.escape(PASS_NAME[p])}</th>" for p in PASSES)
    page = (f"<!doctype html><meta charset=utf-8><title>Z-Image Turbo ZI2</title><style>"
            "body{font:14px system-ui;background:#1b1b1b;color:#ddd;margin:16px}table{border-collapse:collapse}"
            "td,th{border:1px solid #444;padding:6px;vertical-align:top}th{text-align:left;width:220px}"
            "td img{width:520px;display:block}td div{font-size:12px;color:#aaa;max-width:520px}th p{font-weight:normal;"
            "color:#aaa}.err{color:#f77}</style><h1>Z-Image Turbo, ZI2: fp8-Encoder, Schreiber aus / an</h1>"
            f"<p>Graph {html.escape(WF.name)}, gleicher Seed. Klick aufs Bild: 100 %. Ordner: {html.escape(str(out))}</p>"
            f"<table><tr><th></th>{head}</tr>{''.join(rows)}</table>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
    r.add_argument("--into", help="resume in this folder")
    r.add_argument("--url", default=URL)
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    folder = Path(a.folder) if a.folder else max(BASE.glob("zi2-*"), key=lambda p: p.name)
    print(write_view(folder).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
