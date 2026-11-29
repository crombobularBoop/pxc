# tags: models, workflows
"""Image to image as Denoise in Text to image (user 26.11., issue pxc #2, docs/plan/image-to-image.md, package I2): below 1.0
the start picture, encoded with the workflow's own VAE, replaces the empty latent of every model's Text to image graph;
a KSampler gets the denoise, a SamplerCustom(Advanced) keeps its schedule and runs its last part (SplitSigmasDenoise).

    python tests/test_image_to_image.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PCCOMFY_HOME", tempfile.mkdtemp())
sys.path.insert(0, str(ROOT))

from pccomfy import bridge, models, workflows  # noqa: E402

WF = ROOT / "workflows"
QWEN_T = "qwen_image_2.1_turbo_int8_convrot.safetensors"


def build(wf, start=None, denoise=1.0, batch=1, **kw):
    p = workflows.GenParams(prompt="a fox", seed=5, width=1024, height=1024, batch=batch)
    req = bridge.Request(mode="txt2img", workflow=str(WF / wf), params=p, enhance=False, start_denoise=denoise, **kw)
    graph, _ = bridge.Bridge._graph(object(), req, p, None, None, str(WF / wf), start_name=start)
    return graph


def links_ok(graph):
    for nid, n in graph.items():
        if not isinstance(n, dict):
            continue
        for k, v in n.get("inputs", {}).items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int):
                assert str(v[0]) in graph, (nid, k, v)


def sampler_of(graph):
    sid = workflows.main_sampler(graph)
    if sid is None:
        sid = next(nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") in workflows.SAMPLERS_CUSTOM
                   and workflows._decode_vae(graph, nid))
    return sid


def check(wf, **kw):
    plain = build(wf, **kw)
    assert not any("_pci2i_" in k for k in plain), wf           # 1.0 / no picture: the graph as always
    g = build(wf, start="pcc-x-start.png", denoise=0.4, **kw)
    links_ok(g)
    sid = sampler_of(g)
    node = g[sid]
    enc = g[node["inputs"]["latent_image"][0]]
    assert enc["class_type"] == "VAEEncode", (wf, enc)
    assert g[enc["inputs"]["pixels"][0]]["inputs"]["image"] == "pcc-x-start.png"
    assert enc["inputs"]["vae"] == workflows._decode_vae(g, sid), wf          # the VAE that decodes the result
    if node["class_type"] in workflows.SAMPLERS_CUSTOM:
        split = g[node["inputs"]["sigmas"][0]]
        assert split["class_type"] == "SplitSigmasDenoise" and node["inputs"]["sigmas"][1] == 1 and split["inputs"]["denoise"] == 0.4, wf
    else:
        assert node["inputs"]["denoise"] == 0.4, wf
    return g, node


def main():
    t2i = sorted({m.modes["txt2img"].workflow for m in models.MODELS if "txt2img" in m.modes})
    assert len(t2i) == 7, t2i                 # every model has Text to image (user 26.11.: "alle modelle")
    kinds = {}
    for wf in t2i:
        _, node = check(wf)
        kinds[wf] = node["class_type"]
    assert kinds["flux2-klein-t2i.json"] == "SamplerCustomAdvanced", kinds
    assert kinds["moss-image-t2i.json"] == kinds["minimax-h3-image-t2i.json"] == "KSampler", kinds

    # MiniMax: the latent came from its conditioning node (output 1), the conditioning itself stays
    g, node = check("minimax-h3-image-t2i.json")
    assert any(n.get("class_type") == "MiniMaxH3ImageConditioning" for n in g.values() if isinstance(n, dict))

    # Qwen Turbo: the fixed sigma schedule stays and is cut to the denoise
    g, node = check("qwen-image-21-t2i.json", turbo=False, variant=QWEN_T)
    assert node["class_type"] == "SamplerCustom", node["class_type"]
    split = g[node["inputs"]["sigmas"][0]]
    assert g[split["inputs"]["sigmas"][0]]["class_type"] == "ManualSigmas"

    # ×n in one batch: the start latent is repeated
    g = build("fibo2-t2i.json", start="s.png", denoise=0.5, batch=3)
    sid = sampler_of(g)
    rep = g[g[sid]["inputs"]["latent_image"][0]]
    assert rep["class_type"] == "RepeatLatentBatch" and rep["inputs"]["amount"] == 3

    # the switch itself
    p = workflows.GenParams(prompt="x")
    assert bridge.starts_from_image(bridge.Request(mode="txt2img", params=p, start_denoise=0.5))
    assert not bridge.starts_from_image(bridge.Request(mode="txt2img", params=p))
    assert not bridge.starts_from_image(bridge.Request(mode="edit", params=p, start_denoise=0.5))

    # process_image uploads the whole picture at the size the model draws as the start (stopped right after the upload)
    from PIL import Image

    class Stop(Exception):
        pass

    class Comfy:
        def __init__(self):
            self.up = []

        def upload_image(self, im, name):
            self.up.append((name, im.size, im.getpixel((0, 0))))
            raise Stop

    b = bridge.Bridge.__new__(bridge.Bridge)
    b.comfy = Comfy()
    for d in (0.5, 1.0):
        p = workflows.GenParams(prompt="a fox", seed=1)
        req = bridge.Request(mode="txt2img", workflow=str(WF / "moss-image-t2i.json"), params=p, enhance=False, start_denoise=d,
                             native_mp=4.0)
        try:
            b.process_image(req, p, Image.new("RGB", (640, 480), (200, 10, 10)), tag="t")
        except Stop:
            pass
        except Exception as e:         # 1.0: no upload at all, the run goes on to ComfyUI (not here)
            assert d == 1.0, e
    assert len(b.comfy.up) == 1, b.comfy.up
    name, size, px = b.comfy.up[0]
    assert name == "pcc-t-start.png" and size == (640, 480) and px == (200, 10, 10), b.comfy.up

    # a graph without a sampler / decoder: refused, unchanged
    assert not workflows.start_from_image({"1": {"class_type": "SaveImage", "inputs": {}}}, "s.png", 0.5)
    print("ALL OK (image to image: Denoise in Text to image, all models)")


if __name__ == "__main__":
    main()
