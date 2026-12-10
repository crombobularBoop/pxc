# tags: settings, models
"""The settings overlay, greyed tabs and modes, the click on a greyed tab, the preflight before Generate, linking files. Run against the stubbed Tk of test_gui_presets (no display needed).

    python tests/test_settings_ui.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)
import test_detection as td  # noqa: E402

gui, cfgmod = t.gui, t.cfgmod
from pccomfy import gui_theme, inventory, manifest, models, ui_settings  # noqa: E402


class RecText(t.Text):
    """The stub Text, but one that takes tags and remembers what it was given."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.parts = []

    def insert(self, idx, s, tags=()):
        self.parts.append((s, tuple(tags)))

    def delete(self, a, b):
        self.parts = []


t.tk.Text = RecText


def rows_text(app) -> str:
    """The "Models" tab of the settings window as one text (its rows, as _settings_draw shows them)."""
    out = []
    for row in app._settings_rows():
        kind = row[0]
        if kind == "model":
            out.append(f"{row[2]}  {ui_settings.STATE_TEXT.get(row[3], '')}" + ("  \u25C0" if row[4] else ""))
        elif kind == "file":
            d = row[1]
            out.append(("\u2713 " if d["found"] is not None else "\u2717 ") + d["path"] + ("  (optional)" if d["level"] == "optional" else "")
                       + (f"  (your file: {d['found']})" if d["other"] else "") + ("  linked" if d["linked"] else "")
                       + (f"  {d['size']}" if d["size"] else "")
)
        elif kind == "node":
            out.append(f"node {row[1]}  {row[2]}")
        elif kind == "error":
            out.append(row[1] + "\n" + row[2])
        elif kind == "download":
            out.append(f"{ui_settings.ALL_FILES_BUTTON} \u00b7 {row[2]['size']}")
        elif kind == "modes":
            out.append("Modes " + ", ".join(("\u2717 " if st == "missing" else "") + lb for _m, lb, st, _t in row[2] if st != "none"))
        elif kind == "sdxl":         # SDXL (SX4): its checkpoint rows
            out.append("checkpoints: " + ", ".join(n for _i, n, _f, _h in row[1]["rows"]))
        elif kind not in ("stop", "links"):   # the "Stop downloads" buttons and the top row (Undo, Reset) carry no text
            out.append(row[1])
    return "\n".join(out)


def file_rows(app) -> list[dict]:
    return [row[1] for row in app._settings_rows() if row[0] == "file"]


def make_app():
    app = gui.App(cfgmod.load())
    app._comfy_root = Path("")        # never look up a ComfyUI running on this PC: its real models folder would change the results
    # the start probe asked the real port (blocked in tests: "off"), so a ComfyUI running on this PC or not decided the
    # start state and the preflight; neutral here, the steps that need "off" set it themselves (25.11.)
    app._comfy_up = None
    app._apply_start_state(fit=False)
    wfdir = Path(app.workflows_dir)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        shutil.copy(t.ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    return app


def lists_without(**drop):
    lists = td.full_lists()
    for kind, name in drop.items():
        lists[kind].remove(name.replace("__", "\\"))
    return lists


NODES = {n for tab in manifest.TABS.values() for s in tab.modes.values() for n in s.nodes}


def test_start_state():
    refresh = {"comfy": True}
    full = lambda: inventory.Inventory(td.full_lists(), NODES)       # noqa: E731
    det = lambda inv: {"_detect": True, "_inv": inv}      # noqa: E731

    # the very first start: no model is chosen, the old "open on the first model" step does not run
    cfgmod.save_state({})
    app = make_app()
    assert app.v_model.get() == "" and app.start_state() == "choose"
    app._apply_refresh(refresh)
    assert app.v_model.get() == "" and app._last_model == "", app.v_model.get()
    app._apply_refresh(det(full()))
    assert app.v_model.get() == "" and app.start_state() == "choose"
    app._apply_refresh(det(inventory.Inventory({})))
    assert app.start_state() == "none_linked" and app.v_model.get() == ""
    # no model linked: no "Live preview" tick (user 2.11.)
    assert app._live_shown is False and app.v_status.get() == ""
    # a tab that is not available does not open from the empty state either: its settings do
    app.v_model.set("krea2")
    app._on_model()
    assert app.v_model.get() == "" and app._settings_win is None      # no pop-up (user 7.11.); the status line says why
    assert "Krea 2" in app.v_status.get() and "gear" in app.v_status.get(), app.v_status.get()
    # the first click on a model shows it and remembers it for the next start (state.json)
    app._apply_refresh(det(full()))
    app.v_model.set("flux3")
    app._on_model()
    assert app.v_model.get() == "flux3" and app.start_state() == "" and cfgmod.load_state()["model"] == "flux3"
    assert app._live_shown and app.v_status.get() == ""      # back with a model (no "Ready" since 21.11.)

    # next start: the last model is chosen again (and its mode comes with the saved state)
    cfgmod.save_state({"model": "krea2", "mode": "txt2img", "workflow": "krea2-turbo-t2i.json"})
    app = make_app()
    assert app.v_model.get() == "krea2" and app.v_mode.get() == "txt2img" and app._last_model == "krea2"
    app._apply_refresh(det(full()))
    assert app.v_model.get() == "krea2" and app.start_state() == ""

    # next start, but the last model has lost its files: no tab is chosen, not a broken one; it stays that way
    app = make_app()
    broken = inventory.Inventory(lists_without(vae="qwen_image_vae.safetensors"), NODES)
    app._apply_refresh(det(broken))
    assert app.v_model.get() == "" and app.v_workflow.get() == gui.BUILTIN and app._last_model == ""
    assert "Krea 2 Turbo is not available" in app.v_status.get() and app.start_state() == "choose"
    app._apply_refresh(refresh)                         # the workflow list is read again: nothing picks the model up again
    assert app.v_model.get() == ""
    app._apply_refresh(det(full()))
    assert app.v_model.get() == ""

    # later in the session a reading that misses a file does not take the tab away from the user
    app.v_model.set("flux3")
    app._on_model()
    app._apply_refresh(det(inventory.Inventory(lists_without(unet="flux3-image-klein-int8-convrot.safetensors"), NODES)))
    assert app.v_model.get() == "flux3"


class Seen:
    """Stands in for a widget and only remembers whether it is packed (the Tk stub does not lay anything out)."""

    def __init__(self):
        self.on = False
        self.fit = 0

    def pack(self, *a, **k):
        self.on = True

    def pack_forget(self):
        self.on = False


def test_empty_view():
    det = lambda inv: {"_detect": True, "_inv": inv}      # noqa: E731
    cfgmod.save_state({})
    app = make_app()
    shown = {n: Seen() for n in ("f_tabs", "lbl_empty", "f_scrollbox", "lbl_conn", "b_refresh")}
    for n, w in shown.items():
        setattr(app, n, w)
    for n in ("lbl_conn", "b_refresh"):
        shown[n].on = True                                    # the footer starts packed (gui.py)
    on = lambda: {n for n, w in shown.items() if w.on}      # noqa: E731
    all_foot = {"lbl_conn", "b_refresh"}      # "Reset page" is in the hamburger menu since 16.11.

    app._apply_start_state()
    assert on() == {"f_tabs", "lbl_empty"} | all_foot and app.v_empty.get() == "Choose a model"       # tabs + one sentence + footer, no body
    # the probe before the window found no ComfyUI: the sentence is right at once, before the reading has failed (user 22.11.)
    app._comfy_up = False
    assert app.start_state() == "no_comfy"
    app._comfy_up = None
    assert app.start_state() == "choose"
    # ComfyUI could not be read (not running): tabs + its own sentence + footer with Refresh (user 22.11., choice A)
    app._apply_refresh({"_detect": True, "_inv": None, "_inv_error": "No connection to ComfyUI"})
    assert app.start_state() == "no_comfy" and on() == {"f_tabs", "lbl_empty"} | all_foot
    assert app.v_empty.get() == "ComfyUI is not running. Start it, then press Refresh."
    app._apply_refresh(det(inventory.Inventory({})))
    assert on() == {"lbl_empty"} and app.v_empty.get() == "Link your models in the settings"          # nothing linked: sentence + gear only
    app._apply_refresh(det(inventory.Inventory(td.full_lists(), NODES)))
    assert on() == {"f_tabs", "lbl_empty"} | all_foot and app.v_empty.get() == "Choose a model"       # ComfyUI back: the normal sentence
    app._apply_refresh({"_detect": True, "_inv": None, "_inv_error": "No connection to ComfyUI"})
    app.v_model.set("flux3")
    assert app.start_state() == ""                                # a chosen model is never hidden behind it
    app.v_model.set("")
    app._apply_refresh(det(inventory.Inventory(td.full_lists(), NODES)))
    app.v_model.set("flux3")
    app._on_model()
    assert on() == {"f_tabs", "f_scrollbox"} | all_foot and app.v_empty.get() == ""
    app.v_model.set("")
    app.v_workflow.set("some-own-workflow.json")                  # a workflow of your own is not an empty state
    assert app.start_state() == ""

    # Generate in an empty state does nothing but say so
    called = []
    gui.RunMixin.generate = lambda self: called.append(1)
    app.v_workflow.set(gui.BUILTIN)
    assert app.start_state() == "choose"
    app.generate()
    assert called == [] and app.v_status.get() == "Choose a model first."
    print("ok empty view")


def test_other_settings():
    """Tab "Other settings" (user 1.11.): "Show all hidden models" and "Reset all modes to default settings"."""
    cfgmod.save_state({})
    app = make_app()
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(td.full_lists(), NODES)})
    cfgmod.set_setting("hidden_tabs", None)
    app._show_hidden_models()
    assert "No model is hidden" in app.v_status.get()
    cfgmod.set_tab_hidden("fibo", True)
    cfgmod.set_tab_hidden("qwen", True)
    app._show_hidden_models()
    assert cfgmod.hidden_tabs() == set() and "2 hidden models shown again" in app.v_status.get(), app.v_status.get()

    cfgmod.set_setting("saved_pages", None)
    app._reset_all_modes()
    assert "No page has saved settings" in app.v_status.get()
    cfgmod.set_saved_page("flux3", "txt2img", {"steps": 5})
    cfgmod.set_saved_page("fibo", "edit", {"steps": 7})
    saved_ask = ui_settings.messagebox.askyesno
    ui_settings.messagebox.askyesno = lambda *a, **k: False            # "No": everything stays
    app._reset_all_modes()
    assert cfgmod.saved_page("flux3", "txt2img") == {"steps": 5}
    ui_settings.messagebox.askyesno = lambda *a, **k: True
    try:
        app._reset_all_modes()
    finally:
        ui_settings.messagebox.askyesno = saved_ask
    assert cfgmod.saved_page("flux3", "txt2img") == {} and cfgmod.saved_page("fibo", "edit") == {}
    assert "standard settings" in app.v_status.get()

    # Interface scale (Linux; uiscale.py): the choice is saved as a factor, "Auto" forgets it, the row says when it counts
    class _Var:
        def __init__(self, v): self.v = v
        def get(self): return self.v
    class _Lbl:
        text = ""
        def configure(self, **k): self.text = k.get("text", self.text)
    app.lbl_ui_scale = _Lbl()
    cfgmod.set_setting("ui_scale", None)
    app.v_ui_scale = _Var("150 %")
    app._ui_scale_pick()
    assert cfgmod.get_setting("ui_scale") == 1.5 and "next time" in app.lbl_ui_scale.text
    app.v_ui_scale = _Var("Auto")
    app._ui_scale_pick()
    assert cfgmod.get_setting("ui_scale") is None
    assert ui_settings.SettingsMixin.UI_SCALE_CHOICES[0] == "Auto" and "150 %" in ui_settings.SettingsMixin.UI_SCALE_CHOICES


def test_page_layout_and_stop():
    """Each model page: the files the standard settings need first ("Required"), then the extra-feature files under "Optional"
    (user 2.11.; short names 19.11.); a "Stop downloads" row ends every page; "Download missing files" leaves out what is loaded already."""
    app = make_app()
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(td.full_lists(), NODES)})
    rows = app._settings_rows()
    heads = [r[1] for r in rows if r[0] == "head"]
    # SDXL shows its checkpoint rows under "Checkpoints" instead (SX4, 3.12.)
    assert heads.count(ui_settings.REQUIRED_HEAD) == len(models.MODELS) - 1 and ui_settings.REQUIRED_HEAD == "Required"
    assert heads.count(ui_settings.CHECKPOINTS_HEAD) == 1
    assert ui_settings.OPTIONAL_HEAD == "Optional" and not any(r[0] in ("sep", "intro", "enable", "line") for r in rows)
    opt = [h for h in heads if h.startswith(ui_settings.OPTIONAL_HEAD)]
    assert opt and all(h == ui_settings.OPTIONAL_HEAD for h in opt), opt        # no "(what for)" in the heading (user 16.11.)
    # what for stands after each extra file instead, per model (user 16.11.); every such file has its phrase
    for r in app.inv.rows():
        for f, _fd, lv in r["files"]:
            if lv != "required":
                assert manifest.FEATURE_USE_BY_MODEL.get(r["key"], {}).get(f.name), (r["key"], f.name)
    feats = [r[1]["feature"] for r in rows if r[0] == "file" and r[1].get("feature")]
    assert "Turbo LoRA" in feats and any(x.endswith("Sketch to image, Scribble on photo, Scribble with reference") for x in feats), feats
    assert manifest.feature_use("qwen", "qwen3.5_9b_w4a8_gptq.safetensors").endswith("Sketch to image, Scribble on photo, Scribble with reference")   # its Sketch writer (16.11. evening)
    assert not manifest.feature_use("qwen", "qwen3.5_9b_flux3_prompt_upsampler_w4a8.safetensors")
    src = (Path(__file__).resolve().parent.parent / "pccomfy" / "ui_settings.py").read_text(encoding="utf-8")
    assert 'f.get("feature")' in src and 'padx=(0, 6), anchor="n", width=2)' in src      # what for after the kind; tick on the first line
    i = rows.index(("head", opt[0]))
    assert rows[i - 1][0] in ("file", "gguf", "node")                    # no line between needed and optional any more (user 19.11.)
    stops = [r for r in rows if r[0] == "stop"]
    assert len(stops) == len(models.MODELS) + 1 and rows[-1][0] == "stop"       # one per model page and one for "Additional"
    # within a model page every file before the optional heading is required, every one after it is not
    flux = [r for r in rows if r[0] == "file"]
    assert not any("optional, not used" in str(r) for r in rows)
    # a file loaded in this session (ComfyUI lists it only after a restart) is no longer counted as missing
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists_without(vae="qwen_image_vae.safetensors"), NODES)})
    before = next((r[2] for r in app._settings_rows() if r[0] == "download" and r[1] == "krea2"), None)
    assert before and before["count"] >= 1
    app._dl_restart.add("qwen_image_vae.safetensors")
    after = next((r[2] for r in app._settings_rows() if r[0] == "download" and r[1] == "krea2"), None)
    assert after is None or after["count"] == before["count"] - 1, (before, after)
    # no notes of models.json in the file rows (licence 2.11., all of them 16.11. evening); "your file" whenever ComfyUI's file is not the expected one by name, folder included (user 7.11.)
    q = manifest.FILES["qwen_image_2.1_int8_convrot.safetensors"]
    assert q.note.startswith("licence")
    assert all("note" not in app._file_data(f, None, "required") for f in manifest.FILES.values())
    assert app._is_other_file(q, "flux/" + q.name) and app._is_other_file(q, "Qwen\\" + q.name)      # the same file name in a sub-folder is shown (7.11.)
    assert not app._is_other_file(q, q.name.upper()) and not app._is_other_file(q, q.name)             # only case / slash do not count
    assert app._is_other_file(q, "my_qwen.safetensors")
    v = manifest.FILES["flux2-vae.safetensors"]
    assert app._is_other_file(v, "Flux 2\flux2-vae.safetensors")                                         # other kinds: as before
    assert ui_settings.NOT_ALL_WEIGHTS.format(name="Qwen Image 2.1") == "Files for the standard settings of Qwen Image 2.1 are missing."
    # "Stop downloads" cancels only the running ones of its page
    ev = {}
    app._dl["a.safetensors"] = {"cancel": type("E", (), {"set": lambda self: ev.setdefault("a", True)})()}
    app.download_cancel_all(["a.safetensors", "b.safetensors"])
    assert ev == {"a": True}


def main():
    # the footer row: the refresh arrow, the clock and the hamburger in one frame ("Reset page" is in the hamburger menu, 16.11.)
    made = []

    class RecBtn(t.Widget):
        def __init__(self, master=None, **k):
            super().__init__(master, **k)
            self.master = master
            self.text = k.get("text")
            self.image = k.get("image")
            made.append(self)

    plain = t.ttk.Button
    t.ttk.Button = RecBtn
    probe = gui.App(cfgmod.load())
    t.ttk.Button = plain
    # the gear sits in the header at 120 % of its old size; the clock and the hamburger (Save image, Copy canvas) moved to the footer at 90 % of the small icon (user 4.11.)
    assert probe.b_gear.master is probe.f_header and probe.b_gear.image == probe._icon("gear", px=ui_settings.GEAR_HEAD_PX)
    assert ui_settings.GEAR_HEAD_PX == 14 == round(1.2 * ui_settings.GEAR_PX) and gui_theme.FOOT_BTN_PX == 15 == round(0.9 * gui_theme.SMALL_ICON_PX)
    foot = [b.master for b in made if b.image == probe._icon("refresh", px=ui_settings.GEAR_PX)]
    assert len(foot) == 1 and not hasattr(probe, "b_reset") and not any(b.text == "Reset page" for b in made)
    assert probe.b_queue.master is foot[0] and probe.b_menu.master is foot[0] and not hasattr(probe, "b_copy_canvas")
    # the queue where the clock was, the menu as three dots (user 24.11. evening)
    assert probe.b_queue.image == probe._icon("list", px=gui_theme.FOOT_BTN_PX) and probe.b_menu.image == probe._icon("dots", px=gui_theme.FOOT_BTN_PX)
    # flat like the trash button (no dark button background; the bin sits in the prompt field since 10.11. evening, on the
    # field's colour) and about 60 % of the other icons (user 28.10.)
    assert probe.b_gear["style"] == "Link.TButton" and probe.b_clear["style"] == "Link.TButton" and ui_settings.GEAR_PX == 12 == round(0.6 * gui_theme.ICON_PX)
    # Refresh = a flat circle arrow in the gear's size (option A, user 29.10.)
    assert probe.b_refresh.image == probe._icon("refresh", px=ui_settings.GEAR_PX) and probe.b_refresh.text is None
    assert probe.b_refresh["style"] == "Link.TButton"
    # the prompt field scrolls with the thin bar, shown by itself only while the text is longer than the field (29.10.)
    assert isinstance(probe.sb_prompt, gui.ThinScrollbar) and probe.sb_prompt.auto and probe.sb_prompt.canvas is probe.t_prompt
    del probe

    app = make_app()

    # the hooks: SettingsMixin first, a gear button (the chips have no tooltips, user 11.11.)
    assert gui.App.__mro__[1].__name__ == "SettingsMixin"
    assert app.b_gear is not None and not hasattr(app, "tt_tabs")
    assert app.inv is None
    app.v_model.set("flux3")
    app.v_mode.set("edit")
    app._on_model()
    assert app.v_model.get() == "flux3" and app._last_model == "flux3"
    assert all(app.rb_modes[k]["state"] == "normal" for k in models.FLUX3.modes)    # functions are never greyed
    assert [k for k, rb in app.rb_tabs.items() if not rb.dim] == [m.key for m in models.MODELS if "edit" in m.modes]   # models that cannot edit are

    # a full install: nothing is grey
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(td.full_lists(), NODES)})
    assert not any(rb.missing for rb in app.rb_tabs.values())
    assert app.comfy.name_fixer is not None
    assert app._preflight() == []

    # the Restore LoRA missing: one function lacks the files of its standard settings, so the whole model is locked (red chip
    # for every function, user 30.10.)
    inv = inventory.Inventory(lists_without(lora="Flux 3__flux-3-image-klein-restore.safetensors"), NODES)
    app._apply_refresh({"_detect": True, "_inv": inv})
    assert app.rb_tabs["flux3"].missing and inv.tab_status("flux3").state == "missing"
    assert app.rb_modes["upscale"]["state"] == "normal" and app.rb_modes["edit"]["state"] == "normal"
    app.v_mode.set("upscale"); app._update_mode_radios()
    assert app.rb_tabs["flux3"].missing and app.rb_tabs["qwen"]["state"] == "normal"      # Qwen can upscale too (2.11.)
    app.v_mode.set("edit"); app._update_mode_radios()
    app._update_mode_radios()          # called again (a tab switch does that): the chip stays red
    assert app.rb_tabs["flux3"].missing

    # Krea 2's VAE missing: the tab is grey; the Flux 3 tab is still the selected one
    inv = inventory.Inventory(lists_without(vae="qwen_image_vae.safetensors"), NODES)
    app._apply_refresh({"_detect": True, "_inv": inv})
    assert app.rb_tabs["krea2"].missing and not app.rb_tabs["flux3"].missing
    assert app.rb_modes["upscale"]["state"] == "normal"            # the SeedVR2 problem is gone with the new reading

    # a click on the grey tab opens the settings instead of switching
    app.v_model.set("krea2")
    app._on_model()
    assert app.v_model.get() == "flux3" and app._last_model == "flux3"
    assert app._settings_win is None and "gear" in app.v_status.get()
    app.open_settings(focus="krea2")                                 # the gear shows what is missing
    assert app._settings_win is not None and app._settings_focus == "krea2"
    text = rows_text(app)
    assert "files linked" not in text and "Credits" not in text and "Krea 2 Turbo  not ready  \u25C0" in text
    assert "intro" not in {r[0] for r in app._settings_rows()}          # no explaining paragraph on top (user 19.11.)
    src = (Path(__file__).resolve().parent.parent / "pccomfy" / "ui_settings.py").read_text(encoding="utf-8")
    assert 'text="Credits"' not in src and "t_credits" not in src          # no Credits tab (user 16.11.: absolute minimum)
    assert "\u2717 /vae/qwen_image_vae.safetensors" in text          # the path with its folder (user 30.10.)
    assert "\u2713 /loras/Flux 3/flux-3-image-klein-restore.safetensors" in text
    assert app._settings_width() == app._px(ui_settings.SETTINGS_W)        # wider at first; the height follows the page (user 3.12.)
    assert not hasattr(app, "lbl_set_dot")                 # no ComfyUI dot in the settings window (the footer has it)
    app._settings_close()
    assert app._settings_win is None

    # the preflight stops the run with one clear line; the model is not Flux 3 any more
    called = []
    gui.RunMixin.generate = lambda self: called.append(self.v_model.get())
    app.v_model.set("krea2")
    app._last_model = "krea2"
    app.v_mode.set("txt2img")
    app.comfy = td.FakeComfy(lists_without(vae="qwen_image_vae.safetensors"))
    app._comfy_up, app._reread_at = True, None     # ComfyUI is on (an earlier step left the dot off: the preflight then never reads, 07497e7b)
    app.generate()
    assert called == [] and app.v_status.get().startswith("Krea 2 Turbo: missing: qwen_image_vae.safetensors -> ComfyUI\\models\\vae"), app.v_status.get()
    assert "Restart ComfyUI" in app.v_status.get()

    # the cached reading is old: the file was copied and ComfyUI restarted. One fresh look lets the run through
    app.comfy = td.FakeComfy(td.full_lists())
    app.generate()
    assert called == [], called                          # within PREFLIGHT_REREAD_S of the last look: no new question (P4)
    app._reread_at -= app.PREFLIGHT_REREAD_S             # 10 s later
    app.generate()
    assert called == ["krea2"] and not app.rb_tabs["krea2"].missing and app.inv.tab_status("krea2").state == "ready"

    # a workflow of your own (no tab) and an unreachable ComfyUI never stop a run
    app.v_model.set("")
    app.generate()
    assert called == ["krea2", ""]
    app._apply_refresh({"_detect": True, "_inv": None, "_inv_error": "No connection to ComfyUI"})
    assert app.inv is None and app.comfy.name_fixer is None and not any(rb.missing for rb in app.rb_tabs.values())
    app.v_model.set("krea2")
    app.generate()
    assert called == ["krea2", "", "krea2"]
    app.open_settings()
    text = rows_text(app)
    assert "ComfyUI could not be read." in text and "No connection to ComfyUI" in text
    # the settings window moves with the plugin (user 7.11.): by the distance the plugin moved; a minimised plugin (-32000) changes nothing
    win = app._settings_win
    moves = []
    win.winfo_x, win.winfo_y, win.geometry = (lambda: 500), (lambda: 40), (lambda spec=None: moves.append(spec) or "")
    app._set_anchor = (100, 50)
    app._root_xy = lambda: (130, 45)
    app._settings_follow()
    assert moves == ["+530+35"] and app._set_anchor == (130, 45)
    app._settings_follow()
    assert moves == ["+530+35"]
    app._root_xy = lambda: (-32000, -32000)
    app._settings_follow()
    assert moves == ["+530+35"] and app._set_anchor == (130, 45)
    del app._root_xy
    app._settings_close()
    # the gear toggles: a click opens the window, the next one closes it (user 28.10.)
    assert app.b_gear["command"] == app.toggle_settings and app._settings_win is None
    app.toggle_settings()
    win = app._settings_win
    assert win is not None
    closed = []
    win.destroy = lambda: closed.append(True)
    win.winfo_exists = lambda: 1
    win.winfo_width, win.winfo_height = (lambda: 900), (lambda: 640)     # the size you gave it ...
    app.toggle_settings()
    assert closed == [True] and app._settings_win is None
    assert cfgmod.get_setting(ui_settings.SET_WIDTH_KEY) == 900 and app._settings_width() == 900   # ... comes back, only the width (3.12.)
    assert cfgmod.get_setting("settings_size3") is None                  # no height is kept any more
    cfgmod.set_setting(ui_settings.SET_WIDTH_KEY, None)                   # the old key (width, height) of before: its width only
    cfgmod.set_setting("settings_size3", [700, 1400])
    assert app._settings_width() == 700
    cfgmod.set_setting("settings_size3", None)
    cfgmod.set_setting(ui_settings.SET_WIDTH_KEY, 900)
    app.toggle_settings()
    assert app._settings_win is not None and app._settings_win is not win
    app._settings_close()

    # the rows: a missing file has its download link and size, a missing node names its pack
    inv = inventory.Inventory(lists_without(unet="seedvr2_3b_int8_convrot.safetensors"), {"SomethingElse"})
    app._apply_refresh({"_detect": True, "_inv": inv})
    seed = next(d for d in file_rows(app) if d["name"] == "seedvr2_3b_int8_convrot.safetensors")
    assert seed["url"] == manifest.FILES[seed["name"]].url and seed["size"] == "3.5 GB" and seed["path"] == "/diffusion_models/" + seed["name"]
    nodes = [row for row in app._settings_rows() if row[0] == "node"]
    assert not any(n[1].startswith("AUSBOSS_NODES_") for n in nodes)          # Flux 3 Upscale needs no AusBoss nodes any more (2.11.)
    # BiRefNet and the preview decoders stand once, on the page "Cut out & Preview", with what they are for (user 30.10.)
    extra = {d["name"]: d for d in file_rows(app) if d.get("use")}
    assert set(extra) == {n for n, f in manifest.FILES.items() if f.kind in ("bg_removal", "preview", "checkpoint")} | {"rmbg3_int8_convrot.safetensors"}, set(extra)   # + RMBG-3.0 (a diffusion model, 30.11.)
    assert extra["sam3.1_multiplex_fp16.safetensors"]["use"] == "Cut out window, select by click"   # SAM 3, 25.11.
    # the scissors work with every model: the two cut-out files name no models (user 6.11.)
    assert extra["birefnet.safetensors"]["use"] == "Cut out window, and Cut out in the reference slots of Multi image edit"
    assert extra["rmbg-2.0.safetensors"]["use"] == "Cut out window"
    assert extra["taef2_decoder.pth"]["use"] == "Live preview in Flux 3, Flux 2, Fibo, MOSS"
    assert sum(d["name"] == "taef2_decoder.pth" for d in file_rows(app)) == 1          # not again under each model
    assert ui_settings.ADDITIONAL_HEAD in rows_text(app) and ui_settings.ADDITIONAL_HEAD == "Cut out"
    heads = [r[1] for r in app._settings_rows() if r[0] == "head"]
    assert heads[-2:] == [ui_settings.ADDITIONAL_HEAD, ui_settings.PREVIEW_HEAD], heads      # Cut out, then Live preview (user 30.11.)
    joined = rows_text(app)
    assert "optional" in joined and "(as " not in joined
    assert not hasattr(manifest, "CONTRIBUTORS") and not hasattr(app, "_credits_segments")          # no credits (user 16.11.)

    # Live preview: off and greyed out while the model's preview decoder is missing, on again once it is there (user 30.10.)
    app.v_model.set("flux3")
    app._last_model = "flux3"
    app._on_model()
    assert app.v_live.get() is True and app.cb_live["state"] == "normal"
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists_without(preview="taef2_decoder.pth"), NODES)})
    assert app.v_live.get() is False and app.cb_live["state"] == "disabled" and "taef2_decoder.pth" in app.tt_live.text
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(td.full_lists(), NODES)})
    assert app.v_live.get() is True and app.cb_live["state"] == "normal" and app.tt_live.text == gui.LIVE_TIP

    # link a file of another name: the tab turns ready at once and graphs get the real name
    lists = td.full_lists()
    lists["vae"].remove("flux2-vae.safetensors")
    lists["vae"].append("my_vae.safetensors")
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists, NODES)})
    assert app.rb_tabs["flux3"].missing and app.rb_tabs["fibo"].missing
    app.open_settings()
    # the chain next to every file (found or missing) lists the other files of its kind, the most similar name first
    cands = app._link_candidates("flux2-vae.safetensors")
    assert "my_vae.safetensors" in cands and "flux3-image-klein-int8-convrot.safetensors" not in cands
    assert "flux2-vae.safetensors" not in cands and cands[0] == "flux2-vae_small.safetensors", cands     # the nearest name first
    assert "qwen_image_vae.safetensors" in cands and "qwen_image_vae.safetensors" not in app._link_candidates("qwen_image_vae.safetensors")
    assert app._link_candidates("no-such-file") == []
    app._link_models("flux2-vae.safetensors", "my_vae.safetensors")       # one click on an entry links at once
    def usable(label):                                    # an entry of the menu "⋯" (user 19.11., K2) can be used now
        if label == "Undo":                               # Undo is the button over the page since 21.11.
            return bool(app._map_undo)
        return next(e[2] for e in app._links_menu_entries() if e and e[0] == label)
    assert cfgmod.model_map() == {"flux2-vae.safetensors": "my_vae.safetensors"} and usable("Undo")
    app._link_undo()                                      # Undo: back to no link
    assert cfgmod.model_map() == {} and not usable("Undo")
    app._link_models("flux2-vae.safetensors", "my_vae.safetensors")
    app._link_reset()                                     # Reset: the links of the start (none here)
    assert cfgmod.model_map() == {} and not usable("Reset to startup") and not usable("Reset to default models")
    assert not usable("Undo")                             # Undo takes back relinks only, not the reset
    assert app._link_resets() == {"startup": False, "default": False}     # no link: nothing to reset to the default models
    app._link_models("flux2-vae.safetensors", "my_vae.safetensors")
    assert app._link_resets()["default"] and usable("Reset to default models")      # both resets in the menu "⋯" (user 19.11.)
    app._link_default()                                   # Reset to default models: all links gone, Undo brings them back
    assert cfgmod.model_map() == {} and not app._link_resets()["default"] and usable("Undo")
    app._link_undo()
    assert cfgmod.model_map() == {"flux2-vae.safetensors": "my_vae.safetensors"}
    app._link_default()
    app._link_undo()
    app._link_default()
    app._map_undo.clear()
    # GGUF weights (user 5.11.): under the main model's weights of Krea 2, Flux 2 and Fibo one line with a link to the Hugging Face page
    rows = app._settings_rows()
    pages = [r[1] for r in rows if r[0] == "gguf"]
    assert sorted(pages) == sorted(manifest.GGUF_PAGES.values()), pages
    assert all(u.startswith("https://huggingface.co/") for u in manifest.GGUF_PAGES.values()) and set(manifest.GGUF_PAGES) <= {m.key for m in models.MODELS}
    # the GGUF link has the font of the text round it (9 pt) and the blue of the other links, not the grey 10-pt icon-button look (user 6.11.)
    from pathlib import Path as _P
    assert 'text=GGUF_LINK, style="SetLink.TButton"' in _P(ui_settings.__file__).read_text(encoding="utf-8")
    assert 'configure("SetLink.TButton"' in _P(gui_theme.__file__).read_text(encoding="utf-8")
    for i, r in enumerate(rows):          # the line follows a main model file (kind unet), nothing else
        if r[0] == "gguf":
            assert rows[i - 1][0] == "file" and manifest.FILES[rows[i - 1][1]["name"]].kind == "unet", rows[i - 1]
    app._link_models("flux2-vae.safetensors", "my_vae.safetensors")
    assert cfgmod.model_map() == {"flux2-vae.safetensors": "my_vae.safetensors"}
    assert "/vae/flux2-vae.safetensors  (your file: my_vae.safetensors)" in rows_text(app)
    assert not app.rb_tabs["flux3"].missing and app.inv.tab_status("flux3").state == "ready"
    g = {"1": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}}}
    app.comfy.name_fixer(g)
    assert g["1"]["inputs"]["vae_name"] == "my_vae.safetensors"
    # the top row counts the links; the file's own field shows it in blue ("linked"), no list on top any more (user 19.11.)
    assert "/vae/flux2-vae.safetensors  (your file: my_vae.safetensors)  linked" in rows_text(app)
    assert app._settings_rows()[0] == ("links", 1) and not any("extra_model_paths" in str(r) for r in app._settings_rows())
    assert ("head", "Relinked models:") not in app._settings_rows() and not hasattr(ui_settings, "RELINKED_HEAD")
    app._link_models("flux2-vae.safetensors", "")         # the arrow in the field, or "Use the expected file again" in the list
    assert app._settings_rows()[0] == ("links", 0)
    assert cfgmod.model_map() == {} and app.rb_tabs["flux3"].missing
    app._settings_close()

    # the settings window is an owned window of the bridge window (hidden / minimised / closed with it), never "always on top"
    class RecWin(t.Widget):
        calls = []

        def attributes(self, *a, **k):
            RecWin.calls.append(a)

    class FakeApi:
        owners = {}

        def toplevel(self, w):
            return id(w) % 100000 + 1

        def owner_of(self, hwnd):
            return FakeApi.owners.get(hwnd, 0)

        def set_owner(self, hwnd, owner):
            FakeApi.owners[hwnd] = owner

    saved = (t.tk.Toplevel, gui.winlink.available, gui.winlink.Win32Api)
    t.tk.Toplevel, gui.winlink.available, gui.winlink.Win32Api = RecWin, (lambda: True), FakeApi
    try:
        app._settings_win = None
        app.open_settings()
        assert not any("-topmost" in c for c in RecWin.calls), RecWin.calls
        assert FakeApi.owners == {FakeApi().toplevel(app._settings_win): FakeApi().toplevel(app.root)}, FakeApi.owners
        app._settings_close()
        gui.winlink.available = lambda: False          # not Windows: nothing is owned, nothing breaks
        FakeApi.owners.clear()
        app.open_settings()
        assert FakeApi.owners == {}
        app._settings_close()
    finally:
        t.tk.Toplevel, gui.winlink.available, gui.winlink.Win32Api = saved

    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists_without(vae="qwen_image_vae.safetensors"), NODES)})
    app._apply_refresh({"_detect": True, "_inv": None, "_inv_error": "x"})

    # a normal PhotoCraft/ComfyUI refresh still goes through the old path
    app._apply_refresh({"comfy": True})
    assert app.v_conn.get() == "ComfyUI connected" and app.lbl_dot.cget("style") == "ConnOk.TLabel"
    app._apply_refresh({"comfy": False})
    assert app.v_conn.get() == "ComfyUI not connected" and app.lbl_dot.cget("style") == "ConnBad.TLabel"
    # the watcher (every 5 s): a ComfyUI that goes away turns the dot red, one that comes back green and is read again
    reads = []
    app.refresh = lambda: reads.append(1)
    app._comfy_alive(app.comfy.url, True)
    assert app.v_conn.get() == "ComfyUI not connected" and reads == [1]        # the refresh before it failed: ComfyUI is back, so everything is read again
    app._apply_refresh({"comfy": True})                                         # ... and only the read makes the dot green
    assert app.lbl_dot.cget("style") == "ConnOk.TLabel"
    for _ in range(3):                                                           # red only after 3 misses in a row (tests/test_comfy_dot_grace.py)
        app._comfy_alive(app.comfy.url, False)
    assert app.v_conn.get() == "ComfyUI not connected" and app.lbl_dot.cget("style") == "ConnBad.TLabel"
    app._comfy_alive(app.comfy.url, True)                                        # back: red and "connecting" until it is read again
    assert app.v_conn.get() == "ComfyUI connecting …" and app.lbl_dot.cget("style") == "ConnBad.TLabel" and reads == [1, 1]
    app._apply_refresh({"comfy": True})
    assert app.v_conn.get() == "ComfyUI connected" and app.lbl_dot.cget("style") == "ConnOk.TLabel"
    app._comfy_alive("http://other:1", False)                                   # an answer for an old address is ignored
    assert app.lbl_dot.cget("style") == "ConnOk.TLabel"
    # without a window link (Linux) the window closes with PhotoCraft: seen once, then gone twice in a row (not before it was seen)
    quits = []
    app._quit = lambda ask=True: quits.append(1)
    app.v_top.set(True)
    app._pc_seen, app._pc_gone = False, 0
    app._photocraft_alive(False)
    app._photocraft_alive(False)
    assert quits == [] and not app._pc_seen
    app._photocraft_alive(True)
    app._photocraft_alive(False)
    assert quits == [] and app._pc_gone == 1
    app._photocraft_alive(True)                                                 # one missed answer is forgiven
    app._photocraft_alive(False)
    assert quits == [] and app._pc_gone == 1
    app._photocraft_alive(False)
    assert quits == [1]
    # the start ping counts as "seen": PhotoCraft closed in the first 5 s (before the first probe) still closes the window
    import queue, time
    app.events = queue.Queue()
    app.pc = type("PC", (), {"close": lambda s: None, "ping": lambda s: True})()
    if not gui.winlink.available():
        type(app).refresh(app)                       # app.refresh is a stub above
        t0 = time.time()
        got = []
        while time.time() - t0 < 5 and ("pc-alive", True) not in got:
            try:
                got.append(app.events.get(timeout=0.2))
            except queue.Empty:
                pass
        assert ("pc-alive", True) in got, got
    app.v_top.set(False)                                                        # "stay on top" off: the window is free and stays
    app._pc_gone = 0
    app._photocraft_alive(False)
    app._photocraft_alive(False)
    assert quits == [1]
    test_start_state()
    test_empty_view()
    test_other_settings()
    test_page_layout_and_stop()
    print("ok")


if __name__ == "__main__":
    main()
