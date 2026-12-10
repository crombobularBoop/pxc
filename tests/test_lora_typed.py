# tags: window
"""The LoRA name field takes only a LoRA of the list (user 9.12.: "flux3" stood in the field and a Fibo run failed;
"entweder der user lädt ein lora, oder nicht"): Add opens the list at once; Enter takes the first match; a typed name that
is no LoRA is emptied when the field is left, unless exactly one LoRA matches it; a name loaded from the settings is never
touched; while typing, a text without a match stays. Hidden Tk window.

    python tests/test_lora_typed.py
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-loratyped-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui  # noqa: E402

LORAS = ["Flux3\\detail_flux3.safetensors", "Moss\\lora_dmd2.safetensors", "Qwen\\qwen_light.safetensors"]


def typed(app, rec, text):
    rec["name"].set(text)
    app._lora_key(rec, SimpleNamespace(keysym="a"))


def main():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    for _ in range(20):
        app.root.update()
    app.all_loras = list(LORAS)
    app._set_loras([])

    # Add: a row with its list open at once (all LoRAs)
    app._add_lora_clicked()
    rec = app.lora_rows[-1]
    assert rec["list"] is not None and rec["list"].size() == len(LORAS)

    # typing narrows; Enter takes the first match
    typed(app, rec, "dmd")
    assert rec["list"].size() == 1
    app._lora_take_first(rec)
    assert rec["name"].get() == LORAS[1] and rec["list"] is None

    # a word that is no LoRA: stays while typing (no match, list closed), emptied when the field is left
    typed(app, rec, "flux 3 zz")
    assert rec["name"].get() == "flux 3 zz" and rec["list"] is None
    app._lora_hide(rec)
    assert rec["name"].get() == "", rec["name"].get()

    # exactly one match: that LoRA is taken
    typed(app, rec, "qwen")
    app._lora_hide(rec)
    assert rec["name"].get() == LORAS[2]

    # two matches: emptied
    typed(app, rec, ".safetensors")
    app._lora_hide(rec)
    assert rec["name"].get() == ""

    # a name loaded from the settings (ComfyUI does not list it) is not touched
    app._set_loras([["Old\\gone.safetensors", 1.0]])
    rec = app.lora_rows[-1]
    app._lora_hide(rec)
    assert rec["name"].get() == "Old\\gone.safetensors"
    app.root.destroy()
    print("OK")


if __name__ == "__main__":
    main()
