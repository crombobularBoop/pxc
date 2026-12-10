# tags: window
"""Which small PxC window is in front (window test 3.12.): the one opened or clicked last (G17: "das zuletzt geöffnete
fenster soll vorne stehen, derzeit öffnet sich etwa cut out hinter queue, oder settings hinter cut out"), the close
question always on top (G16: "frage "are you sure" soll immer vor anderen fenstern von pxc stehen"). Before, a window
that was shown (its <Map>) was owned right above the plugin and so lay under the windows opened before it.

    python tests/test_small_front.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from pccomfy import gui_batch, gui_common
    from pccomfy.gui_batch import BatchMixin as B

    names = ("_dry_dlg", "_batch_dlg", "_queue_win", "_tip_win", "_pick_win", "_layout_win", "_color_win", "_close_dlg")

    def fake():
        f = SimpleNamespace(root="root", _settings_win=None, **{n: None for n in names})
        f._alive = lambda w: w is not None
        f._small_windows = lambda: [w for w in (getattr(f, n) for n in names) if w is not None]
        for m in ("_note_front", "_front_order", "_stack_small", "_small_mapped", "_raise_small"):
            setattr(f, m, getattr(B, m).__get__(f))
        return f

    class Win:
        def __init__(self, name):
            self.name = name
            self.lifts = 0

        def lift(self):
            self.lifts += 1

        def focus_force(self):
            pass

        def __repr__(self):
            return self.name

    owned = []
    real_av, real_own = gui_batch.winlink.available, gui_batch.winlink.own
    gui_batch.winlink.available = lambda: True
    gui_batch.winlink.own = lambda w, r, api=None, others=(): owned.append([w, *others]) or True
    try:
        f = fake()
        queue, cut, sets, ask, color = Win("queue"), Win("cut"), Win("settings"), Win("ask"), Win("color")
        f._queue_win = queue
        f._small_mapped(queue)
        f._pick_win = cut
        f._small_mapped(cut)                      # Cut out opened after the queue: in front of it
        assert owned[-1] == [cut, queue], owned[-1]
        f._settings_win = sets
        f._small_mapped(sets)                     # the settings after Cut out: in front of it
        assert owned[-1] == [sets, cut, queue], owned[-1]
        f._small_mapped(queue)                    # the queue shown again (PhotoCraft restored): keeps its place
        assert owned[-1] == [sets, cut, queue], owned[-1]
        f._raise_small(queue)                     # Q / the footer button brings it up: now in front
        assert owned[-1] == [queue, sets, cut], owned[-1]
        f._close_dlg = ask
        f._small_mapped(ask)
        assert owned[-1] == [ask, queue, sets, cut], owned[-1]
        f._raise_small(cut)                       # another window comes up: the close question stays on top
        assert owned[-1] == [ask, cut, queue, sets], owned[-1]
        f._color_win = color                      # the colour picker belongs to the Layout window: never sorted here
        f._stack_small()
        assert color not in owned[-1], owned[-1]
        f._pick_win = None                        # a closed window drops out of the order
        f._stack_small()
        assert owned[-1] == [ask, queue, sets], owned[-1]
        # elsewhere (Linux): Tk's lift from the back to the front, the close question last
        gui_batch.winlink.available = lambda: False
        n = len(owned)
        before = {w.name: w.lifts for w in (ask, queue, sets)}
        assert f._stack_small() is True and len(owned) == n
        assert all(w.lifts == before[w.name] + 1 for w in (ask, queue, sets))
    finally:
        gui_batch.winlink.available, gui_batch.winlink.own = real_av, real_own

    # the windows of _small_window and the settings use it; the close question takes no letter keys
    src = (ROOT / "pccomfy" / "gui_batch.py").read_text(encoding="utf-8")
    assert "stay_above(win, self.root, on_map=self._small_mapped)" in src and "self._small_click_front(win)" in src
    assert 'on_map=getattr(self, "_small_mapped", None)' in (ROOT / "pccomfy" / "ui_settings.py").read_text(encoding="utf-8")
    assert "self._stack_small()" in (ROOT / "pccomfy" / "gui.py").read_text(encoding="utf-8"), "the watchdog sorts again"

    # stay_above calls on_map each time the window is shown
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError:
        print("ok (no display: stay_above's on_map not checked)")
        return
    try:
        seen = []
        t = tk.Toplevel(root)
        t.withdraw()
        gui_common.stay_above(t, root, on_map=seen.append)
        t.deiconify()
        for _ in range(20):
            root.update()
            if seen:
                break
        assert seen and seen[0] is t, seen
    finally:
        root.destroy()
    print("ok: the window opened or clicked last is in front, the close question always on top")


if __name__ == "__main__":
    main()
