# tags: release, models
"""README download menus (7.11.2026): the block between the model-downloads markers is exactly what
tools/update_readme_downloads.py makes from manifest.py and models.json, every model has a menu, every download link
of the manifest appears, and the custom node packs are named with their links.

    python tests/test_readme_downloads.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if not (ROOT / "tools" / "update_readme_downloads.py").exists():     # tools/ is private since 17.11. (release export)
    print("  (tools/ not here: README download menus not checked)")
    sys.exit(0)
sys.path.insert(0, str(ROOT / "tools"))
import update_readme_downloads as u  # noqa: E402
from pccomfy import manifest  # noqa: E402

text = (ROOT / "README.md").read_text(encoding="utf-8")
assert u.START in text and u.END in text, "markers missing"
assert u.update(text) == text, "README download menus are out of date: run python tools/update_readme_downloads.py"
doc = u.DOC.read_text(encoding="utf-8")     # the public copy for the export (user 16.11.: up to date, written by the tool)
assert u.START in doc and u.END in doc, "markers missing in docs/model-downloads.md"
assert u.update(doc) == doc, "docs/model-downloads.md is out of date: run python tools/update_readme_downloads.py"

block = text[text.index(u.START):text.index(u.END)]
from pccomfy import models  # noqa: E402
for key, title in u.TITLES.items():
    # a model hidden for the release (Ming, user 8.12. late) has no menu; every other one has
    assert (f"<b>{title}</b>" in block) == (key not in models.RELEASE_HIDDEN), f"menu for {title}"
assert block.count("<details>") == block.count("</details>") == len(set(u.TITLES) - set(models.RELEASE_HIDDEN)) + 1      # without hidden models (8.12.); + Cut out models (Remove background and SAM 3 in one tab, 9.12.)
assert "<b>Cut out models</b> (Cut out window" in block and "sam3.1_multiplex_fp16.safetensors" in block and "RMBG-3.0-Comfy" in block

# every file that has a link and belongs to a tab appears with its link; a model built but not shown yet
# (models.PENDING) gets its README menu when it is shown; SDXL, shown since SX5 (3.12.), gets its menu with SX7 (README_LATER;
# then tools/update_readme_downloads.py TITLES needs it and this exception goes)
from pccomfy import models  # noqa: E402
README_LATER = {"sdxl"}
hidden = {m.key for m in models.PENDING} | README_LATER
used = {n for k, t in manifest.TABS.items() if k not in hidden for n in (*t.required, *t.optional,
                                                    *[x for s in t.modes.values() for x in (*s.requires, *s.optional)])}
for n in sorted(used):
    f = manifest.FILES.get(n)
    if f is not None and f.url:
        assert f.url in block, f"link missing in the README: {n}"

# the custom node packs, named with a link
for name, url in (("ComfyUI-KJNodes", "https://github.com/kijai/ComfyUI-KJNodes"), ("ComfyUI-GGUF", "https://github.com/city96/ComfyUI-GGUF")):
    assert f"[{name}]({url})" in text, f"custom node {name} without a link"
assert any(url == "https://github.com/kijai/ComfyUI-KJNodes" for _p, _n, url in manifest.NODE_PACKS)

# the smaller variants (user 22.11.): only tested ones that unlock the model alone, each with its link, the base in the needed list
from pccomfy import variants  # noqa: E402
for key, items in u.SMALLER.items():
    assert key in manifest.TABS
    for name, folder, size, url, base in items:
        v = next((v for v in variants.VARIANTS if v.file == name), None)
        assert v is not None and v.alias and v.base == base, f"{name} is no tested variant of {base}"
        assert base in manifest.TABS[key].required and 0 < size < manifest.FILES[base].size
        assert url in block and url.endswith("/" + name) and folder.startswith("models/")
assert "about 29.4 GB with the smaller variant" in block      # MiniMax: the outpaint LoRA counts as Expand only (G47, 9.12.)

# Z-Image Base (9.12.): an other version with its link, a tested variant of the Turbo file
from pccomfy import variants  # noqa: E402
for key, rows in u.OTHER.items():
    for name, folder, size, url, base, what in rows:
        v = next((v for v in variants.VARIANTS if v.file == name), None)
        assert v is not None and v.base == base and base in manifest.TABS[key].required, name
        assert url in block and url.endswith("/" + name) and what in block
assert "Other version (pick it in the settings under Model Links" in block and "z_image_int8_convrot.safetensors" in block
print("ALL OK (readme downloads)")
