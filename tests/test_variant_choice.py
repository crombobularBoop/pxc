# tags: photocraft, window, undo
"""The picker of Fill and Remove (user 5.12., docs/plan/ergebnis-vorschau.md WF1): with `choose` a run with variants puts no
layer into PhotoCraft; variant_show(k) places exactly that variant (one visible at a time, the others stay hidden), variant_apply keeps
it as a normal layer, variant_discard takes the shown one away again. A run without `choose`, or with one result, is as before.

    python tests/test_variant_choice.py
"""
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import test_reference_mode as T  # noqa: E402
from pccomfy import workflows  # noqa: E402
from pccomfy.bridge import BridgeError, Cancelled, Request  # noqa: E402


def comfy(variants: int):
    c = T.FakeComfy()
    c.output_images = lambda hist, node_id=None: [Image.new("RGB", (64, 64), (10, 200 - 40 * k, 10)) for k in range(variants)]
    return c


def run(b, variants, pick=True, layer_mask="auto", remove=False, seq=False):
    b.comfy = comfy(1 if seq else variants)
    req = Request(mode="remove" if remove else "inpaint", workflow=str(ROOT / "workflows" / ("qwen-image-21-edit.json" if remove else "krea2-turbo-inpaint.json")),
                  variants=variants, layer_mask=layer_mask, preset="Krea 2 Fill Selection", run_no=3,
                  group_name="Fill Selection 3", choose=pick, one_by_one=seq)
    req.params = workflows.GenParams(prompt="a red ball", seed=3)
    return b.run(req)


def names(d):
    return [l.get("name", "") for l in d.layers]


def main():
    pc, _, b = T.make(tempfile.mkdtemp())
    d = pc.docs[0]
    before = names(d)
    res = run(b, 3)
    assert res["choose"] == 3 and res["layers"] == [] and res["group"] is None, res
    assert names(d) == before, "a layer was placed before the picker"
    items = b.variant_items()
    assert [it["name"] for it in items] == ["Krea 2 Fill Selection #3.1", "Krea 2 Fill Selection #3.2",
                                            "Krea 2 Fill Selection #3.3"]
    assert b.variant_shown() is None

    lid = b.variant_show(1)
    assert names(d) == before + ["Krea 2 Fill Selection #3.2"] and d.layers[-1]["id"] == lid and d.layers[-1]["visible"]
    assert b.variant_shown() == 1
    first = lid
    lid = b.variant_show(0)            # a second click swaps it: only that one is visible
    new = d.layers[len(before):]
    assert [(l["id"], l["visible"]) for l in new] == [(first, False), (lid, True)], new
    # back to one already looked at: nothing is opened or placed again (user 7.12.: "es springt viel herum")
    place, b._place_png = b._place_png, None
    assert b.variant_show(1) == first and b.variant_show(0) == lid and b.variant_show(0) == lid
    b._place_png = place
    assert [l["visible"] for l in d.layers[len(before):]] == [False, True] and b.variant_shown() == 0
    d.layers = [l for l in d.layers if l["id"] != first]       # deleted by hand: placed anew
    again = b.variant_show(1)
    assert again != first and [l["id"] for l in d.layers if l["visible"]][-1] == again
    assert b.variant_show(0) == lid
    assert b.variant_apply() == lid and b.variant_items() == [] and b.variant_shown() is None
    # another document in front: the hidden variant goes from its own one, the other stays in front
    pc.docs.append(T.Doc("other.png", [{"id": again, "img": d.layers[0]["img"], "visible": True}], None))
    pc.activate(1)
    b.variant_tidy()
    assert len(pc.docs[1].layers) == 1 and pc.session()["active"] == 1
    pc.activate(0)
    pc.docs.pop()
    assert names(d) == before + ["Krea 2 Fill Selection #3.1"], "Apply changed the layers"
    try:
        b.variant_show(0)
        raise AssertionError("a variant could be shown after Apply")
    except BridgeError:
        pass

    # closed without Apply: the shown variant goes again; with nothing shown nothing changes
    before = names(d)
    run(b, 3, remove=True)
    b.variant_show(0)
    b.variant_show(2)
    assert len(names(d)) == len(before) + 2
    b.variant_discard()
    assert names(d) == before and b.variant_items() == []
    run(b, 2)
    b.variant_discard()
    assert names(d) == before

    # no selection in sight while choosing (user 7.12.); back after Apply, Keep all or none, and one drawn meanwhile wins
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    d = pc.docs[0]
    sel = d.sel.tobytes()
    for end in ("apply", "all", "none", "drawn"):
        run(b, 2)
        b.variant_place_all()
        assert d.sel is None and len(d.channels) == 1, (end, d.channels)
        b.variant_show(1)
        assert d.sel is None
        if end == "drawn":
            d.sel = Image.new("L", (T.W, T.H), 255)
        if end in ("apply", "drawn"):
            b.variant_apply()
            b.variant_tidy()
        elif end == "all":
            b.variant_keep_all()
        else:
            b.variant_discard()
        assert d.channels == {} and (d.sel.tobytes() == sel) == (end != "drawn"), end
        d.sel = Image.frombytes("L", (T.W, T.H), sel)

    # the hard edge: the run's own mask, not the document's selection of later
    pc, _, b = T.make(tempfile.mkdtemp())
    run(b, 2, layer_mask="selection")
    b.variant_show(0)
    assert len(pc.docs[0].layers) == len(T.make(tempfile.mkdtemp())[0].docs[0].layers) + 1

    # as the window runs it since 28.11., one after the other: the picker gets all of them too (7.12.: it never opened)
    pc, _, b = T.make(tempfile.mkdtemp())
    d = pc.docs[0]
    for remove in (False, True):
        before = names(d)
        res = run(b, 3, seq=True, remove=remove)
        assert res["choose"] == 3 and res["layers"] == [] and names(d) == before, (res, names(d))
        assert [it["name"].rsplit(".", 1)[1] for it in b.variant_items()] == ["1", "2", "3"]
        b.variant_show(1)
        assert b.variant_apply() is not None and len(names(d)) == len(before) + 1
    # stopped in the third variant: the two that were done can still be chosen; a single one goes in as a layer
    for done, want in ((2, 2), (1, 0)):
        before = names(d)
        real, calls = type(b)._run, []

        def stop(*a, **k):
            calls.append(1)
            if len(calls) > done:
                b.cancel_all()
                raise Cancelled()
            return real(b, *a, **k)
        b._run = stop
        try:
            run(b, 3, seq=True)
            raise AssertionError("not cancelled")
        except Cancelled:
            pass
        del b._run
        b.reset_cancel_all()
        n, layer = b.variant_finish()
        assert n == want and (layer is None) == bool(want) and len(names(d)) == len(before) + (0 if want else 1)
        b.variant_discard()

    # without pick, or with one result: layers at once, as before
    pc, _, b = T.make(tempfile.mkdtemp())
    res = run(b, 3, pick=False)
    assert len(res["layers"]) == 3 and res.get("choose") is None and b.variant_items() == []
    res = run(b, 1)
    assert len(res["layers"]) == 1 and res.get("choose") is None
    print("ok")


def window_tests():
    """The window (gui_variants.py, WF3): a picture per variant, a click places that one, Apply keeps it for Undo, ✕ takes it
    away, a new run settles an open window."""
    try:
        import tkinter
        tkinter.Tk().destroy()
    except Exception as e:
        print(f"(window part skipped: no Tk window: {e})")
        return
    import threading
    import time
    from pccomfy import config as cfgmod, gui
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    try:
        assert app._choice_wanted("inpaint", 3) and app._choice_wanted("remove", 2)
        assert not app._choice_wanted("inpaint", 1) and not app._choice_wanted("edit", 3) and not app._choice_wanted("outpaint", 3)
        # Other settings ▸ Fill & Remove (user 7.12.): "Add all as layers" = no window; picked in the list, kept in settings.json
        host = tkinter.Frame(app.root)
        app._fill_variants_row(host)
        assert app.v_fill_variants.get() == "Choose in a window"
        app.v_fill_variants.set("Add all as layers")
        app.cb_fill_variants.event_generate("<<ComboboxSelected>>")
        app.root.update()
        assert cfgmod.get_setting("fill_variants") == "layers" and not app._choice_wanted("inpaint", 3)
        app.v_fill_variants.set("Choose in a window")
        app.cb_fill_variants.event_generate("<<ComboboxSelected>>")
        app.root.update()
        assert cfgmod.get_setting("fill_variants") is None and app._choice_wanted("inpaint", 3)
        host.destroy()
        # switching to Fill or Remove gives the number of Other settings (3 at first), out of them ×1, also after a restart or a
        # ×n set by hand (user 7.12., choice A), also from Fill to Remove; between two other functions it stays
        def go(before, now):
            app.v_mode.set(now)
            app._choice_follow_mode(before)
            return app.v_variants.get()
        app.v_variants.set(1)
        assert go("edit", "inpaint") == 3 and go("inpaint", "remove") == 3 and go("remove", "edit") == 1
        go("edit", "inpaint")
        app.v_variants.set(2)
        assert go("inpaint", "inpaint") == 2 and go("inpaint", "remove") == 3 and go("remove", "edit") == 1
        app.v_variants.set(1)                  # PxC started on Fill with the ×1 of the last session, then Remove (user 7.12.)
        assert go("remove", "inpaint") == 3 and go("inpaint", "edit") == 1
        app.v_variants.set(2)
        assert go("edit", "txt2img") == 2 and go("txt2img", "remove") == 3 and go("remove", "txt2img") == 1
        host = tkinter.Frame(app.root)
        app._fill_variants_row(host)
        assert app.v_fill_start.get() == "3"

        def start(n):
            app.v_fill_start.set(str(n))
            app.cb_fill_start.event_generate("<<ComboboxSelected>>")
            app.root.update()
        start(2)
        assert cfgmod.get_setting("fill_variants_start") == 2 and app.v_variants.get() == 1
        assert go("txt2img", "inpaint") == 2
        assert list(app.cb_fill_start.cget("values")) == ["1", "2", "3"]
        start(3)
        assert cfgmod.get_setting("fill_variants_start") is None and app.v_variants.get() == 3
        host.destroy()
        for bad in ("x", 0, 4, True):
            cfgmod.set_setting("fill_variants_start", bad)
            assert go("edit", "inpaint") == 3
        cfgmod.set_setting("fill_variants_start", None)

        # Fill and Remove at most ×3 (user 7.12.): the list beside Generate, and a larger number from an old state
        def labels():
            app._variants_menu()
            m = app.m_variants
            out = [m.entrycget(i, "label") for i in range(m.index("end") + 1)]
            m.unpost()
            return out
        app.v_mode.set("edit")
        assert labels() == [str(n) for n in range(1, 9)]
        for mode in ("inpaint", "remove"):
            app.v_mode.set(mode)
            app.v_variants.set(8)
            assert labels() == ["1", "2", "3"] and app.v_variants.get() == 3
            app.v_variants.set(8)
            assert app._request().variants == 3

        def pump(until, timeout=10.0):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                app._poll()
                app.root.update()
                if until():
                    return True
                time.sleep(0.02)
            return False

        pc, _, b = T.make(tempfile.mkdtemp())
        d = pc.docs[0]
        app.bridge = b
        before = names(d)
        run(b, 3)
        app._choice_mode, app._choice_doc = "inpaint", "scene.png"
        app._choice_open(3)
        assert app._alive(app._choice_win) and len(app._choice_cells) == 3
        # one below the other, as high as the screen allows (user 7.12.)
        assert [(c.grid_info()["row"], c.grid_info()["column"]) for c in app._choice_cells] == [(0, 1), (1, 1), (2, 1)]
        assert app._choice_thumb(8) * 8 < app.root.winfo_screenheight() and app._choice_thumb(8) <= app._choice_thumb(2)
        app._choice_win.update_idletasks()
        assert app._choice_win.winfo_reqheight() > app._choice_win.winfo_reqwidth()
        # user 10.12.: the grip stood on Discard all; the room below the buttons is as high as the grip
        assert app._choice_foot_room == app.l_choice_grip.winfo_reqheight() > app._px(8)
        assert app._choice_foot.pack_info()["pady"][1] > app._choice_foot.pack_info()["pady"][0]
        # user 10.12.: it starts smaller (140 px), the grip scales the pictures in proportion, the header switches the view;
        # view and size are kept
        from pccomfy import gui_variants as GV
        assert GV.CHOICE_THUMB == 140 and app._choice_px <= app._px(140) and app._choice_view == "v"
        assert app.b_choice_view.master is app._choice_win._pcc_bar and app.l_choice_grip.place_info()
        assert app._choice_view_tip.text == GV.CHOICE_TO_H_TIP
        ev = lambda x, y: type("E", (), {"x_root": x, "y_root": y})()      # noqa: E731
        px0 = app._choice_px
        app._choice_grip_start(ev(500, 500))
        app._choice_grip_move(ev(500, 500 + 3 * 20))        # down by 60: each of the 3 pictures 20 larger
        assert app._choice_px == app._choice_fit(3, "v", px0 + 20)
        app._choice_grip_move(ev(500 + 30, 500))            # to the right by 30 goes further: 30 larger
        assert app._choice_px == app._choice_fit(3, "v", px0 + 30)
        app._choice_grip_move(ev(500, 500 - 10000))         # never below the smallest size
        assert app._choice_px == app._px(GV.CHOICE_THUMB_MIN)
        app._choice_grip_move(ev(500, 500 + 30))
        app._choice_grip_end()
        assert cfgmod.get_setting(GV.CHOICE_SIZE_KEY) == {"v": round(app._choice_px / app.ui)}
        assert app._choice_thumb(3) == app._choice_px       # the next window starts at that size
        app._choice_flip()
        assert app._choice_view == "h" and cfgmod.get_setting(GV.CHOICE_VIEW_KEY) == "h" and GV.choice_view() == "h"
        assert [(c.grid_info()["row"], c.grid_info()["column"]) for c in app._choice_cells] == [(1, 0), (1, 1), (1, 2)]
        assert [b.pack_info()["side"] for b in (app.b_choice_apply, app.b_choice_all, app.b_choice_none)] == ["left"] * 3
        assert app._choice_view_tip.text == GV.CHOICE_TO_V_TIP and app._choice_px == app._choice_fit(3, "h", app._px(140))
        app._choice_win.update_idletasks()
        assert app._choice_win.winfo_reqwidth() > app._choice_win.winfo_reqheight()
        app._choice_flip()
        assert app._choice_view == "v" and GV.choice_view() == "v"
        assert [(c.grid_info()["row"], c.grid_info()["column"]) for c in app._choice_cells] == [(0, 1), (1, 1), (2, 1)]
        for bad in ("x", 5, True, {"v": 10}, {"v": 9999}):
            cfgmod.set_setting(GV.CHOICE_SIZE_KEY, bad)
            assert GV.choice_size("v") == 140
        cfgmod.set_setting(GV.CHOICE_SIZE_KEY, None)
        app._choice_px = app._choice_thumb(3)
        app._choice_layout()
        # all of them go in at once, #1 on top and visible (user 7.12.); a click then only shows and hides
        assert str(app.b_choice_apply.cget("state")) == "disabled" == str(app.b_choice_all.cget("state"))
        # while they go into PhotoCraft: "Waiting for results…" over PxC, the window hidden; then the other way round (8.12.)
        assert app._choice_overlay is not None and app._choice_win.state() == "withdrawn"
        shown = []
        app._choice_win.deiconify = lambda: shown.append(1)      # (the test's own PxC window is hidden, so is its window)
        ready = lambda: pump(lambda: not app._choice_busy)      # noqa: E731
        assert ready(), "the variants were not placed"
        assert app._choice_overlay is None and shown == [1], (app._choice_overlay, shown)
        every = [f"Krea 2 Fill Selection #3.{k}" for k in (3, 2, 1)]
        seen = lambda: [l["name"] for l in d.layers[len(before):] if l["visible"]]      # noqa: E731
        assert names(d) == before + every and seen() == every[2:] and b.variant_shown() == 0
        assert str(app.b_choice_apply.cget("state")) == "normal" == str(app.b_choice_all.cget("state"))
        # Discard all under Keep all (user 8.12.), ready with the others
        assert str(app.b_choice_none.cget("text")) == "Discard all" and str(app.b_choice_none.cget("state")) == "normal"
        assert app.b_choice_none.pack_info()["in"] == app.b_choice_all.pack_info()["in"]
        foot = app.b_choice_all.master.pack_slaves()
        assert foot.index(app.b_choice_none) == foot.index(app.b_choice_all) + 1
        place, b._place_png = b._place_png, None
        app._choice_show(2)
        assert ready() and seen() == every[:1]
        app._choice_show(0)
        assert ready() and seen() == every[2:] and names(d) == before + every
        b._place_png = place
        lid = d.layers[-1]["id"]
        app._choice_apply()
        assert app._choice_win is None and b.variant_items() == []
        undo, _redo = app._stacks()
        assert undo and undo[-1].get("layer") == lid, undo
        assert pump(lambda: names(d) == before + every[2:]), "Apply left another variant in PhotoCraft"

        before = names(d)
        run(b, 2)
        app._choice_open(2)
        assert ready() and len(names(d)) == len(before) + 2
        app.b_choice_none.invoke()                 # Discard all: as ✕
        assert app._choice_win is None
        assert pump(lambda: names(d) == before), "Discard all left a variant in PhotoCraft"
        run(b, 2)
        app._choice_open(2)
        assert ready() and len(names(d)) == len(before) + 2
        app._choice_close()
        assert app._choice_win is None
        assert pump(lambda: names(d) == before), "✕ left a variant in PhotoCraft"

        # G46 (user 8.12.): while the window is open, Generate and the other actions wait for a choice
        run(b, 2)
        app._choice_open(2)
        assert ready()
        from pccomfy import gui_variants
        started = []
        keep_enq = app._enqueue
        app._enqueue = lambda *a, **k: started.append("queue")
        app.generate()
        app._enqueue = keep_enq
        assert app._choice_win is not None and not started and not getattr(app, "_running", False)
        assert app._choice_blocks() and app._blocked_by_batch()
        assert gui_variants.CHOICE_FIRST in str(app.lbl_status.cget("text")) if hasattr(app, "lbl_status") else True
        # a new run that starts anyway (the queue's own) settles it: the shown variant stays, the window goes
        app._choice_settle()
        assert app._choice_win is None and names(d) == before + ["Krea 2 Fill Selection #3.1"]
        # ... and while the layers are still being placed: none of them stays behind
        before = names(d)
        run(b, 3)
        app._choice_open(3)
        app._choice_settle()
        assert pump(lambda: names(d) == before and not b.variant_items()), names(d)
        app._choice_busy = False

        # Keep all (user 7.12.): every layer stays, in a group, the shown one visible; Undo hides the group
        run(b, 3)
        app._choice_open(3)
        assert ready()
        app._choice_show(1)
        assert ready()
        grouped, keep = [], b._group
        b._group = lambda layers, name: (grouped.append((list(layers), name)), keep(layers, name))[1]
        app._choice_keep_all()
        assert pump(lambda: app._choice_win is None), "Keep all did not close the window"
        b._group = keep
        (layers, title), = grouped
        assert len(layers) == 3 and title == "Krea 2 Fill Selection #3" and b.variant_items() == [], (layers, title)
        undo, _redo = app._stacks()
        group = undo[-1]["layer"]
        b.variant_tidy()

        def flat(ls):
            for l in ls:
                yield l
                yield from flat(l.get("members") or [])
        state = {l["id"]: l["visible"] for l in flat(d.layers)}
        assert group not in layers and group in state and [state[x] for x in layers] == [False, True, False], (group, state)
        print("ok (window)")
    finally:
        app.root.destroy()


if __name__ == "__main__":
    main()
    window_tests()
