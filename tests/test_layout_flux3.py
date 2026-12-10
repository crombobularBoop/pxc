# tags: t2i, flux3, window, workflows
"""Layout to Image with Flux 3 Klein (LB2b, user 3.12.: "A bauen"; docs/plan/layout-boxen.md, probe
tests/live_layout_flux3_probe.py variant A): the boxes as the KJNodes FLUX.3 builder reads them (an own BFL-style id per
box, a text box's words in quotes in its description, no types, tags or colours), the graph (the builder goes in front of
the text encoder of flux3-klein-t2i.json, the writer is off, nothing else changes; without boxes Text to image stays as it
is), the function and its node (an older KJNodes greys only it), and the window with Flux 3 (Character grey, no Enhance
row, the request carries the boxes and the FLUX.3 builder).

    python tests/test_layout_flux3.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (the Tk stub, before pccomfy)
from pccomfy import config as cfgmod, gui_layout, inventory, layout as lay, manifest, models, workflows  # noqa: E402

gui = t.gui
ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / "workflows" / "flux3-klein-t2i.json"
# KJNodes Flux3PromptBuilderKJ (flux3_nodes.py) as the probe sends it: no image, references, import_caption or bboxes
BUILDER_INPUTS = {"width", "height", "prompt", "elements_data", "bg_brightness", "import_mode"}


def pxc_box(x, y, w, h, kind, desc, text=""):
    return {**lay.new_box(x, y, w, h, kind), "desc": desc, "text": text}


# the probe's poster in the window's own format: a text box keeps its words in the Text field
POSTER = {"meta": "", "boxes": [
    pxc_box(0.0, 0.0, 1.0, 0.66, "object", "sunset sky over a calm sea, flat graphic bands of orange, pink and deep blue"),
    pxc_box(0.6, 0.22, 0.2, 0.44, "object", "white lighthouse with red stripes, flat graphic style"),
    pxc_box(0.08, 0.72, 0.84, 0.12, "text", "big bold serif title in warm cream letters", "PORTO AZZURRO"),
    pxc_box(0.3, 0.86, 0.4, 0.06, "text", "small thin serif subtitle in cream letters", "SUMMER 1962")]}


def box_checks():
    boxes = lay.flux3_boxes(POSTER)
    # the ids of the probe (BFL style: class noun + index, text blocks En_Text_n)
    assert [b["id"] for b in boxes] == ["sky_1", "lighthouse_1", "En_Text_1", "En_Text_2"], boxes
    assert boxes[2]["desc"] == 'big bold serif title in warm cream letters reading "PORTO AZZURRO"'
    assert boxes[0]["desc"] == POSTER["boxes"][0]["desc"]
    assert all(set(b) == {"x", "y", "w", "h", "id", "desc", "view"} and b["view"] == 0 for b in boxes)
    assert (boxes[1]["x"], boxes[1]["w"]) == (0.6, 0.2)
    # the other probe ids from the same rule
    for desc, want in (("glossy amber glass dropper bottle with a black dropper cap", "bottle"),
                       ("polished white marble table top with soft grey veins", "top"),
                       ("young woman with curly red hair in a green sweater, laughing, candid", "woman"),
                       ("older man with a grey beard in a blue shirt", "man"), ("fresh green eucalyptus leaves", "leaves"),
                       ("Café", "cafe"), ("", "obj"), ("on a table", "table"), ("12 34", "obj")):
        assert lay._id_noun(desc) == want, (desc, lay._id_noun(desc), want)
    # the same noun twice counts up; a character box is an object; words already quoted are not added again
    two = lay.flux3_boxes({"boxes": [pxc_box(0, 0, 0.5, 0.5, "character", "a red car"),
                                     pxc_box(0.5, 0.5, 0.5, 0.5, "object", "a blue car"),
                                     pxc_box(0.1, 0.1, 0.2, 0.2, "text", 'sign reading "OPEN"', "OPEN"),
                                     pxc_box(0.3, 0.3, 0.2, 0.2, "text", "", "SALE")]})
    assert [b["id"] for b in two] == ["car_1", "car_2", "En_Text_1", "En_Text_2"]
    assert two[2]["desc"] == 'sign reading "OPEN"' and two[3]["desc"] == 'text reading "SALE"'
    # every id is one the builder takes for a box (KJNodes ID_RE) and unique (the builder merges equal ids)
    import re
    ids = [b["id"] for b in lay.flux3_boxes(POSTER) + two]
    assert all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", i) for i in ids)
    assert len(set(b["id"] for b in two)) == len(two)
    assert json.loads(lay.flux3_elements(POSTER)) == boxes


def graph_checks():
    p = workflows.GenParams(prompt="Vintage travel poster.", width=1024, height=1536)
    tpl = workflows.load_template(str(WF))           # as the bridge turns the writer off
    tpl = workflows.bypass_prompt_writer(tpl, workflows.tagged_for_writer_off(tpl, p.prompt))
    plain, _ = workflows.apply_template(tpl, p, None, None, None, ref_first=False)
    assert plain["159"]["inputs"]["text"] == "Vintage travel poster."
    g = json.loads(json.dumps(plain))
    assert workflows.add_box_layout(g, POSTER, lay.FLUX3_BUILDER)
    new = [k for k in g if k not in plain]
    assert len(new) == 1 and g[new[0]]["class_type"] == "Flux3PromptBuilderKJ"
    node = g[new[0]]["inputs"]
    assert set(node) == BUILDER_INPUTS, set(node)
    assert (node["width"], node["height"], node["prompt"]) == (1024, 1536, "Vintage travel poster.")
    assert (node["bg_brightness"], node["import_mode"]) == (25, "when empty")
    assert json.loads(node["elements_data"]) == lay.flux3_boxes(POSTER)
    changed = [k for k in plain if g[k] != plain[k]]
    assert changed == ["159"] and g["159"]["inputs"]["text"] == [new[0], 0]       # only the encoder's text
    assert not any(n["class_type"] in ("TextGenerate", "Flux3BoxReconcileKJ") for n in g.values())    # writer off (A)
    # compact (Output ▾) changes nothing for Flux 3: the builder has no output format
    g2 = json.loads(json.dumps(plain))
    assert workflows.add_box_layout(g2, POSTER, lay.FLUX3_BUILDER, compact=False) and g2 == g
    # without boxes the bridge adds nothing: the Text to image graph of Flux 3 stays as it is ("perfect")
    assert "Flux3PromptBuilderKJ" not in json.dumps(plain)


def function_checks():
    spec, t2i = models.FLUX3.modes["layout"], models.FLUX3.modes["txt2img"]
    assert spec.run_as == "txt2img" and spec.workflow == t2i.workflow == "flux3-klein-t2i.json"
    assert spec.settings == t2i.settings and spec.settings["enhance"] is False and spec.prompt_tip == models.LAYOUT_TIP
    assert t2i.prompt_tip == models.T2I_TIP and t2i.run_as == ""                 # Text to image itself unchanged
    assert lay.BUILDERS["flux3"] == "Flux3PromptBuilderKJ" and lay.MODEL_TYPES["flux3"] == ("object", "text")
    assert manifest.mode_nodes("flux3", "layout") == ("Flux3PromptBuilderKJ",) and manifest.mode_alone("flux3", "layout")
    assert manifest.mode_nodes("flux3", "txt2img") == ()
    assert (manifest.node_pack("Flux3PromptBuilderKJ") or ("",))[0].startswith("ComfyUI-KJNodes")
    files = {k: [] for k in inventory.LIST_KINDS}
    inv = inventory.Inventory(files, set())          # the node is missing: only Layout to Image is grey (alone)
    assert inv.mode_status("flux3", "layout").nodes == ("Flux3PromptBuilderKJ",)
    assert inv.mode_status("flux3", "txt2img").nodes == ()


class FakeBridge:
    def canvas_size(self):
        return (1536, 1024)


def window_checks():
    import shutil
    wfdir = Path(cfgmod.WORKFLOWS_DIR)
    wfdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(WF, wfdir / WF.name)
    app = gui.App(cfgmod.load())
    app.cb_workflow["values"] = [gui.BUILTIN, WF.name]
    app._alive = lambda w: w is not None
    app._status = lambda msg, **k: None
    app.inv = None
    app.bridge = FakeBridge()
    app.v_model.set("flux3")
    app._on_model()
    app._pick_mode("layout")
    assert app.v_mode.get() == "layout" and app._run_mode() == "txt2img" and app._layout_reason() == ""
    assert app._layout_builder() == "Flux3PromptBuilderKJ"
    assert not app._llm_row_wanted()                 # no "Enhance my Prompt with LLM" row: the writer stays off
    app.v_enhance.set(True)                          # a tick left over from Text to image does not switch it on
    app._layout_set(json.loads(json.dumps(POSTER)))
    app.open_layout()
    app._ly_sel = 0
    app._ly_fill_fields()
    assert app.rb_ly_types["character"].cget("state") == "disabled"       # Flux 3 knows objects and texts only
    assert app.rb_ly_types["text"].cget("state") == "normal"
    req = app._request()
    assert req.mode == "txt2img" and req.enhance is False and req.layout_builder == "Flux3PromptBuilderKJ"
    assert [b["text"] for b in req.box_layout["boxes"]][2:] == ["PORTO AZZURRO", "SUMMER 1962"]
    app._pick_mode("txt2img")
    assert app._request().box_layout is None         # Text to image sends no boxes
    # an older KJNodes without the FLUX.3 builder: the button is grey and says why
    app._pick_mode("layout")
    app.inv = inventory.Inventory({k: [] for k in inventory.LIST_KINDS}, set())
    assert app._layout_reason() == gui_layout.LAYOUT_NO_NODE
    app._ly_close()


def main():
    box_checks()
    graph_checks()
    function_checks()
    window_checks()
    print("test_layout_flux3: ok")


if __name__ == "__main__":
    main()
