# tags: window
"""The fold-out "Custom LoRAs" with no LoRA (user 3.12.): a click on its head does nothing, the chevron is dimmed and the
tooltip says to use Add; Add opens it; removing the last row closes it; a model without LoRAs shows it closed and dimmed.
Hidden Tk window.

    python tests/test_lora_fold_empty.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-lorafold-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, gui_common  # noqa: E402


def main():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    for _ in range(20):
        app.root.update()
    app._set_loras([])
    tt = app.tt_lora

    # empty: a click does nothing, dimmed head, the empty tip
    assert not app.lora_rows and not app.v_lora_open.get() and not app.f_xl.winfo_manager()
    app._toggle_loras()
    assert not app.v_lora_open.get() and not app.f_xl.winfo_manager(), "empty: the click does nothing"
    assert tt.text == gui_common.LORA_FOLD_EMPTY_TIP == "No custom LoRAs yet: add one with Add."
    dimmed = app.btn_lora.cget("image")

    # Add opens it, the head is no longer dimmed and has the normal tip
    app._add_lora_clicked()
    assert app.v_lora_open.get() and app.f_xl.winfo_manager() == "pack" and len(app.lora_rows) == 1
    assert tt.text == gui_common.LORA_FOLD_TIP
    assert app.btn_lora.cget("image") != dimmed
    app._toggle_loras()                      # with a row the head works as before
    assert not app.v_lora_open.get()
    app._toggle_loras()
    assert app.v_lora_open.get()

    # removing the last row closes the fold
    app._remove_lora_row(app.lora_rows[-1])
    assert not app.lora_rows and not app.v_lora_open.get() and not app.f_xl.winfo_manager()
    assert tt.text == gui_common.LORA_FOLD_EMPTY_TIP and app.btn_lora.cget("image") == dimmed

    # a model with rows keeps the fold open when the lists change; one with none shows it closed
    app._set_loras([["a.safetensors", 1.0]])
    app.v_lora_open.set(True)
    app._show_loras()
    app._set_loras([["b.safetensors", 0.5]])
    assert app.v_lora_open.get() and app.f_xl.winfo_manager() == "pack", "rows to rows: stays open"
    app._set_loras([])
    assert not app.v_lora_open.get() and not app.f_xl.winfo_manager() and app.btn_lora.cget("image") == dimmed
    app.root.destroy()
    print("OK")


if __name__ == "__main__":
    main()
