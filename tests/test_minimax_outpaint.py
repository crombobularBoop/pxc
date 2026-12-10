# tags: expand, minimax, workflows
"""MiniMax H3 Image Expand with ausboss' outpaint LoRA (user 4.12.: "ohne AusBoss nodes testen"): its own graph (the LoRA
at 1.0 on the model, 6 steps LCM, CFG 1, no writer, no reference slots), no AusBoss pad or stitch node: the bridge pads the
new margin mid grey itself (the colour the LoRA was trained on), the prompt is the LoRA's own sentence with "<Picture 1>"
and the typed text after "Scene:", about 4 MP, Context 1.0, soft mask. Stubbed PhotoCraft and ComfyUI.

    python tests/test_minimax_outpaint.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402

from pccomfy import bridge, imaging, manifest, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

ROOT = T.ROOT
WF = ROOT / "workflows" / "minimax-h3-image-outpaint.json"
LORA = "MiniMax\\minimax-h3-image-outpaint.safetensors"


def graph_checks():
    g = workflows.load_template(WF)
    lora = [n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert len(lora) == 1 and lora[0]["inputs"]["lora_name"] == LORA and lora[0]["inputs"]["strength_model"] == 1.0
    assert "lora" not in workflows._tags(lora[0])          # fixed, not a switch of the window
    ks = next(n for n in g.values() if n["class_type"] == "KSampler")
    assert ks["inputs"]["steps"] == 6 and ks["inputs"]["cfg"] == 1 and ks["inputs"]["sampler_name"] == "lcm"
    assert ks["inputs"]["model"] == [next(k for k, n in g.items() if n is lora[0]), 0]
    assert not bridge.has_tag(g, "ref") and bridge.has_tag(g, "image") and bridge.has_tag(g, "prompt")
    assert not any("ausboss" in n["class_type"].lower() for n in g.values())     # no AusBoss nodes (only KJNodes allowed)
    assert not workflows.writer_chain(g)                                         # no prompt writer
    for n in g.values():                                    # every link points to a node of the graph
        for v in n["inputs"].values():
            if isinstance(v, list):
                assert v[0] in g, v
    # the model, the file list and the detection know it
    mode = models.MINIMAX.modes["outpaint"]
    assert mode.workflow == WF.name and mode.settings["base_res"] == 2048 and mode.settings["context"] == 1.0
    assert LORA in manifest.FILES and LORA in manifest.TABS["minimax"].modes["outpaint"].requires
    assert LORA not in manifest.TABS["minimax"].required                       # the other functions do not need it
    # the other functions and Flux 3 Expand stay as they were
    assert models.MINIMAX.modes["edit"].workflow == "minimax-h3-image-edit.json"
    assert models.FLUX3.modes["outpaint"].workflow == "flux3-klein-outpaint.json"


def prompt_checks():
    k = imaging.Box(100, 0, 200, 100)
    p = bridge.outpaint_prompt(" a quiet harbour at dusk ", False, k, (300, 100), str(WF))
    assert p == bridge.MINIMAX_OUTPAINT_PROMPT + " Scene: a quiet harbour at dusk", p
    assert p.startswith("Outpaint <Picture 1>: replace the solid gray areas")
    assert bridge.outpaint_prompt("", False, k, (300, 100), str(WF)) == bridge.MINIMAX_OUTPAINT_PROMPT
    flux = ROOT / "workflows" / "flux3-klein-outpaint.json"
    assert bridge.outpaint_prompt("x", False, k, (300, 100), str(flux)) == bridge.FLUX3_OUTPAINT_PROMPT + " Scene: x"
    assert bridge.grey_outpaint(str(WF)) and bridge.grey_outpaint(str(flux))
    assert not bridge.grey_outpaint(str(ROOT / "workflows" / "minimax-h3-image-edit.json"))


def bridge_checks():
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False, layers=2)
    pc.docs[0].layers[0]["img"].paste((255, 255, 255, 255), (T.W - 16, 0, T.W, T.H))    # new canvas on the right, white
    b.comfy = T.FakeComfy()
    req = Request(mode="outpaint", workflow=str(WF), preset="X", run_no=1, overlap=8, base_res=2048, context=1.0)
    req.params = workflows.GenParams(prompt="a stone wall", seed=5)
    res = b.run(req)
    assert res["layers"]
    up = next(im for name, im in b.comfy.uploads.items() if name.endswith("-image.png"))
    a = np.asarray(up.convert("RGB"), int)
    assert np.abs(a[:, -3:] - (128, 128, 128)).max() <= 2, a[:, -3:].reshape(-1, 3)[:3]    # the margin is grey
    assert np.abs(a[:, :3] - (128, 128, 128)).max() > 20                                    # the picture
    g = b.comfy.graphs[-1]
    cond = next(n for n in g.values() if n["class_type"] == "MiniMaxH3ImageConditioning")
    assert cond["inputs"]["prompt"] == bridge.MINIMAX_OUTPAINT_PROMPT + " Scene: a stone wall", cond["inputs"]["prompt"]
    r = res["region"]
    assert (cond["inputs"]["width"], cond["inputs"]["height"]) == up.size == imaging.gen_size(r["w"], r["h"], 2048, multiple=32), (up.size, r)


def main():
    graph_checks()
    prompt_checks()
    bridge_checks()
    print("ALL OK (MiniMax outpaint)")


if __name__ == "__main__":
    main()
