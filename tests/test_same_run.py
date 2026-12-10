# tags: queue, workflows
"""G30 (user 4.12.): a Generate whose graph and pictures are those of the last finished run would give the same picture
again. The first click stops before ComfyUI gets anything and says SAME_RUN (a hint, no error); a second click right after
runs it anyway. Every model, the picture or selection from PhotoCraft counts (by content); a queued job and ↻ are not
checked. A fake ComfyUI over HTTP on a free port and the PhotoCraft simulator.

    python tests/test_same_run.py
"""
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from PIL import Image  # noqa: E402

from pccomfy import bridge, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402
import test_process_image as P  # noqa: E402  (the fake ComfyUI over HTTP)
import test_reference_mode as T  # noqa: E402  (the PhotoCraft simulator)

WF = ROOT / "workflows"


def req(seed=7, prompt="a lighthouse at night", mode="txt2img") -> Request:
    """Text to image with Ideogram 4 (where the user saw it). An Edit run reads the document again, which holds the result
    of the run before as a layer: another picture, so it runs (choice "Alles, auch das Bild")."""
    wf = "ideogram4-t2i.json" if mode == "txt2img" else "fibo2-edit.json"
    r = Request(mode=mode, workflow=str(WF / wf), enhance=False)
    r.params = workflows.GenParams(prompt=prompt, seed=seed)
    return r


def key_checks():
    g = {"1": {"class_type": "LoadImage", "inputs": {"image": "pcc-aaaa-image.png"}},
         "2": {"class_type": "KSampler", "inputs": {"seed": 7, "model": ["1", 0]}}}
    other_name = {**g, "1": {"class_type": "LoadImage", "inputs": {"image": "pcc-bbbb-image.png"}}}
    same_pic = {"pcc-aaaa-image.png": "h1", "pcc-bbbb-image.png": "h1"}
    assert workflows.run_key(g, same_pic) == workflows.run_key(other_name, same_pic), "the file name of a run does not count"
    assert workflows.run_key(g, {"pcc-aaaa-image.png": "h1"}) != workflows.run_key(g, {"pcc-aaaa-image.png": "h2"}), \
        "another picture is another run"
    seed8 = {**g, "2": {"class_type": "KSampler", "inputs": {"seed": 8, "model": ["1", 0]}}}
    assert workflows.run_key(g, same_pic) != workflows.run_key(seed8, same_pic)


def run_checks():
    srv, fake = P.server()
    try:
        url = f"http://127.0.0.1:{srv.server_port}"
        pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
        b.comfy = ComfyUI(url)
        assert b.run(req())["seed"] == 7 and len(fake.graphs) == 1
        # the same again: nothing goes to ComfyUI, the hint says what to do
        try:
            b.run(req())
        except bridge.SameRun as e:
            assert str(e) == bridge.SAME_RUN == "Same as the last run. Change something, or click Generate again."
        else:
            raise AssertionError("the same run went to ComfyUI")
        assert len(fake.graphs) == 1
        b.run(req())                                         # the second click runs it anyway
        assert len(fake.graphs) == 2
        try:                                                 # and the next one is "the same" again
            b.run(req())
            raise AssertionError("expected SameRun")
        except bridge.SameRun:
            pass
        b.run(req(seed=8))                                   # a change (here the seed): runs at once
        b.run(req(seed=8, prompt="a lighthouse by day"))
        assert len(fake.graphs) == 4
        # a hint that was not followed: another run in between, then the old one again is checked as new
        try:
            b.run(req(seed=8, prompt="a lighthouse by day"))
            raise AssertionError("expected SameRun")
        except bridge.SameRun:
            pass
        b.run(req(seed=9))
        try:
            b.run(req(seed=9))
            raise AssertionError("expected SameRun: the hint of before does not let this one through")
        except bridge.SameRun:
            pass
        assert len(fake.graphs) == 5
        # Edit: the result of the run before is a layer in the document now, so the next Edit reads another picture
        b.run(req(mode="edit", prompt="make it night"))
        b.run(req(mode="edit", prompt="make it night"))
        assert len(fake.graphs) == 7

        # the picture counts by its content: process_image as a Generate click sees it, a queued job / ↻ is not checked
        b2 = Bridge(P.NoPhotoCraft(), ComfyUI(url), tempfile.mkdtemp())
        pic_a, pic_b = Image.new("RGB", (64, 48), (10, 20, 30)), Image.new("RGB", (64, 48), (200, 20, 30))
        n = len(fake.graphs)
        for _ in range(3):                                   # not a Generate click: never checked
            r, p, tag = b2.begin(req(mode="edit"))
            b2.process_image(r, p, pic_a.copy(), tag=tag)
        assert len(fake.graphs) == n + 3
        b2._same_check_on = True
        r, p, tag = b2.begin(req(mode="edit"))
        try:
            b2.process_image(r, p, pic_a.copy(), tag=tag)
            raise AssertionError("expected SameRun for the same picture")
        except bridge.SameRun:
            pass
        r, p, tag = b2.begin(req(mode="edit"))
        b2.process_image(r, p, pic_b.copy(), tag=tag)        # another picture: runs
        assert len(fake.graphs) == n + 4
        b2._same_check_on = False
    finally:
        srv.shutdown()


def window_checks():
    """The window: the hint is no error, the run number is given back, the queue window keeps no row for it."""
    from pccomfy import gui
    me = types.SimpleNamespace(state={"runs": {"flux2|inpaint": 3}}, _run_number=("flux2|inpaint", 3))
    gui.App._same_run_undo_number(me)
    assert me.state["runs"] == {"flux2|inpaint": 2} and me._run_number is None
    me = types.SimpleNamespace(state={"runs": {"flux2|inpaint": 5}}, _run_number=("flux2|inpaint", 3))
    gui.App._same_run_undo_number(me)                    # another run took a number since: nothing changes
    assert me.state["runs"] == {"flux2|inpaint": 5}
    me = types.SimpleNamespace(_run_t0=123.0)
    assert gui.App._queue_note_own_done(me, bridge.SAME_RUN) is None and me._run_t0 is None
    assert not hasattr(me, "_q_own_done"), "no Done / Error row for a run that did not run"
    src = (ROOT / "pccomfy" / "gui_run.py").read_text(encoding="utf-8")
    assert "except SameRun as e:" in src and src.index("except SameRun") < src.index("except (BridgeError, ComfyError")


def main():
    key_checks()
    run_checks()
    window_checks()
    print("ALL OK (same run, G30)")


if __name__ == "__main__":
    main()
