# tags: zimage, t2i, models, workflows
"""Z-Image Base as a variant of Z-Image Turbo (user 9.12.: "z-image natürlich als z-image variante, also turbo und nonturbo
müssen funktionieren"; picked in Model Links like the other variants):

- variants: z_image_int8_convrot.safetensors stands in for z_image_turbo_int8_convrot.safetensors, with 30 steps (user's
  choice), CFG 4, res_multistep / simple (ComfyUI's template image_z_image_int8.json); its CFG can be changed and it takes a
  negative prompt; its file name is an alias of the Turbo file (manifest)
- the graph: Turbo keeps its empty negative (ConditioningZeroOut, CFG 1); Base gets a CLIPTextEncode titled pc:negative with
  the typed negative and the same text encoder as the prompt, and the variant's steps and CFG
- the window: the negative field and a free CFG only with Base (gui_sdxl._neg_variant, gui_modes._cfg_fixed)

    python tests/test_zimage_base.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pccomfy import manifest, variants, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402

FAILS: list[str] = []
BASE, TURBO = "z_image_int8_convrot.safetensors", "z_image_turbo_int8_convrot.safetensors"


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def variant_checks():
    v = variants.get(BASE)
    check("Base is a variant of the Turbo file", v is not None and v.base == TURBO and v.label == "Z-Image Base")
    check("its values: 30 steps, CFG 4, res_multistep / simple",
          v.values == {"steps": 30, "cfg": 4.0, "sampler": "res_multistep", "scheduler": "simple"})
    check("CFG free and a negative prompt", v.cfg_free and v.negative and not v.lora_off)
    check("an alias of the Turbo file", BASE in manifest.FILES[TURBO].aliases)
    check("in use when ComfyUI finds the Base file for the Turbo name",
          variants.in_use(workflows.load_template(str(ROOT / "workflows" / "z-image-t2i.json")),
                          lambda n: BASE if n == TURBO else None) is v)


def graph(variant: str, negative: str):
    wf = str(ROOT / "workflows" / "z-image-t2i.json")
    b = Bridge.__new__(Bridge)
    p = workflows.GenParams(prompt="a red fox in snow", negative=negative, seed=3)
    g, _ = b._graph(Request(mode="txt2img", workflow=wf, variant=variant, enhance=False), p, None, None, wf=wf)
    return g


def graph_checks():
    g = graph("", "")
    ks = g[workflows.main_sampler(g)]["inputs"]
    neg = g[str(ks["negative"][0])]
    check("Turbo: empty negative, 8 steps, CFG 1", neg["class_type"] == "ConditioningZeroOut" and ks["steps"] == 8 and ks["cfg"] == 1)

    g = graph(BASE, "blurry, watermark")
    ks = g[workflows.main_sampler(g)]["inputs"]
    neg = g[str(ks["negative"][0])]
    pos = g[str(ks["positive"][0])]
    check("Base: the negative is a text encode with the typed text",
          neg["class_type"] == "CLIPTextEncode" and neg["inputs"]["text"] == "blurry, watermark", neg)
    check("Base: the same text encoder as the prompt", neg["inputs"]["clip"] == pos["inputs"]["clip"])
    check("Base: 30 steps, CFG 4, res_multistep / simple",
          (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"]) == (30, 4.0, "res_multistep", "simple"),
          (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"]))
    check("Base: no ConditioningZeroOut left", not any(isinstance(n, dict) and n.get("class_type") == "ConditioningZeroOut"
                                                       for n in g.values()))

    tpl = workflows.load_template(str(ROOT / "workflows" / "z-image-t2i.json"))
    check("the template itself is not changed", any(n.get("class_type") == "ConditioningZeroOut" for n in tpl.values()
                                                    if isinstance(n, dict)))
    g2 = workflows.load_template(str(ROOT / "workflows" / "sdxl-t2i.json"))
    check("real_negative leaves a graph without an empty negative alone", not workflows.real_negative(g2))


if __name__ == "__main__":
    variant_checks()
    graph_checks()
    print(f"\n{'ALL OK' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)
