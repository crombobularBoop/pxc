# tags: window, minimax, flux3
"""The Steps row sits right under the head of the Advanced settings when nothing stands over it (MiniMax, Flux 3 Edit; user
29.11.: "bei minimax ist ein zu großer abstand vor der stepszeile, weg damit"); under another row it keeps its gap (Qwen Edit,
Flux 3 Text to image). The head button "Advanced settings" names its key A. Hidden real Tk window, nothing goes to the network.

    python tests/test_steps_gap.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-steps-gap-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, models, popmenu  # noqa: E402
import test_batch_gui as tb  # noqa: E402


def top_pad(w) -> int:
    pad = w.grid_info()["pady"]
    return int(pad[0] if isinstance(pad, (tuple, list)) else pad)


def main():
    popmenu.CLOSE_ON_FOCUS_LOSS = False
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    app.runner = tb.FakeRunner()
    app.runner._jobs, app.runner._batches = [], []
    app.bridge = tb.FakeBridge()
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    if not app.v_adv_open.get():
        app._toggle_advanced()
    fails = 0
    for model, mode, gap in (("minimax", "txt2img", False), ("minimax", "edit", False), ("flux3", "edit", False),
                             ("qwen", "edit", True), ("flux3", "txt2img", True), ("minimax", "edit", False)):
        app.v_model.set(model)
        app.v_mode.set(mode)
        app._on_model()
        app._on_mode()
        app.root.update_idletasks()
        got = top_pad(app.f_steps) > 0
        ok = got == gap
        fails += not ok
        print(("ok  " if ok else "FAIL"), f"{model} {mode}: gap above Steps {'yes' if got else 'no'} (want {'yes' if gap else 'no'})")
    src = (ROOT / "pccomfy" / "gui.py").read_text(encoding="utf-8")
    ok = gui.ADV_TIP.startswith("Advanced settings (A):") and "Tooltip(self.btn_adv, ADV_TIP)" in src
    fails += not ok
    print(("ok  " if ok else "FAIL"), "the Advanced settings tooltip names the key A")
    app.root.destroy()
    print("all ok" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
