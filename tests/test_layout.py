# tags: t2i, moss, window, workflows
"""Layout to Image (LB1, user 30.11.; docs/plan/layout-boxen.md): the boxes without Tk (pccomfy/layout.py: which box a
click takes, Alt+click, handles, moving and resizing inside the picture, the JSON, the saved layouts), the graph part
(workflows.add_box_layout: the KJNodes builder goes in front of MOSS' text encoder and nothing else changes, 8A), the
request (writer off, the boxes and the builder go along) and the Layout window against the stubbed Tk (draw, choose,
Alt+click, move, resize, fields, delete, undo, JSON, the row under the prompt, an empty layout stops Generate).

    python tests/test_layout.py
"""
import json
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (the Tk stub, before pccomfy)
from pccomfy import config as cfgmod, gui_layout, inventory, layout as lay, manifest, models, workflows  # noqa: E402

gui = t.gui
ROOT = Path(__file__).resolve().parent.parent
BUILDER_INPUTS = {"width", "height", "prompt", "meta", "canvas", "elements_data", "style_palette_data", "bg_brightness",
                  "import_mode", "output_format"}     # KJNodes MossImagePromptBuilderKJ (moss_image_nodes.py, 28.10.)


def logic_checks():
    big, small = lay.new_box(0.0, 0.0, 1.0, 1.0), lay.new_box(0.4, 0.4, 0.2, 0.2, "text")
    boxes = [big, small]
    assert lay.pick(boxes, 0.5, 0.5) == 1                          # the smallest at the point (W-A)
    assert lay.pick(boxes, 0.1, 0.1) == 0
    assert lay.pick(boxes, 0.5, 0.5, current=1, cycle=True) == 0   # Alt+click: the one under it
    assert lay.pick(boxes, 0.5, 0.5, current=0, cycle=True) == 1   # ... and round again
    assert lay.pick([small], 0.1, 0.1) is None
    assert lay.handle_at(small, 0.4, 0.4, 0.01, 0.01) == "nw" and lay.handle_at(small, 0.6, 0.5, 0.01, 0.01) == "e"
    assert lay.handle_at(small, 0.5, 0.5, 0.01, 0.01) is None
    assert lay.edge_box(boxes, 0.4, 0.5, 0.01, 0.01) == 1 and lay.edge_box(boxes, 0.5, 0.5, 0.01, 0.01) is None
    assert lay.edge_box(boxes, 0.0, 0.5, 0.01, 0.01) == 0                 # the big box's outline
    m = lay.moved(small, 0.9, -0.9)                                 # never out of the picture
    assert (m["x"], m["y"]) == (0.8, 0.0) and m["w"] == 0.2
    r = lay.resized(small, "se", 0.9, 0.9)
    assert abs(r["x"] + r["w"] - 1.0) < 1e-9 and abs(r["y"] + r["h"] - 1.0) < 1e-9 and r["x"] == 0.4
    r = lay.resized(small, "w", 0.5, 0)                             # an edge never crosses the other one
    assert abs(r["w"] - lay.MIN_SIDE) < 1e-9
    c = lay.clamp({"x": 0.9, "y": 0.5, "w": -0.3, "h": 0.2})       # dragged up-left: positive sides
    assert abs(c["x"] - 0.6) < 1e-9 and abs(c["w"] - 0.3) < 1e-9
    assert [lay.color(i) for i in (0, 1, 8)] == [lay.NEON[0], lay.NEON[1], lay.NEON[0]]    # always the same order
    assert len(set(lay.NEON)) == len(lay.NEON) >= 6

    # the JSON: round trip, errors in a sentence, the builder's format
    small.update(text="SUMMER 1962", desc="title", tags="serif, bold", palette=["#ff0000"])
    layout = {"meta": "poster", "boxes": [big, small]}
    back = lay.from_json(lay.to_json(layout))
    old = lay.from_json('{"canvas": "collage", "meta": "poster", "boxes": []}')     # saved before 30.11.: still loads
    assert old == {"meta": "poster", "boxes": []} and lay.BUILDER_CANVAS == "none"
    assert '"canvas"' not in lay.to_json(layout)
    assert back["meta"] == "poster" and back["boxes"][1]["text"] == "SUMMER 1962" and back["boxes"][1]["palette"] == ["#ff0000"]
    for bad, word in (("{", "not valid"), ('{"boxes": [{"x": 0}]}', "x, y, w and h"),
                      ('{"boxes": [{"x": 0, "y": 0, "w": 1, "h": 1, "type": "car"}]}', "Unknown box type"),
                      ('{"boxes": 3}', "must be a list")):
        try:
            lay.from_json(bad)
        except ValueError as e:
            assert word in str(e), (bad, e)
        else:
            raise AssertionError(bad)
    els = json.loads(lay.elements_data(layout))
    assert [set(e) for e in els] == [{"x", "y", "w", "h", "type", "desc", "text", "tags", "palette"}] * 2
    assert lay.summary(layout).startswith("2 boxes: ") and "“SUMMER 1962”" in lay.summary(layout)
    assert lay.summary(lay.new_layout()) == "No boxes yet"
    # each box keeps its neon colour (window test 1.12. evening: the colours changed with the order); never sent to the
    # builder; its first own colour is the box colour, like KJNodes
    c = lay.clean(layout)
    assert [b["neon"] for b in c["boxes"]] == [0, 1]
    swapped = lay.clean({"boxes": [c["boxes"][1], c["boxes"][0]]})
    assert [b["neon"] for b in swapped["boxes"]] == [1, 0]
    assert lay.box_color({**swapped["boxes"][0], "palette": []}) == lay.color(1)
    assert lay.box_color({**c["boxes"][0], "palette": ["#123456", "#ffffff"]}) == "#123456"
    third = lay.clean({"boxes": c["boxes"] + [lay.new_box(0.1, 0.1, 0.1, 0.1)]})["boxes"][2]
    assert third["neon"] == 2 and lay.next_neon(c["boxes"]) == 2
    assert lay.ink_on("#ffffff") == "#000000" and lay.ink_on("#101010") == "#ffffff"
    assert "neon" not in lay.to_json(c) and chr(10) not in lay.to_json(c, compact=True)
    assert lay.from_json(lay.to_json(c, compact=True))["boxes"][1]["text"] == c["boxes"][1]["text"]

    # kept in the settings: the last one, and saved under a name
    store = {}
    get, put = store.get, store.__setitem__
    lay.save_last(put, layout)
    assert lay.load_last(get)["boxes"][1]["text"] == "SUMMER 1962"
    lay.save_named(get, put, "  Poster  A ", layout)
    lay.save_named(get, put, "b", lay.new_layout())
    assert list(lay.saved(get)) == ["b", "Poster A"]
    lay.delete_named(get, put, "b")
    assert list(lay.saved(get)) == ["Poster A"]
    store[lay.SETTING_LAST] = {"boxes": "broken"}
    assert lay.load_last(get) == lay.new_layout()


def graph_checks():
    """8A: without boxes nothing changes; with boxes one node goes in front of the positive encoder, the writer is gone."""
    tpl = workflows.load_template(str(ROOT / "workflows" / "moss-image-t2i.json"))
    tpl = workflows.bypass_prompt_writer(tpl, "a travel poster")
    p = workflows.GenParams(prompt="a travel poster", width=832, height=1216)
    plain, _ = workflows.apply_template(tpl, p, None, None, None, ref_first=False)
    g = json.loads(json.dumps(plain))
    layout = {"meta": "", "boxes": [lay.new_box(0.1, 0.1, 0.5, 0.2, "text")]}
    assert workflows.add_box_layout(g, layout, "MossImagePromptBuilderKJ")
    new = [k for k in g if k not in plain]
    assert len(new) == 1 and g[new[0]]["class_type"] == "MossImagePromptBuilderKJ"
    node = g[new[0]]["inputs"]
    assert set(node) == BUILDER_INPUTS
    assert (node["width"], node["height"], node["prompt"]) == (832, 1216, "a travel poster")
    assert json.loads(node["elements_data"])[0]["type"] == "text"
    changed = [k for k in plain if g[k] != plain[k]]
    assert changed == ["4"] and g["4"]["inputs"]["text"] == [new[0], 0]           # only the positive encoder's text
    assert not any(n["class_type"] == "TextGenerate" for n in g.values())          # the writer is off (2A)
    assert node["output_format"] == "compact"
    g2 = json.loads(json.dumps(plain))                                             # Output ▾ "Compact JSON" off
    assert workflows.add_box_layout(g2, layout, "MossImagePromptBuilderKJ", compact=False)
    assert [n for n in g2.values() if n["class_type"] == "MossImagePromptBuilderKJ"][0]["inputs"]["output_format"] == "pretty"
    # the function and its files: MOSS, the same workflow and start values as Text to image, the node greys only it
    spec, t2i = models.MOSS.modes["layout"], models.MOSS.modes["txt2img"]
    assert spec.run_as == "txt2img" and spec.workflow == t2i.workflow and spec.settings == t2i.settings
    assert manifest.mode_nodes("moss", "layout") == ("MossImagePromptBuilderKJ",) and manifest.mode_alone("moss", "layout")
    assert lay.BUILDERS["moss"] == "MossImagePromptBuilderKJ"
    inv = inventory.Inventory({k: [] for k in inventory.LIST_KINDS}, set())
    st = inv.mode_status("moss", "layout")
    assert st.nodes == ("MossImagePromptBuilderKJ",)
    assert (manifest.node_pack("MossImagePromptBuilderKJ") or ("",))[0].startswith("ComfyUI-KJNodes")


class FakeBridge:
    def __init__(self, size=(2000, 1000)):
        self.size = size

    def canvas_size(self):
        return self.size


def ev(x, y, **k):
    return types.SimpleNamespace(x=x, y=y, widget=None, **k)


def drag(app, x0, y0, x1, y1, **k):
    getattr(app, k.pop("down", "_ly_down"))(ev(x0, y0), **k) if k else app._ly_down(ev(x0, y0), cycle=False)
    app._ly_drag(ev((x0 + x1) / 2, (y0 + y1) / 2))
    app._ly_drag(ev(x1, y1))
    app._ly_up(ev(x1, y1))


def window_checks():
    import shutil
    wfdir = Path(cfgmod.WORKFLOWS_DIR)
    wfdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "workflows" / "moss-image-t2i.json", wfdir / "moss-image-t2i.json")
    app = gui.App(cfgmod.load())
    app.cb_workflow["values"] = [gui.BUILTIN, "moss-image-t2i.json"]
    app._alive = lambda w: w is not None            # the stub's windows do not answer winfo_exists
    said = []
    app._status = lambda msg, **k: said.append(msg)
    app.inv = None
    app.bridge = FakeBridge()
    app.v_model.set("moss")
    app._on_model()
    app._pick_mode("layout")
    assert app.v_mode.get() == "layout" and app._run_mode() == "txt2img"
    assert app._layout_reason() == "" and not hasattr(app, "lbl_layout")      # no summary line (user 1.12.)

    # Generate without a box: no run, the window opens
    app.generate()
    assert said == [gui_layout.LAYOUT_EMPTY] and app._layout_win is not None
    q = app._ly_q
    end = time.monotonic() + 5
    while q.empty() and time.monotonic() < end:
        time.sleep(0.01)
    app._ly_poll()
    assert app._ly_aspect == 2.0 and app._ly_dims() == (app._px(520), app._px(260))
    W, H = app._ly_dims()

    # draw two boxes: a large one, then a small one inside it with Ctrl+drag (like KJNodes, user 1.12.)
    drag(app, 0, 0, W * 0.8, H * 0.8)
    boxes = app._layout_get()["boxes"]
    assert len(boxes) == 1 and app._ly_sel == 0
    drag(app, W * 0.2, H * 0.2, W * 0.4, H * 0.4, down="_ly_down", cycle=False, draw=True)
    assert len(app._layout_get()["boxes"]) == 2 and app._ly_sel == 1
    assert len(cfgmod.get_setting(lay.SETTING_LAST)["boxes"]) == 2               # kept at once (6C)

    # choose: a click takes the smallest, Alt+click the one under it, a click on the black none
    app._ly_down(ev(W * 0.9, H * 0.9), cycle=False)
    app._ly_up(ev(W * 0.9, H * 0.9))
    assert app._ly_sel is None
    app._ly_down(ev(W * 0.3, H * 0.3), cycle=False)
    app._ly_up(ev(W * 0.3, H * 0.3))
    assert app._ly_sel == 1
    app._ly_down(ev(W * 0.3, H * 0.3), cycle=True)
    app._ly_up(ev(W * 0.3, H * 0.3))
    assert app._ly_sel == 0
    app._ly_down(ev(W * 0.3, H * 0.3), cycle=True)
    assert app._ly_sel == 1
    app._ly_up(ev(W * 0.3, H * 0.3))

    # a drag inside a box moves it, like KJNodes (user 1.12.; on 30.11. it drew); then undo it
    before = dict(app._layout_get()["boxes"][1])
    drag(app, W * 0.25, H * 0.25, W * 0.35, H * 0.35)
    moved = app._layout_get()["boxes"][1]
    assert len(app._layout_get()["boxes"]) == 2 and abs(moved["x"] - (before["x"] + 0.1)) < 1e-6 and app._ly_sel == 1
    app._ly_undo_key(ev(0, 0))
    assert abs(app._layout_get()["boxes"][1]["x"] - before["x"]) < 1e-6
    # move a box by its outline, then resize it by its south-east handle; one undo step each
    before = dict(app._layout_get()["boxes"][1])
    ex, ey = before["x"] * W, (before["y"] + before["h"] / 2) * H
    drag(app, ex, ey, ex + W * 0.1, ey)
    after = app._layout_get()["boxes"][1]
    assert abs(after["x"] - (before["x"] + 0.1)) < 1e-6 and abs(after["y"] - before["y"]) < 1e-6 and app._ly_sel == 1
    b = after
    drag(app, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H, (b["x"] + b["w"]) * W + 26, (b["y"] + b["h"]) * H + 26)
    r = app._layout_get()["boxes"][1]
    assert abs(r["w"] - (b["w"] + 26 / W)) < 1e-6 and abs(r["x"] - b["x"]) < 1e-6
    app._ly_undo_key(ev(0, 0))
    assert abs(app._layout_get()["boxes"][1]["w"] - b["w"]) < 1e-6
    app._ly_undo_key(ev(0, 0))
    assert abs(app._layout_get()["boxes"][1]["x"] - before["x"]) < 1e-6

    # Ctrl+drag draws even on the chosen box (like KJNodes, user 1.12.; was Shift)
    drag(app, W * 0.22, H * 0.22, W * 0.3, H * 0.3, down="_ly_down", cycle=False, draw=True)
    assert len(app._layout_get()["boxes"]) == 3 and app._ly_sel == 2

    # the fields write into the chosen box; Text only for a text box
    app.v_ly_desc.set("red vintage car")
    assert app._layout_get()["boxes"][2]["desc"] == "red vintage car"
    assert app.e_ly["text"].cget("state") == "disabled"
    app.v_ly_type.set("text")
    app._ly_field_changed("type")
    assert app.e_ly["text"].cget("state") == "normal"
    app.v_ly_text.set("SUMMER")
    assert app._layout_get()["boxes"][2]["text"] == "SUMMER"
    app.v_ly_meta.set("poster")
    assert app._layout_get()["meta"] == "poster" and "canvas" not in app._layout_get()
    assert not hasattr(app, "cb_ly_canvas")             # the canvas kind is out of the window (user 30.11.: "Raus")

    # order, duplicate, delete
    app._ly_order(-1)
    assert app._ly_sel == 1 and app._layout_get()["boxes"][1]["text"] == "SUMMER"
    app._ly_duplicate()
    assert len(app._layout_get()["boxes"]) == 4 and app._ly_sel == 3
    app._ly_delete()
    assert len(app._layout_get()["boxes"]) == 3

    # the JSON: open, an error stays in the window, a good one becomes the layout
    app._ly_json_toggle()
    assert json.loads(app.t_ly_json.get("1.0", "end"))["meta"] == "poster"
    app.t_ly_json.delete("1.0", "end")
    app.t_ly_json.insert("1.0", "{oops")
    app._ly_json_apply()
    assert "not valid" in app.lbl_ly_json.cget("text") and len(app._layout_get()["boxes"]) == 3
    app.t_ly_json.delete("1.0", "end")
    app.t_ly_json.insert("1.0", json.dumps({"boxes": [{"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3, "type": "character",
                                                       "desc": "a dog"}]}))
    app._ly_json_apply()
    assert [b["desc"] for b in app._layout_get()["boxes"]] == ["a dog"]

    # the request: the boxes and the builder go along, the writer is off
    req = app._request()
    assert req.mode == "txt2img" and req.box_layout["boxes"][0]["desc"] == "a dog"
    assert req.layout_builder == "MossImagePromptBuilderKJ" and req.enhance is False
    app._pick_mode("txt2img")
    assert app._request().box_layout is None

    # an old KJNodes: the button is grey and says why (9A)
    app._pick_mode("layout")
    app.inv = inventory.Inventory({k: [] for k in inventory.LIST_KINDS}, set())
    app._update_layout_row()
    assert app.b_layout.cget("state") == "disabled" and gui_layout.LAYOUT_NO_NODE in app.tt_layout.text
    app._ly_close()
    assert app._layout_win is None


def main():
    logic_checks()
    graph_checks()
    window_checks()
    print("test_layout: ok")


if __name__ == "__main__":
    main()
