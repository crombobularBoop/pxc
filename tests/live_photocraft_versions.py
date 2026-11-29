# tags: photocraft, mask
"""Live check without GPU (user 28.11.: "läuft der neue code mit photocraft 0.23 UND 0.24?"): the selection code of PxC
against a real headless PhotoCraft (`photocraft-cli serve` on a free port, never the user's open PhotoCraft) of each
version given, with a fake ComfyUI (a green picture comes back, nothing goes to port 8188).

Checks per version: whether a plain Image > Duplicate keeps the selection (what changed in 0.24), the mask of
Bridge._export (with and without a hidden layer), no channel and no extra document left behind, the user's selection
kept, Fill ×1 and ×3, Remove ×1, Expand ×3, ↻ of variant 2 from the plan after the selection is gone (also with the
hard layer mask), and the version PxC reads.

    python tests/live_photocraft_versions.py C:\\programs\\photocraft\\photocraft-cli.exe C:\\programs\\photocraft-0.24.0-rc.2\\photocraft-cli.exe
"""
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from pccomfy import workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.photocraft import PhotoCraft  # noqa: E402
import test_reference_mode as T  # noqa: E402  (its FakeComfy: no network)

W, H = 400, 240
SEL = (150, 60, 270, 160)          # x0, y0, x1, y1
QWEN = str(ROOT / "workflows" / "qwen-image-21-edit.json")
FLUX2 = str(ROOT / "workflows" / "flux2-klein-edit.json")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def picture(path: Path, white_strip: bool = False):
    a = np.zeros((H, W, 3), np.uint8)
    a[..., 0] = np.linspace(40, 200, W, dtype=np.uint8)[None, :]
    a[..., 1] = np.linspace(60, 180, H, dtype=np.uint8)[:, None]
    a[..., 2] = 120
    if white_strip:
        a[:, W - 60:] = 255
    Image.fromarray(a).save(path)


def box(mask):
    ys, xs = np.nonzero(np.asarray(mask) > 127)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


class Server:
    def __init__(self, exe: str):
        self.exe = exe
        self.dir = Path(tempfile.mkdtemp(prefix="pxc-pcv-"))
        self.xch = self.dir / "exchange"
        self.xch.mkdir()
        self.token = self.dir / "token.txt"
        self.port = free_port()
        self.proc = subprocess.Popen([exe, "serve", "--port", str(self.port), "--control-token-file", str(self.token),
                                      "--automation-read-root", str(self.xch), "--automation-write-root", str(self.xch)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t = time.time()
        while time.time() - t < 30:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                if self.token.exists():
                    return
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError(f"{exe} serve did not start")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def fresh(srv: Server, name: str, white_strip=False, sel=True):
    """A new PhotoCraft client and bridge with one document open (and a selection)."""
    pc = PhotoCraft("127.0.0.1", srv.port, token_file=str(srv.token), headless=True).connect()
    for _ in range(len(pc.session().get("documents") or [])):      # start from no document
        pc.close_active()
    picture(srv.xch / name, white_strip)
    pc.open(name)
    if sel:
        x0, y0, x1, y1 = SEL
        pc.execute("select.rect", {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0})
    b = Bridge(pc, T.FakeComfy(), srv.xch)
    return pc, b


def ndocs(pc):
    return len(pc.session().get("documents") or [])


def channels(pc):
    ch = pc.document().get("channels") or {}
    return [c.get("name") for c in (ch.get("alpha") or [])] if isinstance(ch, dict) else []


def check(results, what, cond, detail=""):
    results.append((what, bool(cond), detail))


def run_version(exe: str) -> list:
    out = []
    srv = Server(exe)
    try:
        # 1. what PhotoCraft itself does: a plain duplicate, does the copy keep the selection?
        pc, b = fresh(srv, "a.png")
        pc.execute("image.duplicate", {"name": "probe", "mergedOnly": True})
        out.append(("info: a plain duplicate keeps the selection", None, str(bool(pc.document().get("hasSelection")))))
        pc.close_active()
        # 2. the export: the mask is the selection, nothing left behind, the selection kept
        pc, b = fresh(srv, "b.png")
        orig = pc.session().get("active")
        src, mask = b._export(orig, "t1", need_mask=True)
        check(out, "export: mask = selection", box(mask) == SEL, str(box(mask)))
        check(out, "export: one document left", ndocs(pc) == 1, str(ndocs(pc)))
        check(out, "export: no channel left", not channels(pc), str(channels(pc)))
        check(out, "export: selection kept", bool(pc.document().get("hasSelection")))
        # 3. the export with a hidden layer (the full copy, flattened)
        pc.execute("layer.new.layer", {"name": "top"})
        top = pc.document()["layers"][0]["id"]
        pc.execute("edit.fill", {"contents": "white"})          # white inside the selection, on the new layer
        pc.execute("layer.hideLayers", {"layer": top})
        src, mask = b._export(orig, "t2", need_mask=True)
        check(out, "export, hidden layer: mask = selection", box(mask) == SEL, str(box(mask)))
        px = src.convert("RGB").getpixel((200, 100))
        check(out, "export, hidden layer: not in the picture", px != (255, 255, 255), str(px))
        check(out, "export, hidden layer: nothing left behind", ndocs(pc) == 1 and not channels(pc))
        # 4. Fill ×1 and ×3
        for n in (1, 3):
            pc, b = fresh(srv, f"fill{n}.png")
            layers0 = len(pc.document()["layers"])
            req = Request(mode="inpaint", workflow=QWEN, preset="X", run_no=1, variants=n, one_by_one=n > 1, enhance=False)
            req.params = workflows.GenParams(prompt="a red ball", seed=100)
            res = b.run(req)
            check(out, f"Fill ×{n}: {n} result(s)", len(res["layers"]) == n, str(res.get("layers")))
            check(out, f"Fill ×{n}: {n} graph(s)", len(b.comfy.graphs) == n, str(len(b.comfy.graphs)))
            check(out, f"Fill ×{n}: layers added", len(pc.document()["layers"]) > layers0)
            check(out, f"Fill ×{n}: nothing left behind", ndocs(pc) == 1 and not channels(pc), f"{ndocs(pc)} {channels(pc)}")
            if n == 3:
                # 5. ↻ of variant 2 after the selection is gone, hard and soft layer mask
                plan = b.last_plan
                pc.execute("select.deselect")
                for lm in ("soft", "selection"):
                    plan["req"].layer_mask = lm
                    before = len(pc.document()["layers"])
                    rq, p, o = b.process_plan(plan, 1, f"r-{lm}", lambda *a, **k: None)
                    b._placing_plan = True
                    try:
                        got = b._place(rq, p, o, pc.session()["active"], plan["doc"], f"r-{lm}", lambda *a, **k: None)
                    finally:
                        b._placing_plan = False
                    check(out, f"↻ variant 2 ({lm} edge): placed without a selection",
                          got.get("layers") and len(pc.document()["layers"]) > before, str(got.get("layers")))
                    check(out, f"↻ variant 2 ({lm} edge): seed", p.seed == (100 + 7919) % 2**31, str(p.seed))
        # 6. Remove ×1 (Flux 2: red outline, no mask node)
        pc, b = fresh(srv, "remove.png")
        req = Request(mode="remove", workflow=FLUX2, preset="X", run_no=1, enhance=False, layer_mask="soft")
        req.params = workflows.GenParams(prompt="", seed=5)
        res = b.run(req)
        check(out, "Remove ×1: result", bool(res["layers"]))
        check(out, "Remove ×1: nothing left behind", ndocs(pc) == 1 and not channels(pc))
        # 7. Expand ×3 (a white strip at the right)
        pc, b = fresh(srv, "expand.png", white_strip=True, sel=False)
        req = Request(mode="outpaint", workflow=QWEN, preset="X", run_no=1, variants=3, one_by_one=True, overlap=8,
                      enhance=False)
        req.params = workflows.GenParams(prompt="", seed=9)
        res = b.run(req)
        check(out, "Expand ×3: 3 results", len(res["layers"]) == 3, str(res.get("layers")))
        check(out, "Expand ×3: nothing left behind", ndocs(pc) == 1 and not channels(pc))
    except Exception:
        out.append(("CRASH", False, traceback.format_exc()))
    finally:
        srv.stop()
    return out


def main():
    exes = sys.argv[1:] or [r"C:\programs\photocraft\photocraft-cli.exe"]
    bad = 0
    for exe in exes:
        ver = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.strip()
        print(f"\n== {ver} ({exe})")
        for what, ok, detail in run_version(exe):
            mark = "info" if ok is None else ("ok  " if ok else "FAIL")
            bad += ok is False
            print(f"  {mark} {what}" + (f"  [{detail}]" if detail and ok is not True else ""))
    print(f"\n{'ALL OK' if not bad else f'{bad} FAILED'}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
