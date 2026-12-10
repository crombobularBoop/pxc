r"""Manual check (not part of run_all.py): Flux 3 Fill Selection with Qwen's layer mask against today's (user 8.12.: "testen wir
mit flux neue bilder mit qwen maske einstellungen gegen bisherige einstellungen. ich habe bilder in photocraft geöffnet, du
fügst überall mit flux 3 eine stehende person ein").

Works in the user's PhotoCraft: every open document with a selection gets one Flux 3 Fill run ("a standing person", the
window's factory settings) and two layers from the same picture (ComfyUI draws it once, the memo of live_g45):
  [heute]       today: the box plus 15 % margin, Edge feather 10 %, Mask density 0 %
  [Qwen-Maske]  Qwen's Fill mask: opaque over the selection, a fade to the crop's sides, Edge feather 4 %, density 100 %,
                the mask follows the object
The user compares them in PhotoCraft by hiding the upper layer. Remind the user first (GPU, keep PhotoCraft still).

    python tests\live_flux3_mask.py list
    python tests\live_flux3_mask.py run [--docs 0,2,5] [--prompt "a standing person"]
    python tests\live_flux3_mask.py run --empty [--docs ...]

--empty (user 8.12.: "funktionierende settings mit 100% mask density ist unser ziel!"): Flux 3 Fill with an empty field,
every layer at Mask density 100 %:
  [F] the soft edge outside, Edge feather 10 % (Flux 3's), Context 0.5
  [G] the soft edge outside, Edge feather 4 % (Qwen's), Context 0.5        (the same picture as F)
  [H] the soft edge outside, Edge feather 10 %, Context 0.2                (a picture of its own: another crop)
"""
from __future__ import annotations

import argparse
import copy
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_g45 as g  # noqa: E402  (the ComfyUI memo; imports live_teststrecke first: it isolates PCCOMFY_HOME)

from pccomfy.bridge import Bridge  # noqa: E402
from pccomfy.photocraft import PhotoCraft  # noqa: E402

ts = g.ts
PROMPT = "a standing person"
EMPTY = (("F", 0.5, dict(blend_outside=True, feather_pct=10.0)),
         ("G", 0.5, dict(blend_outside=True, feather_pct=4.0)),
         ("H", 0.2, dict(blend_outside=True, feather_pct=10.0, blend_context=0.2)))
QWEN_MASK = dict(fill_mask="qwen", feather_pct=4.0, fill_object=True)


def connect() -> PhotoCraft:
    """The user's PhotoCraft with the token of the real data folder (this script runs with a test home, whose config
    would name a token file that does not exist)."""
    import json
    real = Path(__file__).resolve().parent.parent / "data"
    try:
        pcc = json.loads((real / "config.json").read_text(encoding="utf-8")).get("photocraft", {})
    except (OSError, ValueError):
        pcc = {}
    tok = pcc.get("token_file") or str(real / "photocraft.token")
    return PhotoCraft(pcc.get("host", "127.0.0.1"), int(pcc.get("port", 7878)), token_file=tok,
                      headless=bool(pcc.get("headless", False)))


def docs(pc) -> list[tuple[int, str, bool]]:
    s = pc.session()
    out = []
    for d in s["documents"]:
        pc.activate(d["index"])
        out.append((d["index"], d["name"], bool(pc.document().get("hasSelection"))))
    pc.activate(s["active"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("--docs", help="document indexes, e.g. 0,2 (default: every one with a selection)")
    r.add_argument("--prompt", default=PROMPT)
    r.add_argument("--empty", action="store_true", help="Flux 3 Fill with an empty field: F, G, H")
    a = ap.parse_args()
    pc = connect()
    ds = docs(pc)
    if a.cmd == "list":
        for i, name, sel in ds:
            print(f"  {i}: {name}  {'selection' if sel else 'NO selection'}")
        return
    if not ts.comfy_up():
        sys.exit(f"ComfyUI is not running ({ts.URL}).")
    want = {int(x) for x in a.docs.split(",")} if a.docs else None
    real = ts.ComfyUI(ts.URL)
    app = ts.base.make_app(ts.URL)
    app.inv = ts.make_inventory(real)
    # PhotoCraft saves the exchange pictures into the real data\exchange (it knows no other folder; 8.12.: with a temp
    # folder the first run waited 30 s for a file that went there)
    exchange = Path(__file__).resolve().parent.parent / "data" / "exchange"
    try:
        base = ts.window_request(app, "flux3", "inpaint", "" if a.empty else a.prompt)
        base.variants, base.choose = 1, False
        for i, name, sel in ds:
            if (want is not None and i not in want) or not sel:
                continue
            pc.activate(i)
            forms = [(lab, ctx, ex) for lab, ctx, ex in EMPTY] if a.empty else [("heute", 0, {}), ("Qwen-Maske", 0, QWEN_MASK)]
            for label, ctx, extra in forms:
                g.MEMO["key"] = f"doc{i}-{ctx}"
                req = copy.deepcopy(base)
                req.label = label
                for k, v in extra.items():
                    setattr(req, k, v)
                t0 = time.time()
                Bridge(pc, real, str(exchange)).run(req)
                print(f"{i} {name} [{label}]: {time.time() - t0:.0f} s", flush=True)
    finally:
        app.root.destroy()
        pc.close()
    print("DONE")


if __name__ == "__main__":
    main()
