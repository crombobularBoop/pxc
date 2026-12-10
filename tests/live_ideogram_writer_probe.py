"""Manual check (not part of run_all.py): C1 of the test day 1.12., which language model writes Ideogram 4's JSON prompt
(docs/plan/testplan-2026-12-01.md, block C; decision 30.11. spät in docs/plan/entscheidungen.md: "testen wir dann 3
verschiedene gegeneinander"). Ideogram 4 needs a full JSON caption; plain prompts give the safety filter or random
pictures (30.11.), so PxC will always put a writer in front. Three writers, the same system text, the same prompts:

    A  Qwen 3.5 9B w4a8      qwen3.5_9b_w4a8_gptq.safetensors       (7.3 GB, the writer of MOSS and MiniMax)
    B  Qwen3-VL 4B int8      qwen3vl_4b_int8_convrot.safetensors    (4.9 GB, the writer of Flux 2, Fibo, Krea; lightest)
    C  Qwen3-VL 8B int8      qwen3vl_8b_int8_convrot.safetensors    (9.4 GB, the same file as Ideogram's text encoder)

System text: the "Ideogram4 Caption Prompt Template" of ComfyUI's own template image_ideogram4_t2i_int8.json (package
comfyui_workflow_templates_json; its [SYSTEM] part, about 27 000 characters, and its [USER] lines with the ratio and the
idea). The script reads it from the ComfyUI install (found from the running server) or from --system-file, and keeps a
copy in the round's folder. Writer settings: PxC's standard (temperature 0.7, top_k 64, top_p 0.95, min_p 0.05,
thinking off, max 4096 tokens, writer seed 1234).

The round has two phases, so every model loads once: (1) each writer writes all six prompts (the time per text, the
first one with the model load, is kept apart), (2) Ideogram 4 draws all 18 pictures from those texts, preset Default
(20 steps), 1024 x 1024, seed 1234. The JSON goes straight into the text encoder (minified when it is valid, as written
when it is not: then the picture shows what an invalid answer does).

    python tests\\live_ideogram_writer_probe.py plan
    python tests\\live_ideogram_writer_probe.py run --dry [--url http://127.0.0.1:8188]   (no GPU: graphs vs /object_info)
    python tests\\live_ideogram_writer_probe.py run [--writers A B C] [--into <folder>] [--clean]
    python tests\\live_ideogram_writer_probe.py rate [folder]      (blind: per prompt the three pictures in random order)
    python tests\\live_ideogram_writer_probe.py summary [folder]   (wins, faults, valid JSON, times per writer)

Re-probe (user 1.12., option 3 after round 1): ``run --writers A B --clean``. --clean takes the template's
transparent-background rules out of the system text (round 1: every picture with a Photoshop-like transparency grid
came from a text with "transparent background", 4x C, 1x B) and asks for a real, opaque background that fills the frame.
An answer that misses only closing brackets at its end (writer A in round 1, every time) is repaired before it goes to
the encoder, as PxC would do; key.json marks it "repariert".

Output: data\\ideogram-writer-probe\\<time>\\ (texte\\, bilder\\, system.txt, key.json, bewertung.json, ergebnis.md).
Needs ComfyUI 0.46 with the Ideogram 4 files and the three writer files; nothing in the plugin changes.
"""
from __future__ import annotations

import argparse
import copy
import glob
import json
import random
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from live_layout_flux3_probe import check_graph, fetch_info     # noqa: E402  (only reads /object_info)

BASE = ROOT / "data" / "ideogram-writer-probe"
WORKFLOW = ROOT / "workflows" / "ideogram4-t2i.json"
URL = "http://127.0.0.1:8188"
SEED = 1234
SIZE = 1024
RATIO = "1:1"
TEMPLATE = "image_ideogram4_t2i_int8.json"
ENC, BUILDER, NOISE, OUT = "6", "5", "12", "16"           # node ids in workflows/ideogram4-t2i.json

# (label, clip file, CLIPLoader type); B as the Flux 2 writer, C with the same type (the dry run checks the choices)
WRITERS = {
    "A": ("Qwen 3.5 9B w4a8", "qwen3.5_9b_w4a8_gptq.safetensors", "moss_image"),
    "B": ("Qwen3-VL 4B int8", "qwen3vl_4b_int8_convrot.safetensors", "stable_diffusion"),
    "C": ("Qwen3-VL 8B int8", "qwen3vl_8b_int8_convrot.safetensors", "stable_diffusion"),
}
# PxC's standard writer settings (workflows/moss-image-t2i.json), thinking off as the template's [META] says
SAMPLING = {"max_length": 4096, "sampling_mode": "on", "sampling_mode.temperature": 0.7, "sampling_mode.top_k": 64,
            "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.0,
            "sampling_mode.seed": SEED, "sampling_mode.presence_penalty": 0.0, "thinking": False,
            "use_default_template": True, "mtp": "auto"}

# six everyday prompts as a user types them (test plan: landscape, portrait, product, poster with text, interior, animal)
PROMPTS = {
    1: "misty mountain lake at sunrise with a small wooden boat",
    2: "portrait of an old fisherman with a grey beard and a yellow raincoat",
    3: "a bottle of olive oil on a kitchen counter, product photo",
    4: 'concert poster for a jazz night with the title "BLUE NOTES" and the date "FRIDAY 12 MAY"',
    5: "cozy living room with a green sofa, plants and evening light",
    6: "a red panda sitting on a branch in the rain",
}
PROMPT_NAME = {1: "Landschaft", 2: "Porträt", 3: "Produkt", 4: "Plakat mit Text", 5: "Innenraum", 6: "Tier"}

FAULTS = (
    ("1", "safety", "Safety-Filter / Sperrbild"),
    ("2", "missed", "Prompt verfehlt (Motiv falsch oder fehlt)"),
    ("3", "text", "Schrift falsch oder fehlt"),
    ("4", "artifact", "Bildfehler (Hände, Gesicht, Verzerrung)"),
)


# ---------- the system text ----------

def split_template(full: str) -> tuple[str, str]:
    """The template's caption text -> (system part, user part with {{ratio}} and {{original_prompt}})."""
    head, sep, user = full.partition("[USER]")
    if not sep or "[SYSTEM]" not in head:
        raise ValueError("no [SYSTEM] ... [USER] in the template text")
    return head.split("[SYSTEM]", 1)[1].strip(), user.strip()


def template_text(tmpl: dict) -> str:
    """The longest text in the template that holds [SYSTEM] and [USER] (the caption prompt template's system node)."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and "[SYSTEM]" in o and "[USER]" in o:
            found.append(o)
    walk(tmpl)
    if not found:
        raise ValueError(f"{TEMPLATE}: no caption prompt template text found")
    return max(found, key=len)


def find_template(url: str) -> Path | None:
    """image_ideogram4_t2i_int8.json of the ComfyUI install that listens at url (portable or venv layout)."""
    from pccomfy import comfydir
    root = comfydir.find_root(url)
    if root is None:
        return None
    for base in (root, root.parent):
        pats = (f"{base}/python_embeded/Lib/site-packages/comfyui_workflow_templates_json/templates/{TEMPLATE}",
                f"{base}/*venv*/Lib/site-packages/comfyui_workflow_templates_json/templates/{TEMPLATE}",
                f"{base}/*venv*/lib/python3*/site-packages/comfyui_workflow_templates_json/templates/{TEMPLATE}")
        for pat in pats:
            hits = glob.glob(pat)
            if hits:
                return Path(hits[0])
    return None


OPAQUE_RULE = ("## BACKGROUND IS ALWAYS OPAQUE\n\nThe picture is always a finished, opaque image that fills the whole "
               "frame. Never use a transparent background, alpha, cutout or sticker look, and never write the words "
               "'transparent background'; when the idea names no setting, describe a fitting real backdrop.")


def clean_system(system: str) -> str:
    """The system text without the transparent-background rules (its bullet and its last section), plus OPAQUE_RULE."""
    text = "\n".join(ln for ln in system.splitlines() if not ln.lstrip().startswith("- For transparent backgrounds"))
    head, sep, _tail = text.partition("## TRANSPARENT BACKGROUND")
    if not sep:
        raise ValueError("the system text has no TRANSPARENT BACKGROUND section any more")
    return head.rstrip() + "\n\n" + OPAQUE_RULE


def load_system(a) -> tuple[str, str, str]:
    """(system, user template, where it came from), cleaned with --clean; --system-file wins, then a copy in --into
    (already as run), then the ComfyUI install."""
    system, user, src = _load_system(a)
    if getattr(a, "clean", False) and "## TRANSPARENT BACKGROUND" in system:
        system, src = clean_system(system), src + " (bereinigt: ohne Transparenz-Regeln)"
    return system, user, src


def _load_system(a) -> tuple[str, str, str]:
    if a.system_file:
        p = Path(a.system_file)
        text = p.read_text(encoding="utf-8")
        if p.suffix == ".json":
            text = template_text(json.loads(text))
        return (*split_template(text), str(p))
    if getattr(a, "into", None) and (Path(a.into) / "system.txt").exists():
        p = Path(a.into) / "system.txt"
        return (*split_template(p.read_text(encoding="utf-8")), str(p))
    p = find_template(a.url)
    if p is None:
        sys.exit(f"{TEMPLATE} not found (ComfyUI at {a.url} not running, or no template package); give --system-file")
    return (*split_template(template_text(json.loads(p.read_text(encoding="utf-8")))), str(p))


def user_turn(user_tmpl: str, prompt: str) -> str:
    return (user_tmpl.replace("{{ratio}}", RATIO).replace("{{width}}", str(SIZE)).replace("{{height}}", str(SIZE))
            .replace("{{original_prompt}}", prompt))


# ---------- the answer ----------

def close_brackets(t: str) -> str | None:
    """t plus the closing brackets it lacks at its end (strings respected); None when nothing is missing or a closer
    does not match."""
    stack, in_str, esc = [], False, False
    for ch in t:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack.pop() != ch:
                return None
    if in_str or not stack:
        return None
    return t + "".join(reversed(stack))


def parse_answer(text: str) -> tuple[dict | None, str]:
    """The writer's JSON (code fences and words around it dropped) and what is wrong with it ('' = valid; "repariert" =
    valid after adding missing closing brackets)."""
    t = text.strip()
    if "</think>" in t:
        t = t.rsplit("</think>", 1)[1].strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None, "kein JSON"
    repaired = False
    try:
        d = json.loads(t[i:j + 1])
    except json.JSONDecodeError as e:
        fixed = close_brackets(t[i:j + 1])
        try:
            d = json.loads(fixed) if fixed else None
        except json.JSONDecodeError:
            d = None
        if d is None:
            return None, f"JSON kaputt ({e.msg})"
        repaired = True
    if not isinstance(d, dict):
        return None, "kein JSON-Objekt"
    probs = []
    if not str(d.get("high_level_description", "")).strip():
        probs.append("high_level_description fehlt")
    comp = d.get("compositional_deconstruction")
    if not isinstance(comp, dict) or not str(comp.get("background", "")).strip():
        probs.append("background fehlt")
    elif not isinstance(comp.get("elements", []), list):
        probs.append("elements ist keine Liste")
    if probs:
        return d, "; ".join(probs)
    return d, "repariert" if repaired else ""


def encoder_text(raw: str) -> tuple[str, bool, str]:
    """What goes into Ideogram's text encoder: the JSON minified when it parses, else the raw answer."""
    d, prob = parse_answer(raw)
    if d is None:
        return raw.strip(), False, prob
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")), prob in ("", "repariert"), prob


# ---------- graphs ----------

def writer_graph(w: str, system: str, user: str) -> dict:
    label, clip, typ = WRITERS[w]
    return {
        "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip, "type": typ, "device": "default"},
              "_meta": {"title": f"Writer {w}: {label}"}},
        "2": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": system},
              "_meta": {"title": "System text (Ideogram4 caption prompt template)"}},
        "3": {"class_type": "TextGenerate", "inputs": {"clip": ["1", 0], "system_prompt": ["2", 0], "prompt": user,
                                                       **SAMPLING}, "_meta": {"title": "Writer"}},
        "4": {"class_type": "PreviewAny", "inputs": {"source": ["3", 0]}, "_meta": {"title": "Written JSON"}},
    }


def image_graph(text: str, seed: int = SEED) -> dict:
    """workflows/ideogram4-t2i.json (preset Default, the plugin's graph) with the text straight into the encoder."""
    g = copy.deepcopy(json.loads(WORKFLOW.read_text(encoding="utf-8")))
    g.pop(BUILDER)
    g[ENC]["inputs"]["text"] = text
    g[NOISE]["inputs"]["noise_seed"] = seed
    for nid in ("11", "13"):
        g[nid]["inputs"]["width"] = g[nid]["inputs"]["height"] = SIZE
    return g


def jobs(writers) -> list[tuple[str, str, int]]:
    """(file id, writer, prompt number), writer by writer so every model loads once."""
    return [(f"{w}-p{n}", w, n) for w in writers for n in PROMPTS]


# ---------- commands ----------

def cmd_plan(a):
    print("Ideogram-Schreiber C1: drei Schreiber, gleicher Systemtext (Comfy-Vorlage), gleiche Prompts\n")
    for w in a.writers:
        label, clip, typ = WRITERS[w]
        print(f"  {w}  {label:18} {clip} (Typ {typ})")
    print()
    for n, p in PROMPTS.items():
        print(f"  {n}  {PROMPT_NAME[n]:16} {p}")
    k = len(jobs(a.writers))
    print(f"\n{k} Texte, dann {k} Bilder (Ideogram 4 Default, {SIZE} px, Seed {SEED}); "
          f"etwa {k * 25 // 60 + k * 45 // 60} min (grob: 25 s je Text, 45 s je Bild, Ladezeiten dazu)")


def cmd_dry(a) -> int:
    system, user, src = load_system(a)
    print(f"Systemtext: {len(system)} Zeichen aus {src}", flush=True)
    graphs = {f"text {fid}": writer_graph(w, system, user_turn(user, PROMPTS[n])) for fid, w, n in jobs(a.writers)}
    graphs["bild (Beispiel)"] = image_graph('{"aspect_ratio":"1:1","high_level_description":"test"}')
    info = fetch_info(a.url, {n["class_type"] for g in graphs.values() for n in g.values()})
    if info is None:
        print(f"ComfyUI antwortet nicht ({a.url}): nur der Aufbau wird geprüft.", flush=True)
    failed = 0
    for name, g in graphs.items():
        bad = check_graph(g, info) if info is not None else []
        bad += [f"link to missing node {v[0]}" for n in g.values() for v in n["inputs"].values()
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in g]
        failed += bool(bad)
        print(f"{name}: {len(g)} nodes: " + ("ok" if not bad else "PROBLEM: " + "; ".join(bad)), flush=True)
    for raw, want in (('```json\n{"aspect_ratio":"1:1","high_level_description":"x",'
                       '"compositional_deconstruction":{"background":"y","elements":[]}}\n```', True),
                      ("A lake at dawn.", False)):
        _t, ok, prob = encoder_text(raw)
        if ok != want:
            failed += 1
            print(f"parse check FAILED for {raw[:40]!r}: {prob}", flush=True)
    print(f"\nDRY RUN: {len(graphs)} graphs, {failed} with problems. Not checked without the GPU: whether TextGenerate "
          "can write with each file and type (C: the encoder file as a writer).", flush=True)
    return failed


def cmd_run(a) -> int:
    if a.dry:
        return cmd_dry(a)
    from live_progress import Left
    from pccomfy.comfy import ComfyUI
    host, port = a.url.split("//")[-1].split(":")[0], int(a.url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({a.url}). Start it first.")
    system, user, src = load_system(a)
    comfy = ComfyUI(a.url)
    out = Path(a.into) if a.into else BASE / time.strftime("%Y%m%d-%H%M%S")
    for sub in ("texte", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    (out / "system.txt").write_text(f"[SYSTEM]\n{system}\n\n[USER]\n{user}\n", encoding="utf-8")
    kf = out / "key.json"
    key = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {"items": {}}
    items = key["items"]

    def write_key():
        groups = {}
        for fid, it in items.items():
            if it.get("bild"):
                groups.setdefault(str(it["prompt_nr"]), []).append(fid)
        rnd = random.Random(1201)
        order = []
        for n in sorted(groups, key=int):
            g = sorted(groups[n])
            rnd.shuffle(g)                      # blind: the writer's place in the row is random
            order.append({"prompt_nr": int(n), "fids": g})
        rnd.shuffle(order)
        key.update({"order": order, "prompts": PROMPTS, "writers": {w: WRITERS[w][0] for w in a.writers},
                    "seed": SEED, "size": SIZE, "system_source": src, "clean": bool(getattr(a, "clean", False)), "system_chars": len(system), "sampling": SAMPLING})
        kf.write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")

    js = jobs(a.writers)
    failed, t_start = 0, time.time()
    print(f"Phase 1: {len(js)} Texte", flush=True)
    left, prev = Left(len(js)), None
    for i, (fid, w, n) in enumerate(js, 1):
        if fid in items:
            continue
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(writer_graph(w, system, user_turn(user, PROMPTS[n]))), timeout=1200)
            raw = "\n".join(str(x) for o in h.get("outputs", {}).values() for x in (o.get("text") or []))
        except Exception as e:                  # one failing run must not stop the round
            failed += 1
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        text, ok, prob = encoder_text(raw)
        (out / "texte" / f"{fid}.txt").write_text(raw, encoding="utf-8")
        items[fid] = {"writer": w, "prompt_nr": n, "prompt": PROMPTS[n], "schreib_s": round(time.time() - t0, 1),
                      "mit_laden": w != prev, "json_ok": ok, "json_problem": prob, "woerter": len(raw.split()),
                      "encoder_text": text}
        prev = w
        write_key()
        print(f"{i}/{len(js)} {fid}: {items[fid]['schreib_s']} s, JSON {'ok' if ok else 'NICHT ok: ' + prob}"
              + left(i), flush=True)
    todo = [fid for fid, _w, _n in js if fid in items and not items[fid].get("bild")]
    print(f"\nPhase 2: {len(todo)} Bilder", flush=True)
    left = Left(len(todo))
    for i, fid in enumerate(todo, 1):
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(image_graph(items[fid]["encoder_text"])), timeout=1200)
            im = comfy.output_images(h, OUT)[0].convert("RGB")
        except Exception as e:
            failed += 1
            print(f"{i}/{len(todo)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        im.save(out / "bilder" / f"{fid}.png")
        items[fid].update({"bild": f"{fid}.png", "bild_s": round(time.time() - t0, 1)})
        write_key()
        print(f"{i}/{len(todo)} {fid}: {items[fid]['bild_s']} s" + left(i), flush=True)
    write_key()
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min, {failed} failed, in {out}\n"
          f"Next: python tests\\live_ideogram_writer_probe.py rate", flush=True)
    return failed


def latest(folder) -> Path:
    if folder:
        return Path(folder)
    rounds = sorted(p for p in BASE.glob("*") if (p / "key.json").exists())
    if not rounds:
        sys.exit(f"no round in {BASE}")
    return rounds[-1]


def cmd_rate(a):
    """Per prompt the three pictures side by side (writer hidden). Keys: 1 2 3 best picture, 0 none good, F then 1-3
    and a fault digit toggles a fault of that picture (also by the boxes), arrows to move."""
    import tkinter as tk
    from PIL import Image, ImageTk
    out = latest(a.folder)
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    order = key["order"]
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    bg, fg = "#282828", "#e6e6e6"
    root = tk.Tk()
    root.title("Ideogram-Schreiber bewerten (blind)")
    root.configure(bg=bg)
    st = {"i": next((k for k, g in enumerate(order) if not data.get(str(g["prompt_nr"]), {}).get("bestes")), 0),
          "loading": False, "photos": []}
    top = tk.Label(root, bg=bg, fg=fg, font=("Segoe UI", 12, "bold"), wraplength=1800, justify="left")
    top.pack(pady=(8, 4))
    row = tk.Frame(root, bg=bg)
    row.pack()
    cols, pics, fvars = [], [], []
    for k in range(3):
        c = tk.Frame(row, bg=bg)
        c.pack(side="left", padx=6, anchor="n")
        tk.Label(c, text=f"Bild {k + 1}", bg=bg, fg=fg, font=("Segoe UI", 11, "bold")).pack()
        lbl = tk.Label(c, bg=bg)
        lbl.pack()
        vs = {code: tk.BooleanVar() for _d, code, _t in FAULTS}
        for d, code, text in FAULTS:
            tk.Checkbutton(c, text=f"{d}  {text}", variable=vs[code], bg=bg, fg="#f0c674", selectcolor="#535353",
                           activebackground=bg, activeforeground="#ffffff", font=("Segoe UI", 10),
                           command=lambda: save()).pack(anchor="w")
        cols.append(c)
        pics.append(lbl)
        fvars.append(vs)
    best, note = tk.StringVar(), tk.StringVar()
    bf = tk.Frame(root, bg=bg)
    bf.pack(pady=6)
    tk.Label(bf, text="Bestes Bild:", bg=bg, fg=fg, font=("Segoe UI", 11)).pack(side="left", padx=6)
    for v, t in (("1", "1"), ("2", "2"), ("3", "3"), ("keins", "keins gut (0)")):
        tk.Radiobutton(bf, text=t, variable=best, value=v, bg=bg, fg="#7bd389", selectcolor="#535353",
                       activebackground=bg, activeforeground="#ffffff", font=("Segoe UI", 11),
                       command=lambda: save()).pack(side="left", padx=8)
    nf = tk.Frame(root, bg=bg)
    nf.pack(pady=4)
    tk.Label(nf, text="Notiz:", bg=bg, fg="#cfcfcf").pack(side="left")
    ent = tk.Entry(nf, textvariable=note, bg="#535353", fg="#ffffff", insertbackground="#ffffff", width=90)
    ent.pack(side="left", padx=6)
    nav = tk.Frame(root, bg=bg)
    nav.pack(pady=4)
    tk.Button(nav, text="← Zurück", command=lambda: go(-1)).pack(side="left")
    tk.Button(nav, text="Weiter →", command=lambda: go(1)).pack(side="left", padx=8)
    status = tk.Label(nav, bg=bg, fg="#9a9a9a")
    status.pack(side="left", padx=16)

    def count():
        done = sum(1 for g in order if data.get(str(g["prompt_nr"]), {}).get("bestes"))
        status.configure(text=f"bewertet: {done}/{len(order)}  ·  gespeichert in {fout}")

    def show():
        g = order[st["i"]]
        n = str(g["prompt_nr"])
        top.configure(text=f"Prompt {st['i'] + 1}/{len(order)} ({PROMPT_NAME.get(int(n), '')}): {key['prompts'][n]}")
        side_px = min((root.winfo_screenwidth() - 80) // 3, root.winfo_screenheight() - 330)
        st["photos"] = []
        for k, lbl in enumerate(pics):
            if k < len(g["fids"]):
                im = Image.open(out / "bilder" / f"{g['fids'][k]}.png").convert("RGB")
                im.thumbnail((side_px, side_px))
                ph = ImageTk.PhotoImage(im)
                st["photos"].append(ph)
                lbl.configure(image=ph)
            else:
                lbl.configure(image="")
        st["loading"] = True
        rec = data.get(n, {})
        best.set(rec.get("bestes", ""))
        note.set(rec.get("notiz", ""))
        for k, vs in enumerate(fvars):
            fid = g["fids"][k] if k < len(g["fids"]) else ""
            for code, var in vs.items():
                var.set(code in rec.get("fehler", {}).get(fid, []))
        st["loading"] = False
        count()

    def save():
        if st["loading"]:
            return
        g = order[st["i"]]
        b = best.get()
        data[str(g["prompt_nr"])] = {
            "bestes": b, "bestes_fid": g["fids"][int(b) - 1] if b.isdigit() and int(b) <= len(g["fids"]) else "",
            "notiz": note.get().strip(),
            "fehler": {fid: [code for _d, code, _t in FAULTS if fvars[k][code].get()]
                       for k, fid in enumerate(g["fids"])}}
        fout.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        count()

    def go(step):
        st["i"] = max(0, min(len(order) - 1, st["i"] + step))
        show()

    def key_press(e):
        if root.focus_get() is ent:
            return
        if e.char in ("1", "2", "3", "0"):
            best.set("keins" if e.char == "0" else e.char)
            save()
        elif e.keysym in ("Right", "Left"):
            go(1 if e.keysym == "Right" else -1)

    note.trace_add("write", lambda *x: save())
    root.bind("<Key>", key_press)
    root.bind("<Button-1>", lambda e: root.focus_set() if e.widget in pics else None)
    root.state("zoomed")
    show()
    root.mainloop()


def summarize(key: dict, data: dict) -> str:
    items, writers = key["items"], key["writers"]
    stat = {w: {"bestes": 0, "fehlerfrei": 0, "fehler": {}, "json_ok": 0, "n": 0, "schreib": [], "laden": [],
                "woerter": []} for w in writers}
    for fid, it in items.items():
        s = stat[it["writer"]]
        s["n"] += 1
        s["json_ok"] += bool(it["json_ok"])
        s["woerter"].append(it["woerter"])
        (s["laden"] if it["mit_laden"] else s["schreib"]).append(it["schreib_s"])
    nones = 0
    for rec in data.values():
        if rec.get("bestes") == "keins":
            nones += 1
        elif rec.get("bestes_fid"):
            stat[items[rec["bestes_fid"]]["writer"]]["bestes"] += 1
        for fid, codes in rec.get("fehler", {}).items():
            s = stat[items[fid]["writer"]]
            s["fehlerfrei"] += not codes
            for c in codes:
                s["fehler"][c] = s["fehler"].get(c, 0) + 1
    names = {code: text for _d, code, text in FAULTS}
    lines = ["# Ideogram-Schreiber C1 Blindtest", "",
             f"{len(data)} von {len(key['order'])} Prompts bewertet; „keins gut“: {nones}. Seed {key['seed']}, "
             f"{key['size']} px, Systemtext {key['system_chars']} Zeichen ({key['system_source']}).", "",
             "| Schreiber | bestes Bild | fehlerfrei | JSON gültig | Schreibzeit (ohne Laden) | erster Text mit Laden | Wörter |",
             "|---|---|---|---|---|---|---|"]
    mean = lambda v: f"{sum(v) / len(v):.0f} s" if v else "?"     # noqa: E731
    for w, s in stat.items():
        lines.append(f"| {w} {writers[w]} | {s['bestes']} | {s['fehlerfrei']} | {s['json_ok']}/{s['n']} | "
                     f"{mean(s['schreib'])} | {mean(s['laden'])} | "
                     f"{round(sum(s['woerter']) / len(s['woerter'])) if s['woerter'] else '?'} |")
    lines += ["", "Fehler je Schreiber:", ""]
    for w, s in stat.items():
        lines.append(f"- {w}: " + (", ".join(f"{names[c]} {k}" for c, k in s["fehler"].items()) or "keine"))
    notes = [f"- Prompt {n}: {r['notiz']}" for n, r in sorted(data.items()) if r.get("notiz")]
    if notes:
        lines += ["", "Notizen:", ""] + notes
    return "\n".join(lines) + "\n"


def cmd_summary(a):
    out = latest(a.folder)
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    text = summarize(key, data)
    (out / "ergebnis.md").write_text(text, encoding="utf-8")
    print(text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run"):
        r = sub.add_parser(name)
        r.add_argument("--writers", nargs="+", default=list(WRITERS), choices=list(WRITERS))
        if name == "run":
            r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
            r.add_argument("--into", help="resume in this folder")
            r.add_argument("--url", default=URL, help=f"the ComfyUI address (default {URL})")
            r.add_argument("--clean", action="store_true",
                           help="system text without the transparent-background rules (re-probe 1.12.)")
            r.add_argument("--system-file", help="the caption template text (.txt with [SYSTEM]/[USER]) or the "
                                                 "template .json")
    for name in ("rate", "summary"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        cmd_plan(a)
        return 0
    if a.cmd == "run":
        return 1 if cmd_run(a) else 0
    (cmd_rate if a.cmd == "rate" else cmd_summary)(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
