# tags: workflows, multiedit
"""Cut out (user 30.11.: one window with the tabs BiRefNet, RMBG-2.0, SAM 3, RMBG-3.0; before: the scissors' model menu of
6.11.): the workflows (RMBG-3.0 from the official template, its note and Hard edge), the soft masks of the background removers
on the picked area, the tabs' grey states; the edge colour clean-up (imaging.defringe); the manifest entry of
rmbg-2.0.safetensors. Against the fake PhotoCraft and ComfyUI and the Tk stub.

    python tests/test_cutout_menu.py
"""
import sys
import tempfile
from pathlib import Path
import os  # noqa: E402
# its own data folder before anything imports pccomfy (config reads PCCOMFY_HOME once): without it the window read the
# user's data/queue.json, and a batch waiting there for its dry run locked the worker (12.11.)
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-cutout_menu-")

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image  # noqa: E402
from pccomfy import bridge, imaging, manifest, workflows  # noqa: E402
import test_reference_mode as T  # noqa: E402


def links_ok(g):
    return all(str(v[0]) in g for n in g.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and v)


def workflow_checks():
    bi = workflows.load_template(workflows.BIREFNET_WORKFLOW)
    rm = workflows.load_template(workflows.RMBG2_WORKFLOW)
    assert links_ok(rm) and bridge.has_tag(rm, "image") and bridge.has_tag(rm, "output")
    assert {n["class_type"] for n in rm.values()} == {n["class_type"] for n in bi.values()}
    assert next(n for n in rm.values() if n["class_type"] == "LoadBackgroundRemovalModel")["inputs"]["bg_removal_name"] == "rmbg-2.0.safetensors"
    assert next(n for n in bi.values() if n["class_type"] == "LoadBackgroundRemovalModel")["inputs"]["bg_removal_name"] == "birefnet.safetensors"
    # the foreground mask is inverted before it becomes the alpha channel, as for BiRefNet
    inv = next(n for n in rm.values() if n["class_type"] == "InvertMask")
    assert rm[inv["inputs"]["mask"][0]]["class_type"] == "RemoveBackground"
    assert [m[0] for m in workflows.CUTOUT_MODELS] == ["birefnet", "rmbg2", "rmbg3"] and not hasattr(workflows, "CUTOUT_BOTH")
    assert [m[1] for m in workflows.CUTOUT_MODELS] == ["BiRefNet", "RMBG-2.0", "RMBG-3.0"]
    assert workflows.CUT_TABS == ("sam3", "birefnet", "rmbg2", "rmbg3")        # the order of the tabs (user 30.11. afternoon)
    assert workflows.CUT_START == "birefnet"
    assert set(workflows.CUTOUT_FILES) == {m[0] for m in workflows.CUTOUT_MODELS}
    # RMBG-3.0 (official template utility_rmbg3_remove_background, ComfyUI 0.46): core nodes only, the same output as BiRefNet
    r3 = workflows.load_template(workflows.RMBG3_WORKFLOW)
    assert links_ok(r3) and bridge.has_tag(r3, "image") and bridge.has_tag(r3, "output")
    nodes = workflows.cutout_nodes("rmbg3")
    assert "TextEncodeFibo2" in nodes and "TextGenerateV2" in nodes and "LoadBackgroundRemovalModel" not in nodes
    by = {n["class_type"]: n for n in r3.values()}
    assert by["UNETLoader"]["inputs"]["unet_name"] == "rmbg3_int8_convrot.safetensors"
    assert by["VAELoader"]["inputs"]["vae_name"] == "flux2-vae.safetensors"
    assert {n["inputs"]["clip_name"] for n in r3.values() if n["class_type"] == "CLIPLoader"} == {"qwen3vl_4b_int8_convrot.safetensors"}
    k = by["KSampler"]["inputs"]
    assert (k["steps"], k["cfg"], k["sampler_name"], k["scheduler"], k["seed"]) == (4, 1.0, "euler", "simple", 42)
    assert set(workflows.CUTOUT_FILES["rmbg3"]) == {by["UNETLoader"]["inputs"]["unet_name"], by["VAELoader"]["inputs"]["vae_name"],
                                                    "qwen3vl_4b_int8_convrot.safetensors"}
    out = next(n for n in r3.values() if (n.get("_meta") or {}).get("title") == "pc:output")
    assert r3[out["inputs"]["images"][0]]["class_type"] == "JoinImageWithAlpha"

    def titled(g, t):
        return next(n for n in g.values() if (n.get("_meta") or {}).get("title") == t)["inputs"]
    assert titled(r3, "rmbg3:writer")["switch"] is False and titled(r3, "rmbg3:hard")["switch"] is False      # the template's defaults
    assert "{a}" in next(n for n in r3.values() if n["class_type"] == "StringFormat")["inputs"]["f_string"]
    workflows.rmbg3_options(r3, "  glass   vase ", hard=True)
    assert titled(r3, "rmbg3:note")["value"] == "glass vase" and titled(r3, "rmbg3:writer")["switch"] is True
    assert titled(r3, "rmbg3:hard")["switch"] is True
    workflows.rmbg3_options(r3, " ", hard=False)        # an empty note: the fast way without the writer
    assert titled(r3, "rmbg3:writer")["switch"] is False and titled(r3, "rmbg3:hard")["switch"] is False
    try:
        workflows.cutout_model("sam3")
        raise SystemExit("an unknown model is an error")
    except ValueError:
        pass


def manifest_checks():
    f = manifest.FILES["rmbg-2.0.safetensors"]
    assert f.kind == "bg_removal" and f.size == 884878856 and len(f.sha256) == 64 and f.sha256.startswith("566ed80c")
    assert f.url.startswith("https://huggingface.co/") and f.url.endswith("RMBG-2.0/model.safetensors")
    assert "Bria" in f.note
    for m in workflows.CUTOUT_MODELS:      # every tab's file is a manifest file (RMBG-3.0 since 30.11.: PxC found it only then)
        assert all(f in manifest.FILES for f in workflows.CUTOUT_FILES[m[0]]), m[0]
    r3 = manifest.FILES["rmbg3_int8_convrot.safetensors"]
    assert r3.kind == "unet" and r3.size == 8408562474 and r3.sha256.startswith("bc29b9a8") and "RMBG-3.0-Comfy" in r3.url
    assert r3.name in manifest.TOOL_FILES       # listed on the gear's Additional page with its download
    for tab in manifest.TABS.values():
        spec = tab.modes.get("multi_edit")
        if spec is not None:
            assert "rmbg-2.0.safetensors" in spec.optional and "birefnet.safetensors" in spec.optional, tab


def defringe_checks():
    # a red subject on a white wall: the edge pixels are a mix of both, as a cut-out from a soft mask leaves them
    w, h = 80, 60
    alpha = np.zeros((h, w), np.float32)
    alpha[15:45, 20:60] = 1.0
    for d in range(1, 4):                                   # a soft edge three pixels wide on every side
        f = 1 - d / 4
        alpha[15 - d, 20:60] = alpha[44 + d, 20:60] = f
        alpha[15:45, 20 - d] = alpha[15:45, 59 + d] = f
    red, wall = np.array([200, 30, 30], np.float32), np.array([240, 240, 240], np.float32)
    rgb = alpha[..., None] * red + (1 - alpha[..., None]) * wall
    im = Image.fromarray(rgb.astype("uint8"), "RGB")
    im.putalpha(Image.fromarray((alpha * 255).astype("uint8")))
    out = imaging.defringe(im)
    assert out.mode == "RGBA" and out.size == im.size
    assert out.getchannel("A").tobytes() == im.getchannel("A").tobytes()          # alpha is never touched
    a_edge = (np.asarray(im.getchannel("A")) > 20) & (np.asarray(im.getchannel("A")) < 235)
    before = np.asarray(im.convert("RGB"), np.float32)[a_edge]
    after = np.asarray(out.convert("RGB"), np.float32)[a_edge]
    assert before[:, 1].mean() > 100 and after[:, 1].mean() < 45, (before[:, 1].mean(), after[:, 1].mean())   # the wall's light grey is gone
    assert np.abs(after - red).max() < 25                                          # the edge carries the subject's own colour
    core = np.asarray(im.getchannel("A")) == 255                                    # the inside keeps its pixels (not the 2 px next to the edge)
    inner = np.zeros_like(core)
    inner[20:40, 25:55] = True
    assert np.array_equal(np.asarray(out.convert("RGB"))[inner], np.asarray(im.convert("RGB"))[inner])
    on_black = Image.new("RGBA", im.size, (0, 0, 0, 255))
    on_black.alpha_composite(out)
    assert np.asarray(on_black.convert("RGB"))[a_edge][:, 1].mean() < 30            # no bright rim on black
    # nothing to do: not RGBA, empty, fully opaque, no sure inside
    rgb_only = Image.new("RGB", (10, 10), (1, 2, 3))
    assert imaging.defringe(rgb_only) is rgb_only
    empty = Image.new("RGBA", (10, 10), (9, 9, 9, 0))
    assert imaging.defringe(empty) is empty
    solid = Image.new("RGBA", (10, 10), (9, 9, 9, 255))
    assert imaging.defringe(solid) is solid
    faint = Image.new("RGBA", (10, 10), (9, 9, 9, 100))
    assert imaging.defringe(faint).tobytes() == faint.tobytes()
    # a big picture is worked on at a smaller size and comes back at its own size
    big = Image.new("RGBA", (3000, 2000), (240, 240, 240, 0))
    big.paste((200, 30, 30, 255), (800, 500, 2200, 1500))
    assert imaging.defringe(big).size == (3000, 2000)
    # the footer's cut-out and the slots' cut-out both clean the edge
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = T.FakeComfy()
    b.comfy.output_images = lambda hist, node_id=None: [im]
    got = b.remove_background(Image.new("RGB", im.size), crop=False)
    assert np.asarray(got.convert("RGB"))[a_edge][:, 1].mean() < 45


class ModelComfy(T.FakeComfy):
    """Gives each model's run its own result: the green of BiRefNet, the blue of RMBG-2.0 (told apart by the model file in the graph)."""
    def output_images(self, hist, node_id=None):
        g = self.graphs[-1]
        loader = next((n for n in g.values() if n["class_type"] == "LoadBackgroundRemovalModel"), None)
        name = loader["inputs"]["bg_removal_name"] if loader else "rmbg3"
        colour = {"birefnet.safetensors": (0, 255, 0, 255), "rmbg3": (255, 255, 0, 128)}.get(name, (0, 0, 255, 255))
        im = Image.new("RGBA", self.last_size, (255, 0, 0, 0))
        im.paste(colour, (10, 5, 25, 20))
        return [im]

    def upload_image(self, image, name):
        self.last_size = image.size
        return super().upload_image(image, name)


def bridge_checks():
    """Each background remover on the picked area: its soft mask at the area's full size, the right model in the graph;
    RMBG-3.0 with its note and Hard edge; the mask becomes a layer with a soft layer mask or a soft selection."""
    for key, label, file, _wf in workflows.CUTOUT_MODELS:
        pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
        b.comfy = ModelComfy()
        got = b.pick_open()
        m = b.pick_cutout(key, note="glass" if key == "rmbg3" else "", hard=(key == "rmbg3"))
        assert m.mode == "L" and m.size == (T.W, T.H), (key, m.size)
        assert m.getpixel((12, 8)) == (128 if key == "rmbg3" else 255) and m.getpixel((2, 2)) == 0, key
        g = b.comfy.graphs[-1]
        if key == "rmbg3":
            assert next(n for n in g.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"] == file
            sw = {n["_meta"]["title"]: n["inputs"] for n in g.values() if n["_meta"]["title"].startswith("rmbg3:")}
            assert sw["rmbg3:note"]["value"] == "glass" and sw["rmbg3:writer"]["switch"] and sw["rmbg3:hard"]["switch"]
        else:
            assert next(n for n in g.values() if n["class_type"] == "LoadBackgroundRemovalModel")["inputs"]["bg_removal_name"] == file
        assert got["image"].size == (T.W, T.H)
    # with a selection: the area is its rectangle with a margin (user 30.11.), the full-size crop goes to the model; the
    # layer is the visible picture with the soft mask at the area's place, the user's selection stays
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=True)
    b.comfy = ModelComfy()
    sel = pc.docs[0].sel.copy()
    before = pc.composite(pc.docs[0]).convert("RGB")
    got = b.pick_open()
    reg = got["region"]
    m = b.pick_cutout("rmbg3")
    assert b.comfy.last_size == (reg.w, reg.h) and m.size == (reg.w, reg.h)
    b.pick_layer(m, soft=True)
    d = pc.docs[0]
    top = d.layers[-1]
    assert top["name"] == "Picked object" and top["img"].convert("RGB").tobytes() == before.tobytes()
    assert top["mask"].getpixel((reg.x + 12, reg.y + 8)) == 128, "soft: the grey of the matte stays"
    assert top["mask"].getpixel((reg.x + 2, reg.y + 2)) == 0
    assert d.sel is not None and d.sel.tobytes() == sel.tobytes() and not d.channels
    # Use as selection with the soft mask
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = ModelComfy()
    b.pick_open()
    b.pick_use(b.pick_cutout("birefnet"), soft=True)
    assert pc.docs[0].sel.getbbox() == (10, 5, 25, 20)
    # an unknown model fails before anything is sent; no pick open fails too
    pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
    b.comfy = ModelComfy()
    b.pick_open()
    n = len(b.comfy.graphs)
    for bad in ("sam3", "both"):
        try:
            b.pick_cutout(bad)
            raise SystemExit("must fail")
        except (ValueError, bridge.BridgeError):
            pass
    assert len(b.comfy.graphs) == n
    b.pick_close()
    try:
        b.pick_cutout("birefnet")
        raise SystemExit("no pick open must fail")
    except bridge.BridgeError as e:
        assert "open Cut out again" in str(e)


def gui_checks():
    """The tabs' grey states (a missing file, RMBG-3.0 without ComfyUI 0.46, SAM 3 without its node), the button, a run."""
    import test_gui_presets as t  # noqa: E402
    gui = t.gui
    from pccomfy import gui_pick, sampick
    app = gui.App(t.cfgmod.load())
    assert app.b_cut.cget("command") == app.open_pick and "BiRefNet" in gui.CUTOUT_TIP and "RMBG-3.0" in gui.CUTOUT_TIP

    class Inv:
        def __init__(self, files, nodes=()):
            self.files, self.gone = set(files), set(nodes)

        def has(self, name):
            return name in self.files

        def missing_nodes(self, names):
            return [n for n in names if n in self.gone]

    every = {f for fs in workflows.CUTOUT_FILES.values() for f in fs} | {sampick.SAM3_FILE}
    app.inv = Inv(every)
    assert app._cut_tabs_ok() == ["sam3", "birefnet", "rmbg2", "rmbg3"]
    app.inv = Inv(every, nodes={"TextGenerateV2"})            # ComfyUI before 0.46: RMBG-3.0 grey with the reason
    assert app._cut_tab_reason("rmbg3") == gui_pick.RMBG3_NO_NODE and app._cut_tabs_ok() == ["sam3", "birefnet", "rmbg2"]
    app.inv = Inv(every - {"rmbg3_int8_convrot.safetensors"})
    assert "rmbg3_int8_convrot.safetensors" in app._cut_tab_reason("rmbg3")
    app.inv = Inv(every, nodes={sampick.SAM3_NODE})
    assert app._cut_tab_reason("sam3") == gui.PICK_NO_NODE
    app.inv = Inv({"rmbg-2.0.safetensors"})
    assert app._cut_tabs_ok() == ["rmbg2"]
    app._running = False
    app._update_cut_button()
    assert app.b_cut.cget("state") == "normal" and app.tt_cut.text == gui.CUTOUT_TIP
    # nothing there: grey, the tooltip says so, the click only says so
    app.inv = Inv(set())
    app._update_cut_button()
    assert app.b_cut.cget("state") == "disabled" and gui.CUTOUT_MISSING in app.tt_cut.text
    said = []
    real_status, app._status = app._status, lambda msg, **k: said.append(msg)
    app.open_pick()
    assert said == [gui.CUTOUT_MISSING] and getattr(app, "_pick_win", None) is None
    # during a run (or a queue job) no Cut out (user 23.11.): grey with the reason, a click opens nothing; the slot's
    # Cut out icon is grey too, "Undo cut" stays; after the run all is back
    app.inv = Inv(every)
    app._running = True
    app._go_stop(True)
    assert app.b_cut.cget("state") == "disabled" and gui.CUT_NOT_IN_RUN in app.tt_cut.text, app.tt_cut.text
    said.clear()
    app.open_pick()
    assert said == [gui.CUT_NOT_IN_RUN] and getattr(app, "_pick_win", None) is None
    app._status = real_status
    it = type("It", (), {"cut_out": False})()
    assert app._cut_slot_off(it) == gui.CUT_NOT_IN_RUN
    it.cut_out = True
    assert app._cut_slot_off(it) == "", "Undo cut stays clickable"
    app._running = False
    app._go_stop(False)
    assert app.b_cut.cget("state") == "normal" and app.tt_cut.text == gui.CUTOUT_TIP
    it.cut_out = False
    assert app._cut_slot_off(it) == ""
    real_busy, app._batch_busy = app._batch_busy, lambda: True        # a batch of the queue counts as a run
    try:
        app._go_stop(True)
        assert app.b_cut.cget("state") == "disabled" and app._cut_slot_off(it) == gui.CUT_NOT_IN_RUN
    finally:
        app._batch_busy = real_busy
        app._go_stop(False)
    assert app.b_cut.cget("state") == "normal"


def main():
    workflow_checks()
    manifest_checks()
    defringe_checks()
    bridge_checks()
    gui_checks()
    print("test_cutout_menu: ok")


if __name__ == "__main__":
    main()
