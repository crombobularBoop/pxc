# tags: settings, window, sdxl
"""The height of the settings window (user 3.12., form A; replaces "always 700 px" of 20.11.), in the real Tk window (hidden):

* Model Links: as high as the open model page's content (with the head, the chips, the model field), at most 85 % of the
  work area's height; a longer page scrolls. The top edge stays where it stands (level with PxC); a window that would run
  under the taskbar moves up first. At least SET_MIN_H. It follows a model switch, a new drawing and added SDXL rows.
* Only the width can be dragged (the grip), and only the width is kept; Other settings has no grip and fits its content.
* The mouse wheel over an SDXL checkpoint dropdown scrolls the page, the checkpoint stays.

Skipped when Tk cannot open a window.

    python tests/test_settings_height.py
"""
import os
import shutil
import os
import sys

os.environ["PCCOMFY_SHOW_HIDDEN"] = "1"     # Ming (hidden for 1.3.0, 8.12.) is the short page here
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="pccomfy-setheight-"))
os.environ["PCCOMFY_HOME"] = str(TMP / "home")
os.environ["PCCOMFY_MODELS_DIR"] = str(TMP / "models")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, inventory, manifest, sdxl, ui_settings  # noqa: E402
import test_detection as td  # noqa: E402
from test_sdxl import SDXL_KEYS, st_file  # noqa: E402

NODES = {n for tab in manifest.TABS.values() for s in tab.modes.values() for n in s.nodes}
XL = ["juggernaut.safetensors", "other_xl.safetensors"]
AREA = [0, 0, 1920, 10 ** 5]          # the work area _monitor_at reports (changed by the checks)


def settle(app):
    for _ in range(4):
        app.root.update()


def height(app) -> int:
    return int(app._settings_win.winfo_height())


def main():
    # the rule as numbers: the content's height, at most 85 % of the area, at least the smallest height
    ch = ui_settings.content_height
    assert ui_settings.SET_MAX_SHARE == 0.85
    assert ch(600, 1040) == 600 and ch(1200, 1040) == 884 and ch(120, 1040, 300) == 300
    assert ch(1000, 1040 * 1.5 / 1.5) == 884          # 150 % on Full HD: the work area in pixels is what counts

    for name in XL:
        st_file(TMP / "models" / "checkpoints" / name, SDXL_KEYS)
    gui.winlink.available = lambda: False
    gui.App.refresh = lambda self: None
    gui.App._detect_async = lambda self: None
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app._comfy_root = Path("")
    app._monitor_at = lambda x, y, work=False: tuple(AREA)
    app.root.update()
    lists = td.full_lists()
    lists["checkpoint"] = list(XL)
    app._apply_refresh({"_detect": True, "_inv": inventory.Inventory(lists, NODES)})
    cfgmod.set_setting("settings_size3", [700, 1400])          # an old stored size: its height is ignored, its width kept
    app.root.withdraw()
    app.open_settings(focus="ming")
    win = app._settings_win
    settle(app)
    if not win.winfo_ismapped():          # under X11 the window of a hidden main window stays hidden: sizes need a shown one
        app.root.deiconify()
        win.deiconify()
        settle(app)
    top = app._set_place[1]
    assert top == app.root.winfo_rooty() and win.winfo_y() == top     # level with PxC
    assert win.winfo_width() == max(700, app._px(ui_settings.SET_MIN_W))

    # a short page (Ming): exactly as high as it needs, no empty room, no scroll bar
    short = app.settings_content_height()
    page = app._set_pages["ming"]
    assert height(app) == max(short, app._px(ui_settings.SET_MIN_H)), (height(app), short)
    assert page["cv"].winfo_height() == page["rows"].winfo_reqheight() and not page["sb"].shown
    assert app._px(ui_settings.SET_MIN_H) < short < app._px(700), short

    # a long page (Flux 3): higher; the top edge stays; back to Ming: short again
    app._select_model_tab("flux3")
    settle(app)
    long_ = app.settings_content_height()
    assert long_ > short and height(app) == long_ and win.winfo_y() == top, (long_, height(app), win.winfo_y())
    app._select_model_tab("ming")
    settle(app)
    assert height(app) == max(short, app._px(ui_settings.SET_MIN_H)) and win.winfo_y() == top

    # a smaller screen: Flux 3 stops at 85 % of the work area and scrolls
    AREA[3] = int(long_ * 0.9)
    app._select_model_tab("flux3")
    settle(app)
    cap = int(AREA[3] * ui_settings.SET_MAX_SHARE)
    assert height(app) == cap and app._set_pages["flux3"]["sb"].shown, (height(app), cap)
    # PxC low on the screen: the window moves up so it ends above the taskbar, and back down when the page is short
    app._set_place[1] = AREA[3] - app._px(100)
    app._settings_fit()
    settle(app)
    assert win.winfo_y() + height(app) <= AREA[3] and win.winfo_y() == AREA[3] - cap, (win.winfo_y(), height(app))
    app._set_place[1] = top
    app._settings_fit()
    settle(app)
    assert win.winfo_y() == top

    # SDXL: added rows make the page higher until the cap, then it scrolls; the wheel over a dropdown scrolls the page
    AREA[3] = 10 ** 5
    app._select_model_tab("sdxl")
    settle(app)
    before = height(app)
    for _ in range(3):
        app._sdxl_add.invoke()
        settle(app)
    assert height(app) > before, (height(app), before)
    AREA[3] = int(height(app) / ui_settings.SET_MAX_SHARE * 0.7)
    app._settings_fit()
    settle(app)
    sx = app._set_pages["sdxl"]
    assert sx["sb"].shown, "the SDXL page should scroll on the small screen"
    combo = app._sdxl_boxes[0][0]
    value = combo.get()
    assert combo.bind("<MouseWheel>"), "the dropdown has its own wheel binding"
    sx["cv"].yview_moveto(0)
    combo.event_generate("<MouseWheel>", delta=-120, when="now")
    settle(app)
    assert combo.get() == value, (combo.get(), value)              # the checkpoint stays ...
    assert sx["cv"].yview()[0] > 0, sx["cv"].yview()               # ... the page scrolled one step
    assert app._settings_scroll(type("E", (), {"num": 4, "delta": 0})()) == "break"
    AREA[3] = 10 ** 5

    # the grip: only the width; the width is kept, no height
    grip = app._set_grip
    assert grip.winfo_manager() == "place" and str(grip.cget("cursor")) == ui_settings.GRIP_W_CURSOR
    w0 = win.winfo_width()
    grip.event_generate("<ButtonPress-1>", rootx=500, rooty=500, x=1, y=1, when="now")
    grip.event_generate("<B1-Motion>", rootx=560, rooty=800, x=61, y=301, when="now")      # 300 px down: no higher
    settle(app)
    need = max(app.settings_content_height(), app._px(ui_settings.SET_MIN_H))
    assert win.winfo_width() == w0 + 60 and app._set_place[2] == w0 + 60, (win.winfo_width(), w0)
    assert height(app) == need, (height(app), need)          # the page's height (a wider page may wrap less), not the drag's
    # Other settings: no grip, as high as its content
    app.nb_settings.select(1)
    settle(app)
    other = app.settings_content_height()
    assert not grip.winfo_manager() and height(app) == max(other, app._px(ui_settings.SET_MIN_H)), (height(app), other)
    assert not app._other_page["sb"].shown
    app.nb_settings.select(0)
    settle(app)
    assert grip.winfo_manager() == "place"
    app._settings_close()
    assert cfgmod.get_setting(ui_settings.SET_WIDTH_KEY) == w0 + 60 and app._settings_width() == w0 + 60
    src = (ROOT / "pccomfy" / "ui_settings.py").read_text(encoding="utf-8")
    assert 'set_setting("settings_size3"' not in src            # the height is never stored again
    assert sdxl.entries(app.inv.sdxl_checkpoints())[:2] == XL

    app.root.destroy()
    shutil.rmtree(TMP, ignore_errors=True)
    print("ok settings height")


if __name__ == "__main__":
    main()
