"""The last Python calls before a hard crash (2.12.: pythonw ended with 0xc0000409 in ucrtbase a few seconds after each
start; faulthandler wrote nothing, because __fastfail passes Python by). Every call and every call into C code goes into
a ring of slots in a memory-mapped file: Windows writes its pages to disk even when the process dies on the spot.

On only while the switch file data/exchange/calltrace.on exists (costs time on every call). Read with
    python -m pccomfy.calltrace [file]       (the last calls, oldest first)
"""
from __future__ import annotations

import mmap
import os
import sys
import threading
import time
from pathlib import Path

SLOTS = 4000
SLOT = 200
_state: dict = {}


def switch_file(folder: Path) -> Path:
    return Path(folder) / "calltrace.on"


def start(folder: Path) -> Path | None:
    """Starts the trace into folder/calltrace.bin when folder/calltrace.on exists. Returns the file or None."""
    folder = Path(folder)
    if not switch_file(folder).exists() or _state:
        return None
    path = folder / "calltrace.bin"
    with open(path, "wb") as f:
        f.write(b"\0" * (SLOTS * SLOT))
    fh = open(path, "r+b")
    mm = mmap.mmap(fh.fileno(), SLOTS * SLOT)
    lock = threading.Lock()
    _state.update(fh=fh, mm=mm, n=0)
    t0 = time.monotonic()

    def prof(frame, event, arg):
        if event == "call":
            what = frame.f_code.co_name
        elif event == "c_call":
            what = "C " + str(getattr(arg, "__qualname__", None) or getattr(arg, "__name__", "?"))
        else:
            return
        try:
            code = frame.f_code
            line = (f"{time.monotonic() - t0:9.3f} {threading.get_ident() % 100000:5d} {what} "
                    f"{os.path.basename(code.co_filename)}:{frame.f_lineno} {code.co_name}")
            with lock:
                n = _state["n"] = _state["n"] + 1
                off = (n % SLOTS) * SLOT
                data = f"{n:010d} {line}".encode("utf-8", "replace")[:SLOT - 1]
                mm[off:off + SLOT] = data + b"\n" + b" " * (SLOT - 1 - len(data))
        except Exception:
            pass

    if hasattr(threading, "setprofile_all_threads"):
        threading.setprofile_all_threads(prof)
    else:
        threading.setprofile(prof)
    sys.setprofile(prof)
    return path


def stop() -> None:
    sys.setprofile(None)
    if hasattr(threading, "setprofile_all_threads"):
        threading.setprofile_all_threads(None)
    else:
        threading.setprofile(None)
    if _state:
        _state["mm"].flush()
        _state["mm"].close()
        _state["fh"].close()
        _state.clear()


def read(path: Path, last: int = 300) -> list[str]:
    """The slots that hold a call, oldest first; the last `last` of them."""
    raw = Path(path).read_bytes()
    rows = []
    for i in range(0, len(raw), SLOT):
        s = raw[i:i + SLOT].rstrip(b"\0 \n").decode("utf-8", "replace")
        if s and s[:10].isdigit():
            rows.append(s)
    rows.sort()
    return rows[-last:]


if __name__ == "__main__":
    from pccomfy import config
    f = Path(sys.argv[1]) if len(sys.argv) > 1 else config.EXCHANGE_DIR / "calltrace.bin"
    print("\n".join(read(f, int(sys.argv[2]) if len(sys.argv) > 2 else 300)))
