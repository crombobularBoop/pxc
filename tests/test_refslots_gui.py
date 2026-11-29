# tags: multiedit, window
"""Multi Image Edit in the window (stubbed Tk): the slots show only where the model has them, Ctrl+V / Paste / files fill them,
the request carries the images.

    python tests/test_refslots_gui.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)
from PIL import Image  # noqa: E402

gui, cfgmod = t.gui, t.cfgmod
from pccomfy import clipboard, refslots  # noqa: E402


def main():
    import shutil
    app = gui.App(cfgmod.load())
    wfdir = Path(app.workflows_dir)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in gui.models.MODELS for w in m.workflows()})
    for f in names:
        shutil.copy(t.ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    log = []

    def pick(model, mode):
        app.v_model.set(model)
        app.v_mode.set(mode)
        app._on_model()

    pick("moss", "txt2img")
    assert getattr(app, "f_refs", None) is None, "a model without slots builds nothing"
    assert app._request().refs == []

    pick("qwen", "multi_edit")
    assert app.f_refs is not None
    app.f_refs.pack = lambda *a, **k: log.append("on")
    app.f_refs.pack_forget = lambda: log.append("off")
    pick("qwen", "inpaint")
    assert log[-1] == "off"                                  # the slots belong to Multi Image Edit only
    pick("qwen", "edit")
    assert log[-1] == "off"
    pick("qwen", "multi_edit")
    assert log[-1] == "on" and app.refslots.max_refs == 8 and app.refslots.tag_style == "<image{n}>"
    # no reference image in a slot: no run (user 3.11.)
    assert not app.refslots.active
    app.generate()
    assert "at least one reference image" in app.v_status.get() and not getattr(app, "_running", False), app.v_status.get()
    pick("qwen", "remove")
    assert log[-1] == "off"                                  # Remove Selection takes no references
    pick("qwen", "multi_edit")
    assert log[-1] == "on"

    # no drop-down any more (user 7.11.): the slots are always shown with their tab, the head line is a plain label
    assert app.v_refs_open.get() and not hasattr(app, "btn_refs") and not hasattr(app, "_toggle_refs")

    # Paste button / Ctrl+V
    img = Image.new("RGB", (40, 30), "red")
    orig = clipboard.read_image
    try:
        clipboard.read_image = lambda hwnd=0: None
        app._refs_paste()
        assert not app.refslots.items and ("no picture" in app.lbl_refmsg["text"] or "Windows" in app.lbl_refmsg["text"] or "wl-clipboard" in app.lbl_refmsg["text"])
        clipboard.read_image = lambda hwnd=0: img
        app._refs_paste()
        assert len(app.refslots.items) == 1 and not app.lbl_refnames.winfo_manager()   # no @ tip under the slots any more (user 28.11.): it is the prompt tip
        assert app._refs_ctrl_v() == "break" and len(app.refslots.items) == 2
        for _ in range(6):
            app._refs_ctrl_v()
        assert len(app.refslots.items) == 8 and app._refs_visible() == 8
        assert app._refs_ctrl_v() == "break" and len(app.refslots.items) == 8 and "full" in app.lbl_refmsg["text"]   # the ninth does not fit
        while len(app.refslots.items) > 2:
            app.refslots.remove(len(app.refslots.items) - 1)
        # a text field keeps Ctrl+V
        class Focus:
            def winfo_class(self):
                return "Text"
        app.root.focus_get = lambda: Focus()
        before = len(app.refslots.items)
        app.refslots.remove(0)
        app.root.clipboard_get = lambda: "some text"                 # text on the clipboard: the field pastes it
        assert app._refs_ctrl_v() is None and len(app.refslots.items) == before - 1
        import tkinter as tk
        def no_text():
            raise tk.TclError("CLIPBOARD selection doesn't exist or form \"STRING\" not defined")
        app.root.clipboard_get = no_text                             # only a picture, cursor in the prompt: it goes into the slots
        assert app._refs_ctrl_v() == "break" and len(app.refslots.items) == before
        app.root.focus_get = lambda: None
    finally:
        clipboard.read_image = orig

    # dropped files (names with spaces arrive in braces)
    tmp = Path(tempfile.mkdtemp())
    Image.new("RGB", (20, 20), "blue").save(tmp / "a b.png")
    (tmp / "x.txt").write_text("no")
    app.refslots.clear()
    app._refs_on_drop(type("E", (), {"data": "{%s} %s" % (tmp / "a b.png", tmp / "x.txt"), "action": "copy"})())
    assert [it.name for it in app.refslots.items] == ["a b.png"] and "not a picture" in app.lbl_refmsg["text"]

    # a drop onto a filled slot replaces its picture (cut-out and description go); more files go behind the last slot
    Image.new("RGB", (20, 20), "green").save(tmp / "g.png")
    Image.new("RGB", (20, 20), "white").save(tmp / "w.png")
    app.refslots.add(Image.new("RGB", (20, 20), "red"), "r.png")
    app.refslots.items[0].description = "blue"
    app.refslots.items[0].original = app.refslots.items[0].image
    drop = lambda data, at=None: app._refs_on_drop(type("E", (), {"data": data, "action": "copy"})(), at)
    drop("%s" % (tmp / "g.png"), 0)
    assert [it.name for it in app.refslots.items] == ["g.png", "r.png"]
    assert app.refslots.items[0].description == "" and not app.refslots.items[0].cut_out
    drop("%s %s %s" % (tmp / "x.txt", tmp / "w.png", tmp / "g.png"), 1)        # the first PICTURE replaces, the rest is added
    assert [it.name for it in app.refslots.items] == ["g.png", "w.png", "g.png"] and "not a picture" in app.lbl_refmsg["text"]
    drop("%s" % (tmp / "w.png"))                                                 # onto the frame / the empty slot: added
    assert len(app.refslots.items) == 4

    # Add file: the picker belongs to this window, and the link watchdog / menu guard pause while it is open
    import tkinter
    seen = {}
    def picker(**kw):
        seen.update(kw, link=app._link_job, popup=app._popup_job)
        return (str(tmp / "a b.png"),)
    tkinter.filedialog = type("FD", (), {"askopenfilenames": staticmethod(picker)})
    sys.modules["tkinter.filedialog"] = tkinter.filedialog
    app._link_job, app._popup_job = "after#1", "after#2"
    app.refslots.clear()
    app._refs_add_file()
    assert seen["parent"] is app.root and seen["link"] is None and seen["popup"] is None
    assert [it.name for it in app.refslots.items] == ["a b.png"]

    assert app.ICON_PX == 16 and app._icon_px() == 16 and app._bar_px() == 22          # vector icons, one constant
    from pccomfy import gui_common as _gc          # user 12.11.: slots are one light grey (no blue), the ref-size row lives in the Advanced settings
    r_, g_, b_ = (int(_gc.SLOT_BG[i:i + 2], 16) for i in (1, 3, 5))
    assert r_ == g_ == b_ and r_ >= 0xd0 and refslots.thumbnail_png.__defaults__[0] == (r_, g_, b_)
    assert "self.f_refsize = ttk.Frame(self.f_post)" in open(refslots.__file__, encoding="utf-8").read()          # (the test window is a fake: pin the parent in the source)
    from pccomfy import icons
    for k in ("remove", "cut", "describe", "copy", "paste", "file",                    # every slot and window icon draws, at any size
              "plus", "gear", "undo", "redo", "eye", "refresh", "chevron-up", "chevron-down", "chevron-right", "save", "saveas", "trash"):
        for px in (24, 36):
            im = icons.render(k, "#eeeeee", px)
            assert im.size == (px, px) and im.getbbox() is not None, (k, px)
    # the line "Max. images: x" is always there; the message line only takes room while it has text
    packs = []
    app.lbl_refmsg.pack = lambda *a, **k: packs.append("on")
    app.lbl_refmsg.pack_forget = lambda: packs.append("off")
    app._refs_redraw()
    assert app.lbl_refs["text"] == f"Reference images (max. {app.refslots.max_refs})"
    app._refs_say("x")
    app._refs_say("")
    assert packs[-2:] == ["on", "off"]
    # the icon bars: paste and add file in the next free slot, five icons in a filled slot (copy text only with a description)
    app.refslots.clear()
    app._ref_icon_cache.clear()
    app._refs_redraw()
    kinds = {k for k, _c in app._ref_icon_cache}
    assert {"paste", "file"} <= kinds and "remove" not in kinds
    app.refslots.add(img, "q.png")
    app._ref_icon_cache.clear()
    app._refs_redraw()
    kinds = {k for k, _c in app._ref_icon_cache}
    assert {"eye", "remove", "cut", "describe"} <= kinds and "pen" not in kinds and "copy" not in kinds
    app.refslots.items[0].description = "A red square."
    app._refs_redraw()
    assert "copy" in {k for k, _c in app._ref_icon_cache}
    copied = []
    app.root.clipboard_clear = lambda: copied.clear()
    app.root.clipboard_append = lambda t: copied.append(t)
    app._refs_copy_text(0)
    assert copied == ["A red square."]
    # dragging a slot picture into the prompt field writes its tag where you let go; a plain click does nothing
    class IdxText(t.Widget):                 # a prompt field with real positions: index "n" = character n
        def __init__(self, s):
            super().__init__()
            self.s = s

        def _i(self, idx):
            return 0 if idx == "1.0" else len(self.s) if idx in ("end", "end-1c") else int(idx)

        def get(self, a, b):
            return self.s[self._i(a):self._i(b)]

        def insert(self, idx, text):
            i = self._i(idx)
            self.s = self.s[:i] + text + self.s[i:]
    real_prompt = app.t_prompt
    app.t_prompt = IdxText("put the cat on the sofa")
    app.refslots.set_model(8, "<image{n}>")
    ev = lambda x, y: type("E", (), {"x_root": x, "y_root": y, "widget": t.Widget()})()
    app._refs_prompt_at = lambda x, y: "11" if y > 50 else None    # below y = 50 is the prompt field, after "put the cat"
    app._refs_drag_start(ev(10, 10), 0)
    app._refs_drag_drop(ev(10, 10))                                     # a click: nothing goes in, no larger view opens
    assert app.t_prompt.s == "put the cat on the sofa" and getattr(app, "_ref_preview", None) is None
    app._refs_drag_start(ev(10, 10), 0)
    app._refs_drag_move(ev(12, 11))                                     # too short to be a drag yet
    assert not app._ref_drag["on"]
    app._refs_drag_move(ev(10, 60))
    app._refs_drag_drop(ev(10, 60))
    assert app.t_prompt.s == "put the cat <image2> on the sofa", app.t_prompt.s
    app._refs_drag_start(ev(10, 10), 0)
    app._refs_drag_move(ev(10, 30))
    app._refs_drag_drop(ev(10, 30))                                     # let go outside the prompt field: nothing
    assert app.t_prompt.s == "put the cat <image2> on the sofa"
    # a space before and after unless one is there, at the end too; none before punctuation (user 15.11.)
    assert refslots.spaced_tag("<image2>", "", "") == "<image2> "
    assert refslots.spaced_tag("<image2>", "a cat", "") == " <image2> "
    assert refslots.spaced_tag("<image2>", "a cat ", "") == "<image2> "
    assert refslots.spaced_tag("<image2>", "a cat ", "on") == "<image2> "
    assert refslots.spaced_tag("<image2>", "a cat", ", red") == " <image2>"
    assert refslots.spaced_tag("<image2>", "line\n", " x") == "<image2>"
    assert refslots.spaced_tag("<image2>", "a cat", "\nnext") == " <image2>"
    # a click on the tag under the slot: at the end while the prompt field does not have the keyboard ...
    app.t_prompt.focus_get = lambda: None
    assert app._refs_click_index() == "end-1c"
    app._refs_insert_tag(0, app._refs_click_index())
    assert app.t_prompt.s == "put the cat <image2> on the sofa <image2> ", repr(app.t_prompt.s)
    # ... and at the cursor while it has it (user 15.11.)
    app.t_prompt.s = "put the cat on the sofa"
    app.t_prompt.focus_get = lambda: app.t_prompt
    app.t_prompt.index = lambda idx: "11" if idx == "insert" else idx
    assert app._refs_click_index() == "11"
    app._refs_insert_tag(0, app._refs_click_index())
    assert app.t_prompt.s == "put the cat <image2> on the sofa", repr(app.t_prompt.s)
    app.t_prompt.s = ""
    app._refs_insert_tag(0)
    assert app.t_prompt.s == "<image2> "
    app._refs_insert_tag(0)                                             # right after it: no double space
    assert app.t_prompt.s == "<image2> <image2> ", repr(app.t_prompt.s)
    app._refs_insert_tag(7)                                             # no picture in that slot: nothing
    assert app.t_prompt.s == "<image2> <image2> "
    app.t_prompt = real_prompt
    del app._refs_prompt_at

    # the eye opens the larger view; a second click on it, the X or a redraw of the slots closes it
    for name, v in (("winfo_rootx", 1500), ("winfo_rooty", 100), ("winfo_width", 380), ("winfo_height", 900),
                    ("winfo_vrootx", 0), ("winfo_vrootwidth", 2560)):
        setattr(app.root, name, lambda v=v: v)
    app._refs_preview(0)
    assert app._ref_preview is not None and app._ref_preview[0] == 0
    app._refs_preview(0)
    assert app._ref_preview is None
    app._refs_preview(0)
    app._refs_redraw()
    assert app._ref_preview is None
    app._refs_preview(5)                                                   # no picture in that slot: nothing opens
    assert app._ref_preview is None
    app.refslots.clear()
    app.refslots.add(img, "a b.png")

    # the request: the images go along in Edit / Fill / Expand, never in other modes or for a model without slots
    app.refslots.add(img, "r.png")
    req = app._request()
    assert req.mode == "edit" and len(req.refs) == 2
    # the filled slots and exactly one empty one, for every model; no empty placeholders ("free")
    app.refslots.set_model(8, "<image{n}>")
    assert app._refs_visible() == 3
    for _ in range(3):
        app.refslots.add(img, "x.png")
    assert len(app.refslots.items) == 5 and app._refs_visible() == 6
    app.refslots.clear()
    app.refslots.set_model(3, "image {n}")
    assert app._refs_visible() == 1                                        # empty: only the drop slot
    app.refslots.add(img, "a.png")
    app.refslots.add(img, "b.png")
    app.refslots.add(img, "c.png")
    assert app._refs_visible() == 3                                        # full: no empty slot left
    app.refslots.clear()
    app.refslots.add(img, "a b.png")
    app.refslots.add(img, "r.png")
    pick("flux2", "multi_edit")
    assert app.refslots.max_refs == 3 and len(app._request().refs) == 2 and app.refslots.tag(0) == "image 2"
    pick("flux2", "upscale")
    assert app._request().refs == []
    pick("qwen", "multi_edit")
    pick("moss", "txt2img")
    assert app._request().refs == [] and log[-1] == "off"
    pick("qwen", "multi_edit")
    assert len(app._request().refs) == min(2, len(app.refslots.items))      # nothing was lost by the tab switch

    # a model change rewrites the image names typed in the prompt, and back
    pick("qwen", "multi_edit")
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", "Put the hat from <image3> on <image2>, image 7 stays.")
    pick("flux2", "multi_edit")
    assert app.t_prompt.get("1.0", "end").strip() == "Put the hat from image 3 on image 2, image 7 stays."
    pick("flux3", "multi_edit")
    assert app.t_prompt.get("1.0", "end").strip() == "Put the hat from <ref_image_2> on <ref_image_1>, <ref_image_6> stays."
    pick("qwen", "multi_edit")
    assert app.t_prompt.get("1.0", "end").strip() == "Put the hat from <image3> on <image2>, <image7> stays."
    app.t_prompt.delete("1.0", "end")
    # the cut-out button: ComfyUI's answer replaces the picture, "Undo cut" brings the original back
    app.bridge.remove_background = lambda im: Image.new("RGBA", im.size, (0, 0, 0, 0))
    pending = []
    app.root.after = lambda ms, fn=None, *a: pending.append(fn) if getattr(fn, '__name__', '') == 'check' else None   # only the cut-out's own polling
    app._refs_cut(0)
    import time
    for _ in range(100):
        if app.refslots.items[0].cut_out or (pending and not app._ref_busy):
            break
        while pending:
            pending.pop(0)()
        time.sleep(0.02)
    while pending:
        pending.pop(0)()
    assert app.refslots.items[0].cut_out and not app._ref_busy
    app._refs_cut(0)
    assert not app.refslots.items[0].cut_out
    # without birefnet.safetensors (a tester's empty background_removal list, 7.11.): no job for ComfyUI, a calm note, the icon is greyed out
    from pccomfy import refslots as _rs
    real_inv, said, called = app.inv, [], []
    app.inv = type("Inv", (), {"has": lambda s, n: n != "birefnet.safetensors"})()
    app.bridge.remove_background = lambda im: called.append(1) or im
    real_say, app._refs_say = app._refs_say, said.append
    try:
        assert app._cut_file_ok() is False
        app._refs_cut(0)
        assert said == [_rs.CUT_NEEDS_FILE] and not called and not app._ref_busy and not app.refslots.items[0].cut_out, (said, called)
        assert "birefnet.safetensors" in _rs.CUT_NEEDS_FILE and "failed" not in _rs.CUT_NEEDS_FILE
        app._refs_redraw()                                  # the bar with the greyed icon builds without an error
        app.inv = type("Inv", (), {"has": lambda s, n: True})()
        assert app._cut_file_ok() is True
    finally:
        app.inv, app._refs_say = real_inv, real_say

    # the describe button: Qwen 3.5 9B's text lands in the slot and, on request, in the prompt (named like the model names the image)
    app.bridge.describe_image = lambda im, seed=None, **kw: "A red square on blue."
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", "put it on the sofa")
    app._refs_describe(0)
    for _ in range(100):
        while pending:
            pending.pop(0)()
        if app.refslots.items[0].description:
            break
        time.sleep(0.02)
    assert app.refslots.items[0].description == "A red square on blue." and not app._ref_busy
    assert app.lbl_refdesc["text"] == "<image2>: A red square on blue." and app._ref_shown is app.refslots.items[0]   # spot XY
    # the description is written into the prompt field as its own line, and the field is sent as it is (nothing added twice)
    assert app.t_prompt.get("1.0", "end").strip() == "put it on the sofa\n<image2>: A red square on blue."
    assert app._request().params.prompt == "put it on the sofa\n<image2>: A red square on blue."
    # describing again replaces that line instead of adding a second one
    app.bridge.describe_image = lambda im, seed=None, **kw: "A red square on green."
    app._refs_describe(0)
    for _ in range(100):
        while pending:
            pending.pop(0)()
        if app.refslots.items[0].description == "A red square on green.":
            break
        time.sleep(0.02)
    assert app.t_prompt.get("1.0", "end").strip() == "put it on the sofa\n<image2>: A red square on green."
    # a line changed by hand stays as it is; the window says so
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", "put it on the sofa\n<image2>: my red square")
    app.bridge.describe_image = lambda im, seed=None, **kw: "A red square on grey."
    app._refs_describe(0)
    for _ in range(100):
        while pending:
            pending.pop(0)()
        if app.refslots.items[0].description == "A red square on grey.":
            break
        time.sleep(0.02)
    assert app.t_prompt.get("1.0", "end").strip() == "put it on the sofa\n<image2>: my red square"
    assert "kept" in app.lbl_refmsg["text"]
    assert not hasattr(app, "b_refuse")
    app.bridge.describe_image = lambda im, seed=None, **kw: (_ for _ in ()).throw(RuntimeError("ComfyUI is not running"))
    app._refs_describe(0)
    for _ in range(100):
        while pending:
            pending.pop(0)()
        if "failed" in app.lbl_refmsg["text"]:
            break
        time.sleep(0.02)
    assert app.lbl_refmsg["text"] == "Describe failed: ComfyUI is not running" and not app._ref_busy

    # Describe on a slot that has a description keeps it while another slot was described last (no new run); twice in a
    # row on the same slot writes a new one with a random seed (the first one takes the likeliest words, no seed)
    def describe(k, text):
        seeds = []
        app.bridge.describe_image = lambda im, seed=None, **kw: seeds.append(seed) or text
        app._refs_describe(k)
        for _ in range(100):
            while pending:
                pending.pop(0)()
            if not app._ref_busy:
                break
            time.sleep(0.02)
        return seeds
    while len(app.refslots.items) < 2:
        app.refslots.add(img, "second.png")
    app.t_prompt.delete("1.0", "end")
    app.refslots.items[1].description = ""
    assert describe(1, "A blue circle.") == [None] and app.refslots.items[1].description == "A blue circle."
    first = app.refslots.items[0].description
    assert describe(0, "SHOULD NOT RUN") == [] and app.refslots.items[0].description == first
    assert app.lbl_refdesc["text"] == f"<image2>: {first}"
    assert f"<image2>: {first}" in app.t_prompt.get("1.0", "end")          # its line is back in the prompt
    seeds = describe(0, "A red square, new words.")
    assert len(seeds) == 1 and isinstance(seeds[0], int) and app.refslots.items[0].description == "A red square, new words."
    # a click (no drag) on a described picture shows its description in spot XY; the copy icon copies the one shown
    ev = lambda x, y: type("E", (), {"x_root": x, "y_root": y, "widget": t.Widget()})()
    app._refs_drag_start(ev(5, 5), 1)
    app._refs_drag_drop(ev(5, 5))
    assert app.lbl_refdesc["text"] == "<image3>: A blue circle.", app.lbl_refdesc["text"]
    copied.clear()
    app._refs_copy_shown()
    assert copied == ["A blue circle."]
    app.refslots.remove(1)                                            # its picture is gone: spot XY empties
    app._refs_redraw()
    assert app.lbl_refdesc["text"] == "" and app._ref_shown is None
    from pccomfy import workflows
    g = workflows.text_sampling(workflows.load_template(workflows.DESCRIBE_WORKFLOW), 42)
    tg = [n["inputs"] for n in g.values() if n["class_type"] == "TextGenerate"][0]
    assert tg["sampling_mode"] == "on" and tg["sampling_mode.seed"] == 42 and tg["sampling_mode.temperature"] == 0.7

    # BBOX: a Flux 3 Multi Image Edit switch; the request carries it only while it is ticked and the function is the right one
    pick("flux3", "multi_edit")
    assert not app.cb_bbox.winfo_manager()           # the tick is the tab "Insert reference" now (user 7.11.)
    assert app._request().bbox is False and app._hint_text == gui.models.MULTI_EDIT_TIP      # the @ tip under the prompt (user 28.11.)
    assert not hasattr(app, "lbl_refbbox")          # no tip under the slots any more (user 3.11.)
    assert app.refslots.max_refs == 3 and app.lbl_refs["text"] == "Reference images (max. 3)"      # Flux 3 with BBOX off: its usual three
    app.v_edtab.set("bbox")                         # a click on the tab (the stubbed Tk has no invoke): it sets the mode and the tick
    app._edtab_clicked()
    assert app.v_mode.get() == "multi_edit" and app.v_bbox.get() and app.v_edtab.get() == "bbox"
    assert app.refslots.max_refs == 1 and app.lbl_refs["text"] == "Reference images (max. 1)"      # Insert reference: one reference image
    assert app._request().bbox is True and app._hint_text == refslots.BBOX_TIP     # BBOX ticked: its tip under the prompt instead
    assert "name the object from the reference image" in refslots.BBOX_TIP
    assert app._request().layer_mask == "soft"      # BBOX: the margin mask, whatever the mode's start value (live finding 30.10.: "none" gave a whole new picture)
    pick("flux3", "edit")
    assert app._hint_text == gui.models.EDIT_TIP and app.v_edtab.get() == "edit"       # back on Edit canvas
    assert app._request().bbox is False
    pick("qwen", "multi_edit")               # ticked, but not a Flux 3 function
    assert app._request().bbox is False and not app._bbox_on()
    app.v_bbox.set(False)
    app._refs_bbox_changed()
    assert app._refs_max(gui.models.BY_KEY["flux3"]) == 3 and refslots.BBOX_LABEL == "Place ref. image in selection (BBOX)"     # unticked: three again

    # the tabs of the Edit function (user 7.11.): one function button "Edit", three tabs where "Reference images" was
    assert gui.MODE_LABELS[4] == ("edit", "Edit") and ("multi_edit", "Multi image edit") in gui.MODE_LABELS
    pick("flux3", "multi_edit")
    assert app.v_fn.get() == "edit" and app.v_edtab.get() == "multi"           # the Edit button stays lit on the reference tabs
    app.v_edtab.set("bbox")
    app._edtab_clicked()
    assert app.v_edtab.get() == "bbox" and app._bbox_on() and app.refslots.max_refs == 1
    app.v_edtab.set("multi")                                                   # Insert reference -> Multi image edit: only the tick changes
    app._edtab_clicked()
    assert app.v_mode.get() == "multi_edit" and not app.v_bbox.get() and app.refslots.max_refs == 3
    app.v_edtab.set("edit")                                                    # -> Edit canvas: the plain edit, no slots
    app._edtab_clicked()
    assert app.v_mode.get() == "edit" and app.v_fn.get() == "edit" and not app._refs_wanted() and app._refs_for("edit") == []
    app.v_edtab.set("bbox")
    app._edtab_clicked()
    app._on_edit_fn()                                                          # the Edit button always opens on Edit canvas, BBOX off
    assert app.v_mode.get() == "edit" and app.v_edtab.get() == "edit" and not app.v_bbox.get()
    pick("qwen", "multi_edit")                                                 # no Insert reference for a model without it
    assert app.v_edtab.get() == "multi" and not app._bbox_on()
    pick("qwen", "inpaint")
    assert app.v_fn.get() == "inpaint"                                         # Fill: its own button lights, Edit is off
    assert not app.f_edtabs.winfo_manager()                                    # Qwen has no tabs under Fill
    # Fibo has no Scribble with reference (user 15.11.): switching to it from that tab lands on Scribble on photo
    pick("flux3", "edit")
    app.v_edtab.set("refscribble")
    app._edtab_clicked()
    assert app._ref_scribble() and app.refslots.max_refs == 1
    app.v_model.set("fibo")
    app._on_model()
    assert not app._ref_scribble() and app.v_edtab.get() == "scribble", app.v_edtab.get()
    assert app.v_sketch.get() == gui.models.SCRIBBLE_PROMPTS[0][0] and not app._refs_wanted()
    assert "looks like" not in app.t_prompt.get("1.0", "end"), app.t_prompt.get("1.0", "end")     # not the text with the reference

    assert not hasattr(refslots, "apply_strokes") and not hasattr(app, "_refs_pen")      # the pen is gone
    assert refslots.thumbnail_png(Image.new("RGBA", (300, 100), (0, 0, 0, 0)), 64)[:4] == b"\x89PNG"
    print("ALL OK (refslots gui)")


if __name__ == "__main__":
    main()
