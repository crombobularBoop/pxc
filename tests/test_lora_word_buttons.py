# tags: window, prompt
"""LoRA Manager trigger words (docs/plan/lora-manager.md; user 3.12.: "Dropdown je LoRA", until then buttons under the row):
a tag icon in the LoRA row only when there are words; a click opens a list under the row with every word whole (a sentence
wraps), a click adds it at the end of the prompt (", " between, never twice) and closes the list; "Add all" with several;
an unticked row greys the icon; a half-typed name asks nothing; the request runs in the background; the setting "Add trigger
words when a LoRA is picked" adds them by itself after a pick from the list. Also the fold-out "Custom LoRAs" (user 3.12.):
its own row above the Advanced settings, opened on its own, "N on" while closed, "Add" opens it. Hidden Tk window, a stand-in
for ComfyUI.lora_trigger_words (no server).

    python tests/test_lora_word_buttons.py
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-lm2-")
sys.path.insert(0, str(ROOT))

try:
    import tkinter
    tkinter.Tk().destroy()
except Exception as e:
    print(f"SKIPPED (no Tk window: {e})")
    sys.exit(0)

from pccomfy import config as cfgmod, gui, gui_lora  # noqa: E402

WORDS = {"qwen\\style_a.safetensors": ["ohwx style", "film look"], "qwen\\plain.safetensors": []}
asked: list = []
threads: list = []


def fake_words(name):
    asked.append(name)
    threads.append(threading.current_thread() is threading.main_thread())
    return list(WORDS.get(name, []))


def settle(app, seconds=1.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.root.update()
        time.sleep(0.02)


def prompt(app):
    return app.t_prompt.get("1.0", "end-1c")


def set_prompt(app, text):
    app.t_prompt.configure(state="normal")
    app.t_prompt.delete("1.0", "end")
    app.t_prompt.insert("1.0", text)


def click(lb):
    lb.event_generate("<ButtonRelease-1>")


def texts(rec):
    return [lb.cget("text") for lb in rec["word_btns"]]


def main():
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    app.comfy.lora_trigger_words = fake_words
    app.all_loras = list(WORDS)
    settle(app)                     # the start finishes first (its model switch builds the rows again)
    app._set_loras([])

    # the fold-out: its own row directly above the Advanced settings, closed at first, opened on its own
    sl = app.f_lora.master.pack_slaves()
    assert sl.index(app.f_lora) + 1 == sl.index(app.f_adv), "Custom LoRAs directly above Advanced settings"
    assert app.f_xl.master is app.f_lora and not app.f_xl.winfo_manager() and not app.v_lora_open.get()
    assert str(app.btn_lora.cget("text")) == "Custom LoRAs"
    app._add_lora_clicked()                       # "Add" opens it and adds a row
    assert app.v_lora_open.get() and app.f_xl.winfo_manager() == "pack" and len(app.lora_rows) == 1
    assert not app.v_adv_open.get(), "the Advanced settings stay as they were"
    app._set_loras([])

    # a LoRA with words: the tag icon shows, asked once and not in the window's thread; nothing under the row yet
    app._add_lora_row("qwen\\style_a.safetensors", 0.8)
    settle(app)
    rec = app.lora_rows[-1]
    assert rec["tag"].winfo_manager() == "grid" and rec["words"] is None and rec["word_list"] == ["ohwx style", "film look"]
    assert asked == ["qwen\\style_a.safetensors"] and threads == [False], (asked, threads)
    assert int(rec["tag"].grid_info()["row"]) == 0, "in the LoRA row, no extra height"
    assert gui_lora.LORA_WORD_TIP == "Trigger word from LoRA Manager. Click to add it to the prompt."

    # closed, the head row says how many LoRAs are on (the fold was closed by the empty list: open it first, user 3.12.)
    app._toggle_loras()
    assert app.v_lora_open.get()
    app._toggle_loras()
    assert str(app.lbl_lora_count.cget("text")) == "1 on"
    app._toggle_loras()
    assert str(app.lbl_lora_count.cget("text")) == ""

    # the list: "Add all" first, then every word; a click adds and closes
    app._lora_words_toggle(rec)
    assert rec["words"] is not None and texts(rec) == ["Add all", "ohwx style", "film look"], texts(rec)
    set_prompt(app, "a cat on a sofa  ")
    click(rec["word_btns"][1])
    assert prompt(app) == "a cat on a sofa, ohwx style", prompt(app)
    assert rec["words"] is None, "a pick closes the list"
    app._lora_words_open(rec)
    click(rec["word_btns"][1])
    assert prompt(app) == "a cat on a sofa, ohwx style", "never twice"
    set_prompt(app, "Film Look,")
    app._lora_words_open(rec)
    click(rec["word_btns"][0])                       # Add all
    assert prompt(app) == "Film Look, ohwx style", prompt(app)
    set_prompt(app, "filmy looks")                   # part of a word is not the word
    app._lora_words_open(rec)
    click(rec["word_btns"][2])
    assert prompt(app) == "filmy looks, film look", prompt(app)
    app.t_prompt.configure(state="disabled")         # a locked prompt field is not changed
    app._lora_word_add("ohwx style")
    app.t_prompt.configure(state="normal")
    assert prompt(app) == "filmy looks, film look"

    # the tick: unticked greys the icon and closes the list, ticked again it works
    app._lora_words_open(rec)
    rec["on"].set(False)
    app._lora_on_changed(rec)
    assert str(rec["tag"].cget("state")) == "disabled" and rec["words"] is None
    rec["on"].set(True)
    app._lora_on_changed(rec)
    assert str(rec["tag"].cget("state")) == "normal"

    # typing a search asks nothing and the icon goes; a LoRA without words shows no icon
    n = len(asked)
    rec["name"].set("styl")
    settle(app)
    assert len(asked) == n and not rec["tag"].winfo_manager() and rec["word_list"] == []
    rec["name"].set("qwen\\plain.safetensors")
    settle(app)
    assert asked[-1] == "qwen\\plain.safetensors" and not rec["tag"].winfo_manager()

    # one word: no "Add all"; a whole sentence is one entry, wrapped, not cut
    sentence = ("Relight <ref_image_0>: change the lighting to strong golden sunset sunlight shining from the right side. "
                "Keep the subject, framing, composition, and all details unchanged.")
    WORDS["one.safetensors"] = [sentence]
    rec["name"].set("one.safetensors")
    settle(app)
    app._lora_words_open(rec)
    assert texts(rec) == [sentence] and int(rec["word_btns"][0].cget("wraplength")) > 0
    app._lora_words_hide(rec)

    # removing the row while its request runs: no error, nothing shown
    app._add_lora_row("qwen\\style_a.safetensors", 1.0)
    app._remove_lora_row(app.lora_rows[-1])
    settle(app)
    assert len(app.lora_rows) == 1

    # the list read again (start, Refresh): a row whose words were not known asks now
    app._set_loras([["sub/late.safetensors", 1.0]])
    WORDS["sub/late.safetensors"] = ["late word"]
    settle(app)
    rec = app.lora_rows[-1]
    assert rec["word_list"] == ["late word"]

    # the setting "Add trigger words when a LoRA is picked": off = nothing by itself; on = a pick from the list adds them
    WORDS["auto.safetensors"] = ["auto one", "auto two"]
    app.all_loras = list(WORDS)
    set_prompt(app, "a dog")
    cfgmod.set_setting(gui_lora.LORA_WORDS_AUTO, None)
    rec["auto_add"] = True
    rec["name"].set("auto.safetensors")
    settle(app)
    assert prompt(app) == "a dog"
    cfgmod.set_setting(gui_lora.LORA_WORDS_AUTO, True)
    rec["name"].set("")
    settle(app)
    app._lora_show(rec, "auto")
    rec["list"].selection_set(0)
    app._lora_pick(rec)
    settle(app)
    assert prompt(app) == "a dog, auto one, auto two", prompt(app)
    # G42 (window test 8.12.): the name field takes the focus before the list goes (destroying the focused list gave the
    # focus to the window); the row is barely higher than its name field (the full-size chevron made it 41 px for 29)
    import inspect
    pick = inspect.getsource(app._lora_pick)
    assert pick.index("self._lora_search_ready(rec)") < pick.index("self._lora_hide(rec)")
    assert gui_lora.LORA_REFOCUS_MS > 0 and gui_lora.LORA_ICON_SCALE < 1
    app.root.update_idletasks()
    for k in ("btn", "tag"):
        assert str(rec[k].cget("style")) == "LoraIcon.TButton", k
    assert rec["frame"].winfo_reqheight() <= rec["entry"].winfo_reqheight() + 3, (rec["frame"].winfo_reqheight(), rec["entry"].winfo_reqheight())
    app._set_loras([["auto.safetensors", 1.0]])     # a restored row (start, model switch) adds nothing
    set_prompt(app, "")
    settle(app)
    assert prompt(app) == ""
    cfgmod.set_setting(gui_lora.LORA_WORDS_AUTO, None)

    # G43 (window test 7.12.): "Add all" of cyborg_style_xl ("cyborg style", "cyborg", "android") added only two; a longer
    # trigger word of the same LoRA in the prompt does not hold back a shorter one inside it, the user's own text does
    WORDS["cyborg_style_xl-off.safetensors"] = ["cyborg style", "cyborg", "android"]
    rec = app.lora_rows[-1]
    rec["name"].set("cyborg_style_xl-off.safetensors")
    settle(app)
    assert rec["word_list"] == ["cyborg style", "cyborg", "android"], rec["word_list"]
    set_prompt(app, "a portrait")
    app._lora_words_open(rec)
    click(rec["word_btns"][0])                       # Add all
    assert prompt(app) == "a portrait, cyborg style, cyborg, android", prompt(app)
    app._lora_words_open(rec)
    click(rec["word_btns"][0])                       # again: nothing twice
    assert prompt(app) == "a portrait, cyborg style, cyborg, android", prompt(app)
    set_prompt(app, "Cyborg Style")
    app._lora_words_open(rec)
    click(rec["word_btns"][2])                       # one click on "cyborg" after "cyborg style"
    assert prompt(app) == "Cyborg Style, cyborg", prompt(app)
    set_prompt(app, "a cyborg woman")                # the user's own word counts
    app._lora_words_open(rec)
    click(rec["word_btns"][0])
    assert prompt(app) == "a cyborg woman, cyborg style, android", prompt(app)
    pres = gui_lora.lora_word_present
    mva = ["<mva> front view, eye-level shot", "<mva> back view, eye-level shot"]
    assert not pres(mva[0], mva[1], mva) and pres(mva[0], mva[0], mva)      # words with a comma inside
    assert pres("x", " ") and not pres("", "a")

    # at most LORA_WORDS_MAX words
    WORDS["many.safetensors"] = [f"word number {i}" for i in range(60)]
    rec = app.lora_rows[-1]
    rec["name"].set("many.safetensors")
    settle(app)
    assert len(rec["word_list"]) == gui_lora.LORA_WORDS_MAX

    app.root.destroy()
    print("test_lora_word_buttons: OK")


if __name__ == "__main__":
    main()
