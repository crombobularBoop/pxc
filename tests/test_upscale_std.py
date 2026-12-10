# tags: upscale, flux3, workflows
"""Flux 3 Upscale built from standard nodes only (the A2 variant of the refine A/B test; the only one since 2.11.).

    python tests/test_upscale_std.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_reference_mode as T  # noqa: E402
from pccomfy import manifest, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402

WF = ROOT / "workflows" / "flux3-klein-upscale.json"


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def main():
    g = json.loads(WF.read_text(encoding="utf-8"))
    assert not any("AUSBOSS" in n["class_type"] for n in g.values()) and links_ok(g)
    assert all(ord(c) >= 32 or c in "\n\r\t" for n in g.values() for v in n["inputs"].values() if isinstance(v, str) for c in v), "control character in a name (one backslash before f in JSON is a form feed)"
    assert any(v["inputs"].get("lora_name") == "Flux 3\\flux-3-image-klein-restore.safetensors" for v in g.values())
    assert workflows.has_upscale_slot(g) and workflows.lora_strength(g) == 0.5
    assert [l for _, l in workflows.stage_switches(g)] == ["SeedVR2 pre-cleaning", "4x UltraSharp"]
    assert g["16"]["inputs"]["images"] == ["173", 0] and g["173"]["class_type"] == "ColorMatch"      # colours back to the picture (AusBoss: keep_colors)
    # Color Match comes from ComfyUI-KJNodes: a missing node names that pack and its link
    assert (manifest.node_pack("ColorMatch") or ("",))[0] == "ComfyUI-KJNodes"
    # every node pack named there is used by some workflow, and KJNodes is the only custom one (11.11.)
    used = {n["class_type"] for f in (ROOT / "workflows").glob("*.json") for n in json.loads(f.read_text(encoding="utf-8")).values()
            if isinstance(n, dict) and "class_type" in n}
    from pccomfy import layout
    used |= set(layout.BUILDERS.values())       # Layout to Image (LB1): the KJNodes builder goes in by code, not in a workflow
    assert all(any(c.startswith(prefix) for c in used) for prefix, _, _ in manifest.NODE_PACKS), manifest.NODE_PACKS
    assert {pack.split(" (")[0] for _, pack, _ in manifest.NODE_PACKS if not pack.startswith("ComfyUI itself")} == {"ComfyUI-KJNodes"}
    assert g["154"]["inputs"]["tile_width"] == ["170", 1] and "ceil" in g["170"]["inputs"]["expression"]    # equal tiles
    off = workflows.bypass_stage(g)
    assert links_ok(off) and not any("SeedVR2" in n["class_type"] for n in off.values())   # 166 (size) survives the switch
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    req = Request(mode="upscale", workflow=str(WF), preset="X", run_no=1, scale=1.5, stage_on=False)
    req.params = workflows.GenParams(prompt="", seed=7)
    b.run(req)
    out = b.comfy.graphs[0]
    assert out["5"]["inputs"]["value"] == 7 and links_ok(out)
    assert out["159"]["inputs"]["text"].startswith("Restore the photo")
    assert out["3"]["inputs"]["megapixels"] > 0
    print("ALL OK (upscale standard nodes)")


if __name__ == "__main__":
    main()
