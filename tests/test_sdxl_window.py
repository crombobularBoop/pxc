# tags: sdxl, settings, window
"""SDXL in the window (user 30.11.; docs/plan/sdxl-varianten.md), hidden Tk window, a fake ComfyUI models folder:

SX4, the gear window: SDXL stands in the list of main models; its page has one row per checkpoint (dropdown with the SDXL
checkpoints only, shown without .safetensors; "Hide in PxC"; x), "Add" adds a row; every SDXL checkpoint found is entered
by itself; the window gives the inventory ComfyUI's models folder, so SD 1.5 and the like are not offered.

SX5, the main window: the checkpoint list under the chips (the rows found and not hidden), the negative field with its
placeholder, Clip skip and Prediction in the Advanced settings, all only for SDXL; Save settings and the custom LoRAs per
checkpoint; the run takes the chosen checkpoint and the window's values; no other model sends a negative prompt.

3.12. (user, after a first look): the negative field opens and closes like the Advanced settings, its height is dragged like
the prompt's, it is kept per checkpoint as typed (no Save settings, Load defaults leaves it), no empty line stays where it
was for the other models; a checkpoint name too long for the chip ends in "…" and the tooltips name it in full.

SX8 (user 3.12.): a value preset per checkpoint, picked under its row in the gear window (a suggestion with a hint icon
until then); it gives the checkpoint's start values, saved settings win, Load defaults comes back to it.

    python tests/test_sdxl_window.py
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pccomfy-sdxlwin-"))
os.environ["PCCOMFY_HOME"] = str(TMP / "home")
os.environ["PCCOMFY_MODELS_DIR"] = str(TMP / "models")       # the folder the window reads checkpoint headers in
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, gui_sdxl, inventory, manifest, models, sdxl, ui_settings  # noqa: E402
import test_detection as td  # noqa: E402
from tkinter import ttk  # noqa: E402
from pccomfy.gui_common import PICK_CHOSEN  # noqa: E402
from test_sdxl import SD15_KEYS, SDXL_KEYS, st_file  # noqa: E402

NODES = {n for tab in manifest.TABS.values() for s in tab.modes.values() for n in s.nodes}
CK = TMP / "models" / "checkpoints"
XL = ["juggernaut.safetensors", "sub\\other_xl.safetensors"]
# CM4: the preset keys name the family; the dropdown lists the SDXL presets as "SDXL · Standard" ...
from pccomfy import custom_model as cm  # noqa: E402
X_STANDARD, X_FAST, X_ILLUSTRATION, X_ILLUSTRATION_V, X_CUSTOM = (f"sdxl:{k}" for k in (
    sdxl.STANDARD, sdxl.FAST, sdxl.ILLUSTRATION, sdxl.ILLUSTRATION_V, sdxl.CUSTOM))
ORDER = cm.presets_of(cm.SDXL)


def start():
    gui.winlink.available = lambda: False
    gui.App.refresh = lambda self: None
    gui.App._detect_async = lambda self: None
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app._comfy_root = Path("")
    app.root.withdraw()
    app.root.update()
    return app


def lists():
    out = td.full_lists()
    out["checkpoint"] = list(XL) + ["sd15.safetensors"]
    return out


def settle(app):
    for _ in range(3):
        app.root.update()


def gear_checks(app):
    st_file(CK / "juggernaut.safetensors", SDXL_KEYS)
    st_file(CK / "sub" / "other_xl.safetensors", SDXL_KEYS)
    st_file(CK / "sd15.safetensors", SD15_KEYS)
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists(), NODES)})
    # the window gave the inventory the folder: the runnable files are offered; every file found is entered as a row by
    # itself, one not recognised too (CM4, user 4.12.: shown with a warning sign)
    SD = "sd15.safetensors"         # its fake header is no model PxC knows
    assert Path(app.inv.models_dir) == TMP / "models" and app.inv.sdxl_checkpoints() == XL
    assert cfgmod.get_setting(sdxl.ENTRIES_KEY) == XL + [SD] and app.inv.tab_status("sdxl").state == "ready"

    rows = app._settings_rows()
    i = next(n for n, r in enumerate(rows) if r[0] == "model" and r[1] == "sdxl")
    assert rows[i + 1][0] == "modes" and ("head", ui_settings.CHECKPOINTS_HEAD) in rows[i:]
    data = next(r[1] for r in rows[i:] if r[0] == "sdxl")
    assert data == {"rows": ((0, XL[0], True, False), (1, XL[1], True, False), (2, SD, True, False)),
                    "choices": tuple(XL + [SD]), "presets": ((X_STANDARD, True), (X_STANDARD, True), ("", True)),
                    "families": ("SDXL", "SDXL", ""), "missing": ((), (), ("not recognised",)),
                    "experimental": (False, False, False)}, data
    assert ("head", ui_settings.REQUIRED_HEAD) not in rows[i:i + 4]
    flask_checks(app)

    # SDXL in the list of main models (the page picker of the gear window), at the end
    app.open_settings(focus="sdxl")
    win = app._settings_win
    win.update()
    assert list(app._set_pages)[:len(models.PICK_ORDER)][-1] == "sdxl"
    app._draw_page("sdxl")
    settle(app)
    boxes = app._sdxl_boxes
    assert len(boxes) == 3
    combo, hide, x = boxes[0]
    assert list(combo["values"]) == ["juggernaut", "sub\\other_xl", "sd15"] and combo.get() == "juggernaut"
    assert str(hide.cget("text")) == ui_settings.SDXL_HIDE and str(x.cget("text")) == "✕"
    # the file not recognised: ⚠ in place of the tick, the reason in place of the preset line
    ticks = [str(w.cget("text")) for w in boxes[2][0].master.winfo_children() if isinstance(w, ttk.Label)]
    assert ticks == [ui_settings.CUSTOM_WARN], ticks
    assert app._sdxl_presets[2] == (None, False) and app._sdxl_presets[0][0] is not None
    shown = []

    def walk(w):
        for c in w.winfo_children():
            if isinstance(c, ttk.Label):
                shown.append(str(c.cget("text")))
            walk(c)
    walk(win)
    assert ui_settings.CUSTOM_NOT_RUNNABLE + "not recognised" in shown
    # CM6 (user 5.12. evening): the sentence "Experimental" and "Find models" over the file list
    assert ui_settings.CUSTOM_EXPERIMENTAL_NOTE in shown and str(app._sdxl_find.cget("text")) == ui_settings.CUSTOM_FIND

    # Hide in PxC: the model offers only the other one; both hidden locks the model
    hide.invoke()
    settle(app)
    assert sdxl.hidden() == {XL[0]} and sdxl.visible(app.inv.sdxl_checkpoints()) == [XL[1]]
    app._sdxl_boxes[1][1].invoke()
    settle(app)
    assert app.inv.tab_status("sdxl").state == "missing"
    sdxl.set_hidden(XL[0], False)
    sdxl.set_hidden(XL[1], False)

    # x deletes a row for good (a new refresh does not bring it back); Add adds an empty row, its dropdown sets it
    app._sdxl_changed()
    settle(app)
    app._sdxl_boxes[0][2].invoke()
    settle(app)
    assert sdxl.entries(app.inv.sdxl_checkpoints()) == [XL[1], SD] and len(app._sdxl_boxes) == 2
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists(), NODES)})
    assert cfgmod.get_setting(sdxl.ENTRIES_KEY) == [XL[1], SD]
    # "Find models" (CM6): the removed file is back at the end, ComfyUI's lists are asked again, no preset pick changes
    asked, real_refresh = [], app.refresh
    app.refresh = lambda: asked.append(1)
    sdxl.set_preset(XL[1], "sdxl:custom")
    app._sdxl_find.invoke()
    settle(app)
    assert cfgmod.get_setting(sdxl.ENTRIES_KEY) == [XL[1], SD, XL[0]] and asked == [1] and len(app._sdxl_boxes) == 3
    assert sdxl.picked_preset(XL[1]) == "sdxl:custom"
    sdxl.set_preset(XL[1], None)
    app.refresh = real_refresh
    app._sdxl_boxes[2][2].invoke()        # x again: on with the rows as before
    settle(app)
    assert cfgmod.get_setting(sdxl.ENTRIES_KEY) == [XL[1], SD]
    app._sdxl_add.invoke()
    settle(app)
    assert sdxl.entries(XL) == [XL[1], SD, ""] and len(app._sdxl_boxes) == 3
    combo = app._sdxl_boxes[2][0]
    assert combo.get() == "" and str(app._sdxl_boxes[2][1].cget("state")) == "disabled"
    combo.current(0)
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    assert sdxl.entries(XL) == [XL[1], SD, XL[0]] and sdxl.visible(XL) == [XL[1], XL[0]]

    # a row whose file is gone says so
    cfgmod.set_setting(sdxl.ENTRIES_KEY, [XL[1], XL[0], "gone_xl.safetensors"])
    app._sdxl_changed()
    settle(app)
    assert app._sdxl_boxes[2][0].get() == "gone_xl" + ui_settings.SDXL_NOT_FOUND

    # no SDXL checkpoint at all: one note, no row; network mode (no folder): every checkpoint is offered, unfiltered
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory({**lists(), "checkpoint": ["sd15.safetensors"]}, NODES)})
    assert app.inv.sdxl_checkpoints() == [] and app.inv.tab_status("sdxl").state == "missing"
    app._settings_win.destroy()
    app._settings_win = None
    app.comfy.url = "http://192.0.2.7:8188"
    try:
        inv = inventory.Inventory(lists(), NODES)
        app._sdxl_inventory(inv)
        assert inv.models_dir is None and inv.sdxl_checkpoints() == lists()["checkpoint"]
    finally:
        app.comfy.url = "http://127.0.0.1:1"
    for k in (sdxl.ENTRIES_KEY, sdxl.SEEN_KEY, sdxl.HIDDEN_KEY):
        cfgmod.set_setting(k, None)


def flask_checks(app):
    """A preset not tested with PxC (Pony, user 4.12.) marks the file experimental: the flask beside its row in the gear
    window (drawn again after the pick, as every preset pick does), the main window's menu and the chip's tooltip."""
    rows = app._settings_rows()
    i = next(n for n, r in enumerate(rows) if r[0] == "model" and r[1] == "sdxl")
    data = next(r[1] for r in rows[i:] if r[0] == "sdxl")
    j, name = next((k, n) for k, n, found, _hid in data["rows"] if n in XL and found)
    app.open_settings(focus="sdxl")
    app._settings_win.update()
    app._draw_page("sdxl")
    settle(app)
    app._sdxl_row_preset(name, "sdxl:pony")
    settle(app)
    app._draw_page("sdxl")
    settle(app)
    data = next(r[1] for r in app._settings_rows()[i:] if r[0] == "sdxl")
    assert [k for k, e in enumerate(data["experimental"]) if e] == [j], data["experimental"]
    assert app._custom_experimental(name) and not any(app._custom_experimental(n) for n in XL if n != name)
    img = app._flask_photo()          # the menu's picture (a Tk image, made once)
    assert img is app._flask_photo() and int(img.width()) > 0
    tt = getattr(app, "tt_sdxl", None)      # the chip exists once Custom model was shown (main_checks)
    if tt is not None:
        app._sdxl_show()
        assert cm.EXPERIMENTAL_TIP in tt.text or app.v_sdxl.get() != name, tt.text
    assert not hasattr(app, "_sdxl_flasks")      # G36 (user 7.12.): no flask at the single files, only at "Your models" (list and settings dropdown)
    names = []
    app.m_model = type("M", (), {"delete": lambda *a: None, "add_separator": lambda *a: None, "add_radiobutton":lambda self, **kw: names.append((kw["label"], kw.get("image") is not None))})()
    app._menu_below = lambda *a: None
    app._model_menu()
    flasks = [lab for lab, fl in names if fl]
    assert len(flasks) <= 1 and (not flasks or flasks[0] == models.BY_KEY["sdxl"].label), names
    sdxl.set_preset(name, "", app._sdxl_folder())
    assert not app._custom_experimental(name)
    app._sdxl_changed()
    settle(app)


def pick_model(app, key: str):
    app.v_model.set(key)
    app._on_model()
    settle(app)


def neg(app) -> str:
    return app.t_neg.get("1.0", "end").strip()


def main_checks(app):
    wfdir = Path(app.workflows_dir)            # the workflows of every model, so a model switch takes its own
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        if not (wfdir / f).exists():
            shutil.copy(ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists(), NODES)})
    assert sdxl.visible(app.inv.sdxl_checkpoints()) == XL
    pick_model(app, "sdxl")
    assert app.v_mode.get() == "txt2img"
    assert app.f_native.winfo_manager() == "", "SDXL draws at its trained sizes: no size row (user 9.12.)"

    # the checkpoint list under the chips (in the look of the Edit list), the negative field, Clip skip and Prediction
    assert app.f_sdxl.winfo_manager() == "pack" and str(app.b_sdxl.cget("style")) == "Pick.TButton"
    assert str(app.b_sdxl.cget("text")).startswith("juggernaut") and app.v_sdxl.get() == XL[0]
    # the negative field: a head row like the Advanced settings, closed at first; a click opens it
    assert app.btn_neg.winfo_manager() == "pack" and str(app.btn_neg.cget("text")) == "Negative prompt"
    assert str(app.btn_neg.cget("style")) == "Adv.Link.TButton"
    if app.v_neg_open.get():
        app._toggle_negative()
    assert app.neg_body.winfo_manager() == ""
    app._toggle_negative()
    settle(app)
    assert app.neg_body.winfo_manager() == "pack" and app._neg_ph.winfo_manager() == "place"
    assert app.grip_neg.winfo_manager() == "pack"
    # its height is dragged like the prompt's (2 to 30 lines)
    h0 = app._neg_lines()
    lh = int(app.t_neg.tk.call("font", "metrics", app.t_neg.cget("font"), "-linespace"))
    app.grip_neg.event_generate("<ButtonPress-1>", x=1, y=1, rootx=10, rooty=100)
    app.grip_neg.event_generate("<B1-Motion>", x=1, y=1 + 3 * lh, rootx=10, rooty=100 + 3 * lh)
    assert app._neg_lines() == h0 + 3, (h0, app._neg_lines())
    app.grip_neg.event_generate("<ButtonPress-1>", x=1, y=1, rootx=10, rooty=100)
    app.grip_neg.event_generate("<B1-Motion>", x=1, y=1, rootx=10, rooty=100 - 40 * lh)
    assert app._neg_lines() == gui.NEG_MIN_LINES
    assert str(app._neg_ph.cget("text")) == gui_sdxl.NEG_PLACEHOLDER
    assert app.f_sdxl_adv.winfo_manager() == "grid" and int(app.v_clip_skip.get()) == -1 and app.v_prediction.get() == "auto"
    app._sdxl_menu()
    assert [app.m_sdxl.entrycget(i, "label") for i in range(app.m_sdxl.index("end") + 1)] == ["juggernaut", "sub\\other_xl"]
    app.m_sdxl.unpost()

    # the run takes the chosen checkpoint and the window's values
    req = app._request()
    assert req.params.checkpoint == XL[0] and (req.clip_skip, req.prediction) == (-1, "auto") and req.params.negative == ""

    # Save settings per checkpoint (3B), with the negative prompt, Clip skip and Prediction; LoRAs per checkpoint
    app._sdxl_pick(XL[1])
    settle(app)
    assert sdxl.chosen(XL) == XL[1] and str(app.b_sdxl.cget("text")).startswith("sub\\other_xl")
    # G23 (user 3.12.): at -1 a grey "off" beside Clip skip, the tooltip says it too; other values: nothing
    assert str(app.l_clip_off.cget("text")) == gui_sdxl.CLIP_SKIP_OFF_TEXT and "-1 is off" in gui_sdxl.CLIP_SKIP_TIP
    app.v_clip_skip.set(-2)
    assert str(app.l_clip_off.cget("text")) == ""
    app.v_prediction.set("v-prediction")
    app.v_steps.set(28)
    app.t_neg.insert("1.0", "blurry, low quality")
    # kept as typed, without Save settings (user 3.12.): a key release keeps it (the hidden window has no focus for a real
    # key event, so the handler is called directly)
    assert "_neg_store" in " ".join(app.t_neg.bind("<KeyRelease>").split()) or app.t_neg.bind("<KeyRelease>")
    app._neg_store()
    assert sdxl.negative(XL[1]) == "blurry, low quality"
    app._set_loras([["xl\\detail.safetensors", 0.7]])
    app.save_settings()
    saved = sdxl.saved_settings(XL[1])
    assert {k: saved.get(k) for k in ("clip_skip", "prediction", "steps")} == {
        "clip_skip": -2, "prediction": "v-prediction", "steps": 28}, saved
    assert "negative" not in saved
    assert "loras" not in saved and "prompt" not in saved and not cfgmod.saved_page("sdxl", "txt2img")
    req = app._request()
    assert req.params.checkpoint == XL[1] and (req.clip_skip, req.prediction) == (-2, "v-prediction")
    assert req.params.negative == "blurry, low quality" and req.loras == [("xl\\detail.safetensors", 0.7)]

    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", "a lighthouse")
    app._sdxl_pick(XL[0])                       # the other checkpoint: its own (start) settings and LoRAs; the prompt stays
    settle(app)
    assert (int(app.v_clip_skip.get()), app.v_prediction.get(), int(app.v_steps.get()), neg(app)) == (-1, "auto", 30, "")
    assert app._lora_saved() == [] and app.t_prompt.get("1.0", "end").strip() == "a lighthouse"
    app._sdxl_pick(XL[1])
    settle(app)
    assert (int(app.v_clip_skip.get()), app.v_prediction.get(), int(app.v_steps.get())) == (-2, "v-prediction", 28)
    assert neg(app) == "blurry, low quality" and app._lora_saved() == [["xl\\detail.safetensors", 0.7]]
    assert app._neg_ph.winfo_manager() == ""

    # a negative typed for a checkpoint without Save settings stays with it when another one is picked
    app._sdxl_pick(XL[0])
    settle(app)
    app.t_neg.insert("1.0", "text, watermark")
    app._sdxl_pick(XL[1])                       # no key event: the pick keeps it all the same
    settle(app)
    assert neg(app) == "blurry, low quality" and sdxl.negative(XL[0]) == "text, watermark"
    app._sdxl_pick(XL[0])
    settle(app)
    assert neg(app) == "text, watermark"
    app._sdxl_pick(XL[1])
    settle(app)

    # another model: no checkpoint list, no negative field, no Clip skip; nothing negative is sent; no empty line where the
    # negative field was (user 3.12.)
    pick_model(app, "moss")
    assert app.f_sdxl.winfo_manager() == "" and app.neg_body.winfo_manager() == "" and app.f_sdxl_adv.winfo_manager() == ""
    assert app.btn_neg.winfo_manager() == ""
    assert neg(app) == "" and app._request().params.negative == ""
    assert app.f_neg.winfo_reqheight() <= 1, app.f_neg.winfo_reqheight()
    assert sdxl.negative(XL[1]) == "blurry, low quality"      # emptying the field for MOSS did not touch what is kept
    pick_model(app, "sdxl")                    # back: the checkpoint's saved settings again
    assert neg(app) == "blurry, low quality" and int(app.v_clip_skip.get()) == -2 and app.v_sdxl.get() == XL[1]

    # hidden in the gear window: the list offers only the other one, and it is used
    sdxl.set_hidden(XL[1], True)
    app._sdxl_pick_update()
    settle(app)
    assert app.v_sdxl.get() == XL[0] and int(app.v_clip_skip.get()) == -1 and app._request().params.checkpoint == XL[0]
    sdxl.set_hidden(XL[1], False)
    app._sdxl_pick(XL[1])
    settle(app)

    # Load defaults: this checkpoint's saved settings go, its negative prompt stays
    app.reset_settings(factory=True)
    settle(app)
    assert sdxl.saved_settings(XL[1]) == {} and int(app.v_clip_skip.get()) == -1 and int(app.v_steps.get()) == 30
    assert neg(app) == "blurry, low quality" and sdxl.negative(XL[1]) == "blurry, low quality"

    # a name too long for the chip: cut with "…", the tooltip names it in full
    long_name = "a_very_long_sdxl_checkpoint_name_that_does_not_fit_into_the_chip_v12_final.safetensors"
    cut = app._sdxl_cut(sdxl.display_name(long_name), 120)
    assert cut.endswith(gui_sdxl.ELLIPSIS) and app._pick_measure(cut) <= 120
    app.v_sdxl.set(long_name)
    app._sdxl_show()
    assert app.tt_sdxl.text.startswith(sdxl.display_name(long_name)), app.tt_sdxl.text
    room = app._sdxl_room(app.b_sdxl)
    if room is not None and app._pick_measure(sdxl.display_name(long_name)) > room:
        assert gui_sdxl.ELLIPSIS in str(app.b_sdxl.cget("text"))
    app.v_sdxl.set(XL[1])
    app._sdxl_show()


def values(app) -> tuple:
    return (app.v_sampler.get(), app.v_scheduler.get(), int(app.v_steps.get()), float(app.v_cfg.get()),
            int(app.v_clip_skip.get()), app.v_prediction.get())


def preset_values(key: str) -> tuple:
    v = cm.PRESETS[key]
    return v["sampler"], v["scheduler"], v["steps"], v["cfg"], v["clip_skip"], v["prediction"]


def preset_checks(app):
    """SX8 (user 3.12.): under each checkpoint row of the gear window its preset; a checkpoint found by itself shows PxC's
    suggestion (file name, header mark) with "(suggested)" in the dropdown (G21); a pick is kept per checkpoint and gives its start values in the
    main window; saved settings win; Load defaults comes back to the preset; a row added by hand picks a preset too."""
    fast, vpred = "my_model_lightning.safetensors", "my_model_v.safetensors"
    st_file(CK / fast, SDXL_KEYS)
    st_file(CK / vpred, SDXL_KEYS + ("v_pred",))
    found = list(XL) + [fast, vpred]
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory({**lists(), "checkpoint": found + ["sd15.safetensors"]},
                                                                      NODES)})
    assert app.inv.sdxl_checkpoints() == found and sdxl.entries(found)[-2:] == [fast, vpred]
    rows = app._settings_rows()
    data = next(r[1] for r in rows if r[0] == "sdxl")
    names = [r[1] for r in data["rows"]]
    assert dict(zip(names, data["presets"]))[fast] == (X_FAST, True)
    assert dict(zip(names, data["presets"]))[vpred] == (X_ILLUSTRATION_V, True)
    assert dict(zip(names, data["presets"]))[XL[0]] == (X_STANDARD, True)

    app.open_settings(focus="sdxl")
    app._settings_win.update()
    app._draw_page("sdxl")
    settle(app)
    assert len(app._sdxl_presets) == len(app._sdxl_boxes) == len(names)
    i = names.index(fast)
    combo, hint = app._sdxl_presets[i]
    sug = ui_settings.SDXL_SUGGESTED
    assert list(combo["values"]) == [cm.preset_label(k) + (sug if k == X_FAST else "") for k in ORDER]
    assert combo.get() == "SDXL · Fast (few steps)" + sug and hint is True
    assert getattr(combo, "chosen_color", None) == PICK_CHOSEN          # the chosen entry blue in the open list (G21)
    assert getattr(app._sdxl_boxes[i][0], "chosen_color", None) == PICK_CHOSEN
    assert app._sdxl_presets[names.index(vpred)][0].get() == "SDXL · Illustration (v-prediction)" + sug
    # G21: the tick left of the checkpoint dropdown, the preset row starts under that dropdown
    row = app._sdxl_boxes[i][0].master
    ticks = [w for w in row.winfo_children() if isinstance(w, ttk.Label)]
    assert [str(w.cget("text")) for w in ticks] == ["✓"], [str(w.cget("text")) for w in ticks]
    app._settings_win.update_idletasks()
    assert abs(combo.master.winfo_children()[1].winfo_rootx() - app._sdxl_boxes[i][0].winfo_rootx()) <= 1
    # G22 (user 4.12.): the values of each preset in the tooltip
    tip = str(combo.tip.text)
    assert all(f"{cm.preset_label(k)}: {sdxl.preset_values_text(k)}" in tip for k in ORDER if k != X_CUSTOM)
    assert ui_settings.SDXL_SUGGESTED_TIP in tip, tip

    # the main window: a suggested preset already gives the start values
    app._sdxl_pick(fast)
    settle(app)
    assert app.v_sdxl.get() == fast and values(app) == preset_values(X_FAST), values(app)
    app._sdxl_pick(vpred)
    settle(app)
    # choice A (user 3.12.): the file carries the v_pred mark, so Prediction stays auto; RescaleCFG goes into the run
    assert values(app) == preset_values(X_ILLUSTRATION_V)[:-1] + ("auto",), values(app)
    req = app._request()
    assert (req.prediction, req.clip_skip, req.rescale) == ("auto", -2, 0.7)

    # a pick in the gear window: kept for the checkpoint, "(suggested)" stays on its own entry, the main window loads its
    # values at once
    combo, hint = app._sdxl_presets[names.index(vpred)]
    combo.current(ORDER.index(X_ILLUSTRATION))
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    assert sdxl.picked_preset(vpred) == X_ILLUSTRATION and sdxl.preset(vpred) == (X_ILLUSTRATION, False)
    assert app._sdxl_presets[names.index(vpred)][1] is False
    assert app._sdxl_presets[names.index(vpred)][0].get() == "SDXL · Illustration"
    # "Find preset" (CM6): free only at a picked file; it puts the recognised preset back (no pick)
    fp = app._sdxl_find_presets[names.index(vpred)]
    assert str(fp.cget("state")) != "disabled" and str(app._sdxl_find_presets[names.index(fast)].cget("state")) == "disabled"
    fp.invoke()
    settle(app)
    assert sdxl.picked_preset(vpred) == "" and app._sdxl_presets[names.index(vpred)][1] is True
    assert str(app._sdxl_find_presets[names.index(vpred)].cget("state")) == "disabled"
    combo, hint = app._sdxl_presets[names.index(vpred)]
    combo.current(ORDER.index(X_ILLUSTRATION))
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    # G21: back to the suggested preset = no pick; "(suggested)" shows again
    combo, hint = app._sdxl_presets[names.index(vpred)]
    combo.current(ORDER.index(X_ILLUSTRATION_V))
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    assert sdxl.picked_preset(vpred) == "" and app._sdxl_presets[names.index(vpred)][1] is True
    assert app._sdxl_presets[names.index(vpred)][0].get() == "SDXL · Illustration (v-prediction)" + sug
    combo, hint = app._sdxl_presets[names.index(vpred)]
    combo.current(ORDER.index(X_ILLUSTRATION))
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    assert values(app) == preset_values(X_ILLUSTRATION), values(app)

    # Save settings keeps only what differs from the preset; the saved values win over it; Load defaults: the preset again
    app.v_steps.set(32)
    app.save_settings()
    assert sdxl.saved_settings(vpred) == {"steps": 32}, sdxl.saved_settings(vpred)
    app._sdxl_pick(fast)
    settle(app)
    app._sdxl_pick(vpred)
    settle(app)
    assert values(app) == (*preset_values(X_ILLUSTRATION)[:2], 32, *preset_values(X_ILLUSTRATION)[3:]), values(app)
    app.reset_settings(factory=True)
    settle(app)
    assert sdxl.saved_settings(vpred) == {} and values(app) == preset_values(X_ILLUSTRATION), values(app)
    assert sdxl.picked_preset(vpred) == X_ILLUSTRATION          # Load defaults keeps the preset, it only forgets saved ones

    # a row added by hand: an empty row has no preset to pick; once its checkpoint is chosen it shows the suggestion and
    # the user picks a preset (or Custom)
    app._sdxl_boxes[i][2].invoke()               # x on the found row of the fast checkpoint
    settle(app)
    assert fast not in sdxl.entries(found)
    app._sdxl_add.invoke()
    settle(app)
    combo, hint = app._sdxl_presets[-1]
    assert str(combo.cget("state")) == "disabled" and combo.get() == "" and hint is False
    pick = app._sdxl_boxes[-1][0]
    pick.current(found.index(fast))
    pick.event_generate("<<ComboboxSelected>>")
    settle(app)
    combo, hint = app._sdxl_presets[-1]
    assert str(combo.cget("state")) == "readonly" and combo.get() == "SDXL · Fast (few steps)" + sug and hint is True
    combo.current(ORDER.index(X_CUSTOM))
    combo.event_generate("<<ComboboxSelected>>")
    settle(app)
    assert sdxl.preset(fast) == (X_CUSTOM, False) and app._sdxl_presets[-1][0].get() == "SDXL · Custom"
    app._sdxl_pick(fast)
    settle(app)
    assert values(app) == preset_values(X_STANDARD), values(app)      # Custom: the standard values, your own on top
    app._settings_win.destroy()
    app._settings_win = None


def size_row_checks(app):
    """"Use canvas size up to" does nothing for SD 1.5 and SDXL (trained sizes): hidden there, back for other models (9.12.)."""
    pick_model(app, "zimage")
    assert app.f_native.winfo_manager() == "pack"
    pick_model(app, "sdxl")
    assert app.f_native.winfo_manager() == ""


def main():
    app = start()
    try:
        gear_checks(app)
        main_checks(app)
        preset_checks(app)
        size_row_checks(app)
    finally:
        app.root.destroy()
    print("ALL OK (SDXL window)")


if __name__ == "__main__":
    main()
