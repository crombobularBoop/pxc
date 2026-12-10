# tags: save, window
"""Save output images and loading settings from a picture (user 4.12., docs/plan/ausgabe-speichern.md):

- the settings of a run go into the saved file (PNG text chunk, JPG/WebP EXIF) and come back out (imagemeta.py);
- the file name knows {model}, an automatic save ends in "-pxc";
- the switch "Save every image from these modes automatically" covers only Text to image and Layout to image: the window
  sends Request.autosave only then, and the bridge writes every result with its own seed;
- "Set to ComfyUI output folder" points the save folder at ComfyUI's "output";
- a dropped or picked picture: "Load only the prompt" or "Load all settings" (model, function, its seed; Layout to image
  also its boxes); a picture without PxC data only gets a note.
Hidden real Tk window for the window part; PhotoCraft and ComfyUI are faked.

    python tests/test_save_output.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-saveout-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image  # noqa: E402

from pccomfy import config as cfgmod, imagemeta, savefile, workflows  # noqa: E402


def meta_checks(tmp: Path):
    data = imagemeta.make(model="flux3", model_label="Flux 3", function="txt2img",
                          settings={"prompt": "a red barn", "steps": 4, "mode": "txt2img"}, llm="", seed=77)
    assert data["pxc"] == 1 and data["settings"]["seed"] == 77 and "layout" not in data
    img = Image.new("RGB", (40, 30), (10, 120, 200))
    for fmt in ("png", "jpg", "webp"):
        st = savefile.SaveSettings(tmp / fmt, fmt, "{model}-{function}-{seed}")
        path = savefile.save_image(img, settings=st, function="text2img", seed=77, model="Flux 3", meta=data,
                                   suffix=savefile.AUTO_SUFFIX)
        assert path.name == f"Flux3-text2img-77-pxc.{fmt}", path.name
        back = imagemeta.read(path)
        assert back == data, (fmt, back)
        assert imagemeta.prompt_of(back) == "a red barn"
        with Image.open(path) as im:
            assert im.size == (40, 30)
    # a picture without PxC data, a broken file, not a picture
    plain = tmp / "plain.png"
    img.save(plain)
    assert imagemeta.read(plain) is None
    (tmp / "junk.png").write_bytes(b"not a picture")
    assert imagemeta.read(tmp / "junk.png") is None and imagemeta.read(tmp / "missing.png") is None
    # the writer's text wins over the typed one
    assert imagemeta.prompt_of({"llm": "written", "settings": {"prompt": "typed"}}) == "written"
    # {model} in the patterns, the default carries model and function (user 4.12.)
    assert "model" in savefile.PLACEHOLDERS and "{model}" in savefile.DEFAULT_PATTERN and "{function}" in savefile.DEFAULT_PATTERN
    assert savefile.model_label("Qwen Image 2.1") == "QwenImage2.1"
    assert savefile.AUTO_MODES == ("txt2img", "layout") and savefile.AUTO_SUFFIX == "-pxc"
    assert not savefile.auto_on()
    savefile.set_auto(True)
    assert savefile.auto_on()
    savefile.set_auto(False)
    assert not savefile.auto_on() and cfgmod.get_setting(savefile.SAVE_AUTO_KEY) is None


def bridge_checks(tmp: Path):
    import test_reference_mode as T
    from pccomfy.bridge import Request
    cfgmod.set_setting(savefile.SAVE_FOLDER_KEY, str(tmp / "auto"))
    cfgmod.set_setting(savefile.SAVE_PATTERN_KEY, "{model}-{function}-{seed}")
    try:
        wf = ROOT / "workflows" / "flux3-klein-t2i.json"
        meta = imagemeta.make(model="flux3", model_label="Flux 3", function="txt2img", settings={"prompt": "a cat"})
        for auto, n in ((None, 0), (meta, 1)):
            pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False, layers=1)
            b.comfy = T.FakeComfy()
            req = Request(mode="txt2img", workflow=str(wf), preset="X", run_no=1, autosave=auto)
            req.params = workflows.GenParams(prompt="a cat", seed=5)
            b.run(req)
            saved = [Path(x) for x in getattr(b, "autosaved", [])]
            assert len(saved) == n, saved
        # ×n of Text to image is one latent batch: every picture keeps the run's seed and "variants", so "All settings"
        # brings the whole batch back
        assert [imagemeta.read(p)["settings"]["seed"] for p in saved] == [5]
        assert all(p.name.endswith("-pxc.png") and p.name.startswith("Flux3-text2img-") for p in saved), saved
        assert all(imagemeta.read(p)["settings"]["prompt"] == "a cat" for p in saved)
    finally:
        cfgmod.set_setting(savefile.SAVE_FOLDER_KEY, None)
        cfgmod.set_setting(savefile.SAVE_PATTERN_KEY, None)


def window_checks(tmp: Path):
    try:
        import tkinter
        from tkinter import ttk
        tkinter.Tk().destroy()
    except Exception as e:
        print(f"window part SKIPPED (no Tk window: {e})")
        return
    from pccomfy import gui, popmenu
    popmenu.CLOSE_ON_FOCUS_LOSS = False
    gui.winlink.available = lambda: False
    gui.App.refresh = lambda self: None
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    cfgmod.save_state({**cfgmod.load_state(), "mode": "txt2img"})     # a start on Text to Image: no reference box is built
    app = gui.App(cfg)
    app.root.withdraw()
    try:                # user 10.12.: the window took no drop when PxC started on Text to Image (set up only with the slots)
        import tkinterdnd2  # noqa: F401
        assert app.v_mode.get() != "txt2img" or getattr(app, "f_refs", None) is None, "the box was built after all"
        assert app._meta_dnd is True, "a start on Text to Image is a drop target too"
    except ImportError:
        pass
    import shutil
    from pccomfy import models
    wfdir = Path(app.workflows_dir)                 # the models need their graphs in the workflows folder
    wfdir.mkdir(parents=True, exist_ok=True)
    names = sorted({w for m in models.MODELS for w in m.workflows()})
    for f in names:
        if (ROOT / "workflows" / f).resolve() != (wfdir / f).resolve():
            shutil.copy(ROOT / "workflows" / f, wfdir / f)
    app.cb_workflow["values"] = [gui.BUILTIN] + names
    app.root.update_idletasks()
    try:
        # ---- the settings section: the switch and the ComfyUI button ----
        frame = ttk.Frame(app.root)
        app._save_image_row(frame)
        assert app.cb_save_auto.cget("text") == gui.SAVE_AUTO_LABEL and not app.v_save_auto.get()
        assert app.b_save_comfy.cget("text") == "Set to ComfyUI output folder"
        app.cb_save_auto.invoke()
        assert savefile.auto_on()
        comfy_models = tmp / "ComfyUI" / "models"
        app._models_dir_now = lambda ask: comfy_models
        app.b_save_comfy.invoke()
        assert savefile.load_settings().folder == tmp / "ComfyUI" / "output"
        assert app.lbl_save_folder.cget("text") == str(tmp / "ComfyUI" / "output")
        app._models_dir_now = lambda ask: None
        app.b_save_comfy.invoke()
        assert "not known" in app.status.cget("text") if hasattr(app, "status") else True

        # ---- Request.autosave only for Text to image and Layout to image ----
        app.v_model.set("flux3")
        app._on_model()
        for mode, wanted in (("txt2img", True), ("edit", False), ("upscale", False), ("layout", True)):
            app.v_mode.set(mode)
            app._on_mode()
            meta = app._autosave_meta()
            assert bool(meta) == wanted, (mode, meta)
            if meta:
                assert meta["model"] == "flux3" and meta["model_label"] == "Flux 3" and meta["function"] == mode
                assert ("layout" in meta) == (mode == "layout"), meta
        savefile.set_auto(False)
        app.v_mode.set("txt2img")
        app._on_mode()
        assert app._autosave_meta() is None

        # ---- the ⋯ menu row ----
        shown = []
        real_popup = popmenu.PopMenu.tk_popup
        popmenu.PopMenu.tk_popup = lambda self, *a, **k: shown.append(self)
        try:
            app._footer_menu()
            assert "Load from image…" in [e["label"] for e in shown[-1].entries], shown[-1].entries

            # ---- a drop on the window reaches PxC (G37, window test 7.12.: a plain tk.Tk root has no tkinterdnd2
            # methods, the registration failed silently and no drop arrived) ----
            try:
                import tkinterdnd2  # noqa: F401
                dnd = True
            except ImportError:
                dnd = False
            if dnd:
                assert app._meta_dnd is True, "the window is a drop target"
                dropped = []
                real_load = app.load_from_image
                app.load_from_image = lambda path, at=None: dropped.append(Path(path))
                try:
                    ev = type("E", (), {"data": "{C:/a b/pic one.png} C:/x.png", "x_root": 5, "y_root": 6, "action": "copy"})()
                    assert app._meta_on_drop(ev) == "copy"
                    app.root.update()
                    assert dropped == [Path("C:/a b/pic one.png")], dropped
                    # G37 (9.12.): data/exchange/dnd.log says the window is a drop target and logs what reaches it
                    log = (cfgmod.EXCHANGE_DIR / "dnd.log").read_text(encoding="utf-8")
                    assert "window drop target: on" in log and "drop over" in log and "pic one.png" in log, log
                finally:
                    app.load_from_image = real_load

            # ---- a picture without PxC data: a note, no window ----
            plain = tmp / "plain.png"
            Image.new("RGB", (8, 8)).save(plain)
            app.load_from_image(plain, at=(10, 10))
            assert getattr(app, "_load_win", None) is None

            # ---- a PxC picture: the two choices ----
            layout = {"boxes": [{"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3, "text": "a dog"}]}
            data = imagemeta.make(model="flux3", model_label="Flux 3", function="layout",
                                  settings=dict(app._collect(), mode="layout", prompt="a park", steps=7), seed=4242,
                                  layout=layout)
            st = savefile.SaveSettings(tmp / "drop", "png", "{seed}")
            pic = savefile.save_image(Image.new("RGB", (8, 8)), settings=st, seed=4242, meta=data)
            app.v_model.set("qwen")
            app._on_model()
            app.v_mode.set("txt2img")
            app._on_mode()
            app.t_prompt.delete("1.0", "end")
            app.t_prompt.insert("1.0", "old text")
            # the small window "Load settings" (G37): a PxC window docked at the top beside PxC, not a menu at the mouse
            n = len(shown)
            app.load_from_image(pic, at=(10, 10))
            win = app._load_win
            assert len(shown) == n and app._alive(win) and win in app._small_windows()
            assert gui.LOAD_IMAGE_TITLE == "Load settings" and win._pcc_head.cget("text") == "Load settings"
            assert [app.b_load_prompt.cget("text"), app.b_load_all.cget("text")] == [gui.LOAD_IMAGE_PROMPT, gui.LOAD_IMAGE_ALL]
            assert str(app.b_load_all.cget("state")) == "normal"
            app.load_from_image(pic)                   # a second drop: still one window
            assert not app._alive(win) and app._alive(app._load_win)
            win = app._load_win
            win._pcc_close.invoke()                    # ✕ (and Escape, bound by _small_window) closes it, nothing is loaded
            assert not app._alive(win) and app._load_win is None
            assert app.t_prompt.get("1.0", "end").strip() == "old text"
            # only the prompt: the rest stays
            app.load_from_image(pic)
            app.b_load_prompt.invoke()
            assert app._load_win is None
            assert app.t_prompt.get("1.0", "end").strip() == "a park"
            assert app.v_model.get() == "qwen" and app.v_mode.get() == "txt2img"
            # all settings: model, function, its seed, the boxes
            app.load_from_image(pic)
            app.b_load_all.invoke()
            assert app.v_model.get() == "flux3" and app.v_mode.get() == "layout", (app.v_model.get(), app.v_mode.get())
            assert int(app.v_seed.get()) == 4242 and int(app.v_steps.get()) == 7
            assert app._layout_get()["boxes"] and app._layout_get()["boxes"][0]["text"] == "a dog", app._layout_get()
            assert app._alive(app._layout_win), "the Layout window opens with the boxes (user 9.12.)"
            app.load_from_image(pic)                   # again while it is open: it stays one window
            win = app._layout_win
            app.b_load_all.invoke()
            assert app._layout_win is win and app._alive(win)
            app._ly_close()
        finally:
            popmenu.PopMenu.tk_popup = real_popup
    finally:
        app.root.destroy()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="saveout-"))
    meta_checks(tmp)
    bridge_checks(tmp)
    window_checks(tmp)
    print("ALL OK (save output images)")


if __name__ == "__main__":
    main()
