# tags: anima, t2i, prompt, models, custom
"""Anima, Text to image: since CM5 (user 4.12.) a family of Custom model (docs/plan/custom-model.md), no model of its own.

- the graph (workflows/anima-t2i.json, custom_model.WORKFLOWS) follows ComfyUI's Anima template: UNETLoader, CLIPLoader
  stable_diffusion (Qwen 3 0.6B base), CLIPTextEncode pc:prompt / pc:negative, EmptyLatentImage, KSampler, the Qwen Image
  VAE; shift 3 is built into ComfyUI's Anima model; Turbo values of the model card: CFG 1, 10 steps, euler simple; core nodes
- a run: prompt and negative land in their nodes; custom LoRAs go in front of the KSampler as LoraLoaderModelOnly
- gone (CM5): no model "anima", no tab in the manifest, no download of its DiT or text encoder (the user brings them)
- the move (sdxl.old_anima_state, sdxl.take_over_anima): the window on Anima opens on Custom model; the negative and the
  saved settings of the old model go to the Anima file once ComfyUI lists it (v1.2b first, a sub-folder counts), never over
  what the file has; the pick follows; nothing moves without the file

    python tests/test_anima.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PCCOMFY_HOME", tempfile.mkdtemp())
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import bridge, config as cfgmod, custom_model, imaging, manifest, models, sdxl, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

T2I = ROOT / "workflows" / "anima-t2i.json"
V12B, V12 = "anima-turbo-v1.2b.safetensors", "anima-turbo-v1.2.safetensors"
CORE = {"UNETLoader", "CLIPLoader", "CLIPTextEncode", "EmptyLatentImage", "KSampler", "VAELoader", "VAEDecode", "PreviewImage"}
TEXT = "1girl, silver hair, reading a book in a library, soft light"
NEG = "worst quality, low quality, blurry"


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def encoders(g):
    return {n["_meta"]["title"].split()[0]: n["inputs"]["text"] for n in g.values() if n["class_type"] == "CLIPTextEncode"}


def check_graph():
    assert custom_model.WORKFLOWS[custom_model.ANIMA] == T2I.name
    g = workflows.load_template(T2I)
    assert links_ok(g) and not bridge.mask_is_used(g) and {n["class_type"] for n in g.values()} == CORE, g.keys()
    assert by_class(g, "UNETLoader")["unet_name"] == V12B
    clip = by_class(g, "CLIPLoader")
    assert (clip["clip_name"], clip["type"]) == ("qwen_3_06b_base.safetensors", "stable_diffusion"), clip
    assert by_class(g, "VAELoader")["vae_name"] == "qwen_image_vae.safetensors"
    ks = by_class(g, "KSampler")
    assert (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"], ks["denoise"]) == (10, 1, "euler", "simple", 1), ks
    assert not workflows.cfg_fixed(g), "the CFG field stays free: the negative works only above CFG 1"
    assert not workflows.prompt_writers(g), "no prompt writer (user 3.12.)"
    assert encoders(g) == {"pc:prompt": "", "pc:negative": ""}
    assert workflows.size_multiple(g) == 16


def check_gone():
    assert "anima" not in models.BY_KEY and "anima" not in models.SHORT and "anima" not in manifest.TABS
    assert models.model_for_workflow(T2I.name) is None, "the graph belongs to Custom model, not to a tab"
    assert [m.key for m in models.MODELS if m.negative] == ["sdxl"], "the negative field: Custom model only"
    for name in (V12B, "qwen_3_06b_base.safetensors"):
        assert name not in manifest.FILES, f"{name}: no download any more (user 4.12.)"
    data = json.loads((ROOT / "pccomfy" / "models.json").read_text(encoding="utf-8"))
    assert "circlestone" not in json.dumps(data).lower()
    assert "qwen_image_vae.safetensors" in manifest.FILES, "Qwen Image and Krea 2 keep their VAE"


def run(**kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    kw.setdefault("enhance", False)
    negative = kw.pop("negative", "")
    req = Request(mode="txt2img", workflow=str(T2I), preset="X", run_no=1, layer_mask="none", native=True, native_mp=1.0, **kw)
    req.params = workflows.GenParams(prompt=TEXT, negative=negative, seed=5)
    res = b.run(req)
    return b.comfy.graphs, res


def check_runs():
    graphs, res = run(negative=NEG)
    g = graphs[-1]
    want = imaging.canvas_size(T.W, T.H, 1.0, multiple=16)
    lat = by_class(g, "EmptyLatentImage")
    assert (lat["width"], lat["height"]) == want, (lat, want)
    assert encoders(g) == {"pc:prompt": TEXT, "pc:negative": NEG}, encoders(g)
    assert by_class(g, "KSampler")["seed"] == 5 and res["layers"], res
    graphs, _ = run()
    assert encoders(graphs[-1])["pc:negative"] == ""
    g = workflows.add_loras(workflows.load_template(T2I), [("anima\\style.safetensors", 0.8)])
    lora = g[by_class(g, "KSampler")["model"][0]]
    assert lora["class_type"] == "LoraLoaderModelOnly" and lora["inputs"]["strength_model"] == 0.8 and links_ok(g)


def _clear():
    for k in (sdxl.MODEL_NEGATIVE_KEY, sdxl.NEGATIVE_KEY, sdxl.SETTINGS_KEY, sdxl.CHOSEN_KEY, sdxl.ANIMA_PICK_KEY, "saved_pages"):
        cfgmod.set_setting(k, None)


def check_move():
    # the file: v1.2b first, the older v1.2 too, a sub-folder counts, the case of the name does not matter
    assert sdxl.anima_file(["a.safetensors", V12, "x\\" + V12B]) == "x\\" + V12B
    assert sdxl.anima_file(["Anime\\ANIMA-turbo-v1.2.safetensors"]) == "Anime\\ANIMA-turbo-v1.2.safetensors"
    assert sdxl.anima_file(["anima-turbo-v1.1.safetensors"]) == ""

    # the window state: on Anima -> Custom model with the Custom graph, the pick waits for the file
    _clear()
    st = sdxl.old_anima_state({"model": "anima", "workflow": "anima-t2i.json", "mode": "txt2img"})
    assert (st["model"], st["workflow"]) == ("sdxl", "sdxl-t2i.json") and cfgmod.get_setting(sdxl.ANIMA_PICK_KEY) is True
    assert sdxl.old_anima_state({"model": "flux3"}) == {"model": "flux3"}

    # what was kept: negative and Save settings of the old page move once the file is listed
    cfgmod.set_setting(sdxl.MODEL_NEGATIVE_KEY, {"anima": NEG})
    cfgmod.set_setting("saved_pages", {"anima|txt2img": {"steps": 12}, "flux3|txt2img": {"steps": 4}})
    assert sdxl.take_over_anima(["juggernaut.safetensors"]) == "", "without the file everything waits"
    assert cfgmod.get_setting(sdxl.MODEL_NEGATIVE_KEY) == {"anima": NEG}
    found = ["juggernaut.safetensors", V12B]
    assert sdxl.take_over_anima(found) == V12B
    assert sdxl.negative(V12B) == NEG and sdxl.saved_settings(V12B) == {"steps": 12}
    assert sdxl.chosen(found) == V12B, "the window was on Anima: its file is picked"
    assert cfgmod.get_setting(sdxl.MODEL_NEGATIVE_KEY) is None and cfgmod.get_setting(sdxl.ANIMA_PICK_KEY) is None
    assert cfgmod.get_setting("saved_pages") == {"flux3|txt2img": {"steps": 4}}, "the other pages stay"
    assert sdxl.take_over_anima(found) == "", "once only"

    # what the file already has stays
    _clear()
    sdxl.set_negative(V12B, "mine")
    sdxl.set_saved_settings(V12B, {"cfg": 3.0})
    cfgmod.set_setting(sdxl.MODEL_NEGATIVE_KEY, {"anima": NEG})
    cfgmod.set_setting("saved_pages", {"anima|txt2img": {"steps": 12}})
    assert sdxl.take_over_anima([V12B]) == V12B
    assert sdxl.negative(V12B) == "mine" and sdxl.saved_settings(V12B) == {"cfg": 3.0}
    assert cfgmod.get_setting("saved_pages") is None and cfgmod.get_setting(sdxl.MODEL_NEGATIVE_KEY) is None
    _clear()


def check_loras():
    # the LoRA list of the old model goes to the file's list (gui_sdxl._anima_loras_to), not over one the file has
    from pccomfy import gui_sdxl

    class W(gui_sdxl.SdxlMixin):
        def __init__(self, by):
            self._lora_by_model, self._lora_model, self.shown = by, None, None

        def _set_loras(self, rows):
            self.shown = rows

    rows = [{"name": "a.safetensors", "strength": 0.7}]
    w = W({"anima": rows, "flux3": [1]})
    w._anima_loras_to("")
    assert "anima" in w._lora_by_model, "no file: the list waits"
    w._lora_model = "sdxl|" + V12B
    w._anima_loras_to(V12B)
    assert w._lora_by_model == {"flux3": [1], "sdxl|" + V12B: rows} and w.shown == rows
    w = W({"anima": rows, "sdxl|" + V12B: [{"name": "b"}]})
    w._anima_loras_to(V12B)
    assert w._lora_by_model == {"sdxl|" + V12B: [{"name": "b"}]}


def main():
    check_graph()
    check_gone()
    check_runs()
    check_move()
    check_loras()
    print("ALL OK (Anima in Custom model)")


if __name__ == "__main__":
    main()
