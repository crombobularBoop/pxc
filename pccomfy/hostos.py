"""Which system the plugin runs on: the one place every platform branch asks (PLAN.md 18c).

The Windows branches are the code that always ran; a Linux branch is added next to it, never in its place, and a macOS
branch next to both (docs/plan/mac.md M1, 29.11.; untested on a real Mac). ``tests/test_platform_pins.py`` pins what each
system gets, ``tests/test_mac_port.py`` the macOS branches.
"""
from __future__ import annotations

import os
import re
import sys

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"

# Tk window arguments. Windows gets none (the code that always ran). Elsewhere the window manager needs a WM_CLASS: Tk sets
# none that is usable and WSLg's Weston drops the window without it ("does not have appId").
ROOT_KW = {} if IS_WINDOWS else {"className": "pccomfy"}
TOP_KW = {} if IS_WINDOWS else {"class_": "Pccomfy"}
# The bottom-right resize grip: X11 has no "size_nw_se". macOS: Tk there knows only a few X cursor names, an unknown one
# stops the window with a TclError; Aqua Tk 9.0.4 takes "bottom_right_corner" (Mac VM 8.12.), like X11.
GRIP_CURSOR = "size_nw_se" if IS_WINDOWS else "bottom_right_corner"
# the diagonal resize cursors (\ and /) of the Layout window's corner handles (LB1); Windows has its own names
DIAG_CURSORS = ("size_nw_se", "size_ne_sw") if IS_WINDOWS else ("bottom_right_corner", "bottom_left_corner")


# Right-click and Cmd shortcuts (docs/plan/mac.md M2, 3.12.). Only event strings and widget calls: no Tk import here.
# Windows and Linux bind exactly what they always bound (<Button-3>, <Control-…>). macOS: Aqua Tk 8.6 reports the right
# button as <Button-2> (Tk 9 as <Button-3>, so both), a one-button mouse or trackpad gives Ctrl-click; a shortcut is
# Cmd+key there, the Ctrl binding stays as well. Untested on a real Mac.

def right_click_seqs(mac: bool | None = None) -> tuple:
    """The event sequences of a right-click on this system (`mac` overrides the check, for the tests)."""
    if IS_MAC if mac is None else mac:
        return ("<Button-2>", "<Button-3>", "<Control-Button-1>")
    return ("<Button-3>",)


def bind_right_click(widget, func, add=None, cls: str | None = None, mac: bool | None = None) -> None:
    """Every right-click binding of PxC goes through here (`tests/test_mac_m2.py` checks that no raw <Button-3> is left).
    `cls`: bind_class on that widget class instead of the widget itself."""
    for seq in right_click_seqs(mac):
        if cls is None:
            widget.bind(seq, func, add)
        else:
            widget.bind_class(cls, seq, func, add)


def shortcut_seqs(seq: str, mac: bool | None = None) -> tuple:
    """A Ctrl shortcut (`<Control-…>`) and, on macOS, its Cmd twin (`<Command-…>`, Alt as Option)."""
    if not (IS_MAC if mac is None else mac) or "Control-" not in seq:
        return (seq,)
    return (seq, seq.replace("Control-", "Command-").replace("Alt-", "Option-"))


def bind_shortcut(widget, seq: str, func, add=None, mac: bool | None = None) -> None:
    """Binds a Ctrl shortcut on the widget, on macOS also as Cmd. A Mac twin Tk refuses is left out (never stops the window)."""
    first, *mac_twins = shortcut_seqs(seq, mac)
    widget.bind(first, func, add)
    for twin in mac_twins:
        try:
            widget.bind(twin, func, add)
        except Exception:
            pass


def key_label(text: str, mac: bool | None = None) -> str:
    """A shortcut as menus and tips show it: "Ctrl+C" on Windows and Linux, "Cmd+C" on macOS."""
    return text.replace("Ctrl+", "Cmd+") if (IS_MAC if mac is None else mac) else text


# macOS draws a changed -stylemask only with its next screen update: shown in the same moment, the old frame with its
# title bar was visible for a moment (Layout to Image, user 8.12.); the window is shown this much later
SHOW_AFTER_MS = 40


def keep_small_above_root(root, mac: bool | None = None) -> bool:
    """macOS: a small window (class Pccomfy, TOP_KW) is made topmost when it maps while the main window is, else it opens
    BEHIND it: Aqua Tk puts a topmost window on a higher window level, a new Toplevel stays on the normal one (Mac VM 8.12.:
    the model and function lists opened behind PxC). Not inside <Map> itself: measured in the VM (Tk 9.0.4), -topmost set
    there or after_idle is dropped (level 0); one event-loop turn later it holds and lift() puts it in front of the main
    window. Windows and Linux: nothing bound (returns False)."""
    if not (IS_MAC if mac is None else mac):
        return False

    def show(top):
        try:
            if top.winfo_exists():
                top.attributes("-alpha", 1.0)
        except Exception:
            pass

    def above(top):
        try:
            if not top.winfo_exists():
                return
            if getattr(top, "_pcc_plain", False):       # frameless(): the mask only holds when set after the window maps
                plain_now(top)
            elif top.wm_overrideredirect():
                square_popup(top)                       # a list or tooltip: no rounded corners
            if getattr(top, "_pcc_unlocked", False):    # Tk tied it to PxC again with this map: unlocked, it stays put (G53)
                mac_untie(str(top.title()))
            mac_no_shadow()             # every map: macOS turns the shadow (dark outline) on again after withdraw/deiconify
            if getattr(top, "_pcc_hidden", False):      # frameless(): shown only now, without the title bar
                top._pcc_hidden = False
                if not getattr(top, "_pcc_wait", False):    # a window PxC still places stays hidden (_side_visible shows it)
                    root.after(SHOW_AFTER_MS, lambda: show(top))    # on the root (test_tk_timers): show() checks top
            if root.attributes("-topmost"):
                top.attributes("-topmost", True)
                top.lift()
        except Exception:
            try:
                if getattr(top, "_pcc_hidden", False):  # never leave a window invisible
                    top._pcc_hidden = False
                    top.attributes("-alpha", 1.0)
            except Exception:
                pass

    def on_map(event):
        top = event.widget
        try:
            if top is root or str(top) == ".":
                root.after(1, mac_no_shadow)         # the main window: no dark outline either
                return
            root.after(1, lambda: above(top))          # on the root (test_tk_timers): above() checks top
        except Exception:
            pass

    root.bind_class(TOP_KW.get("class_", "Pccomfy"), "<Map>", on_map, "+")
    return True


def plain_now(top) -> bool:
    """macOS: takes the title bar off a mapped small window (frameless) and keeps its place: without the bar macOS leaves
    the content where it was, so the window sat lower by the bar's height (Mac VM 8.12.: Settings and Cut out opened too
    far down). Also takes the window shadow off (mac_no_shadow). True when the mask changed."""
    try:
        if not tuple(top.wm_attributes("-stylemask")):
            return False
        m = re.match(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", str(top.geometry()))
        natural = bool(m) and (int(m.group(1)), int(m.group(2))) == (int(top.winfo_reqwidth()), int(top.winfo_reqheight()))
        top.wm_attributes("-stylemask", ())
        if m and natural:
            # after the mask change Tk kept the height fixed (measured: 300x62 for 300x362 asked): "" lets the window
            # follow its content again (Layout had room left at the bottom, Cut out hid its options under the picture)
            top.geometry("")
            top.geometry(m.group(3) + m.group(4))
        elif m:
            top.geometry(f"{m.group(1)}x{m.group(2)}{m.group(3)}{m.group(4)}")     # a size PxC set stays
        mac_no_shadow()
        return True
    except Exception:
        return False


def square_popup(top) -> bool:
    """macOS: a list or tooltip (overrideredirect) without rounded corners. Aqua Tk gives such a window the mask
    closable, miniaturizable, resizable, docmodal and a see-through frame, which macOS draws with round corners (Mac VM
    8.12., user: "keines darf runde ecken haben"); an empty -stylemask makes it a plain opaque window. Measured: it keeps
    its place and still never becomes the key window (the keys stay where they were). True when the mask changed."""
    try:
        if not tuple(top.wm_attributes("-stylemask")):
            return False
        top.wm_attributes("-stylemask", ())
        return True
    except Exception:
        return False


def mac_no_shadow() -> int:
    """macOS: no window shadow for PxC's windows: with it a borderless window has a dark outline that Windows does not
    show (Mac VM 8.12.). Over the Objective-C runtime (NSApp.windows, setHasShadow:NO); the number of windows, 0 when
    it fails or elsewhere. Also gives each window whose first responder is the window itself its content view as the
    first responder: measured 8.12. (noResponderFor: hooked), every key in Layout, Cut out and the Settings reached no
    receiver there and macOS beeped (user: "ich höre ein piepsen")."""
    if not IS_MAC:
        return 0
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        vp, sel = ctypes.c_void_p, objc.sel_registerName
        obj = ctypes.CFUNCTYPE(vp, vp, vp)(addr)
        count = ctypes.CFUNCTYPE(ctypes.c_ulong, vp, vp)(addr)
        at = ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_ulong)(addr)
        set_bool = ctypes.CFUNCTYPE(None, vp, vp, ctypes.c_bool)(addr)
        app = obj(objc.objc_getClass(b"NSApplication"), sel(b"sharedApplication"))
        wins = obj(app, sel(b"windows"))
        n = int(count(wins, sel(b"count")))
        set_obj = ctypes.CFUNCTYPE(ctypes.c_bool, vp, vp, vp)(addr)
        for i in range(n):
            win = at(wins, sel(b"objectAtIndex:"), i)
            set_bool(win, sel(b"setHasShadow:"), False)
            if obj(win, sel(b"firstResponder")) == win:
                set_obj(win, sel(b"makeFirstResponder:"), obj(win, sel(b"contentView")))
        return n
    except Exception:
        return 0


def mac_untie(title: str) -> int:
    """macOS: frees the small window titled `title` from the PxC window. Aqua Tk makes every `transient` window a child
    window (NSWindow addChildWindow:), and macOS moves a child window with its parent by itself: measured in the Mac VM
    9.12., an unlocked Layout window still went along with PxC (G53, user: "das fenster bewegt sich immer mit"). Tk ties it
    again on every map (withdraw/deiconify), so keep_small_above_root unties an unlocked window after each map. Returns
    the number of windows freed, 0 elsewhere or when it fails."""
    if not IS_MAC or not title:
        return 0
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        vp, sel = ctypes.c_void_p, objc.sel_registerName
        obj = ctypes.CFUNCTYPE(vp, vp, vp)(addr)
        send = ctypes.CFUNCTYPE(None, vp, vp, vp)(addr)
        text = ctypes.CFUNCTYPE(ctypes.c_char_p, vp, vp)(addr)
        count = ctypes.CFUNCTYPE(ctypes.c_ulong, vp, vp)(addr)
        at = ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_ulong)(addr)
        app = obj(objc.objc_getClass(b"NSApplication"), sel(b"sharedApplication"))
        wins = obj(app, sel(b"windows"))
        freed = 0
        for i in range(int(count(wins, sel(b"count")))):
            win = at(wins, sel(b"objectAtIndex:"), i)
            parent = obj(win, sel(b"parentWindow"))
            name = obj(win, sel(b"title"))
            if parent and name and (text(name, sel(b"UTF8String")) or b"").decode("utf-8", "replace") == title:
                send(parent, sel(b"removeChildWindow:"), win)
                freed += 1
        return freed
    except Exception:
        return 0


def mac_work_area() -> tuple | None:
    """macOS: (x0, y0, x1, y1) of the main screen without the menu bar and the Dock, in Tk's coordinates (top left 0, 0),
    from NSScreen visibleFrame. Without it PxC took the whole screen less a guessed Windows taskbar at the bottom, and a
    tall Cut out window moved up under the menu bar (Mac VM 9.12., G55: "cut out fenster startet zu weit oben"). None
    elsewhere or when it fails. NSRect is returned through objc_msgSend_stret on Intel, objc_msgSend on Apple chips."""
    if not IS_MAC:
        return None
    try:
        import ctypes
        import ctypes.util
        import platform

        class Rect(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
        vp, sel = ctypes.c_void_p, objc.sel_registerName
        addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        saddr = addr if platform.machine() == "arm64" else ctypes.cast(objc.objc_msgSend_stret, ctypes.c_void_p).value
        obj = ctypes.CFUNCTYPE(vp, vp, vp)(addr)
        rect = ctypes.CFUNCTYPE(Rect, vp, vp)(saddr)
        screens = obj(objc.objc_getClass(b"NSScreen"), sel(b"screens"))
        first = obj(screens, sel(b"firstObject")) if screens else None      # the one with the menu bar: Tk's 0, 0
        if not first:
            return None
        full, vis = rect(first, sel(b"frame")), rect(first, sel(b"visibleFrame"))
        if full.h <= 0 or vis.w <= 0 or vis.h <= 0:
            return None
        top = int(round(full.h - (vis.y + vis.h)))
        return int(round(vis.x)), top, int(round(vis.x + vis.w)), top + int(round(vis.h))
    except Exception:
        return None


def mac_tie(win, master) -> bool:
    """macOS: ties a freed small window to `master` again (locked again): Tk's `transient` makes it a child window, which
    also gives it the title bar back, so plain_now takes that off again at its place. False elsewhere or when it fails."""
    if not IS_MAC:
        return False
    try:
        win.transient(master)
        plain_now(win)
        return True
    except Exception:
        return False


def mac_no_titlebar(root) -> bool:
    """macOS: takes the title bar off the main window with Aqua Tk's -stylemask (an empty mask: borderless). Measured in
    the Mac VM 8.12. (Tk 9.0.4): the window loses its 32 px bar and stays the key window with the keys in its field,
    unlike an overrideredirect window. False when this Tk refuses it (then the title bar stays)."""
    try:
        root.wm_attributes("-stylemask", ())
        return True
    except Exception:
        return False


def frameless(win, mac: bool | None = None) -> str:
    """A small window (Settings, Layout, Queue, Tip of the day …) without a title bar. Windows and Linux: overrideredirect,
    as always. macOS: a normal window with an empty -stylemask, like the main window: measured in the Mac VM 8.12., an
    overrideredirect window there never becomes the key window (after a click into Layout, dragging PxC's header moved
    the Layout window) and has rounded corners. The mask is set by keep_small_above_root one event-loop turn after each
    <Map>: set before (here), `transient` and the mapping put "titled" back and the window stayed 1x1 px (Layout and Cut
    out seemed not to open). Until then the window is see-through (-alpha 0), so its title bar never shows. Returns
    "stylemask" (marked) or "override"."""
    if IS_MAC if mac is None else mac:
        try:
            win._pcc_plain = True
            try:                # invisible until the mask is off (user 8.12.: Settings showed its title bar for a moment)
                win.attributes("-alpha", 0.0)
                win._pcc_hidden = True
            except Exception:
                pass
            return "stylemask"
        except Exception:
            pass
    win.wm_overrideredirect(True)
    return "override"


def _user_dirs_value(text: str, key: str, home: str) -> str | None:
    """The value of ``key="..."`` in the text of an XDG user-dirs.dirs file ("$HOME" expanded), or None."""
    found = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(key + "="):
            continue
        val = line.split("=", 1)[1].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        val = val.replace("${HOME}", home).replace("$HOME", home)
        if val:
            found = val                    # the last assignment wins, like in a shell
    return found


# known folders of the Windows shell (KNOWNFOLDERID): Data1, Data2, Data3, Data4
FOLDERID_DOWNLOADS = (0x374DE290, 0x123F, 0x4565, (0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7D))
FOLDERID_PICTURES = (0x33E28130, 0x4E1E, 0x4676, (0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB))


def _windows_downloads() -> str | None:
    """The Downloads folder from the shell (SHGetKnownFolderPath), also when the user moved it. None if the call fails."""
    return _windows_known_folder(FOLDERID_DOWNLOADS)


def _windows_known_folder(folder_id) -> str | None:
    """A known folder of the shell (SHGetKnownFolderPath), also when the user moved it. None if the call fails."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        d1, d2, d3, d4 = folder_id
        guid = GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))
        shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ptr = ctypes.c_void_p()
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr))
        try:
            if hr == 0 and ptr.value:
                return ctypes.wstring_at(ptr.value) or None
        finally:
            if ptr.value:
                ole32.CoTaskMemFree(ptr)
    except Exception:
        pass
    return None


def downloads_dir():
    """The user's Downloads folder (a pathlib.Path; never created here)."""
    from pathlib import Path
    home = Path.home()
    if IS_WINDOWS:
        p = _windows_downloads()
        return Path(p) if p else home / "Downloads"
    env = os.environ.get("XDG_DOWNLOAD_DIR")
    if env:
        return Path(env).expanduser()
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config")) / "user-dirs.dirs"
    try:
        val = _user_dirs_value(cfg.read_text(encoding="utf-8", errors="replace"), "XDG_DOWNLOAD_DIR", str(home))
    except OSError:
        val = None
    return Path(val) if val else home / "Downloads"


def pictures_dir():
    """The user's Pictures folder (a pathlib.Path; never created here): Windows "Bilder"/"Pictures" from the shell, Linux
    XDG_PICTURES_DIR. PhotoCraft starts there, so a new picture it saves lands there (user 26.11.)."""
    from pathlib import Path
    home = Path.home()
    if IS_WINDOWS:
        p = _windows_known_folder(FOLDERID_PICTURES)
        return Path(p) if p else home / "Pictures"
    env = os.environ.get("XDG_PICTURES_DIR")
    if env:
        return Path(env).expanduser()
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config")) / "user-dirs.dirs"
    try:
        val = _user_dirs_value(cfg.read_text(encoding="utf-8", errors="replace"), "XDG_PICTURES_DIR", str(home))
    except OSError:
        val = None
    return Path(val) if val else home / "Pictures"


def open_folder(path, popen=None) -> bool:
    """Shows a folder in the file manager: Explorer on Windows, Finder (``open``) on macOS, xdg-open elsewhere (user 28.11.,
    "Open PxC folder"). False when it could not be started."""
    import subprocess
    try:
        if IS_WINDOWS and popen is None:
            os.startfile(str(path))          # noqa: S606 (a folder of PxC itself)
        else:
            (popen or subprocess.Popen)([opener(), str(path)])
        return True
    except (OSError, AttributeError):
        return False


def opener(windows: bool = IS_WINDOWS, mac: bool = IS_MAC) -> str:
    """The program that shows a folder or a page: explorer (Windows), open (macOS), xdg-open (Linux)."""
    return "explorer" if windows else ("open" if mac else "xdg-open")
