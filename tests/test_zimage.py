# tags: zimage, t2i, prompt, models
"""Z-Image Turbo, Text to image (ZI2, user 3.12.; docs/plan/z-image.md).

- the graph follows ComfyUI's template as probed on PC B (ZI1): UNETLoader, ModelSamplingAuraFlow shift 3, KSampler 8 steps
  CFG 1 res_multistep simple, CLIPLoader lumina2, ConditioningZeroOut as the negative, EmptySD3LatentImage, VAE ae; core
  nodes only
- the files: DiT int8 ConvRot, text encoder qwen_3_4b fp8_mixed (user 3.12.: "fp8"), the Flux 1 VAE ae; size and SHA-256 as
  Hugging Face lists them (Comfy-Org/Z-Image-Turbo)
- the prompt writer (user 3.12.: "promptschreiber aktivierbar"): TextGenerate on the model's own encoder file, the system
  prompt of Flux 3 Text to image; it can be ticked and starts off; off, the typed text goes straight into CLIPTextEncode
- the model: behind Ming in both lists, Text to image only, start 1024², the canvas size up to 4 MP at the start (9.12.), image to image through
  the Denoise of Text to image, CFG field grey (user 3.12.: "grau")
- the window: CFG grey at 1 and not sent, the Enhance row shown and off; another model's CFG field is free again

    python tests/test_zimage.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import bridge, imaging, manifest, models, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
import test_reference_mode as T  # noqa: E402

T2I = ROOT / "workflows" / "z-image-t2i.json"
FILES = {"z_image_turbo_int8_convrot.safetensors": ("unet", 6201001296, "be517ebd47c912a5626a588e1aeea43e6be4a43c0cdcd2b48a2a780d9f358635"),
         "qwen_3_4b_fp8_mixed.safetensors": ("clip", 5631994051, "72450b19758172c5a7273cf7de729d1c17e7f434a104a00167624cba94f68f15"),
         "ae.safetensors": ("vae", 335304388, "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38")}
CORE = {"UNETLoader", "ModelSamplingAuraFlow", "CLIPLoader", "CLIPTextEncode", "ConditioningZeroOut", "EmptySD3LatentImage",
        "KSampler", "VAELoader", "VAEDecode", "PreviewImage", "PrimitiveStringMultiline", "TextGenerate", "PreviewAny"}
TEXT = "a hand-painted sign that reads \"OPEN\""


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def by_class(g, cls):
    found = [n for n in g.values() if n["class_type"] == cls]
    assert len(found) == 1, (cls, len(found))
    return found[0]["inputs"]


def run(**kw):
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    kw.setdefault("enhance", False)
    req = Request(mode="txt2img", workflow=str(T2I), preset="X", run_no=1, layer_mask="none", native=True, native_mp=2.0, **kw)
    req.params = workflows.GenParams(prompt=TEXT, seed=5)
    res = b.run(req)
    return b.comfy.graphs, res


def check_graph():
    g = workflows.load_template(T2I)
    assert links_ok(g) and not bridge.mask_is_used(g) and {n["class_type"] for n in g.values()} == CORE, g.keys()
    assert by_class(g, "UNETLoader")["unet_name"] == "z_image_turbo_int8_convrot.safetensors"
    clip = by_class(g, "CLIPLoader")
    assert (clip["clip_name"], clip["type"]) == ("qwen_3_4b_fp8_mixed.safetensors", "lumina2"), clip
    assert by_class(g, "VAELoader")["vae_name"] == "ae.safetensors"
    assert by_class(g, "ModelSamplingAuraFlow")["shift"] == 3
    ks = by_class(g, "KSampler")
    assert (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"], ks["denoise"]) == (8, 1, "res_multistep", "simple", 1), ks
    assert workflows.sampler_values(g) == {"steps": 8, "cfg": 1, "denoise": 1, "sampler": "res_multistep", "scheduler": "simple"}
    assert g[ks["negative"][0]]["class_type"] == "ConditioningZeroOut", "no negative prompt (CFG 1)"
    assert workflows.cfg_fixed(g), "the CFG field is grey (user 3.12.)"
    others = {w for m in models.MODELS for w in m.workflows()} - {T2I.name}
    fixed = {w for w in others if workflows.cfg_fixed(workflows.load_template(ROOT / "workflows" / w))}
    assert fixed == {"ideogram46-t2i.json", "ideogram46-edit.json", "ideogram46-layout.json"}, fixed   # and Ideogram 4.6 (9.12.), on its guider
    assert workflows.size_multiple(g) == 16
    lat = by_class(g, "EmptySD3LatentImage")
    assert (lat["width"], lat["height"]) == (1024, 1024), "start 1024² (user 3.12.)"

    # the writer: its own encoder (the same CLIPLoader), the general system prompt of Flux 3 Text to image, sampling on;
    # ZI2b (user 4.12. "machen wir A"): the medium sentence is Z-Image's own (no medium -> a photograph, only English words)
    (wid,) = workflows.prompt_writers(g)
    gen = g[wid]
    assert gen["class_type"] == "TextGenerate" and gen["inputs"]["clip"] == by_class(g, "CLIPTextEncode")["clip"]
    assert gen["_meta"]["pc_llm_name"] == "Qwen 3 4B" and workflows.writer_samples(g)
    flux3 = workflows.load_template(ROOT / "workflows" / "flux3-klein-t2i.json")
    old_medium = 'Start with the medium and the subject ("A photograph of ...", "An illustration of ...").'
    mine = g[gen["inputs"]["system_prompt"][0]]["inputs"]["value"]
    assert old_medium in flux3["171"]["inputs"]["value"] and old_medium not in mine
    assert 'the picture is a photograph: begin with "A photograph of ..."' in mine and "Write only English words" in mine
    head, tail = flux3["171"]["inputs"]["value"].split(old_medium)
    assert mine.startswith(head) and mine.endswith(tail)       # everything else as in Flux 3
    assert by_class(g, "CLIPTextEncode")["text"] == [wid, 0] and by_class(g, "PreviewAny")["source"] == [wid, 0]
    off = workflows.bypass_prompt_writer(g, TEXT)
    assert by_class(off, "CLIPTextEncode")["text"] == TEXT and not workflows.prompt_writers(off) and links_ok(off)
    assert not any(n["class_type"] in ("TextGenerate", "PreviewAny") for n in off.values())     # the system prompt text stays, unused
    assert by_class(off, "CLIPLoader")["clip_name"] == "qwen_3_4b_fp8_mixed.safetensors", "the encoder stays"


def check_files():
    for name, (kind, size, sha) in FILES.items():
        f = manifest.FILES[name]
        assert (f.kind, f.size, f.sha256) == (kind, size, sha) and "Apache-2.0" in f.note, f
        assert f.url == ("https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/main/split_files/"
                         f"{manifest.KINDS[kind][2]}/{name}"), f.url
    assert manifest.tab_required("zimage") == tuple(FILES) and not manifest.TABS["zimage"].optional
    assert not manifest.TABS["zimage"].modes, "the writer needs no file of its own"
    assert "qwen_3_4b.safetensors" not in manifest.FILES, "only the fp8 encoder (user 3.12.), no second file"


def check_model():
    m = models.BY_KEY["zimage"]
    assert m.label == "Z-Image" and m.chip_word == "Turbo" and models.SHORT["zimage"] == "Z-Image" and m.requires == tuple(FILES)
    assert list(m.modes) == ["txt2img"] and m.max_refs == 0 and m.preview == "latent2rgb"
    assert models.PICK_ORDER.index(m) == models.PICK_ORDER.index(models.SDXL) - 1, "last before Your models (user 8.12.)"
    assert models.ALL_MODELS.index(m) == models.ALL_MODELS.index(models.MING) + 1
    t = m.modes["txt2img"]
    assert t.workflow == T2I.name and t.prompt_tip == models.T2I_TIP and not t.writer_always
    assert (t.settings["native_mp"], t.settings["base_res"], t.settings["enhance"]) == (4.0, 1024, False), t.settings
    assert models.model_for_workflow(T2I.name) is m


def check_runs():
    # writer off: the canvas' shape at most 2 MP, the typed text in CLIPTextEncode, no writer in the graph
    big = imaging.canvas_size(4000, 3000, 2.0, multiple=16)
    assert big[0] * big[1] <= 2.0e6 * 1.05 and abs(big[0] / big[1] - 4 / 3) < 0.05, big
    graphs, res = run()
    g = graphs[-1]
    want = imaging.canvas_size(T.W, T.H, 2.0, multiple=16)
    lat = by_class(g, "EmptySD3LatentImage")
    assert (lat["width"], lat["height"]) == want and by_class(g, "CLIPTextEncode")["text"] == TEXT, (lat, want)
    assert not workflows.prompt_writers(g) and by_class(g, "KSampler")["seed"] == 5 and by_class(g, "KSampler")["cfg"] == 1
    assert res["layers"], res

    # writer on: the typed text is the writer's request, its result goes into CLIPTextEncode
    graphs, _ = run(enhance=True)
    full = [x for x in graphs if any(n["class_type"] == "TextGenerate" for n in x.values())]
    assert full, [sorted(n["class_type"] for n in x.values()) for x in graphs]
    gen = next(n for n in full[0].values() if n["class_type"] == "TextGenerate")
    assert gen["inputs"]["prompt"] == TEXT and gen["inputs"]["clip"] == by_class(full[0], "CLIPTextEncode")["clip"], gen

    # image to image: the Denoise of Text to image starts the KSampler from the canvas, encoded with the ae VAE
    graphs, _ = run(start_denoise=0.6)
    g = graphs[-1]
    ks = by_class(g, "KSamplerAdvanced")      # G32: from a start step (0.9 was a full run at 8 steps)
    enc = g[ks["latent_image"][0]]
    assert (ks["steps"], ks["start_at_step"]) == (13, 5) and enc["class_type"] == "VAEEncode" and g[enc["inputs"]["vae"][0]]["class_type"] == "VAELoader"

    # a CFG typed over the workflow's would be sent by other models; Z-Image's sampler keeps 1
    assert by_class(g, "KSamplerAdvanced")["cfg"] == 1


def check_window():
    import test_gui_presets as t     # installs the Tk stub and a temporary PCCOMFY_HOME
    gui, cfgmod = t.gui, t.cfgmod
    app = gui.App(cfgmod.load())
    wfdir = Path(app.workflows_dir)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        shutil.copy(ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names

    def pick(model):
        app.v_model.set(model)
        app.v_mode.set("txt2img")
        app._on_model()
        app._on_workflow()

    pick("zimage")
    assert app.v_workflow.get() == T2I.name, app.v_workflow.get()
    assert (app.v_steps.get(), float(app.v_cfg.get()), app.v_sampler.get(), app.v_scheduler.get()) == (8, 1.0, "res_multistep", "simple")
    assert str(app.w_cfg["state"]) == "disabled" and str(app.w_steps["state"]) == "normal", "CFG grey, Steps free (user 3.12.)"
    assert app.v_enhance.get() is False and app._llm_row_wanted(), "the Enhance row is there and starts off"
    assert "Qwen 3 4B" in app.tt_enhance.text, app.tt_enhance.text
    app.v_cfg.set(4.0)          # a stale value (a saved page, a preset) is not sent
    assert "cfg" not in app._request().sampler_override
    pick("krea2")
    assert str(app.w_cfg["state"]) == "normal", "another model's CFG field is free again"
    app.v_cfg.set(2.0)
    assert app._request().sampler_override.get("cfg") == 2.0


def main():
    check_graph()
    check_files()
    check_model()
    check_runs()
    check_window()
    print("ALL OK (Z-Image Turbo)")


if __name__ == "__main__":
    main()
