# tags: window, queue, photocraft
"""The small windows go with the plugin window (window test 2.12.: "are you sure bleibt immer noch länger stehen").
PhotoCraft minimised or closing makes Windows hide the plugin window (an owned window of PhotoCraft), but not the
windows owned by the plugin: the close question, the queue, the Layout window ... stayed alone on the screen until the
watchdog noticed PhotoCraft was gone. Measured 2.12. with a second Tk window as owner: minimising the owner hides the
plugin (<Unmap>) and nothing else; closing the owner of another program hides nothing. Now the plugin's <Unmap> hides
them (gui_batch._hide_small_with_root) and its <Map> brings back the ones it took. With the real Tk; the owner part
only on Windows.

    python tests/test_small_follow_root.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def settle(root, n=6):
    import time
    for _ in range(n):
        root.update()
        time.sleep(0.05)


def main():
    import tkinter as tk
    from pccomfy import gui_batch, gui_common, winlink
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(f"SKIP (no display: {e})")
        return
    root.geometry("200x120+60+60")

    class Host(gui_batch.BatchMixin):
        pass
    h = Host()
    h.root = root
    root.bind("<Unmap>", h._hide_small_with_root, add="+")
    root.bind("<Map>", h._show_small_with_root, add="+")

    def small(x):
        w = tk.Toplevel(root)
        w.overrideredirect(True)
        w.geometry(f"120x40+{x}+60")
        gui_common.stay_above(w, root)
        return w
    dlg, queue, hidden_by_choice = small(280), small(420), small(560)
    h._close_dlg, h._queue_win, h._batch_dlg = dlg, queue, hidden_by_choice
    settle(root)
    hidden_by_choice.withdraw()         # a small window PxC keeps hidden itself (the batch window before it is placed)
    settle(root)

    # the plugin goes out of sight: the small windows on screen go too, but the queue, Layout and Cut out stay (G9, user
    # 2.12.: "Bleiben stehen", each has its own minimise button)
    root.withdraw()
    settle(root)
    assert not dlg.winfo_ismapped(), "the close question stayed on screen"
    assert queue.winfo_ismapped() and queue not in h._small_hidden, "the queue went with the plugin (G9: it stays)"
    # back: the ones it took come back, the one hidden on purpose stays hidden, one closed meanwhile stays closed
    queue.destroy()
    root.deiconify()
    settle(root)
    assert dlg.winfo_ismapped(), "the close question did not come back"
    assert not hidden_by_choice.winfo_ismapped(), "a window hidden on purpose came back"
    assert h._small_hidden == []

    # hidden by the menu guard (a press in PhotoCraft's menu band, its minimise button too): the small windows stay, so
    # the focus does not move and PhotoCraft's minimise button keeps its click (window test 2.12.); once PhotoCraft is
    # minimised, _yield_popups calls _hide_small_with_root() without an event and they go; back with the plugin
    h._menu_state = {"hidden": True}
    root.withdraw()
    settle(root)
    assert dlg.winfo_ismapped() and h._small_hidden == [], "the menu guard's hiding took the small windows away"
    h._hide_small_with_root()
    settle(root)
    assert not dlg.winfo_ismapped() and h._small_hidden == [dlg]
    h._menu_state = {"hidden": False}
    root.deiconify()
    settle(root)
    assert dlg.winfo_ismapped() and h._small_hidden == []

    # a PhotoCraft menu is open (window test 2.12.: the queue lay over it): _yield_popups takes the small windows away
    # once the mouse button is up, and brings them back when the menu is closed
    calls = []
    winlink_guard = winlink.guard_menus
    seq = iter([{"hidden": True, "l": True, "min": False}, {"hidden": True, "l": False, "min": False},
                {"hidden": False, "l": False, "min": False}])
    winlink.guard_menus = lambda *a, **k: (calls.append(k.get("small")), next(seq))[1]
    avail = winlink.available
    winlink.available = lambda: True
    h.v_top = tk.BooleanVar(value=True)
    h.ui = 1.0
    h._x11 = lambda: None
    h._menu_state = {}
    h._popup_job = None
    h._yield_popups = lambda: None             # the next tick is not needed here
    try:
        from pccomfy import gui
        yp = gui.App._yield_popups
        yp(h)                                   # button still down (it may be PhotoCraft's minimise button): they stay
        assert dlg.winfo_ismapped() and dlg in calls[-1]
        root.after_cancel(h._popup_job)
        yp(h)                                   # button up, menu open: they go
        settle(root)
        assert not dlg.winfo_ismapped() and h._small_hidden == [dlg], "the small windows stayed over the open menu"
        root.after_cancel(h._popup_job)
        yp(h)                                   # menu closed: they come back
        root.after_cancel(h._popup_job)
        settle(root, 8)
        assert dlg.winfo_ismapped() and h._small_hidden == [], "the small windows did not come back after the menu"
        # a menu takes every small window, the queue too (`every`); once PhotoCraft is minimised the queue comes back on
        # its own (G9: the press on PhotoCraft's minimise button lies in its menu band)
        q2 = small(420)
        h._queue_win = q2
        settle(root)
        h._hide_small_with_root(every=True)
        settle(root)
        assert not q2.winfo_ismapped() and q2 in h._small_hidden
        h._free_small_back()
        settle(root)
        assert q2.winfo_ismapped() and q2 not in h._small_hidden and dlg in h._small_hidden
        h._small_hidden = []
        dlg.deiconify()
        settle(root)
    finally:
        winlink.guard_menus, winlink.available = winlink_guard, avail

    # the real case on Windows: the owner (PhotoCraft) is minimised, Windows hides the plugin, the question goes with it
    if winlink.available():
        api = winlink.Win32Api()
        owner = tk.Toplevel(root)
        owner.title("pcc-test-owner")
        owner.geometry("300x200+60+260")
        settle(root)
        api.set_owner(api.toplevel(root), api.wrapper_of(owner))
        settle(root)
        assert dlg.winfo_ismapped()
        owner.iconify()
        settle(root, 10)
        assert not root.winfo_ismapped(), "Windows did not hide the plugin with its minimised owner"
        assert not dlg.winfo_ismapped(), "the close question stayed on screen while the plugin was hidden"
        owner.deiconify()
        settle(root, 10)
        assert root.winfo_ismapped() and dlg.winfo_ismapped(), "the question did not come back with the plugin"
    root.destroy()
    print("test_small_follow_root: ok")


if __name__ == "__main__":
    main()
