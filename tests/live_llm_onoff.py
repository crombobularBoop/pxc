"""Manual check (not part of run_all.py): G11, Edit image with and without a prompt writer, blind in pairs
(docs/plan/gpu-plaene.md, chosen 30.11., small).

Today no Edit graph of Flux 3 or Qwen has a writer. Here a writer goes in front of the Edit graph IN THIS SCRIPT ONLY
(both functions are "perfect": the plugin changes only after the result and the user's word):

- Flux 3: the BFL prompt upsampler file of Flux 3 Text to image, with the official FLUX.2 image-editing upsampling
  system message (SYSTEM_MESSAGE_UPSAMPLING_I2I, black-forest-labs/flux2 src/flux2/system_messages.py);
- Qwen: the plugin's own 9B w4a8 writer with the official Qwen-Image edit rewrite prompt (EDIT_SYSTEM_PROMPT in
  polish_edit_prompt, QwenLM/Qwen-Image src/examples/tools/prompt_utils.py), assembled as there: the prompt plus
  "User Input: ...", a plain system message, the answer JSON with the key "Rewritten".

The two texts are not copied into the repo: ``run`` downloads both source files once (data\\llm-onoff\\quellen\\) and
reads the two strings without running the files. The writer sees the input photo. Its text is saved per picture.

6 cases (photos 03, 05, 11 of the 2 MP set, two edits each) x 2 models x with / without = 24 pictures, seed 1234,
about 1 MP, all else the Edit graph's own values. Rating: the window of tests/live_fibo_llm.py (pairs, blind).

    python tests\\live_llm_onoff.py run --photos "C:\\programs\\testpics magnific\\2MP" [--models flux3 qwen] [--dry]
    python tests\\live_llm_onoff.py rate | summary [folder]

Output: data\\llm-onoff\\<time>\\ (bilder\\, key.json, bewertung.json, ergebnis.md).
"""
import argparse
import ast
import json
import random
import re
import socket
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_fibo_llm as lfl  # noqa: E402  (sets sys.path for pccomfy)
from PIL import Image  # noqa: E402

from pccomfy import config as cfgmod, models, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = cfgmod.CONFIG_DIR / "llm-onoff"
SEED = 1234
MP = 1.0
SOURCES = {     # name -> (url, variable)
    "qwen": ("https://raw.githubusercontent.com/QwenLM/Qwen-Image/main/src/examples/tools/prompt_utils.py",
             "EDIT_SYSTEM_PROMPT"),
    "flux3": ("https://raw.githubusercontent.com/black-forest-labs/flux2/main/src/flux2/system_messages.py",
              "SYSTEM_MESSAGE_UPSAMPLING_I2I"),
}
QWEN_SYSTEM = "you are a helpful assistant, you should provide useful answers to users."     # as in prompt_utils.edit_api
CASES = [   # (number, photo prefix, edit)
    (1, "03_", "Give the father a red knitted beanie and make the child laugh."),
    (2, "03_", "Turn the scene into a snowy winter day, keep both people and their poses."),
    (3, "05_", "Add a small brown dog sitting next to the kid, looking at the goats."),
    (4, "05_", "Make it golden hour with warm backlight from the left."),
    (5, "11_", "Remove the crane and fill the sky behind it."),
    (6, "11_", 'Put a large banner on the building that reads "OPENING 2027" in bold white letters.'),
]
WRITER_T2I = {"flux3": "172", "qwen": "15"}         # the writer node of each model's Text to image graph (its settings)


def label(it: dict) -> str:
    return "mit Schreiber" if it["llm"] else "ohne Schreiber"


lfl.BASE, lfl.label = BASE, label
lfl.TITLE = "Edit image: mit und ohne Schreiber blind vergleichen (G11)"
lfl.HEADING = "Edit image mit/ohne Schreiber (G11):"


def system_texts() -> dict:
    """The two official texts, read from the downloaded source files without running them."""
    d = BASE / "quellen"
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for key, (url, var) in SOURCES.items():
        f = d / (url.rsplit("/", 1)[-1] + ".txt")
        if not f.exists():
            req = urllib.request.Request(url, headers={"User-Agent": "pxc-test"})
            f.write_bytes(urllib.request.urlopen(req, timeout=30).read())
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == var for t in n.targets):
                out[key] = ast.literal_eval(n.value)
        assert out.get(key), f"{var} not found in {url}"
    return out


def size_of(im: Image.Image) -> tuple[int, int]:
    s = (MP * 1e6 / (im.width * im.height)) ** 0.5
    return max(16, round(im.width * s / 16) * 16), max(16, round(im.height * s / 16) * 16)


def writer_graph(key: str, image_name: str, instruction: str, texts: dict) -> tuple[dict, str]:
    """A small graph: the photo, the model's writer file and TextGenerate with the official edit text; PreviewAny shows
    the answer. The sampling values are those of the writer in the model's Text to image graph."""
    t2i = json.loads((ROOT / "workflows" / models.BY_KEY[key].modes["txt2img"].workflow).read_text(encoding="utf-8"))
    tg = dict(t2i[WRITER_T2I[key]]["inputs"])
    loader = dict(t2i[tg["clip"][0]]["inputs"])
    if key == "qwen":
        system, user = QWEN_SYSTEM, f"{texts['qwen']}\n\nUser Input: {instruction}\n\nRewritten Prompt:"
    else:
        system, user = texts["flux3"], instruction
    tg.update(clip=["w1", 0], system_prompt=system, prompt=user, image=["w0", 0])
    g = {"w0": {"class_type": "LoadImage", "inputs": {"image": image_name}},
         "w1": {"class_type": "CLIPLoader", "inputs": loader},
         "w2": {"class_type": "TextGenerate", "inputs": tg},
         "w3": {"class_type": "PreviewAny", "inputs": {"source": ["w2", 0]}}}
    return g, "w3"


def answer_text(key: str, raw: str) -> str:
    """Qwen answers JSON with "Rewritten" (as in prompt_utils); the upsampler plain text."""
    raw = raw.strip()
    if key == "qwen":
        s = raw.replace("```json", "").replace("```", "").strip()
        m = re.search(r"\{.*\}", s, re.S)
        try:
            return str(json.loads(m.group(0) if m else s)["Rewritten"]).strip()
        except (ValueError, KeyError, TypeError):
            return s
    return raw


def edit_graph(b, key: str, image_name: str, text: str, w: int, h: int):
    wf = ROOT / "workflows" / models.BY_KEY[key].modes["edit"].workflow
    req = Request(mode="edit", workflow=str(wf), enhance=False)
    p = workflows.GenParams(prompt=text, seed=SEED, width=w, height=h)
    graph, out = Bridge._graph(b, req, p, image_name, None, str(wf), force_plain=True)
    texts = [v for n in graph.values() if isinstance(n, dict) for k, v in n.get("inputs", {}).items()
             if k in ("text", "prompt") and isinstance(v, str)]
    assert any(text in t for t in texts), f"{key}: the edit text reaches the encoder (Qwen puts its <image1> tag first)"
    return graph, out, wf


def photos(folder: str) -> dict:
    d = Path(folder)
    out = {}
    for _n, prefix, _e in CASES:
        hit = sorted(d.glob(prefix + "*"))
        if not hit:
            sys.exit(f"No photo {prefix}* in {d}")
        out[prefix] = hit[0]
    return out


def preview_text(hist: dict, node: str) -> str:
    t = (hist.get("outputs") or {}).get(node, {}).get("text")
    return str(t[0] if isinstance(t, list) else t or "")


def cmd_run(a):
    pics = photos(a.photos)
    if a.dry:
        b = Bridge.__new__(Bridge)
        fake = {"qwen": "SYSTEM", "flux3": "SYSTEM"}
        for m in a.models:
            for n, prefix, edit in CASES:
                w, h = size_of(Image.open(pics[prefix]))
                writer_graph(m, "x.png", edit, fake)
                edit_graph(b, m, "x.png", edit, w, h)
        print(f"dry: {len(a.models)} models x {len(CASES)} cases: writer and edit graphs ok "
              f"(seed {SEED}, about {MP:g} MP)")
        return
    texts = system_texts()
    print("sources: " + ", ".join(f"{k} {len(v.split())} words" for k, v in texts.items()), flush=True)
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
    total = len(a.models) * len(CASES) * 2
    for m in a.models:
        for num, prefix, edit in CASES:
            src = Image.open(pics[prefix]).convert("RGB")
            w, h = size_of(src)
            name = b.comfy.upload_image(src.resize((w, h), Image.LANCZOS), f"g11-{prefix}.png")
            pair = []
            for llm in (False, True):
                n += 1
                t0 = time.time()
                text, wrote = edit, ""
                if llm:
                    g, node = writer_graph(m, name, edit, texts)
                    hist = b._wait(b.comfy.queue(g), g, "", 0, 1, "", lambda *x, **k: None)
                    wrote = preview_text(hist, node)
                    text = answer_text(m, wrote) or edit
                graph, out_node, wf = edit_graph(b, m, name, text, w, h)
                hist = b._wait(b.comfy.queue(graph), graph, str(wf), 0, 1, "", lambda *x, **k: None)
                im = b.comfy.output_images(hist, out_node)[0].convert("RGB")
                fid = f"{len(key) + 1:04d}"
                im.save(out / "bilder" / f"{fid}.png")
                if llm:
                    (out / "bilder" / f"{fid}.txt").write_text(f"{text}\n\n--- raw ---\n{wrote}", encoding="utf-8")
                secs = round(time.time() - t0, 1)
                key[fid] = {"model": m, "prompt_nr": num, "seed": SEED, "llm": llm, "sekunden": secs,
                            "foto": pics[prefix].name}
                pair.append(fid)
                print(f"{n}/{total} {m} case {num} writer {'on' if llm else 'off'}: {secs:.0f} s", flush=True)
            pairs.append(pair)
    rnd = random.Random(7)
    rnd.shuffle(pairs)
    for pair in pairs:
        rnd.shuffle(pair)
    json.dump({"pairs": pairs, "items": key, "prompts": {str(c[0]): c[2] for c in CASES}, "size": f"{MP:g} MP"},
              open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min: {len(key)} pictures in {out}\n"
          f"Next: python tests\\live_llm_onoff.py rate", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--photos", required=True, help="the folder with the 2 MP photos 03_, 05_, 11_")
    r.add_argument("--models", nargs="+", default=["flux3", "qwen"], choices=["flux3", "qwen"])
    r.add_argument("--dry", action="store_true", help="build and check the graphs only, no ComfyUI")
    for name in ("rate", "summary"):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="the round's folder (default: the newest)")
    a = ap.parse_args()
    {"run": cmd_run, "rate": lfl.cmd_rate, "summary": lfl.cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
