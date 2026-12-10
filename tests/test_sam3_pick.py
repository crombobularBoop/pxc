# tags: pick, mask, workflows
"""Pick object (SAM 3 click window, user 25.11.): the click logic of pccomfy.sampick (word ∪ left clicks − right clicks,
only new detections are computed), the job graph of workflows/sam3-pick.json and Bridge.pick_open / pick_masks / pick_use
/ pick_layer ("Create layer with mask", user 30.11.) against the fake PhotoCraft and ComfyUI.

    python tests/test_sam3_pick.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PCCOMFY_HOME", tempfile.mkdtemp(prefix="pccomfy-sam3_pick-"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image, ImageDraw  # noqa: E402
from pccomfy import bridge, sampick, workflows  # noqa: E402
from pccomfy.bridge import BridgeError  # noqa: E402
import test_reference_mode as T  # noqa: E402


def box_mask(size, box):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rectangle(box, fill=255)
    return m


def state_checks():
    s = sampick.PickState((100, 80))
    assert s.empty and s.items() == [] and s.combined().getbbox() is None
    s.add(10, 10)
    s.add(150, -5, add=False)                  # clamped into the picture
    assert s.points == [(10, 10, True), (99, 0, False)]
    s.set_text("  the   cup ")
    assert s.text == "the cup" and s.items()[0] == ("text", "the cup")
    assert s.needed() == [("text", "the cup"), ("pt", 10, 10), ("pt", 99, 0)] and s.combined() is None
    s.store({("text", "the cup"): box_mask((100, 80), (0, 0, 49, 79)),
             ("pt", 10, 10): box_mask((50, 40), (20, 0, 49, 39)),          # another size: scaled to the picture
             ("pt", 99, 0): box_mask((100, 80), (0, 0, 99, 19))})
    assert s.needed() == []
    m = s.combined()
    # word (left half) ∪ click (x 40..99) minus the right click's thing (the top 20 rows)
    assert m.getpixel((5, 50)) == 255 and m.getpixel((90, 50)) == 255 and m.getpixel((5, 10)) == 0 and m.getpixel((90, 10)) == 0
    assert sum(m.histogram()[1:255]) == 0          # hard: only 0 and 255
    # a new click computes only itself; the same point twice is one detection
    s.add(60, 60)
    s.add(60, 60)
    assert s.needed() == [("pt", 60, 60)]
    s.store({("pt", 60, 60): Image.new("L", (100, 80), 0)})
    assert s.last_click_empty()
    assert s.undo() and s.undo() and s.points[-1] == (99, 0, False)
    # a right click alone selects nothing
    t = sampick.PickState((20, 20))
    t.add(5, 5, add=False)
    t.store({("pt", 5, 5): Image.new("L", (20, 20), 255)})
    assert t.combined().getbbox() is None
    # a right click on a mark takes that point away, the nearest within the radius (user 29.11.)
    r = sampick.PickState((100, 80))
    r.add(10, 10)
    r.add(50, 40)
    r.add(52, 41, add=False)
    assert r.remove_near(51, 40, 3) and r.points == [(10, 10, True), (52, 41, False)]
    assert not r.remove_near(30, 30, 3) and len(r.points) == 2
    s.clear()
    assert s.empty and not s.undo() and not s.last_click_empty()
    # the file: the official one first, else any sam3 checkpoint
    assert sampick.sam3_file(["a.safetensors", sampick.SAM3_FILE, "sam3_x.safetensors"]) == sampick.SAM3_FILE
    assert sampick.sam3_file(["sub\\sam3.1_multiplex_int8.safetensors"]) == "sub\\sam3.1_multiplex_int8.safetensors"
    assert sampick.sam3_file(["flux.safetensors"]) is None and sampick.sam3_file(None) is None
    assert sampick.scale_for((4096, 1000)) == 0.5 and sampick.scale_for((800, 600)) == 1.0


def graph_checks():
    tpl = workflows.load_template(sampick.PICK_WORKFLOW)
    assert bridge.has_tag(tpl, "image") and bridge.has_tag(tpl, "output")
    det = next(n for n in tpl.values() if n["class_type"] == "SAM3_Detect")
    assert det["inputs"]["refine_iterations"] == 1 and det["inputs"]["threshold"] == 0.5     # the probe of 25.11.
    items = [("text", "cup:2"), ("pt", 12, 34), ("pt", 5, 6)]
    g, outs = sampick.build_graph(tpl, "up.png", items, "sam3_x.safetensors")
    assert list(outs.values()) == items
    links_ok = all(str(v[0]) in g for n in g.values() for v in n["inputs"].values() if isinstance(v, list) and v)
    assert links_ok
    dets = [n for n in g.values() if n["class_type"] == "SAM3_Detect"]
    assert len(dets) == 3 and sum(n["class_type"] == "CheckpointLoaderSimple" for n in g.values()) == 1
    assert next(n for n in g.values() if n["class_type"] == "LoadImage")["inputs"]["image"] == "up.png"
    assert next(n for n in g.values() if n["class_type"] == "CheckpointLoaderSimple")["inputs"]["ckpt_name"] == "sam3_x.safetensors"
    for node, it in outs.items():
        d = g[g[g[node]["inputs"]["images"][0]]["inputs"]["mask"][0]]
        if it[0] == "pt":
            assert json.loads(d["inputs"]["positive_coords"]) == [{"x": it[1], "y": it[2]}] and "conditioning" not in d["inputs"]
        else:
            assert g[d["inputs"]["conditioning"][0]]["inputs"]["text"] == "cup:2" and "positive_coords" not in d["inputs"]
        assert "negative_coords" not in d["inputs"]       # right clicks are subtracted by PxC (choice 1A)
    assert not any(n["class_type"] == "CLIPTextEncode" and not n["inputs"]["text"] for n in g.values())   # no empty word node


class PickComfy(T.FakeComfy):
    """Gives every SAM 3 output node a mask: a point selects a 20 px square around itself, a word the left half."""
    def output_images(self, hist, node_id=None):
        g = self.graphs[-1]
        d = g[g[g[node_id]["inputs"]["images"][0]]["inputs"]["mask"][0]]
        im = self.uploads[next(n for n in g.values() if n["class_type"] == "LoadImage")["inputs"]["image"]]
        m = Image.new("RGB", im.size, 0)
        if "positive_coords" in d["inputs"]:
            p = json.loads(d["inputs"]["positive_coords"])[0]
            ImageDraw.Draw(m).rectangle((p["x"] - 10, p["y"] - 10, p["x"] + 10, p["y"] + 10), fill=(255, 255, 255))
        else:
            ImageDraw.Draw(m).rectangle((0, 0, im.width // 2, im.height), fill=(255, 255, 255))
        return [m]


def bridge_checks():
    # with a selection: the picture is exactly the selection's box (no margin since 30.11.), the mask comes back there as the new selection
    tmp = tempfile.mkdtemp()
    pc, _, b = T.make(tmp, with_sel=True)
    b.comfy = PickComfy()
    got = b.pick_open()
    reg = got["region"]
    sx0, sy0, sx1, sy1 = T.SEL
    assert got["selection"] and (reg.x, reg.y) == (sx0, sy0) and abs(reg.x + reg.w - sx1) <= 1 and abs(reg.y + reg.h - sy1) <= 1, (reg, T.SEL)
    assert got["image"].size == (reg.w, reg.h) and len(pc.docs) == 1 and pc.active == 0     # the duplicate is closed again
    s = sampick.PickState(got["image"].size)
    s.add(30, 30)
    masks = b.pick_masks(s.needed())
    assert list(masks) == [("pt", 30, 30)] and masks[("pt", 30, 30)].size == got["image"].size
    s.store(masks)
    msg = b.pick_use(s.combined())
    assert "selected" in msg
    sel = pc.docs[0].sel
    assert sel is not None and sel.getbbox() == (reg.x + 20, reg.y + 20, reg.x + 41, reg.y + 41), (sel.getbbox(), reg)
    assert len(pc.docs) == 1 and len(pc.docs[0].layers) == 3            # the helper layer is gone again
    assert any(c == "history.newSnapshot" for c, _ in pc.log)          # PxC's Undo brings the old selection back
    # without a selection: the whole canvas, a word
    pc2, _, b2 = T.make(tempfile.mkdtemp(), with_sel=False)
    b2.comfy = PickComfy()
    got2 = b2.pick_open()
    assert not got2["selection"] and got2["image"].size == (T.W, T.H)
    s2 = sampick.PickState(got2["image"].size)
    s2.set_text("dog")
    s2.store(b2.pick_masks(s2.needed()))
    b2.pick_use(s2.combined())
    assert pc2.docs[0].sel.getbbox() == (0, 0, T.W // 2 + 1, T.H)
    # nothing picked, a closed document, no pick open: a clear error, the selection untouched
    try:
        b2.pick_use(Image.new("L", got2["image"].size, 0))
        raise SystemExit("an empty pick must not become a selection")
    except BridgeError as e:
        assert "click on the object" in str(e)
    pc2.docs[0].name = "other.png"
    try:
        b2.pick_use(s2.combined())
        raise SystemExit("a pick in a closed document must fail")
    except BridgeError as e:
        assert "no longer open" in str(e)
    b2.pick_close()
    for call in (lambda: b2.pick_masks([("pt", 1, 1)]), lambda: b2.pick_use(s2.combined())):
        try:
            call()
            raise SystemExit("no pick open must fail")
        except BridgeError as e:
            assert "open Cut out again" in str(e)
    # no document
    pc3, _, b3 = T.make(tempfile.mkdtemp())
    pc3.active = None
    pc3.session = lambda: {"active": None, "documents": []}
    try:
        b3.pick_open()
        raise SystemExit("no document must fail")
    except BridgeError as e:
        assert "Open a document" in str(e)


def layer_checks():
    """"Create layer with mask" (user 30.11.): a copy of the visible picture on top, the pick as its layer mask at the
    region's place, the user's selection unchanged, no helper layer or channel left, one snapshot."""
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = PickComfy()
    sel = pc.docs[0].sel.copy()
    before = pc.composite(pc.docs[0]).convert("RGB")
    n = len(pc.docs[0].layers)
    got = b.pick_open()
    reg = got["region"]
    s = sampick.PickState(got["image"].size)
    s.add(30, 30)
    s.store(b.pick_masks(s.needed()))
    msg = b.pick_layer(s.combined())
    assert "layer" in msg
    d = pc.docs[0]
    top = d.layers[-1]
    assert len(d.layers) == n + 1 and top["name"] == "Picked object", [l.get("name") for l in d.layers]
    assert top["img"].convert("RGB").tobytes() == before.tobytes()
    assert top["mask"].getbbox() == (reg.x + 20, reg.y + 20, reg.x + 41, reg.y + 41), (top["mask"].getbbox(), reg)
    assert d.sel is not None and d.sel.tobytes() == sel.tobytes() and not d.channels
    assert sum(c == "history.newSnapshot" for c, _ in pc.log) == 1
    # nothing picked: a clear error, no layer
    try:
        b.pick_layer(Image.new("L", got["image"].size, 0))
        raise SystemExit("an empty pick must not become a layer")
    except BridgeError as e:
        assert "click on the object" in str(e)
    assert len(d.layers) == n + 1
    b.pick_close()
    try:
        b.pick_layer(s.combined())
        raise SystemExit("no pick open must fail")
    except BridgeError as e:
        assert "open Cut out again" in str(e)


if __name__ == "__main__":
    state_checks()
    graph_checks()
    bridge_checks()
    layer_checks()
    print("ALL OK (sam3 pick: clicks, graph, bridge)")
