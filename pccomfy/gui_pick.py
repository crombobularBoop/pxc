"""The Cut out window (user 30.11.: the scissors and Pick object in one window, the tabs BiRefNet, RMBG-2.0, SAM 3,
RMBG-3.0; docs/plan/rmbg3.md). The background removers cut out the main object of the area after Compute (RMBG-3.0 with
an optional note); the SAM 3 tab is Pick object (user 25.11.; docs/plan/sam3-klick.md), in which a click on a thing
selects it. Left click adds what is under it, right click takes it away (choice 1A), a word in
Find finds what it names; the blue overlay is SAM 3's mask after each click, "Use as selection" makes it the selection in
PhotoCraft (it replaces the one there, choice 4A; PxC's Undo brings that back). The click logic is pccomfy/sampick.py, the
jobs Bridge.pick_open / pick_masks / pick_use (bridge_tools.py). Locked while a run is on (choice 2A); clicks that come
while SAM 3 works are computed together afterwards (choice 3A)."""
from __future__ import annotations

import queue

from PIL import Image

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from . import hostos, sampick, workflows
from .gui_theme import SMALL_ICON_PX

PICK_VIEW_W, PICK_VIEW_H = 600, 440      # the largest the picture opens at (px before scaling; user 25.11.: smaller than 760 × 560)
PICK_MIN_W = 440                         # the window is never narrower (its three buttons since 30.11.), a fallback before Tk knows their width
PICK_MIN_H = 160                         # a tall picture shrinks to this height at most (px before scaling)
PICK_MAX_SCALE = 2.0                     # the grip enlarges the picture at most this much
PICK_SCREEN_GAP = 12                     # room kept to the edges of the work area (px before scaling)
PICK_OVERLAY = 0.5                       # how strongly the picked area is tinted blue
PICK_POLL_MS = 40
PICK_REFOCUS_MS = 60      # ms after a tab click: the keys go to the tab's field once more (window test 30.11.)
PICK_DOT = 5                             # radius of a click mark (px before scaling)
PICK_ADD_COLOR, PICK_SUB_COLOR = "#39A95D", "#e5484d"
PICK_HINT = ("Click an object to select it (it turns blue). Right-click an object to deselect it, or a point to remove it. "
             "Enter: use the blue area as the selection.")
PICK_BUSY = "Finding…"
PICK_EMPTY_CLICK = "Nothing found at that point: click right on the object."
PICK_NOTHING = "Nothing is picked yet: click on the object (or type a word in Find)."
PICK_WAIT = "Still finding: one moment."
CUT_TAB_TEXT = {"birefnet": "BiRefNet", "rmbg2": "RMBG-2.0", "sam3": "SAM 3", "rmbg3": "RMBG-3.0"}
# G6 (user 2.12.: "passende beschreibung bei jedem modell unter das vorschau fenster geben"): one line per tab under the picture
CUT_ABOUT = {
    "birefnet": "BiRefNet: fast and reliable for one clear main object (person, product, animal); fine hair can come out "
                "a little hard.",
    "rmbg2": "RMBG-2.0: clean, soft edges on photos of people and products, good with hair.",
    "sam3": "SAM 3: takes exactly what you click or name, also one thing of many or several things; sharp edge.",
    "rmbg3": "RMBG-3.0: soft edges for hair, fur, glass, smoke and other see-through parts; with a note it reads the "
             "picture first (slower).",
}
CUT_HINT = ("The main object of the area is cut out (blue). Create layer with mask, or Use as selection (Enter).")
CUT_MIN_TIP = "Minimise: only this header stays. Click again to show the Cut out window."
CUT_UNMIN_TIP = "Show the Cut out window again."
CUT_BUSY = "Cutting out…"
CUT_REREAD_TIP = "Read the picture again from PhotoCraft (your selection, if there is one)."     # proposal (G50: wording open)
CUT_REREAD_BUSY = "Wait until the cut out is ready, then read the picture again."
CUT_REREAD_PX = round(SMALL_ICON_PX * 0.75)     # beside the title, the size of the lock (G49)
CUT_READY = "Press Compute (Enter) to cut out the main object of the area."
# with a PhotoCraft selection the texts name it instead of "The area of your selection." before them (G28, user 4.12.:
# "holprig", choice "In den Satz einbauen")
CUT_READY_SEL = "Press Compute (Enter) to cut out the main object of your selection."
CUT_HINT_SEL = "The main object of your selection is cut out (blue). Create layer with mask, or Use as selection (Enter)."
SEL_SHOWN = "Showing your selection. "
CUT_NOTHING = "Nothing found to cut out in this area."
# shorter (G40, user 8.12.: "prüfe den erklärtext bei rmbg 3, der ist zu lang"); what RMBG-3.0 is good at stands in CUT_ABOUT
# clearer (G52, user 9.12.: "den text besser schreiben ... klarer!"; proposal, two others shown to him)
RMBG3_HINT = ("Leave the field empty for a quick cut out. For see-through parts, describe the object "
              "(like \"glass vase with water\"): slower, but cleaner.")
CUT_FIND_PLACEHOLDER = "Find"                                       # grey in the empty field of SAM 3 (G40, user 7.12.)
RMBG3_NOTE_PLACEHOLDER = "Describe what the object is made of"      # grey in the empty field of RMBG-3.0 (G40, user 7.12.; capital D, G51)
RMBG3_NOTE_TIP = "Optional: what the object is or what it is made of. Empty = the fast way without the text model."
RMBG3_HARD_TIP = "A sharp edge without see-through pixels, instead of the soft edge."
RMBG3_NO_NODE = "RMBG-3.0 needs ComfyUI 0.46 or newer: update ComfyUI."


def pick_scale_limits(img: tuple[int, int], start: float, min_w: int, min_h: int, room: tuple[int, int]) -> tuple[float, float]:
    """The smallest and the largest scale of the picture (img = its size). Smallest: where the window reaches the width of
    its buttons (min_w) or the picture min_h high, never above the start. Largest: what still fits the work area
    (room = the width and height left for the picture), at most PICK_MAX_SCALE, never below the start."""
    w, h = max(1, img[0]), max(1, img[1])
    lo = min(start, min_w / w if w >= h else min_h / h)      # an upright picture is narrower than the buttons anyway
    hi = max(start, min(PICK_MAX_SCALE, room[0] / w, room[1] / h))
    return lo, hi


class PickWinMixin:
    # ---------- the footer button ----------

    def _pick_ckpt(self) -> str | None:
        """The SAM 3 file ComfyUI lists (the official one, or the int8 file); not read yet: the official name (the click tries)."""
        inv = getattr(self, "inv", None)
        if inv is None:
            return sampick.SAM3_FILE
        if not hasattr(inv, "found"):           # a bare inventory (tests): only has()
            return sampick.SAM3_FILE if inv.has(sampick.SAM3_FILE) else None
        return inv.found(sampick.SAM3_FILE) or sampick.sam3_file((getattr(inv, "lists", None) or {}).get("checkpoint"))

    def _pick_node_ok(self) -> bool:
        inv = getattr(self, "inv", None)
        missing = getattr(inv, "missing_nodes", None)
        return missing is None or not missing([sampick.SAM3_NODE])

    def _cut_tab_reason(self, key: str) -> str:
        """Why a tab of the Cut out window is grey ("" = it can be used): the SAM 3 node or file, a model file, RMBG-3.0's nodes."""
        if key == "sam3":
            return PICK_NO_NODE if not self._pick_node_ok() else PICK_MISSING if not self._pick_ckpt() else ""
        inv = getattr(self, "inv", None)
        if key == "rmbg3":
            nodes = getattr(inv, "missing_nodes", None)
            if nodes is not None and nodes(workflows.cutout_nodes(key)):
                return RMBG3_NO_NODE
        missing = [f for f in workflows.CUTOUT_FILES[key] if inv is not None and not inv.has(f)]
        if missing:
            return f"{', '.join(missing)} is missing: download it in the gear window, Models, Cut out & Preview."
        return ""

    def _cut_tabs_ok(self) -> list[str]:
        return [k for k in workflows.CUT_TABS if not self._cut_tab_reason(k)]

    def _update_pick_button(self):
        """The Cut out button: grey while no tab can be used, and while a run is on (choice 2A); the tooltip says why."""
        b = getattr(self, "b_cut", None)
        if b is None:
            return
        reason = CUTOUT_MISSING if not self._cut_tabs_ok() else CUT_NOT_IN_RUN if self._something_runs() else ""
        try:
            b.configure(state="disabled" if reason else "normal")
        except tk.TclError:
            return
        self.tt_cut.text = CUTOUT_TIP + ("\n\n" + reason if reason else "")

    # ---------- the window ----------

    def open_pick(self):
        win = getattr(self, "_pick_win", None)
        if self._alive(win):
            self._raise_small(win)
            return
        if self._something_runs() or (self.worker and self.worker.is_alive()) or self._blocked_by_batch():
            self._status(CUT_NOT_IN_RUN)
            return
        if not self._cut_tabs_ok():
            self._status(CUTOUT_MISSING, error=True)
            return
        ckpt = self._pick_ckpt() or sampick.SAM3_FILE
        win, body = self._small_window("Cut out", self._pick_close, at="settings")
        try:
            win.withdraw()      # shown once it is built and laid out (below): no half-drawn first frame, user 25.11.
        except tk.TclError:
            pass
        self._pick_win = win
        # minimise like the Layout window (user 2.12.): the button left of ✕, a double-click on the header; the width stays
        self._pk_min = False
        self.b_pick_min, self.tt_pick_min = self._small_min_button(win, self._pick_toggle_min, CUT_MIN_TIP)
        self._small_lock_button(win, "cutout")      # left of the minimise button (user 9.12.)
        bar = getattr(win, "_pcc_bar", None)
        if bar is not None:          # G50 (user 9.12.): a round arrow beside the title reads the picture again
            self.b_pick_reread = ttk.Button(bar, image=self._icon("refresh", px=CUT_REREAD_PX), style="Link.TButton",
                                            command=self._pick_reread)
            self.b_pick_reread.pack(side="left", padx=(6, 0))
            Tooltip(self.b_pick_reread, CUT_REREAD_TIP)
        self._pk_q = queue.Queue()
        self._pk_state = None
        self._pk_image = None
        self._pk_scale = 1.0
        self._pk_photo = self._pk_view = self._pk_drag = None
        self._pk_rough = False
        self._pk_busy = self._pk_dirty = self._pk_using = False
        self._pk_poll_job = None
        self._pk_tab = None
        self._pk_selection = False
        self._pk_soft = {}          # tab -> the background remover's soft mask at the region's full size
        self._pk_soft_view = {}     # the same at the size of the window's picture

        # the tabs on top (user 30.11.: BiRefNet, RMBG-2.0, SAM 3, RMBG-3.0); a grey one says in its tooltip why
        tabs = ttk.Frame(body)
        tabs.pack(fill="x", pady=(0, 6))
        self.b_cut_tabs = {}
        for key in workflows.CUT_TABS:
            btn = ttk.Button(tabs, text=CUT_TAB_TEXT[key], style="SetSmall.TButton", command=lambda k=key: self._pick_tab(k))
            btn.pack(side="left", padx=(0, 4))
            why = self._cut_tab_reason(key)
            if why:
                btn.configure(state="disabled")
            Tooltip(btn, why or f"Cut out with {CUT_TAB_TEXT[key]}.")
            self.b_cut_tabs[key] = btn
        self._pk_tabs_row = tabs

        # the text field of SAM 3 (Find) and of RMBG-3.0 (the note), shown in its tab under the picture and its texts, over
        # the buttons (G40, user 8.12.: "gib diese suchzeilen UNTER das bild, über den buttons"; was on top since 25.11.)
        tools = ttk.Frame(body)
        self.v_pick_find = tk.StringVar(value="")
        self.e_pick_find = ttk.Entry(tools, textvariable=self.v_pick_find, width=16, style="Field.TEntry")
        self.e_pick_find.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._entry_placeholder(self.e_pick_find, self.v_pick_find, CUT_FIND_PLACEHOLDER)      # G40: no label left of the field
        self.e_pick_find.bind("<Return>", lambda e: (self._pick_enter(), "break")[1])
        self.e_pick_find.bind("<KP_Enter>", lambda e: (self._pick_enter(), "break")[1])
        Tooltip(self.e_pick_find, "A word for what to select, like \"dog\" or \"cup\". Several with commas; \"cup:2\" takes at most two.")
        self.b_pick_find = ttk.Button(tools, text="Find", style="SetSmall.TButton", command=self._pick_find)
        self.b_pick_find.pack(side="left")
        # the options of RMBG-3.0 (user 30.11.: the note in its tab; G40 7.12.: a placeholder in the field, no label)
        rm3 = ttk.Frame(body)
        self.v_rmbg3_note = tk.StringVar(value="")
        self.e_rmbg3_note = ttk.Entry(rm3, textvariable=self.v_rmbg3_note, width=16, style="Field.TEntry")
        self.e_rmbg3_note.pack(side="left", fill="x", expand=True)
        self._entry_placeholder(self.e_rmbg3_note, self.v_rmbg3_note, RMBG3_NOTE_PLACEHOLDER)
        self.e_rmbg3_note.bind("<Return>", lambda e: (self._pick_cut_compute(), "break")[1])
        self.e_rmbg3_note.bind("<KP_Enter>", lambda e: (self._pick_cut_compute(), "break")[1])
        Tooltip(self.e_rmbg3_note, RMBG3_NOTE_TIP)
        # BiRefNet and RMBG-2.0 have no row on top (G40): only Compute, at the bottom left
        self._pk_tool_frames = {"sam3": tools, "rmbg3": rm3}

        self.cv_pick = tk.Canvas(body, width=self._px(PICK_MIN_W), height=self._px(220), bg=PANEL, highlightthickness=0,
                                 cursor="crosshair", takefocus=1)
        self.cv_pick.pack(anchor="w")
        self.lbl_cut_about = ttk.Label(body, text="", style="SetMuted.TLabel", wraplength=self._px(PICK_MIN_W),
                                       justify="left")       # G6: what the tab's model is good at, under the picture
        self.lbl_cut_about.pack(anchor="w", fill="x", pady=(6, 0))
        self.cv_pick.bind("<Button-1>", lambda e: self._pick_click(e, True))
        hostos.bind_right_click(self.cv_pick, lambda e: self._pick_click(e, False))
        self.lbl_pick = ttk.Label(body, text="Reading the picture from PhotoCraft…", style="SetMuted.TLabel",
                                  wraplength=self._px(PICK_MIN_W), justify="left")
        self.lbl_pick.pack(anchor="w", fill="x", pady=(6, 0))

        # two rows of buttons (G40, user 8.12.): the tab's own buttons, then Cancel, Create layer with mask and Use as
        # selection, all at the left; the tab's text field (Find, RMBG-3.0's note) sits under the picture over them
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        row2 = ttk.Frame(body)
        row2.pack(fill="x", pady=(6, 0))
        self._pk_btn_row = row
        self.b_pick_cancel = ttk.Button(row2, text="Cancel", style="SetSmall.TButton", command=self._pick_close)
        self.b_pick_cancel.pack(side="left", padx=(0, 4))
        self.b_pick_layer = ttk.Button(row2, text="Create layer with mask", style="SetSmall.TButton",
                                       command=lambda: self._pick_use(layer=True))
        self.b_pick_layer.pack(side="left", padx=(0, 4))
        Tooltip(self.b_pick_layer, "A copy of the visible picture becomes a new layer on top, the blue area its layer mask "
                                   "(like Cut out). The selection in PhotoCraft stays.")
        self.b_pick_use = ttk.Button(row2, text="Use as selection", style="SetSmall.TButton", command=self._pick_use)   # blue once computed (G40)
        self.b_pick_use.pack(side="left", padx=(0, self._px(14)))       # room for the grip in the corner
        Tooltip(self.b_pick_use, "The blue area becomes the selection in PhotoCraft (it replaces the selection there; "
                                 "Undo brings that back).")
        # bottom left (G40, user 7.12.): SAM 3 Undo point and Clear points; RMBG-3.0 Compute, then Hard edge; BiRefNet and
        # RMBG-2.0 Compute. Compute is blue; Use as selection turns blue once there is a result (_pick_use_style).
        sam_b, rm3_b, bg_b = ttk.Frame(row), ttk.Frame(row), ttk.Frame(row)
        self.b_pick_undo = ttk.Button(sam_b, text="Undo point", style="SetSmall.TButton", command=self._pick_undo)
        self.b_pick_undo.pack(side="left", padx=(0, 4))
        Tooltip(self.b_pick_undo, "Takes the last point back (Ctrl+Z).")
        self.b_pick_clear = ttk.Button(sam_b, text="Clear points", style="SetSmall.TButton", command=self._pick_clear)
        self.b_pick_clear.pack(side="left")
        Tooltip(self.b_pick_clear, "Takes every point and the Find word away.")
        self.b_rmbg3_go = ttk.Button(rm3_b, text="Compute", style="SetAccent.TButton", command=self._pick_cut_compute)
        self.b_rmbg3_go.pack(side="left")
        self.v_rmbg3_hard = tk.BooleanVar(value=False)
        self.cb_rmbg3_hard = ttk.Checkbutton(rm3_b, text="Hard edge", variable=self.v_rmbg3_hard)
        self.cb_rmbg3_hard.pack(side="left", padx=(8, 0))
        Tooltip(self.cb_rmbg3_hard, RMBG3_HARD_TIP)
        self.b_cut_go = ttk.Button(bg_b, text="Compute", style="SetAccent.TButton", command=self._pick_cut_compute)
        self.b_cut_go.pack(side="left")
        Tooltip(self.b_cut_go, "Cuts out the main object of the area (Enter).")
        self._pk_bottom = {"sam3": sam_b, "rmbg3": rm3_b, "birefnet": bg_b, "rmbg2": bg_b}
        self._pk_rows = (tabs, tools, rm3, row, row2)

        # the grip in the bottom right corner: drag it to make the picture larger or smaller, in proportion (user 25.11.)
        grip = self.pick_grip = corner_grip(win, MUTED, 10, self._px(9))         # macOS: drawn (G54)
        grip.place(relx=1.0, rely=1.0, x=-2, y=-1, anchor="se")
        grip.bind("<ButtonPress-1>", self._pick_grip_start)
        grip.bind("<B1-Motion>", self._pick_grip_move)
        grip.bind("<ButtonRelease-1>", self._pick_grip_end)
        Tooltip(grip, "Drag to make the window larger or smaller.")

        # keys: a window without a title bar gets no keyboard focus from a click by itself, so every click anywhere in it
        # takes it (user 25.11.: Enter and Ctrl+Z did nothing after a click in the picture, Escape nothing after a click
        # into the plugin and back onto this window); the keys go to a clicked text field (Find, RMBG-3.0's "Made of",
        # which got nothing typed before, window test 30.11.), else to the picture
        win.bind("<ButtonPress>", self._pick_press, add="+")
        hostos.bind_shortcut(win, "<Control-z>", lambda e: self._pick_undo() if self._pk_tab == "sam3" else None)
        hostos.bind_shortcut(win, "<Control-Z>", lambda e: self._pick_undo() if self._pk_tab == "sam3" else None)
        win.bind("<Return>", lambda e: self._pick_use())
        win.bind("<KP_Enter>", lambda e: self._pick_use())      # the Enter of the number pad too
        self._pick_buttons(False)

        def work():
            try:
                self._pk_q.put(("open", self.bridge.pick_open(ckpt)))
            except (BridgeError, ComfyError, PhotoCraftError, ValueError, OSError) as e:
                self._pk_q.put(("error", f"Error: {e}"))
            except Exception as e:
                self._pk_q.put(("error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)     # PhotoCraft is busy: no run starts meanwhile
        self.worker.start()
        self._pk_poll_job = later(win, PICK_POLL_MS, self._pick_poll)
        # a window without a title bar showed its first frame half drawn when opened again (the grip top left, broken
        # picture parts, user 25.11.): it appears only once Tk has laid it out
        try:
            win.update_idletasks()
            win.deiconify()
        except tk.TclError:
            pass
        self._raise_small(win)

    def _pick_buttons(self, on: bool):
        for b in (self.b_pick_undo, self.b_pick_clear, self.b_pick_use, self.b_pick_layer, self.b_pick_find, self.b_rmbg3_go,
                  self.b_cut_go):
            try:
                b.configure(state="normal" if on else "disabled")
            except tk.TclError:
                pass
        for key, b in getattr(self, "b_cut_tabs", {}).items():
            try:
                b.configure(state="normal" if on and not self._cut_tab_reason(key) else "disabled")
            except tk.TclError:
                pass

    def _pick_say(self, text: str, error: bool = False):
        try:
            self.lbl_pick.configure(text=text, style="SetRed.TLabel" if error else "SetMuted.TLabel")
        except tk.TclError:
            pass

    def _pick_poll(self):
        win = getattr(self, "_pick_win", None)
        if not self._alive(win):
            return
        try:
            while True:
                kind, data = self._pk_q.get_nowait()
                self._pick_event(kind, data)
        except queue.Empty:
            pass
        if self._alive(getattr(self, "_pick_win", None)):
            self._pk_poll_job = later(win, PICK_POLL_MS, self._pick_poll)

    def _pick_event(self, kind, data):
        if kind == "open":
            self._pick_show(data)
        elif kind == "masks":
            self._pk_busy = False
            self._pk_state.store(data)
            if self._pk_dirty or self._pk_state.needed():
                self._pk_dirty = False
                self._pick_compute()
            else:
                self._pick_draw()
                self._pick_result_text()
        elif kind == "cut":
            key, mask = data
            self._pk_busy = False
            self._pick_buttons(True)
            self._pk_soft[key] = mask
            self._pk_soft_view[key] = mask.resize(self._pk_image.size, Image.BILINEAR)
            if key == self._pk_tab:
                self._pick_draw()
                self._pick_tab_text()
        elif kind == "used":
            self._pick_close(keep=True)
            self._status(data)
            sync = getattr(self, "_sync_history_buttons", None)
            if sync:
                sync()
        elif kind == "error":
            self._pk_busy = self._pk_using = False
            self._pick_say(data, error=True)
            self._pick_buttons(self._pk_state is not None)

    def _pick_show(self, got: dict):
        """The picture is there: size the canvas to it and let the clicks begin."""
        im = got["image"].convert("RGB")
        self._pk_image = im
        self._pk_state = sampick.PickState(im.size)
        self._pk_min_w = self._pick_min_w()
        room = self._pk_room()
        start = min(1.0, self._px(PICK_VIEW_W) / im.width, self._px(PICK_VIEW_H) / im.height,
                    room[0] / im.width, room[1] / im.height)        # a small monitor: the whole window fits its work area
        # it opens beside PxC on the free side: as wide as that side allows, while the buttons still fit (G27, user 3.12.)
        side = self._side_room() - self._pick_chrome()[0] if hasattr(self, "_side_room") else 0
        if side >= self._pk_min_w:
            start = min(start, side / im.width)
        self._pk_limits = pick_scale_limits(im.size, start, self._pk_min_w, self._px(PICK_MIN_H), room)
        # hidden while it grows from the small "Reading…" window to the picture's size and moves into the work area: a
        # window without a title bar showed broken drawing there (a large picture, opened again after Escape, user 25.11.)
        win = self._pick_win
        try:
            pos = int(win.winfo_rootx()), int(win.winfo_rooty())
            win.withdraw()
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pos = None
        self._pk_selection = bool(got.get("selection"))
        self._pick_buttons(True)
        usable = [k for k in workflows.CUT_TABS if not self._cut_tab_reason(k)]
        first = workflows.CUT_START if workflows.CUT_START in usable else (usable[0] if usable else "sam3")
        again, self._pk_reread_tab = getattr(self, "_pk_reread_tab", None), None
        if again in usable:          # read again (G50): the tab that was open stays
            first = again
        self._pick_tab(first, draw=False)
        self._pick_fit(start)
        if pos is not None and not getattr(win, "_pcc_moved", False):
            try:            # grown to the picture: on the left of PxC when the right has no room (F6 28.11.)
                win.update_idletasks()
                pos = (self._side_x(int(win.winfo_reqwidth())), pos[1])
            except (tk.TclError, AttributeError, TypeError, ValueError):
                pass
        self._pick_onscreen(pos)
        if pos is not None:
            try:
                win.deiconify()
            except tk.TclError:
                pass
            self._raise_small(win)
        self._pick_focus(self.cv_pick)       # Enter = Use; a click into Find to type a word

    # ---------- size: fits the work area, the grip scales it in proportion (user 25.11.) ----------

    def _pick_min_w(self) -> int:
        """The width the buttons need (the wider of the two rows), so the grip stops before they are squeezed."""
        try:
            self._pick_win.update_idletasks()
            need = max(r.winfo_reqwidth() for r in self._pk_rows)
            return max(need, self._px(200)) if need > 1 else self._px(PICK_MIN_W)
        except (tk.TclError, AttributeError, TypeError, ValueError):
            return self._px(PICK_MIN_W)

    def _pick_chrome(self) -> tuple[int, int]:
        """What the window needs around the picture (header, rows, margins), in px."""
        try:
            win = self._pick_win
            win.update_idletasks()
            cw, ch = int(self.cv_pick.cget("width")), int(self.cv_pick.cget("height"))
            ww, wh = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
            if ww > cw and wh > ch:
                return ww - cw, wh - ch
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass
        return self._px(40), self._px(170)

    def _pick_work(self) -> tuple[int, int, int, int]:
        """The work area (without the taskbar) of the monitor the window is on; a large screen when Tk cannot say."""
        win = self._pick_win
        try:
            box = tuple(int(v) for v in self._monitor_at(win.winfo_rootx() + self._px(40), win.winfo_rooty() + self._px(10),
                                                         work=True))
            if len(box) == 4 and box[2] > box[0] and box[3] > box[1]:
                return box
        except Exception:
            pass
        return 0, 0, 3840, 2160

    def _pk_room(self) -> tuple[int, int]:
        """The width and height the picture may take so that the whole window fits the work area."""
        x0, y0, x1, y1 = self._pick_work()
        gap = self._px(PICK_SCREEN_GAP)
        cw, ch = self._pick_chrome()
        return max(1, x1 - x0 - 2 * gap - cw), max(1, y1 - y0 - 2 * gap - ch)

    def _pick_fit(self, scale: float, fast: bool = False):
        """Shows the picture at `scale` (kept inside the limits); `fast` while the grip is dragged."""
        lo, hi = getattr(self, "_pk_limits", (scale, scale))
        scale = min(hi, max(lo, scale))
        im = self._pk_image
        w, h = max(1, round(im.width * scale)), max(1, round(im.height * scale))
        if getattr(self, "_pk_view", None) is not None and self._pk_view.size == (w, h) and not getattr(self, "_pk_rough", False):
            return
        self._pk_scale = scale
        self._pk_view = im.resize((w, h), Image.BILINEAR if fast else Image.LANCZOS)
        self._pk_rough = fast
        cw = max(w, getattr(self, "_pk_min_w", self._px(PICK_MIN_W)))
        try:
            self.cv_pick.configure(width=cw, height=h)
            self.lbl_pick.configure(wraplength=cw)
            self.lbl_cut_about.configure(wraplength=cw)
        except tk.TclError:
            pass
        self._pick_draw()

    def _pick_onscreen(self, pos: tuple[int, int] | None = None):
        """Moves the window up or left when its new size reaches past the work area (the taskbar). `pos`: where it was
        before it was hidden (a hidden window may not know its place)."""
        win = self._pick_win
        try:
            win.update_idletasks()
            x, y = pos if pos is not None else (int(win.winfo_rootx()), int(win.winfo_rooty()))
            w, h = int(win.winfo_reqwidth()), int(win.winfo_reqheight())
        except (tk.TclError, AttributeError, TypeError, ValueError):
            return
        x0, y0, x1, y1 = self._pick_work()
        gap = self._px(PICK_SCREEN_GAP)
        nx, ny = max(x0 + gap, min(x, x1 - gap - w)), max(y0 + gap, min(y, y1 - gap - h))
        if (nx, ny) != (x, y) or pos is not None:
            try:
                win.geometry(f"+{nx}+{ny}")
            except tk.TclError:
                pass

    def _pick_grip_start(self, e):
        if self._pk_image is None:
            return
        self._pk_drag = (e.x_root, e.y_root, self._pk_view.width, self._pk_view.height)
        room = self._pk_room_at_window()
        lo, _ = self._pk_limits
        self._pk_limits = (lo, max(lo, min(PICK_MAX_SCALE, room[0] / self._pk_image.width, room[1] / self._pk_image.height)))

    def _pk_room_at_window(self) -> tuple[int, int]:
        """Room for the picture from where the window's top left corner is now to the work area's right and bottom."""
        x0, y0, x1, y1 = self._pick_work()
        gap = self._px(PICK_SCREEN_GAP)
        cw, ch = self._pick_chrome()
        try:
            x, y = int(self._pick_win.winfo_rootx()), int(self._pick_win.winfo_rooty())
        except (tk.TclError, AttributeError, TypeError, ValueError):
            x, y = x0, y0
        return max(1, x1 - gap - x - cw), max(1, y1 - gap - y - ch)

    def _pick_grip_move(self, e):
        d = getattr(self, "_pk_drag", None)
        if d is None or self._pk_image is None:
            return
        x, y, vw, vh = d
        im = self._pk_image
        scale = max((vw + e.x_root - x) / im.width, (vh + e.y_root - y) / im.height)   # the axis dragged further leads
        self._pick_fit(scale, fast=True)

    def _pick_grip_end(self, e):
        if getattr(self, "_pk_drag", None) is None or self._pk_image is None:
            return
        self._pk_drag = None
        self._pick_fit(self._pk_scale)          # sharp again

    def _pick_press(self, e):
        """A click anywhere in the window: the keys go to the clicked text field, else to the picture."""
        self._pick_focus(e.widget if e.widget in (self.e_pick_find, self.e_rmbg3_note) else self.cv_pick)

    def _pick_focus(self, widget):
        """The window takes the keyboard focus (it has no title bar), then `widget` gets it."""
        try:
            self._pick_win.focus_force()
            widget.focus_set()
        except (tk.TclError, AttributeError):
            pass

    def _pick_enter(self):
        """Enter in Find: a new word is looked for; the same word again (or none) uses the blue area as the selection."""
        st = self._pk_state
        word = " ".join(self.v_pick_find.get().split())
        if st is not None and word and word != st.text:
            self._pick_find()
        else:
            self._pick_use()

    def _pick_offset(self) -> tuple[int, int]:
        """Where the picture starts on the canvas (centred when the window is wider than the picture)."""
        try:
            cw = int(self.cv_pick.cget("width"))
        except (tk.TclError, ValueError):
            cw = self._pk_view.width
        return max(0, (cw - self._pk_view.width) // 2), 0

    def _pick_use_style(self):
        """Use as selection is blue once there is a result to use (Compute done, G40, user 7.12.), else dark."""
        try:
            sam = self._pk_tab == "sam3"
            mask = self._pk_state.combined() if sam else self._pk_soft.get(self._pk_tab)
            ready = mask is not None and mask.getbbox() is not None
            self.b_pick_use.configure(style="SetAccent.TButton" if ready else "SetSmall.TButton")
        except (tk.TclError, AttributeError):
            pass

    def _entry_placeholder(self, entry, var, text: str):
        """A grey hint inside an empty entry field (G40, user 7.12.: the text as a placeholder, no label left of the field);
        it shows while the field is empty, also with the focus in it (user 8.12.: "platzhaltertext muss sofort angezeigt
        werden"), and goes with the first letter typed."""
        lbl = tk.Label(entry, text=text, fg=DISABLED, bg=FIELD_BG, bd=0, padx=0, pady=0, font=font(9), cursor="xterm")
        lbl.bind("<Button-1>", lambda e: entry.focus_set())

        def show(*_a):
            try:
                on = not var.get()
                if on:
                    lbl.place(x=self._px(6), rely=0.5, anchor="w")     # 2 px right of the text start: the caret stays visible
                else:
                    lbl.place_forget()
            except (tk.TclError, KeyError):
                pass
        var.trace_add("write", show)
        idle(entry, show)
        entry._pk_placeholder = lbl         # for the tests

    def _pick_draw(self):
        """The picture, the picked area tinted blue, and the click marks (green adds, red takes away)."""
        if self._pk_image is None:
            return
        self._pick_use_style()
        view = self._pk_view
        sam = self._pk_tab == "sam3"
        mask = self._pk_state.combined() if sam else self._pk_soft_view.get(self._pk_tab)
        if mask is not None and mask.getbbox() is not None:
            m = mask.resize(view.size, Image.NEAREST if sam else Image.BILINEAR)
            tint = Image.blend(view, Image.new("RGB", view.size, ACCENT), PICK_OVERLAY)
            view = Image.composite(tint, view, m)
        self._pk_shown = view           # what the canvas shows (tests read it)
        try:
            from PIL import ImageTk     # here, not at the top: the stubbed Tk of the tests has no real PhotoImage
            self._pk_photo = ImageTk.PhotoImage(view, master=self.cv_pick)
        except Exception:
            self._pk_photo = None
        cv = self.cv_pick
        cv.delete("all")
        ox, oy = self._pick_offset()
        cv.create_image(ox, oy, image=self._pk_photo, anchor="nw")
        r = self._px(PICK_DOT)
        for x, y, add in (self._pk_state.points if sam else ()):
            cx, cy = ox + x * self._pk_scale, oy + y * self._pk_scale
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=PICK_ADD_COLOR if add else PICK_SUB_COLOR,
                           outline="#ffffff", width=2)

    def _pick_click(self, e, add: bool):
        if self._pk_state is None or self._pk_using or self._pk_tab != "sam3":
            return
        ox, oy = self._pick_offset()
        x, y = (e.x - ox) / self._pk_scale, (e.y - oy) / self._pk_scale
        if not (0 <= x < self._pk_image.width and 0 <= y < self._pk_image.height):
            return
        if not add and self._pk_state.remove_near(x, y, (self._px(PICK_DOT) + 3) / self._pk_scale):     # right-click on a mark: away
            self._pick_draw()
            if not self._pk_busy:
                self._pick_result_text()
            return
        self._pk_state.add(int(x), int(y), add)
        self._pick_draw()
        self._pick_compute()

    def _pick_find(self):
        if self._pk_state is None or self._pk_using:
            return
        self._pk_state.set_text(self.v_pick_find.get())
        self._pick_compute()

    def _pick_undo(self):
        if self._pk_state is None or self._pk_using:
            return
        if self._pk_state.undo():
            self._pick_draw()
            if not self._pk_busy:
                self._pick_result_text()

    def _pick_clear(self):
        if self._pk_state is None or self._pk_using:
            return
        self._pk_state.clear()
        self.v_pick_find.set("")
        self._pick_draw()
        self._pick_say(PICK_HINT)

    def _pick_result_text(self):
        st = self._pk_state
        if st.last_click_empty():
            self._pick_say(PICK_EMPTY_CLICK, error=True)
        elif st.text and st.text_empty():
            self._pick_say(f"Nothing found for \"{st.text}\".", error=True)
        else:
            self._pick_say(PICK_HINT)

    def _pick_compute(self):
        """What is not computed yet goes to SAM 3 in one job; clicks that come meanwhile follow in the next (choice 3A)."""
        if self._pk_busy:
            self._pk_dirty = True
            return
        needed = self._pk_state.needed()
        if not needed:
            self._pick_draw()
            self._pick_result_text()
            return
        self._pk_busy = True
        self._pick_say(PICK_BUSY)
        q, bridge = self._pk_q, self.bridge

        def work():
            try:
                q.put(("masks", bridge.pick_masks(needed)))
            except Cancelled:
                q.put(("error", "Stopped."))
            except (BridgeError, ComfyError, ValueError, OSError) as e:
                q.put(("error", f"Error: {e}"))
            except Exception as e:
                q.put(("error", f"Unexpected error: {type(e).__name__}: {e}"))
        threading.Thread(target=work, daemon=True).start()

    # ---------- the tabs (user 30.11.) ----------

    def _pick_tab(self, key: str, draw: bool = True):
        """Shows a tab: its tool row (SAM 3: Find and the points, RMBG-3.0: the note, the others Compute) and its mask.
        Nothing computes by itself (user 30.11.): Compute or Enter."""
        if self._cut_tab_reason(key) or self._pk_busy or self._pk_using:
            return
        self._pk_tab = key
        for k, b in self.b_cut_tabs.items():
            try:
                b.configure(style="SetAccent.TButton" if k == key else "SetSmall.TButton")
            except tk.TclError:
                pass
        shown = self._pk_tool_frames.get(key)
        for f in set(self._pk_tool_frames.values()):
            try:
                if f is shown:
                    f.pack(fill="x", pady=(8, 0), before=self._pk_btn_row)     # under the picture, over the buttons (G40, 8.12.)
                else:
                    f.pack_forget()
            except tk.TclError:
                pass
        shown_b = self._pk_bottom.get(key)
        for f in set(self._pk_bottom.values()):
            try:
                if f is shown_b:
                    f.pack(side="left")
                else:
                    f.pack_forget()
            except tk.TclError:
                pass
        try:        # the crosshair only where a click picks (SAM 3), else the normal pointer (window test 30.11.)
            self.cv_pick.configure(cursor="crosshair" if key == "sam3" else "")
            self.lbl_cut_about.configure(text=CUT_ABOUT.get(key, ""))
        except tk.TclError:
            pass
        if draw:
            self._pick_draw()
        self._pick_tab_text()
        target = self.e_rmbg3_note if key == "rmbg3" else self.cv_pick
        self._pick_focus(target)
        # once more after the click is over: Enter did nothing after a change of tab (window test 30.11. evening), the
        # click's own end (the tab button, its tooltip) took the keys away again
        win = getattr(self, "_pick_win", None)
        if self._alive(win):
            later(win, PICK_REFOCUS_MS, lambda: self._pick_tab_refocus(key, target))

    def _pick_tab_refocus(self, key: str, target):
        if self._pk_tab == key and self._alive(getattr(self, "_pick_win", None)):
            self._pick_focus(target)

    def _pick_tab_text(self):
        key = self._pk_tab
        sel = bool(self._pk_selection)       # a PhotoCraft selection: the texts name it (G28, user 4.12.)
        shown = SEL_SHOWN if sel else ""
        if key == "sam3":
            if self._pk_state.points or self._pk_state.text:
                self._pick_result_text()
            else:
                self._pick_say(shown + PICK_HINT)
        elif key not in self._pk_soft:
            self._pick_say(shown + RMBG3_HINT if key == "rmbg3" else (CUT_READY_SEL if sel else CUT_READY))
        elif self._pk_soft[key].getbbox() is None:
            self._pick_say(CUT_NOTHING, error=True)
        else:
            self._pick_say(CUT_HINT_SEL if sel else CUT_HINT)

    def _pick_cut_compute(self):
        """The tab's background remover on the area (RMBG-3.0 with the note and Hard edge as they are now)."""
        key = self._pk_tab
        if self._pk_state is None or self._pk_busy or self._pk_using or key in (None, "sam3"):
            return
        if self._something_runs():
            self._pick_say(CUT_NOT_IN_RUN, error=True)
            return
        note = " ".join(self.v_rmbg3_note.get().split()) if key == "rmbg3" else ""
        hard = bool(self.v_rmbg3_hard.get()) if key == "rmbg3" else False
        self._pk_busy = True
        self._pick_buttons(False)
        self._pick_say(CUT_BUSY + (" The text model reads the picture and your note first." if note else ""))
        q, bridge = self._pk_q, self.bridge

        def work():
            try:
                q.put(("cut", (key, bridge.pick_cutout(key, note, hard))))
            except Cancelled:
                q.put(("error", "Stopped."))
            except (BridgeError, ComfyError, ValueError, OSError) as e:
                q.put(("error", f"Error: {e}"))
            except Exception as e:
                q.put(("error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _pick_use(self, layer: bool = False):
        """Use as selection, or with `layer` "Create layer with mask" (user 30.11.); both close the window. The mask is
        the tab's: SAM 3's clicks (hard), or the background remover's (soft; not computed yet: Enter computes it)."""
        if self._pk_state is None or self._pk_using:
            return
        if self._pk_busy:
            self._pick_say(PICK_WAIT)
            return
        soft = self._pk_tab != "sam3"
        mask = self._pk_soft.get(self._pk_tab) if soft else self._pk_state.combined()
        if mask is None:
            if soft:
                self._pick_cut_compute()
            else:
                self._pick_compute()
            return
        if mask.getbbox() is None:
            self._pick_say(PICK_NOTHING, error=True)
            return
        if self._something_runs() or (self.worker and self.worker.is_alive()):
            self._pick_say(CUT_NOT_IN_RUN, error=True)
            return
        self._pk_using = True
        self._pick_buttons(False)
        self._pick_say("Creating the layer in PhotoCraft…" if layer else "Selecting in PhotoCraft…")
        q, bridge = self._pk_q, self.bridge
        use = bridge.pick_layer if layer else bridge.pick_use
        kw = {"soft": True} if soft else {}

        def work():
            try:
                q.put(("used", use(mask, **kw)))
            except (BridgeError, PhotoCraftError, ValueError, OSError) as e:
                q.put(("error", f"Error: {e}"))
            except Exception as e:
                q.put(("error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _pick_toggle_min(self):
        """Minimised, only the header of the Cut out window stays (its width too); again, everything comes back."""
        win = getattr(self, "_pick_win", None)
        if not self._alive(win) or getattr(win, "_pcc_body", None) is None:
            return
        self._pk_min = not getattr(self, "_pk_min", False)
        self._small_set_min(win, self._pk_min, getattr(self, "b_pick_min", None), getattr(self, "tt_pick_min", None),
                            (CUT_MIN_TIP, CUT_UNMIN_TIP), getattr(self, "pick_grip", None))

    def _pick_reread(self):
        """The round arrow beside the title (G50): reads the picture, or the selection when there is one, from PhotoCraft
        again, as closing and opening the window would; the tab stays."""
        if getattr(self, "_pk_busy", False) or getattr(self, "_pk_using", False) or (self.worker and self.worker.is_alive()):
            self._pick_say(CUT_REREAD_BUSY)
            return
        self._pk_reread_tab = getattr(self, "_pk_tab", None)
        self._pick_close()
        self.open_pick()

    def _pick_close(self, keep: bool = False):
        """Cancel or ✕ (Escape): the window goes, the picture of the pick is forgotten. `keep`: closed after Use."""
        win, self._pick_win = getattr(self, "_pick_win", None), None
        job = getattr(self, "_pk_poll_job", None)
        if job:
            cancel_later(self.root, job)
            self._pk_poll_job = None
        try:
            self.bridge.pick_close()
        except Exception:
            pass
        self._pk_state = self._pk_image = self._pk_photo = None
        self._pk_soft, self._pk_soft_view = {}, {}
        if self._alive(win):
            win.destroy()
        self._focus_plugin()
