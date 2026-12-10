# tags: mac, window
"""macOS step M2 (docs/plan/mac.md, 3.12.): right-click, Cmd shortcuts, Inter and the scale on a Mac, with Windows and Linux
unchanged. Every right-click binding goes through ``hostos.bind_right_click`` (no raw <Button-3> left in pccomfy/); on a
simulated Mac it binds <Button-2>, <Button-3> and <Control-Button-1>, elsewhere only <Button-3>. A Ctrl shortcut gets its
<Command-…> twin only on a Mac. Runs on any system with fakes; the real check is the Mac test in docs/plan/mac.md.

    python tests/test_mac_m2.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pccomfy import fonts, hostos  # noqa: E402

PKG = ROOT / "pccomfy"


class FakeWidget:
    """Records bind and bind_class calls; `refuse` makes bind fail for sequences containing that text (Tk's TclError)."""

    def __init__(self, refuse=None):
        self.calls, self.refuse = [], refuse

    def bind(self, seq, func, add=None):
        if self.refuse and self.refuse in seq:
            raise RuntimeError("bad event " + seq)
        self.calls.append(("bind", seq, add))

    def bind_class(self, cls, seq, func, add=None):
        self.calls.append(("bind_class", cls, seq, add))


def check_no_raw_right_click():
    """No module binds <Button-3> (or <Button-2>, <3>) by itself: all of them go through the helper."""
    raw = re.compile(r"""["']<(?:Button-[23]|ButtonPress-[23]|[23])>["']""")
    left = []
    for f in sorted(PKG.glob("*.py")):
        if f.name == "hostos.py":
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if raw.search(code):
                left.append(f"{f.name}:{n}: {line.strip()}")
    assert not left, "right-click bound past hostos.bind_right_click:\n" + "\n".join(left)
    uses = sum(f.read_text(encoding="utf-8").count("bind_right_click(") for f in PKG.glob("*.py") if f.name != "hostos.py")
    assert uses >= 12, uses       # gui, gui_layout, gui_pick, gui_queuewin (3), gui_theme (2), stylegrid (2), textkeys, ui_settings


def check_no_raw_ctrl_letter_binding():
    """A Ctrl+letter or Ctrl+Enter binding written out in a .bind call goes through bind_shortcut (gets its Cmd twin)."""
    raw = re.compile(r"""\.bind\(\s*["']<Control-(?:[A-Za-z]|Shift-[A-Za-z]|Return|KP_Enter|Alt-Return|ButtonPress-1)>""")
    left = []
    for f in sorted(PKG.glob("*.py")):
        if f.name == "hostos.py":
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if raw.search(line.split("#", 1)[0]):
                left.append(f"{f.name}:{n}: {line.strip()}")
    assert not left, "Ctrl shortcut without its Cmd twin:\n" + "\n".join(left)


def check_right_click_helper():
    for mac, want in ((True, ("<Button-2>", "<Button-3>", "<Control-Button-1>")), (False, ("<Button-3>",))):
        assert hostos.right_click_seqs(mac) == want
        w = FakeWidget()
        hostos.bind_right_click(w, print, add="+", mac=mac)
        assert w.calls == [("bind", s, "+") for s in want], w.calls
        w = FakeWidget()
        hostos.bind_right_click(w, print, add="+", cls="TLabel", mac=mac)
        assert w.calls == [("bind_class", "TLabel", s, "+") for s in want], w.calls
        w = FakeWidget()
        hostos.bind_right_click(w, print, mac=mac)                   # without add: replaces, as before
        assert all(c[2] is None for c in w.calls)
    # this machine: Windows and Linux keep exactly the one binding they always had
    if not hostos.IS_MAC:
        assert hostos.right_click_seqs() == ("<Button-3>",)


def check_shortcuts():
    assert hostos.shortcut_seqs("<Control-c>", mac=False) == ("<Control-c>",)
    assert hostos.shortcut_seqs("<Control-c>", mac=True) == ("<Control-c>", "<Command-c>")
    assert hostos.shortcut_seqs("<Control-Shift-S>", mac=True) == ("<Control-Shift-S>", "<Command-Shift-S>")
    assert hostos.shortcut_seqs("<Control-Alt-Return>", mac=True) == ("<Control-Alt-Return>", "<Command-Option-Return>")
    assert hostos.shortcut_seqs("<Escape>", mac=True) == ("<Escape>",)
    w = FakeWidget()
    hostos.bind_shortcut(w, "<Control-z>", print, mac=False)
    assert w.calls == [("bind", "<Control-z>", None)]
    w = FakeWidget()
    hostos.bind_shortcut(w, "<Control-z>", print, add="+", mac=True)
    assert w.calls == [("bind", "<Control-z>", "+"), ("bind", "<Command-z>", "+")]
    w = FakeWidget(refuse="Command")                                # a Mac twin Tk refuses never stops the window
    hostos.bind_shortcut(w, "<Control-z>", print, mac=True)
    assert w.calls == [("bind", "<Control-z>", None)]
    if not hostos.IS_MAC:
        assert hostos.shortcut_seqs("<Control-v>") == ("<Control-v>",)
        assert hostos.key_label("Ctrl+C") == "Ctrl+C"
    assert hostos.key_label("Ctrl+C", mac=True) == "Cmd+C"
    assert hostos.key_label("Ctrl+C", mac=False) == "Ctrl+C"


def check_font_and_scale():
    real = (fonts.IS_WINDOWS, fonts.IS_LINUX, fonts.IS_MAC, fonts._load_coretext)
    try:
        fonts.IS_WINDOWS, fonts.IS_LINUX, fonts.IS_MAC = False, False, True
        fonts._load_coretext = lambda: "coretext"
        assert fonts.load() == "coretext"                           # a Mac loads Inter through Core Text
    finally:
        fonts.IS_WINDOWS, fonts.IS_LINUX, fonts.IS_MAC, fonts._load_coretext = real
    if not hostos.IS_MAC:
        assert fonts._load_coretext() is False                      # no Core Text here: False, never an exception
    common = (PKG / "gui_common.py").read_text(encoding="utf-8")
    assert '("Segoe UI" if hostos.IS_WINDOWS else ("Helvetica" if hostos.IS_MAC else "Sans"))' in common
    theme = (PKG / "gui_theme.py").read_text(encoding="utf-8")
    assert "elif hostos.IS_MAC:\n                scale = own or 1.0" in theme.replace("\r\n", "\n")
    assert "uiscale.font_px_per_pt(now, start, scale, hostos.IS_LINUX, hostos.IS_MAC)" in theme     # macOS: x scale (8.12.)
    # Windows: the user's own choice only, relative to the display (unchanged)
    assert "scale = own * dpi / 96 if own else None" in theme


def check_small_windows_above_root():
    """Mac VM 8.12.: the lists opened behind the topmost main window. Only a Mac binds <Map> on the small windows' class;
    the main window creates the binding right after tk.Tk()."""
    w = FakeWidget()
    assert hostos.keep_small_above_root(w, mac=False) is False and w.calls == []
    assert hostos.keep_small_above_root(w, mac=True) is True
    assert w.calls == [("bind_class", "Pccomfy", "<Map>", "+")], w.calls
    gui = (PKG / "gui.py").read_text(encoding="utf-8")
    assert "self.root = tk.Tk(**hostos.ROOT_KW)\n        hostos.keep_small_above_root(self.root)" in gui


def check_mac_no_titlebar():
    """User 8.12. (probe A): on macOS the main window has no title bar (-stylemask, empty), not overrideredirect; Windows
    keeps overrideredirect, Linux its title bar."""
    class Win:
        def __init__(self, refuse=False):
            self.calls, self.refuse = [], refuse

        def wm_attributes(self, *a):
            if self.refuse:
                raise RuntimeError("bad attribute")
            self.calls.append(a)
    w = Win()
    assert hostos.mac_no_titlebar(w) is True and w.calls == [("-stylemask", ())], w.calls
    assert hostos.mac_no_titlebar(Win(refuse=True)) is False
    gui = (PKG / "gui.py").read_text(encoding="utf-8")
    assert ("self._frameless = (hostos.IS_WINDOWS or hostos.IS_MAC) and not os.environ.get(\"PCCOMFY_TITLEBAR\")\n"
            "        if self._frameless and hostos.IS_MAC:\n            self._frameless = hostos.mac_no_titlebar(self.root)\n"
            "        elif self._frameless:\n            self.root.wm_overrideredirect(True)") in gui


def check_small_windows_frameless():
    """Mac VM 8.12.: an overrideredirect small window never became the key window there (dragging PxC moved the Layout
    window) and had rounded corners. hostos.frameless: macOS an empty -stylemask, elsewhere overrideredirect as always;
    the Settings, the small windows and Tip of the day go through it. The head chips show no arrow on macOS."""
    class Win:
        def __init__(self):
            self.calls = []

        def wm_attributes(self, *a):
            self.calls.append(("attr",) + a)

        def wm_overrideredirect(self, on):
            self.calls.append(("override", on))
    w = Win()
    assert hostos.frameless(w, mac=False) == "override" and w.calls == [("override", True)]
    w = Win()       # macOS: only marked; keep_small_above_root sets the mask after <Map> (before, Tk put "titled" back)
    w.attributes = lambda *a: w.calls.append(("alpha",) + a)
    assert hostos.frameless(w, mac=True) == "stylemask" and w._pcc_plain is True
    assert w.calls == [("alpha", "-alpha", 0.0)] and w._pcc_hidden is True, w.calls    # see-through until the mask is off (8.12.)
    src = (PKG / "hostos.py").read_text(encoding="utf-8")
    assert 'if getattr(top, "_pcc_plain", False):' in src and 'top.wm_attributes("-stylemask", ())' in src
    above = src.split("    def above(top):", 1)[1].split("    def on_map(event):", 1)[0]
    assert "square_popup(top)" in above and "mac_no_shadow()" in above        # lists square; no outline on every map
    assert "root.after(SHOW_AFTER_MS, lambda: show(top))" in above and 'top.attributes("-alpha", 1.0)' in above   # shown again, also after an error
    assert 'if not getattr(top, "_pcc_wait", False):' in above                 # a window PxC still places stays hidden
    batch = (PKG / "gui_batch.py").read_text(encoding="utf-8")
    assert "win._pcc_wait = True" in batch and 'if getattr(win, "_pcc_hidden", False):' in batch
    for name in ("gui_batch.py", "ui_settings.py", "gui_tips.py"):
        assert "hostos.frameless(win)" in (PKG / name).read_text(encoding="utf-8"), name
    common = (PKG / "gui_common.py").read_text(encoding="utf-8")
    assert 'PICK_ARROW = "" if hostos.IS_MAC else' in common


def check_mac_place_shadow_cursor():
    """Mac VM 8.12.: without the title bar a small window opened lower by the bar's height (Settings, Cut out): plain_now
    puts it back where it was asked to be; the dark outline (window shadow) goes; a hand over the drop-downs: the arrow."""
    class Top:
        def __init__(self, mask):
            self.mask, self.calls = mask, []

        def wm_attributes(self, *a):
            if len(a) == 1:
                return self.mask
            self.calls.append(a)
            self.mask = a[1]

        def geometry(self, g=None):
            if g is None:
                return "300x200+650+200"
            self.calls.append(("geometry", g))

        def winfo_reqwidth(self):
            return 300

        def winfo_reqheight(self):
            return self.req_h
    t = Top(("titled",))
    t.req_h = 200            # its natural size: "" so it follows its content again, then the place
    assert hostos.plain_now(t) is True and t.calls == [("-stylemask", ()), ("geometry", ""), ("geometry", "+650+200")], t.calls
    t = Top(("titled",))
    t.req_h = 150            # a size PxC set: kept
    assert hostos.plain_now(t) is True and t.calls == [("-stylemask", ()), ("geometry", "300x200+650+200")], t.calls
    t = Top(())
    assert hostos.plain_now(t) is False and t.calls == []          # already without a bar: nothing moves
    if not hostos.IS_MAC:
        assert hostos.mac_no_shadow() == 0
    p = Top(("closable", "miniaturizable", "resizable", "docmodal"))     # a list (overrideredirect) as Aqua Tk makes it
    assert hostos.square_popup(p) is True and p.calls == [("-stylemask", ())], p.calls
    assert hostos.square_popup(p) is False and p.calls == [("-stylemask", ())]      # already square: nothing
    src = (PKG / "hostos.py").read_text(encoding="utf-8")
    # the keys of the small windows reached no receiver and macOS beeped (8.12.): their content view takes them
    assert 'sel(b"makeFirstResponder:"), obj(win, sel(b"contentView"))' in src
    assert "root.after(SHOW_AFTER_MS, lambda: show(top))" in src and hostos.SHOW_AFTER_MS >= 20   # no title-bar flash (timer on the root, 8.12.)
    theme = (PKG / "gui_theme.py").read_text(encoding="utf-8")
    # clam leaves the frame corners undrawn: on macOS an image puts the grey there (no black crosses, 8.12.)
    assert "self._mac_corners(s)" in theme and "def _mac_corners(self, s):" in theme
    assert ('s.element_create("Mac.corners", "image", img, border=1, padding=0, sticky="nswe", width=2, height=2)'
            in theme)
    # the corner image must not set the size: without width/height every button was 256 x 256 px (Mac, 8.12. evening)
    import tkinter as tk
    from tkinter import ttk
    from types import SimpleNamespace
    from pccomfy.gui_theme import ThemeMixin
    root = tk.Tk()
    try:
        root.withdraw()
        s = ttk.Style(root)
        s.theme_use("clam")
        me = SimpleNamespace(root=root, MAC_CORNER_STYLES=("TButton",), MAC_CORNER_PX=ThemeMixin.MAC_CORNER_PX)
        plain = ttk.Button(root, text="Go")
        plain.pack()
        root.update_idletasks()
        size = (plain.winfo_reqwidth(), plain.winfo_reqheight())
        ThemeMixin._mac_corners(me, s)
        assert s.layout("TButton")[0][0] == "Mac.corners"
        b = ttk.Button(root, text="Go")
        b.pack()
        root.update_idletasks()
        assert (b.winfo_reqwidth(), b.winfo_reqheight()) == size, ((b.winfo_reqwidth(), b.winfo_reqheight()), size)
    finally:
        root.destroy()
    assert "bar = (lambda n: max(1, self._px(n))) if hostos.IS_MAC else (lambda n: n)" in theme       # the run bar scales
    assert 'if hostos.IS_MAC:       # Mac VM 8.12.: a hand over the drop-downs' in theme
    assert 'self.root.option_add("*TCombobox.cursor", "arrow")' in theme


def check_real_tk():
    """On this system's Tk: a Label gets exactly the right-click sequences of its system."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as e:
        print(f"  (no Tk window: {e})")
        return
    try:
        root.withdraw()
        lab = tk.Label(root, text="x")
        hostos.bind_right_click(lab, lambda e: None)
        bound = set(lab.bind())
        if hostos.IS_MAC:
            assert {"<Button-2>", "<Button-3>", "<Control-Button-1>"} <= bound, bound
        else:
            assert bound == {"<Button-3>"}, bound
        hostos.bind_shortcut(lab, "<Control-z>", lambda e: None)
        assert ("<Command-Key-z>" in set(lab.bind())) == hostos.IS_MAC, lab.bind()
    finally:
        root.destroy()


def check_corner_grip():
    """G54 (Mac VM 9.12.): the ◢ grip of Layout, Cut out and the queue is in no font macOS uses, its stand-in (a white
    arrow in a grey box) lay over Generate; on macOS it is a drawn triangle of the given size, elsewhere the label."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as e:
        print(f"  (no Tk window: {e})")
        return
    from pccomfy import gui_common
    real = hostos.IS_MAC
    try:
        root.withdraw()
        hostos.IS_MAC = False
        lab = gui_common.corner_grip(root, "#ffffff", 10, 9)
        assert isinstance(lab, tk.Label) and lab.cget("text") == "◢", lab
        hostos.IS_MAC = True
        c = gui_common.corner_grip(root, "#ffffff", 10, 9)
        assert isinstance(c, tk.Canvas) and int(c.cget("width")) == 9 == int(c.cget("height")), c
        (item,) = c.find_all()
        assert c.type(item) == "polygon" and c.itemcget(item, "fill") == "#ffffff"
        assert int(c.cget("highlightthickness")) == 0 and c.cget("bg") == gui_common.BG
    finally:
        hostos.IS_MAC = real
        root.destroy()
    for f in ("gui_layout.py", "gui_pick.py", "gui_queuewin.py"):
        src = (ROOT / "pccomfy" / f).read_text(encoding="utf-8")
        assert "corner_grip(win, " in src and 'text="◢"' not in src, f"{f}: the corner grip is not the helper"


def check_work_area():
    """G55 (Mac VM 9.12.): the work area on macOS comes from NSScreen (no menu bar, no Dock), not from the whole screen
    less a guessed taskbar; a tall Cut out window went up under the menu bar."""
    import types
    from pccomfy import gui_prompt
    if not hostos.IS_MAC:
        assert hostos.mac_work_area() is None
    else:
        area = hostos.mac_work_area()
        assert area is not None and area[1] > 0 and area[2] > area[0] and area[3] > area[1], area
    root = types.SimpleNamespace(winfo_screenwidth=lambda: 1440, winfo_screenheight=lambda: 900)
    me = types.SimpleNamespace(root=root, _px=lambda n: n)
    import ctypes
    real = hostos.IS_MAC, hostos.mac_work_area, getattr(ctypes, "windll", None)
    try:
        hostos.IS_MAC = True
        hostos.mac_work_area = lambda: (0, 25, 1440, 830)
        ctypes.windll = None        # as on a Mac: no Windows API (on Windows it answers first, as always)
        assert gui_prompt.PromptMixin._monitor_at(me, 10, 10, work=True) == (0, 25, 1440, 830)
        assert gui_prompt.PromptMixin._monitor_at(me, 10, 10) == (0, 0, 1440, 900)      # the whole screen stays as it was
        hostos.mac_work_area = lambda: None
        assert gui_prompt.PromptMixin._monitor_at(me, 10, 10, work=True) == (0, 0, 1440, 900 - 56)
    finally:
        hostos.IS_MAC, hostos.mac_work_area = real[:2]
        if real[2] is not None:
            ctypes.windll = real[2]


def check_pick_list_padding():
    """G57 (Mac VM 9.12.: "die modelle keinen abstand zum linken rand des dropdowns"): the head lists never start closer
    to their left edge than the chip's own padding, even when the measured offset of the chip's text comes out near 0;
    a wider offset (Windows) stays as measured."""
    import types
    from pccomfy import gui_common, gui_modes

    class Menu:
        scale = 1.0
        pad_x = min_width = None

        def tk_popup(self, x, y):
            pass

    def run(req_w, text_w):
        widget = types.SimpleNamespace(cget=lambda k: "" if k == "image" else "Flux 3", winfo_reqwidth=lambda: req_w,
                                       winfo_width=lambda: req_w, winfo_rootx=lambda: 0, winfo_rooty=lambda: 0,
                                       winfo_height=lambda: 20)
        me = types.SimpleNamespace(root=None, _pick_measure=lambda t: text_w)
        menu = Menu()
        gui_modes.ModeMixin._menu_below(me, menu, widget)
        return menu.pad_x
    assert run(100, 100) == gui_common.PICK_PAD_X, run(100, 100)       # the Mac case: no room measured
    assert run(120, 100) == 9.0, run(120, 100)                          # 10 px each side: as measured (-1 for the border)


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("check_") and callable(fn):
            fn()
            print(f"  ok  {name}")
    print("test_mac_m2: all OK")


if __name__ == "__main__":
    main()
