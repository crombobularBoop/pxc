# tags: release, linux, start
"""The portable folder (docs/plan/portable.md PT2): the Python in <folder>/python and the marker file portable.txt; a normal
install (setup scripts, .venv, data/python.txt) starts as before.

    python tests/test_portable.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pccomfy import config, launcher  # noqa: E402


def touch(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"")


def bundled_python_found():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        # a normal install has no python/ folder: nothing found, the old way stays
        assert launcher.bundled_python(root, windows=True) == ""
        assert launcher.bundled_python(root, windows=False) == ""
        touch(root / "python" / "python.exe")
        assert launcher.bundled_python(root, windows=True) == str(root / "python" / "python.exe")
        touch(root / "python" / "pythonw.exe")
        assert launcher.bundled_python(root, windows=True) == str(root / "python" / "pythonw.exe")      # no console window
        assert launcher.bundled_python(root, windows=True, windowed=False) == str(root / "python" / "python.exe")
        assert launcher.bundled_python(root, windows=False) == ""                                       # Linux: python/bin
        touch(root / "python" / "bin" / "python3")
        assert launcher.bundled_python(root, windows=False) == str(root / "python" / "bin" / "python3")


def pythonw_prefers_bundled():
    old = launcher.bundled_python
    try:
        launcher.bundled_python = lambda *a, **k: "X:\\PxC\\python\\pythonw.exe"
        assert launcher.pythonw() == "X:\\PxC\\python\\pythonw.exe"
        assert launcher.shortcut_spec("C:\\pc\\photocraft.exe")["target"] == "X:\\PxC\\python\\pythonw.exe"
        launcher.bundled_python = lambda *a, **k: ""
        assert launcher.pythonw() != ""                                 # the normal way: python.txt or this interpreter
    finally:
        launcher.bundled_python = old


def marker_moves_linux_data():
    # only paths are computed here (temp root, nothing written): without PCCOMFY_HOME, and testguard must not set one
    saved = os.environ.pop("PCCOMFY_HOME", None)
    os.environ["PCCOMFY_ALLOW_REAL_HOME"], allow = "1", os.environ.get("PCCOMFY_ALLOW_REAL_HOME")
    try:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            assert not config.is_portable(root)
            # Linux without the marker: ~/.config/pccomfy and ~/.cache (unchanged)
            linux = config._config_dir(root, windows=False)
            assert linux.name == "pccomfy" and root not in linux.parents
            assert config._exchange_dir(linux, root, windows=False) == Path("~/.cache/pccomfy/exchange").expanduser()
            # Windows: always <folder>/data, with or without the marker
            assert config._config_dir(root, windows=True) == root / "data"
            touch(root / config.PORTABLE_MARKER)
            assert config.is_portable(root)
            assert config._config_dir(root, windows=False) == root / "data"
            assert config._exchange_dir(root / "data", root, windows=False) == root / "data" / "exchange"
            assert config._config_dir(root, windows=True) == root / "data"
    finally:
        if saved is not None:
            os.environ["PCCOMFY_HOME"] = saved
        if allow is None:
            os.environ.pop("PCCOMFY_ALLOW_REAL_HOME")
        else:
            os.environ["PCCOMFY_ALLOW_REAL_HOME"] = allow
    # PCCOMFY_HOME still wins over the marker (tests and "test new user.bat")
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as home:
        touch(Path(d) / config.PORTABLE_MARKER)
        os.environ["PCCOMFY_HOME"], prev = home, os.environ.get("PCCOMFY_HOME")
        try:
            assert config._config_dir(Path(d), windows=False) == Path(home)
        finally:
            if prev is None:
                os.environ.pop("PCCOMFY_HOME")
            else:
                os.environ["PCCOMFY_HOME"] = prev


def this_repo_is_no_portable_folder():
    # the working folder and every normal install carry no marker; the portable build adds it (PT3)
    assert not (ROOT / config.PORTABLE_MARKER).exists()


def start_scripts_try_python_folder_first():
    sh = (ROOT / "pxc.sh").read_text(encoding="utf-8")
    assert "\r" not in sh
    assert sh.index("python/bin/python3") < sh.index(".venv/bin/python") < sh.index("${PYTHON:-python3}")
    if not (ROOT / "check-windows.bat").exists():          # private only: the release export leaves it out (29.11.)
        return
    bat = (ROOT / "check-windows.bat").read_bytes()
    assert b"\r\n" in bat and b"\n" not in bat.replace(b"\r\n", b"")      # cmd needs CRLF (labels)
    text = bat.decode("utf-8")
    assert text.index('if exist "python\\python.exe"') < text.index('if not exist "data\\python.txt"') < text.index("\r\n:run\r\n")


if __name__ == "__main__":
    bundled_python_found()
    pythonw_prefers_bundled()
    marker_moves_linux_data()
    this_repo_is_no_portable_folder()
    start_scripts_try_python_folder_first()
    print("portable: ok")
