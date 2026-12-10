# tags: sdxl, t2i, workflows
"""Hires fix for SD 1.5 / SDXL Text to image (user 9.12.; docs/plan/entscheidungen.md):

- workflows.add_hires puts a second KSampler behind the main one, on its result made 1.5 or 2 times larger, at a low denoise
  (start 0.4), with the same seed, steps, CFG, sampler and scheduler; the decoder reads the second result. Two ways:
  "pixel" (VAEDecode -> ImageScaleBy lanczos -> VAEEncode) and "latent" (LatentUpscaleBy); core nodes only
- a run through Bridge._graph adds it only for Text to image with the tick (not for image to image, not for other graphs)
- the result opens as a new document (bridge.opens_new_document), like Upscale and MiniMax at full size
- the window's labels, factors and ways (gui_sdxl.hires_label / hires_factor / hires_method), start values off / 1.5× /
  4x-UltraSharp / 0.5 (user 9.12.)

    python tests/test_hires_fix.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pccomfy import sdxl, workflows  # noqa: E402
from pccomfy import manifest  # noqa: E402
from pccomfy.bridge import Bridge, Request, hires_on, opens_new_document  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def filled(wf="sdxl-t2i.json"):
    tpl = workflows.fill_sdxl(workflows.load_template(str(ROOT / "workflows" / wf)))
    p = workflows.GenParams(prompt="a cat", seed=77, checkpoint="x.safetensors", steps=25, cfg=6.0)
    return workflows.apply_template(tpl, p, None, None)


def by_class(g, cls):
    return [nid for nid, n in g.items() if isinstance(n, dict) and n.get("class_type") == cls]


def graph_checks():
    for wf in ("sdxl-t2i.json", "custom-sd15-t2i.json"):
        g, out = filled(wf)
        ks = workflows.main_sampler(g)
        check(f"{wf} pixel: added", workflows.add_hires(g, 2.0, 0.4, "pixel"))
        two = by_class(g, "KSampler")
        check(f"{wf} pixel: two samplers", len(two) == 2, two)
        second = next(n for n in two if n != ks)
        s1, s2 = g[ks]["inputs"], g[second]["inputs"]
        check(f"{wf} pixel: same seed, steps, cfg, sampler, model",
              all(s1[k] == s2[k] for k in ("seed", "steps", "cfg", "sampler_name", "scheduler", "model", "positive", "negative")))
        check(f"{wf} pixel: denoise 0.4 on the second, 1.0 on the first", s2["denoise"] == 0.4 and s1["denoise"] == 1.0)
        enc = g[s2["latent_image"][0]]
        check(f"{wf} pixel: VAEEncode of a lanczos ×2", enc["class_type"] == "VAEEncode"
              and g[enc["inputs"]["pixels"][0]]["inputs"]["scale_by"] == 2.0
              and g[enc["inputs"]["pixels"][0]]["inputs"]["upscale_method"] == "lanczos")
        decs = [n for n in by_class(g, "VAEDecode") if g[n]["inputs"]["samples"] == [second, 0]]
        check(f"{wf} pixel: the output's decoder reads the second pass", len(decs) == 1
              and g[out]["inputs"]["images"] == [decs[0], 0], decs)
        check(f"{wf} pixel: the same VAE everywhere", len({str(g[n]["inputs"]["vae"]) for n in by_class(g, "VAEDecode")
                                                          + by_class(g, "VAEEncode")}) == 1)

        g, out = filled(wf)
        ks = workflows.main_sampler(g)
        check(f"{wf} latent: added", workflows.add_hires(g, 1.5, 0.55, "latent"))
        second = next(n for n in by_class(g, "KSampler") if n != ks)
        up = g[g[second]["inputs"]["latent_image"][0]]
        check(f"{wf} latent: LatentUpscaleBy 1.5 of the first", up["class_type"] == "LatentUpscaleBy"
              and up["inputs"]["scale_by"] == 1.5 and up["inputs"]["samples"] == [ks, 0])
        check(f"{wf} latent: denoise 0.55, no VAEEncode", g[second]["inputs"]["denoise"] == 0.55 and not by_class(g, "VAEEncode"))

    g, out = filled()
    ks = workflows.main_sampler(g)
    check("model: added", workflows.add_hires(g, 2.0, 0.4, "model"))
    second = next(n for n in by_class(g, "KSampler") if n != ks)
    enc = g[g[second]["inputs"]["latent_image"][0]]
    down = g[enc["inputs"]["pixels"][0]]
    big = g[down["inputs"]["image"][0]]
    check("model: UltraSharp 4x, then Lanczos 0.5 to 2x", big["class_type"] == "ImageUpscaleWithModel" and down["inputs"]["scale_by"] == 0.5
          and g[big["inputs"]["upscale_model"][0]]["inputs"]["model_name"] == "4x-UltraSharpV2.safetensors")

    g, _ = filled()
    check("factor 1 changes nothing", not workflows.add_hires(g, 1.0) and len(by_class(g, "KSampler")) == 1)


def run_checks():
    wf = str(ROOT / "workflows" / "sdxl-t2i.json")
    b = Bridge.__new__(Bridge)
    p = workflows.GenParams(prompt="a cat", seed=1, checkpoint="x.safetensors")
    g, _ = b._graph(Request(mode="txt2img", workflow=wf, hires=2.0, hires_denoise=0.45), p, None, None, wf=wf)
    ks = by_class(g, "KSampler")
    check("run: the tick adds the second pass", len(ks) == 2 and sorted(g[k]["inputs"]["denoise"] for k in ks) == [0.45, 1.0])
    g, _ = b._graph(Request(mode="txt2img", workflow=wf), p, None, None, wf=wf)
    check("run: without the tick one sampler", len(by_class(g, "KSampler")) == 1)

    check("hires_on: Text to image with a factor", hires_on(Request(mode="txt2img", hires=1.5)))
    check("hires_on: not off, not image to image, not Edit",
          not hires_on(Request(mode="txt2img")) and not hires_on(Request(mode="txt2img", hires=2.0, start_denoise=0.6))
          and not hires_on(Request(mode="edit", hires=2.0)))
    check("hires_on: never for an SD 1.5 file (user 9.12.), still for SDXL",
          not hires_on(Request(mode="txt2img", hires=1.5, custom={"family": "sd15"}))
          and not opens_new_document(Request(mode="txt2img", hires=2.0, custom={"family": "sd15"}))
          and hires_on(Request(mode="txt2img", hires=1.5, custom={"family": "sdxl"})))
    check("new document: Hires fix, Upscale, MiniMax full size",
          opens_new_document(Request(mode="txt2img", hires=2.0)) and opens_new_document(Request(mode="upscale"))
          and opens_new_document(Request(mode="txt2img", gen_mp=4.0, new_document=True)))
    check("new document: not a plain Text to image or MiniMax downsized",
          not opens_new_document(Request(mode="txt2img")) and not opens_new_document(Request(mode="txt2img", gen_mp=4.0)))


def window_checks():
    from pccomfy import gui_sdxl as gs
    check("start values: off, 1.5×, 4x-UltraSharp, 0.5 (user 9.12.)",
          sdxl.HIRES_START == {"hires": False, "hires_factor": 1.5, "hires_method": "model", "hires_denoise": 0.5}
          and workflows.HIRES_DENOISE == 0.5)
    check("ways: 4x-UltraSharp and Lanczos, from key or label",
          list(gs.HIRES_METHOD_LABELS.values()) == ["4x-UltraSharp", "Lanczos"] and gs.hires_method("Lanczos") == "pixel"
          and gs.hires_method("model") == "model" and gs.hires_method("latent") == "model")
    check("the UltraSharp file is a known file (inventory.has can check it)", workflows.HIRES_MODEL in manifest.FILES)
    fams = {"a15.safetensors": "sd15", "bxl.safetensors": "sdxl"}
    real_family = sdxl.family
    sdxl.family = lambda name, _md=None: fams.get(name, "")
    try:
        class Fake:
            _sdxl_models_dir_known = staticmethod(lambda: None)
        allowed = {}
        for name in (*fams, ""):
            Fake._sdxl_chosen = staticmethod(lambda n=name: n)
            allowed[name] = gs.SdxlMixin._hires_allowed(Fake())
    finally:
        sdxl.family = real_family
    check("the Hires row: SDXL files only, not SD 1.5 (user 9.12.)",
          allowed == {"a15.safetensors": False, "bxl.safetensors": True, "": False}, str(allowed))
    check("labels", [gs.hires_label(x) for x in workflows.HIRES_FACTORS] == ["1.5×", "2×"])
    check("factor from label or number", gs.hires_factor("2×") == 2.0 and gs.hires_factor(1.5) == 1.5 and gs.hires_factor("3×") == 1.5)
    check("tooltip as agreed (user 9.12.): where the picture starts, new document",
          gs.HIRES_TIP.startswith("Draws small first, then again larger with more detail. Slower. Starts at the model's own size")
          and "not the canvas size" in gs.HIRES_TIP and gs.HIRES_TIP.endswith("The result opens as a new document."))


if __name__ == "__main__":
    graph_checks()
    run_checks()
    window_checks()
    print(f"\n{'ALL OK' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)
