# tags: window, queue
"""The close window (window test 26.11., choice A): closing PxC during a run asks in a small PxC window, not a Windows
question. One short line, three buttons that say what they do ("Keep open" first, blue, the default, then "Close,
let it finish", then "Stop run & close"; user 26.11.); X, Escape and Enter keep PxC open; each button closes the
window and answers. With the real Tk (the
rest of closing during a run: test_close_during_run.py).

    python tests/test_close_window.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def press(win, key):
    """A key on the dialog: Tk sends key events to the window with the focus, and in a parallel test run another
    window can have it (red twice in run_all -j 6, 27.11.); so the dialog takes the focus first."""
    win.focus_force()
    win.update()
    win.event_generate(key, when="tail")


def main():
    import tkinter as tk
    from pccomfy import gui, gui_batch
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(f"SKIP (no display: {e})")
        return

    class Fake(gui_batch.BatchMixin):
        ui = 1.0

        def _px(self, n):
            return n
    for button, want in (("b_close_stop", True), ("b_close_finish", False), ("b_close_keep", None), ("x", None),
                         ("escape", None), ("enter", None)):
        f = Fake()
        f.root, got = root, []
        f._quit_now = lambda stop: got.append(stop)
        f._close_answer = gui.App._close_answer.__get__(f)
        gui.App._close_ask(f)
        root.update()
        win = f._close_dlg
        assert win.winfo_exists() and win.title() == gui.CLOSE_RUN_TITLE
        texts = [w.cget("text") for w in f.b_close_stop.master.winfo_children()]
        assert texts == [gui.CLOSE_RUN_KEEP, gui.CLOSE_RUN_FINISH, gui.CLOSE_RUN_STOP], texts
        styles = [str(w.cget("style")) for w in f.b_close_stop.master.winfo_children()]
        assert styles == ["SetAccent.TButton", "SetSmall.TButton", "SetSmall.TButton"], styles   # Keep open is the default
        labels = [w.cget("text") for w in win.winfo_children()[-1].winfo_children() if w.winfo_class() == "TLabel"]
        assert labels == [gui.CLOSE_RUN_ASK], labels         # one short line, no explanation of the buttons
        if button == "x":
            win._pcc_close.invoke()
        elif button == "escape":
            press(win, "<Escape>")
        elif button == "enter":
            press(win, "<Return>")
        else:
            getattr(f, button).invoke()
        root.update()
        assert not win.winfo_exists() and f._close_dlg is None, button
        assert got == ([] if want is None else [want]), (button, got)
    # X with no run (user 26.11.: "only if nothing is running and i click X on the app"): "Are you sure?", Keep open
    # (blue, the default) and Close right of it
    for button, want in (("b_close_sure", True), ("b_close_keep", None), ("x", None), ("escape", None), ("enter", None)):
        f = Fake()
        f.root, got = root, []
        f._quit_now = lambda stop: got.append(stop)
        f._close_answer = gui.App._close_answer.__get__(f)
        gui.App._close_ask(f, run=False)
        root.update()
        win = f._close_dlg
        kids = f.b_close_sure.master.winfo_children()
        assert [w.cget("text") for w in kids] == [gui.CLOSE_RUN_KEEP, gui.CLOSE_SURE_CLOSE]
        assert [str(w.cget("style")) for w in kids] == ["SetAccent.TButton", "SetSmall.TButton"]
        labels = [w.cget("text") for w in win.winfo_children()[-1].winfo_children() if w.winfo_class() == "TLabel"]
        assert labels == [gui.CLOSE_SURE_ASK], labels
        if button == "x":
            win._pcc_close.invoke()
        elif button == "escape":
            press(win, "<Escape>")
        elif button == "enter":
            press(win, "<Return>")
        else:
            getattr(f, button).invoke()
        root.update()
        assert not win.winfo_exists() and f._close_dlg is None, button
        assert got == ([] if want is None else [want]), (button, got)
    # next to PxC, not on it (user 27.11.): right of it, else left, else below / above, inside the work area
    # room on every side also without a window frame (X11 without a window manager, the install matrix) and on a
    # 1024 x 768 screen: left 300 + gap, above 120 + gap, right the dialog (29.11.)
    root.geometry("300x400+320+200")
    root.update()
    f = Fake()
    f.root = root
    f._quit_now = lambda stop: None
    f._close_answer = gui.App._close_answer.__get__(f)
    gui.App._close_ask(f, run=False)
    root.update()
    win = f._close_dlg
    rx, rw = root.winfo_rootx(), root.winfo_width()
    assert win.winfo_viewable() and win.winfo_rootx() >= rx + rw, (win.winfo_geometry(), root.winfo_geometry())
    win._pcc_close.invoke()
    root.update()
    ry, rh = root.winfo_rooty(), root.winfo_height()
    for area, want in (((0, 0, 2000, 1000), "right"), ((0, 0, rx + rw + 100, 1000), "left"),
                       ((rx - 50, 0, rx + rw + 100, 2000), "below"), ((rx - 50, 0, rx + rw + 100, ry + rh + 50), "above")):
        f._monitor_at = lambda x, y, work=False, a=area: a
        x, y = f._beside_spot(300, 120)
        side = ("right" if x >= rx + rw else "left" if x + 300 <= rx else "below" if y >= ry + rh else
                "above" if y + 120 <= ry else "on")
        assert side == want, (area, x, y, side)
    # the windows that open beside PxC with top edges level (queue, settings, Layout, Cut out; F6 28.11.): right of it,
    # else left of it, else right of it pushed into the work area
    for area, want in (((0, 0, 2000, 1000), rx + rw + 8), ((0, 0, rx + rw + 100, 1000), rx - 8 - 300),
                       ((rx - 50, 0, rx + rw + 100, 1000), rx + rw + 100 - 300)):
        f._monitor_at = lambda x, y, work=False, a=area: a
        assert f._side_x(300) == want, (area, f._side_x(300), want)
    # fits on neither side: the side with more room, pushed into the area (G27, user 3.12.: Cut out opened on the right
    # with little room there); _side_room is that free strip
    f._monitor_at = lambda x, y, work=False: (rx - 250, 0, rx + rw + 100, 1000)
    assert f._side_x(300) == rx - 250, f._side_x(300)
    assert f._side_room() == 250 - 8, f._side_room()
    f._monitor_at = lambda x, y, work=False: None
    assert f._side_x(300) == rx + rw + 8                     # no monitor known: right of it as before
    assert f._side_room() == 0
    # a window placed on the right with no room there moves to the left once it has its size; moved by hand: stays
    f._monitor_at = lambda x, y, work=False: (0, 0, rx + rw + 100, 1000)
    side = tk.Toplevel(root)
    side.overrideredirect(True)                               # like the small windows: no frame (no offset)
    side.geometry(f"300x120+{rx + rw + 8}+{ry}")
    root.update()
    f._place_side(side)
    root.update()
    assert side.winfo_rootx() == rx - 8 - 300, (side.winfo_rootx(), rx)
    side.geometry(f"+{rx + rw + 8}+{ry}")
    side._pcc_moved = True
    root.update()
    f._place_side(side)
    root.update()
    assert side.winfo_rootx() == rx + rw + 8
    side.destroy()
    # G5 (window test 2.12.): a window placed on the left keeps its right edge beside PxC when it grows afterwards (the
    # Layout window builds its canvas later); invisible until placed, then visible
    side = tk.Toplevel(root)
    side.overrideredirect(True)
    side.geometry(f"300x120+{rx + rw + 8}+{ry}")
    side.attributes("-alpha", 0.0)
    root.update()
    f._place_side(side)
    root.update()
    assert side.winfo_rootx() == rx - 8 - 300 and float(side.attributes("-alpha")) == 1.0
    side.geometry("360x120")
    for _ in range(4):
        root.update()
    assert side.winfo_rootx() + side.winfo_width() == rx - 8, (side.winfo_rootx(), side.winfo_width(), rx)
    side.destroy()
    # the batch window (at="menu") also opens on the left when the right has no room (it always opened right)
    batch = tk.Toplevel(root)
    batch.overrideredirect(True)
    batch.withdraw()
    tk.Frame(batch, width=300, height=120).pack()
    f._place_at_menu(batch)
    for _ in range(4):
        root.update()
    assert batch.winfo_rootx() + batch.winfo_width() <= rx, (batch.winfo_rootx(), rx)
    batch.destroy()
    root.destroy()
    print("test_close_window: ok")


if __name__ == "__main__":
    main()
