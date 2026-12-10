# tags: window, photocraft
"""winlink's hide / show of the plugin window with a Python <Unmap>/<Map> binding on it (2.12.): ShowWindow ran Tk's
window procedure inside the ctypes call with Python's lock released, the binding ran without it and PxC ended with
"PyEval_RestoreThread ... the GIL is released" after a click in PhotoCraft's title bar. Runs the real Win32Api in a
child process (a crash would end this test too); Windows only.

    python tests/test_winlink_show.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHILD = r'''
import sys, tkinter as tk
sys.path.insert(0, sys.argv[1])
from pccomfy import winlink
api = winlink.Win32Api()
root = tk.Tk()
root.wm_overrideredirect(True)
root.geometry("200x120+40+40")
tk.Entry(root).pack()
small = tk.Toplevel(root)
small.wm_overrideredirect(True)
small.geometry("80x60+260+40")
log = []
root.bind("<Unmap>", lambda e: (e.widget is root) and (small.withdraw(), log.append("u")), add="+")
root.bind("<Map>", lambda e: (e.widget is root) and (small.deiconify(), log.append("m")), add="+")
n = [0]
def step():
    n[0] += 1
    api.show(api.toplevel(root), n[0] % 2 == 0)
    if n[0] >= 20:
        root.after(200, lambda: (print("".join(log)), root.destroy()))
        return
    root.after(40, step)
root.after(200, step)
root.mainloop()
'''


def test_hide_with_unmap_binding():
    if sys.platform != "win32":
        print("skip (Windows only)")
        return
    r = subprocess.run([sys.executable, "-c", CHILD, str(ROOT)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, (r.returncode, r.stderr[-800:])
    assert "um" in r.stdout, r.stdout             # the bindings still ran: hidden and shown again
    print("ok hide with unmap binding")


if __name__ == "__main__":
    test_hide_with_unmap_binding()
    print("ok")
