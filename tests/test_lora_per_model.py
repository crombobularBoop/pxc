# tags: window, workflows
"""Each model keeps its own custom LoRAs (issue pxc #3, user 27.11., way A): switching the model shows that model's list,
switching the function keeps it, Save settings does not keep LoRAs and Load defaults does not clear them, the lists come back
after a restart, and the first start after the update gives the old one list to the model chosen then. Hidden Tk window.

    python tests/test_lora_per_model.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-loramodel-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, models  # noqa: E402

A = [["qwen\\style_a.safetensors", 0.6], ["qwen\\off.safetensors", 1.0, False]]
B = [["flux\\detail.safetensors", 0.8]]


def start(state: dict | None = None):
    if state is not None:
        cfgmod.save_state(state)
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    wfdir = Path(app.workflows_dir)            # the workflows of every model, so a model switch can take its own (test_model_tabs)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        if not (wfdir / f).exists():
            shutil.copy(ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    return app


def pick(app, key: str, mode: str | None = None):
    app.v_model.set(key)
    app._on_model()
    if mode:
        app.v_mode.set(mode)
        app._on_mode()


def other_model(first: str) -> tuple[str, str]:
    """MOSS Text to image: a second model the test window can switch to (as test_model_tabs does)."""
    assert first != "moss" and "txt2img" in models.BY_KEY["moss"].modes
    return "moss", "txt2img"


def main():
    q = models.BY_KEY["qwen"]
    two = [md for md in q.modes if md != "inpaint"][0]
    other, other_mode = other_model("qwen")

    # first start after the update: the one old list belongs to the model chosen then, the others start empty
    spec = q.modes["inpaint"]
    app = start({"model": "qwen", "mode": "inpaint", "workflow": spec.workflow, "loras": A})
    try:
        assert app.v_model.get() == "qwen" and app._lora_saved() == A, app._lora_saved()
        pick(app, other, other_mode)
        assert app._lora_saved() == [], app._lora_saved()            # another model: its own (empty) list
        app._set_loras(B)
        pick(app, "qwen", "inpaint")
        assert app._lora_saved() == A                                 # back: qwen's list again
        app.v_mode.set(two)
        app._on_mode()
        assert app.v_model.get() == "qwen" and app._lora_saved() == A   # another function of the model: the LoRAs stay

        # Save settings keeps no LoRAs; an old save's LoRA rows are not loaded
        app.save_settings()
        assert "loras" not in cfgmod.saved_page("qwen", two)
        cfgmod.set_saved_page("qwen", two, {"loras": [["old\\saved.safetensors", 0.3]], "steps": 11})
        app._on_mode()
        assert app._lora_saved() == A, app._lora_saved()

        # Load defaults (and Reset) leave the list alone
        app.reset_settings(factory=True)
        assert app._lora_saved() == A
        app.reset_settings()
        assert app._lora_saved() == A

        # a run from History puts its LoRAs into its own model's list
        pick(app, other, other_mode)
        hist = app._collect()
        hist["loras"] = [["flux\\from_history.safetensors", 0.5]]
        pick(app, "qwen", "inpaint")
        app._apply_settings({k: v for k, v in hist.items() if k not in ("prompt", "negative")})
        assert app.v_model.get() == other and app._lora_saved() == [["flux\\from_history.safetensors", 0.5]]
        pick(app, "qwen", "inpaint")
        assert app._lora_saved() == A

        # the window state keeps every model's list
        app._save_state(app._request())
        state = json.loads(cfgmod.STATE_FILE.read_text(encoding="utf-8"))
        assert state["loras_by_model"] == {"qwen": A, other: [["flux\\from_history.safetensors", 0.5]]}, state["loras_by_model"]
    finally:
        app.root.destroy()

    # after a restart each model has its list again (the start routine does not clear them)
    app = start()
    try:
        assert app.v_model.get() == "qwen" and app._lora_saved() == A, app._lora_saved()
        pick(app, other, other_mode)
        assert app._lora_saved() == [["flux\\from_history.safetensors", 0.5]]
    finally:
        app.root.destroy()
    print("ALL OK (LoRAs per model)")


if __name__ == "__main__":
    main()
