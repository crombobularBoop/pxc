"""Manual check (not part of run_all.py): G18, 25 reference objects on white (docs/plan/gpu-plaene.md, chosen 30.11.).

A fixed set of realistic single objects for later tests with reference images (Multi image edit, Scribble with reference,
Insert reference). Flux 3 Text to image with the plugin's start settings (prompt writer off), 1024 x 1024, seed 1234.
The list mixes materials and difficulties: glass, chrome, fur, leather, wood, fabric patterns, a made-up label text
(no brand), fine parts, big and small things. A failed object gets a re-run with another seed (``--only`` and ``--seed``).

    python tests\\live_reference_objects.py run [--dry] [--only 3,17] [--seed 1234] [--set 1|2|3] [--model flux3|moss]
    python tests\\live_reference_objects.py list [--set 3]

Set 3 (user 1.12.: 25 more unusual objects with more details and quirks for Multi image edit, with MOSS on white):
``run --set 3 --model moss`` (MOSS Text to image with its start settings, Turbo LoRA, writer off).

``--dry`` builds and checks all graphs without ComfyUI. Output: data\\reference-objects\\<time>\\ (NN-name.png, key.json,
uebersicht.html to look at them). Needs ComfyUI with the Flux 3 files; nothing in the plugin changes.
"""
import argparse
import html
import json
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_fibo_llm as lfl  # noqa: E402  (sets sys.path for pccomfy)

from pccomfy import config as cfgmod, models, workflows  # noqa: E402
from pccomfy.bridge import Bridge, Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = cfgmod.CONFIG_DIR / "reference-objects"
WFS = {k: ROOT / "workflows" / models.BY_KEY[k].modes["txt2img"].workflow for k in ("flux3", "moss")}
WF = WFS["flux3"]
SIZE = 1024
PATTERN = ("Product photo of {obj}, centered, whole object visible, on a plain pure white background, "
           "soft even studio light")
# set 3 (user 1.12.: "ändere die prompts bei G18 auf photorealistische objekte"): real things, real materials
PATTERN3 = ("Photorealistic product photo of {obj}, a real physical object with true-to-life materials and surface detail, "
            "centered, whole object visible, on a plain pure white background, soft even studio light, sharp focus")

# (short name for the file, what goes into the prompt); materials and difficulties mixed (plan G18)
OBJECTS = [
    ("wine-glass", "an empty clear crystal wine glass"),
    ("chrome-kettle", "a polished chrome stovetop kettle with a black handle"),
    ("teddy-bear", "a fluffy brown teddy bear with long fur"),
    ("leather-boot", "a worn brown leather ankle boot with laces"),
    ("wooden-chair", "a simple oak wooden chair"),
    ("plaid-scarf", "a folded red and green plaid wool scarf"),
    ("jam-jar", 'a glass jar of strawberry jam with a paper label that reads "Grandma Elsa\'s Jam"'),
    ("bicycle", "a classic blue city bicycle with a basket, side view"),
    ("pocket-watch", "an open brass pocket watch with a chain"),
    ("sneaker", "a white canvas sneaker with red stripes"),
    ("potted-cactus", "a small cactus in a terracotta pot"),
    ("headphones", "black over-ear headphones with a coiled cable"),
    ("armchair", "a green velvet armchair with wooden legs"),
    ("perfume-bottle", "a faceted glass perfume bottle with amber liquid and a gold cap"),
    ("cat", "a sitting ginger tabby cat looking at the camera"),
    ("handbag", "a black quilted leather handbag with a gold chain strap"),
    ("toy-car", "a red die-cast toy sports car"),
    ("ceramic-mug", "a blue glazed ceramic coffee mug"),
    ("violin", "a violin with its bow, lying at an angle"),
    ("table-lamp", "a brass desk lamp with a green glass shade"),
    ("sunflower-vase", "three sunflowers in a clear glass vase with water"),
    ("backpack", "a yellow nylon hiking backpack with straps and buckles"),
    ("croissant", "a golden flaky croissant on a small white plate"),
    ("eyeglasses", "a pair of round tortoiseshell eyeglasses, folded"),
    ("cardboard-box", 'a closed cardboard shipping box with a printed label that reads "FRAGILE - HANDLE WITH CARE"'),
]

# set 2 (user 30.11.: "interessantere 25 objekte, mit details und besonderheiten" for Multi image edit): each object has
# features that must survive an edit (made-up text and logos, patterns, colours, small parts), so a test can see whether
# the model kept the reference or drew a look-alike
OBJECTS2 = [
    ("robot-toy", "a vintage tin wind-up robot toy, red and silver, with a key in its back, the number 7 on its chest and one dented antenna"),
    ("mosaic-teapot", "a teapot covered in a turquoise and orange tile mosaic, with a bamboo handle and a small chip on the spout"),
    ("patched-jacket", 'a denim jacket with three embroidered patches: a yellow lightning bolt, a pink cactus and the word "NOMAD"'),
    ("hourglass", "an hourglass with a carved walnut frame and blue sand, half of the sand in the lower bulb"),
    ("tattoo-guitar", "an electric guitar with a mint green body, a white pickguard covered in hand-drawn black swallows, and a red strap"),
    ("striped-sneaker", "a high-top sneaker with purple suede, a neon green sole, mismatched laces (one orange, one white) and a small star logo"),
    ("brass-telescope", "an antique brass telescope on a wooden tripod, with engraved rings and a leather-wrapped tube"),
    ("lunchbox", 'a retro metal lunchbox painted with a rocket and planets, the title "SPACE PATROL" on the lid, rusty corners'),
    ("glass-chess-king", "a large glass chess king with a red swirl inside and a golden crown tip"),
    ("knitted-owl", "a hand-knitted owl toy with big button eyes, a striped green and brown body and a tiny felt scarf"),
    ("camera", 'a vintage rangefinder camera with a silver body, black leatherette, a red dot logo and "AURORA 35" engraved on top'),
    ("perfume-atomizer", "a perfume bottle with a pink rubber bulb atomizer, a tassel, and a bottle of frosted glass shaped like a seashell"),
    ("skateboard", "a skateboard deck with a painted tiger face, yellow wheels and scuffed edges, standing on its tail"),
    ("cuckoo-clock", "a carved wooden cuckoo clock with a small bird at the open door, pine cone weights and a deer head on top"),
    ("ceramic-cat-vase", "a ceramic vase shaped like a sleeping white cat with blue painted flowers on its back"),
    ("sushi-tray", "a wooden tray with six pieces of sushi: two salmon nigiri, two tuna rolls, two egg nigiri, chopsticks and a wasabi leaf"),
    ("lantern", "a Moroccan brass lantern with star-shaped cut-outs and coloured glass panels, red, green and blue"),
    ("rubber-duck", "a rubber duck dressed as a pirate with an eye patch, a black hat with a skull and a tiny wooden sword"),
    ("typewriter", 'a mint green portable typewriter with a sheet of paper that reads "Dear Ada," and round white keys'),
    ("gemstone-ring", "a gold ring with an oval emerald surrounded by small diamonds, lying on its side"),
    ("cupcake", "a cupcake with swirled lavender frosting, rainbow sprinkles, a cherry on top and a polka dot paper case"),
    ("vinyl-player", "a suitcase record player in red leather with a black vinyl record on the platter and a silver tone arm"),
    ("garden-gnome", "a garden gnome with a red pointed hat, a white beard, holding a tiny blue watering can, paint worn on the nose"),
    ("beetle-brooch", "a jewelled beetle brooch with green enamel wings, gold legs and two small ruby eyes"),
    ("snow-globe", "a snow globe with a tiny red cabin and pine trees inside, snow flakes floating, on a carved wooden base"),
]
# set 3 (user 1.12.: "25 weitere, interessantere, ausgefallenere objekte mit mehr details und eigenheiten, damit wir
# damit multi image edit testen können", with MOSS on white): odd shapes and mixed materials, each with two or three
# marks a copy must keep (made-up words and numbers, a dent, a crack, a charm, one odd part)
OBJECTS3 = [
    ("mechanical-owl", "a handmade mechanical owl sculpture made of brass gears and copper plates, with amber glass eyes and one wing half open showing tiny cogs"),
    ("patchwork-armchair", "a small armchair upholstered in mismatched patchwork: red gingham, blue paisley and yellow corduroy, one wooden leg painted pink"),
    ("jellyfish-lamp", "a table lamp shaped like a jellyfish, a translucent pink glass dome with long dangling strings of glass beads"),
    ("feathered-hat", "a wide-brimmed purple felt hat with a peacock feather, a band of tiny brass bells and a small embroidered silver moon on the side"),
    ("chameleon", "a chameleon with a curled tail, green fading to turquoise with orange stripes, gripping a short twig"),
    ("diving-helmet", "an old copper deep-sea diving helmet with three round portholes, brass bolts, green patina and a dent on the left side"),
    ("bonsai-teacup", "a tiny bonsai tree growing in a white porcelain teacup with a gold rim and a blue dragon painted on the cup"),
    ("jukebox", 'a 1950s jukebox with chrome trim, glowing orange and green bubble tubes and a selection panel labelled "MELODY 500"'),
    ("matchbox", 'an oversized matchbox with its drawer half open showing red-tipped matches, the label shows a black cat and the words "NIGHT OWL MATCHES"'),
    ("kintsugi-bowl", "a matte black ceramic bowl repaired with gold kintsugi seams in three jagged lines"),
    ("crane-mobile", "a hanging mobile of five origami cranes in red, gold, teal, white and black paper on thin threads from a piece of driftwood"),
    ("bakelite-radio", "a cherry red bakelite radio with a round gold dial showing station names, a cloth speaker grille and one cracked knob"),
    ("dragon-figurine", "a hand-painted resin dragon figurine with iridescent blue scales and small bat wings, one claw resting on a pile of gold coins"),
    ("shoe-cake", "a cake shaped like a red high-heeled shoe, covered in glossy fondant with sugar pearls, one slice cut out showing chocolate layers"),
    ("fishbowl", "a round glass fishbowl with water, one orange and white clownfish, a small pink castle and blue gravel"),
    ("carnival-mask", "a carved carnival mask painted half gold and half deep blue, with long curled feathers on top and a beaded fringe at the bottom"),
    ("moto-helmet", "a matte black motorcycle helmet with a hand-painted orange flame, a mirrored silver visor and the number 83 on the side"),
    ("tea-tin", 'a square tea tin with an art nouveau pattern in emerald green and gold, the label "MOONLEAF EARL GREY", the lid slightly open'),
    ("fox-conductor", "a ceramic figurine of a fox dressed as a train conductor, with a blue cap, a ticket punch in one paw and a pocket watch on a chain"),
    ("roller-skate", "a white retro roller skate with pink wheels, rainbow laces, an orange toe stop and a small strawberry charm on the laces"),
    ("open-book", "an old leather-bound book lying open, a pressed blue flower between the pages, a red ribbon bookmark and handwritten notes in the margins"),
    ("toy-train", "a wooden toy train: a red engine with a yellow chimney, a blue carriage with round windows and a green wagon carrying tiny logs"),
    ("desk-globe", "an antique desk globe on a brass stand, sepia oceans, hand-lettered continents and a small compass set into the base"),
    ("pufferfish-balloon", "a pufferfish-shaped foil balloon in shiny metallic gold with two printed eyes, tied to a curled pink ribbon"),
    ("macaw", "a scarlet macaw on a wooden perch, red, yellow and blue feathers, one foot raised"),
]
SETS = {1: OBJECTS, 2: OBJECTS2, 3: OBJECTS3}
PATTERNS = {1: PATTERN, 2: PATTERN, 3: PATTERN3}


def build(b, prompt: str, seed: int, model: str = "flux3"):
    """The graph the plugin sends for this model's Text to image with its start settings (writer off), SIZE x SIZE."""
    wf = WFS[model]
    req = Request(mode="txt2img", workflow=str(wf), enhance=False)
    p = workflows.GenParams(prompt=prompt, seed=seed, width=SIZE, height=SIZE)
    graph, out = Bridge._graph(b, req, p, None, None, str(wf), force_plain=True)
    assert not workflows.prompt_writers(graph) or all(
        n.get("mode") == 4 for nid, n in graph.items() if nid in workflows.prompt_writers(graph)), "the writer must be off"
    texts = [n["inputs"].get("text") for n in graph.values() if isinstance(n, dict) and isinstance(n.get("inputs", {}).get("text"), str)]
    assert prompt in texts, "the prompt reaches the text encoder"
    return graph, out


def picked(a) -> list[tuple[int, str, str]]:
    objs = SETS[a.set]
    nums = [int(x) for x in a.only.split(",")] if a.only else list(range(1, len(objs) + 1))
    return [(n, *objs[n - 1]) for n in nums]


def write_overview(out: Path, key: dict, model: str = "flux3"):
    cells = "".join(f'<figure><img src="{html.escape(it["file"])}"><figcaption>{html.escape(fid)} '
                    f'{html.escape(it["name"])} (Seed {it["seed"]})</figcaption></figure>' for fid, it in key.items())
    (out / "uebersicht.html").write_text(
        "<!doctype html><meta charset=utf-8><title>G18 Referenz-Objekte</title><style>body{background:#333;color:#eee;"
        "font:14px sans-serif}main{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}"
        "img{width:100%;background:#fff}</style><h1>G18: 25 Referenz-Objekte (" + html.escape(models.BY_KEY[model].label)
        + ")</h1><main>" + cells + "</main>",
        encoding="utf-8")


def cmd_run(a):
    items = picked(a)
    if a.dry:
        b = Bridge.__new__(Bridge)
        for n, name, obj in items:
            graph, _ = build(b, PATTERNS[a.set].format(obj=obj), a.seed, a.model)
        ks = graph[workflows.main_sampler(graph)]["inputs"]
        print(f"dry: {len(items)} graphs ok ({WFS[a.model].name}, set {a.set}, {SIZE} px, seed {a.seed}, writer off, "
              f"steps {ks.get('steps')}, cfg {ks.get('cfg')})")
        return
    url = cfgmod.load()["comfyui"]["url"]
    host, port = url.split("//")[-1].split(":")[0], int(url.rsplit(":", 1)[-1].strip("/"))
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        sys.exit(f"ComfyUI is not running ({url}). Start it first.")
    out = BASE / (time.strftime("%Y%m%d-%H%M%S") + (f"-set{a.set}" if a.set != 1 else "")
                  + (f"-{a.model}" if a.model != "flux3" else ""))
    out.mkdir(parents=True)
    b = Bridge(lfl._NoPhotoCraft(), ComfyUI(url), out / "xch")
    key, t_start = {}, time.time()
    for i, (n, name, obj) in enumerate(items, 1):
        prompt = PATTERNS[a.set].format(obj=obj)
        t0 = time.time()
        graph, out_node = build(b, prompt, a.seed, a.model)
        hist = b._wait(b.comfy.queue(graph), graph, str(WFS[a.model]), 0, 1, "", lambda *x, **k: None)
        im = b.comfy.output_images(hist, out_node)[0].convert("RGB")
        f = f"{n:02d}-{name}.png"
        im.save(out / f)
        secs = round(time.time() - t0, 1)
        key[f"{n:02d}"] = {"name": name, "prompt": prompt, "seed": a.seed, "model": a.model, "file": f, "sekunden": secs}
        print(f"{i}/{len(items)} {n:02d} {name}: {secs:.0f} s", flush=True)
        json.dump(key, open(out / "key.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    write_overview(out, key, a.model)
    print(f"\nDONE in {(time.time() - t_start) / 60:.1f} min: {len(key)} pictures in {out}\n"
          f"Look: {(out / 'uebersicht.html').as_uri()}", flush=True)


def cmd_list(a):
    for n, (name, obj) in enumerate(SETS[a.set], 1):
        print(f"{n:2d} {name}: {obj}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry", action="store_true", help="build and check the graphs only, no ComfyUI")
    r.add_argument("--only", default="", help="object numbers, e.g. 3,17 (a re-run of failed ones)")
    r.add_argument("--seed", type=int, default=1234)
    r.add_argument("--set", type=int, default=1, choices=sorted(SETS),
                   help="1: the plain set, 2: objects with details, 3: unusual objects (user 1.12., with --model moss)")
    r.add_argument("--model", default="flux3", choices=sorted(WFS), help="flux3 (sets 1, 2) or moss (set 3)")
    ls = sub.add_parser("list")
    ls.add_argument("--set", type=int, default=1, choices=sorted(SETS))
    a = ap.parse_args()
    {"run": cmd_run, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    main()
