# tags: mac, window
"""macOS: every ttk.Combobox opens our square PopMenu instead of the round macOS list (user 9.12.: "das ist nur ein thema
für den mac. es sind nur noch dropdowns in den settings rund"). Run here with mac=True on a real Tk root: a click on a
read-only box opens a PopMenu with its values, the chosen one in the accent colour; a choice sets the box and sends
<<ComboboxSelected>>; in a box you can type into, a click in the text keeps Tk's own behaviour, the arrow opens the list;
Windows and Linux bind nothing.

    python tests/test_mac_combobox_menus.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import tkinter as tk
    from tkinter import ttk
    _r = tk.Tk()
    _r.destroy()
except Exception as e:                      # no display / no Tk
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import popmenu  # noqa: E402
from pccomfy.gui_common import ACCENT  # noqa: E402


def main():
    root = tk.Tk()
    root.geometry("320x160+80+80")
    try:
        assert popmenu.combobox_menus(root, mac=False) is False
        assert not root.bind_class("TCombobox", "<ButtonPress-1>").count("combobox_menus")
        assert popmenu.combobox_menus(root, scale=lambda: 1.0, mac=True) is True

        picked = []
        ro = ttk.Combobox(root, values=["euler", "dpmpp_2m", "res_multistep"], state="readonly", width=14)
        ro.set("dpmpp_2m")
        ro.pack(pady=10)
        ro.bind("<<ComboboxSelected>>", lambda e: picked.append(ro.get()))
        typed = ttk.Combobox(root, values=["http://127.0.0.1:8188", "http://192.168.0.5:8188"], width=24)
        typed.set("http://127.0.0.1:8188")
        typed.pack()
        root.update()

        ro.event_generate("<ButtonPress-1>", x=10, y=5)
        root.update()
        menu = getattr(ro, "_pcc_list", None)
        assert menu is not None and menu._top is not None, "no PopMenu opened"
        assert [e.get("label") for e in menu.entries] == ["euler", "dpmpp_2m", "res_multistep"]
        assert menu.chosen_fg == ACCENT and ro._pcc_list_var.get() == "dpmpp_2m"
        assert menu.min_width == ro.winfo_width()
        assert abs(menu._top.winfo_rooty() - (ro.winfo_rooty() + ro.winfo_height())) <= 2      # under the field
        menu._choose(2)
        for _ in range(5):
            root.update()
        assert ro.get() == "res_multistep" and picked == ["res_multistep"], (ro.get(), picked)
        assert menu._top is None, "the menu stayed open"

        # Down opens it as well
        ro.focus_force()
        ro.event_generate("<KeyPress-Down>")
        root.update()
        assert ro._pcc_list._top is not None
        ro._pcc_list.unpost()
        root.update()

        # a box you can type into: a click in the text does not open the list, the arrow does
        typed.event_generate("<ButtonPress-1>", x=8, y=5)
        root.update()
        assert getattr(typed, "_pcc_list", None) is None, "a click in the text opened the list"
        w = typed.winfo_width()
        typed.event_generate("<ButtonPress-1>", x=w - 6, y=typed.winfo_height() // 2)
        root.update()
        assert "arrow" in str(typed.identify(w - 6, typed.winfo_height() // 2))
        assert typed._pcc_list._top is not None, "the arrow did not open the list"
        typed._pcc_list.unpost()

        # a greyed-out box opens nothing
        ro._pcc_list = None
        ro.state(["disabled"])
        ro.event_generate("<ButtonPress-1>", x=10, y=5)
        root.update()
        assert ro._pcc_list is None
    finally:
        root.destroy()
    print("ALL OK (mac combobox menus)")


if __name__ == "__main__":
    main()
