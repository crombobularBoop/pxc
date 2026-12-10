# tags: pick, window
"""The Cut out window (gui_pick.py; Pick object 25.11., one window with the tabs 30.11.): the footer button and the SAM 3 tab (grey without the SAM 3 file, without the SAM 3
node, during a run), the window's clicks (left adds, right takes away, only new detections go to SAM 3), Find, Undo point,
Clear, the empty-click message, "Use as selection" and "Create layer with mask" (user 30.11.). Against the stubbed Tk and a fake bridge.

    python tests/test_pick_window.py
"""
import re
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (the Tk stub, before pccomfy)
from PIL import Image, ImageDraw  # noqa: E402
from pccomfy import gui_pick, inventory, manifest, sampick, workflows  # noqa: E402

gui = t.gui
W, H = 200, 100


class FakeBridge:
    """pick_open gives a grey picture; a point selects a 20 px square around itself, a point at x < 10 nothing, a word the left half."""
    def __init__(self):
        self.opened, self.asked, self.used, self.closed = [], [], [], 0
        self.layered, self.cut, self.soft = [], [], []

    def pick_open(self, ckpt):
        self.opened.append(ckpt)
        return {"image": Image.new("RGB", (W, H), (90, 90, 90)), "region": None, "selection": False}

    def pick_masks(self, items):
        self.asked.append(list(items))
        out = {}
        for it in items:
            m = Image.new("L", (W, H), 0)
            if it[0] == "pt" and it[1] >= 10:
                ImageDraw.Draw(m).rectangle((it[1] - 10, it[2] - 10, it[1] + 10, it[2] + 10), fill=255)
            elif it[0] == "text":
                ImageDraw.Draw(m).rectangle((0, 0, W // 2, H), fill=255)
            out[it] = m
        return out

    def pick_cutout(self, key, note="", hard=False):
        self.cut.append((key, note, hard))
        m = Image.new("L", (W * 2, H * 2), 0)          # the full size of the area: twice the window's picture
        ImageDraw.Draw(m).rectangle((W, 0, W * 2, H * 2), fill=200 if key == "rmbg3" else 255)    # the right half
        return m

    def pick_use(self, mask, soft=False):
        self.soft.append(soft)
        self.used.append(mask.copy())
        return "Object selected in PhotoCraft."

    def pick_layer(self, mask, soft=False):
        self.soft.append(soft)
        self.layered.append(mask.copy())
        return "New layer with the picked object's mask."

    def pick_close(self):
        self.closed += 1


def settle(app, timeout=5.0):
    """Let the worker threads finish and hand their results to the window (the stub has no event loop)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if app.worker is not None:
            app.worker.join(timeout)
        app._pick_poll()
        if not getattr(app, "_pk_busy", False) and app._pk_q.empty():
            return
        time.sleep(0.01)
    raise SystemExit("the pick window did not settle")


def click(app, x, y, add=True):
    ox, oy = app._pick_offset()
    app._pick_click(types.SimpleNamespace(x=ox + x * app._pk_scale, y=oy + y * app._pk_scale), add)


def button_checks(app):
    """The Cut out button (user 30.11.): grey only when no tab can be used, or during a run; the SAM 3 tab follows its
    file (the int8 file counts) and node."""
    full = {k: [] for k in inventory.LIST_KINDS}
    nodes = {sampick.SAM3_NODE}
    app._running = False
    app.inv = None                                                       # not read yet: the click tries
    app._update_cut_button()
    assert app.b_cut.cget("state") == "normal" and app.tt_cut.text == gui.CUTOUT_TIP
    assert app._cut_tabs_ok() == list(workflows.CUT_TABS)
    app.inv = inventory.Inventory(full, nodes)                           # no file at all
    app._update_cut_button()
    assert app.b_cut.cget("state") == "disabled" and gui.CUTOUT_MISSING in app.tt_cut.text
    assert app._cut_tab_reason("sam3") == gui.PICK_MISSING
    said = []
    real_status, app._status = app._status, lambda msg, **k: said.append(msg)
    app.open_pick()
    assert said == [gui.CUTOUT_MISSING] and getattr(app, "_pick_win", None) is None
    app.inv = inventory.Inventory({**full, "checkpoint": ["sam3.1_multiplex_int8_convrot_selective_fp16clip_fp32source.safetensors"]},
                                  nodes)                                 # the int8 file counts (alias)
    app._update_cut_button()
    assert app.b_cut.cget("state") == "normal" and app._pick_ckpt().startswith("sam3.1_multiplex_int8")
    assert app._cut_tabs_ok() == ["sam3"]
    app.inv = inventory.Inventory({**full, "checkpoint": [sampick.SAM3_FILE]}, set())     # an old ComfyUI without SAM 3
    app._update_cut_button()
    assert app.b_cut.cget("state") == "disabled" and app._cut_tab_reason("sam3") == gui.PICK_NO_NODE
    app.inv = inventory.Inventory({**full, "checkpoint": [sampick.SAM3_FILE]}, nodes)
    app._running = True                                                  # a run is on (choice 2A)
    app._update_cut_button()
    assert app.b_cut.cget("state") == "disabled" and gui.CUT_NOT_IN_RUN in app.tt_cut.text
    said.clear()
    app.open_pick()
    assert said == [gui.CUT_NOT_IN_RUN] and getattr(app, "_pick_win", None) is None
    app._running = False
    app._update_cut_button()
    assert app.b_cut.cget("state") == "normal" and app._pick_ckpt() == sampick.SAM3_FILE
    app._status = real_status
    assert manifest.FILES[sampick.SAM3_FILE].kind == "checkpoint"


def tab_checks(app):
    """The tabs (user 30.11.): BiRefNet, RMBG-2.0, SAM 3, RMBG-3.0; the first usable one opens and computes at once; a
    background remover's soft mask (at the area's full size) goes to the bridge with soft=True; nothing computes by
    itself (user 30.11.), only Compute or Enter; RMBG-3.0 with the note and Hard edge; clicks count only in SAM 3."""
    b = app.bridge = FakeBridge()
    app.inv = None
    app.open_pick()
    settle(app)
    assert list(app.b_cut_tabs) == ["sam3", "birefnet", "rmbg2", "rmbg3"]
    assert [app.b_cut_tabs[k].cget("text") for k in app.b_cut_tabs] == ["SAM 3", "BiRefNet", "RMBG-2.0", "RMBG-3.0"]
    assert app._pk_tab == "birefnet" and b.cut == [] and app.lbl_pick.cget("text") == gui_pick.CUT_READY
    # G28 (user 4.12.): with a PhotoCraft selection the text names it in the sentence, no "The area of your selection." before
    app._pk_selection = True
    app._pick_tab_text()
    assert app.lbl_pick.cget("text") == gui_pick.CUT_READY_SEL and "of your selection" in gui_pick.CUT_READY_SEL
    app._pk_selection = False
    app._pick_tab_text()
    assert app.b_cut_tabs["birefnet"].cget("style") == "SetAccent.TButton"
    # G40 (user 7.12.): BiRefNet has no row on top; Compute is blue at the bottom left; Use as selection is dark until computed
    assert app._pk_tool_frames.get("birefnet") is None and app._pk_tool_frames.get("rmbg2") is None
    assert str(app.b_cut_go.cget("style")) == "SetAccent.TButton" and str(app.b_pick_use.cget("style")) == "SetSmall.TButton"
    assert set(app._pk_bottom) == {"sam3", "rmbg3", "birefnet", "rmbg2"} and app._pk_bottom["birefnet"] is app._pk_bottom["rmbg2"]
    assert app.e_pick_find._pk_placeholder is not None and gui_pick.RMBG3_NOTE_PLACEHOLDER == "Describe what the object is made of"
    # G40 (user 8.12.): Cancel, Create layer with mask, Use as selection in a second row, at the left; the fields in the
    # field colour (the placeholder looked marked on the darker default field). The stubbed Tk keeps no layout: the source.
    import inspect
    build = inspect.getsource(gui_pick.PickWinMixin.open_pick)
    for name in ("b_pick_cancel", "b_pick_layer", "b_pick_use"):
        assert re.search(rf"self\.{name} = ttk\.Button\(row2,", build), name
        assert re.search(rf"self\.{name}\.pack\(side=\"left\"", build), name
    assert build.index("self.b_pick_cancel =") < build.index("self.b_pick_layer =") < build.index("self.b_pick_use =")
    assert 'before=self._pk_btn_row' in inspect.getsource(gui_pick.PickWinMixin._pick_tab)     # the field over the buttons
    assert "focus_get" not in inspect.getsource(gui_pick.PickWinMixin._entry_placeholder)     # shown at once, focus or not
    assert str(app.e_pick_find.cget("style")) == str(app.e_rmbg3_note.cget("style")) == "Field.TEntry"
    assert len(gui_pick.RMBG3_HINT) < 140, len(gui_pick.RMBG3_HINT)
    # G52 (user 9.12.): the hint says plainly what the empty field and the note do
    assert gui_pick.RMBG3_HINT.startswith("Leave the field empty for a quick cut out.") and "see-through" in gui_pick.RMBG3_HINT
    # G50 (user 9.12.): a round arrow beside the title reads the picture again; the tab stays
    assert "self.b_pick_reread = ttk.Button(bar" in build and 'self._icon("refresh"' in build
    reread = inspect.getsource(gui_pick.PickWinMixin._pick_reread)
    assert "self._pk_reread_tab = " in reread and reread.index("self._pick_close()") < reread.index("self.open_pick()")
    assert "_pk_reread_tab" in inspect.getsource(gui_pick.PickWinMixin._pick_show)
    app.b_cut_go.cget("command")()                      # Compute
    settle(app)
    assert b.cut == [("birefnet", "", False)] and str(app.b_pick_use.cget("style")) == "SetAccent.TButton"
    assert app._pk_shown.getpixel((150, 50)) != (90, 90, 90) and app._pk_shown.getpixel((50, 50)) == (90, 90, 90)
    click(app, 50, 50)                                  # no clicks outside SAM 3
    assert app._pk_state.points == [] and len(b.asked) == 0
    app._pick_tab("rmbg2")
    settle(app)
    assert len(b.cut) == 1
    app._pick_use()                                     # Enter without a mask: computes
    settle(app)
    assert b.cut[-1] == ("rmbg2", "", False) and b.used == []
    app._pick_tab("birefnet")                           # computed already: no second job
    settle(app)
    assert len(b.cut) == 2
    assert str(app.cv_pick.cget("cursor")) == ""         # the crosshair only in SAM 3 (window test 30.11.)
    app._pick_tab("rmbg3")                              # RMBG-3.0: the note first, nothing computed yet
    settle(app)
    focused, real = [], app._pick_focus
    app._pick_focus = focused.append                    # a click into "Made of" keeps the keys there (window test 30.11.)
    for w in (app.e_rmbg3_note, app.cv_pick, app.e_pick_find):
        app._pick_press(type("E", (), {"widget": w})())
    # after a change of tab the keys go to the tab's field once more (Enter did nothing, window test 30.11. evening)
    app._pick_tab_refocus("rmbg3", app.e_rmbg3_note)
    app._pick_tab_refocus("birefnet", app.cv_pick)          # another tab is shown by now: nothing
    app._pick_focus = real
    assert focused == [app.e_rmbg3_note, app.cv_pick, app.e_pick_find, app.e_rmbg3_note], focused
    assert gui_pick.PICK_REFOCUS_MS > 0 and "half" not in gui_pick.RMBG3_HARD_TIP
    assert len(b.cut) == 2 and app.lbl_pick.cget("text").endswith(gui_pick.RMBG3_HINT)
    app.v_rmbg3_note.set("  glass  vase ")
    app.v_rmbg3_hard.set(True)
    app._pick_use()                                     # Enter without a mask: computes
    settle(app)
    assert b.cut[-1] == ("rmbg3", "glass vase", True) and b.used == []
    app._pick_tab("sam3")
    assert str(app.cv_pick.cget("cursor")) == "crosshair"
    assert app.lbl_cut_about.cget("text") == gui_pick.CUT_ABOUT["sam3"]   # G6: one line per tab under the picture
    assert set(gui_pick.CUT_ABOUT) == set(gui_pick.CUT_TAB_TEXT)
    assert all(t.startswith(gui_pick.CUT_TAB_TEXT[k] + ":") for k, t in gui_pick.CUT_ABOUT.items())
    click(app, 50, 50)
    settle(app)
    assert app._pk_state.points and b.asked
    app._pick_tab("rmbg3")
    app.b_pick_layer.cget("command")()
    settle(app)
    assert len(b.layered) == 1 and b.soft[-1] is True and b.layered[0].size == (W * 2, H * 2)
    assert b.layered[0].getpixel((W + 5, 5)) == 200 and app._pick_win is None
    # Use as selection in BiRefNet: soft as well
    app.open_pick()
    settle(app)
    app._pick_use()         # computes
    settle(app)
    app._pick_use()         # uses
    settle(app)
    assert b.soft[-1] is True and b.used[-1].getpixel((W + 5, 5)) == 255 and app._pick_win is None


def window_checks(app):
    b = app.bridge = FakeBridge()
    app._alive = lambda w: w is not None        # the stub's windows do not answer winfo_exists
    app.open_pick()
    settle(app)
    assert b.opened == [sampick.SAM3_FILE] and app._pk_state is not None and app._pk_state.size == (W, H)
    assert gui_pick.PICK_HINT in app.lbl_pick.cget("text")
    # a left click: one detection, the area is tinted blue
    click(app, 50, 50)
    settle(app)
    assert b.asked == [[("pt", 50, 50)]]
    shown = app._pk_shown
    assert shown.getpixel((50, 50)) != (90, 90, 90) and shown.getpixel((150, 50)) == (90, 90, 90)
    # two quick clicks while SAM 3 works: one job with both afterwards (choice 3A)
    app._pk_busy = True
    click(app, 120, 50)
    click(app, 130, 50)
    assert app._pk_dirty and len(b.asked) == 1
    app._pk_busy = False
    app._pick_compute()
    settle(app)
    assert b.asked[-1] == [("pt", 120, 50), ("pt", 130, 50)]
    # a right click takes the thing under it away (choice 1A)
    click(app, 62, 62, add=False)
    settle(app)
    m = app._pk_state.combined()
    assert m.getpixel((55, 55)) == 0 and m.getpixel((45, 45)) == 255 and m.getpixel((125, 50)) == 255
    # a click beside every object: a clear message
    click(app, 3, 3)
    settle(app)
    assert app.lbl_pick.cget("text") == gui_pick.PICK_EMPTY_CLICK
    assert app._pick_undo() is None and app._pk_state.points[-1][:2] == (62, 62)
    # a right click on a mark removes that point, no new red point (user 29.11.)
    n = len(app._pk_state.points)
    click(app, 62, 62, add=False)
    assert len(app._pk_state.points) == n - 1 and (62, 62, False) not in app._pk_state.points
    click(app, 62, 62, add=False)
    assert app._pk_state.points[-1] == (62, 62, False)
    settle(app)
    # Find: the word is one more detection; Clear empties all
    app.v_pick_find.set("dog")
    app._pick_find()
    settle(app)
    assert b.asked[-1] == [("text", "dog")] and app._pk_state.combined().getpixel((10, 90)) == 255
    app._pick_clear()
    assert app._pk_state.empty and app.v_pick_find.get() == ""
    # Use with nothing picked: says so, nothing goes to PhotoCraft
    app._pick_use()
    assert b.used == [] and app.lbl_pick.cget("text") == gui_pick.PICK_NOTHING
    # Use: the combined mask goes to the bridge, the window closes, the status line says it
    click(app, 50, 50)          # cached: no new job
    settle(app)
    assert len(b.asked) == 6 - 1, b.asked
    said = []
    real_status, app._status = app._status, lambda msg, **k: said.append(msg)
    app._pick_use()
    settle(app)
    app._status = real_status
    assert len(b.used) == 1 and b.used[0].getpixel((50, 50)) == 255 and b.used[0].getpixel((150, 50)) == 0
    assert said == ["Object selected in PhotoCraft."] and app._pick_win is None and b.closed >= 1
    # Create layer with mask (user 30.11.): left of Use, the mask goes to pick_layer, not pick_use, the window closes
    app.open_pick()
    settle(app)
    assert app.b_pick_layer.cget("text") == "Create layer with mask"
    click(app, 50, 50)
    settle(app)
    said = []
    real_status, app._status = app._status, lambda msg, **k: said.append(msg)
    app.b_pick_layer.cget("command")()          # the button's own command
    settle(app)
    app._status = real_status
    assert len(b.layered) == 1 and len(b.used) == 1 and b.layered[0].getpixel((50, 50)) == 255
    assert said == ["New layer with the picked object's mask."] and app._pick_win is None
    # Cancel: closed, the bridge forgets the picture
    app.open_pick()
    settle(app)
    n = b.closed
    app._pick_close()
    assert app._pick_win is None and b.closed == n + 1


def layout_checks(app):
    """User 25.11.: the tools on top ("Clear points"), a clear hint, Enter = Use, the window fits a small monitor and the
    grip scales the picture in proportion, not below the buttons' width."""
    b = app.bridge = FakeBridge()
    app._alive = lambda w: w is not None
    app.open_pick()
    settle(app)
    assert app.b_pick_clear.cget("text") == "Clear points" and app.b_pick_undo.cget("text") == "Undo point"
    assert "Click an object to select it" in gui_pick.PICK_HINT and "Right-click" in gui_pick.PICK_HINT
    assert (gui_pick.PICK_VIEW_W, gui_pick.PICK_VIEW_H) == (600, 440)       # user 25.11.: opens smaller than 760 × 560
    # Enter in Find: a new word is looked for, the same word again (or none) uses the selection
    click(app, 50, 50)
    settle(app)
    app.v_pick_find.set("dog")
    app._pick_enter()
    settle(app)
    assert b.asked[-1] == [("text", "dog")] and b.used == []
    app._pick_enter()
    settle(app)
    assert len(b.used) == 1 and app._pick_win is None
    # the limits: a small work area makes the picture smaller at the start; the grip stops at the buttons' width
    lo, hi = gui_pick.pick_scale_limits((1600, 1000), 0.4, 400, 160, (1200, 700))
    assert abs(lo - 0.25) < 1e-9 and abs(hi - 0.7) < 1e-9
    lo, hi = gui_pick.pick_scale_limits((600, 1200), 0.5, 400, 160, (5000, 5000))     # upright: down to 160 px high
    assert abs(lo - 160 / 1200) < 1e-9 and hi == gui_pick.PICK_MAX_SCALE
    lo, hi = gui_pick.pick_scale_limits((1600, 1000), 0.2, 400, 160, (100, 100))      # never past the start either way
    assert lo == 0.2 and hi == 0.2
    # the grip: dragging scales the picture in proportion, inside the limits, and the clicks still land right
    app.open_pick()
    settle(app)
    app._pk_room_at_window = lambda: (10_000, 10_000)
    app._pk_limits = (0.5, 2.0)
    app._pick_grip_start(types.SimpleNamespace(x_root=100, y_root=100))
    app._pick_grip_move(types.SimpleNamespace(x_root=300, y_root=110))      # 200 px wider: scale 2
    assert app._pk_view.size == (400, 200) and abs(app._pk_scale - 2.0) < 1e-9
    app._pick_grip_move(types.SimpleNamespace(x_root=-900, y_root=-900))    # far too small: stops at the lower limit
    app._pick_grip_end(None)
    assert app._pk_view.size == (100, 50) and not app._pk_rough
    click(app, 150, 50)
    assert app._pk_state.points[-1][:2] == (150, 50)
    app._pick_close()


def min_checks(app):
    """Minimise like the Layout window (user 2.12.): the button left of ✕ and a double-click on the header hide the body
    and the grip, the window keeps its width and only the header's height; again, both come back and the size is free."""
    app.bridge = FakeBridge()
    app._alive = lambda w: w is not None
    app.open_pick()
    settle(app)
    win, body, grip = app._pick_win, app._pick_win._pcc_body, app.pick_grip
    did = []
    body.pack_forget = lambda: did.append("body hidden")
    body.pack = lambda **k: did.append("body shown")
    grip.place_forget = lambda: did.append("grip hidden")
    grip.place = lambda **k: did.append("grip shown")
    win.geometry = lambda g="": did.append(g)
    assert app.b_pick_min is not None and app.b_pick_min.cget("command") == app._pick_toggle_min
    assert app.tt_pick_min.text == gui_pick.CUT_MIN_TIP and not app._pk_min
    app._pick_toggle_min()
    assert app._pk_min and app.tt_pick_min.text == gui_pick.CUT_UNMIN_TIP
    assert did == ["body hidden", "grip hidden", "420x700"], did        # the stub: width 420, header height 700
    did.clear()
    app._pick_toggle_min()
    assert not app._pk_min and app.tt_pick_min.text == gui_pick.CUT_MIN_TIP
    assert did == ["body shown", "grip shown", ""], did
    app._pick_close()
    app._pick_toggle_min()                      # closed: nothing happens
    app.open_pick()                             # opened again: not minimised
    settle(app)
    assert not app._pk_min
    app._pick_close()


if __name__ == "__main__":
    app = gui.App(t.cfgmod.load())
    assert app.b_cut.cget("command") == app.open_pick
    button_checks(app)
    window_checks(app)
    layout_checks(app)
    tab_checks(app)
    min_checks(app)
    print("ALL OK (pick window: button, clicks, find, use, layout, size, grip, minimise)")
