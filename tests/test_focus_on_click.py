# tags: window, settings, pick
"""focus_on_click (gui_common, user 25.11.): a window without a title bar takes the keyboard focus with a click anywhere in
it, so Escape works after a click into another window and back (the settings and the Pick window). focus_owner,
holds_focus and focus_back: a popup (list, menu, link list) gives the keys back to the window below when it closes, so
Escape still closes the settings after a choice (user 25.11.). With the real Tk.

    python tests/test_focus_on_click.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

from pccomfy import gui_batch, gui_common, gui_prompt, gui_tips, listpopup, popmenu, ui_settings  # noqa: E402


def main():
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(f"SKIP (no display: {e})")
        return
    root.geometry("200x100+50+50")
    other = ttk.Entry(root)
    other.pack()
    win = tk.Toplevel(root)
    win.wm_overrideredirect(True)
    win.geometry("+300+50")
    label = ttk.Label(win, text="a label")
    label.pack()
    entry = ttk.Entry(win)
    entry.pack()
    closed = []
    win.bind("<Escape>", lambda e: closed.append(1))
    gui_common.focus_on_click(win)
    root.update()
    other.focus_force()
    root.update()
    assert root.focus_get() is other
    # a click on a label of the window (no widget of its own that takes the focus): the window gets the keys
    label.event_generate("<ButtonPress-1>", x=2, y=2)
    root.update()
    now = root.focus_get()
    assert now is not None and now.winfo_toplevel() is win, now
    now.event_generate("<Escape>")
    root.update()
    assert closed == [1]
    # a click into the window's entry while the focus is already there: the entry keeps it (nothing is forced)
    entry.focus_set()
    root.update()
    entry.event_generate("<ButtonPress-1>", x=2, y=2)
    root.update()
    assert root.focus_get() is entry
    # a list opened from the window takes the keys; a click on a row closes it and the window has them again
    other.focus_force()
    entry.focus_force()
    root.update()
    lp = listpopup.ListPopup(root, label, [("one", lambda: None, "item"), ("two", lambda: None, "item")])
    root.update()
    assert root.focus_get() is not None and root.focus_get().winfo_toplevel() is lp.top
    lp.rows[1].event_generate("<Button-1>")
    root.update()
    assert lp.closed and root.focus_get() is entry, root.focus_get()
    entry.event_generate("<Escape>")
    root.update()
    assert closed == [1, 1]
    # the same with a menu (the "⋯" of the settings)
    pm = popmenu.PopMenu(win)
    pm.add_command(label="Undo", command=lambda: None)
    pm.tk_popup(0, 0, below_w=label)
    root.update()
    assert root.focus_get() is not None and root.focus_get().winfo_toplevel() is not win
    pm.unpost()
    root.update()
    assert root.focus_get() is entry, root.focus_get()
    # a popup that lost the keys to another window does not take them back
    lp = listpopup.ListPopup(root, label, [("one", lambda: None, "item")])
    root.update()
    other.focus_force()
    root.update()
    lp.close()
    root.update()
    assert root.focus_get() is other, root.focus_get()
    # the settings closed with Escape while they had the keys: the plugin window gets them back (window test 26.11.: a
    # click into the prompt typed nothing until the function was changed)
    # (whether Windows really hands the keys to a test window depends on the other windows of a parallel run, so the
    # close logic is checked with holds_focus replaced)
    class App(ui_settings.SettingsMixin):
        def _focus_plugin(self):
            back.append(1)
    real_holds = ui_settings.holds_focus
    try:
        for holds, want in ((True, [1]), (False, [])):
            back = []
            ui_settings.holds_focus = lambda w, h=holds: h
            sw = tk.Toplevel(root)
            app = App.__new__(App)
            app.root, app._settings_win = root, sw
            app._settings_close()
            root.update()
            assert app._settings_win is None and not sw.winfo_exists() and back == want, (holds, back)
    finally:
        ui_settings.holds_focus = real_holds
    # the main window takes the keys with a click too (gui.py, frameless): the keys lie in another window of the
    # program, a click into a field of the main window puts them there
    gui_common.focus_on_click(root)
    sw = tk.Toplevel(root)
    sw.wm_overrideredirect(True)
    sw_entry = ttk.Entry(sw)
    sw_entry.pack()
    root.update()
    sw_entry.focus_force()
    root.update()
    if root.focus_get() is sw_entry:        # only when Windows gave the keys to the test window (see above)
        other.event_generate("<ButtonPress-1>", x=2, y=2)
        root.update()
        assert root.focus_get() is other, root.focus_get()
    sw.destroy()
    root.destroy()
    from pccomfy import gui
    gsrc = Path(gui.__file__).read_text(encoding="utf-8")
    assert "focus_on_click(self.root)" in gsrc.split("if self._frameless:", 1)[1].split("self._style()", 1)[0]
    assert "had_focus = holds_focus(win)" in Path(ui_settings.__file__).read_text(encoding="utf-8")
    # the other windows without a title bar use it too
    for mod in (gui_batch, gui_prompt, gui_tips):
        assert "focus_on_click(win)" in Path(mod.__file__).read_text(encoding="utf-8"), mod.__name__
    # the settings window uses it (and takes the focus when it opens)
    src = Path(ui_settings.__file__).read_text(encoding="utf-8")
    assert "focus_on_click(win)" in src and "idle(win, win.focus_force)" in src
    print("ALL OK (focus_on_click: a click anywhere takes the keys, Escape works; popups give them back; settings, queue, batch, prompt, tips use it)")


if __name__ == "__main__":
    main()
