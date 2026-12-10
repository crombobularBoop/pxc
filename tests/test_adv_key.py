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
    assert "self._bind_letter_keys(self.root)" in src, "Q, A, C, L are not bound in the plugin window"
    assert ("a", "_adv_key") in ModeMixin.LETTER_KEYS, "A is not one of the letter keys"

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
    # C opens Cut out, L the Layout window in Layout to Image (G11, user 2.12.); the same guard as A
    assert dict(ModeMixin.LETTER_KEYS) == {"q": "_queue_key", "a": "_adv_key", "c": "_cut_key", "l": "_layout_key"}

    def opener(mode="layout", cls="TFrame", minimized=False):
        f = fake(cls, minimized=minimized)
        f.v_mode = SimpleNamespace(get=lambda: mode)
        f.opened = []
        f._pick_win = f._layout_win = None
        f._alive = lambda w: w is not None
        f.open_pick = lambda: (f.opened.append("cut"), setattr(f, "_pick_win", "cut win"))
        f.open_layout = lambda: (f.opened.append("layout"), setattr(f, "_layout_win", "layout win"))
        f._pick_close = lambda: (f.opened.append("cut closed"), setattr(f, "_pick_win", None))
        f._ly_close = lambda: (f.opened.append("layout closed"), setattr(f, "_layout_win", None))
        f._letter_key_ok = lambda e=None: ModeMixin._letter_key_ok(f, e)
        return f

    f = opener()
    assert ModeMixin._cut_key(f, SimpleNamespace(state=0)) == "break" and f.opened == ["cut"]
    assert ModeMixin._layout_key(f, SimpleNamespace(state=0)) == "break" and f.opened == ["cut", "layout"]
    f = opener(mode="t2i")
    assert ModeMixin._layout_key(f, SimpleNamespace(state=0)) is None and f.opened == []      # L only in Layout to Image
    assert ModeMixin._cut_key(f, SimpleNamespace(state=0)) == "break" and f.opened == ["cut"]
    for g in (opener(cls="Text"), opener(minimized=True)):
        assert ModeMixin._cut_key(g, SimpleNamespace(state=0)) is None
        assert ModeMixin._layout_key(g, SimpleNamespace(state=0)) is None and g.opened == []
    g = opener()
    assert ModeMixin._cut_key(g, SimpleNamespace(state=0x4)) is None and g.opened == []       # Ctrl+C stays copy
    # G18 (user 3.12.): a second C closes Cut out, a second L the Layout window, a third opens them again
    h = opener()
    for _ in range(3):
        assert ModeMixin._cut_key(h, SimpleNamespace(state=0)) == "break"
        assert ModeMixin._layout_key(h, SimpleNamespace(state=0)) == "break"
    assert h.opened == ["cut", "layout", "cut closed", "layout closed", "cut", "layout"], h.opened
    # G19 (user 3.12.): the same four keys in any window of PxC, both cases
    bound = {}
    win = SimpleNamespace(bind=lambda key, fn, add=None: bound.setdefault(key, fn))
    k = opener()
    k._queue_key = k._adv_key = k._cut_key = k._layout_key = lambda e=None: "break"
    k.LETTER_KEYS = ModeMixin.LETTER_KEYS
    ModeMixin._bind_letter_keys(k, win)
    assert sorted(bound) == sorted(f"<KeyPress-{c}>" for c in "qQaAcClL"), sorted(bound)
    for name in ("gui_batch.py", "ui_settings.py"):
        assert "self._bind_letter_keys(win)" in (ROOT / "pccomfy" / name).read_text(encoding="utf-8"), name
    assert 'at="beside", keys=False' in src, "the close question takes no letter keys"
    print("ok: A toggles the Advanced settings, C and L open and close their windows, in every PxC window, not while typing")


if __name__ == "__main__":
    main()
