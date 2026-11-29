# tags: release
"""setup-windows.bat finds Python only when it is really there (bug report 26.11., docs/plan/setup-python.md): with
only Python 3.10, the old py launcher prints its list of installed Pythons (" -3.10-64 *") instead of a path; the
setup took that line as the Python, never said "not found" and printed "Created." for a venv that failed.
Since 26.11. (choice B) Windows takes Python 3.10 too, like Linux; older ones count as "not found".

Runs the real batch file with /check /nopause, a fake py.exe and a PATH without any other Python (Windows only):
 1. py knows no 3.10+ (default 3.9, the launcher list for every version): the setup says "not found"
 2. py knows only 3.10: the setup uses it
 3. py knows 3.12 (the Python running this test): the setup uses it
 4. py -3.12 starts a Python that says it is 3.9: the version check refuses it, "not found"
And without running: "Created." stands only behind the check that the venv's python.exe exists.
The fake is an .exe (pip's distlib launcher, no new dependency): a py.bat would never return to the setup.

    python tests/test_setup_windows_python.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAT = ROOT / "setup-windows.bat"
NOT_FOUND = "Python 3.10 or newer with tkinter was not found."

# The fake launcher: for the version KNOWN it runs the code in this Python (as version AS), for no version it acts as
# the default Python 3.9, for any other version it prints what the old py launcher prints (its list of Pythons).
FAKE_PY = '''#!python
import sys
KNOWN, AS = {known!r}, {as_!r}
args = sys.argv[1:]
version = args.pop(0) if args and args[0].startswith("-3.") else None
if version is not None and version != KNOWN:
    print("Requested Python version not installed, use -0 for available pythons", file=sys.stderr)
    print("Installed Pythons found by py Launcher for Windows")
    print(" -3.10-64 *")
    sys.exit(103)
if version is None:
    AS = (3, 9, 18)
if AS:
    sys.version_info = AS
if args[:1] == ["-c"]:
    exec(args[1])
'''


def make_py(bindir, known=None, as_=None):
    from pip._vendor.distlib.scripts import ScriptMaker
    src = Path(bindir).parent / "src"
    src.mkdir()
    (src / "py").write_text(FAKE_PY.format(known=known, as_=as_), encoding="utf-8")
    maker = ScriptMaker(str(src), str(bindir))
    maker.executable = sys.executable
    maker.make("py")


def run_setup(tmp, known=None, as_=None):
    tmp = Path(tmp)
    (tmp / "app").mkdir()
    shutil.copy(BAT, tmp / "app" / "setup-windows.bat")
    (tmp / "bin").mkdir()
    make_py(tmp / "bin", known, as_)
    env = dict(os.environ)
    env.pop("PYTHON", None)
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    env["PATH"] = f"{tmp / 'bin'};{system32}"          # no C:\Windows (real py.exe), no other Python
    env["USERPROFILE"] = str(tmp)                       # no miniconda3 there
    r = subprocess.run(["cmd", "/c", str(tmp / "app" / "setup-windows.bat"), "/check", "/nopause"],
                       capture_output=True, env=env, cwd=tmp, timeout=120)
    # cmd's echo writes in the console's code page, or in Windows' own without a console (the install matrix, which runs
    # in "Plugin Ordner Jörg Ä"): read it the same way, or a path with umlauts never matches (29.11.)
    import ctypes
    k = ctypes.windll.kernel32
    cp = f"cp{k.GetConsoleOutputCP() or k.GetACP()}"
    return (r.stdout + r.stderr).decode(cp, "replace")


def main():
    fails = []
    text = BAT.read_text(encoding="utf-8")

    # "Created." only when the venv's python.exe is there, otherwise the venv error
    if not re.search(r'if exist "%PYRUN%" \(echo Created\.\) else \(goto :venvfail\)', text):
        fails.append('"Created." is not behind the check that %PYRUN% exists')
    if "\n:venvfail" not in text:
        fails.append(":venvfail label missing")

    if sys.platform != "win32":
        print("test_setup_windows_python: static checks only (not Windows)")
    else:
        using = f"Using Python: {sys.executable}"
        cases = (("only 3.9", {}, NOT_FOUND, "Using Python"),
                 ("only 3.10", {"known": "-3.10", "as_": (3, 10, 11)}, using, NOT_FOUND),
                 ("3.12 there", {"known": "-3.12"}, using, NOT_FOUND),
                 ("3.9 answers for 3.12", {"known": "-3.12", "as_": (3, 9, 18)}, NOT_FOUND, "Using Python"))
        for name, kw, want, unwanted in cases:
            with tempfile.TemporaryDirectory() as tmp:
                out = run_setup(tmp, **kw)
            if want not in out or unwanted in out:
                fails.append(f"{name}: expected {want!r} and no {unwanted!r}; output:\n{out}")

    if fails:
        print("FAIL")
        for f in fails:
            print("  " + f)
        return 1
    print("test_setup_windows_python: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
