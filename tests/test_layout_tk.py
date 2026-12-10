# tags: t2i, window
"""Layout to Image (LB1, 30.11.) in a real Tk window (invisible): the Layout window opens in the shape of the picture,
real mouse events on the canvas draw, choose (Alt+click) and move boxes, the list shows each box in its neon colour, the
cursors exist on this platform, the JSON opens. Skipped when Tk cannot open a window.

    python tests/test_layout_tk.py
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-layout-")
os.environ["PCCOMFY_NO_TIPS"] = "1"
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    _r = tkinter.Tk()
    _r.destroy()
except Exception as e:                      # no display / no Tk
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod  # noqa: E402
from pccomfy import gui, gui_layout, layout as lay  # noqa: E402


def pump(app, n=20):
    for _ in range(n):
        app.root.update()


def main():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    try:
        app.root.attributes("-alpha", 0.0)
        app.inv = None
        app.bridge.canvas_size = lambda: (1600, 900)        # PhotoCraft's picture: 16:9
        app.cb_workflow["values"] = [gui.BUILTIN, "moss-image-t2i.json"]
        app.v_model.set("moss")
        app._on_model()
        app._pick_mode("layout")
        pump(app)
        assert app.f_layout.winfo_manager() == "pack" and app.b_layout.cget("text") == "Draw layout"
        assert not hasattr(app, "b_layout_clear"), "no ✕ beside Draw layout (G15, user 3.12.)"
        # G29 (user 3.12.): over the prompt field, with a symbol, as wide as the text field
        order = app.f_layout.master.pack_slaves()
        assert order.index(app.f_layout) < order.index(app.f_ptop) < order.index(app.f_prompt), "Draw layout over the prompt"
        assert str(app.b_layout.cget("image")) and str(app.b_layout.cget("compound")) == "left"
        app.root.update_idletasks()
        app._fit_grip()
        app.root.update_idletasks()
        # as wide as the prompt box with its icon column, up to the right edge of the model chip (user 5.12.)
        lx, lw = app.f_layout.winfo_rootx(), app.f_layout.winfo_width()
        tx, tw = app.f_prompt.winfo_rootx(), app.f_prompt.winfo_width()
        assert abs(lx - tx) <= 1 and abs(lw - tw) <= 1, (lx, lw, tx, tw)
        mr = app.b_model.winfo_rootx() + app.b_model.winfo_width()
        assert abs(lx + lw - mr) <= 1, (lx + lw, mr)
        assert app._layout_reason() == "", (app.v_model.get(), app.v_mode.get(), app._layout_reason())
        app.open_layout()
        win = app._layout_win
        win.attributes("-alpha", 0.0)
        for _ in range(100):
            pump(app, 2)
            if app._ly_aspect != 1.0:
                break
        W, H = app._ly_dims()
        assert abs(W / H - 16 / 9) < 0.02 and int(app.cv_ly.cget("width")) == W
        cv = app.cv_ly

        def press(x, y, state=0):
            cv.event_generate("<ButtonPress-1>", x=x, y=y, state=state)

        def move(x, y):
            cv.event_generate("<B1-Motion>", x=x, y=y, state=0x100)

        def release(x, y):
            cv.event_generate("<ButtonRelease-1>", x=x, y=y, state=0x100)

        def drag(x0, y0, x1, y1):
            press(x0, y0)
            move((x0 + x1) // 2, (y0 + y1) // 2)
            move(x1, y1)
            release(x1, y1)
            pump(app, 3)

        drag(10, 10, W - 10, H - 10)                       # a background box
        press(W // 4, H // 4, state=0x4)                    # one inside it: Ctrl+drag (like KJNodes, user 1.12.)
        move(W // 3, H // 3)
        move(W // 2, H // 2)
        release(W // 2, H // 2)
        pump(app, 3)
        boxes = app._layout_get()["boxes"]
        assert len(boxes) == 2 and app._ly_sel == 1, boxes
        # sixth round: the freshly drawn box's caption field has the keys AND shows its hint
        assert app.ph_ly["desc"].label.winfo_manager() and not app.v_ly_desc.get()
        assert len(app._ly_list_rows()) == 2
        assert [app.lb_ly.tag_cget(f"b{i}", "foreground") for i in range(2)] == [lay.color(0), lay.color(1)]
        assert [b["neon"] for b in boxes] == [0, 1]           # each box keeps the colour it was drawn with
        # the list wraps a long description (user 1.12.) and a click on a row chooses its box
        app._ly_change_box(0, desc="a very long description of the background that does not fit into one row of the list")
        pump(app, 2)
        assert int(app.lb_ly.count("1.0", "1.end", "displaylines")[0]) > 1
        app._ly_list_click(types.SimpleNamespace(x=5, y=int(app.lb_ly.bbox("2.0")[1]) + 2))
        assert app._ly_sel == 1
        assert len(cv.find_withtag("box")) == 2 and len(cv.find_withtag("chip")) == 4
        press(W // 3, H // 3, state=0x20000 if sys.platform == "win32" else 0x8)     # Alt+click: the box underneath
        release(W // 3, H // 3)
        pump(app, 3)
        assert app._ly_sel == 0, app._ly_sel
        b = app._layout_get()["boxes"][1]                  # move the small box by its outline
        x, y = round(b["x"] * W), round((b["y"] + b["h"] / 2) * H)
        drag(x, y, x + 40, y)
        moved = app._layout_get()["boxes"][1]
        assert abs((moved["x"] - b["x"]) * W - 40) < 2 and app._ly_sel == 1, (moved, b)
        for h in ("nw", "n", "e", "se"):                   # every cursor the canvas uses exists here
            p = app._ly_handle_points(moved, W, H)[h]
            cv.event_generate("<Motion>", x=round(p[0]), y=round(p[1]))
            pump(app, 1)
            assert str(cv.cget("cursor")) not in ("", "crosshair"), h
        # G13 (user 2.12.): with Ctrl held the cursor is a crosshair over a box (Ctrl+drag draws), not the move arrows
        inside = (round((moved["x"] + moved["w"] / 2) * W), round((moved["y"] + moved["h"] / 2) * H))
        cv.event_generate("<Motion>", x=inside[0], y=inside[1], state=0)
        pump(app, 1)
        assert str(cv.cget("cursor")) == "fleur", cv.cget("cursor")
        cv.event_generate("<Motion>", x=inside[0], y=inside[1], state=0x4)
        pump(app, 1)
        assert str(cv.cget("cursor")) == "crosshair", cv.cget("cursor")
        app._ly_hover(types.SimpleNamespace(x=inside[0], y=inside[1], state=0))
        assert str(cv.cget("cursor")) == "fleur"
        app._ly_hover(types.SimpleNamespace(x=inside[0], y=inside[1], state=0x4))
        assert str(cv.cget("cursor")) == "crosshair"
        app._ly_hover(types.SimpleNamespace(x=inside[0], y=inside[1], state=0))
        # G13: no hint line below any more (it set the minimum width), the tips are behind the "?" top left beside Output
        assert not hasattr(app, "lbl_ly_hint") and not hasattr(gui_layout, "LAYOUT_HINT_SHORT")
        assert app.lbl_ly_q.master is app.f_ly_bar and app.lbl_ly_q.pack_info()["side"] == "left"
        assert "• Drag on the empty canvas: draw a box" in app.tt_ly_q.text
        assert "• Ctrl+drag: draw a box over another box" in app.tt_ly_q.text and "• Double-click a box" in app.tt_ly_q.text
        # one tip per line, each with a bullet (user 3.12.)
        tip_lines = [x for x in app.tt_ly_q.text.splitlines() if x.strip()]
        assert len(tip_lines) >= len(gui_layout.LAYOUT_TIPS) and tip_lines[-1] == "• Ctrl+Z: undo", tip_lines
        assert app.lbl_ly_q.winfo_x() < app.b_ly_bar["output"].winfo_x(), "the ? is left of Output"
        pump(app, 2)
        assert app.f_ly_hint.winfo_reqwidth() < app._px(330), app.f_ly_hint.winfo_reqwidth()   # only the buttons: no long line in it
        app.v_ly_desc.set("red vintage car")
        pump(app, 2)
        assert "red vintage car" in app._ly_list_rows()[1]
        app._ly_json_toggle()
        pump(app, 2)
        assert '"red vintage car"' in app.t_ly_json.get("1.0", "end")
        app._ly_json_toggle()

        # user 1.12.: the prompt is written in the Layout window or in the main window's field (it takes typing again);
        # each writes into the other
        assert str(app.t_prompt.cget("state")) == "normal"
        app.t_ly_prompt.insert("1.0", "vintage travel poster")
        app._ly_prompt_changed()
        assert app.t_prompt.get("1.0", "end-1c") == "vintage travel poster" and app._prompt_text() == "vintage travel poster"
        app.t_prompt.insert("end", " at dusk")
        app._ly_main_prompt_changed()
        assert app.t_ly_prompt.get("1.0", "end-1c") == "vintage travel poster at dusk"
        app.t_prompt.delete("1.0", "end")
        app.t_prompt.insert("1.0", "vintage travel poster")
        app._ly_main_prompt_changed()
        assert app.b_ly_menu.cget("text") == "Templates ▾" and app.lbl_ly_q.cget("text") == "?"
        assert win.title() == "Layout to Image"
        # the type is on every box beside its number (user 1.12. evening)
        chip_texts = [cv.itemcget(c, "text") for c in cv.find_withtag("chip") if cv.type(c) == "text"]
        assert "1 Object" in chip_texts and "2 Object" in chip_texts, chip_texts
        assert all(str(rb.cget("style")) == "Small.Toolbutton" for rb in app.rb_ly_types.values())
        # Ctrl+Enter generates and Ctrl+Alt+Enter stops in the Layout window, also in its prompt field
        for w in (win, app.t_ly_prompt):
            assert w.bind("<Control-Return>") and w.bind("<Control-Alt-Return>"), w
        # the placeholder of the main field wraps; Layout to Image has the styles of Text to image
        assert int(app._ph.cget("wraplength")) > 0 and app._styles.get("layout") == app._styles.get("txt2img")
        # an object box has no Text row; T makes it a text box: its words first, the description is the style
        app._ly_choose(1)
        pump(app, 2)
        assert not app.e_ly["text"].winfo_manager() and app.ph_ly["desc"].label.cget("text") == "caption: what this box looks like"
        cv.focus_force()
        app.v_ly_type.set("text")
        app._ly_field_changed("type")
        pump(app, 2)
        assert app._layout_get()["boxes"][1]["type"] == "text"
        assert app.e_ly["text"].winfo_manager() and app.ph_ly["desc"].label.cget("text") == "caption: how the words look (optional)"
        assert "Text box 2 has no words." in app.lbl_ly_warn.cget("text")
        app.v_ly_text.set("SUMMER 1962")
        pump(app, 2)
        assert "no words" not in app.lbl_ly_warn.cget("text")
        # no warning, no line: the empty label is not packed (G10, user 2.12.: the blank line above "Drag to draw")
        if not app.lbl_ly_warn.cget("text"):
            assert not app.lbl_ly_warn.winfo_manager()
        # a double-click opens a field as large as the box, like KJNodes (user 1.12.): several lines, Escape drops it,
        # Ctrl+Enter / a click elsewhere keeps it. In a text box it holds the words (user 1.12. evening: the typed words
        # went into the style and the box kept showing the old ones)
        b = app._layout_get()["boxes"][1]
        at = types.SimpleNamespace(x=round((b["x"] + b["w"] / 2) * W), y=round((b["y"] + b["h"] / 2) * H))
        app._ly_edit_in_box(at)
        pump(app, 2)
        t = app._ly_inline[0]
        assert app._ly_inline[3] == "text" and t.get("1.0", "end-1c") == "SUMMER 1962"
        assert not t.tag_ranges("sel")                       # nothing selected (user 1.12.)
        assert t.winfo_class() == "Text" and abs(int(app._ly_inline[5][2]) - round(max(app._px(70), b["w"] * W))) <= 1
        app._ly_draw()                                      # a redraw keeps the field in the box
        assert app._ly_inline[1] in cv.find_all()
        t.insert("end", " SALE")
        app._ly_end_edit(keep=False)
        assert app._layout_get()["boxes"][1]["text"] == "SUMMER 1962" and app._ly_inline is None
        app._ly_edit_in_box(at)
        app._ly_inline[0].delete("1.0", "end")
        app._ly_inline[0].insert("1.0", "WINTER 1963")
        press(at.x + 3, at.y + 3)                           # a click beside the field keeps it, the style stays as it was
        release(at.x + 3, at.y + 3)
        pump(app, 2)
        got = app._layout_get()["boxes"][1]
        assert got["text"] == "WINTER 1963" and got["desc"] == b["desc"] and app._ly_inline is None, got
        # an object box: its description, also from a double-click on its row in the list
        app._ly_list_double(types.SimpleNamespace(x=5, y=int(app.lb_ly.bbox("1.0")[1]) + 2))
        pump(app, 2)
        assert app._ly_sel == 0 and app._ly_inline[3] == "desc"
        app._ly_inline[0].delete("1.0", "end")
        app._ly_inline[0].insert("1.0", "red neon\nletters")
        app._ly_end_edit(keep=True)
        pump(app, 2)
        assert app._layout_get()["boxes"][0]["desc"] == "red neon\nletters" and app._ly_inline is None
        app._ly_choose(0)
        # Ctrl+C / Ctrl+V: a copy centred under the mouse
        n = len(app._layout_get()["boxes"])
        app._ly_copy()
        app._ly_mouse = (0.5, 0.5)
        app._ly_paste()
        c = app._layout_get()["boxes"][-1]
        assert len(app._layout_get()["boxes"]) == n + 1 and app._ly_sel == n and c["desc"] == "red neon\nletters"
        assert abs(c["x"] + c["w"] / 2 - 0.5) < 1e-6 and abs(c["y"] + c["h"] / 2 - 0.5) < 1e-6
        app._ly_delete()
        assert cv.bind("<Control-ButtonPress-1>") and not cv.bind("<Shift-ButtonPress-1>")    # Ctrl+drag draws
        # the list sorts by drag and drop (user 1.12. evening): row 1 dropped on row 2 swaps them, the box stays chosen
        before = [b["desc"] for b in app._layout_get()["boxes"]]

        def row(n):
            return types.SimpleNamespace(x=5, y=int(app.lb_ly.bbox(f"{n}.0")[1]) + 2)
        app._ly_list_click(row(1))
        app._ly_list_drag(row(2))
        assert app.lb_ly.tag_ranges("drop")
        app._ly_list_drop(row(2))
        pump(app, 2)
        assert [b["desc"] for b in app._layout_get()["boxes"]] == [before[1], before[0]] and app._ly_sel == 1
        assert not app.lb_ly.tag_ranges("drop")
        # the colours go with the boxes (window test 1.12. evening: "farben der kästen behalten")
        assert [app.lb_ly.tag_cget(f"b{i}", "foreground") for i in range(2)] == [lay.color(1), lay.color(0)]
        app._ly_move_to(1, 0)
        # the list gets narrower down to its buttons, and the width is kept
        app._ly_set_list_w(10)
        app._ly_vgrip_end()
        pump(app, 2)
        assert int(app.f_ly_side.cget("width")) >= app._ly_btns.winfo_reqwidth() > 0
        assert cfgmod.get_setting("layout_list_w") == app._ly_list_w
        # Templates, worded like KJNodes (user 1.12. evening); "Manage layouts" did not open (PopMenu was missing)
        m = app._ly_menu_build()
        assert [e["label"] for e in m.entries][:3] == ["Save as…", "", "No templates saved."]
        app._ly_overwrite("poster")
        m = app._ly_menu_build()
        assert m.entries[-1]["label"] == "poster" and m.entries[-1]["type"] == "cascade"
        assert [e["label"] for e in app._ly_tpl_menus[0].entries if e["type"] != "separator"] == [
            "Load (replaces everything)", "Insert its boxes only", "Save current (overwrite)", "Delete template"]
        n = len(app._layout_get()["boxes"])
        app._ly_insert("poster")
        assert len(app._layout_get()["boxes"]) == 2 * n
        app._ly_load("poster")
        assert len(app._layout_get()["boxes"]) == n
        # the name and the questions in PxC windows, not Windows dialogs (user 1.12. evening)
        app._ly_save_as()
        pump(app, 3)
        assert app._alive(app._ly_ask_win) and app._ly_ask_win.title() == "Save template"
        app.e_ly_ask.insert(0, "  my   poster ")
        app.b_ly_ask_ok.invoke()
        pump(app, 2)
        assert "my poster" in lay.saved(cfgmod.get_setting) and app._ly_ask_win is None
        app._ly_save_named("poster")                         # exists: asks first
        pump(app, 2)
        assert app._alive(app._ly_ask_win) and app.b_ly_ask_ok.cget("text") == "Overwrite"
        app._ly_ask_win.event_generate("<Escape>")
        pump(app, 2)
        assert app._ly_ask_win is None
        for name in ("poster", "my poster"):
            app._ly_delete_named(name)
            pump(app, 2)
            assert app.b_ly_ask_ok.cget("text") == "Delete"
            app.b_ly_ask_ok.invoke()
            pump(app, 2)
        assert not lay.saved(cfgmod.get_setting)
        # PxC's own colour picker instead of the Windows dialog (user 1.12. evening)
        app._ly_choose(0)
        app._ly_color(None)
        pump(app, 3)
        assert app._alive(app._color_win) and app._color_win.title() == "Box colour"
        app._ly_picker.set_color("#f0a")
        assert app._ly_picker.v_hex.get() == "#ff00aa"
        app._ly_picker.ok()
        pump(app, 2)
        assert app._layout_get()["boxes"][0]["palette"] == ["#ff00aa"] and app._color_win is None
        assert app.lb_ly.tag_cget("b0", "foreground") == "#ff00aa"      # its own colour is the box colour, like KJNodes
        assert str(app.sw_ly_col.cget("bg")) == "#ff00aa"
        assert cfgmod.get_setting("recent_colors")[0] == "#ff00aa"
        app._ly_color(0)
        app._ly_picker.cancel()
        assert app._color_win is None and app._layout_get()["boxes"][0]["palette"] == ["#ff00aa"]
        # sixth round: one colour per box, set by "Box colour" in the type row; a click beside the picker is Cancel
        assert not hasattr(app, "b_ly_col") and app.sw_ly_col.master.master is app.rb_ly_types["object"].master   # G12: no button, the swatch alone
        # the swatch toggles: a click opens the picker, a second click closes it (G12, user 2.12.)
        app._ly_color_close()
        sw = app.sw_ly_col
        sw.event_generate("<ButtonPress-1>", x=2, y=2)
        pump(app, 3)
        assert app._alive(app._color_win), "the swatch opens the picker"
        sw.event_generate("<ButtonPress-1>", x=2, y=2)
        pump(app, 3)
        assert app._color_win is None, "a second click on the swatch closes it"
        # the colours used last: at most 10, in 2 rows of 5 (G12)
        cfgmod.set_setting("recent_colors", [f"#0000{i:02x}" for i in range(14)])
        app._ly_color(0)
        pump(app, 2)
        fr = app._ly_picker.f_recent
        kids = fr.winfo_children()
        assert len(kids) == 10 and {k.grid_info()["row"] for k in kids} == {0, 1} and {k.grid_info()["column"] for k in kids} == set(range(5))
        # G24 (user 3.12.): Cancel and OK right beside the colours, level with their last row, not a row below
        btns = app._ly_picker.f_buttons
        assert btns.master is fr.master and btns.pack_info()["side"] == "right" and fr.pack_info()["side"] == "left"
        app._color_win.update_idletasks()
        bottom = lambda w: w.winfo_rooty() + w.winfo_height()
        last = max(kids, key=lambda k: k.winfo_rooty())
        assert abs(bottom(app._ly_picker.b_ok) - bottom(last)) <= app._px(3), (bottom(app._ly_picker.b_ok), bottom(last))
        app._ly_picker.cancel()
        pump(app, 2)
        app._ly_color(0)
        pump(app, 2)
        app._ly_picker.set_color("#00ff00")
        cv.event_generate("<ButtonPress-1>", x=2, y=2)
        cv.event_generate("<ButtonRelease-1>", x=2, y=2)
        pump(app, 2)
        assert app._color_win is None and app._layout_get()["boxes"][0]["palette"] == ["#ff00aa"]
        app._ly_choose(0)
        app._ly_color(0)
        app._ly_picker.set_color("#00ff00")
        app._ly_picker.ok()
        pump(app, 2)
        assert app._layout_get()["boxes"][0]["palette"] == ["#00ff00"], "a new colour replaces the old one"
        # the picker stays on the button's monitor: a monitor left of the main one has negative x (window test 2.12.:
        # "öffnet sich am anderen bildschirm"; the clamp to Tk's screen size put it at x = 0)
        saved_mon, saved_rootx = app._monitor_at, app.sw_ly_col.winfo_rootx
        app._monitor_at = lambda px, py, work=False: (-2200, 0, -1000, 1200)
        app.sw_ly_col.winfo_rootx = lambda: -1500
        try:
            app._ly_color(0, near=app.sw_ly_col)
            pump(app, 2)
            import re
            geo = app._color_win.geometry()                      # "WxH+-1500+Y"
            assert int(re.match(r"\d+x\d+\+(-?\d+)\+", geo).group(1)) == -1500, geo
            app._ly_picker.cancel()
        finally:
            app._monitor_at, app.sw_ly_col.winfo_rootx = saved_mon, saved_rootx
        app._ly_color_remove()
        pump(app, 2)
        assert app._layout_get()["boxes"][0]["palette"] == []
        assert str(app.sw_ly_col.cget("bg")) == lay.box_color(app._layout_get()["boxes"][0])
        # beside the swatch what the colour does; Flux 3 ignores it: the swatch grey, no picker (user 4.12., colour probe)
        assert app.l_ly_colnote.cget("text") == gui_layout.LAYOUT_BOXCOL_NOTE and app.l_ly_colnote.winfo_manager()
        assert "MOSS Image and Ideogram 4" in app.tt_ly_col.text
        app.v_model.set("flux3")
        app._on_model()
        pump(app, 3)
        assert app.v_mode.get() == "layout" and app._ly_colors_off()
        assert app.l_ly_colnote.cget("text") == gui_layout.LAYOUT_BOXCOL_NOTE_FLUX3
        assert str(app.sw_ly_col.cget("bg")) == gui_layout.LAYOUT_BOXCOL_OFF
        assert app.tt_ly_col.text == gui_layout.LAYOUT_BOXCOL_FLUX3_TIP
        app._ly_color_toggle(app.sw_ly_col)
        pump(app, 2)
        assert app._color_win is None, "no picker at Flux 3"
        app.v_model.set("moss")
        app._on_model()
        pump(app, 3)
        assert not app._ly_colors_off() and app.l_ly_colnote.cget("text") == gui_layout.LAYOUT_BOXCOL_NOTE
        assert str(app.sw_ly_col.cget("bg")) == lay.box_color(app._layout_get()["boxes"][0])
        # no "More" any more: tags and colours always there, the hints inside the empty fields (user 1.12. evening)
        app.v_ly_tags.set("")
        app._ly_focus(cv)
        pump(app, 2)
        assert app.e_ly["tags"].winfo_manager() and app.sw_ly_col.winfo_manager()
        assert app.ph_ly["tags"].label.winfo_manager() and app.ph_ly["tags"].label.cget("text") == "tags, comma separated (optional)"
        app.v_ly_tags.set("chrome")
        pump(app, 1)
        assert not app.ph_ly["tags"].label.winfo_manager()
        # the bar on top like KJNodes: Output, Grid, Text (user 1.12. evening), since the sixth round all on the right of
        # one row with Clear all and Templates; no "Prompt" heading, the placeholder in the empty field
        assert [app.b_ly_bar[k].cget("text") for k in ("output", "grid", "text")] == ["Output ▾", "Grid ▾", "Text ▾"]
        xs = [w.winfo_x() for w in (app.b_ly_bar["output"], app.b_ly_bar["grid"], app.b_ly_bar["text"], app.b_ly_clear,
                                    app.b_ly_menu)]
        assert xs == sorted(xs) and all(w.pack_info()["side"] == "right" for w in app.f_ly_bar.winfo_children() if w is not app.lbl_ly_q), xs
        assert not any(isinstance(w, gui.ttk.Label) and str(w.cget("text")) == "Prompt"
                       for w in win._pcc_body.winfo_children() for w in [w, *w.winfo_children()])
        keep = app.t_ly_prompt.get("1.0", "end-1c")
        app.t_ly_prompt.delete("1.0", "end")
        app._ly_focus(cv)
        app._ly_prompt_ph()
        assert app.lbl_ly_ph.winfo_manager() and app.lbl_ly_ph.cget("text") == gui_layout.LAYOUT_PROMPT_PLACEHOLDER
        app.t_ly_prompt.insert("1.0", keep)
        app._ly_prompt_ph()
        assert not app.lbl_ly_ph.winfo_manager()
        # sliders for the grid size and the font size, like KJNodes (sixth round)
        real_popup = gui_layout.PopMenu.tk_popup
        gui_layout.PopMenu.tk_popup = lambda *a, **k: None
        try:
            for key, name, label in (("grid", "grid", "Grid size (cells)"), ("text", "font", "Font size (pt)")):
                app._ly_bar_menu(key, app.b_ly_bar[key])
                m = app._ly_bar_open
                i = next(k for k, e in enumerate(m.entries) if e["type"] == "slider")
                assert m.entries[i]["label"] == label and not any(e["type"] == "cascade" and "size" in e["label"].lower()
                                                                  for e in m.entries)
                m._slider_set(i, 13)
                pump(app, 2)
                assert app._ly_view()[name] == 13, (name, app._ly_view())
        finally:
            gui_layout.PopMenu.tk_popup = real_popup
        app._ly_view_set(guide="grid", grid=4, fill="medium", labels=False)
        pump(app, 1)
        assert cv.find_withtag("guide") and cv.find_withtag("fill") and not cv.find_withtag("words")
        assert cfgmod.get_setting("layout_view")["grid"] == 4
        app._ly_view_set(guide="none", fill="none", labels=True, font=12, snap=True)
        pump(app, 1)
        assert not cv.find_withtag("guide") and not cv.find_withtag("fill") and cv.find_withtag("words")
        # G26 (user 3.12.): the words of a box too small for them reach past it instead of being left out
        keep_small = app._layout_get()
        app._layout_set({**keep_small, "boxes": [{**keep_small["boxes"][0], "w": 0.02, "h": 0.02, "desc": "a tiny red bird"}]},
                        undo=False)
        app._ly_draw()
        words = cv.find_withtag("words")
        assert words and float(cv.itemcget(words[0], "width")) >= app._px(gui_layout.LAYOUT_WORDS_MIN_W) - 1
        app._layout_set(keep_small, undo=False)
        on_cells = lambda bx: (abs(bx["x"] * W / sx - round(bx["x"] * W / sx)) < 1e-6
                               and abs(bx["y"] * H / sy - round(bx["y"] * H / sy)) < 1e-6)
        sx, sy = app._ly_grid_step()
        app._ly_view_set(guide="grid")
        pump(app, 1)
        b0 = app._layout_get()["boxes"][0]
        x, y = round((b0["x"] + b0["w"] / 2) * W), round(b0["y"] * H) + 4      # move by its outline: snaps to cells
        drag(x, y, x + 7, y + 5)
        got = app._layout_get()["boxes"][0]
        assert app._ly_snaps() and on_cells(got), got
        # G25 (user 3.12.): a new box snaps while it is drawn, not only on release
        app._ly_mode, app._ly_press, app._ly_rubber = ("draw", 3, 4, True), (3, 4), None
        app._ly_drag(types.SimpleNamespace(x=round(sx * 1.4), y=round(sy * 2.3)))
        r = app._ly_rubber
        assert r is not None and all(abs(v / st - round(v / st)) < 1e-6 for v, st in zip(r, (sx, sy, sx, sy))), r
        assert r[2] - r[0] >= sx - 1e-6 and r[3] - r[1] >= sy - 1e-6, r
        app._ly_mode, app._ly_rubber, app._ly_press = None, None, None
        app._ly_draw()
        # Snap to grid only while Grid shows the grid (G14, user 3.12.): Thirds, Golden ratio or no guide do not snap
        keep = app._layout_get()
        for guide in ("thirds", "golden", "none"):
            app._layout_set({**keep, "boxes": [{**keep["boxes"][0], "x": 0.33, "y": 0.31, "w": 0.3, "h": 0.25}]
                             + keep["boxes"][1:]}, undo=False)
            app._ly_view_set(guide=guide)
            pump(app, 1)
            assert not app._ly_snaps(), guide
            if guide != "thirds":       # one real drag is enough: the rule is _ly_snaps()
                continue
            b0 = app._layout_get()["boxes"][0]
            x, y = round((b0["x"] + b0["w"] / 2) * W), round(b0["y"] * H) + 4
            drag(x, y, x + 7, y + 5)
            got = app._layout_get()["boxes"][0]
            assert got != b0 and not on_cells(got), (guide, got)      # changed, but not onto cells
        app._layout_set(keep, undo=False)
        # the menu: the Snap to grid tick is grey unless Grid is chosen, and turns normal when Grid is picked
        real_popup = gui_layout.PopMenu.tk_popup
        gui_layout.PopMenu.tk_popup = lambda *a, **k: None
        try:
            app._ly_bar_menu("grid", app.b_ly_bar["grid"])
            m = app._ly_bar_open
            snap_row = lambda: m.entries[m.index("Snap to grid")]["state"]
            assert snap_row() == "disabled", snap_row()          # guide "none" now
            m.invoke(m.index("Grid"))
            assert app._ly_view()["guide"] == "grid" and snap_row() == "normal" and app._ly_snaps()
            m.invoke(m.index("Thirds"))
            assert snap_row() == "disabled" and not app._ly_snaps()
        finally:
            gui_layout.PopMenu.tk_popup = real_popup
        app._ly_view_set(guide="none", snap=False, font=9)
        # minimise like the PxC window: the button and a double-click on the header
        body = win._pcc_body
        width = win.winfo_width()
        app._ly_toggle_min()
        pump(app, 2)
        assert not body.winfo_manager() and app._ly_min
        assert abs(win.winfo_width() - width) <= 1, (win.winfo_width(), width)      # the width stays (sixth round)
        assert win._pcc_head.bind("<Double-Button-1>")              # a double-click on the header does the same
        app._ly_toggle_min()
        pump(app, 2)
        assert body.winfo_manager() and not app._ly_min
        # no Close button any more (✕ and Escape); Generate in the hint row "Drag to draw …" (sixth round)
        assert app.b_ly_generate.master is app.f_ly_hint and app.b_ly_generate.cget("text") == "Generate"
        assert not any(str(w.cget("text")) == "Close" for w in app.f_ly_hint.winfo_children() if "text" in w.keys())
        # while a run is on it follows the PxC window: "Add to queue", grey when Layout to Image can't wait now
        app._queue_row_kind = lambda: "open"
        app._ly_go_follow()
        assert app.b_ly_generate.cget("text") == "Add to queue" and str(app.b_ly_generate.cget("state")) == "normal"
        app._queue_row_kind = lambda: "locked"
        app._ly_go_follow()
        assert str(app.b_ly_generate.cget("state")) == "disabled"
        del app._queue_row_kind
        app._ly_go_follow()
        assert app.b_ly_generate.cget("text") == "Generate"
        # Stop run and Stop all follow the PxC window's (G10, user 2.12.), right of Generate, same commands
        assert not app.b_ly_stop_run.winfo_manager() and not app.b_ly_stop_all.winfo_manager()
        app._ly_main_stops = lambda: (True, True)
        app._ly_go_follow()
        pump(app, 2)
        assert app.b_ly_stop_run.winfo_manager() and app.b_ly_stop_all.winfo_manager()
        assert app.b_ly_stop_run.cget("text") == "Stop run" and app.b_ly_stop_all.cget("text") == "Stop all"
        xs = [b.winfo_x() for b in (app.b_ly_generate, app.b_ly_stop_run, app.b_ly_stop_all)]
        assert xs == sorted(xs), xs
        app._ly_main_stops = lambda: (False, False)
        app._ly_go_follow()
        assert not app.b_ly_stop_run.winfo_manager() and not app.b_ly_stop_all.winfo_manager()
        del app._ly_main_stops
        # a box over the whole canvas cannot move: a drag in it draws (sixth round, like KJNodes)
        app._layout_set({**app._layout_get(), "boxes": [lay.new_box(0, 0, 1, 1)]})
        app._ly_sel = 0
        pump(app, 2)
        drag(W // 3, H // 3, W // 2, H // 2)
        got = app._layout_get()["boxes"]
        assert len(got) == 2 and got[0]["x"] == 0 and got[0]["w"] == 1, got
        # the canvas follows the shape of the picture in front in PhotoCraft (a new or another picture)
        app.bridge.canvas_size = lambda: (900, 1600)
        end = time.monotonic() + 6
        while time.monotonic() < end and abs(app._ly_aspect - 900 / 1600) > 1e-6:
            pump(app, 2)
            time.sleep(0.05)
        assert abs(app._ly_aspect - 900 / 1600) < 1e-6, app._ly_aspect
        Wn, Hn = app._ly_dims()
        assert Hn > Wn and int(cv.cget("height")) == Hn
        # Tags for the canvas always there; the JSON has its switch again and a scroll bar; the prompt has its strip
        assert app.e_ly_meta.winfo_manager() and app.b_ly_json.cget("text") == "Show JSON"
        assert app.ph_ly["meta"].label.cget("text").startswith("tags for the whole picture")
        app._ly_json_toggle()
        pump(app, 2)
        assert app.f_ly_json.winfo_manager() and app.b_ly_json.cget("text") == "Hide JSON"
        app._ly_json_toggle()
        app._ly_json_copy()                                  # Copy JSON: compact as Output ▾ says
        assert app.root.clipboard_get().startswith('{"meta":')
        assert app.f_ly_pgrip.winfo_manager() and str(app.f_ly_pgrip.cget("cursor")) == "sb_v_double_arrow"
        assert str(app.b_layout.cget("command")) and app.toggle_layout.__name__ == "toggle_layout"
        app.toggle_layout()                                 # G39 (user 7.12.): a second click on Draw layout closes the window
        pump(app, 2)
        assert app._layout_win is None
        app.toggle_layout()
        pump(app, 2)
        assert app._layout_win is not None
        app._ly_close()
        pump(app, 2)
        assert app._layout_win is None
        app._pick_mode("txt2img")                           # out of Layout to Image: the field takes typing again, text kept
        pump(app, 2)
        assert str(app.t_prompt.cget("state")) == "normal" and app.t_prompt.get("1.0", "end-1c") == "vintage travel poster"
    finally:
        app.root.destroy()
    print("test_layout_tk: ok")


if __name__ == "__main__":
    main()
