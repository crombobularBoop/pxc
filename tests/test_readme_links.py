# tags: release
"""README for humans (5.11.2026): every jump link (#section) points at a real heading, and every file or picture the README
links to exists in the repo. The quick start, the install sections and the help table must stay in place.

    python tests/test_readme_links.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
text = (ROOT / "README.md").read_text(encoding="utf-8")


def slug(heading: str) -> str:
    """GitHub's anchor: lower case, punctuation removed, spaces become hyphens."""
    s = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return s.replace(" ", "-")


# headings outside code fences
body, fenced = [], False
for line in text.splitlines():
    if line.strip().startswith("```"):
        fenced = not fenced
        continue
    if not fenced:
        body.append(line)
headings = [re.sub(r"^#+\s*", "", l) for l in body if re.match(r"^#{1,6}\s", l)]
headings += re.findall(r"<summary><h2>([^<]+)</h2></summary>", text)      # folded sections (Help, Manual install and known limitations: user 18.11., renamed 29.11.)
anchors = {slug(h) for h in headings}
anchors |= set(re.findall(r'<a id="([^"]+)"></a>', text))      # HTML anchors, e.g. the Examples fold (17.11.)

# 1. the sections a newcomer is sent to
for want in ("Before you start", "Install on Windows", "Install on Linux", "Functions at a glance", "Help",
             "Manual install and known limitations"):
    assert want in headings, f"heading missing: {want}"
for gone in ("Licences of the models", "First start", "Quick start", "How it fits together", "Technical details"):      # removed 16.11. (user: absolute minimum); 17.11.: one full install section per system, Quick start became Before you start; How it fits together 28.11. (README check U1)
    assert gone not in headings, f"heading back: {gone}"
# Credits came back 28.11. (issue #6, user: "B ... ganz unten credits"): the last heading, naming the upstream fork
assert headings and re.findall(r"^## (.+)$", text, re.M)[-1] == "Credits", "Credits must be the last section"
credits = text.split("## Credits", 1)[1]
assert "photocraft-comfyui-bridge" in credits and "Peszemeszek" in credits, "Credits must name the upstream"
assert "Photos: Magnific, Freepik, Pexels" in credits, "photo credit line missing"
assert "every line of it was written" not in text, "PxC is not all new code: the upstream code is still in it"

# 2. jump links
links = re.findall(r"\]\(#([^)]+)\)", text)
assert links, "no jump links"
bad = sorted({a for a in links if a not in anchors})
assert not bad, f"jump links without a heading: {bad}"

# 3. files and pictures
for target in re.findall(r"(?:\]\(|src=\")((?!https?:|#|mailto:|\.\./\.\./actions/)[^)\" ]+)", text):
    assert (ROOT / target).exists(), f"linked file missing: {target}"

# 3b. badges (17.11.): a CI badge is a relative GitHub link (../../actions/...), so the README names no repository (check 5) and
# works in whichever repo it is exported to; the workflow it points at must exist. No hard-coded test counts (a static number
# drifts: the companion project's badge said 194 while its text said 152). The Install matrix badge was taken out by the user
# on pxc (25.11.); licence, platform and Python stay.
if "../../actions/workflows/install-matrix.yml/badge.svg" in text:
    assert (ROOT / ".github" / "workflows" / "install-matrix.yml").exists(), "the CI badge points at a workflow that is gone"
badge_lines = [l for l in text.splitlines() if l.startswith("[![")]
assert len(badge_lines) >= 3, "the badge block is incomplete"
assert not re.search(r"badge/tests?-", text, re.I), "no static test-count badge"

# 4. the window screenshots: the old ones were deleted (user 24.11.: "die alten readme screenshots kannst du inzwischen
# löschen"); new ones come with the README pictures (docs/plan/readme-bilder.md); every picture linked is checked in 3.

# 5. a placeholder repository is fine until the public repo exists, but no private path or name may sneak in
private = ("C:\\" + "programs", "Phil" + "ipp", "phil-" + "had" + "erer")     # built from parts: the export scan must not find the names in this file
example = "C:\\" + "programs\\pxc"     # the README's example install folder is allowed (user 11.11.), nothing else under it
clone = "github.com/" + "phil-" + "had" + "erer" + "/pxc.git"     # the public clone address (user 18.11.), nothing else with the name
checked = text.replace(example, "").replace(clone, "")
assert not any(x in checked for x in private), [x for x in private if x in checked]

# 6. the examples (18.11., replaces the fold of 17.11.): the README shows a short teaser with a button to EXAMPLES.md, both
# written by tools/make_more_examples.py between its markers; EXAMPLES.md holds every example in the user's order, no outer
# fold (closing it left the reader far down the README)
assert text.count("<!-- examples:start -->") == 1 and text.count("<!-- examples:end -->") == 1, "examples markers"
ex = text[text.index("<!-- examples:start -->"):text.index("<!-- examples:end -->")]
assert '<a id="examples"></a>' in ex and "## Examples" in ex and "<details>" not in ex, "the Examples teaser is wrong"
assert '<a href="EXAMPLES.md"><img src="readme-images/all-examples.svg"' in ex, "the button to EXAMPLES.md is missing"
assert (ROOT / "readme-images" / "all-examples.svg").exists(), "the button picture is missing"
assert text.index("<!-- examples:start -->") < text.index("## Before you start"), "examples belong at the top"
assert ex.index("<table>") < ex.index('<a href="EXAMPLES.md"><img src="readme-images/all-examples.svg"'), \
    "the button goes below the two main pictures (user 18.11.)"
assert "Photos: Magnific" not in ex, "no photo credit in the README: the credited photos are only on EXAMPLES.md (user 18.11.)"
assert "## Features" in text and "**Ten SOTA models:**" in text and "**Seven generation modes:**" in text, "Features list"   # Refine and Upscale apart again (22.11.)
feat = text[text.index("## Features"):text.index("## Before you start")]
assert feat.index("**Ten SOTA models:**") < feat.index("**Seven generation modes:**"), "the models come first (user 18.11.)"
assert feat.index("**Seven generation modes:**") < feat.index("Style prompt examples"), \
    "the style prompt examples stand at the end of Features (user 18.11.)"
page = (ROOT / "EXAMPLES.md").read_text(encoding="utf-8")
pics = re.findall(r'<img src="(readme-images/examples/[^"]+)"', page)
assert len(set(pics)) >= 10, "too few example pictures"
missing = [x for x in set(pics) if not (ROOT / x).exists()]
assert not missing, f"EXAMPLES.md pictures missing: {missing}"
assert "[← Back to the README](README.md)" in page and "Photos: Magnific, Freepik, Pexels" in page
assert not page.lstrip().startswith("<details>") and "<summary><h2>" not in page, "no outer fold on the examples page"
order = ["Text to Image", "Edit image", "Layout to Image", "Edit image › Prompt Templates (built in)", "Fill Selection", "Remove Selection",
         "Multi image edit", "Sketch to image", "Scribble on photo", "Scribble with reference", "Expand Image"]   # user 18.11.
found = [h for h in re.findall(r"<b>([^<]+)</b>", page) if h in order]
assert found == [h for h in order if h in found] and len(found) >= 8, f"order of the examples: {found}"
assert not any(x in page for x in private), "private name on the examples page"

# the logo and the function icons (user 18.11.): one blue file each since 29.11. (srcset is not caught above)
for target in re.findall(r'srcset="([^"]+)"', text):
    assert (ROOT / target).exists(), f"dark-mode picture missing: {target}"
assert 'src="readme-images/logo.png"' in text and (ROOT / "readme-images/logo.png").exists(), "logo"   # one picture on the window's grey (18.11.)
for name in ("text-to-image", "expand", "fill", "remove", "edit", "refine", "upscale"):     # two functions again (22.11.)
    assert f'<img src="readme-images/icons/{name}.png"' in text and (ROOT / f"readme-images/icons/{name}.png").exists(), f"icon {name}"
    assert not (ROOT / f"readme-images/icons/{name}-dark.png").exists(), f"old dark icon left: {name}"
assert '<img src="readme-images/icons/cut.png"' in text and 'icons/pick.png' not in text, "one Cut out button since 30.11. (the Pick object icon of 29.11. went)"
# the button icons of More features and the gear steps (user 29.11.: "1,2,3"), each made by tools/make_readme_icons.py
sys.path.insert(0, str(ROOT / "tools"))
import make_readme_icons  # noqa: E402
for name in make_readme_icons.BUTTONS:
    assert f'<img src="readme-images/icons/{name}.png"' in text and (ROOT / f"readme-images/icons/{name}.png").exists(), f"icon {name}"
table = text[text.index("## Functions at a glance"):text.index("Which model offers which function")]
for name in make_readme_icons.FUNCTIONS:
    assert f'icons/{name}.png' in table, f"function icon missing in the Functions table: {name}"
assert text.count('icons/gear.png') >= 4, "gear icon in install step 4 and the update section"

print("ALL OK (readme links)")
sys.exit(0)
