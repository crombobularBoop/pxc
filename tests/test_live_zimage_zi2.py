# tags: zimage, t2i, prompt
"""The ZI2 comparison of Z-Image Turbo (tests/live_zimage_zi2.py, user 3.12.) builds the right graphs without ComfyUI: the
shipped graph with the fp8 encoder, two prompts of the ZI1 probe, writer off (the typed text in the encoder, no
TextGenerate) and on (TextGenerate on the same fp8 file), the same seed for picture and writer; the view writes a page
with both columns. No network.

    python tests/test_live_zimage_zi2.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_zimage_zi2 as p     # noqa: E402


def classes(g):
    return {n["class_type"] for n in g.values()}


def main():
    assert [j[0] for j in p.jobs()] == ["off-foto", "off-text", "on-foto", "on-text"]
    for fid, pass_, key in p.jobs():
        g = p.build_graph(pass_, key)
        assert all(str(v[0]) in g for n in g.values() for v in n["inputs"].values() if isinstance(v, list)), fid
        clip = next(n for n in g.values() if n["class_type"] == "CLIPLoader")["inputs"]
        assert clip["clip_name"] == "qwen_3_4b_fp8_mixed.safetensors" and clip["type"] == "lumina2", fid
        ks = next(n for n in g.values() if n["class_type"] == "KSampler")["inputs"]
        lat = next(n for n in g.values() if n["class_type"] == "EmptySD3LatentImage")["inputs"]
        _what, size, prompt, _s = p.zi1.SUBJECTS[key]
        assert ks["seed"] == p.SEED and (lat["width"], lat["height"]) == size, fid
        enc = next(n for n in g.values() if n["class_type"] == "CLIPTextEncode")["inputs"]
        if pass_ == "off":
            assert "TextGenerate" not in classes(g) and enc["text"] == prompt and p.writer_node(g) is None, fid
        else:
            gen_id, gen = next((nid, n["inputs"]) for nid, n in g.items() if n["class_type"] == "TextGenerate")
            assert gen["prompt"] == prompt and gen["sampling_mode.seed"] == p.SEED and gen["clip"] == enc["clip"], fid
            assert enc["text"] == [gen_id, 0] and g[p.writer_node(g)]["inputs"]["source"] == [gen_id, 0], fid
        assert g[p.out_node(g)]["class_type"] == "PreviewImage" and all("_meta" not in n for n in g.values())

    out = Path(tempfile.mkdtemp())
    items = {"off-foto": {"secs": 9.0, "vram_used_gb": 3.1}, "on-foto": {"secs": 70.0, "vram_used_gb": 3.3, "written": "A <b>"},
             "off-text": {"error": "RuntimeError: x"}}
    (out / "key.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    page = p.write_view(out).read_text(encoding="utf-8")
    assert "fp8, Schreiber aus" in page and "fp8, Schreiber an" in page and "bilder/on-foto.png" in page
    assert "A &lt;b&gt;" in page and "RuntimeError: x" in page and page.count("<tr>") == 3
    print("ALL OK (Z-Image ZI2 comparison)")


if __name__ == "__main__":
    main()
