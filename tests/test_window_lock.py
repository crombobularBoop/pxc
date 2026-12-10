# tags: window, queue, settings
"""The lock in the header of Layout to Image, Cut out, Queue and Settings (user 9.12.): locked (the start) the window
moves with PxC; unlocked it stays where you put it, and PxC keeps that and the place for the next opening. Measured in
the real Tk window with the queue and the settings window (Layout and Cut out need models: there the opener is checked
in the source).

    python tests/test_window_lock.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-lock-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    _r = tkinter.Tk()
    _r.destroy()
except Exception as e:                      # no display / no Tk
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod  # noqa: E402
from pccomfy import gui, gui_batch  # noqa: E402


def make_app():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    return gui.App(cfg)


def settle(app, ok=lambda: True, seconds=1.0):
    import time
    end = time.monotonic() + seconds
    while True:
        app.root.update()
        if ok() or time.monotonic() >= end:
            return
        time.sleep(0.02)


def xy(w):
    return int(w.winfo_x()), int(w.winfo_y())


def move_root(app, dx):
    r = app.root
    r.geometry(f"+{r.winfo_x() + dx}+{r.winfo_y()}")
    settle(app, seconds=0.4)


def lock_checks(app, win, key, reopen, close):
    btn = getattr(win, "_pcc_lock_btn", None)
    assert btn is not None and btn.winfo_ismapped(), f"{key}: no lock in the header"
    # G56 (Mac VM 9.12.: "schwarzen rand wenn es aktiv ist, bitte ohne"): the frame keeps its grey while the window is active
    assert str(win.cget("highlightcolor")) == str(win.cget("highlightbackground")) == gui.WINDOW_BORDER, \
        f"{key}: another frame colour while active ({win.cget('highlightcolor')})"
    assert not win._pcc_unlocked and win._pcc_lock_tip.text == gui_batch.LOCK_TIP, f"{key}: does not start locked"
    # the lock sits left of the ✕ (and of the minimise button), in the header
    assert btn.winfo_rootx() < win._pcc_close_btn_x(), f"{key}: the lock is not left of the close button"
    # G49 (user 9.12.): the lock at about 75 %, the minimise line of the sub-windows at about 90 % of PxC's own icons
    assert gui_batch.LOCK_ICON_PX == round(gui_batch.SMALL_ICON_PX * 0.75) < gui_batch.SMALL_ICON_PX
    assert gui_batch.SUB_MIN_ICON_PX == round(gui_batch.SMALL_ICON_PX * 0.9) < gui_batch.SMALL_ICON_PX
    def width(img):
        return int(app.root.tk.call("image", "width", str(app.root.tk.splitlist(img)[0] if not hasattr(img, "width") else img)))
    assert width(btn.cget("image")) < width(app._icon("close", px=gui_batch.SMALL_ICON_PX)), f"{key}: the lock is not smaller"

    # locked: moves with PxC
    before = xy(win)
    move_root(app, 40)
    settle(app, lambda: xy(win)[0] == before[0] + 40)
    assert xy(win)[0] == before[0] + 40, f"{key}: locked, it did not move with PxC ({before} -> {xy(win)})"

    # unlocked: stays, the state holds it and its place
    btn.invoke()
    assert win._pcc_unlocked and win._pcc_lock_tip.text == gui_batch.UNLOCK_TIP
    assert app.state["unlocked_windows"][key] == list(xy(win)), app.state.get("unlocked_windows")
    here = xy(win)
    move_root(app, -40)
    assert xy(win) == here, f"{key}: unlocked, it moved with PxC ({here} -> {xy(win)})"

    # moved by hand: the new place is kept; closed and opened again: there
    win.geometry(f"+{here[0] + 25}+{here[1] + 15}")
    settle(app, lambda: xy(win) == (here[0] + 25, here[1] + 15))
    app._small_lock_remember(win)
    assert app.state["unlocked_windows"][key] == [here[0] + 25, here[1] + 15]
    close()
    win = reopen()
    settle(app, lambda: xy(win) == (here[0] + 25, here[1] + 15))
    assert win._pcc_unlocked, f"{key}: opened again locked"
    assert xy(win) == (here[0] + 25, here[1] + 15), f"{key}: not at its kept place ({xy(win)})"

    # locked again: moves with PxC from where it stands, no jump; the state forgets it
    win._pcc_lock_btn.invoke()
    assert key not in app.state["unlocked_windows"] and not win._pcc_unlocked
    before = xy(win)
    assert before == (here[0] + 25, here[1] + 15), "locking made it jump"
    move_root(app, 30)
    settle(app, lambda: xy(win)[0] == before[0] + 30)
    assert xy(win)[0] == before[0] + 30, f"{key}: locked again, it did not move with PxC"
    close()


def spot_checks(app):
    app.state["unlocked_windows"] = {"queue": [-50000, -50000]}
    assert app._lock_spot("queue") is None, "a place off every screen was used"
    app.state["unlocked_windows"] = {"queue": "nonsense"}
    assert app._lock_spot("queue") is None
    app.state["unlocked_windows"] = {}


def source_checks():
    for f, key in (("gui_layout.py", "layout"), ("gui_pick.py", "cutout"), ("gui_queuewin.py", "queue"),
                   ("ui_settings.py", "settings")):
        src = (ROOT / "pccomfy" / f).read_text(encoding="utf-8")
        assert f'_small_lock_button(win, "{key}"' in src, f"{f}: no lock"
        assert key in gui_batch.LOCK_WINDOWS
    assert '"unlocked_windows"' in (ROOT / "pccomfy" / "gui_state.py").read_text(encoding="utf-8"), "not saved"


def mac_checks(app, win):
    """G53 (Mac VM 9.12.): Aqua Tk makes each small window a child window of PxC and macOS moves it along by itself, so
    the lock did nothing there and a locked window went twice as far. On a pretend Mac: a click on the lock frees the
    window (mac_untie) or ties it again (mac_tie), and PxC does not move a locked window itself."""
    from pccomfy import hostos
    assert hostos.mac_untie("Queue") == 0 or hostos.IS_MAC, "untied off a Mac"
    assert hostos.mac_tie(win, app.root) is False or hostos.IS_MAC
    calls = []
    real = hostos.IS_MAC, hostos.mac_untie, hostos.mac_tie
    hostos.IS_MAC = True
    hostos.mac_untie = lambda title: calls.append(("untie", title)) or 1
    hostos.mac_tie = lambda w, master: calls.append(("tie", w is win, master is app.root)) or True
    try:
        assert app._os_moves_small()
        app._small_lock_toggle(win)
        assert calls == [("untie", str(win.title()))], calls
        app._small_lock_toggle(win)
        assert calls[-1] == ("tie", True, True), calls
        before = xy(win)
        move_root(app, 40)
        assert xy(win) == before, "PxC moved a locked window on a Mac too (macOS moves it already)"
    finally:
        hostos.IS_MAC, hostos.mac_untie, hostos.mac_tie = real
    src = (ROOT / "pccomfy" / "hostos.py").read_text(encoding="utf-8")
    above = src.split("    def above(top):", 1)[1].split("    def on_map(event):", 1)[0]
    assert 'if getattr(top, "_pcc_unlocked", False):' in above and "mac_untie(str(top.title()))" in above, \
        "an unlocked window is not freed again after each map (Tk ties it on deiconify)"


def main():
    source_checks()
    app = make_app()
    try:
        app.root.geometry(f"+200+200")
        app.root.deiconify()
        settle(app, seconds=0.5)
        spot_checks(app)

        def close_x(win):
            return lambda: win._pcc_close.winfo_rootx()

        app.open_queue()
        settle(app, seconds=0.8)
        q = app._queue_win
        q._pcc_close_btn_x = close_x(q)

        def reopen_queue():
            app.open_queue()
            settle(app, seconds=0.8)
            w = app._queue_win
            w._pcc_close_btn_x = close_x(w)
            return w
        lock_checks(app, q, "queue", reopen_queue, app._queue_close)
        mac_checks(app, reopen_queue())
        app._queue_close()

        def open_set():
            app.open_settings()
            settle(app, seconds=0.8)
            w = app._settings_win
            x = [c for c in app._set_bar.winfo_children() if str(c.cget("text") if "text" in c.keys() else "") == "✕"][0]
            w._pcc_close_btn_x = lambda: x.winfo_rootx()
            return w
        lock_checks(app, open_set(), "settings", open_set, app._settings_close)
    finally:
        app.root.destroy()
    print("ok")


if __name__ == "__main__":
    main()
