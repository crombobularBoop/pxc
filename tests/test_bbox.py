# tags: mask, multiedit, flux3, workflows
"""BBOX in Multi Image Edit (Flux 3): the selection becomes the box <obj_1>. The graph change (workflows.add_layout) and the whole
bridge run against the PhotoCraft simulator and the fake ComfyUI of test_reference_mode.

    python tests/test_bbox.py
"""
import json
import sys
import tempfile

import numpy as np
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as t  # noqa: E402
from pccomfy import bridge, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

WF = str(t.ROOT / "workflows" / "flux3-klein-edit.json")


def run(prompt, bbox=True, with_sel=True, layer_mask="auto"):
    tmp = tempfile.mkdtemp()
    pc, _, b = t.make(tmp, with_sel=with_sel)
    b.comfy = t.FakeComfy()
    req = Request(mode="edit", workflow=WF, bbox=bbox, enhance=False, layer_mask=layer_mask)
    req.params = workflows.GenParams(prompt=prompt, seed=7)
    res = b.run(req)
    return pc, b, res


def prompt_node(graph):
    return next(n for n in graph.values() if "pc:prompt" in n.get("_meta", {}).get("title", ""))


def main():
    assert {m.key for m in models.MODELS if m.bbox} == {"flux3"}      # BBOX is a Flux 3 switch only

    # the graph change on its own
    g = json.loads(Path(WF).read_text(encoding="utf-8"))
    n_before = len(g)
    old_text = prompt_node(g)["inputs"]["text"]
    workflows.add_layout(g, (110, 40, 80, 60), (200, 120), desc="a tent")
    assert len(g) == n_before + 2
    bb = next(v for v in g.values() if v["class_type"] == "CreateBoundingBoxes")
    lay_id, lay = next((k, v) for k, v in g.items() if v["class_type"] == "Flux3LayoutPrompt")
    assert bb["inputs"]["width"] == 200 and bb["inputs"]["height"] == 120 and bb["inputs"]["editor_state"] == {"__value__": []}
    boxes = json.loads(bb["inputs"]["bboxes"])
    assert boxes == [{"x": 110, "y": 40, "width": 80, "height": 60,
                      "metadata": {"type": "obj", "text": "", "desc": "a tent", "palette": []}}]
    assert lay["inputs"]["prompt"] == old_text and lay["inputs"]["element"][1] == 2
    assert prompt_node(g)["inputs"]["text"] == [lay_id, 0]            # the text encoder reads the layout node now
    assert bb is g[lay["inputs"]["element"][0]]

    # a run with a selection: the box is the selection, the sentence is added, the selection is still there afterwards
    pc, b, res = run("replace the tent with a dog")
    graph = b.comfy.graphs[-1]
    bb = next(v for v in graph.values() if v["class_type"] == "CreateBoundingBoxes")
    x, y, w, h = t.SEL[0], t.SEL[1], t.SEL[2] - t.SEL[0], t.SEL[3] - t.SEL[1]
    got = json.loads(bb["inputs"]["bboxes"])[0]
    assert (got["x"], got["y"], got["width"], got["height"]) == (x, y, w, h), got
    assert (bb["inputs"]["width"], bb["inputs"]["height"]) == (t.W, t.H)
    lay = next(v for v in graph.values() if v["class_type"] == "Flux3LayoutPrompt")
    assert lay["inputs"]["prompt"] == "replace the tent with a dog. " + bridge.BBOX_SENTENCE, lay["inputs"]["prompt"]
    assert bridge.bbox_prompt("on the floor.") == "on the floor. " + bridge.BBOX_SENTENCE   # no second full stop (T1 5.12.)
    assert pc.doc.sel is not None, "BBOX must leave the user's selection as it is"
    assert res["layers"]

    # the layer mask: the box grown by 50 % on every side, soft edge; a hard picture-sized layer without it
    from pccomfy import imaging  # noqa: E402
    box = imaging.Box(x, y, w, h)
    m = imaging.box_margin_mask(box, (t.W, t.H), bridge.BBOX_MARGIN, 0.0)
    a = np.asarray(m)
    dx, dy = round(w * bridge.BBOX_MARGIN), round(h * bridge.BBOX_MARGIN)
    gx0, gy0 = max(0, x - dx), max(0, y - dy)
    gx1, gy1 = min(t.W, x + w + dx), min(t.H, y + h + dy)
    assert a[gy0:gy1, gx0:gx1].min() == 255 and a.sum() == 255 * (gx1 - gx0) * (gy1 - gy0)
    soft = imaging.box_margin_mask(box, (t.W, t.H), bridge.BBOX_MARGIN, 20.0)
    s_ = np.asarray(soft)
    assert s_[(y + h // 2), (x + w // 2)] == 255 and 0 < s_[gy0, (x + w // 2)] < 255
    assert s_[0, 0] == 0
    # outside=True (Insert reference, user 16.11.): the grown box stays fully opaque, the soft edge lies beyond it
    big = imaging.Box(200, 150, 200, 100)
    o_ = np.asarray(imaging.box_margin_mask(big, (800, 600), bridge.BBOX_MARGIN, 10.0, outside=True))
    c_ = np.asarray(imaging.box_margin_mask(big, (800, 600), bridge.BBOX_MARGIN, 10.0))
    ox0, oy0, ox1, oy1 = 200 - 30, 150 - 15, 400 + 30, 250 + 15          # the box grown by 15 %
    assert o_[oy0:oy1, ox0:ox1].min() >= 254, o_[oy0:oy1, ox0:ox1].min()
    assert c_[oy0:oy1, ox0:ox1].min() < 200                               # centred: the box's own edge is half see-through
    assert 0 < o_[200, ox1 + 15] < 255 and o_[0, 0] == 0                    # soft beyond the box, nothing far away
    assert np.array_equal(np.asarray(imaging.box_margin_mask(big, (800, 600), 0.15, 0.0, outside=True)),
                          np.asarray(imaging.box_margin_mask(big, (800, 600), 0.15, 0.0)))   # no feather: no change
    src_b = "".join((Path(bridge.__file__).parent / f).read_text(encoding="utf-8")
                    for f in ("bridge.py", "bridge_tools.py"))   # the preview went to bridge_tools.py (tempo plan S3, 24.11.)
    assert src_b.count("BBOX_MARGIN, req.feather_pct, outside=True)") == 2            # the layer mask and the preview
    assert "box_margin_mask(bbox, (W, H), BBOX_MARGIN, req.feather_pct).crop" in src_b    # Flux 3 Fill unchanged
    n_masked = lambda pc_:sum(1 for l in pc_.doc.layers if l.get("mask") is not None)
    pc, b, res = run("replace the tent with a dog")
    assert n_masked(pc) >= 1, "BBOX with auto layer mask must give the result a layer mask"
    assert pc.doc.sel is not None, "the selection must come back after the soft mask used it"
    pc, b, res = run("replace the tent with a dog", layer_mask="none")
    assert n_masked(pc) == 0, "layer mask none = no mask"

    # colour fit: a result that is brighter and tinted outside the box zone is pulled back to the original there
    import numpy as _np
    from PIL import Image as _I
    yy, xx = _np.mgrid[0:120, 0:200]
    src = _np.stack([40 + xx // 2, 60 + yy, 100 + (xx + yy) // 4], axis=-1).astype(_np.uint8)
    gen = _np.clip(src.astype(float) * 1.12 + _np.array([6, -4, 9]), 0, 255).astype(_np.uint8)
    far = imaging.box_margin_mask(box, (200, 120), bridge.BBOX_MARGIN + 0.1, 0.0).point(lambda v: 255 if v < 128 else 0)
    fit = _np.asarray(imaging.match_outside(_I.fromarray(gen), _I.fromarray(src), far)).astype(float)
    o = _np.asarray(far) > 127
    assert abs(fit[o] - src[o]).mean() < 1.0 < abs(gen[o].astype(float) - src[o]).mean(), "outside must be fitted"
    tiny = imaging.box_margin_mask(imaging.Box(0, 0, 200, 120), (200, 120), 0.0, 0.0).point(lambda v: 255 if v < 128 else 0)
    assert _np.array_equal(_np.asarray(imaging.match_outside(_I.fromarray(gen), _I.fromarray(src), tiny)), gen)   # nothing to fit on

    # zoom (T1 N5, user 5.12.): the picture beyond the box moved = most of it changed; a slight tint is no zoom
    assert imaging.outside_changed(_I.fromarray(src), _I.fromarray(src), far) == 0.0
    tint = _np.clip(src.astype(int) + 8, 0, 255).astype(_np.uint8)
    assert imaging.outside_changed(_I.fromarray(tint), _I.fromarray(src), far) == 0.0
    photo = _np.where(((xx // 7 + yy // 5) % 2)[..., None] == 1, src, 255 - src).astype(_np.uint8)   # a picture with detail
    zoomed = _np.asarray(_I.fromarray(photo).crop((30, 18, 170, 102)).resize((200, 120)))
    assert imaging.outside_changed(_I.fromarray(zoomed), _I.fromarray(photo), far) > imaging.ZOOM_LIMIT
    assert imaging.outside_changed(_I.fromarray(zoomed), _I.fromarray(photo), tiny) == 0.0       # nothing beyond the box
    assert "zoomed" in res and isinstance(res["zoomed"], list), res
    from pccomfy.gui_common import zoom_text  # noqa: E402
    assert zoom_text([]) == "" and zoom_text(None) == ""
    assert zoom_text([1]) == " · the picture around the box moved: run it again with a new seed"
    assert zoom_text([3, 1], 3) == " · the picture around the box moved in #1, #3: run it again with a new seed"
    src_r = (Path(bridge.__file__).parent / "gui_run.py").read_text(encoding="utf-8")
    assert 'zoom_text(res.get("zoomed")' in src_r and "{zoom}\"))" in src_r      # the Done line carries it

    # the user's own <obj_1> is left alone
    pc, b, res = run("replace the tent <obj_1> with a dog")
    lay = next(v for v in b.comfy.graphs[-1].values() if v["class_type"] == "Flux3LayoutPrompt")
    assert lay["inputs"]["prompt"] == "replace the tent <obj_1> with a dog"

    # no selection: no run at all (user 23.11.: "flux 3 reference shouldn't work without a selection"; was a plain edit)
    tmp = tempfile.mkdtemp()
    pc, _, b = t.make(tmp, with_sel=False)
    b.comfy = t.FakeComfy()
    req = Request(mode="edit", workflow=WF, bbox=True, enhance=False)
    req.params = workflows.GenParams(prompt="make it night", seed=7)
    try:
        b.run(req)
        raise AssertionError("Insert reference ran without a selection")
    except bridge.BridgeError as e:
        assert str(e) == bridge.BBOX_NO_SELECTION, e
    assert not b.comfy.graphs, "nothing may go to ComfyUI"
    assert bridge.BBOX_NO_SELECTION == "Insert reference needs a selection: draw a rectangle where the object goes."

    # BBOX off: the selection is ignored as before (the whole picture is selected, no box nodes)
    pc, b, res = run("make it night", bbox=False)
    assert all(v["class_type"] not in ("CreateBoundingBoxes", "Flux3LayoutPrompt") for v in b.comfy.graphs[-1].values())
    print("ok")


if __name__ == "__main__":
    main()
