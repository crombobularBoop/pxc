# tags: window
"""A opens and closes the Advanced settings (user 29.11.: "introduce shortcut "A" to open and close advanced settings"),
like Q the queue: typed into a field it stays a letter; with Ctrl or Alt held, or while the window is minimised, it does
nothing. On Windows the state bit 0x8 is NumLock, so it must not block the key there.

    python tests/test_adv_key.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from pccomfy.gui_modes import ModeMixin

    src = (ROOT / "pccomfy" / "gui.py").read_text(encoding="utf-8")
    assert '"<KeyPress-a>", "<KeyPress-A>"' in src and "self._adv_key" in src, "A is not bound in the plugin window"

    def fake(cls="TFrame", system="win32", minimized=False):
        n = {"toggled": 0}
        w = SimpleNamespace(winfo_class=lambda: cls)
        root = SimpleNamespace(focus_get=lambda: w, tk=SimpleNamespace(call=lambda *a: system))
        f = SimpleNamespace(root=root, _minimized=minimized, n=n)
        f._toggle_advanced = lambda: n.__setitem__("toggled", n["toggled"] + 1)
        return f

    def press(f, state=0):
        return ModeMixin._adv_key(f, SimpleNamespace(state=state))

    f = fake()
    assert press(f) == "break" and f.n["toggled"] == 1             # opens
    assert press(f) == "break" and f.n["toggled"] == 2             # and closes again
    assert press(f, 0x8) == "break" and f.n["toggled"] == 3        # Windows: NumLock on does not block it
    for cls in ("Text", "TEntry", "TSpinbox", "TCombobox", "Entry", "Listbox"):
        g = fake(cls)
        assert press(g) is None and g.n["toggled"] == 0, cls        # typing: just a letter
    for state in (0x4, 0x20000):                                    # Ctrl+A, Alt+A on Windows
        g = fake()
        assert press(g, state) is None and g.n["toggled"] == 0, hex(state)
    g = fake(system="x11")
    assert press(g, 0x8) is None and g.n["toggled"] == 0            # Alt on X11 (Mod1)
    assert press(g, 0x10) == "break" and g.n["toggled"] == 1        # NumLock on X11 (Mod2) does not block it
    g = fake(minimized=True)
    assert press(g) is None and g.n["toggled"] == 0                 # minimised to the header: nothing to open
    print("ok: A toggles the Advanced settings, not while typing")


if __name__ == "__main__":
    main()
