# tags: queue, mask, fill, remove, expand
"""Fill, Remove and Expand ×n one picture after the other (user 28.11.: "x3 dass 3 bilder erzeugt werden", each with its own
row, ✕ and ↻): before, ×n was one ComfyUI job with n pictures. On the PhotoCraft simulator as 0.23.1 and 0.24: n graphs
with batch 1 and n seeds, one export (variant 2 and later take variant 1's picture and mask, also when the selection or
Expand's empty area is gone after variant 1 was placed), n result layers in one group, the user's selection and no
channel left behind; ×1 stays one graph as before.

    python tests/test_variants_fill_seq.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from pccomfy import workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402


def batch_of(g):
    for n in g.values():
        for k in ("batch_size", "amount"):
            if isinstance(n.get("inputs", {}).get(k), int):
                return n["inputs"][k]
    return 1


def seed_of(g):
    for n in g.values():
        for k in ("seed", "noise_seed"):
            if isinstance(n.get("inputs", {}).get(k), int):
                return n["inputs"][k]
    return None


def run(mode, wf, v024, variants, **kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=(mode != "outpaint"), layers=1 if mode == "outpaint" else 3)
    pc.v024 = v024
    if mode == "outpaint":
        pc.docs[0].layers[0]["img"].paste((255, 255, 255, 255), (T.W - 40, 0, T.W, T.H))    # the white strip Crop added
    b.comfy = T.FakeComfy()
    req = Request(mode=mode, workflow=str(ROOT / "workflows" / wf), preset="X", run_no=1, variants=variants,
                  one_by_one=variants > 1, enhance=False, overlap=8, **kw)
    req.params = workflows.GenParams(prompt="a red ball" if mode == "inpaint" else "", seed=100)
    res = b.run(req)
    return pc, b, res


def main():
    cases = (("inpaint", "qwen-image-21-edit.json", {}), ("remove", "qwen-image-21-edit.json", {}),
             ("remove", "flux2-klein-edit.json", {"layer_mask": "soft"}), ("outpaint", "qwen-image-21-edit.json", {}),
             ("outpaint", "flux3-klein-edit.json", {}))
    for v024 in (False, True):
        for mode, wf, kw in cases:
            what = (mode, wf, v024)
            # ×1: one graph, as before
            pc, b, res = run(mode, wf, v024, 1, **kw)
            assert len(b.comfy.graphs) == 1 and res["layers"], what
            # ×3: three graphs of one picture each, three seeds, one export, three layers in one group
            pc, b, res = run(mode, wf, v024, 3, **kw)
            gs = b.comfy.graphs
            assert len(gs) == 3, (what, len(gs))
            assert [batch_of(g) for g in gs] == [1, 1, 1], what
            seeds = [seed_of(g) for g in gs]
            assert seeds[0] == 100 and len(set(seeds)) == 3, (what, seeds)
            exports = [p for c, p in pc.log if c == "image.duplicate" and "probe" not in p.get("name", "")]
            assert len(exports) == 1, (what, exports)
            assert len(res["layers"]) == 3 and res.get("group"), (what, res)
            assert [r["status"] for r in b.seq_rows] == ["done"] * 3, (what, b.seq_rows)
            assert pc.docs[0].channels == {} and len(pc.docs) == 1, what
            if mode == "outpaint":     # Expand again right after hides all three results, not only the last one
                assert sorted(b._last_expand["layers"]) == sorted(res["layers"]), what
    # Remove ×3 with a writer that names the object: it names it once
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = T.FakeComfy()
    named = []
    b._describe = lambda crop, say, question, clip=None: named.append(question) or "red square"
    req = Request(mode="remove", workflow=str(ROOT / "workflows" / "flux2-klein-edit.json"), preset="X", run_no=1, variants=3,
                  one_by_one=True, enhance=False, remove_style="F", remove_writer="writer.safetensors", layer_mask="soft")
    req.params = workflows.GenParams(prompt="", seed=7)
    b.run(req)
    assert len(b.comfy.graphs) == 3 and len(named) == 1, named
    print("test_variants_fill_seq: ok")


if __name__ == "__main__":
    main()
