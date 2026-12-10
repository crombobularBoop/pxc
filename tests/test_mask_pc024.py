# tags: photocraft, mask
"""PhotoCraft 0.24 (issue pxc #5, decision 28.11.): Image > Duplicate starts without a selection, so the mask PxC builds in
the copy failed ("select.deselect: … no selection"). The selection now goes along as a channel and is loaded in the copy
only when the copy has none. Checked on the PhotoCraft simulator as 0.23.1 (the copy keeps the selection: the same
commands as before, plus the channel in the original) and as 0.24, with a flat copy that keeps or drops the channels,
with and without a hidden layer; a whole Fill run; the version from ui.inspect.

    python tests/test_mask_pc024.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from pccomfy import workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
from pccomfy.photocraft import PhotoCraft, PhotoCraftError  # noqa: E402
import test_reference_mode as T  # noqa: E402


def sel_box(mask):
    a = np.asarray(mask) > 127
    ys, xs = np.nonzero(a)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def check_export(v024: bool, flat_drops: bool, hidden: bool):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    pc.v024, pc.flat_drops_channels = v024, flat_drops
    if hidden:
        pc.docs[0].layers[1]["visible"] = False
    sel_before = pc.docs[0].sel.copy()
    src, mask = b._export(0, "t1", need_mask=True)
    what = (v024, flat_drops, hidden)
    assert mask is not None and sel_box(mask) == T.SEL, (what, sel_box(mask))
    assert src.size == (T.W, T.H), what
    # the user's document: back to one document, its selection as it was, no channel left behind
    assert len(pc.docs) == 1 and pc.active == 0, what
    assert pc.docs[0].channels == {}, (what, pc.docs[0].channels)
    assert np.array_equal(np.asarray(pc.docs[0].sel), np.asarray(sel_before)), what
    cmds = [c for c, _ in pc.log]
    if not v024:        # 0.23.1: the copy has the selection, nothing is loaded into it
        assert "select.loadSelection" not in cmds, cmds
    else:
        assert "select.loadSelection" in cmds, cmds
    return cmds


def main():
    for v024 in (False, True):
        for flat_drops in (False, True):
            for hidden in (False, True):
                check_export(v024, flat_drops, hidden)
    # 0.24, flat copy without channels: the full copy is taken and flattened
    cmds = check_export(True, True, False)
    assert cmds.count("image.duplicate") == 2, cmds
    # no mask needed (Edit, Refine): no channel, no extra command, 0.24 or not
    for v024 in (False, True):
        pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
        pc.v024 = v024
        src, mask = b._export(0, "t2", need_mask=False)
        assert mask is None and not any(c in ("select.saveSelection", "select.loadSelection", "channel.delete") for c, _ in pc.log)
    # no selection at all: no channel either
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    pc.v024 = True
    b._export(0, "t3", need_mask=False)
    assert not any(c == "select.saveSelection" for c, _ in pc.log)

    # the old way on 0.24 really fails (what issue #5 saw), so the simulator tests the right thing
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    pc.v024 = True
    pc.execute("image.duplicate", {"name": "x", "mergedOnly": True})
    pc.execute("layer.new.layer", {"name": "mask"})
    pc.execute("edit.fill", {"contents": "white"})
    try:
        pc.execute("select.deselect")
        raise AssertionError("0.24 simulator: deselect without a selection must fail")
    except PhotoCraftError:
        pass

    # a whole Fill run with Qwen on 0.24: a mask goes to ComfyUI and the result is placed
    for v024 in (False, True):
        pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
        pc.v024 = v024
        b.comfy = T.FakeComfy()
        req = Request(mode="inpaint", workflow=str(ROOT / "workflows" / "qwen-image-21-edit.json"), preset="X", run_no=1)
        req.params = workflows.GenParams(prompt="a red ball", seed=5)
        res = b.run(req)
        assert res["layers"], v024
        assert pc.docs[0].channels == {} and len(pc.docs) == 1, v024

    # the version: ui.inspect "updates" (0.24), else updates.status (0.23.1), else None. With 0.24 updates.status is never
    # sent: 0.24.2 shows "unknown command" in its own window for it (window test 7.12., G41)
    p = PhotoCraft.__new__(PhotoCraft)
    p.headless = False
    sent = []

    def gone(cmd, params=None):
        sent.append(cmd)
        raise PhotoCraftError("unknown command updates.status")
    p.execute = gone
    p.call = lambda method, params=None: {"updates": {"currentVersion": "0.24.2"}, "session": {}}
    assert p.version() == "0.24.2" and sent == [], sent
    p.call = lambda method, params=None: {"updates": {}, "session": {}}      # 0.24 without a version: still not asked
    assert p.version() is None and sent == [], sent
    p.call = lambda method, params=None: {"session": {}}                      # 0.23.1: no "updates" in ui.inspect
    p.execute = lambda cmd, params=None: sent.append(cmd) or {"currentVersion": "0.23.1"}
    assert p.version() == "0.23.1" and sent == ["updates.status"], sent
    p.execute = gone
    assert p.version() is None

    def no_inspect(method, params=None):
        raise PhotoCraftError("ui.inspect: unknown method")
    p.call = no_inspect
    p.execute = lambda cmd, params=None: {"currentVersion": "0.22.0"}
    assert p.version() == "0.22.0"
    p.headless = True
    p.call = lambda method, params=None: (_ for _ in ()).throw(AssertionError("headless asks no ui.inspect"))
    assert p.version() == "0.22.0"
    p.execute = gone
    assert p.version() is None
    print("test_mask_pc024: ok")


if __name__ == "__main__":
    main()
