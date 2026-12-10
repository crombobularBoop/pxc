# tags: window
"""Number fields: typing, deleting, comma or point, the unit kept while editing, Up/Down steps, LoRA strengths
(stubbed Tk, no display needed).

Live bugs 28.10.: "%", the space and "hard edge" could not be deleted (the key check also ran on deleting); a
double-click selected the unit too; LoRA strengths took letters and no comma.

    python tests/test_number_fields.py
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)

gui, cfgmod = t.gui, t.cfgmod


def main():
    ok = gui.number_typed_ok                 # Tk's %d (1 = insert, 0 = delete), %S, %P
    assert ok("0", "%", "4 ") and ok("0", " ", "4%") and ok("0", "hard edge", "") and ok("0", "e", "hard edg")
    assert ok("1", "5", "5") and ok("1", "3", "0.3") and ok("1", ",", "0,") and ok("1", "12", "12")
    assert not ok("1", "a", "a") and not ok("1", "%", "5%") and not ok("1", ".", "0.5.") and not ok("1", ",", "0.5,")
    assert not ok("1", "-", "-") and not ok("1", " ", "5 ")
    st, cf, sd = gui.steps_typed_ok, gui.cfg_typed_ok, gui.seed_typed_ok     # input limits (user 1.11.)
    assert st("1", "3", "3") and st("1", "5", "35") and not st("1", "5", "355") and not st("1", "a", "a") and st("0", "5", "3")
    assert cf("1", "9", "9") and cf("1", ".", "9.") and cf("1", "5", "9.5") and cf("1", ",", "4,") and not cf("1", "5", "9.55")
    assert not cf("1", "1", "12") and not cf("1", "a", "a") and not cf("1", ".", "9..") and cf("0", "5", "")
    assert sd("1", "-", "-") and sd("1", "1", "-1") and sd("1", "7", "12345678") and not sd("1", "9", "123456789")
    assert not sd("1", "-", "1-") and not sd("1", "a", "a") and sd("0", "9", "1234")
    p = gui.parse_number
    assert p("0,2") == 0.2 and p("0.2") == 0.2 and p("35 %") == 35 and p(" 12,5 ") == 12.5 and p("abc") is None and p("") is None

    app = t.gui.App(cfgmod.load())
    # the unit stays while editing (user 28.10.: else the number shifts); a double-click or Tab selects only the number
    box = app.lbl_detail                # Mix source/new (Sharpen result, used here before, was removed 17.11.)
    app.w_detail.configure(state="normal")            # (greyed out outside Upscale / Refine)
    app.v_detail.set(0.3)
    app._on_detail()
    assert box.cget("text") == "30 %"
    box._start_edit()
    box._select_number()
    assert box.cget("text") == "30 %"
    span = gui.ValueBox._number_span
    assert span("30 %") == (0, 2) and span("0.45") == (0, 4) and span("12,5 %") == (0, 4) and span("hard edge") == (0, 9)
    app.w_feather.configure(state="normal")
    app.v_feather.set(0)
    app._on_feather()
    assert app.lbl_feather.cget("text") == "hard"
    app.lbl_feather.configure(text="hard3 edge")        # a digit typed into "hard edge"
    app.lbl_feather._commit()
    assert app.v_feather.get() == 3
    # comma or point, and a unit left in the text
    app.lbl_context.configure(text="20,0 %")
    app.lbl_context._commit()
    assert abs(app.v_context.get() - 0.2) < 1e-9 and app.lbl_context.cget("text") == "20 %"
    # Up/Down: 1 for %, 5 % for Context (its steps of 0.05, shown in % since 29.10.); from the typed value; kept in range
    app.lbl_context.configure(text="40 %")
    app.lbl_context._step(1)
    assert abs(app.v_context.get() - 0.45) < 1e-9 and app.lbl_context.cget("text") == "45 %"
    app.lbl_context._step(-1)
    app.lbl_context._step(-1)
    assert abs(app.v_context.get() - 0.35) < 1e-9
    app.v_context.set(1.0)
    app.lbl_context._step(1)
    assert app.v_context.get() == 1.0
    box.configure(text="30")
    box._step(1)
    assert abs(app.v_detail.get() - 0.31) < 1e-9 and box.cget("text") == "31 %"
    box._step(-1)
    box._step(-1)
    assert abs(app.v_detail.get() - 0.29) < 1e-9
    app.v_feather.set(4)
    app._on_feather()
    app.lbl_feather._step(1)
    assert app.v_feather.get() == 5                     # Edge feather: 1 % (user 28.10.)
    app.w_detail.configure(state="disabled")            # a greyed-out slider does not step
    app.v_detail.set(0.5)
    box._step(1)
    assert app.v_detail.get() == 0.5
    app.w_detail.configure(state="normal")

    # LoRA rows: numbers only, comma or point, kept in 0..1.5
    app._add_lora_row("a.safetensors", 0.8)
    rec = app.lora_rows[-1]
    assert rec["strength"].get() == "0.8"
    for typed, want in (("0,2", 0.2), ("0.35", 0.35), ("2", 1.5), ("abc", 1.0), ("", 1.0)):
        rec["strength"].set(typed)
        assert app._loras()[-1] == ["a.safetensors", want], (typed, app._loras())
    rec["strength"].set("0,2")
    app._lora_strength_text(rec)
    assert rec["strength"].get() == "0.2"
    shutil.rmtree(t.TMP, ignore_errors=True)
    print("ALL OK (number fields)")


if __name__ == "__main__":
    main()
