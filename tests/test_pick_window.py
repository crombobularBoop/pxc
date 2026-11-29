# tags: pick, window
"""Pick object, the window (gui_pick.py, user 25.11.): the footer button (grey without the SAM 3 file, without the SAM 3
node, during a run), the window's clicks (left adds, right takes away, only new detections go to SAM 3), Find, Undo point,
Clear, the empty-click message and "Use as selection". Against the stubbed Tk and a fake bridge.

    python tests/test_pick_window.py
"""
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (the Tk stub, before pccomfy)
from PIL import Image, ImageDraw  # noqa: E402
from pccomfy import gui_pick, inventory, manifest, sampick  # noqa: E402

gui = t.gui
W, H = 200, 100


class FakeBridge:
    """pick_open gives a grey picture; a point selects a 20 px square around itself, a point at x < 10 nothing, a word the left half."""
    def __init__(self):
        self.opened, self.asked, self.used, self.closed = [], [], [], 0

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

    def pick_use(self, mask):
        self.used.append(mask.copy())
        return "Object selected in PhotoCraft."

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
    full = {k: [] for k in inventory.LIST_KINDS}
    nodes = {sampick.SAM3_NODE}
    app._running = False
    app.inv = None                                                       # not read yet: the click tries
    app._update_cut_button()
    assert app.b_pick.cget("state") == "normal" and app.tt_pick.text == gui.PICK_TIP
    app.inv = inventory.Inventory(full, nodes)                           # no SAM 3 file
    app._update_cut_button()
    assert app.b_pick.cget("state") == "disabled" and gui.PICK_MISSING in app.tt_pick.text
    said = []
    real_status, app._status = app._status, lambda msg, **k: said.append(msg)
    app.open_pick()
    assert said == [gui.PICK_MISSING] and getattr(app, "_pick_win", None) is None
    app.inv = inventory.Inventory({**full, "checkpoint": ["sam3.1_multiplex_int8_convrot_selective_fp16clip_fp32source.safetensors"]},
                                  nodes)                                 # the int8 file counts (alias)
    app._update_cut_button()
    assert app.b_pick.cget("state") == "normal" and app._pick_ckpt().startswith("sam3.1_multiplex_int8")
    app.inv = inventory.Inventory({**full, "checkpoint": [sampick.SAM3_FILE]}, set())     # an old ComfyUI without SAM 3
    app._update_cut_button()
    assert app.b_pick.cget("state") == "disabled" and gui.PICK_NO_NODE in app.tt_pick.text
    app.inv = inventory.Inventory({**full, "checkpoint": [sampick.SAM3_FILE]}, nodes)
    app._running = True                                                  # a run is on (choice 2A)
    app._update_cut_button()
    assert app.b_pick.cget("state") == "disabled" and gui.CUT_NOT_IN_RUN in app.tt_pick.text
    said.clear()
    app.open_pick()
    assert said == [gui.CUT_NOT_IN_RUN] and getattr(app, "_pick_win", None) is None
    app._running = False
    app._update_cut_button()
    assert app.b_pick.cget("state") == "normal" and app._pick_ckpt() == sampick.SAM3_FILE
    app._status = real_status
    assert manifest.FILES[sampick.SAM3_FILE].kind == "checkpoint"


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


if __name__ == "__main__":
    app = gui.App(t.cfgmod.load())
    assert app.b_pick.cget("command") is not None
    button_checks(app)
    window_checks(app)
    layout_checks(app)
    print("ALL OK (pick window: button, clicks, find, use, layout, size, grip)")
