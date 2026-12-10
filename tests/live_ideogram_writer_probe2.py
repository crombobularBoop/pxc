"""Manual check (not part of run_all.py): C1b, can the lighter writer B or Ideogram's own text encoder C write good
JSON with other settings (user 1.12. abends: "alles davon gegeneinander testen", "6 neue prompts"; decision in
docs/plan/entscheidungen.md). Follows tests/live_ideogram_writer_probe.py (C1: A 2 / B 0 / both good 3 after the
clean-up) and reuses its writers, system text, bracket repair and Ideogram graph.

Every writer text uses the cleaned system text (no transparency rules, OPAQUE_RULE) and the bracket repair. Variants:

    basis     the long Comfy caption template (about 27 000 characters), temperature 0.7 (PxC's standard)
    kalt      the same, temperature 0.4
    beispiel  the long template plus one finished example (idea and JSON answer) at its end
    kurz      a short instruction of about 2 000 characters (SHORT_SYSTEM below), temperature 0.7

Runs: A basis as the reference, B and C with all four: 9 pictures per prompt, six new prompts (same kinds as C1:
landscape, portrait, product, poster with text, interior, animal): 54 texts, then 54 pictures (Ideogram 4 Default,
1024 px, seed 1234), writer by writer so every model loads once.

    python tests\\live_ideogram_writer_probe2.py plan
    python tests\\live_ideogram_writer_probe2.py run --dry      (no GPU: graphs vs /object_info, example JSON valid)
    python tests\\live_ideogram_writer_probe2.py run [--into <folder>]
    python tests\\live_ideogram_writer_probe2.py rate [folder]   (blind: per prompt the nine pictures in a 3 x 3 grid)
    python tests\\live_ideogram_writer_probe2.py summary [folder]

Rating: every picture gets "gut" or "schlecht" (click the buttons, or keys 1-9 cycle open / gut / schlecht), an
optional best picture, a note per prompt; double-click a picture for the full size.

Output: data\\ideogram-writer-probe2\\<time>\\ (texte\\, bilder\\, system-<variant>.txt, key.json, bewertung.json,
ergebnis.md). Nothing in the plugin changes.
"""
from __future__ import annotations

import argparse
import json
import random
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_ideogram_writer_probe as p1                           # noqa: E402
from live_layout_flux3_probe import check_graph, fetch_info       # noqa: E402

ROOT = p1.ROOT
BASE = ROOT / "data" / "ideogram-writer-probe2"

PROMPTS = {
    1: "desert canyon at golden hour with a lone hiker on the ridge",
    2: "close-up portrait of a young woman with freckles and curly red hair in a knitted sweater",
    3: "a white sneaker floating above a puddle, advertising photo",
    4: 'vintage travel poster for "LISBON" with a yellow tram and the line "SUMMER 1962"',
    5: "small bakery with bread on wooden shelves and a chalkboard menu",
    6: "a fox jumping through deep snow in a pine forest",
}
PROMPT_NAME = {1: "Landschaft", 2: "Porträt", 3: "Produkt", 4: "Plakat mit Text", 5: "Innenraum", 6: "Tier"}

VARIANTS = {
    "basis": "lange Anleitung, Temperatur 0.7",
    "kalt": "lange Anleitung, Temperatur 0.4",
    "beispiel": "lange Anleitung mit Beispiel-JSON",
    "kurz": "kurze Anleitung, Temperatur 0.7",
}
RUNS = [("A", "basis")] + [(w, v) for w in ("B", "C") for v in VARIANTS]

SHORT_SYSTEM = """You turn a short image idea into one JSON caption for an image model. Answer with ONE single-line minified JSON object and nothing else: no markdown fences, no comments.

Shape:
{"aspect_ratio":"W:H","high_level_description":"...","compositional_deconstruction":{"background":"...","elements":[{"type":"obj","bbox":[y1,x1,y2,x2],"desc":"..."},{"type":"text","bbox":[y1,x1,y2,x2],"text":"...","desc":"..."}]}}

Rules:
- aspect_ratio: copy the ratio given in the user message.
- high_level_description: one sentence of at most 50 words; start with the subject and name the medium (photograph, illustration, poster, painting).
- background: only the setting (landscape, room, walls, ground, sky), the light and the camera; nothing that could be moved on its own. It is always a real, opaque backdrop that fills the whole frame: never transparent, never plain white or empty unless the idea asks for it.
- elements: one "obj" element per separate subject (a person, an animal, a product, a vehicle). Parts of a subject go into its desc, never into elements of their own. Each desc has 30 to 60 words: identity first, then colours, materials, clothing, pose and expression.
- bbox: [y1,x1,y2,x2] from 0 to 1000, measured from the top-left corner, y1 < y2 and x1 < x2. Give one to main subjects; leave it out for crowds or scattered things. Keep each subject's real proportions for the frame's ratio.
- text: every readable word in the picture is a "text" element. "text" holds the exact characters (words the user put in quotes stay verbatim; use \\n for line breaks), desc says size, place, font and colour.
- Commit to one concrete value for everything (colours, counts, materials). Never write "such as", "various", "e.g." or "or similar".
- Write in English; only the "text" field keeps the language of the user's words.
- Photographs get natural light and true-to-life colours unless the idea asks for something else."""

EXAMPLE_IDEA = 'a lighthouse on a rocky coast with a sign "NORTH POINT"'
EXAMPLE_JSON = {
    "aspect_ratio": "1:1",
    "high_level_description": "A photograph of a white lighthouse with a red top on a rocky coast under a clear evening "
                              "sky, with a wooden sign reading 'NORTH POINT' in the foreground.",
    "compositional_deconstruction": {
        "background": "Rugged dark grey granite coastline under a clear evening sky that fades from pale blue at the "
                      "top to soft peach near the horizon. Calm dark blue sea with small white waves breaking on the "
                      "rocks on the right. Low golden sunlight from the left casts long shadows; photographed at eye "
                      "level with a 35mm lens, sharp focus throughout.",
        "elements": [
            {"type": "obj", "bbox": [120, 380, 820, 620],
             "desc": "Tall cylindrical lighthouse, white painted brick tower with a red iron lantern room and a black "
                     "railed gallery on top. Small arched wooden door at the base, two narrow windows on the tower, "
                     "warm light glowing inside the lantern."},
            {"type": "obj", "bbox": [700, 90, 930, 330],
             "desc": "Weathered wooden signpost, a rectangular plank sign on two posts, grey sun-bleached wood with "
                     "rusty nails, standing on the rocks in the lower left foreground."},
            {"type": "text", "bbox": [740, 110, 820, 310], "text": "NORTH POINT",
             "desc": "Hand-painted white capital letters in a simple sans-serif, centred on the wooden sign, slightly "
                     "faded."},
        ],
    },
}


def example_section() -> str:
    return ("## EXAMPLE\n\nTARGET IMAGE ASPECT RATIO: 1:1 (width:height).\nUser idea: " + EXAMPLE_IDEA + "\n\nAnswer:\n"
            + json.dumps(EXAMPLE_JSON, ensure_ascii=False, separators=(",", ":")))


def variant_texts(long_system: str, user_tmpl: str) -> dict[str, tuple[str, str]]:
    """{variant: (system, user template)}; long_system is already cleaned."""
    return {"basis": (long_system, user_tmpl), "kalt": (long_system, user_tmpl),
            "beispiel": (long_system + "\n\n" + example_section(), user_tmpl), "kurz": (SHORT_SYSTEM, user_tmpl)}


def sampling(v: str) -> dict:
    s = dict(p1.SAMPLING)
    if v == "kalt":
        s["sampling_mode.temperature"] = 0.4
    return s


def writer_graph(w: str, v: str, system: str, user: str) -> dict:
    label, clip, typ = p1.WRITERS[w]
    return {
        "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip, "type": typ, "device": "default"},
              "_meta": {"title": f"Writer {w}: {label}"}},
        "2": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": system},
              "_meta": {"title": f"System text ({v})"}},
        "3": {"class_type": "TextGenerate", "inputs": {"clip": ["1", 0], "system_prompt": ["2", 0], "prompt": user,
                                                       **sampling(v)}, "_meta": {"title": "Writer"}},
        "4": {"class_type": "PreviewAny", "inputs": {"source": ["3", 0]}, "_meta": {"title": "Written JSON"}},
    }


def jobs() -> list[tuple[str, str, str, int]]:
    """(file id, writer, variant, prompt number), writer by writer so every model loads once."""
    return [(f"{w}-{v}-p{n}", w, v, n) for w, v in RUNS for n in PROMPTS]


def load_texts(a) -> tuple[dict[str, tuple[str, str]], str]:
    a.clean, a.system_file = True, getattr(a, "system_file", None)
    a.into = None                                   # the long text always from the template (C1 keeps system.txt)
    system, user, src = p1.load_system(a)
    return variant_texts(system, user), src


# ---------- commands ----------

def cmd_plan(_a):
    print("Ideogram-Schreiber C1b: B und C mit vier Varianten, A als Vergleich, 6 neue Prompts\n")
    for w, v in RUNS:
        print(f"  {w} {v:9} {p1.WRITERS[w][0]:18} {VARIANTS[v]}")
    print()
    for n, p in PROMPTS.items():
        print(f"  {n}  {PROMPT_NAME[n]:16} {p}")
    k = len(jobs())
    print(f"\n{k} Texte, dann {k} Bilder; etwa {(k * 6 + k * 23) // 60 + 3} min (C1: ≈ 5 s je Text, 23 s je Bild, "
          "Ladezeiten dazu)")


def cmd_dry(a) -> int:
    texts, src = load_texts(a)
    print(f"Lange Anleitung aus {src}: {len(texts['basis'][0])} Zeichen; kurz {len(SHORT_SYSTEM)}; "
          f"mit Beispiel {len(texts['beispiel'][0])}", flush=True)
    failed = 0
    _t, ok, prob = p1.encoder_text(json.dumps(EXAMPLE_JSON))
    if not ok:
        failed += 1
        print(f"Beispiel-JSON NICHT ok: {prob}", flush=True)
    graphs = {f"text {fid}": writer_graph(w, v, texts[v][0], p1.user_turn(texts[v][1], PROMPTS[n]))
              for fid, w, v, n in jobs()}
    graphs["bild (Beispiel)"] = p1.image_graph(json.dumps(EXAMPLE_JSON, separators=(",", ":")))
    info = fetch_info(a.url, {n["class_type"] for g in graphs.values() for n in g.values()})
    if info is None:
        print(f"ComfyUI antwortet nicht ({a.url}): nur der Aufbau wird geprüft.", flush=True)
    for name, g in graphs.items():
        bad = check_graph(g, info) if info is not None else []
        failed += bool(bad)
        if bad:
            print(f"{name}: PROBLEM: " + "; ".join(bad), flush=True)
    print(f"\nDRY RUN: {len(graphs)} Graphen, {failed} mit Problemen.", flush=True)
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
    into = a.into
    texts, src = load_texts(a)
    comfy = ComfyUI(a.url)
    out = Path(into) if into else BASE / time.strftime("%Y%m%d-%H%M%S")
    for sub in ("texte", "bilder"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for v, (system, user) in texts.items():
        (out / f"system-{v}.txt").write_text(f"[SYSTEM]\n{system}\n\n[USER]\n{user}\n", encoding="utf-8")
    kf = out / "key.json"
    key = json.loads(kf.read_text(encoding="utf-8")) if kf.exists() else {"items": {}}
    items = key["items"]

    def write_key():
        groups = {}
        for fid, it in items.items():
            if it.get("bild"):
                groups.setdefault(str(it["prompt_nr"]), []).append(fid)
        rnd = random.Random(1202)
        order = []
        for n in sorted(groups, key=int):
            g = sorted(groups[n])
            rnd.shuffle(g)                      # blind: the place in the grid is random
            order.append({"prompt_nr": int(n), "fids": g})
        rnd.shuffle(order)
        key.update({"order": order, "prompts": PROMPTS, "runs": [f"{w}-{v}" for w, v in RUNS],
                    "writers": {w: p1.WRITERS[w][0] for w in ("A", "B", "C")}, "variants": VARIANTS,
                    "seed": p1.SEED, "size": p1.SIZE, "system_source": src,
                    "system_chars": {v: len(s) for v, (s, _u) in texts.items()}})
        kf.write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")

    js = jobs()
    failed, t_start = 0, time.time()
    print(f"Phase 1: {len(js)} Texte", flush=True)
    left, prev = Left(len(js)), None
    for i, (fid, w, v, n) in enumerate(js, 1):
        if fid in items:
            prev = w
            continue
        system, user = texts[v]
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(writer_graph(w, v, system, p1.user_turn(user, PROMPTS[n]))), timeout=1200)
            raw = "\n".join(str(x) for o in h.get("outputs", {}).values() for x in (o.get("text") or []))
        except Exception as e:                  # one failing run must not stop the round
            failed += 1
            print(f"{i}/{len(js)} {fid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        text, ok, prob = p1.encoder_text(raw)
        (out / "texte" / f"{fid}.txt").write_text(raw, encoding="utf-8")
        items[fid] = {"writer": w, "variant": v, "run": f"{w}-{v}", "prompt_nr": n, "prompt": PROMPTS[n],
                      "schreib_s": round(time.time() - t0, 1), "mit_laden": w != prev, "json_ok": ok,
                      "json_problem": prob, "woerter": len(raw.split()), "encoder_text": text}
        prev = w
        write_key()
        print(f"{i}/{len(js)} {fid}: {items[fid]['schreib_s']} s, JSON {'ok' if ok else 'NICHT ok: ' + prob}"
              + left(i), flush=True)
    todo = [fid for fid, *_r in js if fid in items and not items[fid].get("bild")]
    print(f"\nPhase 2: {len(todo)} Bilder", flush=True)
    left = Left(len(todo))
    for i, fid in enumerate(todo, 1):
        t0 = time.time()
        try:
            h = comfy.wait(comfy.queue(p1.image_graph(items[fid]["encoder_text"])), timeout=1200)
            im = comfy.output_images(h, p1.OUT)[0].convert("RGB")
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
          f"Next: python tests\\live_ideogram_writer_probe2.py rate", flush=True)
    return failed


def latest(folder) -> Path:
    if folder:
        return Path(folder)
    rounds = sorted(p for p in BASE.glob("*") if (p / "key.json").exists())
    if not rounds:
        sys.exit(f"no round in {BASE}")
    return rounds[-1]


MARKS = ("", "gut", "schlecht")


def cmd_rate(a):
    """Per prompt the nine pictures in a 3 x 3 grid (writer and variant hidden)."""
    import tkinter as tk
    from PIL import Image, ImageTk
    out = latest(a.folder)
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    order = key["order"]
    fout = out / "bewertung.json"
    data = json.loads(fout.read_text(encoding="utf-8")) if fout.exists() else {}
    bg, fg = "#282828", "#e6e6e6"
    root = tk.Tk()
    root.title("Ideogram-Schreiber C1b bewerten (blind)")
    root.configure(bg=bg)

    def rated(g):
        rec = data.get(str(g["prompt_nr"]), {})
        return all(rec.get("marks", {}).get(f) for f in g["fids"])

    st = {"i": next((k for k, g in enumerate(order) if not rated(g)), 0), "loading": False, "photos": [], "big": None}
    top = tk.Label(root, bg=bg, fg=fg, font=("Segoe UI", 12, "bold"), wraplength=1800, justify="left")
    top.pack(pady=(6, 2))
    grid = tk.Frame(root, bg=bg)
    grid.pack()
    pics, mvars, mbtns = [], [], []
    for k in range(9):
        c = tk.Frame(grid, bg=bg)
        c.grid(row=k // 3, column=k % 3, padx=4, pady=2)
        head = tk.Frame(c, bg=bg)
        head.pack()
        tk.Label(head, text=f"{k + 1}", bg=bg, fg=fg, font=("Segoe UI", 11, "bold")).pack(side="left", padx=6)
        mv = tk.StringVar()
        for val, text, col in (("gut", "gut", "#7bd389"), ("schlecht", "schlecht", "#f07b7b")):
            tk.Radiobutton(head, text=text, variable=mv, value=val, bg=bg, fg=col, selectcolor="#535353",
                           activebackground=bg, activeforeground="#ffffff", font=("Segoe UI", 10),
                           command=lambda: save()).pack(side="left", padx=4)
        lbl = tk.Label(c, bg=bg)
        lbl.pack()
        lbl.bind("<Double-Button-1>", lambda e, k=k: big(k))
        pics.append(lbl)
        mvars.append(mv)
    best, note = tk.StringVar(), tk.StringVar()
    bf = tk.Frame(root, bg=bg)
    bf.pack(pady=3)
    tk.Label(bf, text="Bestes Bild (optional):", bg=bg, fg=fg, font=("Segoe UI", 11)).pack(side="left", padx=6)
    for v in [str(k) for k in range(1, 10)] + ["–"]:
        tk.Radiobutton(bf, text=v, variable=best, value="" if v == "–" else v, bg=bg, fg="#7bd389",
                       selectcolor="#535353", activebackground=bg, activeforeground="#ffffff",
                       font=("Segoe UI", 11), command=lambda: save()).pack(side="left", padx=4)
    nf = tk.Frame(root, bg=bg)
    nf.pack(pady=3)
    tk.Label(nf, text="Notiz:", bg=bg, fg="#cfcfcf").pack(side="left")
    ent = tk.Entry(nf, textvariable=note, bg="#535353", fg="#ffffff", insertbackground="#ffffff", width=90)
    ent.pack(side="left", padx=6)
    nav = tk.Frame(root, bg=bg)
    nav.pack(pady=3)
    tk.Button(nav, text="← Zurück", command=lambda: go(-1)).pack(side="left")
    tk.Button(nav, text="Weiter →", command=lambda: go(1)).pack(side="left", padx=8)
    status = tk.Label(nav, bg=bg, fg="#9a9a9a")
    status.pack(side="left", padx=16)
    tk.Label(root, text="Tasten 1–9: offen → gut → schlecht · Doppelklick: volle Größe · ← →: Prompt wechseln",
             bg=bg, fg="#9a9a9a").pack()

    def count():
        done = sum(1 for g in order if rated(g))
        status.configure(text=f"fertig bewertet: {done}/{len(order)} Prompts  ·  gespeichert in {fout}")

    def big(k):
        g = order[st["i"]]
        if k >= len(g["fids"]):
            return
        if st["big"] is not None:
            st["big"].destroy()
        w = tk.Toplevel(root, bg="#000000")
        w.title(f"Bild {k + 1}")
        im = Image.open(out / "bilder" / f"{g['fids'][k]}.png").convert("RGB")
        im.thumbnail((root.winfo_screenwidth() - 40, root.winfo_screenheight() - 80))
        ph = ImageTk.PhotoImage(im)
        lb = tk.Label(w, image=ph, bg="#000000")
        lb.image = ph
        lb.pack()
        for ev in ("<Button-1>", "<Escape>"):
            w.bind(ev, lambda e: w.destroy())
        w.focus_set()
        st["big"] = w

    def show():
        g = order[st["i"]]
        n = str(g["prompt_nr"])
        top.configure(text=f"Prompt {st['i'] + 1}/{len(order)} ({PROMPT_NAME.get(int(n), '')}): {key['prompts'][n]}")
        side = min((root.winfo_screenwidth() - 60) // 3, (root.winfo_screenheight() - 230) // 3 - 30)
        st["photos"] = []
        for k, lbl in enumerate(pics):
            if k < len(g["fids"]):
                im = Image.open(out / "bilder" / f"{g['fids'][k]}.png").convert("RGB")
                im.thumbnail((side, side))
                ph = ImageTk.PhotoImage(im)
                st["photos"].append(ph)
                lbl.configure(image=ph)
            else:
                lbl.configure(image="")
        st["loading"] = True
        rec = data.get(n, {})
        best.set(rec.get("bestes", ""))
        note.set(rec.get("notiz", ""))
        for k, mv in enumerate(mvars):
            fid = g["fids"][k] if k < len(g["fids"]) else ""
            mv.set(rec.get("marks", {}).get(fid, ""))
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
            "marks": {fid: mvars[k].get() for k, fid in enumerate(g["fids"])}}
        fout.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        count()

    def go(step):
        st["i"] = max(0, min(len(order) - 1, st["i"] + step))
        show()

    def key_press(e):
        if root.focus_get() is ent:
            return
        if e.char and e.char in "123456789":
            k = int(e.char) - 1
            mv = mvars[k]
            mv.set(MARKS[(MARKS.index(mv.get()) + 1) % len(MARKS)])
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
    items = key["items"]
    stat = {r: {"gut": 0, "schlecht": 0, "bestes": 0, "json_ok": 0, "n": 0, "schreib": [], "woerter": []}
            for r in key["runs"]}
    for it in items.values():
        s = stat[it["run"]]
        s["n"] += 1
        s["json_ok"] += bool(it["json_ok"])
        s["woerter"].append(it["woerter"])
        if not it["mit_laden"]:
            s["schreib"].append(it["schreib_s"])
    for rec in data.values():
        if rec.get("bestes_fid"):
            stat[items[rec["bestes_fid"]]["run"]]["bestes"] += 1
        for fid, m in rec.get("marks", {}).items():
            if m in ("gut", "schlecht"):
                stat[items[fid]["run"]][m] += 1
    mean = lambda v: f"{sum(v) / len(v):.1f} s" if v else "?"     # noqa: E731
    lines = ["# Ideogram-Schreiber C1b Blindtest", "",
             f"{len(data)} von {len(key['order'])} Prompts bewertet. Seed {key['seed']}, {key['size']} px; "
             f"Anleitung lang {key['system_chars']['basis']}, kurz {key['system_chars']['kurz']} Zeichen.", "",
             "| Lauf | Variante | gut | schlecht | bestes Bild | JSON gültig | Schreibzeit | Wörter |",
             "|---|---|---|---|---|---|---|---|"]
    for r, s in stat.items():
        w, v = r.split("-", 1)
        lines.append(f"| {w} {key['writers'][w]} | {v} ({key['variants'][v]}) | {s['gut']} | {s['schlecht']} | "
                     f"{s['bestes']} | {s['json_ok']}/{s['n']} | {mean(s['schreib'])} | "
                     f"{round(sum(s['woerter']) / len(s['woerter'])) if s['woerter'] else '?'} |")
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
    sub.add_parser("plan")
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true", help="build and check every graph, queue nothing")
    r.add_argument("--into", help="resume in this folder")
    r.add_argument("--url", default=p1.URL, help=f"the ComfyUI address (default {p1.URL})")
    r.add_argument("--system-file", help="the caption template text (.txt with [SYSTEM]/[USER]) or the template .json")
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
