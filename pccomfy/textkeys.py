"""Ctrl+letter shortcuts by the key, not by the character, and the right-click menu of text fields (user 2.12.).

With a Russian, Greek or other non-Latin keyboard layout Tk reports Ctrl+V as Ctrl+Cyrillic_em: none of the bindings for
<Control-v> (Tk's own <<Paste>>, PxC's own Ctrl+C canvas copy, Ctrl+D in the Layout window …) fire. `install` binds
<Control-KeyPress> on the tag "all" (it runs after the widget, class and window bindings, which have nothing for such a
key) and sends the same press once more with the Latin letter of that key, so every binding works as with an English layout.
The letter comes from the key code: Windows reports the virtual key (VK_A … VK_Z = 65 … 90, the same on every layout),
X11 (Linux, also XWayland) the hardware key of a PC keyboard. A key that types a character (AltGr+A gives "ą" on a Polish
layout, AltGr is Ctrl+Alt on Windows) is left alone.

Right-click in an Entry, Text, Spinbox or editable Combobox: a menu Cut, Copy, Paste, Select all with the shortcut beside it;
Cut and Copy are grey without a selection, Cut and Paste in a field that cannot be typed into, Paste without text on the
clipboard.
"""
from __future__ import annotations

import tkinter as tk

from . import hostos

# X11 key codes of the letter keys (evdev, every PC keyboard on Linux)
_X11 = {38: "a", 56: "b", 54: "c", 40: "d", 26: "e", 41: "f", 42: "g", 43: "h", 31: "i", 44: "j", 45: "k", 46: "l",
        58: "m", 57: "n", 32: "o", 33: "p", 24: "q", 27: "r", 39: "s", 28: "t", 30: "u", 55: "v", 25: "w", 53: "x",
        29: "y", 52: "z"}
SHIFT = 0x1
FIELD_CLASSES = ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox")


def latin_letter(keysym: str, keycode: int, char: str, windowing: str) -> str | None:
    """The Latin letter (lower case) of a Ctrl+key press whose layout gives another keysym; None when Tk's own keysym is
    already a Latin letter, when the key typed a character (AltGr) or when the key is no letter key."""
    if len(keysym) == 1 and keysym.isascii() and keysym.isalpha():
        return None                         # English, German, French …: the bindings fire by themselves
    if char and ord(char[0]) >= 32:
        return None                         # AltGr+key typed a character: let it be typed
    if windowing == "win32":
        return chr(keycode).lower() if 65 <= keycode <= 90 else None
    if windowing == "x11":
        return _X11.get(keycode)
    return None                             # macOS: the Cmd twins of hostos.bind_shortcut; its key codes wait for a real Mac (mac.md M2)


def translate(e, windowing: str):
    """The <Control-KeyPress> binding: sends the press once more with the Latin letter of the key ("break" then)."""
    try:
        letter = latin_letter(e.keysym, int(e.keycode), e.char, windowing)
    except (TypeError, ValueError):
        return None
    if letter is None or isinstance(e.widget, str):
        return None
    try:
        e.widget.event_generate("<KeyPress>", keysym=letter.upper() if e.state & SHIFT else letter, state=e.state)
    except tk.TclError:
        return None
    return "break"


def install(root: tk.Misc, menu_factory) -> None:
    """Bind both for every window of this Tk (the tag "all" and the field classes reach the Toplevels too).
    `menu_factory(master)` returns a PopMenu."""
    try:
        windowing = str(root.tk.call("tk", "windowingsystem"))
    except (AttributeError, tk.TclError):
        return                              # a stand-in window of a test
    root.bind_all("<Control-KeyPress>", lambda e: translate(e, windowing), add="+")
    for cls in FIELD_CLASSES:
        hostos.bind_right_click(root, lambda e: field_menu(e, menu_factory), add="+", cls=cls)


# A triple click always selects the paragraph, also right after the click that brought the focus into the field (user
# 2.12. evening, G7 "Immer Absatz"; replaces the G2 rule of the same afternoon): Tk's own bindings stay.

def _editable(w) -> bool:
    try:
        if str(w.cget("state")) in ("disabled", "readonly"):
            return False
    except tk.TclError:
        pass
    try:                                    # ttk widgets keep it in their state flags
        return not (w.instate(["disabled"]) or w.instate(["readonly"]))
    except (tk.TclError, AttributeError):
        return True


def _has_selection(w) -> bool:
    try:
        if isinstance(w, tk.Text):
            return bool(w.tag_ranges("sel"))
        return bool(w.selection_present())
    except (tk.TclError, AttributeError):
        return False


def _clipboard_text(w) -> bool:
    try:
        return bool(w.clipboard_get())
    except tk.TclError:
        return False


def select_all(w) -> None:
    if isinstance(w, tk.Text):
        w.tag_add("sel", "1.0", "end-1c")
        w.mark_set("insert", "end-1c")
    else:
        w.selection_range(0, "end")
        w.icursor("end")


def field_menu(event, menu_factory):
    """The menu of one field; returns "break" so no other right-click binding runs."""
    w = event.widget
    if isinstance(w, str):
        return None
    if isinstance(w, tk.Misc) and w.winfo_class() == "TCombobox" and not _editable(w):
        return None                         # a pick list: nothing to type, its own click opens it
    try:
        w.focus_set()
    except tk.TclError:
        pass
    edit, sel = _editable(w), _has_selection(w)
    menu = menu_factory(w.winfo_toplevel())

    def do(virtual):
        return lambda: w.event_generate(virtual)
    for label, acc, cmd, on in (("Cut", hostos.key_label("Ctrl+X"), do("<<Cut>>"), edit and sel),
                                ("Copy", hostos.key_label("Ctrl+C"), do("<<Copy>>"), sel),
                                ("Paste", hostos.key_label("Ctrl+V"), do("<<Paste>>"), edit and _clipboard_text(w))):
        menu.add_command(label=label, accelerator=acc, command=cmd, state="normal" if on else "disabled")
    menu.add_separator()
    menu.add_command(label="Select all", accelerator=hostos.key_label("Ctrl+A"), command=lambda: select_all(w))
    menu.tk_popup(event.x_root, event.y_root)
    return "break"
