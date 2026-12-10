# tags: models
"""The model files and their links live in pccomfy/models.json (user 7.11.), read by manifest.py at start.

    python tests/test_models_json.py
"""
import dataclasses
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pccomfy import manifest  # noqa: E402


def bad(doc, text):
    """load_files must refuse this document with a message holding ``text``."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.json"
        p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        try:
            manifest.load_files(p)
        except ValueError as e:
            assert text in str(e), (text, str(e))
            return
        raise AssertionError("accepted: " + str(doc)[:80])


def main():
    assert manifest.MODELS_JSON.is_file() and manifest.MODELS_JSON.parent == ROOT / "pccomfy"
    files = manifest.load_files()
    # the manifest adds the known model variants as aliases (pccomfy/variants.py, 20.11.); otherwise the same list
    assert [dataclasses.replace(f, aliases=()) for f in files] == [dataclasses.replace(f, aliases=()) for f in manifest._LIST]
    assert len(files) == len(manifest.FILES) == 47, len(files)      # + the Ideogram 4.6 model and its Magic Prompt LoRA (9.12.); - the Anima DiT and text encoder (CM5, 5.12.: the user brings them); + the MiniMax outpaint LoRA (Expand, 4.12.); + the Anima DiT and text encoder (IA2, 3.12.); + the three Z-Image Turbo files (ZI2, 3.12.); + taesdxl (SDXL live preview, 3.12.); + the two Ideogram 4 models (LB3, 30.11.); + the three Ming Image 0.2 Design files (MI2, 30.11.); + RMBG-3.0 (Cut out window, 30.11.); + the three MiniMax H3 Image files (PLAN 2.0b), + SAM 3 (Pick object, 25.11.)
    for f in files:
        assert f.kind in manifest.KINDS, f
        assert f.url == "" or f.url.startswith("https://"), f
        assert f.sha256 == "" or (len(f.sha256) == 64 and set(f.sha256) <= set("0123456789abcdef")), f
        assert f.size >= 0
    # every file with a download address has a checksum (17.11.: the download checks it, "Check files" in the gear window too)
    no_sum = [f.name for f in files if f.url and not f.sha256]
    assert not no_sum, f"files with a URL but no sha256: {no_sum}"
    assert manifest.FILES["taef2_decoder.pth"].sha256.startswith("0a44a31e")
    assert manifest.FILES["taeqi2_1_decoder.pth"].sha256.startswith("53c2212f")
    # the entries the rest of the plugin counts on
    m = manifest.FILES["moss_image_sft_int8_convrot.safetensors"]
    assert m.kind == "unet" and m.size == 5413698958 and "Comfy-Org/MOSS-Image" in m.url and m.sha256.startswith("b4d1475b")
    assert manifest.FILES["seedvr2_ema_vae_fp16.safetensors"].aliases == ("ema_vae_fp16.safetensors",)
    assert "Moss\\lora_dmd2.safetensors" in manifest.FILES      # the sub-folder spelling of a LoRA survives the JSON
    # every file a tab names is in the list
    for key, t in manifest.TABS.items():
        names = set(t.required) | set(t.optional)
        for ms in t.modes.values():
            names |= set(ms.requires) | set(ms.optional)
        assert names <= set(manifest.FILES), (key, names - set(manifest.FILES))
    # a broken file stops the start with a message
    bad("{not json", "cannot read")
    bad({"files": [{"name": "a.safetensors", "kind": "nope"}]}, "kind must be")
    bad({"files": [{"kind": "unet"}]}, "needs a name")
    bad({"files": [{"name": "a", "kind": "unet", "urll": "x"}]}, "unknown field")
    bad({"files": [{"name": "a", "kind": "unet", "size": "5"}]}, "size must be")
    bad({"files": [{"name": "a", "kind": "unet"}, {"name": "a", "kind": "vae"}]}, "twice")
    # "comment" is allowed and ignored
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.json"
        p.write_text(json.dumps({"files": [{"name": "a", "kind": "vae", "comment": "for the reader"}]}), encoding="utf-8")
        assert manifest.load_files(p) == [manifest.File("a", "vae")]
    print("test_models_json: ok")


if __name__ == "__main__":
    main()
