"""Manual check (not part of run_all.py): the GPU probe ZI1 of Z-Image Turbo, Text to image (docs/plan/z-image.md, user
3.12.: "Neu gestartet, starte"). It builds the graph of ComfyUI's template (all core nodes: UNETLoader, ModelSamplingAuraFlow
shift 3, KSampler 8 steps CFG 1 res_multistep simple, CLIPLoader lumina2, ConditioningZeroOut, EmptySD3LatentImage,
VAE ae) and sends it to ComfyUI. Three passes over the same six subjects (photo, text in the picture, product, landscape
format, 2 MP, seed variety with three seeds = 8 pictures each):

    bf16     text encoder qwen_3_4b.safetensors (bf16)
    fp8      text encoder qwen_3_4b_fp8_mixed.safetensors
    writer   bf16, the short prompt first goes through the prompt writer (TextGenerate on the same qwen_3_4b)

    python tests\\live_zimage_probe.py run --dry       (builds the graphs, checks them against /object_info, queues nothing)
    python tests\\live_zimage_probe.py run [--passes bf16 fp8 writer] [--into <folder>]
    python tests\\live_zimage_probe.py view [folder]    (writes vergleich.html: subjects in rows, passes in columns)

Output: data\\zimage-probe\\<time>\\ (bilder\\, key.json with time, VRAM after each picture and the writer's prompt,
vergleich.html).
"""
from __future__ import annotations

import argparse
import html
import json
import socket
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = ROOT / "data" / "zimage-probe"
URL = "http://127.0.0.1:8188"
UNET = "z_image_turbo_int8_convrot.safetensors"
ENCODERS = {"bf16": "qwen_3_4b.safetensors", "fp8": "qwen_3_4b_fp8_mixed.safetensors", "writer": "qwen_3_4b.safetensors"}
PASSES = ("bf16", "fp8", "writer")
PASS_NAME = {"bf16": "Encoder bf16", "fp8": "Encoder fp8_mixed", "writer": "bf16 + Prompt-Schreiber"}

# the writer's system prompt: the general one of Flux 3 Text to image (workflows/flux3-klein-t2i.json node 171)
WRITER_SYSTEM = (
    "You are the prompt upsampler of an image generation model. The user sends a short, rough idea for a picture. Expand "
    "it into ONE detailed, self-contained English caption that goes straight into the image model. Output only the "
    "caption as one continuous block of prose, with no greetings, explanations, Markdown, JSON, lists or alternatives.\n\n"
    "Start with the medium and the subject (\"A photograph of ...\", \"An illustration of ...\"). Keep every explicit "
    "detail the user gives (count, position, colours, style, wording) and decide what is left open as one concrete plan: "
    "subject, setting, composition and camera view, lighting, materials and colours. Describe the finished picture as it "
    "looks, concretely, with natural, true-to-life colours unless the user asks for a stylised look. Transcribe any text "
    "that must appear verbatim inside double quotes. Typical length is 60 to 150 words.\n\nOutput only the caption.")

# key -> (what it checks, size, prompt, seeds)
SUBJECTS = {
    "foto": ("Foto, Menschen", (1024, 1024),
             "Candid photo of an elderly fisherman mending a net on a wooden pier at dawn, soft mist over the harbour.",
             (1234,)),
    "text": ("Text im Bild", (1024, 1024),
             'A hand-painted wooden sign outside a small bakery that reads "FRESH BREAD DAILY" and below it '
             '"since 1987", morning sunlight.', (1234,)),
    "produkt": ("Produkt", (1024, 1024),
                "Studio product photo of a matte black wireless headphone on a light grey stone pedestal, soft shadows.",
                (1234,)),
    "quer": ("Querformat", (1344, 768),
             "Wide landscape of a mountain lake in autumn, yellow larches on the shore, a red canoe on the water.",
             (1234,)),
    "2mp": ("2 MP", (1664, 1216),
            "Busy street market in Marrakech at golden hour, spice stalls, lanterns, people in motion, rich detail.",
            (1234,)),
    "seeds": ("Seed-Abwechslung", (1024, 1024),
              "Portrait of a young woman with short dark hair in a yellow raincoat, city street in the rain.",
              (1, 2, 3)),
}

# node ids of the graph below
UNET_N, SHIFT_N, CLIP_N, ENC_N, NEG_N, LAT_N, SAMP_N, VAE_N, DEC_N, OUT_N = "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"
SYS_N, GEN_N, SHOW_N = "20", "21", "22"


def build_graph(pass_: str, key: str, seed: int) -> dict:
    _what, (w, h), prompt, _seeds = SUBJECTS[key]
    g = {
        UNET_N: {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        SHIFT_N: {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": [UNET_N, 0], "shift": 3}},
        CLIP_N: {"class_type": "CLIPLoader", "inputs": {"clip_name": ENCODERS[pass_], "type": "lumina2", "device": "default"}},
        ENC_N: {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [CLIP_N, 0]}},
        NEG_N: {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [ENC_N, 0]}},
        LAT_N: {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        SAMP_N: {"class_type": "KSampler", "inputs": {
            "seed": int(seed), "steps": 8, "cfg": 1, "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1,
            "model": [SHIFT_N, 0], "positive": [ENC_N, 0], "negative": [NEG_N, 0], "latent_image": [LAT_N, 0]}},
        VAE_N: {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        DEC_N: {"class_type": "VAEDecode", "inputs": {"samples": [SAMP_N, 0], "vae": [VAE_N, 0]}},
        OUT_N: {"class_type": "PreviewImage", "inputs": {"images": [DEC_N, 0]}},
    }
    if pass_ == "writer":
        g[SYS_N] = {"class_type": "PrimitiveStringMultiline", "inputs": {"value": WRITER_SYSTEM}}
        g[GEN_N] = {"class_type": "TextGenerate", "inputs": {
            "clip": [CLIP_N, 0], "system_prompt": [SYS_N, 0], "prompt": prompt, "max_length": 1024,
            "sampling_mode": "on", "sampling_mode.temperature": 0.7, "sampling_mode.top_k": 64,
            "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.0,
            "sampling_mode.seed": int(seed), "sampling_mode.presence_penalty": 0.0, "thinking": False,
            "use_default_template": True, "mtp": "auto"}}
        g[SHOW_N] = {"class_type": "PreviewAny", "inputs": {"source": [GEN_N, 0]}}
        g[ENC_N]["inputs"]["text"] = [GEN_N, 0]
    return g


def jobs(passes=PASSES) -> list:
    """(fid, pass, subject, seed), one pass after the other (one encoder loaded at a time)."""
    return [(f"{p}-{k}-s{s}", p, k, s) for p in passes for k, v in SUBJECTS.items() for s in v[3]]


def get_json(url: str, path: str):
    req = urllib.request.Request(url.rstrip("/") + path, headers={"Connection": "close"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def vram_used_gb(url: str) -> float | None:
    try:
        d = get_json(url, "/system_stats")["devices"][0]
        return round((d["vram_total"] - d["vram_free"]) / 2 ** 30, 2)
    except Exception:
        return None


def check_graph(g: dict, info: dict) -> list[str]:
    bad = []
    for nid, n in g.items():
        spec = info.get(n["class_type"])
        if spec is None:
            bad.append(f"{nid}: unknown node {n['class_type']}")
            continue
        req = spec["input"].get("required", {})
        known = set(req) | set(spec["input"].get("optional", {}))
        for name, val in n["inputs"].items():
            if name.split(".")[0] not in known:
                bad.append(f"{nid} {n['class_type']}: unknown input {name}")
            elif isinstance(val, str) and isinstance(req.get(name, [None])[0], list) and val not in req[name][0]:
                bad.append(f"{nid} {n['class_type']}: {name}={val} not offered")
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str) and val[0] not in g:
                bad.append(f"{nid}: link to missing node {val[0]}")
    return bad


def cmd_dry(a) -> int:
    graphs = {fid: build_graph(p, k, s) for fid, p, k, s in jobs(a.passes)}
    classes = {n["class_type"] for g in graphs.values() for n in g.values()}
    info = {}
    for c in classes:
        info.update(get_json(a.url, f"/object_info/{c}"))
    failed = 0
    for fid, g in graphs.items():
        bad = check_graph(g, info)
        failed += bool(bad)
        print(f"{fid}: {len(g)} nodes " + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
    print(f"\nDRY RUN: {len(graphs)} graphs, {failed} with problems", flush=True)
    return failed


def cmd_run(a) -> int:
    if a.dry:
        return cmd_dry(a)
    from pccomfy.comfy import ComfyUI
    host, port = a.url.split("//")[-1].split(":")[0], int(a.url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({a.url}). Start it first.")
    comfy = ComfyUI(a.url)
    out = Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")
    (out / "bilder").mkdir(parents=True, exist_ok=True)
    kf = out / "key.json"
    items = json.loads(kf.read_text(encoding="utf-8")).get("items", {}) if kf.exists() else {}
    js = jobs(a.passes)
    failed, t_start = 0, time.time()
    for i, (fid, p, k, seed) in enumerate(js, 1):
        if fid in items:
            continue
        g = build_graph(p, k, seed)
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(g), timeout=1800)
            im = comfy.output_images(h, OUT_N)[0].convert("RGB")
        except Exception as e:                # one failing run must not stop the round
            failed += 1
            items[fid] = {"pass": p, "subject": k, "seed": seed, "error": f"{type(e).__name__}: {e}"}
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
            continue
        im.save(out / "bilder" / f"{fid}.png")
        written = "\n".join(map(str, h.get("outputs", {}).get(SHOW_N, {}).get("text", [])))
        items[fid] = {"pass": p, "subject": k, "seed": seed, "size": list(im.size), "secs": round(time.time() - t0, 1),
                      "vram_used_gb": vram_used_gb(a.url), "prompt": SUBJECTS[k][2], "written": written}
        kf.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{i}/{len(js)} {fid}: {items[fid]['secs']} s, VRAM {items[fid]['vram_used_gb']} GB", flush=True)
    write_view(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {len(js)} pictures, {failed} failed, in {out}\n"
          f"View: {(out / 'vergleich.html').as_uri()}", flush=True)
    return failed


def write_view(out: Path) -> Path:
    """vergleich.html: one row per subject and seed, one column per pass; a click opens the picture at 100 %."""
    items = json.loads((out / "key.json").read_text(encoding="utf-8"))["items"]
    passes = [p for p in PASSES if any(v["pass"] == p for v in items.values())]
    rows = []
    for k, (what, size, prompt, seeds) in SUBJECTS.items():
        for s in seeds:
            cells = []
            for p in passes:
                it = items.get(f"{p}-{k}-s{s}")
                if not it:
                    cells.append("<td>–</td>")
                elif "error" in it:
                    cells.append(f"<td class=err>{html.escape(it['error'])}</td>")
                else:
                    src = f"bilder/{p}-{k}-s{s}.png"
                    note = f"{it['secs']} s · VRAM {it['vram_used_gb']} GB"
                    if it.get("written"):
                        note += f"<details><summary>Schreiber-Prompt</summary>{html.escape(it['written'])}</details>"
                    cells.append(f"<td><a href='{src}' target=_blank><img src='{src}'></a><div>{note}</div></td>")
            rows.append(f"<tr><th>{html.escape(what)}<br><small>{size[0]}×{size[1]}, Seed {s}</small>"
                        f"<p>{html.escape(prompt)}</p></th>{''.join(cells)}</tr>")
    head = "".join(f"<th>{html.escape(PASS_NAME[p])}</th>" for p in passes)
    page = (f"<!doctype html><meta charset=utf-8><title>Z-Image Turbo ZI1</title><style>"
            "body{font:14px system-ui;background:#1b1b1b;color:#ddd;margin:16px}table{border-collapse:collapse}"
            "td,th{border:1px solid #444;padding:6px;vertical-align:top}th{text-align:left;width:220px}"
            "td img{width:420px;display:block}td div{font-size:12px;color:#aaa;max-width:420px}th p{font-weight:normal;"
            "color:#aaa}.err{color:#f77}</style><h1>Z-Image Turbo, Probe ZI1</h1>"
            f"<p>Klick aufs Bild: 100 %. Ordner: {html.escape(str(out))}</p>"
            f"<table><tr><th></th>{head}</tr>{''.join(rows)}</table>")
    path = out / "vergleich.html"
    path.write_text(page, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--passes", nargs="+", default=list(PASSES), choices=list(PASSES))
    r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
    r.add_argument("--into", help="resume in this folder")
    r.add_argument("--url", default=URL)
    v = sub.add_parser("view")
    v.add_argument("folder", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    folder = Path(a.folder) if a.folder else max(BASE.iterdir(), key=lambda p: p.name)
    print(write_view(folder).as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
