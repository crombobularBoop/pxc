"""Small PxC window (tkinter). Sits next to PhotoCraft: select in PhotoCraft, type the prompt here."""

from __future__ import annotations

import json
import os
import queue
import random
import re
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from . import config as cfgmod
from . import fonts, hostos, models, winlink
from .bridge import Bridge, BridgeError, Request, mask_is_used, prompt_phase_nodes
from .comfy import Cancelled, ComfyError, ComfyUI
from .photocraft import PhotoCraft, PhotoCraftError
from .refslots import REF_MAX_MP, REF_MP
from .workflows import _tags as workflows_tags
from .workflows import FLUX2_SCHEDULER, GenParams, has_upscale_slot, list_templates, load_template, bypass_lora, lora_strength, lora_switches, lora_tip, resolve, sampler_values, stage_info, stage_switches, writer_model, writer_name

FILL_CONTEXT = 0.2   # Context (margin) that Fill Selection starts with
NATIVE_MAX_MP = 8.0  # the most the "up to" box takes (user 8.12.: 8 MP, above 4 MP the tooltip warns, NATIVE_TIP_EXPERIMENTAL; was 4 MP since 4.11.)
NATIVE_MP_EDIT = 2.0   # the limit "Original size" starts with in the editing functions (user 4.11.; it only caps, it never enlarges)
NATIVE_MP_EXPAND = 1.0  # Expand starts lower until the 1 MP / 2 MP comparison is done (user 4.11.)


NATIVE_OFF_MODES = ("inpaint", "remove")   # "Original size" starts off here, on everywhere else (user 13.11., choice 1c after the
                                            # blind test: Edit a little better with it, large Fill selections better without)
REF_NATIVE_DEFAULT = False                  # "Send reference images in original size" starts off (user 13.11., choice 2b: no gain
                                            # in the blind test, slower, Fibo ran out of GPU memory with three slots)
NO_NATIVE_MODELS = ("flux3",)               # no "Original size" row, never sent (user 13.11., choice 1a: 3 and 4 MP not better,
                                            # only slower; its base 1536² = 2.36 MP is above the 2 MP start value anyway).
                                            # Text to image ("Canvas size") and Expand (fixed 2 MP) are not touched.
T2I_MODES = ("txt2img", "layout", "bbox_prompt")      # the window functions that make a new picture from text (Layout to Image: LB1)
NATIVE_KEEP_MODES = T2I_MODES + ("outpaint", "inpaint")   # Flux 3 Fill gets the row again, to test it (user 8.12., starts off)


def native_default(mode: str) -> bool:
    """Whether "Original size" is ticked when a function starts (its own value; a saved page replaces it)."""
    return mode not in NATIVE_OFF_MODES


# "Original size, up to": a lower top for a model that stops ComfyUI earlier, by the GPU's memory (user 8.12. late, choice C:
# Qwen Fill with 4 MP ended ComfyUI on 16 GB). model -> (GiB from which the higher top applies, top below, top from there on);
# Text to image keeps NATIVE_MAX_MP (part K decides it). Unknown memory takes the lower top.
NATIVE_MAX_BY_VRAM = {"qwen": (20.0, 4.0, 6.0)}


def native_max_mp(model: str, mode: str, vram_gb: "float | None") -> float:
    """The most the "up to" box takes for this model and function on this GPU."""
    rule = NATIVE_MAX_BY_VRAM.get(model)
    if rule is None or mode in T2I_MODES:
        return NATIVE_MAX_MP
    gib, low, high = rule
    return high if vram_gb is not None and vram_gb >= gib else low


def native_mp_default(mode: str) -> float:
    """The limit of "Original size" / "Use canvas size" a function starts with."""
    return NATIVE_MP if mode in T2I_MODES else NATIVE_MP_EXPAND if mode == "outpaint" else NATIVE_MP_EDIT


EXPAND_MP = 1.0                        # Expand has no "Original size" row any more: a fixed cap of 1 MP (user 13.11.)
EXPAND_MP_BY_MODEL = {"flux3": 2.0}    # ... except Flux 3 Expand: 2 MP


def expand_mp(model_key: str) -> float:
    """The fixed megapixel cap of Expand for a model (user 13.11., test with 3 MP photos); a saved value never counts."""
    return EXPAND_MP_BY_MODEL.get(model_key, EXPAND_MP)


NATIVE_MP = 4.0      # "Original size": the megapixels it sends at most (user 4.11.; each model gets its own value after the tests)
# the size rows of the Advanced settings, one build (user 29.11.: for what, Off, On, never enlarged, the cost; "Sinn erhalten")
NATIVE_LABEL = "Send canvas in original size, up to"     # was "Original size, up to" (user 29.11.: which picture, as the ref. row)
NATIVE_LABEL_SEL = "Send selection in original size, up to"   # Fill and Remove Selection send the area around the selection (user 8.12.)
NATIVE_SEL_MODES = ("inpaint", "remove")
NATIVE_TIP_WARN = "WARNING: This may need more time and VRAM; values that are too high could crash ComfyUI. "   # first (user 8.12.)
NATIVE_TIP = (NATIVE_TIP_WARN + "If set to On: your canvas goes to the model at up to this many megapixels, instead of the "
              "default of about 1 MP, which gives sharper results. A smaller canvas is not enlarged.")   # his wording, 8.12. late
NATIVE_TIP_SEL = (NATIVE_TIP_WARN + "If set to On: your selection and the context area go to the model at up to this many "
                  "megapixels, instead of the default of about 1 MP, which gives sharper results. A smaller area is not "
                  "enlarged.")    # Fill and Remove (his wording, 8.12. late)
NATIVE_TIP_EXPERIMENTAL = (" More than 4 MP is experimental: it can run out of GPU memory and stop the run.")   # Text to image only since 8.12. late (the switch tips warn first)
NATIVE_TIP_CANVAS = ("The picture is made in the size of your canvas, at most this many megapixels. A smaller canvas keeps "
                     "its size: it is not scaled up to this value.")      # T1, without the rounding sentence (user 29.11.)
REF_NATIVE_TIP = ("For the reference images in the slots, not the picture on your canvas. Off: each one goes to the model at "
                  "its usual size, {side} px on the longer side. On: each one keeps its own size and is only scaled down "
                  "when it has more than this many megapixels. A smaller image is never enlarged. Larger images take more "
                  "VRAM and time.")      # {side}: the chosen model's Model.ref_side, no other model named (user 29.11.)
COPY_CANVAS_KEY = "Ctrl+C"     # Copy canvas (user 29.11.): only while no field has the keys, there it copies text
LORA_FOLD_TIP = "Custom LoRAs: your own LoRAs for this model. A second click closes them."     # user 3.12.: own fold-out
LORA_FOLD_EMPTY_TIP = "No custom LoRAs yet: add one with Add."     # the head of the fold-out while the model has no LoRA (user 3.12.)
ADV_TIP = "Advanced settings (A): more settings for this model and function. A second click closes them."     # user 29.11.: "Mittel"
STEPS_GAP = 8          # above Steps when a row stands over it; 0 when Steps is the first row (MiniMax, Flux 3 Edit; user 29.11.)
SAVE_IMAGE_KEY = "Ctrl+Shift+S"     # Save image (Ctrl+S belongs to PhotoCraft, user 26.11.): the hamburger menu and Other settings
# "Save image" in Other settings (user 4.12., docs/plan/ausgabe-speichern.md): ComfyUI's output folder, the automatic save
SAVE_COMFY_OUTPUT = "Set to ComfyUI output folder"
SAVE_COMFY_UNKNOWN = "ComfyUI's folder is not known. Start ComfyUI, or pick the folder with Change…"
SAVE_AUTO_LABEL = "Save every image from these modes automatically:\nText to image, Layout to image"      # G34: broken after the colon (user 7.12.)
SAVE_AUTO_TIP = ("Every picture of these modes goes into the folder above as soon as it is ready, its name ends in -pxc. "
                 "The file keeps the settings of the run: drop it on PxC to load the prompt or all settings again.")
LOAD_IMAGE_TITLE = "Load settings"        # the small window's title, the user's words (window test 7.12., G37)
LOAD_IMAGE_FROM = "Settings of “{name}”:"     # user 7.12. (G37)
LOAD_IMAGE_PROMPT = "Load only the prompt"
LOAD_IMAGE_ALL = "Load all settings"
LOAD_IMAGE_NONE = "“{name}” has no PxC settings inside. Only pictures PxC saved can be loaded."
LOAD_IMAGE_TIP = "Loads the prompt or all settings from a picture PxC saved. You can also drop the picture on this window."
GEN_MP_TIP = ("How large MiniMax H3 Image draws the picture, in megapixels, in the shape of your canvas. "
              "Bigger is slower; the model works from 4 to 20 MP and is best at about 16 MP.")
DOWNSIZE_TIP = ("Off: the picture opens as a new document in the chosen size. On: it is drawn in the chosen size, "
                "scaled down to your canvas and added as a layer.")
# Denoise in Text to image (user 26.11., issue pxc #2, docs/plan/image-to-image.md); wording still to be approved by the user
START_DENOISE_TIP = ("1.0 makes a new picture from the prompt. Lower values start from the picture in PhotoCraft: the lower "
                     "the value, the more of it stays (0.3 changes a little, 0.7 a lot).")   # wording confirmed by the user 27.11.;
# "Greyed out while no picture is open" went with the grey (user 27.11.: never grey, Text to image needs an open picture)
NATIVE_TIP_END = " Larger pictures take more VRAM and time; the models are made for about 1 MP, so test it per model."

MODE_LABELS = [
    ("txt2img", "Text to Image"),     # English title case in the function list (user 24.11.)
    ("bbox_prompt", "JSON / BBox prompt"),
    ("layout", "Layout to Image"),    # Text to image with drawn boxes (LB1, user 30.11.: its own function, 1B)
    ("outpaint", "Expand Image"),
    ("inpaint", "Fill Selection"),
    ("remove", "Remove Selection"),
    ("edit", "Edit"),            # one function button for Edit image, Multi image edit and Insert reference (BBOX) (tabs under the prompt, refslots.py; user 7.11.)
    ("multi_edit", "Multi image edit"),      # as the Edit list names it (user 25.11.: everywhere as in the picker)
    ("sketch", "Sketch to image"),        # a tab of the Edit function too (refslots.py; docs/archiv/sketch-plan.md)
    ("scribble", "Scribble on photo"),      # likewise, its own tab since plan B (10.11.); named so since 15.11. (user)
    ("refine", "Refine Image"),  # two functions again since 22.11. (user: Refine with its own symbol, in the list below Edit); "Refine Image" since 24.11.
    ("upscale", "Upscale"),
    ("img2img", "Image → Image"),    # only for a workflow of your own (no model tab)
]
# the function labels before 24.11. (title case, "Refine Image"): a custom prompt saved before 15.11. names its function by label
OLD_MODE_LABELS = {"Text to image": "txt2img", "Expand image": "outpaint", "Refine": "refine", "Image → image": "img2img",
                   "Multi Image Edit": "multi_edit"}
SHORT_MODES = {"txt2img": "Text", "layout": "Layout", "edit": "Edit", "inpaint": "Fill Selection", "outpaint": "Expand", "multi_edit": "Multi Edit", "sketch": "Sketch", "scribble": "Scribble",
               "remove": "Remove Selection", "upscale": "Upscale", "refine": "Refine", "img2img": "Img2img", "bbox_prompt": "BBox"}   # layer names
EXPAND_HINT = "Don't use a prompt for expanding."   # user 3.11.
BUILTIN = "Built-in (checkpoint)"
PROMPT_LINES = 5     # height of the prompt field in lines (it can be dragged taller or smaller)
NEG_LINES = 2        # SDXL's negative prompt field at the start (dragged like the prompt, user 3.12.)
NEG_MIN_LINES = 2
LAYER_MASKS = {"soft": "soft", "selection": "hard (from selection)", "none": "none"}
# "auto" left the menu (28.10., the user's choice: each model's function starts with its own value); a preset or saved
# state that still says "auto" opens as soft


def layer_mask_key(shown_or_key: str) -> str:
    """The layer mask's key ("soft", "selection", "none") from what the menu shows or what was saved."""
    if shown_or_key in LAYER_MASKS:
        return shown_or_key
    return {v: k for k, v in LAYER_MASKS.items()}.get(shown_or_key, "soft")

def word_left(before: str) -> int:
    """How many characters Ctrl+Left moves back, as in an editor: over spaces/punctuation/line breaks, then over the word."""
    i = len(before)
    while i > 0 and not before[i - 1].isalnum():
        i -= 1
    while i > 0 and before[i - 1].isalnum():
        i -= 1
    return len(before) - i


def word_right(after: str) -> int:
    """How many characters Ctrl+Right moves on: over the rest of the word, then to the start of the next one."""
    j = 0
    while j < len(after) and after[j].isalnum():
        j += 1
    while j < len(after) and not after[j].isalnum():
        j += 1
    return j


def _arrow_icon(root, kind: str, color: str):
    """Undo / Redo: a smooth U-turn arrow drawn with Pillow (8x supersampled), about 22 px at 100 % scaling, as a PNG PhotoImage."""
    import base64
    import io
    from PIL import Image, ImageDraw, ImageOps
    try:
        ui = max(1.0, float(root.winfo_fpixels("1i")) / 96)
    except Exception:
        ui = 1.0
    px = max(16, round(22 * ui))
    sup = 8
    n = px * sup
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(2, round(n * 0.105))
    P = lambda x, y: (x * n, y * n)          # noqa: E731  (unit square -> pixels)
    cx, cy, r = 0.60, 0.56, 0.25
    d.arc([P(cx - r, cy - r), P(cx + r, cy + r)], start=270, end=90, fill=color, width=w)
    d.line([P(cx, cy - r), P(0.38, cy - r)], fill=color, width=w)
    d.line([P(cx, cy + r), P(0.34, cy + r)], fill=color, width=w)
    ty = cy - r
    d.polygon([P(0.16, ty), P(0.40, ty - 0.19), P(0.40, ty + 0.19)], fill=color)
    if kind == "redo":
        im = ImageOps.mirror(im)
    buf = io.BytesIO()
    im.resize((px, px), Image.LANCZOS).save(buf, "PNG")
    return tk.PhotoImage(master=root, data=base64.b64encode(buf.getvalue()).decode("ascii"))


SLOT_ART = {      # 16x16 pixel art ("#" = drawn) for the icons in the reference slots; "paste", "file" and "describe" are drawn in icon_image
    "remove": ["................",
               "................",
               "..##........##..",
               "...##......##...",
               "....##....##....",
               ".....##..##.....",
               "......####......",
               ".......##.......",
               "......####......",
               ".....##..##.....",
               "....##....##....",
               "...##......##...",
               "..##........##..",
               "................",
               "................",
               "................"],
    "cut": ["................",
           ".#..........#...",
           ".##........##...",
           "..##......##....",
           "...##....##.....",
           "....##..##......",
           ".....####.......",
           "......##........",
           ".....####.......",
           "....##..##......",
           "..###....###....",
           ".#..#....#..#...",
           ".#..#....#..#...",
           "..##......##....",
           "................",
           "................"],
}


def icon_image(root, kind: str, color: str):
    """A 16x16 icon for a button, drawn pixel by pixel: "save" (floppy disk), "saveas" (floppy with a plus), "trash"."""
    if kind in ("undo", "redo"):
        try:
            return _arrow_icon(root, kind, color)
        except Exception:
            pass                     # no Pillow / PNG support: the pixel art below
    n = 16
    px = [[None] * n for _ in range(n)]

    def rect(x0, y0, x1, y1, fill=True, c=color):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if fill or x in (x0, x1) or y in (y0, y1):
                    px[y][x] = c

    ART = {"undo": ["................",
                    "................",
                    "....#...........",
                    "...##...........",
                    "..###..######...",
                    ".####.#######...",
                    "..###.##....###.",
                    "...##.#......##.",
                    "....#........##.",
                    "..............##",
                    ".............###",
                    "...........####.",
                    "......#####.....",
                    "................",
                    "................",
                    "................"]}
    ART["redo"] = [row[::-1] for row in ART["undo"]]
    if kind in ART:
        for y, row in enumerate(ART[kind]):
            for x, ch in enumerate(row):
                if ch == "#":
                    px[y][x] = color
    elif kind in SLOT_ART:                        # the small icons of the reference slots (see SLOT_ART)
        for y, row in enumerate(SLOT_ART[kind]):
            for x, ch in enumerate(row):
                if ch == "#":
                    px[y][x] = color
    elif kind == "paste":                         # clipboard with a clip and two lines of text
        rect(2, 2, 13, 15, fill=False)
        rect(5, 0, 10, 3)
        rect(5, 7, 10, 7)
        rect(5, 10, 10, 10)
    elif kind == "file":                          # a sheet with a plus: add a file
        rect(1, 0, 10, 15, fill=False)
        rect(3, 8, 8, 8)
        rect(5, 6, 5, 10)
        rect(11, 11, 15, 11)
        rect(13, 9, 13, 13)
    elif kind == "describe":                      # lines of text
        rect(1, 2, 14, 2)
        rect(1, 5, 11, 5)
        rect(1, 8, 14, 8)
        rect(1, 11, 8, 11)
        rect(1, 14, 12, 14)
    elif kind == "copy":                          # two sheets
        rect(0, 0, 9, 11, fill=False)
        rect(5, 4, 14, 15, c=BG)
        rect(5, 4, 14, 15, fill=False)
        rect(7, 7, 12, 7)
        rect(7, 10, 12, 10)
    elif kind in ("save", "saveas"):
        rect(0, 0, 13, 13, fill=False)          # the disk
        rect(3, 0, 10, 4)                        # the shutter
        rect(2, 8, 11, 13, fill=False)           # the label
        if kind == "saveas":
            rect(11, 8, 15, 15, c=BG)            # room for the plus
            rect(13, 9, 13, 15, c="#6fcf97")
            rect(10, 12, 15, 12, c="#6fcf97")
    else:                                         # trash can
        rect(5, 0, 10, 1)                         # handle
        rect(1, 2, 14, 3)                         # lid
        rect(3, 4, 12, 15, fill=False)            # body
        for x in (6, 9):
            rect(x, 6, x, 13)
    img = tk.PhotoImage(master=root, width=n, height=n)
    for y, row in enumerate(px):
        for x, c in enumerate(row):
            if c:
                img.put(c, (x, y))
    return img


def conn_status(parent, name: str = "ComfyUI", dot_first: bool = False):
    """'ComfyUI' and a dot after it (settings window), or in front of it (footer, user 6.11.): returns (frame, dot); set_dot colours the dot."""
    f = ttk.Frame(parent)
    if dot_first:
        dot = ttk.Label(f, text="●", style="ConnBad.TLabel")
        dot.pack(side="left", padx=(0, 3))
        ttk.Label(f, text=name, style="Muted.TLabel").pack(side="left")
        return f, dot
    ttk.Label(f, text=name, style="Muted.TLabel").pack(side="left")
    dot = ttk.Label(f, text="●", style="ConnBad.TLabel")
    dot.pack(side="left", padx=(3, 0))
    return f, dot


def set_dot(dot, ok: bool | None):
    """Green = connected, red = anything else: never grey (user 3.11.). The start asks first (_initial_comfy_state), so the first picture is already right."""
    dot.configure(style="ConnOk.TLabel" if ok else "ConnBad.TLabel")


def _alive_call(widget, fn, args):
    try:
        if not widget.winfo_exists():
            return
    except tk.TclError:
        return
    fn(*args)


def _tk_root(widget):
    """The Tk root of `widget`; the widget itself where there is none (the stubbed Tk of the tests returns None)."""
    r = widget._root()
    return r if r is not None else widget


def later(widget, ms: int, fn, *args):
    """widget.after(ms, fn, *args), but the timer belongs to the Tk root and fn only runs while `widget` still exists.
    Why (14.11.2026): Tk keeps a timer of a widget that is destroyed, while tkinter deletes the name of its callback; a new
    callback that gets the same memory address gets the same name, and the old timer then calls it. That closed the new
    dry-run window at once (its WM_DELETE_WINDOW lambda, test_batch_gui under load) and called key lambdas without their
    event (error.log). On the root the name lives until the timer ran or was cancelled. Cancel with cancel_later."""
    return _tk_root(widget).after(ms, _alive_call, widget, fn, args)


def idle(widget, fn, *args):
    """widget.after_idle(fn, *args) the same way as `later`."""
    return _tk_root(widget).after_idle(_alive_call, widget, fn, args)


def focus_on_click(win) -> None:
    """A window without a title bar (overrideredirect) gets no keyboard focus from a click by itself, so Escape and its
    other keys did nothing after a click into another window and back (the Pick window and the settings, user 25.11.).
    A click anywhere in `win` takes the focus when it lies elsewhere; the clicked widget keeps it. On Windows the window
    also becomes the active window: after a run Windows had none in front and every key went nowhere, while Tk still
    showed the focus in a field (Layout window, comfy-net.log, window test 1.12.)."""
    def take(e):
        try:
            now = win.focus_get()
            if now is None or now.winfo_toplevel() is not win:
                win.focus_force()
                e.widget.focus_set()
        except (tk.TclError, AttributeError, KeyError):
            pass
        winlink.activate(win)
    try:
        win.bind("<ButtonPress>", take, add="+")
    except (tk.TclError, AttributeError):
        pass


def stay_above(win, master, on_map=None) -> None:
    """Keep the frameless window `win` above `master`. On Windows only as an owned window (winlink.own, again each time it
    is shown): Tk's `transient` on a frameless window makes it a child window there (WS_CHILD), which Windows never makes
    the active window, so SetForegroundWindow said no on every click and after a run no key reached the Layout window
    (window test 1.12.). Elsewhere, or when owning fails, `transient` as before. `on_map(win)`: called after owning, each
    time it is shown (the plugin sorts its small windows there, G17)."""
    if not winlink.available():
        try:
            win.transient(master)
        except tk.TclError:
            pass
        if on_map is not None:
            try:
                win.bind("<Map>", lambda e: on_map(win) if e.widget is win else None, add="+")
            except tk.TclError:
                pass
        return

    def mapped(e=None):
        if e is not None and e.widget is not win:
            return
        if not winlink.own(win, master):
            try:
                win.transient(master)
            except tk.TclError:
                pass
        if on_map is not None:
            on_map(win)
    try:
        win.bind("<Map>", mapped, add="+")
        if win.winfo_ismapped():
            mapped()
    except tk.TclError:
        pass


def focus_owner(widget, fallback=None):
    """The widget that has the keyboard now, saved when a popup opens (list, menu, link list, style grid); `fallback`
    (the window the popup belongs to) when the program has no focus. focus_back gives it back when the popup closes."""
    try:
        now = widget.focus_get()
    except (tk.TclError, KeyError, AttributeError):
        now = None
    return now or fallback


def holds_focus(*tops) -> bool:
    """True when one of the popup windows `tops` has the keyboard (asked before they are destroyed): the user did not
    click into another program, so the keys go back to the window below (focus_back)."""
    for top in tops:
        try:
            now = top.focus_get() if top is not None else None
            if now is not None and now.winfo_toplevel() is top:
                return True
        except (tk.TclError, KeyError, AttributeError):
            pass
    return False


def focus_back(widget) -> None:
    """A popup without a title bar closed: Windows then left no window of the plugin active, so Escape and the other
    keys of the window below did nothing (the settings after a link list or the ⋯ menu, user 25.11.). `widget`
    (from focus_owner) and its window get the keyboard again."""
    try:
        if widget is None or not widget.winfo_exists():
            return
        widget.winfo_toplevel().focus_force()
        widget.focus_set()
    except (tk.TclError, AttributeError):
        pass


def cancel_later(widget, job) -> None:
    """Cancel a timer from `later` / `idle` (on the root, where it was made)."""
    try:
        _tk_root(widget).after_cancel(job)
    except (tk.TclError, ValueError):
        pass


def tip_label(tip, text: str):
    """The text of a tooltip: white on the dark of the buttons (PANEL) with a thin grey frame (user 28.11.: "dieselbe
    farbgebung wie auf schaltern (weiß auf dunkel)"; was black on yellow #ffffe0). Every tooltip goes through here."""
    lab = tk.Label(tip, text=text, justify="left", wraplength=340, background=TIP_BG, foreground=TIP_FG, relief="flat",
                   borderwidth=0, highlightthickness=1, highlightbackground=TIP_BORDER, highlightcolor=TIP_BORDER,
                   padx=6, pady=4, font=font(9))
    lab.pack()
    return lab


def tip_window(parent, text: str, x: int, y: int):
    """The tooltip window at screen (x, y); shared by Tooltip and the popup menu's entry tips (popmenu.py). It takes
    no focus and no grab (overrideredirect)."""
    tip = tk.Toplevel(parent, **hostos.TOP_KW)
    tip.wm_overrideredirect(True)
    tip.wm_geometry(f"+{x}+{y}")
    tip_label(tip, text)
    return tip


class Tooltip:
    """Small hover tooltip for any tk/ttk widget."""

    def __init__(self, widget, text: str, delay: int = 450):
        self.widget, self.text, self.delay, self.tip, self._job = widget, text, delay, None, None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._hide()
        self._job = later(self.widget, self.delay, self._show)

    def _show(self):
        if self.tip or not self.text:
            return
        x, y = self.widget.winfo_rootx() + 12, self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tip_window(self.widget, self.text, x, y)

    def _hide(self, _e=None):
        if self._job:
            cancel_later(self.widget, self._job)
            self._job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


def wheel_up(e) -> bool:
    """True when a mouse wheel event turns the wheel up: Windows sends <MouseWheel> with a delta, X11 (Linux) sends Button-4
    (up) and Button-5 (down)."""
    num = getattr(e, "num", None)
    return num == 4 if num in (4, 5) else e.delta > 0


def bind_wheel(widget, func, all_: bool = False) -> None:
    """Binds the mouse wheel on every system: <MouseWheel> and, on Linux, Button-4 / Button-5 (user 4.11.: the wheel did not scroll
    the plugin there). `all_`: bind_all, else only this widget."""
    bind = widget.bind_all if all_ else widget.bind
    bind("<MouseWheel>", func, add="+")
    if hostos.IS_LINUX:
        bind("<Button-4>", func, add="+")
        bind("<Button-5>", func, add="+")


class ThinScrollbar:
    """A very thin vertical scroll bar for a Canvas: a narrow strip with a rounded handle, no arrows. Dragging the handle,
    a click on the strip and the mouse wheel scroll; the handle lightens under the mouse. Shown only while it is needed
    (`show` / `hide`; with `auto`, by itself whenever the content is longer than the view, e.g. the prompt field).
    Works for any widget that scrolls like a Canvas (a Text too)."""

    THUMB, THUMB_HOT = "#808080", "#b0b0b0"      # visible on the window grey (#535353) without standing out

    def __init__(self, parent, canvas, width: int, bg: str, auto: bool = False):
        self.canvas, self.width, self.auto = canvas, width, auto
        self.bar = tk.Canvas(parent, width=width, height=1, bg=bg, highlightthickness=0, bd=0, cursor="arrow")   # height: from the canvas beside it
        self.shown = False
        self._first, self._last, self._drag, self._hot = 0.0, 1.0, None, False
        canvas.configure(yscrollcommand=self.set)
        self.bar.bind("<Configure>", lambda e: self._draw())
        self.bar.bind("<Enter>", lambda e: self._heat(True))
        self.bar.bind("<Leave>", lambda e: self._heat(False))
        self.bar.bind("<ButtonPress-1>", self._press)
        self.bar.bind("<B1-Motion>", self._move)
        self.bar.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))

    def show(self):
        if not self.shown:
            self.shown = True
            self.bar.pack(side="right", fill="y", before=self.canvas)

    def hide(self):
        if self.shown:
            self.shown = False
            self.bar.pack_forget()
            self.canvas.yview_moveto(0)

    def set(self, first, last):
        self._first, self._last = float(first), float(last)
        if self.auto:
            if self._last - self._first < 1.0:
                self.show()
            elif self.shown:
                self.shown = False          # not hide(): that scrolls to the top, the view is whole anyway
                self.bar.pack_forget()
        self._draw()

    def _heat(self, hot: bool):
        self._hot = hot
        self._draw()

    def _draw(self):
        b = self.bar
        try:
            h = b.winfo_height()
            b.delete("all")
        except tk.TclError:
            return
        if not isinstance(h, int) or h <= 1 or self._last - self._first >= 1.0:
            return
        w = self.width
        y0 = max(0, round(self._first * h))
        y1 = min(h, max(y0 + 2 * w, round(self._last * h)))
        r, c = w / 2, (self.THUMB_HOT if (self._hot or self._drag is not None) else self.THUMB)
        b.create_oval(1, y0, w - 1, y0 + w, fill=c, outline=c)             # round ends
        b.create_oval(1, y1 - w, w - 1, y1, fill=c, outline=c)
        b.create_rectangle(1, y0 + r, w - 1, y1 - r, fill=c, outline=c)

    def _press(self, e):
        h = max(1, self.bar.winfo_height())
        f = e.y / h
        if self._first <= f <= self._last:
            self._drag = (e.y, self._first)                   # grab the handle where it was hit
        else:
            self.canvas.yview_moveto(f - (self._last - self._first) / 2)    # a click on the strip: jump there
        self._draw()

    def _move(self, e):
        if self._drag is not None:
            y, first = self._drag
            self.canvas.yview_moveto(first + (e.y - y) / max(1, self.bar.winfo_height()))

    def wheel(self, e):
        """Mouse wheel anywhere over the scrolled area (not over a text field or a list, which scroll themselves)."""
        if not self.shown:
            return
        try:
            if e.widget.winfo_class() in ("Text", "Listbox", "TCombobox", "ComboboxPopdownFrame"):
                return
            if e.widget.winfo_toplevel() is not self.canvas.winfo_toplevel():    # another window (the settings) scrolls itself
                return
        except Exception:
            pass
        self.canvas.yview_scroll(-1 if wheel_up(e) else 1, "units")


class Slider(tk.Canvas):
    """A slider in PhotoCraft's look: a thin track, light up to the value and dark after it, and a round white knob (drawn
    smooth with Pillow; Tk's own ovals are jagged). It stands in for ttk.Scale: from_, to, variable, command, length and
    configure(state=...). A click on the track jumps there, dragging follows the mouse; greyed out it is grey and ignores
    the mouse."""

    TRACK, KNOB = 4, 14 * 0.8                        # px before the display scaling; the knob 80 % of 14 (user 28.11.)
    KNOB_ROOM = 14                                   # the slider's height still fits the old knob, so no row moves
    FILL, REST = "#e6e6e6", "#686868"                # the track up to the value / after it (PhotoCraft's grey)
    FILL_OFF, KNOB_OFF = "#6a6a6a", "#9a9a9a"        # greyed out
    _knobs: dict = {}                                # (colour, size) -> PhotoImage, shared by all sliders

    def __init__(self, parent, from_=0.0, to=1.0, variable=None, command=None, length=None, scale: float = 1.0, **kw):
        self._s = scale
        self._lo, self._hi, self._var, self._cmd = float(from_), float(to), variable, command
        try:
            bg = ttk.Style().lookup("TFrame", "background") or BG
        except Exception:
            bg = BG
        super().__init__(parent, height=round(self.KNOB_ROOM * scale) + 2, width=length or round(120 * scale), bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2", **kw)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", self._click)
        if variable is not None:
            try:
                variable.trace_add("write", lambda *a: self._draw())    # the knob follows presets, resets, loaded state
            except Exception:
                pass
        self._draw()

    def configure(self, cnf=None, **kw):
        out = super().configure(cnf, **kw)
        if cnf or kw:
            self._draw()
        box = vars(self).get("box")          # its value box (ValueBox) is greyed out with it
        if box is not None and "state" in kw:
            box.configure(state=kw["state"])
        return out

    config = configure

    def _on(self) -> bool:
        return str(self.cget("state")) != "disabled"

    def _value(self) -> float:
        try:
            return min(self._hi, max(self._lo, float(self._var.get())))
        except (TypeError, ValueError, AttributeError, tk.TclError):
            return self._lo

    def _ends(self):
        w = self.winfo_width()
        if not isinstance(w, int) or w <= 1:
            try:
                w = int(self.cget("width"))
            except (TypeError, ValueError):
                w = 120
        r = self.KNOB * self._s / 2
        return r + 1, max(r + 2, w - r - 1)

    def _knob(self, colour: str, d: int):
        if (colour, d) not in self._knobs:
            from PIL import Image, ImageDraw
            n = d * 8
            im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
            ImageDraw.Draw(im).ellipse([4, 4, n - 5, n - 5], fill=colour, outline="#3a3a3a", width=6)
            import base64
            import io
            buf = io.BytesIO()
            im.resize((d, d), Image.LANCZOS).save(buf, "PNG")
            self._knobs[(colour, d)] = tk.PhotoImage(master=self, data=base64.b64encode(buf.getvalue()).decode("ascii"))
        return self._knobs[(colour, d)]

    def _draw(self):
        try:
            self.delete("all")
            x0, x1 = self._ends()
            h = self.winfo_height()
            cy = (h if isinstance(h, int) and h > 1 else round(self.KNOB_ROOM * self._s) + 2) / 2
            on, t = self._on(), max(2, round(self.TRACK * self._s))
            xv = x0 + (self._value() - self._lo) / ((self._hi - self._lo) or 1) * (x1 - x0)
            self.create_line(x0, cy, x1, cy, fill=self.REST, width=t, capstyle="round")
            if xv > x0:
                self.create_line(x0, cy, xv, cy, fill=self.FILL if on else self.FILL_OFF, width=t, capstyle="round")
            self.create_image(xv, cy, image=self._knob("#ffffff" if on else self.KNOB_OFF, round(self.KNOB * self._s)))
        except (tk.TclError, ImportError, OSError):
            pass

    def _click(self, e):
        if not self._on():
            return "break"
        x0, x1 = self._ends()
        v = self._lo + min(1.0, max(0.0, (e.x - x0) / ((x1 - x0) or 1))) * (self._hi - self._lo)
        if self._var is not None:
            self._var.set(v)
        self._draw()
        if self._cmd:
            self._cmd(str(v))        # as ttk.Scale does: the new value as text
        return "break"


VALUE_W = 6        # characters of a slider's value box: "100 %" and "hard" fit, so every slider row has the same length (was 9 until 6.11.)
FEATHER_MAX = 20    # top of the Edge feather slider, % of the selection's shorter side (user 8.12.: "bis 20 %", was 10)
SLIDER_W = 140     # px (before the display scaling) of every slider: all of them sit in one column on the right


def parse_number(text: str) -> "float | None":
    """A typed number: comma or point as the decimal sign ("0,2" = 0.2), a unit or spaces around it ignored
    ("35 %"); None when there is no number in it."""
    raw = "".join(c for c in str(text).replace(",", ".") if c in "0123456789.-")
    try:
        return float(raw)
    except ValueError:
        return None


def number_typed_ok(action: str, typed: str, after: str) -> bool:
    """Key check of a number field (Tk's %d, %S, %P): digits and one decimal point or comma can be typed; deleting is
    always fine (live bug 28.10.: the check also ran on deleting, so "%", the space and "hard edge" could not be
    deleted)."""
    if action != "1":
        return True
    if any(c not in "0123456789.," for c in typed):
        return False
    return sum(after.count(c) for c in ".,") <= 1


def steps_typed_ok(action: str, typed: str, after: str) -> bool:
    """Steps: whole numbers of at most two digits (user 1.11.)."""
    return action != "1" or (typed.isdigit() and len(after) <= 2 and after.isdigit())


def cfg_typed_ok(action: str, typed: str, after: str) -> bool:
    """CFG: 0 to 9.9: one digit, and after a point or comma one more digit (user 1.11.)."""
    if action != "1":
        return True
    return all(c in "0123456789.," for c in typed) and re.fullmatch(r"\d?([.,]\d?)?", after) is not None


SEED_DIGITS = 8
WRITER_SEED_DEFAULT = 0      # Prompt writer seed: fixed like the workflows' own 0, so the written prompt stays (user 17.11.)
REROLL_TIP = ("Reroll prompt: the text model writes a new prompt in the next run. Otherwise the same prompt and settings "
              "give the same written prompt.")      # wording with the user 1.12.
REROLL_EVERY_TIP = "The text model writes a new prompt in every run. Each run takes a bit longer."   # wording with the user 1.12.
ENHANCE_FIXED_TIP = "Ideogram 4 always writes its prompt with the LLM: this stays on."   # user 9.12.
REROLL_GAP_PX = 10       # px between ↻ and "Reroll every run" (window test 1.12.: more room; was 4)


def seed_typed_ok(action: str, typed: str, after: str) -> bool:
    """Seed: whole numbers of at most 8 digits; -1 (random) can be typed too (user 1.11.)."""
    return action != "1" or (all(c in "0123456789-" for c in typed) and re.fullmatch(r"-?\d{0,%d}" % SEED_DIGITS, after) is not None)


class SelectableLabel(tk.Text):
    """A wrapped text that looks like a label but can be selected with the mouse and copied (Ctrl+C): the tips under the
    prompt (user 1.11.). `configure(text=...)` sets the text; the height follows the wrapped lines."""

    def __init__(self, parent, text: str = "", fg: str = "", bg: str = "", fnt=None):
        super().__init__(parent, height=1, width=1, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0, bg=bg, fg=fg,
                         font=fnt, cursor="xterm", insertwidth=0, takefocus=0, selectbackground="#5a6678", inactiveselectbackground="#5a6678")
        self.bind("<Button-1>", lambda e: self.focus_set(), add="+")      # a disabled Text does not take the focus itself
        self.bind("<Configure>", lambda e: self._fit(), add="+")
        self.configure(text=text)

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            t = kw.pop("text")
            super().configure(state="normal")
            self.delete("1.0", "end")
            self.insert("1.0", t)
            super().configure(state="disabled")
            idle(self, self._fit)
            if not (cnf or kw):
                return None
        return super().configure(cnf, **kw)

    config = configure

    def _fit(self):
        try:
            if self.winfo_width() < 20:          # not shown yet: the width is unknown, a Configure comes when it is
                return
            n = self.tk.call(self._w, "count", "-displaylines", "1.0", "end")
            n = int(n[0] if isinstance(n, (tuple, list)) else n)
            if n >= 1 and int(self.cget("height")) != n:
                super().configure(height=n)
        except (tk.TclError, TypeError, ValueError):
            pass


class ValueBox(ttk.Entry):
    """The value of a slider in a small dark box on its right (as in PhotoCraft), and you can type into it: Enter or
    leaving the box takes the number, kept inside the slider's range (only digits and one decimal point or comma can be
    typed). The unit stays while you type (else the number shifts, user 28.10.): a click puts the cursor where you
    clicked, a double-click or Tab selects the number without the unit, Up/Down step the value (0.05 for a 0..1 value,
    1 for %, or `step` in shown units).
    `factor`: shown = value * factor (100 for the % sliders). `command` shows the value in its format, as after a drag.
    configure(text=...) shows a value, as the label it stands in for did."""

    def __init__(self, parent, slider, command, factor: float = 1.0, step: float | None = None):
        self._text = tk.StringVar(value="")
        super().__init__(parent, textvariable=self._text, width=VALUE_W, style="Value.TEntry", justify="center", font=font(9))
        self._slider, self._cmd, self._factor, self._shown_step = slider, command, factor, step
        self._clicked = False
        slider.box = self
        for ev in ("<Return>", "<KP_Enter>", "<FocusOut>"):
            self.bind(ev, self._commit)
        self.bind("<ButtonPress-1>", self._press, add="+")
        self.bind("<FocusIn>", lambda e: idle(self, self._start_edit))
        self.bind("<Double-Button-1>", self._select_number)
        self.bind("<Up>", lambda e: self._step(1))
        self.bind("<Down>", lambda e: self._step(-1))
        try:
            self.configure(validate="key", validatecommand=(self.register(number_typed_ok), "%d", "%S", "%P"))
        except (AttributeError, tk.TclError):
            pass
        self.bind("<Escape>", lambda e: self._cmd())

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self._text.set(kw.pop("text"))
            if not (cnf or kw):
                return None
        return super().configure(cnf, **kw)

    config = configure

    def cget(self, key):
        return self._text.get() if key == "text" else super().cget(key)

    def _select_all(self):
        try:
            self.selection_range(0, "end")
            self.icursor("end")
        except tk.TclError:
            pass

    _typed_ok = staticmethod(number_typed_ok)

    @staticmethod
    def _number_span(text: str) -> tuple:
        """Where the number stands in the shown text ("30 %" -> 0, 2); the whole text when there is none."""
        idx = [i for i, c in enumerate(text) if c in "0123456789.,-"]
        return (idx[0], idx[-1] + 1) if idx else (0, len(text))

    def _select_number_part(self):
        a, b = self._number_span(self._text.get())
        try:
            self.selection_range(a, b)
            self.icursor(b)
        except tk.TclError:
            pass

    def _press(self, _e=None):
        self._clicked = True         # Tk's own binding puts the cursor where you clicked

    def _start_edit(self):
        """Tab into the box selects the number (typing replaces it, the unit stays); a click keeps the cursor."""
        clicked, self._clicked = self._clicked, False
        if not clicked:
            self._select_number_part()

    def _select_number(self, _e=None):
        """Double-click: the whole number (Tk's word selection stops at the decimal point), never the unit."""
        self._select_number_part()
        return "break"

    def _typed_value(self) -> "float | None":
        t = self._text.get().strip().lower()
        v = parse_number(t)
        if v is None and t.startswith("hard"):
            v = 0.0
        return None if v is None else v / self._factor

    def _step(self, sign: int):
        """Up/Down: one step up or down, from what is typed (else the slider's value), kept in range."""
        s = self._slider
        if s._var is None or not s._on():
            return "break"
        shown_step = self._shown_step or (1.0 if (self._factor != 1 or s._hi > 1.5) else 0.05)
        step = shown_step / self._factor
        v = self._typed_value()
        v = s._value() if v is None else v
        v = round(round(v / step) * step + sign * step, 6)
        s._var.set(min(s._hi, max(s._lo, v)))
        s._draw()
        self._cmd()
        self._select_number_part()          # still in the box: the number selected, the unit stays
        return "break"

    def _commit(self, _e=None):
        s = self._slider
        v = self._typed_value()
        if v is not None and s._var is not None and s._on():
            s._var.set(min(s._hi, max(s._lo, v)))
            s._draw()
        self._cmd()

WINDOW_BORDER = "#5c5c5c"        # the 1 px frame of the window without title bar (Windows); ACCENT while it has the focus
ENHANCE_TIP = "Rewrites your prompt with {writer}. {time}"     # the tooltip of "Enhance my Prompt with LLM" (user 18.11., choice C)
ENHANCE_SLOW = "Takes longer, most on smaller GPUs."          # a 9B writer
ENHANCE_SLOW_SMALL = "Takes a little longer."                 # a 4B writer (Flux 2, Fibo, Krea 2)
ENHANCE_SLOW_MODELS = {"zimage"}    # a 4B writer that still costs about a minute (ZI1 probe; user 3.12., 3B)
ENHANCE_WRITERS = {"flux3": "the Flux 3 prompt upsampler (Qwen 3.5 9B)"}     # where the writer is more than its base model


def enhance_tip(model: str, name: str, reroll: bool) -> str:
    """The tooltip of "Enhance my Prompt with LLM": which text model rewrites the prompt and that it costs time; the Reroll
    line only where the button can appear (review 18.11.)."""
    writer = ENHANCE_WRITERS.get(model) or name or "a text model"
    text = ENHANCE_TIP.format(writer=writer, time=ENHANCE_SLOW_SMALL if "4B" in writer and model not in ENHANCE_SLOW_MODELS
                              else ENHANCE_SLOW)
    return text + ("\n" + ENHANCE_REROLL_TIP if reroll else "")


ENHANCE_REROLL_TIP = ("↻ Reroll prompt: the next run writes a new prompt. Reroll every run: every run writes a new one.")   # only where the icon exists (review 18.11.; 30.11. with the checkbox)
LORA_TIP = "The workflow's own LoRA: on/off, and its strength."
STEPS_FIXED_TIP = "Fixed by the Turbo file's sigma schedule"      # a model variant with its own schedule (variants.py, user 20.11.)
STAGE_TIP = "A stage of the workflow you can switch off."
FONT = "Inter" if fonts.load() else ("Segoe UI" if hostos.IS_WINDOWS else ("Helvetica" if hostos.IS_MAC else "Sans"))   # Inter = PhotoCraft's font (fonts.py)


_PX_PER_PT = 0.0                      # Linux and macOS only, see set_font_scaling


def set_font_scaling(px_per_pt: float) -> None:
    """Linux: a ``tk scaling`` set after Tk started does not reach the fonts in points (X11): at an interface scale of 175 % the
    text stayed as small as at 100 % while everything else grew (user 4.11.). With a value here, ``font`` returns pixel sizes
    (points x this scaling) instead; 0 = untouched, fonts in points as before."""
    global _PX_PER_PT
    _PX_PER_PT = px_per_pt


def grip_font(size: int) -> tuple:
    """The font of the ◢ corner grip: `size` pt; 70 % on macOS (Mac VM 8.12.: the glyph came from a wider fallback font
    there and was too large in Layout and Cut out)."""
    return font(max(6, round(size * 0.7)) if hostos.IS_MAC else size)


def corner_grip(master, fg: str, size: int, px: int, bd=None):
    """The ◢ grip in the lower right corner of Layout, Cut out and the queue. Windows and Linux: the label as always
    (`size` pt, `bd` as given). macOS: a triangle drawn on a canvas `px` square: the glyph is in neither Inter nor
    Helvetica, and macOS drew its stand-in, a white arrow in a grey box, partly over Generate (Mac VM 9.12., G54)."""
    if hostos.IS_MAC:
        n = max(6, int(px))
        c = tk.Canvas(master, width=n, height=n, bg=BG, highlightthickness=0, bd=0, cursor=hostos.GRIP_CURSOR)
        c.create_polygon(n, 0, n, n, 0, n, fill=fg, outline="")
        return c
    kw = {} if bd is None else {"bd": bd}
    return tk.Label(master, text="◢", bg=BG, fg=fg, font=grip_font(size), cursor=hostos.GRIP_CURSOR, **kw)


def font(size: int, bold: bool = False) -> tuple:
    """A Tk font at `size` pt (the Segoe UI size the layout was made for). Inter runs about 8 % wider, so it is set one
    point smaller (9 pt -> 8 pt: 11 instead of 12 px at 100 %) and keeps the texts as wide as before; its bold is the
    SemiBold file (only Regular and SemiBold are shipped)."""
    if FONT == "Inter":
        size, family = size - 1, ("Inter SemiBold" if bold else "Inter")
        return (family, -max(5, round(size * _PX_PER_PT))) if _PX_PER_PT else (family, round(size))
    px = -max(5, round(size * _PX_PER_PT)) if _PX_PER_PT else round(size)      # a size like HEADER_PT (14.4) rounds
    return (FONT, px, "bold") if bold else (FONT, px)
HEADER_PT = 12 * 1.2     # the "P × C" header: 20 % larger than the 12 pt of before (user 11.11.); font() rounds it
def sign_font() -> tuple:
    """The bold "×" of the header (user 12.11.): the bold font of font(), with the bold flag set in any case, so a
    semi-bold face (Inter SemiBold has no heavier file) is thickened too."""
    f = font(HEADER_PT, bold=True)
    return f if "bold" in f else f + ("bold",)


def monitor_left(x: int, y: int) -> int:
    """The left edge of the monitor under the point (Windows API); elsewhere 0, or no limit for a point left of 0 (a monitor
    left of the main one), so a list is never moved onto another monitor (user 9.12.: the Sampler list opened on the
    other screen)."""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32

        class MI(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        u.MonitorFromPoint.restype = wintypes.HANDLE
        mi = MI()
        mi.cbSize = ctypes.sizeof(MI)
        hm = u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)       # 2 = the nearest monitor
        if hm and u.GetMonitorInfoW(hm, ctypes.byref(mi)):
            return int(mi.rcMonitor.left)
    except Exception:
        pass
    return min(0, int(x))


def widen_dropdown(cb, pad: int = 28):
    """The open list of a ttk.Combobox as wide as its longest entry (never narrower than the field), its right edge on the
    field's right edge (user 29.11.: the sampler names were cut off in the narrow list). Tk places the list in its own
    Post after the postcommand ran, so the list is moved once it is shown (<Map>); `pad` (px at 100 %) is the room for the
    list's inner margins and its scrollbar."""
    def place(_e=None):
        try:
            pd = cb.tk.call("ttk::combobox::PopdownWindow", cb)
            lb = f"{pd}.f.l"
            f = cb.tk.call(lb, "cget", "-font")
            vals = [str(v) for v in (cb.cget("values") or ())]
            text_w = max([int(cb.tk.call("font", "measure", f, v)) for v in vals] or [0])
            scale = float(cb.tk.call("tk", "scaling")) / (96 / 72)
            fw = cb.winfo_width()
            w = max(fw, text_w + round(pad * max(scale, 1.0)))
            x = max(monitor_left(cb.winfo_rootx(), cb.winfo_rooty()), cb.winfo_rootx() + fw - w)   # not 0: a monitor left of the main one has negative x (user 9.12.)
            geo = str(cb.tk.call("wm", "geometry", pd))          # WxH+X+Y as Tk placed it
            h, y = geo.split("x", 1)[1].split("+")[0], geo.split("+")[2]
            if not geo.startswith(f"{w}x") or f"+{x}+" not in geo:
                cb.tk.call("wm", "geometry", pd, f"{w}x{h}+{x}+{y}")
        except (tk.TclError, ValueError, IndexError):
            pass

    def post():
        try:
            pd = cb.tk.call("ttk::combobox::PopdownWindow", cb)
            if not getattr(cb, "_widen_bound", False):
                cb.tk.call("bind", pd, "<Map>", "+" + cb.register(place))
                cb._widen_bound = True
        except tk.TclError:
            pass
        idle(cb, place)

    cb.configure(postcommand=post)


def mark_chosen(cb, color: str):
    """The open list of a ttk.Combobox shows the chosen entry in ``color`` (G21, user 3.12.: "gewähltes soll in dropdown
    blau sein"), the others in the normal text colour; a postcommand set before keeps running."""
    before = str(cb.cget("postcommand") or "")

    def post():
        try:
            lb = f"{cb.tk.call('ttk::combobox::PopdownWindow', cb)}.f.l"
            now = cb.current()
            for i in range(len(cb.cget("values") or ())):
                cb.tk.call(lb, "itemconfigure", i, "-foreground", color if i == now else FG)
        except (tk.TclError, ValueError):
            pass
        if before:
            try:
                cb.tk.eval(before)
            except tk.TclError:
                pass

    cb.configure(postcommand=post)
    cb.chosen_color = color             # for the tests


HEADER_GAP = 3           # px between the letters and the sign (5, then 4, now 3: 20 % less again; user 12.11.)
# the Generate row fills the window's width (user 18.11., decisions 1a and 3): Generate and the variants piece together are as
# wide as the tab "Edit image" (user 18.11., replaces Generate's cap of 1.5), the variants piece grows from its natural width
# to this factor; Generate takes the rest (Undo and Redo are in the header since 25.11.). No Stop button since
# 20.11. (user): Generate itself turns into "Stop" during a run (_go_stop)
VARIANTS_GROW_MAX = 1.2
# the grid columns of the row: 0 Generate, 1 variants, then these; "Stop run" only while Generate
# is "Add to queue" (docs/plan/generate-queue.md, Variant 1)
GO_COL_STOP_RUN, GO_COL_STOP_ALL, GO_COL_GAP = 2, 3, 4
GO_STOP_TEXT, GO_STOP_RUN_TEXT, STOP_BATCH_TEXT = "Stop", "Stop run", "Stop all"   # Generate during a run (user 20.11.; "Stop all" since 1.12., A2)
GO_TIP = "Generate (Ctrl+Enter)"
GO_STOP_TIP = "Stop the run (Ctrl+Alt+Enter)."
GO_STOP_RUN_TIP = ("Stop the run that is on (Ctrl+Alt+Enter); the variants still to come go on. "
                   "\"Stop all\" stops them too.")
GO_ROW_GAP_PX = 4        # px between every two buttons of the Generate row: Generate, ×n, Stop run, Stop batch (user 25.11.: always the same)
ADD_QUEUE_TEXT = "Add to queue"     # Generate while a run is on, for a function that can wait in the queue (user 22.11.)
GO_WIDTH_CH = 9      # Generate's least width in characters (ttk width); 0 with ADD_QUEUE_SHORT, else it would not get narrower
ADD_QUEUE_SHORT = "Queue"     # the same where the row is too short for it (a batch on, a small Interface scale; user 25.11.)
ADD_QUEUE_TIP = ("Add this run to the queue (Ctrl+Enter): the picture in front and the settings are taken now; "
                 "it starts when the runs before it are through.")
STOP_RUN_TIP = "Stop the run that is on (Ctrl+Alt+Enter); what waits in the queue goes on."
STOP_ALL_TIP = ("Stop the run that is on and everything of this window that waits in the queue. Batches of the ⋯ menu "
                "that wait go on.")      # A2, user 1.12.
QUEUE_WINDOW_MODES = ("refine", "upscale", "edit", "txt2img", "layout", "bbox_prompt")   # the window modes Generate can queue, each only
                     # behind itself (user 23.11. evening, choice D; Multi Edit, Sketch, Scribble were taken out again;
                     # Layout to Image since 2.12., sixth round of the Layout window: it runs as Text to image)
QUEUE_LOCKED = "{fn} can't wait in the queue. Wait until the run is over, or press stop."   # no reason given (user 23.11.; "or press stop", user 1.12.)
QUEUE_NO_BBOX = QUEUE_LOCKED.format(fn="Insert reference")   # the tab's name, not BBOX (user 23.11.)
QUEUE_OTHER_FN = "While {run} runs, only {run} can wait in the queue. Wait until the run is over, or press stop."
QUEUE_NOTHING = "While {run} runs, no other run can wait in the queue. Wait until the run is over, or press stop."   # {run} itself can't wait either (user 7.12.)
# a function as the picker names it (top list, and the Edit list for its tabs): everywhere a function is named, in messages,
# the queue window and the Advanced settings (user 25.11.: "die Funktionen heißen überall wie im plugin mode wähler");
# the layer names keep SHORT_MODES
FN_NAMES = {**dict(MODE_LABELS), "edit": "Edit image", "multi_edit": "Multi image edit"}
QUEUE_FN_NAMES = FN_NAMES      # the names in QUEUE_OTHER_FN and the queue window's Function column
VARIANTS_QUEUED = "The first picture runs now; {n} more in the queue."   # ×n (user 23.11. evening: shorter)
UNDO_HIDE_MODES = ("inpaint", "remove", "outpaint")   # Undo hides their result layer (user 23.11. late; Expand since 28.11., F2 choice B), like the queue modes
STOP_GUARD_S = 0.5       # s after Generate turned into Stop in which a click on Stop is ignored (a double click, user 20.11.)
PL_GAP_OPEN = 6          # px above the progress row under open Advanced settings, before the display scaling
PL_GAP_CLOSED = 3        # under the closed row: less (user 25.11.)
from .refslots import EDTAB_PADX  # noqa: E402  (the tabs under the prompt; Generate and the variants piece are as wide as one)
ERR_BADGE_PX = 16        # the red error circle in the status line before the display scaling (90 % of the old 18 px badge; user 12.11.)
CLIP_DEFAULT = "(workflow default)"



RANDOM_SEED_TIP = "Random seed (-1)"      # the die beside the seed (user 9.12.)
PAGE_NOT_SAVED = ("mode", "workflow", "clip", "checkpoint", "seed", "prompt", "negative", "variants", "edit_tabs", "writer_seed", "loras")   # what "Save settings" never keeps: the page itself, the text, the seeds, the number of variants, the custom LoRAs (each model's own list, user 27.11.)
# the two buttons at the bottom of the Advanced settings (user 25.11.)
# simpler wording (user 27.11.: "kann man das einfacher anführen?", Save: B, Load defaults: A)
SAVE_PAGE_TIP = "Remembers these settings for this function and model, except prompt, seed, variants and references. Custom LoRAs are always kept per model."   # user 29.11.: B
LOAD_STD_TIP = "Back to the PxC standard settings for this function and model. Your saved settings are deleted; custom LoRAs stay."
ON_ACCENT = "#ffffff"       # text and icons on the blue fill (chosen function, Generate): white, bold (user 3.11.)
BG, PANEL, FG, MUTED, ACCENT = "#535353", "#282828", "#ffffff", "#ffffff", "#378ef0"   # PhotoCraft grey and blue (both measured from a screenshot); PANEL = inactive tab, buttons, slots; text pure white, also the labels (MUTED), user 28.11. (was #eeeeee / #cfcfcf); greyed out stays DISABLED
TIP_BG, TIP_FG, TIP_BORDER = "#282828", "#ffffff", "#5c5c5c"   # tooltips like a button: white on PANEL, the window frame's grey round it (user 28.11.)
FIELD_BG = "#474747"   # the boxes you type a number or name into (Steps, CFG, Seed, Sampler, slider values): a little darker than BG, so they no longer look like buttons (user 28.11.)
SLOT_BG = "#e6e6e6"     # the reference-image slots: light grey, the same grey as the slider fill (user 12.11., was light blue); keep refslots.thumbnail_png's default in step
SLOT_FG, SLOT_MUTED, SLOT_DISABLED = "#1f1f1f", "#555555", "#a0a0a0"     # text and icons on SLOT_BG: dark, because the slot is light
HINT_TEXT = "#82b8f7"       # the tip under the prompt: a little brighter than ACCENT_TEXT, for reading (user 3.11.)
ACCENT_TEXT = "#6aaaf5"     # the blue for text and thin lines on the grey (the exact blue is too dark there: 2.3 : 1 on BG, this 3.2 : 1 like the old orange)
NA_RED = "#ff6b6b"      # text of a tab that is not available (model files missing); 5.3 : 1 on PANEL
PROMPT_PADX, PROMPT_PADY = 6, 4   # the prompt field's inner margin (px at 100 %); the grey placeholder starts exactly there
DISABLED = "#8e8e8e"   # text of a greyed-out control: clearly darker than MUTED, so it reads as "not available here"
SCALE_MODES = ("upscale", "refine")   # these run only with an upscale workflow (a node titled pc:upscale)
CUTOUT_TIP = ("Cut out (C): one window with four models (SAM 3 by clicks, BiRefNet, RMBG-2.0, RMBG-3.0). With a selection "
              "(lasso or rectangle), only the rectangle around it is used. The result becomes a new layer with a layer mask, or the selection.")
CUTOUT_MISSING = ("No cut-out model found: download birefnet.safetensors, rmbg-2.0.safetensors or the SAM 3 file in the gear "
                  "window, Models, Cut out & Preview.")
PICK_MISSING = ("SAM 3 needs sam3.1_multiplex_fp16.safetensors (1.7 GB) in ComfyUI's models/checkpoints: download it in the "
                "gear window, Models, Cut out & Preview.")
PICK_NO_NODE = "SAM 3 needs a newer ComfyUI with the SAM 3 nodes (SAM3_Detect): update ComfyUI."
CUT_NOT_IN_RUN = "Not while a run is on."     # Cut out (scissors and slots) is grey during a run or a queue job (user 23.11.)
HISTORY_UNDO_TIP = "Back to the state before the last generation."
HISTORY_REDO_TIP = "Brings the AI edit back after an Undo."
# closing PxC by hand while a run of the window is on (user 25.11., choice "Ask when closing PxC"): a small PxC window
# whose buttons say what they do, no explanation in the text (window test 26.11., choice A)
CLOSE_RUN_TITLE = "Close PxC"
CLOSE_RUN_ASK = "A run is still going in ComfyUI."
CLOSE_RUN_STOP, CLOSE_RUN_FINISH, CLOSE_RUN_KEEP = "Stop run & close", "Close & let it finish", "Keep open"
CLOSE_RUN_FINISH_TIP = "ComfyUI finishes the run; its result is not placed in PhotoCraft."
CLOSE_SURE_ASK, CLOSE_SURE_CLOSE = "Are you sure you want to close PxC?", "Close"     # X with no run (user 26.11.)
NO_LLM_MODES = ("outpaint", "remove", "sketch", "scribble", "layout", "bbox_prompt") + SCALE_MODES   # no "Enhance my Prompt with LLM" row: fixed or ready-made prompts (user 30.10.);
# Sketch: the upsampler always runs with Flux 3, Flux 2 and Qwen, Fibo never has one (user 10.11.)
EDIT_MODES = ("edit", "multi_edit", "sketch", "scribble")     # the window modes behind the one function button Edit (its tabs)
LLM_TIP = "Describe Canvas: describes the picture in PhotoCraft and puts the text in front of your prompt. Ctrl+Z undoes it."   # the Describe Canvas button (user 3.11.)
STYLES_TIP = "Prompt Templates: pick a style or one of your saved prompts."
SAVE_PROMPT_TIP = "Save prompt: keeps the text of the prompt under a name; find it under Prompt Templates > Custom prompts."   # the Save button next to Describe Canvas (user 11.11.)
SET_STYLE_MODES = ("edit", "sketch")   # Styles sets the whole sentence here instead of adding to it (plan B, 10.11.; Edit image: its field is not filled on opening)
STYLE_KEY = "style_"                # settings.json: the style chosen last per mode ("style_sketch")
LIVE_TIP = "Shows the picture while it is being made, under PxC. It goes away when the result is in PhotoCraft."
ERROR, ERROR_TEXT = "#e5484d", "#ffc2c2"
DONE_GREEN = "#39A95D"      # only the word "Done" above the bar
def _dpi_aware() -> None:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # system DPI aware (Windows 8.1+)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def duration_text(seconds: float) -> str:
    """"23 s", "1 min 05 s"."""
    s = max(0, round(seconds))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def made_text(layers: int, documents: int = 0) -> str:
    """What a run left in PhotoCraft, for the "Done" line: "created 2 layers"; Upscale opens new documents instead of
    adding layers, so it says "opened 1 new document" (it said "created 0 layers" before)."""
    if documents and not layers:
        return f"opened {documents} new document{'s' if documents != 1 else ''}"
    return f"created {layers} layer{'s' if layers != 1 else ''}"


def zoom_text(zoomed, total: int = 1) -> str:
    """Insert reference (T1 N5, user 5.12.): the hint after "Done" when the model zoomed or moved the picture beyond the box
    (bridge `zoomed`, the variants by number); "" when none did."""
    zoomed = sorted({int(z) for z in (zoomed or ())})
    if not zoomed:
        return ""
    which = "" if total <= 1 else " in " + ", ".join(f"#{z}" for z in zoomed)
    return f" · the picture around the box moved{which}: run it again with a new seed"


def scale_text(v) -> str:
    """The upscale factor as the drop-down shows it: "x 1.5", "x 2"."""
    try:
        return "x " + f"{float(v):g}"
    except (TypeError, ValueError):
        return "x 2"


def parse_list(text: str, cast) -> list:
    """"1024, 1224 1536" -> [1024, 1224, 1536]; whatever is not a number is skipped."""
    out = []
    for part in str(text).replace(";", ",").replace(" ", ",").split(","):
        try:
            if part.strip():
                out.append(cast(part.strip().replace(",", ".")))
        except ValueError:
            pass
    return out


def sweep_requests(req: Request, res_list: list, ctx_list: list) -> list[Request]:
    """The runs of a comparison: the same request (and the same seed) once per base res / context value."""
    import dataclasses
    runs = []
    for rs in res_list or [None]:
        for cx in ctx_list or [None]:
            parts = ([f"res {rs}"] if rs else []) + ([f"ctx {cx:g}"] if cx is not None else [])
            runs.append(dataclasses.replace(req, base_res=rs or req.base_res, context=cx if cx is not None else req.context,
                                            label=" ".join(parts)))
    return runs


PREVIEW_MAX_H = 210  # the live preview is at most this high before the display scaling, landscape too (a tall picture gets narrower; user 30.10.: 300 was too high, now 70 %)
CHIP_LINE = "#686868"     # the grey grid lines between the model chips (11.12.: no gaps, adjacent chips share one 1 px line)
CHIP_PAD_X = 0           # inner side padding of a chip (Chip.Toolbutton; the settings window's tabs since the head has two list chips, 20.11.)
# macOS (Mac VM 8.12.): the arrow stayed cut off at the chip's right edge even with 8 px more room: no arrow there
# (user: "notfalls kann man sie auf macos dort ausblenden")
PICK_ARROW = "" if hostos.IS_MAC else " ▾"  # (thin space: at 100 % "Fibo 2.0 Edit Turbo" fits half the window, 20.11.) the arrow of the function and model chips in the head, as on the variants piece of Generate
# the strip under a prompt field you drag to resize it: 7 px; 12 on macOS (Mac VM 8.12.: "I can't find the pixels where
# it works"); the Layout window's upright strip between list and canvas 5 and 9
GRIP_PX = 12 if hostos.IS_MAC else 7
VGRIP_PX = 9 if hostos.IS_MAC else 5
PICK_GAP = 3                # px between the function chip and the model chip (user 20.11.; 6 -> 3 narrower, 20.11.)
PICK_PAD_X = 4              # inner side padding of the two head chips (20.11.)
PICK_ICON = 0.9             # the symbols in the function list: 90 % of the chip's, so the rows have a little room between them (user 20.11.)
PICK_ICON_GAP = 6           # px between a symbol and its text in the function list (user 20.11.: the room was too wide)
PICK_CHOSEN = "#5ba3f5"     # the chosen entry of the function / model list: light blue (not bold) instead of a dot (user 20.11.)
MODEL_PICK_EMPTY = "Choose a model"     # the model chip while no model is chosen


class PickItem:
    """One entry of the function or model chip's list in the head (user 20.11.: two chips with a list instead of the function
    buttons and the model chips). It keeps what the buttons had: the text, "normal" / "disabled", whether it is listed at all
    (shown) and, for a model, whether its files are missing (red, ui_settings._update_tabs). rb["state"] and
    rb.cget("state") answer like the former radio buttons did."""

    def __init__(self, text: str):
        self.text, self.state, self.shown, self.missing = text, "normal", True, False
        self.dim = False      # grey but clickable: it does not fit the other chip, a click switches that one too (user 20.11.)

    def configure(self, **kw):
        for k, v in kw.items():
            setattr(self, k, str(v) if k == "state" else v)

    config = configure

    def cget(self, key: str):
        return getattr(self, key)

    __getitem__ = cget

MIN_W = 333  # the window's fixed width (it cannot be resized; the height follows the content); 380 until 6.11. (now: the model chips, 3 columns of "Fibo 2.0 Edit Turbo", need 555 px at 175 %)


__all__ = [
    "RANDOM_SEED_TIP",
    "PICK_MISSING",
    "PICK_NO_NODE",
    "later",
    "idle",
    "focus_back",
    "focus_on_click",
    "stay_above",
    "focus_owner",
    "holds_focus",
    "cancel_later",
    "NO_NATIVE_MODELS",
    "ADV_TIP",
    "LORA_FOLD_TIP",
    "LORA_FOLD_EMPTY_TIP",
    "STEPS_GAP",
    "NATIVE_KEEP_MODES",
    "T2I_MODES",
    "PROMPT_PADX",
    "PROMPT_PADY",
    "HEADER_PT",
    "HEADER_GAP",
    "sign_font",
    "widen_dropdown",
    "mark_chosen",
    "VARIANTS_GROW_MAX",
    "PL_GAP_OPEN",
    "PL_GAP_CLOSED",
    "ADD_QUEUE_SHORT",
    "GO_WIDTH_CH",
    "SAVE_PAGE_TIP",
    "LOAD_STD_TIP",
    "GO_STOP_TEXT",
    "GO_STOP_RUN_TEXT",
    "STOP_BATCH_TEXT",
    "GO_TIP",
    "GO_STOP_TIP",
    "GO_STOP_RUN_TIP",
    "GO_COL_STOP_RUN",
    "GO_COL_STOP_ALL",
    "GO_ROW_GAP_PX",
    "ADD_QUEUE_TEXT",
    "ADD_QUEUE_TIP",
    "VARIANTS_QUEUED",
    "STOP_RUN_TIP",
    "STOP_ALL_TIP",
    "QUEUE_WINDOW_MODES",
    "QUEUE_LOCKED",
    "QUEUE_OTHER_FN",
    "QUEUE_NOTHING",
    "QUEUE_FN_NAMES",
    "FN_NAMES",
    "QUEUE_NO_BBOX",
    "GO_COL_GAP",
    "STOP_GUARD_S",
    "EDTAB_PADX",
    "ERR_BADGE_PX",
    "GEN_MP_TIP",
    "DOWNSIZE_TIP",
    "SAVE_IMAGE_KEY",
    "SAVE_COMFY_OUTPUT",
    "SAVE_COMFY_UNKNOWN",
    "SAVE_AUTO_LABEL",
    "SAVE_AUTO_TIP",
    "LOAD_IMAGE_TITLE",
    "LOAD_IMAGE_FROM",
    "LOAD_IMAGE_PROMPT",
    "LOAD_IMAGE_ALL",
    "LOAD_IMAGE_NONE",
    "LOAD_IMAGE_TIP",
    "REF_MP",
    "REF_MAX_MP",
    "NATIVE_MP",
    "NATIVE_MP_EDIT",
    "NATIVE_MP_EXPAND",
    "native_mp_default",
    "native_max_mp",
    "NATIVE_MAX_BY_VRAM",
    "native_default",
    "NATIVE_OFF_MODES",
    "REF_NATIVE_DEFAULT",
    "expand_mp",
    "EXPAND_MP",
    "NATIVE_MAX_MP",
    "NATIVE_LABEL",
    "NATIVE_LABEL_SEL",
    "NATIVE_SEL_MODES",
    "NATIVE_TIP_SEL",
    "NATIVE_TIP_WARN",
    "NATIVE_TIP_EXPERIMENTAL",
    "NATIVE_TIP",
    "REF_NATIVE_TIP",
    "NATIVE_TIP_CANVAS",
    "COPY_CANVAS_KEY",
    "NATIVE_TIP_END",
    "START_DENOISE_TIP",
    "json",
    "os",
    "queue",
    "random",
    "re",
    "threading",
    "time",
    "tk",
    "datetime",
    "Path",
    "messagebox",
    "simpledialog",
    "ttk",
    "cfgmod",
    "models",
    "winlink",
    "Bridge",
    "BridgeError",
    "Request",
    "mask_is_used",
    "prompt_phase_nodes",
    "Cancelled",
    "ComfyError",
    "ComfyUI",
    "PhotoCraft",
    "PhotoCraftError",
    "ThinScrollbar",
    "Slider",
    "VALUE_W",
    "FEATHER_MAX",
    "SLIDER_W",
    "ValueBox",
    "parse_number",
    "number_typed_ok",
    "SelectableLabel",
    "steps_typed_ok",
    "cfg_typed_ok",
    "seed_typed_ok",
    "SEED_DIGITS",
    "WRITER_SEED_DEFAULT",
    "REROLL_TIP",
    "REROLL_EVERY_TIP",
    "ENHANCE_FIXED_TIP",
    "REROLL_GAP_PX",
    "workflows_tags",
    "FLUX2_SCHEDULER",
    "GenParams",
    "has_upscale_slot",
    "list_templates",
    "load_template",
    "bypass_lora",
    "lora_strength",
    "lora_switches",
    "lora_tip",
    "resolve",
    "sampler_values",
    "stage_info",
    "stage_switches",
    "writer_model",
    "writer_name",
    "FILL_CONTEXT",
    "MODE_LABELS",
    "OLD_MODE_LABELS",
    "SHORT_MODES",
    "EXPAND_HINT",
    "HINT_TEXT",
    "BUILTIN",
    "PROMPT_LINES", "NEG_LINES", "NEG_MIN_LINES",
    "LAYER_MASKS",
    "layer_mask_key",
    "word_left",
    "word_right",
    "_arrow_icon",
    "icon_image",
    "SLOT_ART",
    "Tooltip",
    "wheel_up",
    "bind_wheel",
    "ENHANCE_TIP",
    "WINDOW_BORDER",
    "enhance_tip",
    "ENHANCE_REROLL_TIP",
    "LORA_TIP",
    "STEPS_FIXED_TIP",
    "STAGE_TIP",
    "FONT",
    "font",
    "set_font_scaling",
    "CLIP_DEFAULT",
    "BG",
    "PANEL",
    "FIELD_BG",
    "TIP_BG",
    "TIP_FG",
    "TIP_BORDER",
    "tip_label",
    "NA_RED",
    "FG",
    "MUTED",
    "ACCENT",
    "ON_ACCENT",
    "ACCENT_TEXT",
    "DISABLED",
    "SCALE_MODES",
    "NO_LLM_MODES",
    "EDIT_MODES",
    "CUTOUT_TIP",
    "CUTOUT_MISSING",
    "CUT_NOT_IN_RUN",
    "HISTORY_UNDO_TIP",
    "HISTORY_REDO_TIP",
    "CLOSE_RUN_ASK",
    "CLOSE_RUN_TITLE",
    "CLOSE_RUN_STOP",
    "CLOSE_RUN_FINISH",
    "CLOSE_RUN_KEEP",
    "CLOSE_RUN_FINISH_TIP",
    "CLOSE_SURE_ASK",
    "CLOSE_SURE_CLOSE",
    "UNDO_HIDE_MODES",
    "LIVE_TIP",
    "LLM_TIP",
    "STYLES_TIP",
    "SAVE_PROMPT_TIP",
    "SET_STYLE_MODES",
    "STYLE_KEY",
    "PAGE_NOT_SAVED",
    "PREVIEW_MAX_H",
    "ERROR",
    "ERROR_TEXT",
    "DONE_GREEN",
    "conn_status",
    "set_dot",
    "_dpi_aware",
    "duration_text",
    "made_text",
    "zoom_text",
    "scale_text",
    "parse_list",
    "sweep_requests",
    "MIN_W",
    "CHIP_LINE",
    "CHIP_PAD_X",
    "PICK_ARROW",
    "grip_font",
    "corner_grip",
    "PICK_GAP",
    "GRIP_PX",
    "VGRIP_PX",
    "PICK_PAD_X",
    "PICK_ICON",
    "PICK_ICON_GAP",
    "PICK_CHOSEN",
    "MODEL_PICK_EMPTY",
    "PickItem",
]
