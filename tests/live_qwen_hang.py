r"""Manual check (not part of run_all.py): QH1, does ComfyUI stop hanging with Qwen when its KV cache is off (user 7.12.:
"qwen 2.1 bringt comfyui am häufigsten zum absturz", 8 GB on PC B)? Fill with an empty field, 3 pictures at about 1 MP and 3 at
about 2 MP per cache setting of the node QwenImage21Cache: off, cpu, auto (today's, last because it may hang ComfyUI).
Ends at the first hang. The picture's time, the lowest free RAM and the highest VRAM go to data\qwen-hang\<time>\log.jsonl.

    python tests\live_qwen_hang.py --images data\lp6\fotos-lp14 [--dry] [--caches off,cpu,auto] [--rounds 3]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_qwen_small as qs  # noqa: E402  (load, select, Keep)
from PIL import Image  # noqa: E402
from pccomfy import config as cfgmod  # noqa: E402

mm, T = qs.mm, qs.T
BASE = qs.BASE.parent / "qwen-hang"
SIDES = {"1mp": 540, "2mp": 780}        # the selection's side; with Context 40 % a crop of about 1 and 2 MP


class Memory(threading.Thread):
    """Every second: free RAM (MB) and used VRAM (MB)."""
    def __init__(self):
        super().__init__(daemon=True)
        self.end, self.ram, self.vram = False, [], []

    def run(self):
        import ctypes

        class S(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in "abcdefg"]
        while not self.end:
            s = S()
            s.n = ctypes.sizeof(s)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            self.ram.append(s.b // 2**20)
            try:
                r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=10, creationflags=0x08000000)
                self.vram.append(int(r.stdout.split()[0]))
            except Exception:      # noqa: BLE001
                pass
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--images", required=True)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--caches", default="off,cpu,auto")
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    url = cfgmod.load()["comfyui"]["url"]
    if a.dry:
        comfy, url = T.FakeComfy(), "http://127.0.0.1:1"
    else:
        from live_expand_remote import Timed
        comfy = Timed(url)
    now = {"cache": "", "size": None}
    real = comfy.queue

    def queue(graph, *x, **k):
        n = [v for v in graph.values() if isinstance(v, dict) and v.get("class_type") == "QwenImage21Cache"]
        assert len(n) == 1, "no QwenImage21Cache in the graph"
        n[0]["inputs"]["device"] = now["cache"]
        return real(graph, *x, **k)
    comfy.queue = queue
    app = mm.base.make_app(url)
    out = BASE / (("dry-" if a.dry else "") + time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True)
    pic = qs.Image.open(next(Path(a.images).glob("herd-cows*"))).convert("RGB").crop((600, 800, 3000, 2600))
    try:
        for cache in a.caches.split(","):
            for size, side in SIDES.items():
                for k in range(a.rounds):
                    now["cache"] = cache
                    sel, _b = qs.select(pic, (1200, 1000), side)
                    req = mm.window_request(app, "qwen", "inpaint")
                    req.fill_empty, req.choose = "flat", False
                    req.params = replace(req.params, prompt="", seed=100 + k, batch=1)
                    T.W, T.H = pic.size
                    tmp = tempfile.mkdtemp(prefix="qh-")
                    pc = T.FakePC(tmp)
                    pc.docs.append(T.Doc("scene.png", [{"id": 1, "img": pic.convert("RGBA"), "visible": True}], sel))
                    br, mem, t0, err = qs.Keep(pc, comfy, tmp), Memory(), time.time(), ""
                    mem.start()
                    try:
                        br.run(req)
                        br.kept.results[0][1][0].convert("RGB").save(out / f"{size}_s{100 + k}_{cache}.png")
                    except Exception as e:      # noqa: BLE001
                        err = f"{type(e).__name__}: {e}"
                    mem.end = True
                    shutil.rmtree(tmp, ignore_errors=True)
                    rec = {"time": time.strftime("%H:%M:%S"), "cache": cache, "size": size, "k": k + 1,
                           "gen": list(br.kept.job.size) if hasattr(br, "kept") else None, "secs": round(time.time() - t0),
                           "ram_free_min": min(mem.ram or [0]), "vram_max": max(mem.vram or [0]), "error": err[:300]}
                    with open(out / "log.jsonl", "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    print(rec, flush=True)
                    if err:
                        sys.exit(f"STOPPED at {cache} {size} {k + 1}: {err}")
        print(f"DONE, nothing hung: {out}")
    finally:
        app.root.destroy()


if __name__ == "__main__":
    main()
