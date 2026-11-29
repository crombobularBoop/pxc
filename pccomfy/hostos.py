"""Which system the plugin runs on: the one place every platform branch asks (PLAN.md 18c).

The Windows branches are the code that always ran; a Linux branch is added next to it, never in its place.
``tests/test_platform_pins.py`` pins what each system gets.
"""
from __future__ import annotations

import os
import sys

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")

# Tk window arguments. Windows gets none (the code that always ran). Elsewhere the window manager needs a WM_CLASS: Tk sets
# none that is usable and WSLg's Weston drops the window without it ("does not have appId").
ROOT_KW = {} if IS_WINDOWS else {"className": "pccomfy"}
TOP_KW = {} if IS_WINDOWS else {"class_": "Pccomfy"}
# The bottom-right resize grip: X11 has no "size_nw_se".
GRIP_CURSOR = "size_nw_se" if IS_WINDOWS else "bottom_right_corner"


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
    """Shows a folder in the file manager: Explorer on Windows, xdg-open elsewhere (user 28.11., "Open PxC folder").
    False when it could not be started."""
    import subprocess
    try:
        if IS_WINDOWS and popen is None:
            os.startfile(str(path))          # noqa: S606 (a folder of PxC itself)
        else:
            (popen or subprocess.Popen)(["explorer" if IS_WINDOWS else "xdg-open", str(path)])
        return True
    except (OSError, AttributeError):
        return False
