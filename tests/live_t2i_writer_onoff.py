"""Manual check (not part of run_all.py): G17 and G5, Text to image with and without the prompt writer, blind in pairs
(docs/plan/gpu-plaene.md, chosen 30.11.).

Never measured: the "Enhance my Prompt with LLM" tick starts off since the rule of 30.10. Every model runs each prompt
once with the writer and once without, all else the plugin's start settings of Text to image (its workflow's own steps,
CFG, sampler), 1024 x 1024, seed 1234. The user rates each pair blind (left / right in random order) with the rating
window of tests/live_fibo_llm.py.

- G17: Flux 3, Flux 2, Qwen, MOSS (``--models flux3 flux2 qwen moss``), 8 prompts x 2 = 64 pictures; Krea 2 optional.
- G5:  MiniMax (``--models minimax``), the same prompts, 16 pictures. Deviation from the plan (30.11.): pairs with and
  without the writer only; the comparison with Flux 3 and MOSS is in the G17 pictures of the same prompts and seed
  (``overview`` puts them side by side).

Prompts: 4 short ones (3 to 6 words) and 4 normal ones on known weak spots (backlight and hands, clock and calendar,
non-Latin text, counting).

    python tests\\live_t2i_writer_onoff.py run [--models flux3 flux2 qwen moss minimax] [--dry]
    python tests\\live_t2i_writer_onoff.py rate          (the newest round; or give its folder)
    python tests\\live_t2i_writer_onoff.py summary       (wins with / without, per model; ergebnis.md)
    python tests\\live_t2i_writer_onoff.py overview      (an HTML page: per prompt every model and both sides)

Output: data\\t2i-writer-onoff\\<time>\\ (bilder\\, key.json, bewertung.json, ergebnis.md, uebersicht.html).
"""
import argparse
import html
import json
import random
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_fibo_llm as lfl  # noqa: E402  (sets sys.path for pccomfy)

from pccomfy import config as cfgmod, models, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = cfgmod.CONFIG_DIR / "t2i-writer-onoff"
SEED = 1234
SIZE = 1024
DEFAULT_MODELS = ("flux3", "flux2", "qwen", "moss", "minimax")
PROMPTS = {
    1: "a red fox in snow",
    2: "old lighthouse at dusk",
    3: "busy street market in Marrakech",
    4: "portrait of an astronaut cat",
    5: "A woman in a sunlit wheat field at sunset, strong backlight through her hair, she holds a straw hat with both "
       "hands, warm film photo",
    6: "A round wall clock showing ten past three above a wooden desk, a paper calendar on the desk open at March 14, "
       "soft window light",
    7: 'A small ramen shop in Tokyo at night, a red paper lantern and a wooden sign with the word "ラーメン" in white '
       "letters, rain on the street, neon reflections",
    8: "Five green apples and three yellow lemons in a white ceramic bowl on a kitchen table, seen from above",
}


def label(it: dict) -> str:
    return "mit Schreiber" if it["llm"] else "ohne Schreiber"


lfl.BASE, lfl.label = BASE, label
lfl.TITLE = "Text to image: mit und ohne Schreiber blind vergleichen"
lfl.HEADING = "Text to image mit/ohne Schreiber (G17/G5):"


def wf_of(key: str) -> Path:
    return ROOT / "workflows" / models.BY_KEY[key].modes["txt2img"].workflow


def build(b, key: str, prompt: str, llm: bool):
    """The graph the plugin sends for this model's Text to image; only the writer switch differs."""
    wf = wf_of(key)
    req = Request(mode="txt2img", workflow=str(wf), enhance=llm)
    p = workflows.GenParams(prompt=prompt, seed=SEED, width=SIZE, height=SIZE)
    graph, out = Bridge._graph(b, req, p, None, None, str(wf), force_plain=not llm)
    writers = workflows.prompt_writers(graph)
    on = [nid for nid in writers if graph[nid].get("mode") != 4]
    assert bool(on) == llm, f"{key}: writer {'on' if llm else 'off'} expected, active writers {on} of {writers}"
    return graph, out


def written(hist: dict) -> str:
    """What the writer wrote: the first text output of the run (its preview node), for the notes."""
    for o in (hist.get("outputs") or {}).values():
        t = o.get("text") if isinstance(o, dict) else None
        if t:
            return str(t[0] if isinstance(t, list) else t)
    return ""


def cmd_run(a):
    if a.dry:
        b = Bridge.__new__(Bridge)
        for key in a.models:
            for prompt in PROMPTS.values():
                for llm in (False, True):
                    build(b, key, prompt, llm)
        print(f"dry: {len(a.models)} models x {len(PROMPTS)} prompts x 2 = {len(a.models) * len(PROMPTS) * 2} graphs ok "
              f"({SIZE} px, seed {SEED}; writer on/off checked)")
        return
    url = cfgmod.load()["comfyui"]["url"]
    host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({url}). Start it first.")
    out = BASE / time.strftime("%Y%m%d-%H%M%S")
    (out / "bilder").mkdir(parents=True)
    b = Bridge(lfl._NoPhotoCraft(), ComfyUI(url), out / "xch")
    key, pairs, n, t_start = {}, [], 0, time.time()
    total = len(a.models) * len(PROMPTS) * 2
    for m in a.models:              # one model after the other: each loads once
        for num, prompt in PROMPTS.items():
            pair = []
            for llm in (False, True):
                n += 1
                t0 = time.time()
                graph, out_node = build(b, m, prompt, llm)
                hist = b._wait(b.comfy.queue(graph), graph, str(wf_of(m)), 0, 1, "", lambda *x, **k: None)
                im = b.comfy.output_images(hist, out_node)[0].convert("RGB")
                fid = f"{len(key) + 1:04d}"
                im.save(out / "bilder" / f"{fid}.png")
                if llm:
                    (out / "bilder" / f"{fid}.txt").write_text(written(hist), encoding="utf-8")
                secs = round(time.time() - t0, 1)
                key[fid] = {"model": m, "prompt_nr": num, "seed": SEED, "llm": llm, "sekunden": secs}
                pair.append(fid)
                print(f"{n}/{total} {m} prompt {num} writer {'on' if llm else 'off'}: {secs:.0f} s", flush=True)
            pairs.append(pair)
            json.dump({"pairs": pairs, "items": key, "prompts": PROMPTS, "size": SIZE},
                      open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    rnd = random.Random(7)
    rnd.shuffle(pairs)
    for pair in pairs:
        rnd.shuffle(pair)                # which one had the writer is hidden
    json.dump({"pairs": pairs, "items": key, "prompts": PROMPTS, "size": SIZE},
              open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    write_overview(out)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min: {len(key)} pictures in {out}\n"
          f"Next: python tests\\live_t2i_writer_onoff.py rate", flush=True)


def cmd_summary(a):
    lfl.cmd_summary(a)
    out = lfl.latest(a.folder)
    key = json.load(open(out / "key.json", encoding="utf-8"))
    items = key["items"]
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    per = {}
    for rec in data.values():
        w = rec.get("wahl")
        if not w:
            continue
        m = items[rec["links"]]["model"]
        row = per.setdefault(m, {"mit Schreiber": 0, "ohne Schreiber": 0, "gleich": 0, "beide schlecht": 0})
        if w in ("links", "rechts"):
            row[label(items[rec[w]])] += 1
        else:
            row["gleich" if w == "gleich" else "beide schlecht"] += 1
    lines = ["", "Je Modell:", "", "| Modell | mit Schreiber | ohne Schreiber | gleich | beide schlecht | Zeit mit / ohne |",
             "|---|---|---|---|---|---|"]
    for m, row in per.items():
        t = {llm: [it["sekunden"] for it in items.values() if it["model"] == m and it["llm"] == llm] for llm in (True, False)}
        tm = " / ".join(f"{sum(v) / len(v):.0f} s" if v else "?" for v in t.values())
        lines.append(f"| {models.BY_KEY[m].label} | {row['mit Schreiber']} | {row['ohne Schreiber']} | {row['gleich']} | "
                     f"{row['beide schlecht']} | {tm} |")
    text = "\n".join(lines) + "\n"
    with open(out / "ergebnis.md", "a", encoding="utf-8") as f:
        f.write(text)
    print(text)


def write_overview(out: Path):
    key = json.load(open(out / "key.json", encoding="utf-8"))
    items = key["items"]
    rows = []
    for num, prompt in key["prompts"].items():
        cells = []
        for fid, it in sorted(items.items()):
            if str(it["prompt_nr"]) == str(num):
                cells.append(f'<figure><img src="bilder/{fid}.png"><figcaption>{html.escape(models.BY_KEY[it["model"]].label)}'
                             f' · {label(it)}</figcaption></figure>')
        rows.append(f"<h2>{html.escape(str(num))}: {html.escape(prompt)}</h2><main>{''.join(cells)}</main>")
    (out / "uebersicht.html").write_text(
        "<!doctype html><meta charset=utf-8><title>G17/G5 Übersicht</title><style>body{background:#333;color:#eee;"
        "font:14px sans-serif}main{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}"
        "img{width:100%}</style><h1>Text to image mit/ohne Schreiber (nicht blind)</h1>" + "".join(rows),
        encoding="utf-8")


def cmd_overview(a):
    out = lfl.latest(a.folder)
    write_overview(out)
    print((out / "uebersicht.html").as_uri())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS), choices=sorted(models.BY_KEY))
    r.add_argument("--dry", action="store_true", help="build and check the graphs only, no ComfyUI")
    for name in ("rate", "summary", "overview"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    a = ap.parse_args()
    {"run": cmd_run, "rate": lfl.cmd_rate, "summary": cmd_summary, "overview": cmd_overview}[a.cmd](a)


if __name__ == "__main__":
    main()
