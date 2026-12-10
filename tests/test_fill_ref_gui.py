# tags: fill, multiedit, window, qwen, fibo, flux3
"""Fill Selection with a reference image in the window (FR1, user 7.12.; stubbed Tk): one slot under the prompt for Qwen,
none for Fibo; with an image the placeholder names the tag and Generate waits for a prompt ("Add a prompt first"); the
request carries the image. FR3: the flask (experimental) right of "Reference images" only with Flux 3 and an image in the
slot; FR4: no tab list under Fill.

    python tests/test_fill_ref_gui.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)
from PIL import Image  # noqa: E402

gui, cfgmod = t.gui, t.cfgmod
from pccomfy import models, refslots  # noqa: E402


def main():
    import shutil
    app = gui.App(cfgmod.load())
    wfdir = Path(app.workflows_dir)
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in gui.models.MODELS for w in m.workflows()})
    for f in names:
        shutil.copy(t.ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names

    def pick(model, mode):
        app.v_model.set(model)
        app.v_mode.set(mode)
        app._on_model()

    pick("qwen", "inpaint")
    assert app._fill_ref() and app.f_refs is not None and app.refslots.max_refs == 1
    # user 8.12.: the heading says the image may be left out
    assert app.lbl_refs["text"] == "Reference images (optional, max: 1)" == refslots.FILL_REF_HEAD.format(n=1), app.lbl_refs["text"]
    assert app._request().refs == []                       # no image: Fill as before
    # user 8.12.: a fold like "Advanced settings", closed at first; a click opens and closes it; closed with an image the
    # head says "1 image"; a new image opens it; the state is saved for the next start
    assert not app.v_fill_refs_open.get() and app.btn_refs_fold["text"] == app.lbl_refs["text"]
    assert app.lbl_refs_count["text"] == ""
    app._refs_fold_toggle()
    assert app.v_fill_refs_open.get()
    app._refs_fold_toggle()
    assert not app.v_fill_refs_open.get()
    app.refslots.items.append(refslots.RefImage(Image.new("RGB", (64, 64), (0, 0, 200)), "x.png"))
    app._refs_redraw()
    assert app.v_fill_refs_open.get(), "a new image opens the fold"
    app._refs_fold_toggle()
    assert app.lbl_refs_count["text"] == refslots.FILL_REF_COUNT == "1 image"
    app._refs_redraw()
    assert not app.v_fill_refs_open.get(), "the same image again does not open it"
    app.refslots.items.clear()
    app._refs_redraw()
    assert app.lbl_refs_count["text"] == ""
    import inspect
    from pccomfy import gui_state
    assert '"fill_refs_open"' in inspect.getsource(gui_state)
    app.t_prompt.delete("1.0", "end")
    app._prompt_placeholder()
    assert app._ph.cget("text") == models.FILL_EMPTY_PLACEHOLDER     # without an image the placeholder stays

    app.refslots.items.append(refslots.RefImage(Image.new("RGB", (64, 64), (200, 30, 30)), "cup.png"))
    assert app._fill_ref_image() and app._fill_ref_waiting()
    app._prompt_placeholder()
    assert "<image2>" in app._ph.cget("text") and "type @" in app._ph.cget("text"), app._ph.cget("text")
    app.b_go.configure(text="Generate", state="normal")
    app._fill_ref_go()
    assert app.b_go.cget("text") == models.FILL_REF_NEED_PROMPT and str(app.b_go.cget("state")) == "disabled"
    msgs = []
    app._status = lambda text, **k: msgs.append(text)
    app.generate()
    assert msgs and msgs[-1] == models.FILL_REF_NEED_PROMPT            # no run without words

    app.t_prompt.insert("1.0", "place the cup from <image2> on the table")
    assert not app._fill_ref_waiting()
    app._fill_ref_go()
    assert app.b_go.cget("text") == "Generate" and str(app.b_go.cget("state")) == "normal"
    req = app._request()
    assert req.mode == "inpaint" and len(req.refs) == 1 and req.tag_style == "<image{n}>"
    app._refs_redraw()
    assert not app.lbl_refs_flask and app.tt_refs.text == ""          # Qwen with an image: no flask (user 7.12., Flux 3 only)

    # Flux 3 (FR3): the flask only once an image is in the slot (user 5.12.: not already when Fill is chosen)
    app.refslots.items.clear()
    pick("flux3", "inpaint")
    assert app._fill_ref() and not app.lbl_refs_flask and app.tt_refs.text == ""
    assert not app.f_edtabs.winfo_manager() if getattr(app, "f_edtabs", None) is not None else True    # FR4: no list under Fill
    app.refslots.items.append(refslots.RefImage(Image.new("RGB", (64, 64), (200, 30, 30)), "cup.png"))
    app._refs_redraw()
    assert app.lbl_refs_flask and app.tt_refs.text == models.FILL_REF_FLASK_TIP
    # FR5: with an image Fill stays what it was for the queue and Batch (it needs the selection of the moment)
    assert app._queue_refusal() == gui.QUEUE_LOCKED.format(fn=gui.FN_NAMES.get("inpaint", "inpaint")), app._queue_refusal()
    from pccomfy.gui_batch import BATCH_ONLY
    assert app._batch_refusal() == BATCH_ONLY, app._batch_refusal()
    app.refslots.items.clear()
    app._refs_redraw()
    assert not app.lbl_refs_flask and app.tt_refs.text == ""          # the image gone: the flask goes too

    pick("fibo", "inpaint")
    assert not app._fill_ref() and app._request().refs == []           # Fibo: no slot (user 7.12., F3 A)
    print("OK test_fill_ref_gui")


if __name__ == "__main__":
    main()
