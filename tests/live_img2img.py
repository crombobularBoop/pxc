"""Manual check (not part of run_all.py): GPU round I4 of Denoise in Text to image (image to image; user 26.11., GitHub issue
pxc #2, docs/plan/image-to-image.md, test plan docs/tests/img2img-testplan.md). Every model's Text to image with its start
settings, the photo open in PhotoCraft as the start, Denoise 0.3 / 0.5 / 0.7, one prompt per photo, seed 1234: 7 models x
3 values x 3 photos = 63 pictures. The round machinery (window request, bridge with the PhotoCraft simulator, the real
ComfyUI, blind rating, summary) is the one of live_minimax_edit.py.

    python tests\\live_img2img.py plan --photos <folder "testpics magnific\\2MP">
    python tests\\live_img2img.py run --photos <folder> [--passes flux3-05 ...] [--into <folder>] [--dry] [--free] [--url http://<ip>:8188]
    python tests\\live_img2img.py rate [folder]      (blind: input left, result right; good / bad, faults 1 to 6)
    python tests\\live_img2img.py summary [folder]   (good and fault-free good per pass, per model and per Denoise; ergebnis.md)

Output: data\\img2img\\<time>\\ (eingabe\\, bilder\\, key.json, bewertung.json, ergebnis.md).
"""
import os
import sys
from dataclasses import replace

import live_minimax_edit as lme         # sets PCCOMFY_HOME (live_style_round) before the plugin is imported

from pccomfy import models

PHOTOS = {   # key -> file in the folder "testpics magnific\2MP" (both PCs; the path comes as --photos, export scan)
    "cat": "01_emotional-pet-having.png",
    "family": "06_happy-family-park.png",
    "forest": "10_trees-growing-forest.png",
}
EDITS = [   # (number, photo, prompt): the prompt describes the wanted picture, as image to image is used
    (1, "cat", "A watercolor painting of a cat, soft brush strokes, paper texture, gentle pastel colours."),
    (2, "family", "A happy family in a park at golden hour sunset, warm orange backlight, long shadows."),
    (3, "forest", "A forest in deep winter, the trees and the ground covered in fresh snow, cold morning light."),
]
ONLY = os.environ.get("IMG2IMG_ONLY", "")      # e.g. "forest": only these photos (comma list; G32 probe 4.12., "nur ein paar bilder")
if ONLY:
    PHOTOS = {k: v for k, v in PHOTOS.items() if k in ONLY.split(",")}
    EDITS = [e for e in EDITS if e[1] in PHOTOS]
MODELS = ["flux3", "flux2", "qwen", "fibo", "krea2", "moss", "minimax", "zimage", "ideogram", "ming", "sdxl", "anima"]   # every Text to image (G32 rest 4.12.)
SDXL_CKPT = os.environ.get("IMG2IMG_SDXL", "")     # the SDXL checkpoint by name (no names in here, docs/plan/sdxl-varianten.md)
VALUES = [0.3, 0.5, 0.7, 0.9]       # 0.9: G32 (4.12.), it was a full run on samplers with 8 steps or fewer
PASSES = {f"{m}-{round(v * 10):02d}": (m, {"start_denoise": v}) for m in MODELS for v in VALUES}
PASSES.update({f"ideogram-{round(v * 10):02d}-nw": ("ideogram", {"start_denoise": v, "enhance": False}) for v in VALUES})   # without its writer (G32 rest 4.12.)
PASS_NAME = {p: f"{models.BY_KEY[m].label}, Denoise {o['start_denoise']:.1f}" + (", ohne Schreiber" if o.get("enhance") is False else "")
             for p, (m, o) in PASSES.items()}
_SECS = {"flux3": 15, "flux2": 12, "qwen": 20, "fibo": 20, "krea2": 15, "moss": 35, "minimax": 40, "zimage": 15, "ideogram": 40, "ming": 40, "sdxl": 15, "anima": 20}   # rough guess per picture
SECS = {p: _SECS[m] for p, (m, _o) in PASSES.items()}
FAULTS = (
    ("1", "task", "Prompt nicht umgesetzt (zu wenig verändert)"),
    ("2", "changed", "Foto verloren (Aufbau, Personen, Motiv weg)"),
    ("3", "color", "Farben kaputt, verrauscht oder ausgewaschen"),
    ("4", "artifact", "Bildfehler (Hände, Gesichter, Verzerrung, Muster)"),
    ("5", "soft", "unscharf oder matschig"),
    ("6", "seam", "sieht aus wie zwei Bilder übereinander"),
)


def window_request(app, p: str, text: str):
    """The Request the window sends in Text to image with the model's start settings (saved pages ignored), a picture
    open in PhotoCraft and the pass' Denoise, seed 1234."""
    mk, over = PASSES[p]
    app.v_model.set(mk)
    app.v_mode.set("txt2img")
    app._factory = True
    try:
        app._on_model()
        app._on_mode()
        if mk == "sdxl":
            if not SDXL_CKPT:
                sys.exit("SDXL needs IMG2IMG_SDXL=<checkpoint file name>")
            app._sdxl_pick(SDXL_CKPT)
    finally:
        app._factory = False
    app.v_start_denoise.set(over["start_denoise"])
    app._on_start_denoise()
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", text)
    req = app._request()
    req.params = replace(req.params, seed=lme.SEED, **({"checkpoint": SDXL_CKPT} if mk == "sdxl" else {}))
    if over.get("enhance") is False:
        req.enhance = False
    return req


def check(p: str, req) -> list:
    """What a dry run checks besides the text: Text to image with the pass' Denoise, and the graph starts from the photo."""
    _mk, over = PASSES[p]
    bad = []
    if req.mode != "txt2img":
        bad.append(f"mode {req.mode}")
    if abs(req.start_denoise - over["start_denoise"]) > 1e-9:
        bad.append(f"Denoise {req.start_denoise}, wanted {over['start_denoise']}")
    graphs = getattr(_COMFY, "graphs", None)
    g = graphs[-1] if graphs else None
    if g is None:
        bad.append("no graph sent")
    elif not any(isinstance(n, dict) and n.get("class_type") == "VAEEncode"
                                 and "_pci2i_" in str(k) for k, n in g.items()):
        bad.append("the graph does not start from the photo")
    return bad


_COMFY = None


def setup():
    lme.BASE = lme.lsr.DATA / "img2img"
    lme.PHOTOS_DIR = ""
    lme.PHOTOS = PHOTOS
    lme.EDITS = EDITS
    lme.PASSES = PASSES
    lme.PASS_NAME = PASS_NAME
    lme.SECS = SECS
    lme.FAULTS = FAULTS
    lme.window_request = window_request
    lme.check = check
    orig_ps = lme.photo_sources

    def photo_sources(folder):
        if not folder:
            sys.exit(r'--photos <folder "testpics magnific\2MP"> is needed')
        return orig_ps(folder)
    lme.photo_sources = photo_sources
    fake = lme.tr.FakeComfy

    class Remember(fake):           # the dry run's check reads the last graph sent
        def __init__(self, *a, **k):
            global _COMFY
            super().__init__(*a, **k)
            _COMFY = self
    lme.tr.FakeComfy = Remember


_summarize = lme.summarize


def summarize(key: dict, data: dict) -> str:
    """live_minimax_edit's summary and one table per model and per Denoise value."""
    def table(title, by):
        rows = {}
        for fid, it in key["items"].items():
            rec = data.get(fid, {})
            if not rec.get("wahl"):
                continue
            r = rows.setdefault(by(it), [0, 0, 0])
            r[0] += 1
            r[1] += rec["wahl"] == lme.GOOD
            r[2] += rec["wahl"] == lme.GOOD and not rec.get("fehler")
        lines = [f"## {title}", "", "| | bewertet | gut | fehlerfrei gut |", "|---|---|---|---|"]
        return lines + [f"| {k} | {r[0]} | {r[1]} | {r[2]} |" for k, r in sorted(rows.items())] + [""]
    text = _summarize(key, data).replace("# MiniMax Edit Blindtest", "# Image to image (Denoise in Text to image) Blindtest")
    extra = table("Je Modell", lambda it: it["model"]) + table("Je Denoise", lambda it: PASS_NAME[it["pass"]].rsplit(" ", 1)[-1])
    nl = chr(10)
    return text.replace(nl + "## Je Durchgang", nl + nl.join(extra) + nl + "## Je Durchgang", 1)


def main():
    setup()
    lme.summarize = summarize
    if len(sys.argv) > 1 and sys.argv[1] in ("plan", "run") and "--passes" not in sys.argv:
        sys.argv += ["--passes", *PASSES]
    lme.main()


if __name__ == "__main__":
    main()
