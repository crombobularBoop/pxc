# tags: t2i, ming, workflows
"""The GPU probe of Layout to Image with Ming Image 0.2 Design (LB4, tests/live_layout_ming_probe.py) builds the right
graphs without ComfyUI: variant 0 the typed control prompt, A and B KJNodes' MingImagePromptBuilderKJ straight into the
text encoder (our scene as background layer 0, B with lighting and style), the box shares turned into Ming's
"cx, cy, w, h" from the centre, the aspect ratio and the pretty JSON as the builder writes them, and the copied builder
schema passes the object_info check. No network."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_layout_ming_probe as p     # noqa: E402

fails = []


def ok(cond, msg):
    if not cond:
        fails.append(msg)


# coordinates: top-left shares -> centre and size, three decimals, clipped to the canvas
ok(p.coords({"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}) == "cx: 0.500, cy: 0.500, w: 1.000, h: 1.000", "whole canvas")
ok(p.coords({"x": 0.6, "y": 0.22, "w": 0.2, "h": 0.44}) == "cx: 0.700, cy: 0.440, w: 0.200, h: 0.440", "lighthouse")
ok(p.coords({"x": 0.8, "y": -0.1, "w": 0.4, "h": 0.3}) == "cx: 0.900, cy: 0.100, w: 0.200, h: 0.200", "clipped")
ok(p.coords({"x": 0.0, "y": 0.0, "w": 0.0005, "h": 0.0015}) == "cx: 0.000, cy: 0.001, w: 0.001, h: 0.002",
   f"half up {p.coords({'x': 0.0, 'y': 0.0, 'w': 0.0005, 'h': 0.0015})}")

# aspect ratio 'auto': snapped to common ratios, else the fraction; every layout about 1 MP in steps of 16
ok(p.aspect(1360, 768) == "16:9" and p.aspect(1024, 1024) == "1:1" and p.aspect(832, 1248) == "2:3", "aspect")
ok(p.aspect(1000, 700) == "10:7" and p.aspect(1009, 1000) == "1:1", "aspect fraction and snap")
for key, (size, scene, light, style, boxes) in p.LAYOUTS.items():
    ok(all(s % 16 == 0 for s in size) and 0.95e6 <= size[0] * size[1] <= 1.1e6, f"{key} size {size} about 1 MP")
    ok(light in scene and style.split(",")[0].lower() in scene.lower(), f"{key}: lighting and style come from the prompt")
ok(any('"' in b["desc"] for b in p.LAYOUTS["product"][4]) and not any('"' in b["desc"] for b in p.LAYOUTS["objects"][4]),
   "objects without text, product with one text box")
ok(sum('"' in b["desc"] for b in p.LAYOUTS["poster"][4]) == 2, "poster with title and subtitle")

# the caption: canvas_settings, then layers back to front, the scene as background layer 0
for key, (size, scene, light, style, boxes) in p.LAYOUTS.items():
    for v in p.BOX_VARIANTS:
        c = p.caption(key, v)
        ok(list(c) == ["canvas_settings", "layers"] and list(c["canvas_settings"]) ==
           ["aspect_ratio", "ambient_lighting", "image_style"], f"{key} {v} keys")
        cs = c["canvas_settings"]
        ok((cs["ambient_lighting"], cs["image_style"]) == ((light, style) if v == "B" else ("", "")), f"{key} {v} canvas")
        L = c["layers"]
        ok(len(L) == len(boxes) + 1 and L[0]["description"] == scene
           and L[0]["coordinates"] == "cx: 0.500, cy: 0.500, w: 1.000, h: 1.000", f"{key} {v} background layer")
        ok(all(list(x) == ["description", "coordinates", "hierarchy_and_relation", "color_specs"] for x in L),
           f"{key} {v} layer keys")
        ok(all(h == h.upper() and h.startswith("#") for x in L for h in x["color_specs"]), f"{key} {v} hex colours")
        text = p.builder_prompt(key, v)
        ok(json.loads(text) == c and '\n  "canvas_settings": {' in text, f"{key} {v} pretty JSON")
        ok('"color_specs": ["#' in text or '"color_specs": []' in text, f"{key} {v} colour lists on one line")
lb = p.caption("poster", "A")["layers"][2]
ok(lb["coordinates"] == "cx: 0.700, cy: 0.440, w: 0.200, h: 0.440" and lb["color_specs"] == ["#FFFFFF", "#C8102E"],
   f"poster lighthouse layer {lb}")

# the graphs
for key, (size, scene, light, style, boxes) in p.LAYOUTS.items():
    for v in p.VARIANTS:
        g = p.build_graph(key, v, 5678)
        bad = [(nid, k) for nid, n in g.items() for k, x in n["inputs"].items()
               if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and x[0] not in g]
        ok(not bad, f"{key} {v}: broken links {bad}")
        ok(g[p.LATENT]["inputs"]["width"] == size[0] and g[p.LATENT]["inputs"]["height"] == size[1]
           and g[p.SHIFT]["inputs"]["width"] == size[0] and g[p.SHIFT]["inputs"]["height"] == size[1], f"{key} {v} size")
        ok(g[p.NOISE]["inputs"]["noise_seed"] == 5678, f"{key} {v} seed")
        enc = g[p.ENC]["inputs"]["text"]
        if v == "0":
            ok(enc == p.control_prompt(key) and enc.startswith(scene) and all(b["desc"][1:] in enc for b in boxes),
               f"{key} 0 text")
            ok(p.BUILDER not in g, f"{key} 0 has no builder")
            continue
        ok(enc == [p.BUILDER, 0] and g[p.FINAL]["inputs"]["source"] == [p.BUILDER, 0], f"{key} {v} encoder from builder")
        b = g[p.BUILDER]["inputs"]
        ok(b["width"] == size[0] and b["height"] == size[1] and b["aspect_ratio"] == "auto"
           and b["output_format"] == "pretty", f"{key} {v} builder inputs")
        ok(json.loads(b["elements_data"]) == p.layers(key), f"{key} {v} elements_data")
        ok((b["ambient_lighting"], b["image_style"]) == ((light, style) if v == "B" else ("", "")), f"{key} {v} B fields")

ok(len(p.jobs()) == 18 and [j[2] for j in p.jobs()] == ["0"] * 6 + ["A"] * 6 + ["B"] * 6, "18 pictures, 0 then A then B")
try:
    p.build_graph("poster", "C", 1)
    fails.append("unknown variant must fail")
except ValueError:
    pass

# the copied builder schema plus a minimal stand-in for the rest passes the shared object_info check
info = dict(p.MING_SCHEMA)
info["CLIPTextEncode"] = {"input": {"required": {"text": ["STRING", {}], "clip": ["CLIP", {}]}}, "output": ["CONDITIONING"]}
info["CLIPLoader"] = {"input": {"required": {}}, "output": ["CLIP"]}
info["PreviewAny"] = {"input": {"required": {"source": ["*", {}]}}, "output": []}
g = p.build_graph("product", "B", 1)
part = {nid: g[nid] for nid in (p.BUILDER, p.ENC, p.FINAL, "2")}
part["2"] = {"class_type": "CLIPLoader", "inputs": {}}
ok(p.f3.check_graph(part, info) == [], f"schema check: {p.f3.check_graph(part, info)}")
part[p.BUILDER] = json.loads(json.dumps(part[p.BUILDER]))
part[p.BUILDER]["inputs"]["prompt"] = "x"
ok(any("unknown input prompt" in m for m in p.f3.check_graph(part, info)), "schema check finds a wrong input")

if fails:
    print("FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("test_layout_ming_probe: all checks passed")
