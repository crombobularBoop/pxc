# tags: t2i, flux3, workflows
"""The GPU probe of Layout to Image with Flux 3 Klein (LB2a, tests/live_layout_flux3_probe.py) builds the right graphs
without ComfyUI: variant 0 the typed control prompt, A the KJNodes FLUX.3 builder straight into the text encoder, B the
builder's upsampler_input into the writer with BFL's t2i_bbox and Box Reconcile into the encoder, B-Karte B with the
model card's writer settings; the box table in BFL's format; B skipped without system_prompts.json; the object_info check
finds what is wrong. No network."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_layout_flux3_probe as p     # noqa: E402

SP = "SYSTEM t2i_bbox"
fails = []


def ok(cond, msg):
    if not cond:
        fails.append(msg)


def links(g):
    return [(nid, k, v) for nid, n in g.items() for k, v in n["inputs"].items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)]


# the box table: [y_min, x_min, y_max, x_max] on 0-1000 from the top left, ids and descs kept, text in quotes
r = p.rows(p.LAYOUTS["poster"][2])
ok(r[1] == {"id": "lighthouse_1", "bbox": [220, 600, 660, 800], "desc": p.LAYOUTS["poster"][2][1]["desc"]}, f"rows {r[1]}")
ok(all('"' in b["desc"] for b in p.LAYOUTS["poster"][2] if b["id"].startswith("En_Text")), "text boxes quote their words")
ok(p.builder_prompt("Scene.", p.LAYOUTS["product"][2]).startswith("Scene. [{\"id\": \"table_1\""), "builder prompt")
ui = p.upsampler_input("Scene.", p.LAYOUTS["product"][2])
ok(ui.startswith("ORIGINAL PROMPT:\nScene.\n\nLOCKED BOUNDING-BOX ANNOTATIONS") and json.loads(ui.split("\n")[-1]) ==
   p.rows(p.LAYOUTS["product"][2]), "upsampler input")
ok(p.canvas_line((1024, 1536)) == "TARGET CANVAS: 2:3" and p.canvas_line((1536, 864)) == "TARGET CANVAS: 16:9", "canvas")

for key, (size, scene, boxes) in p.ALL_LAYOUTS.items():
    for v in p.VARIANTS:
        g = p.build_graph(key, v, 5678, SP)
        bad = [x for x in links(g) if x[2][0] not in g]
        ok(not bad, f"{key} {v}: broken links {bad}")
        ok(g[p.LATENT]["inputs"]["width"] == size[0] and g[p.LATENT]["inputs"]["height"] == size[1], f"{key} {v} size")
        ok(g[p.SAMPLER]["inputs"]["seed"] == 5678, f"{key} {v} seed")
        enc = g[p.ENC]["inputs"]["text"]
        if v == "0":
            ok(isinstance(enc, str) and enc.startswith(scene) and all(b["desc"][1:] in enc for b in boxes), f"{key} 0 text")
            ok(p.BUILDER not in g and p.WRITER not in g and p.UPS not in g, f"{key} 0 has no builder, no writer")
            continue
        b = g[p.BUILDER]["inputs"]
        ok(b["width"] == size[0] and b["height"] == size[1] and b["prompt"] == scene, f"{key} {v} builder inputs")
        ok(json.loads(b["elements_data"]) == boxes, f"{key} {v} elements_data")
        if v == "A":
            ok(enc == [p.BUILDER, 0], f"{key} A encoder from builder prompt")
            ok(p.WRITER not in g and p.UPS not in g and p.SYS not in g, f"{key} A: writer and its loader dropped")
            continue
        ok(enc == [p.RECONCILE, 0], f"{key} {v} encoder from reconcile")
        ok(g[p.RECONCILE]["inputs"] == {"caption": [p.WRITER, 0], "prompt": [p.BUILDER, 0]}, f"{key} {v} reconcile")
        w = g[p.WRITER]["inputs"]
        ok(w["prompt"] == [p.BUILDER, 5] and g[p.SYS]["inputs"]["value"] == SP, f"{key} {v} writer gets the box request")
        ok(w["sampling_mode.seed"] == 5678, f"{key} {v} writer seed")
        if v == "B":
            ok(w["sampling_mode.temperature"] == 0.7 and w["sampling_mode.top_k"] == 64
               and w["sampling_mode.presence_penalty"] == 0.0, f"{key} B keeps PxC's writer settings")
        else:
            ok(all(w[k] == val for k, val in p.CARD_SAMPLING.items()), f"{key} B-Karte model card settings")

g = p.build_graph("cafe", "B", 1, SP, with_canvas=True)
ok(g[p.WRITER]["inputs"]["prompt"] == [p.CANVAS, 0] and g[p.CANVAS]["inputs"]["string_a"] == "TARGET CANVAS: 16:9",
   "canvas line before the request")
try:
    p.build_graph("cafe", "B", 1, None)
    fails.append("B without a system prompt must fail")
except ValueError:
    pass

# system_prompts.json: missing -> None and B skipped (12 pictures); present -> t2i_bbox unchanged, 24 pictures
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "system_prompts.json"
    ok(p.load_system_prompt(f) is None, "missing file")
    f.write_text(json.dumps({"t2i": "x", "t2i_bbox": "  exact text\n"}), encoding="utf-8")
    ok(p.load_system_prompt(f) == "  exact text\n", "t2i_bbox unchanged")
ok(len(p.jobs()) == 24 and len(p.jobs(have_prompt=False)) == 12, "24 pictures, 12 without the prompts file")
ok([j[2] for j in p.jobs()][:12] == ["0"] * 6 + ["A"] * 6, "variants without the writer first")

# round 2: round 1 stays as it was, plus three harder layouts; A, B, B-Karte; 36 pictures
ok(p.ROUNDS[1] == ("poster", "product", "cafe") and p.ROUNDS[2][:3] == p.ROUNDS[1] and len(p.ROUNDS[2]) == 6, "rounds")
desk, concert, beach = (p.LAYOUTS_NEW[k] for k in ("desk", "concert", "beach"))


def overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


small = [b for b in desk[2] if b["w"] < 1]
ok(len(desk[2]) >= 6 and sum(overlap(a, b) for i, a in enumerate(small) for b in small[i + 1:]) >= 2, "desk: many, overlapping")
ok(sum(b["id"].startswith("En_Text") and '"' in b["desc"] for b in concert[2]) == 3, "concert: three text boxes")
ok(beach[0][1] > beach[0][0] and any(b["w"] * b["h"] < 0.02 and (b["x"] < 0.05 or b["x"] + b["w"] > 0.95)
                                     for b in beach[2]), "beach: portrait, small objects at the edges")
ok(all(s % 16 == 0 for k in p.LAYOUTS_NEW for s in p.ALL_LAYOUTS[k][0]), "sizes in steps of 16")
for k, (_s, _t, bx) in p.ALL_LAYOUTS.items():
    ok(all(0 <= b["x"] and 0 <= b["y"] and b["x"] + b["w"] <= 1.0001 and b["y"] + b["h"] <= 1.0001 for b in bx), f"{k} inside")
    ok(len({b["id"] for b in bx}) == len(bx), f"{k} unique ids")
a2 = p.round_args(type("A", (), {"round": 2, "variants": None})())
ok(a2.variants == ["A", "B", "B-Karte"] and a2.layouts == p.ROUNDS[2], "round 2 defaults")
j2 = p.jobs(a2.variants, p.SEEDS, True, a2.layouts)
ok(len(j2) == 36 and len({j[0] for j in j2}) == 36 and j2[0][2] == "A", f"36 pictures in round 2 ({len(j2)})")
ok(len(p.jobs(a2.variants, p.SEEDS, False, a2.layouts)) == 12, "round 2 without the prompts file: only A")
a1 = p.round_args(type("A", (), {"round": 1, "variants": None})())
ok(a1.variants == list(p.VARIANTS) and len(p.jobs(a1.variants, p.SEEDS, True, a1.layouts)) == 24, "round 1 unchanged")

# the ranking groups: per layout and seed, hidden but fixed order, all pictures once, a group needs two
items = {fid: {"pass": v, "photo": k, "seed": s, "secs": {"A": 6, "B": 18, "B-Karte": 20}[v], "text": "x"}
         for fid, k, v, s in j2}
grs = p.groups(items)
ok(len(grs) == 12 and all(len(g["bilder"]) == 3 for g in grs), "12 groups of three")
ok(sorted(f for g in grs for f in g["bilder"]) == sorted(items), "every picture in one group")
ok(grs == p.groups(json.loads(json.dumps(items))), "groups are reproducible")
ok(any([items[f]["pass"] for f in g["bilder"]] != ["A", "B", "B-Karte"] for g in grs), "order hidden")
ok(len(p.groups({k: v for k, v in items.items() if v["pass"] == "A"})) == 0, "one picture is no group")

# the summary: wins, ties, faults, fault-free, mean time per variant; wins per layout
key = {"items": items, "groups": grs, "seeds": [1234, 5678], "round": 2}
pick = {g["id"]: next(f for f in g["bilder"] if items[f]["pass"] == "B") for g in grs[:5]}
data = {gid: {"bilder": next(g for g in grs if g["id"] == gid)["bilder"], "wahl": f, "notiz": "",
              "fehler": {f: ["text"]}} for gid, f in pick.items()}
data[grs[5]["id"]] = {"bilder": grs[5]["bilder"], "wahl": p.RANK_EQUAL, "notiz": "kaum Unterschied", "fehler": {}}
txt = p.summarize_rank(key, data)
ok("Bewertet: 6 von 12 Gruppen" in txt and "„alle gleich“: 1" in txt, f"summary head:\n{txt}")
row = {ln.split(" (")[0].strip("| "): ln.split("|")[2:8] for ln in txt.splitlines() if ln.startswith("| B ")
       or ln.startswith("| A ") or ln.startswith("| B-Karte ")}
ok([c.strip() for c in row["B"]] == ["6", "5", "1", "5", "1", "18"], f"B row {row.get('B')}")
ok([c.strip() for c in row["A"]] == ["6", "0", "1", "0", "6", "6"], f"A row {row.get('A')}")
ok("| B | Schrift falsch oder fehlt | 5 |" in txt and "kaum Unterschied" in txt, "fault table and notes")
ok("## Bestes Bild je Layout" in txt, "wins per layout")

# the object_info check: a missing input, an unknown input, a wrong link type, a file ComfyUI does not have
info = {"L": {"input": {"required": {"name": [["a.safetensors"], {}]}}, "output": ["CLIP"]},
        "E": {"input": {"required": {"text": ["STRING", {}], "clip": ["CLIP", {}]}}, "output": ["CONDITIONING"]},
        "C": {"input": {"required": {"mode": ["COMBO", {"options": ["x", "y"]}]}}, "output": ["STRING"]}}
good = {"1": {"class_type": "L", "inputs": {"name": "a.safetensors"}},
        "2": {"class_type": "E", "inputs": {"text": ["3", 0], "clip": ["1", 0]}},
        "3": {"class_type": "C", "inputs": {"mode": "x"}}}
ok(p.check_graph(good, info) == [], f"good graph: {p.check_graph(good, info)}")
badg = json.loads(json.dumps(good))
badg["1"]["inputs"]["name"] = "b.safetensors"
badg["2"]["inputs"]["text"] = ["1", 0]
badg["3"]["inputs"] = {"mode": "z", "extra": 1}
badg["4"] = {"class_type": "Nope", "inputs": {}}
msgs = " | ".join(p.check_graph(badg, info))
for want in ("b.safetensors", "gets CLIP, wants STRING", "'z'", "unknown input extra", "unknown node Nope"):
    ok(want in msgs, f"check misses {want}: {msgs}")
del badg["2"]["inputs"]["clip"]
ok("required input clip missing" in " | ".join(p.check_graph(badg, info)), "missing required input")

if fails:
    print("FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("test_layout_flux3_probe: all checks passed")
