"""Layout to Image (LB1, user 30.11.; docs/plan/layout-boxen.md): the row under the prompt (Draw layout)
and the Layout window. On a black canvas in the shape of the picture in PhotoCraft each box is a neon outline, the chosen
one solid with handles, the others dashed; the list beside it has the same colours. Choosing (user 30.11., W-A): a click
takes the smallest box at the point, Alt+click the next one under it, the number in a box, Tab and the list take one
directly. A drag inside draws a new box, also inside another one (a drag on a big background box would otherwise move it);
a drag on a box's number or outline moves it, on the chosen box's handles resizes it (Ctrl+drag always draws, like the KJNodes box editor). Under the canvas the fields of the chosen box (type, description, text, tags, colours);
the JSON of the whole layout can be opened and edited (3B). Every change is kept at once (6C), Templates saves it under a
name. Since 1.12. evening: a drag inside a box moves it (Ctrl+drag draws), each box shows its number and type, the list
sorts by drag and drop and gets narrower by its strip, colours come from PxC's own picker (colorpick.py). The logic without
Tk is pccomfy/layout.py, the graph part workflows.add_box_layout."""
from __future__ import annotations

import copy
import queue
import threading
import types
import tkinter.font as tkfont

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from . import colorpick, config as cfgmod, hostos, jobqueue, layout as lay, manifest, spacing
from .gui_theme import SMALL_ICON_PX
from .popmenu import PopMenu

LAYOUT_SIDE = 520             # the long side of the canvas when the window opens (px before scaling)
LAYOUT_SIDE_MIN, LAYOUT_SIDE_MAX = 300, 1100
LAYOUT_DRAG = 4               # px the mouse moves before a press counts as a drag
LAYOUT_HANDLE = 4             # half the side of a handle (px before scaling)
LAYOUT_GRAB = 7               # how near a handle counts (px before scaling)
LAYOUT_WORDS_MIN_W = 120       # px before scaling: the words of a narrower box wrap at this width, past its edge (G26)
CTRL_MASK = 0x4 | (0x8 if hostos.IS_MAC else 0)      # the Control (macOS: also Command) bit of an event's state
LAYOUT_UNDO = 60              # steps Ctrl+Z goes back
LAYOUT_POLL_MS = 60
LAYOUT_CANVAS_BG = "#000000"
LAYOUT_BUTTON = "Draw layout"                 # no "…" and no ✕ beside it (G15, user 3.12.)
LAYOUT_BUTTON_TIP = "Opens the Layout window (L): draw boxes where objects, figures and texts go."
LAYOUT_CLEAR_TIP = "Removes every box (Ctrl+Z in the Layout window brings them back)."
LAYOUT_NO_MODEL = "Layouts work with MOSS Image, Ideogram 4 and Flux 3 Klein."   # wording: user 4.12. (B)
LAYOUT_NO_NODE = "Layouts need a newer ComfyUI-KJNodes: update it in ComfyUI, then restart ComfyUI."
LAYOUT_EMPTY = "Draw at least one box first (Draw layout)."
# the tips are only behind the "?" top left beside Output (G13, user 2.12.: the hint line below set the window's minimum
# width); one tip per line with a bullet (user 3.12.: "die tipps bitte mit bullet points in zeilen")
LAYOUT_TIPS = (
    "Drag on the empty canvas: draw a box",
    "Ctrl+drag: draw a box over another box",
    "Click a box: choose it (Alt+click: the box underneath)",
    "Drag a box: move it; drag its handles: resize it",
    "Double-click a box: type its description (Ctrl+Enter keeps it, Escape drops it)",
    "Delete: remove the chosen box",
    "Arrow keys: nudge it; Tab: the next box",
    "Ctrl+C / Ctrl+V: copy and paste a box; Ctrl+D: duplicate it",
    "Ctrl+Z: undo",
)
LAYOUT_HINT_TIP = "\n".join("• " + t for t in LAYOUT_TIPS)
LAYOUT_NO_PICTURE = "No picture open in PhotoCraft: the canvas is square for now."
LAYOUT_PROMPT_TIP = "What the whole picture shows. The boxes say what goes where."
LAYOUT_PROMPT_PLACEHOLDER = ("Describe the scene and its style here. "
                             "Draw what goes where in the Layout window.")   # the main window's field (user 1.12. evening)
LAYOUT_TITLE = "Layout to Image"   # the window's title (user 1.12. evening, was "Layout")
LAYOUT_MENU = "Templates ▾"        # saved layouts, named and laid out like the KJNodes box editor (user 1.12. evening)
LAYOUT_MENU_TIP = "Save this layout as a template, or load, insert, overwrite or delete a saved one."
LAYOUT_TPL_SAVE = "Save as…"      # without the "+" of KJNodes (user 1.12. evening)
LAYOUT_TPL_NAME = "Name of the template:"
LAYOUT_MIN_TIP = "Minimise: only this header stays. Click again to show the Layout window."
LAYOUT_UNMIN_TIP = "Show the Layout window again."
# the hints inside the fields, worded like the KJNodes box editor (user 1.12. evening: no labels, the hint in the box)
LAYOUT_TEXT_HINT = "text to render (verbatim)"
LAYOUT_DESC_HINT = "caption: what this box looks like"
LAYOUT_STYLE_HINT = "caption: how the words look (optional)"
LAYOUT_TAGS_HINT = "tags, comma separated (optional)"
LAYOUT_META_HINT = "tags for the whole picture, comma separated (optional): poster, photograph"
LAYOUT_JSON_SHOW, LAYOUT_JSON_HIDE = "Show JSON", "Hide JSON"
LAYOUT_JSON_COPY_TIP = "Copies the JSON of the whole layout."
LAYOUT_OUTPUT_TIP = "Output: compact JSON (what the model is given) or indented."
LAYOUT_GRID_TIP = "Guides on the canvas (thirds, grid, golden ratio), the grid size and snap to grid."
LAYOUT_TEXTMENU_TIP = "The words in the boxes: show or hide, their size, and how strongly the boxes are filled."
LAYOUT_SNAP_TIP = "Boxes move and resize in whole grid cells. Works while Grid shows the grid."   # G14, user 3.12.
LAYOUT_LINES = {"thirds": (1 / 3, 2 / 3), "golden": (0.382, 0.618)}   # the guide lines, share of the side
LAYOUT_GUIDES = (("none", "No guide"), ("thirds", "Thirds"), ("grid", "Grid"), ("golden", "Golden ratio"))
LAYOUT_GRID_RANGE = (4, 32)        # Grid size slider: cells along the shorter side (user 1.12. evening: sliders like KJNodes)
LAYOUT_FONT_RANGE = (8, 20)        # Font size slider: pt of the words in the boxes
LAYOUT_RECHECK_MS = 1500           # how often the Layout window asks PhotoCraft for the shape of the picture in front
LAYOUT_GO_MS = 300                 # how often its Generate follows the PxC window's (Generate / Add to queue)
LAYOUT_FULL = 0.98                 # a box at least this wide and high covers the whole canvas: a drag in it draws (KJNodes)
LAYOUT_BOXCOL = "Box colour"          # the title of the picker window (no button of this name any more, G12, user 2.12.)
LAYOUT_BOXCOL_TIP = ("The colour of this box, one per box: the frame shows it, and MOSS Image and Ideogram 4 give the object "
                     "this colour. Click to change it (click again to close the picker), right-click to remove it. Without "
                     "one the frame has a neon colour of its own, which the model is not told.")
LAYOUT_BOXCOL_SWATCH_TIP = "{c}: the object gets this colour. Click to change (click again to close), right-click to remove."
LAYOUT_BOXCOL_FLUX3_TIP = ("Flux 3 Klein does not take box colours: the frame keeps its colour, the picture does not get it. "
                           "Switch to MOSS Image or Ideogram 4 to colour objects.")
# beside the swatch (G38, user 7.12.: "es muss klarer werden dass die voreingestellten farben keine auswirkung haben"); user 7.12.:
# without a colour of its own the swatch shows the neon frame colour, which the model is not told; with one, it goes onto the object
LAYOUT_BOXCOL_NOTE = "Has no effect on the picture until you choose a color"   # user 8.12. (G38), his words
LAYOUT_BOXCOL_NOTE_OWN = "This colour goes onto the object"
LAYOUT_BOXCOL_NOTE_FLUX3 = "Flux 3 ignores the box colours"      # Flux 3: the swatch grey (user 4.12.)
LAYOUT_BOXCOL_OFF = "#5c5c5c"                                    # the grey swatch at Flux 3
LAYOUT_GO_TIP = "Generate with this layout (like Generate in the PxC window)."
LAYOUT_QUEUE_TIP = "A run is on: this layout waits in the queue and runs after it (like Add to queue in the PxC window)."
LAYOUT_FILLS = (("none", "No fill", ""), ("light", "Light", "gray12"), ("medium", "Medium", "gray25"),
                ("strong", "Strong", "gray50"))         # Tk has no see-through fill: a stipple pattern
LAYOUT_VIEW = {"compact": True, "guide": "none", "grid": 10, "snap": False, "labels": True, "font": 9, "fill": "none"}
LAYOUT_TPL_NONE = "No templates saved."
LAYOUT_TPL_LOAD = "Load (replaces everything)"
LAYOUT_TPL_INSERT = "Insert its boxes only"
LAYOUT_TPL_OVERWRITE = "Save current (overwrite)"
LAYOUT_TPL_DELETE = "Delete template"
LAYOUT_LIST_W = 240                # the box list's width at the start (px before scaling); dragged narrower or wider, kept
LAYOUT_LIST_W_MAX = 600
LAYOUT_LIST_TIP = ("Click to choose a box, double-click to type its description, drag a row up or down to change the "
                   "order.")
LAYOUT_STYLE_TIP = "Optional: how the words look, like \"red neon letters\"."
LAYOUT_NO_DESC = "(no description)"
LAYOUT_WARN_DESC = "Box {n} has no description: the model guesses what goes there."
LAYOUT_WARN_DESCS = "Boxes {n} have no description: the model guesses what goes there."
LAYOUT_WARN_TEXT = "Text box {n} has no words."
LAYOUT_EDIT_MIN = (70, 42)     # the least size of the field a double-click opens in a box (px before scaling; KJNodes)
LAYOUT_PROMPT_LINES = 3      # the Layout window's prompt field at the start (its strip makes it taller, kept)
LAYOUT_META_TIP = "Optional: tags for the whole picture, comma separated, like \"poster, photograph\"."
LAYOUT_DESC_TIP = "What is in this box, like \"red vintage car, side view\"."
LAYOUT_TEXT_TIP = "The exact words this text box shows in the picture."
LAYOUT_TAGS_TIP = "Optional: keywords for how it looks, comma separated, like \"metallic, glossy\"."
LAYOUT_JSON_TIP = "The whole layout as text: edit it and press Apply JSON."
LAYOUT_TYPE_TIPS = {"object": "A thing or a background area.", "character": "A person, animal or figure.",
                    "text": "Words that appear in the picture: type them in Text."}


class _Hint:
    """A grey hint inside an empty field, gone as soon as the field has any text, also while it has the keyboard (sixth
    round, user 1.12. evening: the freshly drawn box gets the keys in its caption field and showed no hint; like KJNodes).
    It sits a little right of the text cursor. `focus(widget)`: how the window gives a field the keys (a click on the hint
    goes to its field)."""

    def __init__(self, entry, var, text: str, focus):
        self.entry, self.var = entry, var
        self.label = tk.Label(entry, text=text, fg=DISABLED, bg=PANEL, bd=0, padx=0, pady=0, anchor="w", cursor="xterm",
                              font="TkDefaultFont")
        self.label.bind("<Button-1>", lambda e: (focus(entry), "break")[1])
        entry.bind("<FocusIn>", lambda e: self.update(), add="+")
        entry.bind("<FocusOut>", lambda e: self.update(), add="+")
        var.trace_add("write", lambda *a: self.update())
        self.update()

    def set_text(self, text: str):
        if str(self.label.cget("text")) != text:
            self.label.configure(text=text)

    def update(self):
        try:
            show = not self.var.get()
        except tk.TclError:
            show = False
        try:
            if show and not self.label.winfo_manager():
                self.label.place(x=6, rely=0.5, anchor="w")
            elif not show and self.label.winfo_manager():
                self.label.place_forget()
        except tk.TclError:
            pass


def _is_field(widget, classes) -> bool:
    """`widget` is one of the Tk classes `classes` (a text field takes its own keys)."""
    try:
        return str(widget.winfo_class()) in classes
    except (AttributeError, tk.TclError):
        return False


class LayoutWinMixin:
    # ---------- the layout in use ----------

    def _layout_get(self) -> dict:
        if "_ly_layout" not in self.__dict__:
            self._ly_layout = lay.load_last(cfgmod.get_setting)
        return self._ly_layout

    def _layout_set(self, new: dict, undo: bool = True):
        """The layout becomes `new` (kept at once in the settings); `undo`: the old one goes on the Ctrl+Z stack."""
        old = self._layout_get()
        new = lay.clean(new)
        if new == old:
            return
        if undo:
            stack = self.__dict__.setdefault("_ly_undo", [])
            stack.append(copy.deepcopy(old))
            del stack[:-LAYOUT_UNDO]
        self._ly_layout = new
        try:
            lay.save_last(cfgmod.set_setting, new)
        except OSError:
            pass
        n = len(new["boxes"])
        if getattr(self, "_ly_sel", None) is not None and self._ly_sel >= n:
            self._ly_sel = n - 1 if n else None
        self._update_layout_row()
        self._ly_refresh()

    def _layout_reason(self) -> str:
        """Why Layout to Image cannot run with the chosen model ("" = it can)."""
        m = self._model()
        if m is None or "layout" not in m.modes:
            return LAYOUT_NO_MODEL
        inv = getattr(self, "inv", None)
        missing = getattr(inv, "missing_nodes", None)
        if missing is not None and missing(manifest.mode_nodes(m.key, "layout")):
            return LAYOUT_NO_NODE
        return ""

    def _layout_builder(self) -> str:
        m = self._model()
        return lay.BUILDERS.get(m.key, "") if m else ""

    # ---------- the row under the prompt ----------

    def _build_layout_row(self, parent):
        # over the prompt field, as wide as the field, with the Layout to Image symbol (G29, user 3.12.: "oben über das
        # promptfeld geben, und ein icon dazu. klarer machen", choice "Breite des Promptfelds")
        f = self.f_layout = ttk.Frame(parent)
        self._icons["layout_btn"] = self._icon("fn-layout", px=round(SMALL_ICON_PX * 0.9))
        self.b_layout = ttk.Button(f, text=LAYOUT_BUTTON, image=self._icons["layout_btn"], compound="left",
                                   style="TButton", command=self.toggle_layout)
        self.b_layout.pack(fill="x")
        self.tt_layout = Tooltip(self.b_layout, LAYOUT_BUTTON_TIP)     # Clear all is in the Layout window (G15, user 3.12.)

    def _update_layout_row(self):
        f = getattr(self, "f_layout", None)
        if f is None:
            return
        want = self.v_mode.get() == "layout"
        try:
            if want and not f.winfo_manager():
                # the prompt box's side margins: from its left edge to the right edge of the icon column, as the chips
                # above (user 5.12.)
                try:
                    side = self.f_prompt.pack_info()["padx"]
                    side = (int(side),) * 2 if isinstance(side, int) else tuple(int(v) for v in side)
                    padx = tuple(spacing.Keep(v) for v in side)     # already pixels: not scaled again
                except (tk.TclError, TypeError, KeyError, ValueError):
                    padx = 10            # the stubbed Tk of the tests
                f.pack(fill="x", padx=padx, pady=(0, 6), before=self.f_ptop)
                if getattr(self, "_sized", False):
                    self.root.after_idle(self._fit_height)
            elif not want and f.winfo_manager():
                f.pack_forget()
                if getattr(self, "_sized", False):
                    self.root.after_idle(self._fit_height)
            reason = self._layout_reason() if want else ""
            self.b_layout.configure(state="disabled" if reason else "normal")
            self.tt_layout.text = LAYOUT_BUTTON_TIP + ("\n\n" + reason if reason else "")
            if self._alive(getattr(self, "_layout_win", None)):
                self._ly_fill_fields()      # another model: the box types and the colour swatch follow it (Flux 3 grey)
        except (tk.TclError, AttributeError):
            pass

    def _layout_clear_all(self):
        cur = self._layout_get()
        if cur["boxes"]:
            self._ly_sel = None
            self._layout_set({**cur, "boxes": []})

    # ---------- the window ----------

    def toggle_layout(self):
        """The button "Draw layout" (G39, user 7.12.): a second click closes the Layout window again."""
        if self._alive(getattr(self, "_layout_win", None)):
            self._ly_close()
        else:
            self.open_layout()

    def open_layout(self):
        win = getattr(self, "_layout_win", None)
        if self._alive(win):
            self._raise_small(win)
            return
        reason = self._layout_reason()
        if reason:
            self._status(reason, error=True)
            return
        win, body = self._small_window(LAYOUT_TITLE, self._ly_close, at="settings")
        self._layout_win = win
        # minimise like the PxC window (user 1.12. evening): the button left of ✕, a double-click on the header
        self._ly_min = False
        self.b_ly_min, self.tt_ly_min = self._small_min_button(win, self._ly_toggle_min, LAYOUT_MIN_TIP)
        self._small_lock_button(win, "layout")      # left of the minimise button (user 9.12.)
        self._ly_sel = None if not self._layout_get()["boxes"] else 0
        self._ly_mode = None            # what a drag does: ("draw", x, y) / ("move", i, box) / ("resize", i, handle, box)
        self._ly_press = None
        self._ly_rubber = None
        self._ly_side = self.__dict__.get("_ly_side", LAYOUT_SIDE)
        self._ly_aspect = self.__dict__.get("_ly_aspect", 1.0)
        self._ly_filling = False        # the fields are being filled from the box: no change back
        self._ly_q = queue.Queue()
        self._ly_asking = self._ly_sized = False
        self._ly_gen = self.__dict__.get("_ly_gen", 0) + 1   # the loops of an earlier window end

        # the bar on top, like the KJNodes box editor: Output ▾, Grid ▾, Text ▾, Clear all and Templates ▾, all on the right
        # of one row; no "Prompt" heading under it (sixth round, user 1.12. evening)
        bar = self.f_ly_bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, self._px(6)))
        self.b_ly_menu = ttk.Button(bar, text=LAYOUT_MENU, style="SetSmall.TButton", command=self._ly_menu)
        self.b_ly_menu.pack(side="right")
        Tooltip(self.b_ly_menu, LAYOUT_MENU_TIP)
        b = self.b_ly_clear = ttk.Button(bar, text="Clear all", style="SetSmall.TButton", command=self._layout_clear_all)
        b.pack(side="right", padx=(0, self._px(4)))
        Tooltip(b, LAYOUT_CLEAR_TIP)
        # the "?" top left, beside Output ▾ (G13, user 2.12.): the tips of the drawing, larger and with a frame (user 1.12.)
        q = tk.Label(bar, text="?", bg=BG, fg=FG, font=font(10, bold=True), cursor="question_arrow", width=2,
                     highlightthickness=1, highlightbackground=MUTED, highlightcolor=MUTED, bd=0)
        q.pack(side="left", padx=(0, self._px(6)), fill="y")
        self.lbl_ly_q = q
        self.tt_ly_q = Tooltip(q, LAYOUT_HINT_TIP)
        self.b_ly_bar = {}
        for key, text, tip in (("text", "Text ▾", LAYOUT_TEXTMENU_TIP), ("grid", "Grid ▾", LAYOUT_GRID_TIP),
                               ("output", "Output ▾", LAYOUT_OUTPUT_TIP)):          # packed from the right: Output first
            b = ttk.Button(bar, text=text, style="SetSmall.TButton")
            b.configure(command=lambda k=key, w=b: self._ly_bar_menu(k, w))
            b.pack(side="right", padx=(0, self._px(4)))
            Tooltip(b, tip)
            self.b_ly_bar[key] = b

        # the prompt of the whole picture (user 1.12.: everything of Layout to Image can happen in this window); in the empty
        # field the grey placeholder of the PxC window's prompt in this function (sixth round)
        try:
            lines = max(3, min(30, int(cfgmod.get_setting("layout_prompt_h", LAYOUT_PROMPT_LINES))))
        except (TypeError, ValueError):
            lines = LAYOUT_PROMPT_LINES
        self.t_ly_prompt = self._text(body, lines)
        self.t_ly_prompt.pack(fill="x")
        grip = self.f_ly_pgrip = ttk.Frame(body, style="Grip.TFrame", height=self._px(GRIP_PX), cursor="sb_v_double_arrow")
        grip.pack(fill="x", pady=(1, 4))
        self._grip_drag(grip, self.t_ly_prompt, on_change=lambda n: cfgmod.set_setting("layout_prompt_h", n))
        Tooltip(grip, "Drag to resize the prompt field.")
        Tooltip(self.t_ly_prompt, LAYOUT_PROMPT_TIP)
        self.t_ly_prompt.insert("1.0", self.t_prompt.get("1.0", "end-1c"))
        self.t_ly_prompt.edit_reset()
        for ev in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            self.t_ly_prompt.bind(ev, lambda e: self._ly_idle(self._ly_prompt_changed), add="+")
        t = self.t_ly_prompt
        self.lbl_ly_ph = tk.Label(t, text=LAYOUT_PROMPT_PLACEHOLDER, fg=DISABLED, bg=PANEL, bd=0, padx=0, pady=0,
                                  font=t.cget("font"), cursor="xterm", justify="left", anchor="nw")
        self.lbl_ly_ph.bind("<Button-1>", lambda e: (self._ly_focus(t), "break")[1])
        t.bind("<FocusIn>", lambda e: self._ly_prompt_ph(focused=True), add="+")
        for ev in ("<FocusOut>", "<KeyRelease>"):
            t.bind(ev, lambda e: self._ly_prompt_ph(), add="+")
        t.bind("<Configure>", lambda e: self._ly_prompt_ph(), add="+")
        self._ly_prompt_ph()
        # Ctrl+Enter generates, Ctrl+Alt+Enter stops, as in the PxC window (user 1.12. evening); in the field without a new line
        for key, fn in (("<Control-Return>", self._ly_generate_key), ("<Control-KP_Enter>", self._ly_generate_key),
                        ("<Control-Alt-Return>", self._ly_stop_key)):
            hostos.bind_shortcut(self.t_ly_prompt, key, lambda e, f=fn: f())
            hostos.bind_shortcut(win, key, lambda e, f=fn: f())
        # the tags of the whole picture right under the prompt, the hint inside the field (user 1.12. evening)
        self.v_ly_meta = tk.StringVar(value="")
        e = self.e_ly_meta = ttk.Entry(body, textvariable=self.v_ly_meta)
        e.pack(fill="x", pady=(0, self._px(8)))
        Tooltip(e, LAYOUT_META_TIP)
        self.v_ly_meta.trace_add("write", lambda *a: self._ly_whole_changed())
        self.ph_ly = {"meta": _Hint(e, self.v_ly_meta, LAYOUT_META_HINT, self._ly_focus)}

        # the canvas and the list of the boxes
        mid = ttk.Frame(body)
        mid.pack(fill="x")
        self.cv_ly = tk.Canvas(mid, width=self._px(LAYOUT_SIDE), height=self._px(LAYOUT_SIDE), bg=LAYOUT_CANVAS_BG,
                               highlightthickness=1, highlightbackground="#5c5c5c", cursor="crosshair", takefocus=1)
        self.cv_ly.pack(side="left", anchor="n")
        side = self.f_ly_side = ttk.Frame(mid)
        side.pack(side="left", fill="y", padx=(self._px(10), 0))
        # a strip right of the list: drag it to make the list narrower or wider, down to its buttons (user 1.12. evening)
        vgrip = self.f_ly_vgrip = ttk.Frame(mid, style="Grip.TFrame", width=self._px(VGRIP_PX), cursor="sb_h_double_arrow")
        vgrip.pack(side="left", fill="y", padx=(self._px(4), 0))
        Tooltip(vgrip, "Drag to make the list of the boxes narrower or wider.")
        ttk.Label(side, text="Boxes (background first)").pack(anchor="w")
        btns = ttk.Frame(side)
        btns.pack(fill="x", side="bottom")
        self.lb_ly = tk.Text(side, width=1, height=14, wrap="word", bg=LAYOUT_CANVAS_BG, fg=FG, highlightthickness=1,
                             highlightbackground="#5c5c5c", relief="flat", font=font(9), cursor="arrow", padx=4, pady=2,
                             spacing1=2, spacing3=2, takefocus=0)
        self.lb_ly.pack(fill="both", expand=True, pady=(2, 4))
        self.lb_ly.tag_configure("chosen", background="#3a3a3a")
        self.lb_ly.tag_configure("drop", underline=True, background="#24476e")
        self.lb_ly.bind("<Button-1>", self._ly_list_click)
        self.lb_ly.bind("<B1-Motion>", self._ly_list_drag)
        self.lb_ly.bind("<ButtonRelease-1>", self._ly_list_drop)
        self.lb_ly.bind("<Double-Button-1>", self._ly_list_double)
        Tooltip(self.lb_ly, LAYOUT_LIST_TIP)
        self.lb_ly.configure(state="disabled")
        for text, cmd, tip in (("↑", lambda: self._ly_order(-1), "Earlier in the order (further back)."),
                               ("↓", lambda: self._ly_order(1), "Later in the order (further in front)."),
                               ("Duplicate", self._ly_duplicate, "A copy of the chosen box, a little offset (Ctrl+D)."),
                               ("Delete", self._ly_delete, "Removes the chosen box (Delete).")):
            b = ttk.Button(btns, text=text, style="SetSmall.TButton", command=cmd)
            b.pack(side="left", padx=(0, 4))
            Tooltip(b, tip)
        self._ly_btns = btns
        side.pack_propagate(False)
        try:
            w = int(cfgmod.get_setting("layout_list_w", LAYOUT_LIST_W))
        except (TypeError, ValueError):
            w = LAYOUT_LIST_W
        self._ly_list_w = w
        self._ly_set_list_w(w)
        vgrip.bind("<ButtonPress-1>", lambda e: setattr(self, "_ly_vgrip", (e.x_root, self._ly_list_w)))
        vgrip.bind("<B1-Motion>", self._ly_vgrip_move)
        vgrip.bind("<ButtonRelease-1>", lambda e: self._ly_vgrip_end())

        # the fields of the chosen box as in KJNodes (user 1.12. evening): the type switch, then the fields with their hint
        # inside and no label beside them (for a text box its words first), the tags and the colours always shown
        fields = self.f_ly_fields = ttk.Frame(body)
        fields.pack(fill="x", pady=(8, 0))
        fields.columnconfigure(0, weight=1)
        types = ttk.Frame(fields)
        types.grid(row=0, column=0, sticky="w", pady=(0, self._px(4)))
        self.v_ly_type = tk.StringVar(value="object")
        self.rb_ly_types = {}
        for k in lay.TYPES:
            # the small switches of PxC (grey, the chosen one filled blue and bold, like 1x/2x of Upscale; user 1.12. evening)
            rb = ttk.Radiobutton(types, text=lay.TYPE_LABELS[k], value=k, variable=self.v_ly_type,
                                 style="Small.Toolbutton", command=lambda: self._ly_field_changed("type"))
            rb.pack(side="left", padx=(0, self._px(2)), ipady=self._px(2))
            Tooltip(rb, LAYOUT_TYPE_TIPS[k])
            self.rb_ly_types[k] = rb
        # the colour of the box in the same row (sixth round, user 1.12. evening: "es ist kein neuer knopf, der vorhandene soll
        # dort hinkommen. eine farbe je kasten."): a swatch of the box's colour that opens the picker; G12 (user 2.12.: "entferne
        # den button box colour, das farbfeld alleine reicht. und erneuter klick darauf soll es schließen"): no button
        col = self.f_ly_colors = ttk.Frame(types)
        col.pack(side="left", padx=(self._px(12), 0))
        self.sw_ly_col = tk.Label(col, text="  ", bg=LAYOUT_CANVAS_BG, width=2, relief="flat", cursor="hand2",
                                  highlightthickness=1, highlightbackground="#5c5c5c")
        self.sw_ly_col.pack(side="left", fill="y")
        self.sw_ly_col.bind("<Button-1>", lambda e: self._ly_color_toggle(self.sw_ly_col))
        hostos.bind_right_click(self.sw_ly_col, lambda e: self._ly_color_remove(0))
        self.tt_ly_col = Tooltip(self.sw_ly_col, LAYOUT_BOXCOL_TIP)
        # what the colour does, beside the swatch (user 4.12.: "rechts von dem farbwähler"); at Flux 3 that it is ignored
        self.l_ly_colnote = ttk.Label(col, text=LAYOUT_BOXCOL_NOTE, foreground=MUTED, font=font(9))
        self.l_ly_colnote.pack(side="left", padx=(self._px(6), 0))
        self.v_ly_desc,self.v_ly_text, self.v_ly_tags = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.e_ly, self.tt_ly = {}, {}
        for var, key, tip, hint, row in ((self.v_ly_text, "text", LAYOUT_TEXT_TIP, LAYOUT_TEXT_HINT, 1),
                                         (self.v_ly_desc, "desc", LAYOUT_DESC_TIP, LAYOUT_DESC_HINT, 2),
                                         (self.v_ly_tags, "tags", LAYOUT_TAGS_TIP, LAYOUT_TAGS_HINT, 3)):
            ent = ttk.Entry(fields, textvariable=var)
            ent.grid(row=row, column=0, sticky="ew", pady=2)
            self.tt_ly[key] = Tooltip(ent, tip)
            var.trace_add("write", lambda *a, k=key: self._ly_field_changed(k))
            ent.bind("<Return>", lambda e: (self.cv_ly.focus_set(), "break")[1])
            self.e_ly[key] = ent
            self.ph_ly[key] = _Hint(ent, var, hint, self._ly_focus)

        # the JSON of the whole layout (3B: generated here, editable): "Show JSON" opens it, "Copy JSON" beside it
        # (user 1.12. evening)
        self.v_ly_json_open = tk.BooleanVar(value=False)
        jrow = ttk.Frame(body)
        jrow.pack(anchor="w", pady=(8, 0))
        self.b_ly_json = ttk.Button(jrow, text=LAYOUT_JSON_SHOW, style="SetSmall.TButton", command=self._ly_json_toggle)
        self.b_ly_json.pack(side="left")
        Tooltip(self.b_ly_json, LAYOUT_JSON_TIP)
        self.b_ly_json_copy = ttk.Button(jrow, text="Copy JSON", style="SetSmall.TButton", command=self._ly_json_copy)
        self.b_ly_json_copy.pack(side="left", padx=(self._px(4), 0))
        Tooltip(self.b_ly_json_copy, LAYOUT_JSON_COPY_TIP)
        self._ly_json_row = jrow
        self.f_ly_json = ttk.Frame(body)
        jt = ttk.Frame(self.f_ly_json)
        jt.pack(fill="both", expand=True)
        self.t_ly_json = tk.Text(jt, height=10, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                                 relief="flat", font=("Consolas", 9) if hostos.IS_WINDOWS else ("DejaVu Sans Mono", 9),
                                 undo=True)
        self.t_ly_json.pack(side="left", fill="both", expand=True)
        self.sb_ly_json = ThinScrollbar(jt, self.t_ly_json, self._px(6), BG, auto=True)
        jb = ttk.Frame(self.f_ly_json)
        jb.pack(fill="x", pady=(4, 0))
        ttk.Button(jb, text="Apply JSON", style="SetSmall.TButton", command=self._ly_json_apply).pack(side="left")
        self.lbl_ly_json = ttk.Label(jb, text="", style="Error.TLabel")
        self.lbl_ly_json.pack(side="left", padx=(8, 0))

        # a warning about empty boxes, then one line of hints (the whole text on "?") with Generate on its right (sixth round,
        # user 1.12. evening; user 1.12.: no Close, ✕ and Escape close)
        # the warning is packed only while it has text: empty it left a blank line above the hints (G10, user 2.12.)
        self.lbl_ly_warn = ttk.Label(body, text="", style="Error.TLabel", justify="left")
        hint = self.f_ly_hint = ttk.Frame(body)
        hint.pack(fill="x", pady=(8, 0))
        self.b_ly_generate = ttk.Button(hint, text="Generate", style="SetAccent.TButton", command=self.generate)
        self.tt_ly_generate = Tooltip(self.b_ly_generate, LAYOUT_GO_TIP)
        # Stop run and Stop all beside Generate, shown when the PxC window shows them (G10, user 2.12.: "bei layout to
        # image dann noch stop run und stop batch hinzufügen"); same texts, tooltips and commands
        self.b_ly_stop_run = ttk.Button(hint, text=GO_STOP_RUN_TEXT, style="SetSmall.TButton",
                                        command=lambda: self._stop_click(False))
        Tooltip(self.b_ly_stop_run, STOP_RUN_TIP)
        self.b_ly_stop_all = ttk.Button(hint, text=STOP_BATCH_TEXT, style="SetSmall.TButton",
                                        command=lambda: self._stop_click(True))
        Tooltip(self.b_ly_stop_all, STOP_ALL_TIP)
        self._ly_stops_shown = None
        self._ly_pack_go((False, False))

        grip = self._ly_corner = corner_grip(win, MUTED, 10, self._px(9))        # macOS: drawn (G54)
        grip.place(relx=1.0, rely=1.0, x=-2, y=-1, anchor="se")
        grip.bind("<ButtonPress-1>", self._ly_grip_start)
        grip.bind("<B1-Motion>", self._ly_grip_move)
        Tooltip(grip, "Drag to make the canvas larger or smaller.")

        cv = self.cv_ly
        cv.bind("<ButtonPress-1>", lambda e: self._ly_down(e, cycle=False))
        hostos.bind_shortcut(cv, "<Control-ButtonPress-1>", lambda e: self._ly_down(e, cycle=False, draw=True))   # like KJNodes (user 1.12.); Cmd+drag on macOS too
        cv.bind("<Alt-ButtonPress-1>", lambda e: self._ly_down(e, cycle=True))
        cv.bind("<B1-Motion>", self._ly_drag)
        cv.bind("<ButtonRelease-1>", self._ly_up)
        cv.bind("<Motion>", self._ly_hover)
        cv.bind("<Double-Button-1>", self._ly_edit_in_box)        # type the description in the box (user 1.12.)
        for key, fn in (("<Delete>", self._ly_delete), ("<BackSpace>", self._ly_delete),
                        ("<Tab>", lambda: self._ly_step(1)), ("<Shift-Tab>", lambda: self._ly_step(-1)),
                        ("<ISO_Left_Tab>", lambda: self._ly_step(-1)), ("<Control-d>", self._ly_duplicate),
                        ("<Control-D>", self._ly_duplicate), ("<Control-c>", self._ly_copy), ("<Control-C>", self._ly_copy),
                        ("<Control-v>", self._ly_paste), ("<Control-V>", self._ly_paste)):
            hostos.bind_shortcut(cv, key, lambda e, f=fn: (self._ly_trace("ly_key", e.widget, key=e.keysym), f(), "break")[2])
        for key, (dx, dy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            cv.bind(f"<{key}>", lambda e, d=(dx, dy): (self._ly_trace("ly_key", e.widget, key=e.keysym),
                                                       self._ly_nudge(*d, 1), "break")[2])
            cv.bind(f"<Shift-{key}>", lambda e, d=(dx, dy): (self._ly_nudge(*d, 10), "break")[1])
        hostos.bind_shortcut(win, "<Control-z>", lambda e: (self._ly_trace("ly_key", e.widget, key="Ctrl+z"), self._ly_undo_key(e))[1])
        hostos.bind_shortcut(win, "<Control-Z>", lambda e: (self._ly_trace("ly_key", e.widget, key="Ctrl+Z"), self._ly_undo_key(e))[1])
        win.bind("<ButtonPress>", self._ly_press_any, add="+")
        for name in (("Control_L", "Control_R", "Meta_L", "Meta_R", "Command_L", "Command_R") if hostos.IS_MAC
                     else ("Control_L", "Control_R")):
            try:
                win.bind(f"<KeyPress-{name}>", lambda e: self._ly_ctrl_key(True), add="+")
                win.bind(f"<KeyRelease-{name}>", lambda e: self._ly_ctrl_key(False), add="+")
            except tk.TclError:
                pass
        # where the keyboard goes (window test 1.12.: Delete, arrows and the Tags field did nothing in the real window, all of
        # it worked in a script): clicks, focus changes and keys into comfy-net.log, measured, not guessed
        win.bind("<ButtonPress>", lambda e: self._ly_trace("ly_click", e.widget), add="+")
        win.bind("<FocusIn>", lambda e: self._ly_trace("ly_focus_in", e.widget, frames=False), add="+")
        win.bind("<FocusOut>", lambda e: self._ly_trace("ly_focus_out", e.widget, frames=False), add="+")
        if not getattr(self, "_ly_keys_traced", False):
            self._ly_keys_traced = True
            self.root.bind_all("<KeyPress>", lambda e: self._ly_trace("ly_key", e.widget, key=e.keysym), add="+")
            self.root.bind("<ButtonPress>", self._ly_color_outside, add="+")      # a click in PxC: the picker is cancelled
        self._ly_trace("ly_open", win)

        self._ly_fit()
        self._ly_refresh()
        self._ly_ask_size()
        self._ly_go_follow()
        self._ly_focus(self.cv_ly)

    # ---------- the bar on top: Output ▾, Grid ▾, Text ▾ (like the KJNodes box editor, user 1.12. evening) ----------

    def _ly_view(self) -> dict:
        """How the canvas is shown and what the builder writes (kept in the settings): compact, guide, grid, snap,
        labels, font, fill. Read once, then kept (it is asked on every move of the mouse)."""
        got = self.__dict__.get("_ly_view_cache")
        if got is not None:
            return dict(got)
        v = dict(LAYOUT_VIEW)
        got = cfgmod.get_setting("layout_view", {}) or {}
        if isinstance(got, dict):
            for k, d in LAYOUT_VIEW.items():
                if k in got and isinstance(got[k], type(d)):
                    v[k] = got[k]
        if v["guide"] not in dict(LAYOUT_GUIDES) or v["fill"] not in [f[0] for f in LAYOUT_FILLS]:
            v.update(guide=LAYOUT_VIEW["guide"], fill=LAYOUT_VIEW["fill"])
        v["grid"] = max(2, min(64, int(v["grid"])))
        v["font"] = max(6, min(24, int(v["font"])))
        self._ly_view_cache = dict(v)
        return v

    def _ly_view_set(self, **changes):
        v = self._ly_view()
        v.update(changes)
        self._ly_view_cache = None
        try:
            cfgmod.set_setting("layout_view", v)
        except OSError:
            pass
        self._ly_draw()
        self._ly_fill_json(force=True)

    def _ly_bar_menu(self, key: str, button):
        """The menu of one button of the bar, drawn like every menu of PxC."""
        v = self._ly_view()
        kw = {"scale": getattr(self, "ui", 1.0)}
        menu = PopMenu(self._layout_win, **kw)
        self._ly_bar_vars = []          # kept alive while the menu is open

        def check(label, name, tip=None):
            var = tk.BooleanVar(master=self._layout_win, value=bool(v[name]))
            self._ly_bar_vars.append(var)
            menu.add_checkbutton(label=label, variable=var, tip=tip,
                                 command=lambda: self._ly_view_set(**{name: bool(var.get())}))

        def radios(target, name, items, after=None):
            var = tk.StringVar(master=self._layout_win, value=str(v[name]))
            self._ly_bar_vars.append(var)
            for value, label in items:
                target.add_radiobutton(label=label, variable=var, value=str(value),
                                       command=lambda val=value: (self._ly_view_set(**{name: val}), after and after()))

        def slider(label, name, rng):
            var = tk.IntVar(master=self._layout_win, value=int(v[name]))
            self._ly_bar_vars.append(var)
            menu.add_slider(label=label, variable=var, from_=rng[0], to=rng[1], resolution=1,
                            command=lambda val: self._ly_view_set(**{name: int(val)}))

        if key == "output":
            check("Compact JSON", "compact", "What the model is given. Off: indented, easier to read.")
        elif key == "grid":
            def snap_state():           # Snap to grid only while the grid is shown (G14, user 3.12.)
                if menu.winfo_exists():
                    menu.entryconfigure("Snap to grid",
                                        state="normal" if self._ly_view()["guide"] == "grid" else "disabled")
            radios(menu, "guide", LAYOUT_GUIDES, after=snap_state)
            menu.add_separator()
            slider("Grid size (cells)", "grid", LAYOUT_GRID_RANGE)       # sliders where KJNodes has them (sixth round)
            check("Snap to grid", "snap", LAYOUT_SNAP_TIP)
            snap_state()
        else:
            check("Show the words in the boxes", "labels")
            slider("Font size (pt)", "font", LAYOUT_FONT_RANGE)
            fill = PopMenu(self._layout_win, **kw)
            radios(fill, "fill", [(k, label) for k, label, _p in LAYOUT_FILLS])
            menu.add_cascade(label="Box fill", menu=fill)
            self._ly_bar_vars.append(fill)
        self._ly_bar_open = menu
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _ly_grid_step(self) -> tuple[float, float]:
        """The size of a grid cell in px of the canvas: square cells, `grid` of them along the shorter side."""
        W, H = self._ly_dims()
        n = self._ly_view()["grid"]
        side = min(W, H) / n
        return W / max(1, round(W / side)), H / max(1, round(H / side))

    def _ly_snaps(self) -> bool:
        """Snap to grid is on and Grid ▾ shows the grid: with Thirds, Golden ratio or no guide the grid is not seen, so
        nothing snaps (G14, user 3.12.)."""
        v = self._ly_view()
        return bool(v["snap"]) and v["guide"] == "grid"

    def _ly_snap_box(self, b: dict, keep_size: bool) -> dict:
        """Box `b` on whole grid cells (snap to grid; G14, user 3.12.: "snap to grid soll nur auf grid snappen");
        `keep_size`: a move, only its corner snaps."""
        W, H = self._ly_dims()
        sx, sy = self._ly_grid_step()
        x0, y0 = round(b["x"] * W / sx) * sx / W, round(b["y"] * H / sy) * sy / H
        if keep_size:
            return lay.clamp({**b, "x": x0, "y": y0})
        x1 = round((b["x"] + b["w"]) * W / sx) * sx / W
        y1 = round((b["y"] + b["h"]) * H / sy) * sy / H
        return lay.clamp({**b, "x": x0, "y": y0, "w": max(sx / W, x1 - x0), "h": max(sy / H, y1 - y0)})

    def _ly_snap_rubber(self, r: tuple, W: float, H: float) -> tuple:
        """The frame of a box being drawn (px) on whole grid cells, at least one cell: what the box becomes on release."""
        sx, sy = self._ly_grid_step()
        x0, y0 = round(r[0] / sx) * sx, round(r[1] / sy) * sy
        x1, y1 = round(r[2] / sx) * sx, round(r[3] / sy) * sy
        if x1 - x0 < sx:                # less than a cell: one cell, inside the canvas (the grid fills it exactly)
            x0 = min(x0, max(0, W - sx))
            x1 = x0 + sx
        if y1 - y0 < sy:
            y0 = min(y0, max(0, H - sy))
            y1 = y0 + sy
        return x0, y0, x1, y1

    def _ly_draw_guides(self, cv, W, H):
        guide = self._ly_view()["guide"]
        col = "#3d3d3d"
        if guide in LAYOUT_LINES:
            xs, ys = [W * f for f in LAYOUT_LINES[guide]], [H * f for f in LAYOUT_LINES[guide]]
        elif guide == "grid":
            sx, sy = self._ly_grid_step()
            xs = [k * sx for k in range(1, max(1, round(W / sx)))]
            ys = [k * sy for k in range(1, max(1, round(H / sy)))]
        else:
            return
        for x in xs:
            cv.create_line(x, 0, x, H, fill=col, tags=("guide",))
        for y in ys:
            cv.create_line(0, y, W, y, fill=col, tags=("guide",))

    # ---------- size of the canvas ----------

    def _ly_ask_size(self):
        """The shape of the picture in PhotoCraft (asked in the background; the canvas keeps the last shape until then).
        Asked again every LAYOUT_RECHECK_MS while the window is open (sixth round, user 1.12. evening: a picture opened or
        made new in PhotoCraft gives the canvas its shape); one question at a time."""
        if not self._alive(getattr(self, "_layout_win", None)) or self.__dict__.get("_ly_asking"):
            return
        self._ly_asking = True
        q = self._ly_q

        def work():
            try:
                size = self.bridge.canvas_size()
            except Exception:
                size = None
            q.put(size)
        threading.Thread(target=work, daemon=True).start()
        self._ly_poll()

    def _ly_poll(self):
        if not self._alive(getattr(self, "_layout_win", None)):
            return
        try:
            size = self._ly_q.get_nowait()
        except queue.Empty:
            later(self.root, LAYOUT_POLL_MS, self._ly_poll)
            return
        self._ly_asking = False
        aspect = max(0.1, min(10.0, size[0] / max(1, size[1]))) if size else 1.0
        self.tt_ly_q.text = LAYOUT_HINT_TIP if size else LAYOUT_NO_PICTURE + "\n\n" + LAYOUT_HINT_TIP    # the notice: in the "?"
        if abs(aspect - self._ly_aspect) > 1e-6 or not self.__dict__.get("_ly_sized"):
            self._ly_sized = True               # the first answer always draws; later ones only when the shape changed
            self._ly_end_edit(keep=True)        # the field typed into in a box would sit in the wrong place
            self._ly_aspect = aspect
            self._ly_fit()
            self._ly_refresh()
        gen = self._ly_gen
        later(self.root, LAYOUT_RECHECK_MS, lambda: gen == self._ly_gen and self._ly_ask_size())

    def _ly_dims(self) -> tuple[int, int]:
        """Width and height of the canvas in px: the long side `_ly_side`, the shape of the picture."""
        side, a = self._px(self._ly_side), self._ly_aspect
        return (side, max(1, round(side / a))) if a >= 1 else (max(1, round(side * a)), side)

    def _ly_fit(self):
        w, h = self._ly_dims()
        try:
            self.cv_ly.configure(width=w, height=h)
            self.lbl_ly_warn.configure(wraplength=w + self._px(240))
        except (tk.TclError, AttributeError):
            pass

    def _ly_grip_start(self, e):
        self._ly_grip = (e.x_root, e.y_root, self._ly_side)

    def _ly_grip_move(self, e):
        g = getattr(self, "_ly_grip", None)
        if g is None:
            return
        x, y, side = g
        d = max(e.x_root - x, e.y_root - y) / max(0.1, self._px(1))
        self._ly_side = int(min(LAYOUT_SIDE_MAX, max(LAYOUT_SIDE_MIN, side + d)))
        self._ly_fit()
        self._ly_draw()

    # ---------- drawing ----------

    def _ly_refresh(self):
        """Canvas, list, fields and JSON follow the layout."""
        if not self._alive(getattr(self, "_layout_win", None)):
            return
        self._ly_draw()
        self._ly_fill_list()
        self._ly_fill_fields()
        self._ly_fill_json()
        self._ly_fill_warn()

    def _ly_fill_warn(self):
        """Boxes the model has to guess (no description, a text box without words): one line above Generate (user 1.12.);
        the run starts anyway."""
        boxes = self._layout_get()["boxes"]
        no_desc = [str(i + 1) for i, b in enumerate(boxes) if b["type"] != "text" and not b["desc"].strip()]
        no_text = [str(i + 1) for i, b in enumerate(boxes) if b["type"] == "text" and not b["text"].strip()]
        lines = []
        if no_desc:
            lines.append((LAYOUT_WARN_DESC if len(no_desc) == 1 else LAYOUT_WARN_DESCS).format(n=", ".join(no_desc)))
        lines += [LAYOUT_WARN_TEXT.format(n=n) for n in no_text]
        try:
            self.lbl_ly_warn.configure(text="\n".join(lines))
            if lines and not self.lbl_ly_warn.winfo_manager():
                self.lbl_ly_warn.pack(anchor="w", fill="x", pady=(4, 0), before=self.f_ly_hint)
            elif not lines and self.lbl_ly_warn.winfo_manager():
                self.lbl_ly_warn.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    # ---------- the prompt, the folds, the type keys, typing in a box (user 1.12.) ----------

    def _ly_idle(self, fn):
        try:
            self.root.after_idle(fn)
        except tk.TclError:
            pass

    def _ly_prompt_changed(self):
        """The Layout window's prompt is the prompt of the run: it goes into the main window's field (grey there, its text
        is what Generate sends)."""
        try:
            text = self.t_ly_prompt.get("1.0", "end-1c")
            t = self.t_prompt
            if t.get("1.0", "end-1c") == text:
                return
            was = str(t.cget("state"))
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.insert("1.0", text)
            t.configure(state=was)
        except (tk.TclError, AttributeError):
            pass

    def _ly_main_prompt_changed(self):
        """The main window's field takes typing in Layout to Image again (user 1.12.): what is typed there goes into the
        Layout window's prompt field, the other way round as _ly_prompt_changed."""
        try:
            if not self._alive(getattr(self, "_layout_win", None)):
                return
            text = self.t_prompt.get("1.0", "end-1c")
            if self.t_ly_prompt.get("1.0", "end-1c") != text:
                self.t_ly_prompt.delete("1.0", "end")
                self.t_ly_prompt.insert("1.0", text)
                self._ly_prompt_ph()
        except (tk.TclError, AttributeError):
            pass

    def _ly_prompt_ph(self, focused: bool | None = None):
        """The grey placeholder in the Layout window's empty prompt field, as in the PxC window's field (sixth round, user
        1.12. evening: no "Prompt" heading any more); gone while the field has the keys or any text, wraps inside it."""
        t, ph = getattr(self, "t_ly_prompt", None), getattr(self, "lbl_ly_ph", None)
        if t is None or ph is None:
            return
        try:
            if focused is None:
                focused = self._layout_win.focus_get() is t
            want = not t.get("1.0", "end-1c") and not focused
            inner = (int(t.winfo_width()) - 2 * (int(t.cget("borderwidth")) + int(t.cget("highlightthickness"))
                                                  + int(t.cget("padx"))))
            if inner > 20 and int(ph.cget("wraplength")) != inner:
                ph.configure(wraplength=inner)
            if want and not ph.winfo_manager():
                ph.place(x=0, y=0)        # place() counts from inside the Text's border and padding: where typed text starts
            elif not want and ph.winfo_manager():
                ph.place_forget()
        except (tk.TclError, KeyError, ValueError, AttributeError):
            pass

    def _ly_edit_in_box(self, e):
        """A double-click on a box: a field as large as the box for its description, like the box editor of KJNodes in
        ComfyUI (user 1.12.: "kein neues Verhalten, sodass die User umlernen müssen"): several lines, Ctrl+Enter or a click
        elsewhere keeps it, Escape drops it. The chosen box is edited when it is under the mouse, else the topmost."""
        self._ly_end_edit(keep=True)
        boxes = self._layout_get()["boxes"]
        fx, fy = self._ly_point(e)
        under = lay.at_point(boxes, fx, fy)
        if not under:
            return "break"
        i = self._ly_sel if self._ly_sel in under else lay.pick(boxes, fx, fy)
        self._ly_edit_box(i)
        return "break"

    def _ly_edit_box(self, i: int):
        """The field in box `i`: its description, for a text box its words (decision 1.12.; until the evening it was the
        description there too, so the typed words went into the style and the box still showed the old words, user 1.12.)."""
        self._ly_end_edit(keep=True)
        boxes = self._layout_get()["boxes"]
        if not 0 <= i < len(boxes):
            return
        self._ly_mode = self._ly_rubber = None
        self._ly_choose(i)
        b = boxes[i]
        key = "text" if b["type"] == "text" else "desc"
        W, H = self._ly_dims()
        w = min(W, max(self._px(LAYOUT_EDIT_MIN[0]), b["w"] * W))
        h = min(H, max(self._px(LAYOUT_EDIT_MIN[1]), b["h"] * H))
        x = max(0, min(b["x"] * W, W - w))              # inside the canvas
        y = max(0, min(b["y"] * H, H - h))
        t = tk.Text(self.cv_ly, wrap="word", bg=PANEL, fg=FG, insertbackground=FG, relief="flat", undo=True,
                    highlightthickness=2, highlightbackground=lay.box_color(b), highlightcolor=lay.box_color(b), font=font(9),
                    padx=4, pady=2)
        t.insert("1.0", b[key])
        t.edit_reset()
        item = self.cv_ly.create_window(x, y, window=t, anchor="nw", width=w, height=h)
        self._ly_inline = [t, item, i, key, None, (x, y, w, h)]
        for key in ("<Control-Return>", "<Control-KP_Enter>"):
            hostos.bind_shortcut(t, key, lambda ev: (self._ly_end_edit(keep=True), "break")[1])
        t.bind("<Escape>", lambda ev: (self._ly_end_edit(keep=False), "break")[1])
        t.bind("<FocusOut>", lambda ev: self._ly_end_edit(keep=True))
        t.mark_set("insert", "end-1c")        # the cursor at the end, nothing selected (user 1.12.)
        self._ly_focus(t)

    def _ly_end_edit(self, keep: bool):
        got = self.__dict__.get("_ly_inline")
        if not got:
            return
        self._ly_inline = None
        t, item, i, key = got[:4]
        try:
            val = t.get("1.0", "end-1c")
            self.cv_ly.delete(item)
            t.destroy()
        except tk.TclError:
            return
        boxes = self._layout_get()["boxes"]
        if keep and i < len(boxes) and boxes[i][key] != val:
            self._ly_last_edit = None
            self._ly_change_box(i, **{key: val})
        self._ly_focus(self.cv_ly)

    # ---------- copy and paste (Ctrl+C / Ctrl+V, like the KJNodes box editor, user 1.12.) ----------

    @staticmethod
    def _ly_fresh(b: dict) -> dict:
        """A copy of box `b` that gets a neon colour of its own (a copy, a pasted or inserted box)."""
        b = copy.deepcopy(b)
        b.pop("neon", None)
        return b

    def _ly_copy(self):
        if self._ly_sel is not None:
            self._ly_clip = copy.deepcopy(self._layout_get()["boxes"][self._ly_sel])

    def _ly_paste(self):
        """The copied box comes in centred under the mouse (inside the canvas), or a little offset without a mouse place."""
        b = self.__dict__.get("_ly_clip")
        if not b:
            return
        b = self._ly_fresh(b)
        m = self.__dict__.get("_ly_mouse")
        if m:
            x, y = m[0] - b["w"] / 2, m[1] - b["h"] / 2
        else:
            x, y = b["x"] + 0.03, b["y"] + 0.03
        b["x"], b["y"] = max(0.0, min(x, 1 - b["w"])), max(0.0, min(y, 1 - b["h"]))
        boxes = list(self._layout_get()["boxes"]) + [b]
        self._ly_sel = len(boxes) - 1
        self._ly_last_edit = None
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_draw(self):
        cv = self.cv_ly
        try:
            cv.delete("all")
        except tk.TclError:
            return
        ed = self.__dict__.get("_ly_inline")
        if ed:              # the field typed into in a box stays (it lives in a canvas item)
            x, y, w, h = ed[5]
            ed[1] = cv.create_window(x, y, window=ed[0], anchor="nw", width=w, height=h)
        W, H = self._ly_dims()
        boxes = self._layout_get()["boxes"]
        view = self._ly_view()
        self._ly_draw_guides(cv, W, H)
        stipple = dict((k, p) for k, _l, p in LAYOUT_FILLS).get(view["fill"], "")
        chip_h = self._px(15)
        order = [i for i in range(len(boxes)) if i != self._ly_sel] + ([self._ly_sel] if self._ly_sel is not None else [])
        for i in order:
            b, col, chosen = boxes[i], lay.box_color(boxes[i]), i == self._ly_sel
            x0, y0, x1, y1 = b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H
            if stipple:                     # Box fill (Text ▾): a stipple of the box colour
                cv.create_rectangle(x0, y0, x1, y1, outline="", fill=col, stipple=stipple, tags=("fill", f"f{i}"))
            cv.create_rectangle(x0, y0, x1, y1, outline=col, width=self._px(3) if chosen else self._px(2),
                                dash=() if chosen else (6, 4), tags=("box", f"b{i}"))
            num = self._ly_chip_text(i, b)
            cw = self._ly_chip_w(num)
            cv.create_rectangle(x0, y0, x0 + cw, y0 + chip_h, fill=col, outline=col, tags=("chip", f"c{i}"))
            cv.create_text(x0 + cw / 2, y0 + chip_h / 2, text=num, fill=lay.ink_on(col), font=font(8, bold=True), tags=("chip", f"c{i}"))
            what = (f"“{b['text']}”" if b["type"] == "text" and b["text"] else b["desc"])
            # the words also on a small box: they reach past it instead of being left out (G26, user 3.12.: "text soll über
            # einen zu kleinen kasten hinausragen"); a narrow box wraps them at LAYOUT_WORDS_MIN_W
            if what and view["labels"]:
                cv.create_text(x0 + self._px(5), y0 + chip_h + self._px(3), text=what, fill=col, anchor="nw",
                               width=max(x1 - x0 - self._px(10), self._px(LAYOUT_WORDS_MIN_W)), font=font(view["font"]),
                               tags=("words",))
            if chosen:
                r = self._px(LAYOUT_HANDLE)
                for hx, hy in self._ly_handle_points(b, W, H).values():
                    cv.create_rectangle(hx - r, hy - r, hx + r, hy + r, fill=col, outline="#000000")
        if self._ly_rubber:
            x0, y0, x1, y1 = self._ly_rubber
            col = lay.color(lay.next_neon(boxes, len(boxes)))
            cv.create_rectangle(x0, y0, x1, y1, outline=col, width=self._px(2))

    @staticmethod
    def _ly_chip_text(i: int, b: dict) -> str:
        """The label on a box: its number and its type, always (user 1.12. evening: "type immer im fenster anzeigen")."""
        return f"{i + 1} {lay.TYPE_LABELS.get(b['type'], '')}".strip()

    def _ly_chip_w(self, text: str) -> int:
        try:
            f = self.__dict__.get("_ly_chip_font")
            if f is None:
                f = self._ly_chip_font = tkfont.Font(font=font(8, bold=True))
            return int(f.measure(text)) + self._px(8)
        except (tk.TclError, RuntimeError, AttributeError, TypeError, ValueError):
            return self._px(7) * len(text) + self._px(8)

    @staticmethod
    def _ly_handle_points(b, W, H) -> dict:
        x0, y0, x1, y1 = b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        return {"nw": (x0, y0), "n": (mx, y0), "ne": (x1, y0), "e": (x1, my), "se": (x1, y1), "s": (mx, y1),
                "sw": (x0, y1), "w": (x0, my)}

    def _ly_fill_list(self):
        lb = self.lb_ly
        boxes = self._layout_get()["boxes"]
        try:
            lb.configure(state="normal")
            lb.delete("1.0", "end")
            try:                            # wrapped lines start under the text, not under the ■
                indent = int(tkfont.Font(font=lb.cget("font")).measure("■  "))
            except Exception:
                indent = self._px(14)
            for i, b in enumerate(boxes):
                empty = not (b["text"] if b["type"] == "text" else b["desc"]).strip()
                tags = (f"b{i}", "chosen") if i == self._ly_sel else (f"b{i}",)
                lb.tag_configure(f"b{i}", foreground=lay.box_color(b), lmargin2=indent)
                lb.insert("end", "■  " + lay.label(b, i) + (f"  {LAYOUT_NO_DESC}" if empty else "") + "\n", tags)
            lb.delete("end-2c", "end-1c")            # no empty line after the last box
            lb.tag_raise("chosen")
            if self._ly_sel is not None:
                lb.see(f"{self._ly_sel + 1}.0")
            lb.configure(state="disabled")
        except tk.TclError:
            pass

    def _ly_list_rows(self) -> list:
        """The rows of the box list as they read (the tests)."""
        return [r for r in self.lb_ly.get("1.0", "end-1c").split("\n") if r]

    def _ly_list_row(self, e) -> int | None:
        """The box of the list row under the mouse (None below the last one)."""
        try:
            line = int(self.lb_ly.index(f"@{e.x},{e.y}").split(".")[0])
        except (tk.TclError, ValueError):
            return None
        n = len(self._layout_get()["boxes"])
        if not n:
            return None
        try:                                   # below the last row: still the last one (a drop at the end)
            last = self.lb_ly.bbox(f"{n}.0")
            if last is not None and e.y > last[1] + last[3]:
                return n - 1
        except tk.TclError:
            pass
        return line - 1 if 1 <= line <= n else None

    def _ly_list_click(self, e):
        self._ly_end_edit(keep=True)
        self._ly_color_close()
        i = self._ly_list_row(e)
        if i is not None and i != self._ly_sel:
            self._ly_choose(i)
        self._ly_list_from = i               # a drag from here sorts (user 1.12. evening)
        self._ly_list_to = None
        self._ly_focus(self.cv_ly)
        return "break"

    def _ly_list_drag(self, e):
        """Dragging a row: the row it would go to is marked; the box moves there on release."""
        src = self.__dict__.get("_ly_list_from")
        if src is None:
            return "break"
        to = self._ly_list_row(e)
        if to == self.__dict__.get("_ly_list_to"):
            return "break"
        self._ly_list_to = to
        try:
            self.lb_ly.tag_remove("drop", "1.0", "end")
            if to is not None and to != src:
                self.lb_ly.tag_add("drop", f"{to + 1}.0", f"{to + 1}.end")
            self.lb_ly.configure(cursor="sb_v_double_arrow" if to is not None and to != src else "arrow")
        except tk.TclError:
            pass
        return "break"

    def _ly_list_drop(self, e):
        src, to = self.__dict__.get("_ly_list_from"), self.__dict__.get("_ly_list_to")
        self._ly_list_from = self._ly_list_to = None
        try:
            self.lb_ly.tag_remove("drop", "1.0", "end")
            self.lb_ly.configure(cursor="arrow")
        except tk.TclError:
            pass
        if src is not None and to is not None and src != to:
            self._ly_move_to(src, to)
        return "break"

    def _ly_move_to(self, src: int, to: int):
        """Box `src` goes to place `to` of the order (the others close up); it stays chosen."""
        boxes = list(self._layout_get()["boxes"])
        if not (0 <= src < len(boxes) and 0 <= to < len(boxes)) or src == to:
            return
        boxes.insert(to, boxes.pop(src))
        self._ly_sel = to
        self._ly_last_edit = None
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_list_double(self, e):
        """A double-click on a row: the field in its box, as a double-click on the box (user 1.12. evening)."""
        self._ly_list_from = self._ly_list_to = None
        i = self._ly_list_row(e)
        if i is not None:
            self._ly_edit_box(i)
        return "break"

    def _ly_set_list_w(self, w: int):
        """The list's width in px before scaling, never narrower than its buttons."""
        try:
            self._ly_btns.update_idletasks()
            least = max(1, int(self._ly_btns.winfo_reqwidth()))
        except (tk.TclError, AttributeError, TypeError, ValueError):
            least = self._px(120)
        px = max(least, min(self._px(LAYOUT_LIST_W_MAX), self._px(w)))
        self._ly_list_w = max(1, round(px / max(0.01, self._px(100) / 100)))
        try:
            self.f_ly_side.configure(width=px)
        except (tk.TclError, AttributeError):
            pass

    def _ly_vgrip_move(self, e):
        g = self.__dict__.get("_ly_vgrip")
        if g is None:
            return
        x, w = g
        self._ly_set_list_w(w + (e.x_root - x) / max(0.01, self._px(100) / 100))

    def _ly_vgrip_end(self):
        self._ly_vgrip = None
        try:
            cfgmod.set_setting("layout_list_w", int(self._ly_list_w))
        except OSError:
            pass

    def _ly_fill_fields(self):
        """The fields show the chosen box (grey without one); Text only for a text box; types the model does not know grey."""
        boxes = self._layout_get()["boxes"]
        b = boxes[self._ly_sel] if self._ly_sel is not None and self._ly_sel < len(boxes) else None
        self._ly_filling = True
        try:
            self.v_ly_type.set(b["type"] if b else "object")
            for var, key in ((self.v_ly_desc, "desc"), (self.v_ly_text, "text"), (self.v_ly_tags, "tags")):
                if var.get() != (b[key] if b else ""):
                    var.set(b[key] if b else "")
            m = self._model()
            known = lay.MODEL_TYPES.get(m.key if m else "", lay.TYPES)
            for k, rb in self.rb_ly_types.items():
                rb.configure(state="normal" if b is not None and k in known else "disabled")
            for key, ent in self.e_ly.items():
                ent.configure(state="normal" if b is not None and (key != "text" or b["type"] == "text") else "disabled")
            # a text box: its words first, the description becomes the optional style; the others: no Text row (user 1.12.)
            is_text = b is not None and b["type"] == "text"
            if is_text and not self.e_ly["text"].winfo_manager():
                self.e_ly["text"].grid()
            elif not is_text and self.e_ly["text"].winfo_manager():
                self.e_ly["text"].grid_remove()
            self.ph_ly["desc"].set_text(LAYOUT_STYLE_HINT if is_text else LAYOUT_DESC_HINT)
            self.tt_ly["desc"].text = LAYOUT_STYLE_TIP if is_text else LAYOUT_DESC_TIP
            whole = self._layout_get()
            if self.v_ly_meta.get() != whole["meta"]:
                self.v_ly_meta.set(whole["meta"])
            self._ly_fill_colors(b)
        except (tk.TclError, AttributeError):
            pass
        finally:
            self._ly_filling = False

    def _ly_colors_off(self) -> bool:
        """Flux 3 Klein: the box colour never reaches the picture, the swatch is grey (user 4.12.)."""
        return self._layout_builder() == lay.FLUX3_BUILDER

    def _ly_fill_colors(self, b):
        """The swatch shows the box's colour (its own one, else its neon); without a box the canvas colour; grey at Flux 3.
        Beside it what the colour does."""
        try:
            off = self._ly_colors_off()
            bg = LAYOUT_BOXCOL_OFF if off else (lay.box_color(b) if b is not None else LAYOUT_CANVAS_BG)
            self.sw_ly_col.configure(bg=bg, cursor="arrow" if off or b is None else "hand2")
            own = b["palette"][0] if b is not None and b["palette"] else ""
            self.tt_ly_col.text = (LAYOUT_BOXCOL_FLUX3_TIP if off else
                                   LAYOUT_BOXCOL_SWATCH_TIP.format(c=own) if own else LAYOUT_BOXCOL_TIP)
            self.l_ly_colnote.configure(text=LAYOUT_BOXCOL_NOTE_FLUX3 if off else LAYOUT_BOXCOL_NOTE_OWN if own else LAYOUT_BOXCOL_NOTE)
        except (tk.TclError, AttributeError):
            pass

    def _ly_fill_json(self, force: bool = False):
        if not self.v_ly_json_open.get():
            return
        t = self.t_ly_json
        try:
            if not force and self._layout_win.focus_get() is t:
                return              # being edited: Apply JSON takes it
            t.delete("1.0", "end")
            t.insert("1.0", lay.to_json(self._layout_get()))
            t.edit_reset()
            self.lbl_ly_json.configure(text="")
        except (tk.TclError, AttributeError, KeyError):
            pass

    # ---------- the mouse ----------

    def _ly_point(self, e) -> tuple[float, float]:
        W, H = self._ly_dims()
        return min(1.0, max(0.0, e.x / W)), min(1.0, max(0.0, e.y / H))

    def _ly_chip_at(self, e) -> int | None:
        """The box whose number is under the mouse (the chosen one first, then the one drawn on top)."""
        W, H = self._ly_dims()
        boxes = self._layout_get()["boxes"]
        chip_h = self._px(15)
        order = ([self._ly_sel] if self._ly_sel is not None else []) + [i for i in reversed(range(len(boxes))) if i != self._ly_sel]
        for i in order:
            b = boxes[i]
            x0, y0 = b["x"] * W, b["y"] * H
            cw = self._ly_chip_w(self._ly_chip_text(i, b))
            if x0 <= e.x <= x0 + cw and y0 <= e.y <= y0 + chip_h:
                return i
        return None

    def _ly_handle_under(self, e) -> str | None:
        if self._ly_sel is None:
            return None
        W, H = self._ly_dims()
        b = self._layout_get()["boxes"][self._ly_sel]
        g = self._px(LAYOUT_GRAB)
        return lay.handle_at(b, e.x / W, e.y / H, g / W, g / H)

    def _ly_edge_under(self, e) -> int | None:
        W, H = self._ly_dims()
        g = self._px(LAYOUT_GRAB)
        return lay.edge_box(self._layout_get()["boxes"], e.x / W, e.y / H, g / W, g / H, self._ly_sel)

    def _ly_down(self, e, cycle: bool, draw: bool = False):
        self._ly_end_edit(keep=True)       # a click beside the field keeps what was typed before anything else happens
        self._ly_color_close()             # a click beside the colour picker is Cancel (its bindings end with "break")
        self._ly_focus(self.cv_ly)
        boxes = self._layout_get()["boxes"]
        fx, fy = self._ly_point(e)
        self._ly_press = (e.x, e.y)
        self._ly_mode = None
        if cycle:                                   # Alt+click: the next box under the mouse
            hit = lay.pick(boxes, fx, fy, self._ly_sel, cycle=True)
            self._ly_choose(hit)
            return "break"
        if not draw:
            h = self._ly_handle_under(e)
            if h:
                self._ly_mode = ("resize", self._ly_sel, h, dict(boxes[self._ly_sel]))
                return "break"
            chip = self._ly_chip_at(e)
            if chip is not None:
                self._ly_choose(chip)
                self._ly_mode = ("move", chip, dict(boxes[chip]))
                return "break"
            edge = self._ly_edge_under(e)
            if edge is not None:                    # the outline: drag moves this box
                if edge != self._ly_sel:
                    self._ly_choose(edge)
                self._ly_mode = ("move", edge, dict(boxes[edge]))
                return "break"
            # inside a box: a drag moves it, like the KJNodes box editor (user 1.12., "Wie KJNodes"); the chosen box when it
            # is under the mouse, else the smallest there; Ctrl+drag draws a new box over it. A box over the whole canvas
            # cannot move: a drag in it draws (sixth round, like KJNodes)
            under = [i for i in lay.at_point(boxes, fx, fy) if not self._ly_full(boxes[i])]
            if under:
                i = self._ly_sel if self._ly_sel in under else min(under, key=lambda k: boxes[k]["w"] * boxes[k]["h"])
                if i != self._ly_sel:
                    self._ly_choose(i)
                self._ly_mode = ("move", i, dict(boxes[i]))
                return "break"
        self._ly_mode = ("draw", e.x, e.y, draw)
        return "break"

    @staticmethod
    def _ly_full(b: dict) -> bool:
        """Box `b` covers the whole canvas (a background box): a drag in it draws instead of moving it."""
        return b["w"] >= LAYOUT_FULL and b["h"] >= LAYOUT_FULL

    def _ly_moved_enough(self, e) -> bool:
        p = self._ly_press
        return p is not None and max(abs(e.x - p[0]), abs(e.y - p[1])) >= self._px(LAYOUT_DRAG)

    def _ly_drag(self, e):
        m = self._ly_mode
        if not m or not self._ly_moved_enough(e) and not (m[0] == "draw" and self._ly_rubber):
            return
        W, H = self._ly_dims()
        boxes = list(self._layout_get()["boxes"])
        if m[0] == "draw":
            x = min(max(0, e.x), W)
            y = min(max(0, e.y), H)
            self._ly_rubber = (min(m[1], x), min(m[2], y), max(m[1], x), max(m[2], y))
            if self._ly_snaps():        # the new box snaps while it is drawn, not only on release (G25, user 3.12.)
                self._ly_rubber = self._ly_snap_rubber(self._ly_rubber, W, H)
            self._ly_draw()
            return
        dx, dy = (e.x - self._ly_press[0]) / W, (e.y - self._ly_press[1]) / H
        if m[0] == "move":
            boxes[m[1]] = lay.moved(m[2], dx, dy)
        else:
            boxes[m[1]] = lay.resized(m[3], m[2], dx, dy)
        if self._ly_snaps():                   # Snap to grid (Grid ▾ on Grid): whole cells
            boxes[m[1]] = self._ly_snap_box(boxes[m[1]], keep_size=m[0] == "move")
        if not getattr(self, "_ly_dragging", False):
            self._ly_dragging = True
            self._ly_push_undo()
        self._ly_layout = {**self._layout_get(), "boxes": boxes}       # saved on release
        self._ly_draw()

    def _ly_up(self, e):
        m, self._ly_mode = self._ly_mode, None
        dragging, self._ly_dragging = getattr(self, "_ly_dragging", False), False
        rubber, self._ly_rubber = self._ly_rubber, None
        if not m:
            return
        boxes = self._layout_get()["boxes"]
        if m[0] == "draw":
            W, H = self._ly_dims()
            if rubber and rubber[2] - rubber[0] >= self._px(8) and rubber[3] - rubber[1] >= self._px(8):
                box = lay.new_box(rubber[0] / W, rubber[1] / H, (rubber[2] - rubber[0]) / W, (rubber[3] - rubber[1]) / H)
                if self._ly_snaps():
                    box = self._ly_snap_box(box, keep_size=False)
                self._ly_sel = len(boxes)
                self._layout_set({**self._layout_get(), "boxes": boxes + [box]})
                self._ly_focus(self.e_ly["desc"])         # type what it is right away (user 30.11.)
                return
            if not m[3]:                                   # a click: choose the smallest box there, or none
                fx, fy = self._ly_point(e)
                self._ly_choose(lay.pick(boxes, fx, fy))
            else:
                self._ly_draw()
            return
        if dragging:                                       # moved or resized (the undo step went on at the start): keep it
            self._ly_last_edit = None
            try:
                lay.save_last(cfgmod.set_setting, self._layout_get())
            except OSError:
                pass
            self._update_layout_row()
            self._ly_refresh()
            return
        if m[0] == "move":                                 # a click on a number, an outline or into a box: that box
            self._ly_choose(m[1])

    def _ly_hover(self, e):
        h = self._ly_handle_under(e)
        boxes = self._layout_get()["boxes"]
        fx, fy = self._ly_point(e)
        self._ly_mouse = (fx, fy)          # where Ctrl+V puts a copied box
        if int(e.state) & CTRL_MASK:                  # Ctrl+drag always draws: a crosshair, not the move arrows (G13, user 2.12.)
            shape = "crosshair"
        elif h:
            shape = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow", "w": "sb_h_double_arrow"}.get(
                h, hostos.DIAG_CURSORS[0 if h in ("nw", "se") else 1])
        elif (self._ly_chip_at(e) is not None or self._ly_edge_under(e) is not None
              or any(not self._ly_full(boxes[i]) for i in lay.at_point(boxes, fx, fy))):   # inside a box a drag moves it
            shape = "fleur"
        else:
            shape = "crosshair"
        try:
            if str(self.cv_ly.cget("cursor")) != shape:
                self.cv_ly.configure(cursor=shape)
        except tk.TclError:
            pass

    def _ly_ctrl_key(self, down: bool):
        """Ctrl (Cmd on macOS) pressed or released with the mouse still: the cursor on the canvas follows at once (G13)."""
        try:
            cv = self.cv_ly
            x, y = cv.winfo_pointerx() - cv.winfo_rootx(), cv.winfo_pointery() - cv.winfo_rooty()
            if 0 <= x < cv.winfo_width() and 0 <= y < cv.winfo_height():
                self._ly_hover(types.SimpleNamespace(x=x, y=y, state=CTRL_MASK if down else 0))
        except (tk.TclError, AttributeError):
            pass

    # ---------- choosing and changing boxes ----------

    def _ly_choose(self, i):
        self._ly_sel = i
        self._ly_refresh()

    def _ly_step(self, d: int):
        n = len(self._layout_get()["boxes"])
        if n:
            self._ly_choose(0 if self._ly_sel is None else (self._ly_sel + d) % n)

    def _ly_push_undo(self):
        stack = self.__dict__.setdefault("_ly_undo", [])
        stack.append(copy.deepcopy(self._layout_get()))
        del stack[:-LAYOUT_UNDO]

    def _ly_change_box(self, i: int, **changes):
        boxes = [dict(b) for b in self._layout_get()["boxes"]]
        boxes[i].update(changes)
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_field_changed(self, key: str):
        if getattr(self, "_ly_filling", False) or self._ly_sel is None:
            return
        val = {"type": self.v_ly_type, "desc": self.v_ly_desc, "text": self.v_ly_text, "tags": self.v_ly_tags}[key].get()
        b = self._layout_get()["boxes"][self._ly_sel]
        if b.get(key) == val:
            return
        last = getattr(self, "_ly_last_edit", None)
        if last != (self._ly_sel, key):            # one undo step per field and box, not per letter
            self._ly_last_edit = (self._ly_sel, key)
            self._ly_push_undo()
        boxes = [dict(x) for x in self._layout_get()["boxes"]]
        boxes[self._ly_sel][key] = val
        self._layout_set({**self._layout_get(), "boxes": boxes}, undo=False)

    def _ly_whole_changed(self):
        if getattr(self, "_ly_filling", False):
            return
        self._layout_set({**self._layout_get(), "meta": self.v_ly_meta.get()})

    def _ly_delete(self):
        if self._ly_sel is None:
            return
        boxes = list(self._layout_get()["boxes"])
        del boxes[self._ly_sel]
        self._ly_sel = min(self._ly_sel, len(boxes) - 1) if boxes else None
        self._ly_last_edit = None
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_duplicate(self):
        if self._ly_sel is None:
            return
        boxes = list(self._layout_get()["boxes"])
        copy_ = lay.moved(self._ly_fresh(boxes[self._ly_sel]), 0.03, 0.03)
        boxes.append(copy_)
        self._ly_sel = len(boxes) - 1
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_order(self, d: int):
        i = self._ly_sel
        boxes = list(self._layout_get()["boxes"])
        if i is None or not 0 <= i + d < len(boxes):
            return
        boxes[i], boxes[i + d] = boxes[i + d], boxes[i]
        self._ly_sel = i + d
        self._layout_set({**self._layout_get(), "boxes": boxes})

    def _ly_nudge(self, dx: int, dy: int, px: int):
        if self._ly_sel is None:
            return
        W, H = self._ly_dims()
        b = self._layout_get()["boxes"][self._ly_sel]
        last = getattr(self, "_ly_last_edit", None)
        if last != (self._ly_sel, "nudge"):
            self._ly_last_edit = (self._ly_sel, "nudge")
            self._ly_push_undo()
        boxes = list(self._layout_get()["boxes"])
        boxes[self._ly_sel] = lay.moved(b, dx * self._px(px) / W, dy * self._px(px) / H)
        self._layout_set({**self._layout_get(), "boxes": boxes}, undo=False)

    def _ly_color_toggle(self, near):
        """The swatch: opens the picker, a second click on it closes it (G12, user 2.12.)."""
        if self._alive(self.__dict__.get("_color_win")):
            self._ly_color_close()
        elif not self._ly_colors_off():       # Flux 3: grey, no picker (user 4.12.)
            self._ly_color(0, near=near)

    def _ly_color(self, k, near=None):
        """PxC's own colour picker (colorpick.py, like ComfyUI's; user 1.12. evening, before: the Windows dialog) in a small
        window beside the swatch that opened it; OK makes it the one colour of the chosen box (sixth round:
        one colour per box; a layout with more keeps only the new one). `k` is kept for the callers (0)."""
        if self._ly_sel is None:
            return
        self._ly_color_close()
        box_i = self._ly_sel
        b = self._layout_get()["boxes"][box_i]
        start = lay.box_color(b)
        win, body = self._small_window("Box colour", self._ly_color_close, at="menu")
        self._color_win = win
        # owned by the Layout window, not by PxC: it lay behind the Layout window (window test 1.12. evening)
        stay_above(win, self._layout_win)

        def done(c):
            self._ly_color_close()
            if not c:
                return
            try:
                cfgmod.set_setting(colorpick.RECENT_SETTING,
                                   colorpick.add_recent(cfgmod.get_setting(colorpick.RECENT_SETTING, []) or [], c))
            except OSError:
                pass
            if box_i >= len(self._layout_get()["boxes"]):
                return
            self._ly_last_edit = None
            self._ly_change_box(box_i, palette=[c])

        self._ly_picker = colorpick.ColorPicker(body, start, done, cfgmod.get_setting(colorpick.RECENT_SETTING, []) or [],
                                                px=self._px)
        try:
            w = near or self.f_ly_colors
            win.update_idletasks()
            x, y = w.winfo_rootx(), w.winfo_rooty() + w.winfo_height() + self._px(4)
            # kept on the monitor of the button: Tk's screen size is the first monitor only, the clamp to it threw the
            # picker onto the other monitor (window test 2.12.: "öffnet sich am anderen bildschirm")
            l, t, r, bt = self._monitor_at(w.winfo_rootx(), w.winfo_rooty(), work=True)
            x = max(l, min(x, r - win.winfo_reqwidth()))
            if y + win.winfo_reqheight() > bt:
                y = max(t, w.winfo_rooty() - win.winfo_reqheight() - self._px(4))
            win.geometry(f"+{x}+{y}")
            win.deiconify()
        except (tk.TclError, AttributeError):
            pass
        idle(win, self._ly_color_front, win)

    def _ly_color_front(self, win):
        """The picker in front of the Layout window and active (not _raise_small: it would own it by PxC again)."""
        if not self._alive(win):
            return
        try:
            win.lift(self._layout_win)
            win.focus_force()
        except tk.TclError:
            return
        if winlink.available():
            winlink.own(win, self._layout_win)
            winlink.activate(win, api=self.__dict__.get("_ly_api"))

    def _ly_color_outside(self, e):
        """A click beside the colour picker, in the Layout window or the PxC window, is Cancel (sixth round, user 1.12.
        evening). The swatch itself opens it again (its own binding runs first), so it does not count."""
        if not self._alive(self.__dict__.get("_color_win")):
            return
        if e.widget is getattr(self, "sw_ly_col", None):
            return
        self._ly_color_close()

    def _ly_color_close(self):
        win, self._color_win = self.__dict__.get("_color_win"), None
        self._ly_picker = None
        if self._alive(win):
            win.destroy()

    def _ly_go_state(self) -> tuple[str, str, str]:
        """(text, state, tooltip) of the Layout window's Generate: while a run is on it is "Add to queue" like the PxC
        window's, grey when this function can't wait in the queue now (sixth round, user 1.12. evening: Layout to Image queues
        like choice D of 23.11., only behind itself)."""
        kind = self._queue_row_kind() if hasattr(self, "_queue_row_kind") else ""
        if kind == "open":
            return ADD_QUEUE_TEXT, "normal", LAYOUT_QUEUE_TIP
        if kind == "locked":
            return ADD_QUEUE_TEXT, "disabled", self._queue_refusal() or LAYOUT_QUEUE_TIP
        return "Generate", "normal", LAYOUT_GO_TIP

    def _ly_main_stops(self) -> tuple[bool, bool]:
        """(Stop run, Stop all) shown in the PxC window's Generate row now."""
        out = []
        for name in ("b_stop_run", "b_stop_all"):
            try:
                out.append(getattr(self, name).winfo_manager() == "grid")
            except (tk.TclError, AttributeError):
                out.append(False)
        return out[0], out[1]

    def _ly_pack_go(self, stops: tuple[bool, bool]):
        """Generate on the right of the row, Stop run and Stop all right of it when shown (order as in the PxC window)."""
        if stops == self._ly_stops_shown:
            return
        self._ly_stops_shown = stops
        gap = self._px(GO_ROW_GAP_PX)
        for b in (self.b_ly_stop_all, self.b_ly_stop_run, self.b_ly_generate):
            b.pack_forget()
        shown = [b for b, on in ((self.b_ly_stop_all, stops[1]), (self.b_ly_stop_run, stops[0])) if on]
        for i, b in enumerate(shown):        # packed from the right: the last button first
            b.pack(side="right", padx=(gap, self._px(10) if i == 0 else 0))
        self.b_ly_generate.pack(side="right", padx=(self._px(10), 0 if shown else self._px(10)))

    def _ly_go_follow(self, gen: int | None = None):
        if not self._alive(getattr(self, "_layout_win", None)) or gen not in (None, self._ly_gen):
            return
        try:
            text, state, tip = self._ly_go_state()
            b = self.b_ly_generate
            if str(b.cget("text")) != text or str(b.cget("state")) != state:
                b.configure(text=text, state=state)
            self.tt_ly_generate.text = tip
            self._ly_pack_go(self._ly_main_stops())
            for mine, name in ((self.b_ly_stop_run, "b_stop_run"), (self.b_ly_stop_all, "b_stop_all")):
                main = getattr(self, name, None)
                if main is not None and str(mine.cget("state")) != str(main.cget("state")):
                    mine.configure(state=str(main.cget("state")))
        except (tk.TclError, AttributeError):
            pass
        gen = self._ly_gen
        later(self.root, LAYOUT_GO_MS, lambda: self._ly_go_follow(gen))

    def _ly_generate_key(self):
        """Ctrl+Enter in the Layout window: Generate, as in the PxC window (user 1.12. evening)."""
        self._ly_end_edit(keep=True)
        self.generate()
        return "break"

    def _ly_stop_key(self):
        """Ctrl+Alt+Enter in the Layout window: stops the run, as in the PxC window."""
        self.stop()
        return "break"

    def _ly_color_remove(self, k: int = 0):
        """Right-click on the swatch: the box has no colour of its own any more (its neon frame again)."""
        if self._ly_sel is None or not self._layout_get()["boxes"][self._ly_sel]["palette"] or self._ly_colors_off():
            return
        self._ly_last_edit = None
        self._ly_change_box(self._ly_sel, palette=[])

    def _ly_undo_key(self, e):
        if _is_field(e.widget, ("Entry", "TEntry", "Text")):
            return None           # the field's own undo
        stack = self.__dict__.get("_ly_undo") or []
        if stack:
            self._ly_last_edit = None
            self._layout_set(stack.pop(), undo=False)
        return "break"

    # ---------- JSON and saved layouts ----------

    def _ly_json_toggle(self):
        show = not self.v_ly_json_open.get()
        self.v_ly_json_open.set(show)
        self.b_ly_json.configure(text=LAYOUT_JSON_HIDE if show else LAYOUT_JSON_SHOW)
        if show:
            self.f_ly_json.pack(fill="both", expand=True, pady=(4, 0), after=self._ly_json_row)
            self._ly_fill_json(force=True)
        else:
            self.f_ly_json.pack_forget()

    def _ly_json_copy(self):
        """Copy JSON (user 1.12. evening): the whole layout, compact or indented as Output ▾ says."""
        text = lay.to_json(self._layout_get(), compact=bool(self._ly_view()["compact"]))
        try:
            self._layout_win.clipboard_clear()
            self._layout_win.clipboard_append(text)
            self._status("Layout JSON copied.")
        except (tk.TclError, AttributeError):
            pass

    def _ly_json_apply(self):
        try:
            new = lay.from_json(self.t_ly_json.get("1.0", "end"))
        except ValueError as e:
            self.lbl_ly_json.configure(text=str(e))
            return
        self._ly_last_edit = None
        self._ly_sel = 0 if new["boxes"] else None
        self._layout_set(new)
        self._ly_fill_json(force=True)

    def _ly_menu_build(self) -> PopMenu:
        """The Templates menu, worded like the KJNodes box editor (user 1.12. evening): + Save as…, then one entry per saved
        template with Load (replaces everything), Insert its boxes only, Save current (overwrite) and Delete template."""
        kw = {"scale": getattr(self, "ui", 1.0)}           # drawn like every other menu of the app (user 1.12.)
        menu = PopMenu(self._layout_win, **kw)
        menu.add_command(label=LAYOUT_TPL_SAVE, command=self._ly_save_as)
        menu.add_separator()
        named = lay.saved(cfgmod.get_setting)
        if not named:
            menu.add_command(label=LAYOUT_TPL_NONE, state="disabled")
        self._ly_tpl_menus = []
        for name in named:
            sub = PopMenu(self._layout_win, **kw)
            sub.add_command(label=LAYOUT_TPL_LOAD, command=lambda n=name: self._ly_load(n))
            sub.add_command(label=LAYOUT_TPL_INSERT, command=lambda n=name: self._ly_insert(n))
            sub.add_command(label=LAYOUT_TPL_OVERWRITE, command=lambda n=name: self._ly_overwrite(n))
            sub.add_separator()
            sub.add_command(label=LAYOUT_TPL_DELETE, command=lambda n=name: self._ly_delete_named(n))
            self._ly_tpl_menus.append(sub)
            menu.add_cascade(label=name, menu=sub)
        return menu

    def _ly_menu(self):
        menu = self._ly_menu_build()
        b = self.b_ly_menu
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _ly_ask(self, title: str, text: str, ok: str, on_ok, entry: str | None = None):
        """A small PxC window instead of a Windows dialog (user 1.12. evening): `text`, a field when `entry` is not None,
        Cancel and `ok` (blue, Enter). `on_ok(value)` gets the field's text (or "") when OK is pressed."""
        old = self.__dict__.get("_ly_ask_win")
        if self._alive(old):
            old.destroy()
        win, body = self._small_window(title, lambda: close(), at="menu")
        self._ly_ask_win = win
        stay_above(win, self._layout_win)

        def close():
            self._ly_ask_win = None
            if self._alive(win):
                win.destroy()

        def go():
            value = var.get() if var is not None else ""
            close()
            on_ok(value)
        ttk.Label(body, text=text, justify="left", wraplength=self._px(300)).pack(anchor="w")
        var = None
        if entry is not None:
            var = tk.StringVar(master=win, value=entry)
            e = self.e_ly_ask = ttk.Entry(body, textvariable=var, width=32)
            e.pack(fill="x", pady=(self._px(6), 0))
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(self._px(10), 0))
        self.b_ly_ask_ok = ttk.Button(row, text=ok, style="SetAccent.TButton", command=go)
        self.b_ly_ask_ok.pack(side="right")
        ttk.Button(row, text="Cancel", style="SetSmall.TButton", command=close).pack(side="right", padx=(0, self._px(6)))
        win.bind("<Return>", lambda ev: (go(), "break")[1])
        win.bind("<KP_Enter>", lambda ev: (go(), "break")[1])
        try:
            near = self.b_ly_menu
            win.update_idletasks()
            l, _t, r, _b = self._monitor_at(near.winfo_rootx(), near.winfo_rooty(), work=True)    # its monitor, like the colour picker
            x = max(l, min(near.winfo_rootx(), r - win.winfo_reqwidth()))
            win.geometry(f"+{x}+{near.winfo_rooty() + near.winfo_height() + self._px(4)}")
            win.deiconify()
        except (tk.TclError, AttributeError):
            pass
        idle(win, self._ly_color_front, win)
        if entry is not None:
            idle(win, lambda: self.e_ly_ask.focus_set())
        return win

    def _ly_save_as(self):
        self._ly_ask("Save template", LAYOUT_TPL_NAME, "Save", self._ly_save_named, entry="")

    def _ly_save_named(self, name: str):
        name = " ".join(str(name or "").split())
        if not name:
            return
        if name in lay.saved(cfgmod.get_setting):
            self._ly_ask("Save template", f"Overwrite template “{name}”?", "Overwrite", lambda _v: self._ly_overwrite(name))
            return
        self._ly_overwrite(name)

    def _ly_overwrite(self, name: str):
        try:
            lay.save_named(cfgmod.get_setting, cfgmod.set_setting, name, self._layout_get())
        except (ValueError, OSError) as e:
            self._status(str(e), error=True)

    def _ly_load(self, name: str):
        got = lay.saved(cfgmod.get_setting).get(name)
        if got is not None:
            self._ly_last_edit = None
            self._ly_sel = 0 if got["boxes"] else None
            self._layout_set(got)

    def _ly_insert(self, name: str):
        """The template's boxes after the boxes there are (its canvas tags are left out)."""
        got = lay.saved(cfgmod.get_setting).get(name)
        if not got or not got["boxes"]:
            return
        cur = self._layout_get()
        self._ly_last_edit = None
        self._ly_sel = len(cur["boxes"])
        self._layout_set({**cur, "boxes": list(cur["boxes"]) + [self._ly_fresh(b) for b in got["boxes"]]})

    def _ly_delete_named(self, name: str):
        self._ly_ask("Delete template", f"Delete template “{name}”?", "Delete",
                     lambda _v: lay.delete_named(cfgmod.get_setting, cfgmod.set_setting, name))

    # ---------- focus and closing ----------

    def _ly_press_any(self, e):
        """A click anywhere in the window (it has no title bar): the keys go to a clicked field, else to the canvas."""
        w = e.widget
        self._ly_color_outside(e)
        if _is_field(w, ("Entry", "TEntry", "Text", "TCombobox", "Listbox")):
            self._ly_focus(w)
        elif w is not self.cv_ly:
            self._ly_focus(self.cv_ly)

    def _ly_name(self, w) -> str:
        """A short name of a widget for the log: canvas, desc, text, tags, meta, layout, plugin, or its Tk path."""
        if w is None:
            return "none"
        names = {getattr(self, "cv_ly", None): "canvas", getattr(self, "e_ly_meta", None): "meta",
                 getattr(self, "lb_ly", None): "list", getattr(self, "_layout_win", None): "layout", self.root: "plugin"}
        names.update({e: k for k, e in (getattr(self, "e_ly", None) or {}).items()})
        try:
            if w in names:
                return names[w]
            top = w.winfo_toplevel()
            where = "layout" if top is getattr(self, "_layout_win", None) else "plugin" if top is self.root else "other"
            return f"{where}:{w.winfo_class()}"
        except (tk.TclError, AttributeError, KeyError, TypeError):
            return str(w)

    def _ly_trace(self, event: str, widget, frames: bool = True, **fields):
        """One line in comfy-net.log while the Layout window is open: the event, its widget, Tk's focus and the window
        Windows has in front (layout / plugin / other). `frames` False: nothing for a frame (Tk tells every frame around
        the focused field as well). Never raises."""
        try:
            win = getattr(self, "_layout_win", None)
            if not self._alive(win):
                return
            if not frames and _is_field(widget, ("Frame", "TFrame")):
                return
            try:
                now = self.root.focus_get()
            except (tk.TclError, KeyError):
                now = None
            fg = ""
            if winlink.available():
                api = self.__dict__.get("_ly_api") or winlink.Win32Api()
                self._ly_api = api
                h = api.foreground()
                fg = ("layout" if h == api.wrapper_of(win) else "plugin" if h == api.wrapper_of(self.root)
                      else f"other:{h}")
            jobqueue.qlog(self.bridge, event, w=self._ly_name(widget), focus=self._ly_name(now), fg=fg, **fields)
        except Exception:
            pass

    def _ly_focus(self, widget):
        try:
            self._layout_win.focus_force()
            widget.focus_set()
        except (tk.TclError, AttributeError):
            return
        # Tk's focus alone is not enough on Windows: after a run Windows had no window in front and the keys went nowhere
        # (window test 1.12., comfy-net.log); the window becomes the active one of Windows too
        got = winlink.activate(self._layout_win, api=self.__dict__.get("_ly_api"))
        if got and got != "already":
            self._ly_trace("ly_activate", widget, got=got)

    def _ly_toggle_min(self):
        """Minimised, only the header of the Layout window stays; again, everything comes back as it was."""
        win = getattr(self, "_layout_win", None)
        body = getattr(win, "_pcc_body", None)
        if not self._alive(win) or body is None:
            return
        self._ly_min = not self._ly_min
        if self._ly_min:
            try:
                self._ly_end_edit(keep=True)
                self._ly_color_close()
            except (tk.TclError, AttributeError):
                pass
        self._small_set_min(win, self._ly_min, getattr(self, "b_ly_min", None), getattr(self, "tt_ly_min", None),
                            (LAYOUT_MIN_TIP, LAYOUT_UNMIN_TIP), getattr(self, "_ly_corner", None))

    def _ly_close(self):
        self._ly_end_edit(keep=True)
        self._ly_color_close()
        ask = self.__dict__.get("_ly_ask_win")
        if self._alive(ask):
            ask.destroy()
        win, self._layout_win = getattr(self, "_layout_win", None), None
        self._ly_mode = self._ly_rubber = None
        if self._alive(win):
            win.destroy()
        self._focus_plugin()
