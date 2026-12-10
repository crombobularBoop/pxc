# tags: window, prompt
"""Ctrl+letter by the key on every keyboard layout, and the right-click menu of text fields (user 2.12.): a Ctrl+V whose
layout gives Cyrillic_em pastes, Ctrl+A selects all, PxC's own bindings fire; AltGr characters stay; the menu Cut, Copy,
Paste, Select all with its grey entries. Hidden Tk window.

    python tests/test_textkeys.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-textkeys-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter as tk
    from tkinter import ttk
    tk.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import textkeys  # noqa: E402
from pccomfy.textkeys import latin_letter  # noqa: E402

CTRL = 0x4


def pure():
    # Windows: the virtual key code, the same on every layout
    assert latin_letter("Cyrillic_em", 86, "\x16", "win32") == "v"
    assert latin_letter("Greek_omega", 86, "", "win32") == "v"
    assert latin_letter("Cyrillic_ef", 65, "\x01", "win32") == "a"
    assert latin_letter("v", 86, "\x16", "win32") is None              # English layout: Tk's own bindings fire
    assert latin_letter("aogonek", 65, "ą", "win32") is None           # Polish AltGr+A types ą
    assert latin_letter("Cyrillic_be", 188, "", "win32") is None       # no letter key
    # X11: the hardware key code
    assert latin_letter("Cyrillic_em", 55, "", "x11") == "v"
    assert latin_letter("Cyrillic_es", 54, "", "x11") == "c"
    assert latin_letter("Cyrillic_em", 55, "", "aqua") is None


class Menu:
    """Stands in for PopMenu: records the entries, runs one of them on tk_popup."""
    run = None

    def __init__(self, master):
        self.entries = []

    def add_command(self, label, accelerator=None, command=None, state="normal"):
        self.entries.append((label, accelerator, state, command))

    def add_separator(self):
        self.entries.append(("-", None, None, None))

    def tk_popup(self, x, y):
        Menu.last = self
        if Menu.run:
            next(e for e in self.entries if e[0] == Menu.run)[3]()


class Ev:
    x_root = y_root = 5


def window():
    root = tk.Tk()
    root.geometry("+-4000+0")              # shown but off the screen: a withdrawn window has no focus, key presses get lost
    if root.tk.call("tk", "windowingsystem") not in ("win32", "x11"):
        print("SKIPPED window part (not Windows or X11)")
        root.destroy()
        return
    win = root.tk.call("tk", "windowingsystem") == "win32"
    codes = {"v": 86, "a": 65, "d": 68} if win else {"v": 55, "a": 38, "d": 40}
    textkeys.install(root, Menu)
    t = tk.Text(root)
    t.pack()
    e = ttk.Entry(root)
    e.pack()
    root.update()

    fired = []
    root.bind("<Control-d>", lambda ev: fired.append("d"))            # a PxC binding on the window (like Ctrl+D in Layout)

    ws = root.tk.call("tk", "windowingsystem")

    class Key:
        def __init__(self, w, keysym, letter):
            self.widget, self.keysym, self.keycode, self.char, self.state = w, keysym, codes[letter], "", CTRL

    def press(w, keysym, letter):
        """Tk cannot generate a Cyrillic keysym on an English layout: the binding on "all" gets the press as Tk would
        deliver it; an English press goes through Tk itself."""
        w.focus_force()
        root.update()
        if len(keysym) == 1:
            w.event_generate("<KeyPress>", keysym=keysym, state=CTRL)
        else:
            assert textkeys.translate(Key(w, keysym, letter), ws) == "break"
        root.update()

    root.clipboard_clear()
    root.clipboard_append("hello")
    press(t, "Cyrillic_em", "v")
    assert t.get("1.0", "end-1c") == "hello", repr(t.get("1.0", "end-1c"))
    press(t, "Cyrillic_ef", "a")
    assert t.get("sel.first", "sel.last").rstrip("\n") == "hello"     # Tk's own <<SelectAll>> takes the last line break too
    press(e, "Cyrillic_em", "v")
    assert e.get() == "hello", e.get()
    press(t, "Cyrillic_ve", "d")
    assert fired == ["d"], fired
    press(t, "v", "v")                     # English layout: one paste, not two
    assert t.get("1.0", "end-1c") == "hello", repr(t.get("1.0", "end-1c"))

    # the right-click menu
    t.delete("1.0", "end")
    t.insert("1.0", "abc")
    ev = Ev()
    ev.widget = t
    Menu.run = None
    assert textkeys.field_menu(ev, Menu) == "break"
    got = [(lb, acc, st) for lb, acc, st, _ in Menu.last.entries]
    assert got == [("Cut", "Ctrl+X", "disabled"), ("Copy", "Ctrl+C", "disabled"), ("Paste", "Ctrl+V", "normal"),
                   ("-", None, None), ("Select all", "Ctrl+A", "normal")], got
    Menu.run = "Select all"
    textkeys.field_menu(ev, Menu)
    assert t.get("sel.first", "sel.last") == "abc"
    Menu.run = "Copy"
    textkeys.field_menu(ev, Menu)
    assert [x[2] for x in Menu.last.entries[:2]] == ["normal", "normal"]
    assert root.clipboard_get() == "abc"
    Menu.run = "Cut"
    textkeys.field_menu(ev, Menu)
    assert t.get("1.0", "end-1c") == ""
    Menu.run = "Paste"
    textkeys.field_menu(ev, Menu)
    assert t.get("1.0", "end-1c") == "abc"
    # a field that cannot be typed into: only Copy and Select all
    t.configure(state="disabled")
    Menu.run = None
    textkeys.field_menu(ev, Menu)
    assert [x[2] for x in Menu.last.entries if x[0] in ("Cut", "Paste")] == ["disabled", "disabled"]
    t.configure(state="normal")
    # nothing on the clipboard: Paste is grey
    root.clipboard_clear()
    ev.widget = e
    textkeys.field_menu(ev, Menu)
    assert dict((x[0], x[2]) for x in Menu.last.entries)["Paste"] == "disabled"
    # a read-only pick list gets no menu
    cb = ttk.Combobox(root, state="readonly", values=["a"])
    ev.widget = cb
    Menu.last = None
    assert textkeys.field_menu(ev, Menu) is None and Menu.last is None
    # G7 (user 2.12. evening, "Immer Absatz"): a triple click always selects the paragraph; Tk's own bindings stay, no
    # focus rule from G2 any more
    assert not hasattr(textkeys, "triple_as_double") and not hasattr(textkeys, "triple_click")
    assert "TextSelectTo" in root.bind_class("Text", "<Triple-Button-1>")
    # the binding is on the class: a right-click in any Text opens it
    assert root.bind_class("Text", "<Button-3>")
    root.destroy()


if __name__ == "__main__":
    pure()
    window()
    print("OK")
