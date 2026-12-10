# tags: window, workflows
"""Denoise in Text to image (user 26.11., issue pxc #2, docs/plan/image-to-image.md, package I3), in the real window (hidden
Tk): the row sits directly above the Advanced settings, only in Text to image; 0.1 to 1.0 in steps of 0.1, start 1.0; never
grey (user 27.11.: Text to image runs only on an open picture); kept in the saved settings.

    python tests/test_start_denoise_gui.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-i2i-")
os.environ["PCCOMFY_NO_TIPS"] = "1"
sys.path.insert(0, str(ROOT))
try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:                      # no display / no Tk
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod  # noqa: E402
from pccomfy import gui, models  # noqa: E402


def pick(app, model, mode):
    app.v_model.set(model)
    app.v_mode.set(mode)
    app._on_model()
    app.root.update()


def main():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    app.root.update()

    for key in [m.key for m in models.MODELS]:          # every model, its Text to image (user 26.11.: "alle modelle")
        pick(app, key, "txt2img")
        assert app.f_i2i.winfo_manager() == "pack", key
        slaves = app.f_i2i.master.pack_slaves()
        # directly above Custom LoRAs and the Advanced settings (3.12.); Your models: above its negative prompt (user 9.12.)
        below = app.f_neg if key == "sdxl" else app.f_lora
        assert slaves.index(below) == slaves.index(app.f_i2i) + 1, key
        assert slaves.index(app.f_adv) == slaves.index(app.f_lora) + 1, key
    assert app.v_start_denoise.get() == 1.0 and app.lbl_i2i_val.get().strip().startswith("1.0")

    # never grey (user 27.11.), and the run gets the value; PxC no longer asks PhotoCraft whether a picture is open
    assert str(app.w_i2i.cget("state")) == "normal" and str(app.lbl_i2i.cget("style")) != "Muted.TLabel"
    app.v_start_denoise.set(0.5)
    app._on_start_denoise()
    assert app._request().start_denoise == 0.5
    assert not hasattr(app, "_watch_document") and not hasattr(app, "_document_open") and not hasattr(gui, "DOC_WATCH_MS")
    assert "Greyed out" not in gui.START_DENOISE_TIP

    # steps of 0.1 within 0.1 .. 1.0
    for raw, want in ((0.44, 0.4), (0.46, 0.5), (0.02, 0.1), (1.3, 1.0)):
        app.v_start_denoise.set(raw)
        app._on_start_denoise()
        assert abs(app.v_start_denoise.get() - want) < 1e-9, (raw, app.v_start_denoise.get())

    # saved and loaded with the settings
    app.v_start_denoise.set(0.3)
    s = app._collect()
    assert s["start_denoise"] == 0.3
    app.v_start_denoise.set(1.0)
    app._apply_settings({"start_denoise": 0.3})
    assert abs(app.v_start_denoise.get() - 0.3) < 1e-9, app.v_start_denoise.get()
    assert app.lbl_i2i_val.get().strip().startswith("0.3"), app.lbl_i2i_val.get()      # the box follows the loaded value

    # other functions: no row, the run gets 1.0
    pick(app, "flux3", "edit")
    assert not app.f_i2i.winfo_manager() and app._request().start_denoise == 1.0
    pick(app, "moss", "txt2img")
    assert app.f_i2i.winfo_manager() == "pack"

    # Load defaults: back to 1.0
    app.v_start_denoise.set(0.6)
    app._on_start_denoise()
    assert app.lbl_i2i_val.get().strip().startswith("0.6")
    app.reset_settings(factory=True)
    app.root.update()
    assert app.v_start_denoise.get() == 1.0, app.v_start_denoise.get()
    assert app.lbl_i2i_val.get().strip().startswith("1.0"), app.lbl_i2i_val.get()      # box and slider agree (Fenstertest 27.11.)
    app.root.destroy()
    print("ALL OK (Denoise in Text to image: place, steps, never grey, saved, reset)")


if __name__ == "__main__":
    main()
