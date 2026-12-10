"""Manual check (not part of run_all.py): how much transparency Qwen Image 2.1 Edit really draws (issue pxc #10, 7.12.).

Cut-out prompts and normal edits; per result the alpha's share of see-through pixels and whether imaging.edit_result keeps
it. Checks imaging.CLEAR_SHARE. Needs ComfyUI with Qwen and the GPU; PhotoCraft is not used.

    python tests/live_edit_transparency.py --images <folder with the test pictures> [--turbo] [--dry]

Output: data/edit-transparency/<time>/ (the raw results, result.json).
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PIL import Image  # noqa: E402

from pccomfy import config as cfgmod, imaging, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

CUT, NIGHT, SNOW = "remove the background", "Make it night", "Make it winter: snow on the ground"
# (start of the file name, prompt, seed)
CASES = [("01_", CUT, 101), ("01_", CUT, 202), ("04_", CUT, 101), ("04_", CUT, 202), ("07_", CUT, 101), ("07_", CUT, 202),
         ("01_", NIGHT, 101), ("06_", SNOW, 101), ("07_", NIGHT, 101)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--turbo", action="store_true")
    ap.add_argument("--dry", action="store_true", help="only check the pictures and the cases, nothing is sent")
    a = ap.parse_args()
    cases = []
    for start, prompt, seed in CASES:
        hits = sorted(Path(a.images).glob(start + "*"))
        if not hits:
            sys.exit(f"No picture {start}* in {a.images}")
        cases.append((hits[0], prompt, seed))
    print(f"{len(cases)} runs", flush=True)
    if a.dry:
        return
    out = cfgmod.CONFIG_DIR / "edit-transparency" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    b = Bridge(object(), ComfyUI(cfgmod.load()["comfyui"]["url"]), out / "xch")
    rows = []
    for n, (pic, prompt, seed) in enumerate(cases, 1):
        t0 = time.time()
        req = Request(mode="edit", workflow=str(ROOT / "workflows" / "qwen-image-21-edit.json"), enhance=False, turbo=a.turbo)
        req.params = workflows.GenParams(prompt=prompt, seed=seed)
        req, p, tag = b.begin(req)
        raw = b.process_image(req, p, Image.open(pic).convert("RGB"), tag=tag, progress=lambda *x, **k: None).results[0][1][0]
        raw.load()
        raw.save(out / f"{n:02d}.png")
        hist = raw.getchannel("A").histogram() if "A" in raw.getbands() else [0] * 255 + [raw.width * raw.height]
        px = raw.width * raw.height
        row = {"n": n, "picture": pic.name, "prompt": prompt, "seed": seed, "mode": raw.mode,
               "clear_share": round(sum(hist[:128]) / px, 4), "not_solid": round(sum(hist[:250]) / px, 4),
               "lowest_alpha": next(i for i, v in enumerate(hist) if v), "kept": imaging.edit_result(raw).mode == "RGBA",
               "seconds": round(time.time() - t0)}
        rows.append(row)
        (out / "result.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        print(row, flush=True)
    print(f"DONE: {out}", flush=True)


if __name__ == "__main__":
    main()
