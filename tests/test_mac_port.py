# tags: mac, photocraft
"""The macOS branches (docs/plan/mac.md M1, 29.11.): system flags, the folder opener, the clipboard through Pillow and
osascript, PhotoCraft.app, lsof for ports and the ComfyUI folder, setup-mac.sh and PxC.command. Runs on any system with
fakes; nothing real is started. The real check is the MacBook test in docs/plan/mac.md ("Bestandsaufnahme").

    python tests/test_mac_port.py
"""
import io
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image  # noqa: E402

from pccomfy import clipboard as cb  # noqa: E402
from pccomfy import comfydir, hostos, launcher, portowner  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Done:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


def check_flags():
    assert hostos.IS_MAC == (sys.platform == "darwin")
    assert [hostos.IS_WINDOWS, hostos.IS_LINUX, hostos.IS_MAC].count(True) == 1
    assert hostos.opener(windows=True, mac=False) == "explorer"
    assert hostos.opener(windows=False, mac=True) == "open"
    assert hostos.opener(windows=False, mac=False) == "xdg-open"
    seen = []
    assert hostos.open_folder("/x", popen=lambda args: seen.append(args)) is True
    assert seen == [[hostos.opener(), "/x"]]
    # the resize grip: an X cursor name Tk on macOS may not know would stop the window; Aqua Tk 9.0.4 takes
    # "bottom_right_corner" (Mac VM 8.12.), "size_nw_se" it refuses
    src = (ROOT / "pccomfy" / "hostos.py").read_text(encoding="utf-8")
    assert 'GRIP_CURSOR = "size_nw_se" if IS_WINDOWS else "bottom_right_corner"' in src


def check_clipboard(tmp: Path):
    real = (cb._mac, cb._pillow_grab, cb._mac_run, cb.shutil.which)
    try:
        cb._mac = lambda: True
        cb.shutil.which = lambda name: "/usr/bin/" + name if name == "osascript" else None
        assert cb.available()
        assert cb._linux_backends() == [] or sys.platform.startswith("linux")      # never xclip on a Mac (XQuartz)

        # a copied picture: Pillow's reader gives it
        pic = Image.new("RGB", (6, 4), (1, 2, 3))
        cb._pillow_grab = lambda: pic
        cb._mac_run = lambda script: (_ for _ in ()).throw(AssertionError("not needed"))
        assert cb.read_image() is pic
        # a file copied in Finder: AppleScript gives its path
        f = tmp / "copied.png"
        Image.new("RGB", (3, 3), (9, 9, 9)).save(f)
        cb._pillow_grab = lambda: None
        cb._mac_run = lambda script: str(f) if "«class furl»" in script else None
        got = cb.read_image()
        assert got is not None and got.size == (3, 3)
        cb._mac_run = lambda script: str(tmp / "notes.txt")
        assert cb.read_image() is None
        cb._pillow_grab = lambda: (_ for _ in ()).throw(OSError("osascript failed"))
        cb._mac_run = lambda script: None
        assert cb.read_image() is None

        # writing: a PNG in a temp file that AppleScript reads as «class PNGf», the file is gone afterwards
        seen = {}

        def fake_run(script):
            path = script.split('POSIX file "', 1)[1].split('"', 1)[0]
            seen["script"], seen["path"] = script, path
            with Image.open(path) as im:
                seen["size"], seen["mode"] = im.size, im.mode
            return ""
        cb._mac_run = fake_run
        assert cb.write_image(Image.new("RGBA", (5, 2), (0, 0, 0, 0))) is True
        assert "set the clipboard to (read (POSIX file" in seen["script"] and "«class PNGf»" in seen["script"]
        assert seen["size"] == (5, 2) and seen["mode"] == "RGBA"       # PNG keeps transparency
        assert not Path(seen["path"]).exists()
        cb._mac_run = lambda script: None
        assert cb.write_image(pic) is False
        cb.shutil.which = lambda name: None
        assert cb.write_image(pic) is False and cb.read_image() is None
    finally:
        cb._mac, cb._pillow_grab, cb._mac_run, cb.shutil.which = real
    assert cb._applescript_str('a "b" \\c') == '"a \\"b\\" \\\\c"'


def make_app(folder: Path, name: str, exe: str, plist: bool = True) -> Path:
    app = folder / name
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / exe).write_bytes(b"#!/bin/sh\n")
    os.chmod(app / "Contents" / "MacOS" / exe, 0o755)
    if plist:
        with open(app / "Contents" / "Info.plist", "wb") as fh:
            plistlib.dump({"CFBundleExecutable": exe}, fh)
    return app


def check_photocraft(tmp: Path):
    a = make_app(tmp, "PhotoCraft 0.23.1.app", "photocraft")
    b = make_app(tmp, "PhotoCraft 0.24.0.app", "PhotoCraft", plist=False)
    make_app(tmp, "Other.app", "other")
    assert launcher.app_binary(a) == str(a / "Contents" / "MacOS" / "photocraft")
    assert launcher.app_binary(b) == str(b / "Contents" / "MacOS" / "PhotoCraft")
    assert launcher.app_binary(tmp) is None and launcher.app_binary(tmp / "missing.app") is None
    assert launcher._find_photocraft_mac([tmp, tmp / "missing"]) == str(b / "Contents" / "MacOS" / "PhotoCraft")
    assert launcher._find_photocraft_mac([tmp / "missing"]) is None
    # $PHOTOCRAFT may name the bundle or the binary
    old = os.environ.get("PHOTOCRAFT")
    try:
        os.environ["PHOTOCRAFT"] = str(a)
        assert launcher._find_photocraft_mac() == str(a / "Contents" / "MacOS" / "photocraft")
        os.environ["PHOTOCRAFT"] = str(b / "Contents" / "MacOS" / "PhotoCraft")
        assert launcher._find_photocraft_mac() == os.environ["PHOTOCRAFT"]
    finally:
        os.environ.pop("PHOTOCRAFT", None) if old is None else os.environ.__setitem__("PHOTOCRAFT", old)
    # no shortcut command on macOS: the starter is PxC.command
    real = launcher.IS_MAC
    try:
        launcher.IS_MAC = True
        assert launcher.main_shortcut("/nowhere") == 0
    finally:
        launcher.IS_MAC = real


def check_lsof(tmp: Path):
    assert portowner.lsof_pids("123\n456\n") == [123, 456] and portowner.lsof_pids("") == []
    calls = []

    def run(args, **kw):
        calls.append(args)
        return Done("4242\n")
    assert portowner._mac_pid(7878, run=run) == 4242
    assert calls[0] == ["lsof", "-nP", "-iTCP:7878", "-sTCP:LISTEN", "-t"]
    assert portowner._mac_pid(7878, run=lambda a, **k: Done("")) is None
    assert portowner._mac_pid(7878, run=lambda a, **k: (_ for _ in ()).throw(OSError())) is None

    assert comfydir.lsof_cwd("p4242\nfcwd\nn/Users/me/ComfyUI\n") == "/Users/me/ComfyUI" and comfydir.lsof_cwd("") == ""
    comfy = tmp / "ComfyUI"
    (comfy / "models").mkdir(parents=True)
    (comfy / "main.py").write_text("", encoding="utf-8")

    def run2(args, **kw):
        if args[0] == "lsof" and "-t" in args:
            return Done("4242\n")
        if args[0] == "ps":
            return Done("/opt/venv/bin/python main.py --listen\n")
        if args[0] == "lsof" and "-d" in args:
            return Done(f"p4242\nfcwd\nn{comfy}\n")
        raise AssertionError(args)
    assert comfydir._find_root_mac(8188, run=run2) == comfy
    assert comfydir._find_root_mac(8188, run=lambda a, **k: Done("")) is None


def check_scripts():
    setup = (ROOT / "setup-mac.sh").read_text(encoding="utf-8")
    start = (ROOT / "PxC.command").read_text(encoding="utf-8")
    for name, text in (("setup-mac.sh", setup), ("PxC.command", start)):
        assert text.startswith("#!/usr/bin/env bash\n"), name
        assert "\r" not in text, f"{name}: LF only"
        assert "readlink -f" not in text.replace("no readlink -f", "").replace("without readlink -f", ""), \
            f"{name}: readlink -f is missing before macOS 12.3"
        for bash4 in ("declare -A", "mapfile", "readarray", ",,}", "^^}"):
            assert bash4 not in text, f"{name}: {bash4} needs bash 4, macOS has 3.2"
    assert "python.org" in setup and "find_photocraft" in setup and "chmod +x" in setup and "Darwin" in setup
    assert 'exec "$PY" pxc.pyw "$@"' in start
    assert "./setup-mac.sh" in (ROOT / "pccomfy" / "update.py").read_text(encoding="utf-8")
    assert "*.command text eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    bash = shutil.which("bash")
    if bash and os.name == "nt":
        # Windows: System32\bash.exe and WindowsApps\bash.exe are WSL and fail without a
        # Linux distribution (PC B, 30.11.); use Git's bash or skip the syntax check.
        low = bash.lower()
        if "\\system32\\" in low or "\\windowsapps\\" in low:
            git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
            bash = str(git_bash) if git_bash.exists() else None
    if bash:
        for name in ("setup-mac.sh", "PxC.command"):
            done = subprocess.run([bash, "-n", name], cwd=ROOT, capture_output=True, text=True)
            assert done.returncode == 0, f"{name}: {done.stderr}"
    git = shutil.which("git")
    if git:
        out = subprocess.run([git, "ls-files", "-s", "setup-mac.sh", "PxC.command"], cwd=ROOT, capture_output=True, text=True).stdout
        for line in out.splitlines():           # tracked: must be executable, or Finder cannot start it
            assert line.startswith("100755"), line


def main():
    check_flags()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        check_clipboard(tmp)
    with tempfile.TemporaryDirectory() as d:
        check_photocraft(Path(d))
    with tempfile.TemporaryDirectory() as d:
        check_lsof(Path(d))
    check_scripts()
    print("mac port ok")


if __name__ == "__main__":
    main()
