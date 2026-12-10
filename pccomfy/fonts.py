"""The window font: Inter, the font of PhotoCraft itself, shipped in pccomfy/assets/fonts (SIL OFL 1.1, OFL-Inter.txt).

Tk cannot open a font file. On Windows AddFontResourceExW with FR_PRIVATE adds the files for this process only (no
installation, no admin rights); it must run before Tk asks for its first font. When that fails (another system, a
missing file), the window keeps Segoe UI. On Linux the files go into the process's own fontconfig; that needs a Tk with Xft
(the Python of the distribution, python3-tk; the Tk inside uv's standalone Python has only X core fonts and shows "fixed").
On macOS Core Text registers them for the process (docs/plan/mac.md M2); without them the window uses Helvetica.
"""
from __future__ import annotations

import os
from pathlib import Path

from .hostos import IS_LINUX, IS_MAC, IS_WINDOWS

DIR = Path(__file__).resolve().parent / "assets" / "fonts"
FILES = ("Inter-Regular.ttf", "Inter-SemiBold.ttf")    # family "Inter" and "Inter SemiBold" (our bold)
FR_PRIVATE = 0x10


def _load_fontconfig() -> bool:
    """Linux: add the files to this process's own fontconfig (FcConfigAppFontAddFile), the counterpart of FR_PRIVATE: nothing is
    installed and no other program sees them. Tk draws through Xft, which asks fontconfig."""
    try:
        import ctypes
        import ctypes.util
        lib = ctypes.CDLL(ctypes.util.find_library("fontconfig") or "libfontconfig.so.1")
        add = lib.FcConfigAppFontAddFile
        add.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
        add.restype = ctypes.c_int
        return all((DIR / f).exists() and add(None, str(DIR / f).encode()) for f in FILES)
    except Exception:
        return False


def _load_coretext() -> bool:
    """macOS: register the files for this process only (CTFontManagerRegisterFontsForURL, scope "process"), the counterpart of
    FR_PRIVATE: nothing is installed. Tk on macOS draws with Core Text and finds the family by name (M2, 3.12.; untested on a
    real Mac)."""
    try:
        import ctypes
        import ctypes.util
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        ct = ctypes.CDLL(ctypes.util.find_library("CoreText"))
        make_url = cf.CFURLCreateFromFileSystemRepresentation
        make_url.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool)
        make_url.restype = ctypes.c_void_p
        register = ct.CTFontManagerRegisterFontsForURL
        register.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)
        register.restype = ctypes.c_bool
        cf.CFRelease.argtypes = (ctypes.c_void_p,)
        ok = True
        for f in FILES:
            path = str(DIR / f).encode()
            url = make_url(None, path, len(path), False) if (DIR / f).exists() else None
            if not url:
                return False
            ok = bool(register(url, 1, None)) and ok          # 1 = kCTFontManagerScopeProcess
            cf.CFRelease(url)
        return ok
    except Exception:
        return False


def load() -> bool:
    """Add the Inter files for this process; True when all of them were added."""
    if os.environ.get("PCCOMFY_NO_INTER") or not (IS_WINDOWS or IS_LINUX or IS_MAC):
        return False
    if IS_LINUX:
        return _load_fontconfig()
    if IS_MAC:
        return _load_coretext()
    try:
        import ctypes
        add = ctypes.windll.gdi32.AddFontResourceExW
        add.argtypes = (ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p)
        return all((DIR / f).exists() and add(str(DIR / f), FR_PRIVATE, None) > 0 for f in FILES)
    except Exception:
        return False
