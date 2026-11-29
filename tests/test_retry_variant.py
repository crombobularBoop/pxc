# tags: queue, mask, fill, remove, expand
"""↻ of one variant of a direct run (user 28.11.: "x3 dass 3 bilder erzeugt werden", every function, ↻ only for a short
while): the run keeps its plan (Bridge.last_plan: request, params, the job with picture, mask, scribble and Expand area,
document, canvas size, first seed, the text its writer wrote); Bridge.process_plan makes variant k from it with the seed
first + 7919 * k and takes nothing from PhotoCraft again; the queue runs it as a job of its own (BatchSpec.plan) and
places it only into the run's document at the run's size (else jobqueue.PLAN_CHANGED); forget_plans lets the kept
pictures go. On the PhotoCraft simulator of test_reference_mode.py, the queue against the fake ComfyUI of
test_jobqueue.py (a free port, never 8188).

    python tests/test_retry_variant.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_jobqueue as Q  # noqa: E402  (sets PCCOMFY_HOME before pccomfy is imported)

from PIL import Image  # noqa: E402

from pccomfy import jobqueue as JQ, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

QWEN = str(ROOT / "workflows" / "qwen-image-21-edit.json")


def seed_of(g):
    for n in g.values():
        for k in ("seed", "noise_seed"):
            if isinstance(n.get("inputs", {}).get(k), int):
                return n["inputs"][k]
    return None


def fill_req(variants=1, **kw):
    req = Request(mode="inpaint", workflow=QWEN, preset="X", run_no=3, group_name="Fill 3", variants=variants,
                  one_by_one=variants > 1, enhance=False, **kw)
    req.params = workflows.GenParams(prompt="a red ball", seed=100)
    return req


def no_progress(*a, **k):
    pass


def test_bridge_plan():
    # Fill ×3: the plan holds the run's document, size, first seed and the job of the first variant
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = T.FakeComfy()
    b.run(fill_req(3))
    plan = b.last_plan
    assert plan and plan["doc"] == "scene.png" and plan["size"] == (T.W, T.H), plan
    assert plan["first_seed"] == 100 and plan["n"] == 3 and plan["job"].mask is not None
    # the user goes on: another selection, then none; ↻ of variant 3 still takes the run's picture and mask
    pc.docs[0].sel = Image.new("L", (T.W, T.H), 0)
    pc.execute("select.deselect")
    dups = sum(1 for c, _ in pc.log if c == "image.duplicate")
    graphs = len(b.comfy.graphs)
    req, p, out = b.process_plan(plan, 2, "r3", no_progress)
    assert sum(1 for c, _ in pc.log if c == "image.duplicate") == dups, "↻ takes nothing from PhotoCraft again"
    assert len(b.comfy.graphs) == graphs + 1 and seed_of(b.comfy.graphs[-1]) == (100 + 2 * 7919) % 2**31
    assert p.seed == (100 + 2 * 7919) % 2**31 and req.variants == 1
    b._placing_plan = True
    res = b._place(req, p, out, 0, "scene.png", "r3", no_progress)
    b._placing_plan = False
    assert res["layers"], res
    # the hard edge (layer mask "selection") comes from the run's mask, not from the document's (empty) selection
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = T.FakeComfy()
    b.run(fill_req(1, layer_mask="selection"))
    plan = b.last_plan
    pc.execute("select.deselect")
    req, p, out = b.process_plan(plan, 0, "r1", no_progress)
    assert p.seed == 100
    b._placing_plan = True
    try:
        assert b._place(req, p, out, 0, "scene.png", "r1", no_progress)["layers"]
    finally:
        b._placing_plan = False
    # Expand: the empty area is covered by the result now; the plan still knows where the original lies
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False, layers=1)
    pc.docs[0].layers[0]["img"].paste((255, 255, 255, 255), (T.W - 40, 0, T.W, T.H))
    b.comfy = T.FakeComfy()
    req0 = Request(mode="outpaint", workflow=QWEN, preset="X", run_no=1, overlap=8, enhance=False)
    req0.params = workflows.GenParams(prompt="", seed=9)
    b.run(req0)
    req, p, out = b.process_plan(b.last_plan, 0, "e1", no_progress)
    assert out.job.keep is not None and p.seed == 9
    # a run that took nothing (no selection for Fill): no plan
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    try:
        b.run(fill_req(1))
    except Exception:
        pass
    assert b.last_plan is None


def test_queue_plan():
    srv, fake = Q.server()
    try:
        url = f"http://127.0.0.1:{srv.server_port}"
        tmp = tempfile.mkdtemp()
        pc, _, _b = T.make(tmp, with_sel=True)
        r, got, b = Q.runner(url, pc=pc, tmp=tmp)
        pc.v024 = True              # PhotoCraft 0.24 too
        b.run(fill_req(3))
        plan = b.last_plan
        assert plan, "the run keeps its plan"
        dups = sum(1 for c, _ in pc.log if c == "image.duplicate")
        spec = JQ.BatchSpec(request=plan["req"], source=JQ.SOURCE_ACTIVE, dry_run=False, kind=JQ.K_GENERATE,
                            label="Fill Selection · Qwen Image 2.1", model="Qwen Image 2.1", plan=plan, plan_k=1)
        bid = r.start_batch(spec)
        Q.wait_until(lambda: any(k == "batch-done" and (d or {}).get("id", bid) == bid for k, d in got), what="the ↻ job")
        j = r.jobs(bid)[0]
        assert j["status"] == JQ.DONE and j["placed"] == "layer", j
        assert j["seed"] == (100 + 7919) % 2**31 and j["mode"] == "inpaint", j
        assert sum(1 for c, _ in pc.log if c == "image.duplicate") == dups, "the job took no new picture"
        assert not r.has_plan(bid), "done: the plan is let go"
        # the document got another size meanwhile: the variant is not placed, it says why
        spec.plan_k = 2
        pc.docs[0].name = "renamed.png"            # the run's document is gone (closed, or another one)
        bid2 = r.start_batch(spec)
        Q.wait_until(lambda: r.jobs(bid2) and r.jobs(bid2)[0]["status"] in JQ.FINISHED, what="the second ↻ job")
        j2 = r.jobs(bid2)[0]
        assert j2["status"] == JQ.ERROR and j2["error"] == JQ.PLAN_CHANGED, j2
        # forget_plans: what is finished goes, nothing waits
        assert r.forget_plans() >= 1 and not r.has_plan(bid2)
    finally:
        r.shutdown(2.0)
        srv.shutdown()


def main():
    test_bridge_plan()
    test_queue_plan()
    print("test_retry_variant: ok")


if __name__ == "__main__":
    main()
