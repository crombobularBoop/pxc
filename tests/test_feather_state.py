# tags: mask, window
"""Edge feather is greyed out whenever no soft layer mask is used (stubbed Tk, no display needed).

    python tests/test_feather_state.py
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)

gui, cfgmod = t.gui, t.cfgmod
L = gui.LAYER_MASKS


def main():
    app = gui.App(cfgmod.load())
    Path(app.workflows_dir).mkdir(parents=True, exist_ok=True)
    shutil.copy(t.ROOT / "workflows" / "fibo2-edit.json", Path(app.workflows_dir) / "fibo2-edit.json")
    app.cb_workflow["values"] = [gui.BUILTIN, "fibo2-edit.json"]

    def state(wf, mode, choice):
        app.v_workflow.set(wf)
        app.v_mode.set(mode)
        app.v_lmask.set(L[choice])
        app._update_feather_state()
        return app.w_feather["state"]

    # only "soft" uses the feather ("auto" left the menu 28.10.); Expand, Refine and Upscale have no edge feather at all
    assert "auto" not in L
    assert state("fibo2-edit.json", "inpaint", "soft") == "normal"
    assert state(gui.BUILTIN, "inpaint", "soft") == "normal"
    assert state("fibo2-edit.json", "inpaint", "selection") == "disabled"
    assert state("fibo2-edit.json", "inpaint", "none") == "disabled"
    assert state("fibo2-edit.json", "outpaint", "soft") == "disabled" and state(gui.BUILTIN, "outpaint", "soft") == "disabled"
    assert state(gui.BUILTIN, "refine", "soft") == "disabled" and state(gui.BUILTIN, "upscale", "soft") == "disabled"
    # changing the mode / loading a preset refreshes it by itself; an old preset with "auto" opens as soft
    app.v_workflow.set("fibo2-edit.json")
    app.v_lmask.set(L["soft"])
    app.v_mode.set("outpaint")
    app._on_mode_ui()
    assert app.w_feather["state"] == "disabled"
    app.v_mode.set("inpaint")
    app._on_mode_ui()
    assert app.w_feather["state"] == "normal"
    app._apply_settings({"mode": "inpaint", "layer_mask": "auto"})
    assert app.v_lmask.get() == L["soft"] and app.w_feather["state"] == "normal"
    app._apply_settings({"mode": "inpaint", "layer_mask": "none"})
    assert app.w_feather["state"] == "disabled"
    # the slider goes to 20 % for every model that has it (user 8.12.: "bis 20 % bei allen modellen"); every start value
    # fits; a soft selection from PhotoCraft keeps its edge, said only in the tooltip (no hint beside the slider)
    assert gui.FEATHER_MAX == 20
    src = (t.ROOT / "pccomfy" / "gui.py").read_text(encoding="utf-8")
    assert "from_=0, to=FEATHER_MAX, variable=self.v_feather" in src
    assert "A selection that is already soft in PhotoCraft keeps its own edge." in src
    for m in gui.models.MODELS:
        for spec in m.modes.values():
            assert 0 <= float(spec.settings.get("feather_pct", 2.0)) <= gui.FEATHER_MAX, (m.key, spec.settings)
    shutil.rmtree(t.TMP, ignore_errors=True)
    print("ALL OK (feather state)")


if __name__ == "__main__":
    main()
