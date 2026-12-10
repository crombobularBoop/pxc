"""Start PhotoCraft with the control channel and then the PxC window, like the starter .bat but without a console
window, from a desktop shortcut with PhotoCraft's icon (Windows; user 28.10., option B).

    python -m pccomfy shortcut --photocraft "C:\\path\\to\\photocraft.exe"

creates the shortcut "PxC" on the desktop; it runs `pxc.pyw --photocraft <path>` with pythonw.exe.
Without --photocraft the exe is searched in the usual places (find_photocraft), else asked once; setup-windows.bat does this
at its end (user 30.10.).

Linux (PLAN.md 18c, stage e): the same command writes a menu entry instead, ~/.local/share/applications/pxc.desktop,
which runs `python pxc.pyw --photocraft <binary>`; `pxc.sh` starts it from a terminal. The binary is
called `photocraft` there (PATH, /opt, ~/Applications, ...). The Windows code above and below is unchanged.

macOS (docs/plan/mac.md M1, 29.11., untested on a real Mac): PhotoCraft is an app bundle (`/Applications/PhotoCraft.app`);
the binary in `Contents/MacOS` is started with the same arguments. No shortcut command there: `setup-mac.sh` and
`PxC.command` (double-click in Finder) start it.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import config as cfgmod
from .appname import APP_NAME
from .hostos import IS_MAC, IS_WINDOWS

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "pxc.pyw"


# ---------- helpers (from autostart.py, removed 16.11.: the start goes only through the shortcut, user's choice) ----------

def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def bundled_python(root: Path = ROOT, windows: bool = IS_WINDOWS, windowed: bool = True) -> str:
    """The Python of the portable ZIP in <folder>/python (docs/plan/portable.md PT2), or "" when there is none (a normal
    install: setup-windows.bat or setup-linux.sh with .venv). Windows: pythonw.exe (no console window) or python.exe."""
    folder = Path(root) / "python"
    if windows:
        names = (["pythonw.exe"] if windowed else []) + ["python.exe"]
    else:
        names = ["bin/python3", "bin/python"]
    for name in names:
        if (folder / name).is_file():
            return str(folder / name)
    return ""


def pythonw() -> str:
    """The Python of the portable folder (bundled_python); else pythonw.exe next to the interpreter of data/python.txt
    (no console window), else next to this one."""
    own = bundled_python()
    if own:
        return own
    for py in (_python_txt(), sys.executable):
        if py:
            w = Path(py).with_name("pythonw.exe")
            if w.exists():
                return str(w)
    return sys.executable


def _python_txt() -> str:
    """UTF-8 since 8.11.; an older setup-windows.bat wrote it in the console code page (oem), read that too."""
    try:
        raw = (cfgmod.CONFIG_DIR / "python.txt").read_bytes()
    except OSError:
        return ""
    try:
        return raw.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return raw.decode("oem" if sys.platform == "win32" else "latin-1", errors="replace").strip()
NAME = APP_NAME
LEGACY_SHORTCUT = "PhotoCraft AI.lnk"          # the shortcut of older versions, removed when the new one is made
LEGACY_DESKTOP = "photocraft-ai.desktop"      # the menu entry of older versions, same
DESKTOP_FILE = "pxc.desktop"
WAIT_S = 30.0       # as the .bat: 150 tries of 0.2 s


class LaunchError(Exception):
    pass


def exe_name() -> str:
    return "photocraft.exe" if IS_WINDOWS else "photocraft"


FLATPAK_ID = "ai.storyteller.photocraft"
FLATPAK_PREFIX = "flatpak:"       # "path" of a Flatpak install: `flatpak:ai.storyteller.photocraft` (Linux only)


def is_flatpak(exe: str) -> bool:
    return bool(exe) and exe.startswith(FLATPAK_PREFIX)


def photocraft_args(exe: str, cfg: dict) -> list[str]:
    """The command line the starter .bat uses: control port, token file, the exchange folder for reading and writing.
    A Flatpak install (`flatpak:<id>`) runs as `flatpak run --filesystem=... <id>`: the sandbox sees only Pictures and
    Documents, so the folders of the token file and the exchange are opened for this one run (PhotoCraft docs: it
    creates a missing token file itself, but only where it may write)."""
    pcc = cfg["photocraft"]
    xch = str(Path(pcc["exchange_dir"]).expanduser())       # Linux: "~/.cache/..." (no shell here, PhotoCraft would take "~" literally)
    token = str(Path(pcc["token_file"]).expanduser())
    if is_flatpak(exe):
        head = ["flatpak", "run", f"--filesystem={Path(token).parent}", f"--filesystem={xch}", exe[len(FLATPAK_PREFIX):]]
    else:
        head = [exe]
    return head + ["--control", str(int(pcc["port"])), "--control-token-file", token,
                   "--automation-read-root", xch, "--automation-write-root", xch]


def photocraft_cwd() -> Path:
    """The folder PhotoCraft starts in: the user's Pictures folder (home when it is missing). PhotoCraft saves a new,
    never saved picture into the folder it started in; it was the PxC folder before (user 26.11.: "Bilder-Ordner")."""
    from .hostos import pictures_dir
    p = pictures_dir()
    return p if p.is_dir() else Path.home()


def start_photocraft(exe: str, cfg: dict, is_open=None, popen=subprocess.Popen, sleep=time.sleep, wait_s: float = WAIT_S):
    """Start PhotoCraft unless its control port is open already, then wait for the port. Raises LaunchError."""
    pcc = cfg["photocraft"]
    host, port = pcc["host"], int(pcc["port"])
    is_open = is_open or (lambda: port_open(host, port))
    if is_open():
        return False                      # running with the control channel: only the window is missing
    if IS_MAC and exe:
        exe = app_binary(Path(exe)) or exe                                 # a .app bundle: the program inside it
    if not exe or not (is_flatpak(exe) or Path(exe).exists()):
        raise LaunchError(f"PhotoCraft not found:\n{exe or '(no path given; use --photocraft or set PHOTOCRAFT)'}")
    Path(pcc["exchange_dir"]).expanduser().mkdir(parents=True, exist_ok=True)
    Path(pcc["token_file"]).expanduser().parent.mkdir(parents=True, exist_ok=True)      # Flatpak: the folder must exist to be opened
    kw = {} if IS_WINDOWS else {"start_new_session": True}                # Linux: PhotoCraft outlives the terminal
    popen(photocraft_args(exe, cfg), cwd=str(photocraft_cwd()), close_fds=True, **kw)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if is_open():
            return True
        sleep(0.2)
    raise LaunchError(f"PhotoCraft did not open the control port {port}.\n"
                      "Is another PhotoCraft already running? Close it and start again.")


def launch(exe: str) -> int:
    cfg = cfgmod.load()
    if not exe:          # Linux; and the portable "Start PxC.bat" on Windows (PhotoCraft next to the folder, docs/plan/portable.md)
        exe = find_photocraft() or ""
        pcc = cfg["photocraft"]
        if not exe and not IS_WINDOWS and not IS_MAC and not port_open(pcc["host"], int(pcc["port"])):
            hint = not_executable_hint()                 # Linux: ask once and keep the answer (issue pxc #8)
            if hint:
                _error(hint)
                return 1
            exe = ask_photocraft() or ""
            remember_photocraft(exe)
    try:
        start_photocraft(exe, cfg)
    except LaunchError as e:
        _error(str(e))
        return 1
    from .gui import run_gui
    return run_gui(cfg)


def _error(text: str):
    """No console: the message in a small dialog."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(NAME, text, parent=root)
        root.destroy()
    except Exception:  # noqa: BLE001  (no Tk: nothing more to show)
        pass


# ---------- the shortcut ----------

def shortcut_spec(exe: str, name: str = NAME) -> dict:
    """What the shortcut holds: pythonw.exe runs pxc.pyw with the PhotoCraft path; PhotoCraft's icon."""
    return {"name": name, "target": pythonw(), "args": f'"{SCRIPT}" --photocraft "{exe}"',
            "workdir": str(ROOT), "icon": f"{exe},0"}


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def create_shortcut(exe: str, name: str = NAME, folder: str | None = None) -> Path:
    """The .lnk on the user's desktop (the real desktop folder, also when OneDrive moves it), via WScript.Shell.
    `folder`: somewhere else instead (the tests)."""
    spec = shortcut_spec(exe, name)
    where = _ps_quote(folder) if folder else "[Environment]::GetFolderPath('Desktop')"
    ps = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "       # the path comes back as UTF-8 (umlauts in the user name)
          f"$d = {where}; "
          f"$p = Join-Path $d ({_ps_quote(spec['name'])} + '.lnk'); "
          f"$o = Join-Path $d {_ps_quote(LEGACY_SHORTCUT)}; if (Test-Path -LiteralPath $o) {{ Remove-Item -LiteralPath $o -Force }}; "
          "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($p); "
          f"$s.TargetPath = {_ps_quote(spec['target'])}; $s.Arguments = {_ps_quote(spec['args'])}; "
          f"$s.WorkingDirectory = {_ps_quote(spec['workdir'])}; $s.IconLocation = {_ps_quote(spec['icon'])}; "
          "$s.Description = 'PhotoCraft with PxC'; $s.Save(); $p")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=60)
    if out.returncode != 0:
        raise LaunchError(out.stderr.strip() or "could not create the shortcut")
    lines = out.stdout.strip().splitlines()
    if not lines:           # PowerShell ended without error but named no file (issue pxc #7)
        raise LaunchError(out.stderr.strip() or "PowerShell did not name the shortcut it created")
    return Path(lines[-1])


def _version(folder: Path) -> tuple:
    """The numbers in a folder name ("photocraft-0.17.0-windows-x64-portable" -> (0, 17, 0, 64)), to take the newest."""
    return tuple(int(n) for n in re.findall(r"\d+", folder.name))


def find_photocraft(roots: list[Path] | None = None) -> str | None:
    """photocraft.exe in the usual places: next to this folder (portable copies), Program Files, the user's Programs
    folder, Downloads and Desktop. Several copies: the one with the highest version in its folder name."""
    if IS_MAC:
        return _find_photocraft_mac(roots)
    if not IS_WINDOWS:
        return _find_photocraft_linux(roots)
    if roots is None:
        home = Path.home()
        env = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)")]
        local = Path(os.environ.get("LOCALAPPDATA", home)) / "Programs"
        # the MSI installs to %LOCALAPPDATA%\Programs\ArtCraft\PhotoCraft (per user; checked 5.11., 0.20.2) or the same under Program Files
        roots = [ROOT.parent] + [Path(e) for e in env if e] + [Path(e) / "ArtCraft" for e in env if e] + [local, local / "ArtCraft",
                                                              home / "Downloads", home / "Desktop"]
    found = []
    for root in roots:
        try:
            for d in root.iterdir():
                if d.is_dir() and "photocraft" in d.name.lower() and (d / "photocraft.exe").is_file():
                    found.append(d)
        except OSError:
            continue
    return str(max(found, key=_version) / "photocraft.exe") if found else None


LINUX_PATH_KEY = "photocraft_path"      # the settings key of the path the user chose (Linux, issue pxc #8)
NOT_EXECUTABLE: list[Path] = []         # AppImages the last search found without the execute bit
QUOTES = "\"'"                          # stripped from a path typed in the terminal


def linux_roots() -> list[Path]:
    """Where an AppImage or a PhotoCraft folder is looked for: next to this folder, /opt, the home folder itself,
    ~/Applications (AppImageLauncher), ~/AppImages (Gear Lever), ~/.local/opt, ~/.local/bin, ~/bin, Downloads, Desktop."""
    home = Path.home()
    return [ROOT.parent, Path("/opt"), home, home / "Applications", home / "AppImages", home / ".local" / "opt",
            home / ".local" / "bin", home / "bin", home / "Downloads", home / "Desktop"]


def chmod_hint(path) -> str:
    return f'Make it executable with:  chmod +x "{path}"'


def not_executable_hint() -> str:
    """The hint for an AppImage that was found but cannot run yet; empty when there is none."""
    if not NOT_EXECUTABLE:
        return ""
    return f"Found {NOT_EXECUTABLE[0]}, but it is not executable. {chmod_hint(NOT_EXECUTABLE[0])}"


def remember_photocraft(exe: str) -> None:
    """Linux: keep the path the user chose, so the next start finds it (issue pxc #8). Windows keeps the path in its
    shortcut as before."""
    if IS_WINDOWS or IS_MAC or not exe:
        return
    try:
        cfgmod.set_setting(LINUX_PATH_KEY, exe)
    except OSError:
        pass


def _find_photocraft_linux(roots: list[Path] | None = None) -> str | None:
    """The `photocraft` binary: $PHOTOCRAFT, then PATH (/usr/bin ...), then folders with "photocraft" in their name under the
    usual roots (next to this folder, /opt, ~/Applications, ~/.local/opt, ~/.local/bin, ~/bin, Downloads, Desktop), then a photocraft*.AppImage
    or a plain executable file `photocraft` there (~/.local/bin is not in PATH everywhere, e.g. Arch; found by the install matrix 8.11.).
    With `roots` only those are searched (the tests). Several copies: the highest version in the folder name (a plain file has none).
    The path the user chose once (LINUX_PATH_KEY, issue pxc #8: an AppImage elsewhere) comes right after $PHOTOCRAFT; an
    AppImage without the execute bit is not taken but kept in `NOT_EXECUTABLE` for the hint."""
    if roots is None:
        env = os.environ.get("PHOTOCRAFT")
        if env and (is_flatpak(env) or Path(env).is_file()):
            return env
        chosen = cfgmod.get_setting(LINUX_PATH_KEY)
        if isinstance(chosen, str) and chosen and (is_flatpak(chosen) or Path(chosen).is_file()):
            return chosen
        on_path = shutil.which("photocraft")
        if on_path:
            return on_path
        roots = linux_roots()
    found = []
    NOT_EXECUTABLE.clear()
    for root in roots:
        try:
            for d in root.iterdir():
                name = d.name.lower()
                if "photocraft" not in name:
                    continue
                if d.is_dir() and (d / "photocraft").is_file() and os.access(d / "photocraft", os.X_OK):
                    found.append((_version(d), d / "photocraft"))
                elif d.is_file() and name.endswith(".appimage"):
                    if os.access(d, os.X_OK):
                        found.append((_version(d), d))
                    else:
                        NOT_EXECUTABLE.append(d)                  # downloaded, never made executable (issue pxc #8)
                elif d.is_file() and name == "photocraft" and os.access(d, os.X_OK):
                    found.append(((), d))                        # the binary itself, without a version in its name
        except OSError:
            continue
    if found:
        return str(max(found, key=lambda f: f[0])[1])
    return _find_flatpak() if roots is None else None


def app_binary(app: Path) -> str | None:
    """The program inside a macOS app bundle: CFBundleExecutable of Contents/Info.plist, else the one executable file in
    Contents/MacOS whose name has "photocraft" in it, else the only one there. None when `app` is no bundle."""
    if not (app.suffix.lower() == ".app" and app.is_dir()):
        return None
    macos = app / "Contents" / "MacOS"
    try:
        import plistlib
        with open(app / "Contents" / "Info.plist", "rb") as fh:
            name = plistlib.load(fh).get("CFBundleExecutable")
        if name and (macos / name).is_file():
            return str(macos / name)
    except Exception:          # noqa: BLE001  (no or a broken Info.plist: look into the folder)
        pass
    try:
        files = sorted(f for f in macos.iterdir() if f.is_file() and os.access(f, os.X_OK))
    except OSError:
        return None
    named = [f for f in files if "photocraft" in f.name.lower()]
    pick = named or (files if len(files) == 1 else [])
    return str(pick[0]) if pick else None


def _find_photocraft_mac(roots: list[Path] | None = None) -> str | None:
    """macOS: $PHOTOCRAFT (the binary or the .app), then a `*PhotoCraft*.app` in /Applications, ~/Applications, next to this
    folder, Downloads and Desktop; the binary inside it. Several copies: the highest version in the bundle name."""
    if roots is None:
        env = os.environ.get("PHOTOCRAFT")
        if env:
            got = app_binary(Path(env)) or (env if Path(env).is_file() else None)
            if got:
                return got
        home = Path.home()
        roots = [Path("/Applications"), home / "Applications", ROOT.parent, home / "Downloads", home / "Desktop"]
    found = []
    for root in roots:
        try:
            for d in root.iterdir():
                if "photocraft" in d.name.lower() and d.suffix.lower() == ".app":
                    exe = app_binary(d)
                    if exe:
                        found.append((_version(d), exe))
        except OSError:
            continue
    return max(found, key=lambda f: f[0])[1] if found else None


def _find_flatpak(run=subprocess.run, which=shutil.which) -> str | None:
    """`flatpak:<id>` when PhotoCraft is installed as a Flatpak (`flatpak info` succeeds), else None."""
    if IS_WINDOWS or not which("flatpak"):
        return None
    try:
        done = run(["flatpak", "info", FLATPAK_ID], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return FLATPAK_PREFIX + FLATPAK_ID if done.returncode == 0 else None


def _desktop_arg(s: str) -> str:
    """One argument of an Exec line: always in double quotes; the characters " ` $ and backslash get a
    backslash, then every backslash is doubled (string value escaping), % becomes %% (field codes)."""
    s = re.sub(r'(["`$\\])', r"\\\1", s).replace("\\", "\\\\").replace("%", "%%")
    return f'"{s}"'


def desktop_entry(exe: str, python: str | None = None, name: str = NAME) -> str:
    """The text of the menu entry: runs pxc.pyw with the PhotoCraft path; StartupWMClass is the window's WM_CLASS."""
    exec_line = " ".join(_desktop_arg(a) for a in (python or bundled_python() or sys.executable, str(SCRIPT), "--photocraft", exe))
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}", "Comment=PhotoCraft with PxC",
             f"Exec={exec_line}", f"Path={ROOT}", "Terminal=false", "Categories=Graphics;", "StartupWMClass=pccomfy"]
    return "\n".join(lines) + "\n"


def _remove_legacy(path: Path):
    """Delete exactly this old file if it exists (nothing else)."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def create_desktop_entry(exe: str, name: str = NAME, folder: str | None = None) -> Path:
    """photocraft-ai.desktop in the user's applications folder (XDG_DATA_HOME), or in `folder` (the tests)."""
    if folder:
        where = Path(folder)
    else:
        where = Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser() / "applications"
    where.mkdir(parents=True, exist_ok=True)
    _remove_legacy(where / LEGACY_DESKTOP)
    path = where / DESKTOP_FILE
    path.write_text(desktop_entry(exe, name=name), encoding="utf-8")
    path.chmod(0o755)
    return path


def ask_photocraft() -> str | None:
    """No copy found: ask for photocraft.exe once (a file dialog); None when nothing is chosen or there is no Tk."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(title=f"Where is {exe_name()}?", filetypes=photocraft_filetypes())
        root.destroy()
        return path or None
    except Exception:  # noqa: BLE001  (no Tk: ask in the terminal on Linux)
        return _ask_in_terminal()


def photocraft_filetypes() -> list[tuple[str, str]]:
    """The file dialog's filter: Windows photocraft.exe; Linux also a PhotoCraft AppImage, and any file (issue pxc #8:
    the filter allowed only a file named "photocraft")."""
    if IS_WINDOWS:
        return [("PhotoCraft", exe_name())]
    return [("PhotoCraft", "photocraft *.AppImage *.appimage"), ("All files", "*")]


def _ask_in_terminal(read=input, tty=None) -> str | None:
    """Linux without a window (SSH, no Tk): the path typed in the terminal; None when nothing or no terminal."""
    if IS_WINDOWS:
        return None
    if not (sys.stdin.isatty() if tty is None else tty):
        return None
    try:
        typed = read(f"Path to PhotoCraft (the {exe_name()} binary or the AppImage; Enter to skip): ")
    except (EOFError, OSError):
        return None
    typed = typed.strip().strip(QUOTES)
    return str(Path(typed).expanduser()) if typed else None



def main_shortcut(exe: str | None = None, name: str = NAME) -> int:
    if IS_MAC:
        print("Not needed on macOS: start PxC with PxC.command (double-click in Finder or ./PxC.command)")
        return 0
    if not IS_WINDOWS and not sys.platform.startswith("linux"):
        print("Only on Windows and Linux.")
        return 1
    if not exe:
        exe = find_photocraft()
        if not exe:
            hint = "" if IS_WINDOWS else not_executable_hint()
            if hint:
                print(hint)
            exe = ask_photocraft()
        if not exe:
            print(f"{exe_name()} not found. Create the shortcut later: python -m pccomfy shortcut --photocraft <{exe_name()}>")
            return 1
        print(f"PhotoCraft: {exe}")
    if not (is_flatpak(exe) or Path(exe).exists()):
        print(f"PhotoCraft not found: {exe}")
        return 1
    if not IS_WINDOWS and not is_flatpak(exe) and not os.access(exe, os.X_OK):
        print(f"PhotoCraft cannot run: {exe} is not executable. {chmod_hint(exe)}")
        return 1
    remember_photocraft(exe)
    try:
        print(f"Created: {(create_shortcut if IS_WINDOWS else create_desktop_entry)(exe, name)}")
    except (LaunchError, OSError, subprocess.SubprocessError) as e:
        print(f"Error: {e}")
        return 1
    return 0
