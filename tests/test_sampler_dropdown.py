# tags: window
"""The open sampler list is as wide as its longest name and ends at the field's right edge (user 29.11.: "dropdown breiter
machen, damit man die einträge lesen kann (an rechter dropdownfeldkante alignen)"): gui_common.widen_dropdown, used by
the Sampler box of the Advanced settings. With the real Tk.

    python tests/test_sampler_dropdown.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    import tkinter as tk
    from tkinter import ttk

    from pccomfy import gui
    from pccomfy.gui_common import widen_dropdown

    src = (Path(gui.__file__).read_text(encoding="utf-8"))
    assert "widen_dropdown(self.cb_sampler)" in src, "the Sampler box no longer widens its list"

    r = tk.Tk()
    r.geometry("+300+300")
    f = ttk.Frame(r)
    f.pack(padx=40, pady=40)
    names = ["euler", "dpmpp_2m_sde_gpu", "res_multistep_ancestral_cfg_pp"]
    cb = ttk.Combobox(f, width=8, values=names)
    cb.pack()
    widen_dropdown(cb)
    r.update()
    try:
        cb.tk.call("ttk::combobox::Post", cb)
        for _ in range(5):
            r.update()
        pd = cb.tk.call("ttk::combobox::PopdownWindow", cb)
        geo = str(cb.tk.call("wm", "geometry", pd))
        w, x = int(geo.split("x")[0]), int(geo.split("+")[1])
        lb = f"{pd}.f.l"
        longest = max(int(cb.tk.call("font", "measure", cb.tk.call(lb, "cget", "-font"), n)) for n in names)
        right = cb.winfo_rootx() + cb.winfo_width()
        assert w > cb.winfo_width(), (w, cb.winfo_width())          # wider than the narrow field
        assert w >= longest, (w, longest)                             # the longest name fits
        assert abs((x + w) - right) <= 1, (x, w, right)               # right edges in one line
    finally:
        try:
            cb.tk.call("ttk::combobox::Unpost", cb)
        except tk.TclError:
            pass
        r.destroy()
    print("ok: the sampler list is wide enough and right-aligned")
    # the list stays on its own monitor (user 9.12.: it opened on the other screen, left of the main one): the left
    # limit is that monitor's edge, never 0 for a point at negative x
    from pccomfy import gui_common
    assert gui_common.monitor_left(300, 300) <= 300
    import ctypes
    had = getattr(ctypes, "windll", None)
    try:
        ctypes.windll = None                      # no Windows API: no limit left of 0, 0 otherwise
        assert gui_common.monitor_left(-1800, 300) == -1800 and gui_common.monitor_left(300, 300) == 0
    finally:
        if had is not None:
            ctypes.windll = had
        else:
            del ctypes.windll
    print("ok: the list stays on its own monitor")


if __name__ == "__main__":
    main()
