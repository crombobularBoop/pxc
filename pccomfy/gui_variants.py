"""The window to choose one variant of a Fill or Remove run (user 5.12., docs/plan/ergebnis-vorschau.md WF3).

A Fill or Remove run with ×2 or more hands its variants to this window (Request.choose, Bridge.variant_*). When all are done
they go into PhotoCraft as layers at once, #1 visible (user 7.12., in place of "davor keine ebenen einfügen": placing one at
a click made PhotoCraft flash), and this small window opens beside PxC, its top edge level with PxC's like the settings window, the pictures one below
the other (user 7.12.: "länglich von oben nach unten"). It stays open until a variant is kept. A click on a picture shows that variant and hides the others, "Apply" keeps it and
deletes the others, "Keep all" keeps every layer in a group (user 7.12.), ✕ / Escape deletes them all. Keys 1 to 9 show a
variant, Enter applies.
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from PIL import ImageTk

from .gui_theme import SMALL_ICON_PX

CHOICE_MODES = ("inpaint", "remove")      # the functions whose variants wait for this window
CHOICE_TITLE = "Choose a variant"
CHOICE_HINT = "Click a picture to see it in PhotoCraft. Apply keeps only that one; Discard all keeps none."
CHOICE_APPLY_TIP = "Keeps the variant you see in PhotoCraft as a layer (Enter); the others are deleted."
CHOICE_ALL = "Keep all"
CHOICE_ALL_TIP = "Keeps every variant as a layer, in one group; the one you see stays visible."
CHOICE_DISCARD = "Discard all"           # under Keep all, does what ✕ / Escape does (user 8.12.)
CHOICE_DISCARD_TIP = "Deletes every variant; your picture stays as it was before the run (Escape, ✕)."
CHOICE_WAITING = "Waiting for results…"   # over PxC while the variants go into PhotoCraft; then the window shows (user 8.12.)
CHOICE_BUSY = "Showing variant {k}…"
# G46 (user 8.12.: "erst muss eine wahl getroffen werden, kein queuen oder sonstiges in pxc erlauben wenn das wahlfenster
# offen ist"): while the window is open, Generate, the queue and the other actions wait for a choice
CHOICE_FIRST = "Choose a variant first: Apply, Keep all or Discard all."
CHOICE_PLACING = "Adding the variants to PhotoCraft…"
CHOICE_KEEPING = "Keeping all…"
CHOICE_SHOWN = "Variant {k} is in PhotoCraft."
CHOICE_KEY = "fill_variants"              # setting: "layers" = all variants at once as layers; not set = this window (user 7.12.)
CHOICE_LABELS = {"window": "Choose in a window", "layers": "Add all as layers"}
CHOICE_HEAD = "Fill & Remove"
CHOICE_ROW = "Several variants"
CHOICE_TIP = ("Choose in a window: you see the variants beside PxC and keep one. "
              "Add all as layers: every variant arrives as a layer in PhotoCraft.")
CHOICE_START = 3                          # ×n of Fill and Remove when the user switches to them (user 5.12.)
CHOICE_START_KEY = "fill_variants_start"  # setting: your own number instead of CHOICE_START (user 7.12., choice A)
CHOICE_START_MAX = 3                      # Fill and Remove make at most this many: more get too small in the window (user 7.12.)
CHOICE_START_ROW = "Variants at start"
CHOICE_START_TIP = "How many variants Fill and Remove start with when you switch to them. The other functions go back to ×1."
CHOICE_THUMB = 140                        # the longer side of a picture at the start, at 100 % (user 10.12.: was 200)
CHOICE_THUMB_MIN = 60                     # ... at least, when many variants must fit the screen's height
CHOICE_THUMB_MAX = 800                    # ... at most, dragged larger with the grip
CHOICE_CHROME = 190                       # header, hint, note and Apply: the height beside the pictures, at 100 %
CHOICE_CHROME_W = 60                      # the number column and the margins: the width beside the pictures, at 100 %
# user 10.12.: "proportional skalierbar", "im kopf soll ein schalter sein der ihn auf horizontale ansicht umschaltet";
# the view and the dragged size (per view) are kept (choice "Merken")
CHOICE_VIEW_KEY = "choice_view"           # setting: "h" = side by side; anything else one below the other
CHOICE_SIZE_KEY = "choice_thumb"          # setting: {"v": px, "h": px}, the picture size at 100 %
CHOICE_TO_H_TIP = "Show the variants side by side."
CHOICE_TO_V_TIP = "Show the variants one below the other."
CHOICE_GRIP_TIP = "Drag to make the pictures larger or smaller."


def choice_view() -> str:
    """The saved view of the variant window: "h" side by side, else "v" one below the other."""
    return "h" if cfgmod.get_setting(CHOICE_VIEW_KEY) == "h" else "v"


def choice_size(view: str) -> int:
    """The saved picture size of this view at 100 %, else CHOICE_THUMB."""
    d = cfgmod.get_setting(CHOICE_SIZE_KEY)
    n = d.get(view) if isinstance(d, dict) else None
    ok = isinstance(n, int) and not isinstance(n, bool) and CHOICE_THUMB_MIN <= n <= CHOICE_THUMB_MAX
    return n if ok else CHOICE_THUMB


def choice_start() -> int:
    """The ×n Fill and Remove start with: the setting, else CHOICE_START."""
    n = cfgmod.get_setting(CHOICE_START_KEY)
    return n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= CHOICE_START_MAX else CHOICE_START


class VariantChoiceMixin:
    def _choice_wanted(self, mode: str, variants: int) -> bool:
        """A run of this function with this ×n hands its variants to the window instead of placing them all."""
        return mode in CHOICE_MODES and int(variants or 1) > 1 and cfgmod.get_setting(CHOICE_KEY) != "layers"

    def _choice_follow_mode(self, before: str):
        """The user switched the function (user 5.12., 7.12. choice A): into Fill or Remove, ×n becomes the number of Other
        settings (3 at first), also from one of the two to the other (7.12. afternoon: Remove stayed at the ×1 of Fill); out of them,
        1 again, also a ×n set by hand. Between two other functions it stays."""
        now = self.v_mode.get()
        if now in CHOICE_MODES and now != before:
            self.v_variants.set(choice_start())
        elif before in CHOICE_MODES and now not in CHOICE_MODES:
            self.v_variants.set(1)
        self._choice_limit()
        if hasattr(self, "_show_variants"):
            self._show_variants()

    def _choice_limit(self) -> int:
        """The most ×n the function can have now (Fill and Remove 3, the others 8); a larger one (an old saved state, a run
        loaded from the history) comes down to it."""
        top = CHOICE_START_MAX if self.v_mode.get() in CHOICE_MODES else 8
        try:
            if int(self.v_variants.get()) > top:
                self.v_variants.set(top)
        except (tk.TclError, ValueError):
            pass
        return top

    def _choice_open(self, n: int):
        """All variants of the run are done: the window with one picture each (no layer placed yet)."""
        self._choice_settle()
        items = self.bridge.variant_items()
        if len(items) < 2:
            return
        win, body = self._small_window(CHOICE_TITLE, self._choice_close, at="settings")
        win.withdraw()            # shown once the variants are in PhotoCraft; until then the overlay over PxC (user 8.12.)
        self._choice_win = win
        self._choice_wait_show()
        self._choice_busy = False
        self._choice_photos, self._choice_cells, self._choice_nums = [], [], []
        self._choice_view = choice_view()
        # the pictures kept at a working size: the grip and the view switch make them again at another size
        self._choice_src = []
        for it in items:
            im = it["im"].convert("RGB").copy()
            im.thumbnail((self._px(CHOICE_THUMB_MAX), self._px(CHOICE_THUMB_MAX)))
            self._choice_src.append(im)
        bar = getattr(win, "_pcc_bar", None)
        if bar is not None:       # the view switch left of ✕ (user 10.12.)
            self.b_choice_view = ttk.Button(bar, style="Link.TButton", command=self._choice_flip)
            self.b_choice_view.pack(side="right", padx=(self._px(8), 0))
            self._choice_view_tip = Tooltip(self.b_choice_view, "")
        self.l_choice_hint = ttk.Label(body, text=CHOICE_HINT, justify="left")
        self.l_choice_hint.pack(anchor="w", pady=(0, 6))
        col = self._choice_col = ttk.Frame(body)
        col.pack(anchor="w")
        for k in range(len(items)):
            self._choice_nums.append(ttk.Label(col, text=str(k + 1)))
            cell = tk.Label(col, bg=BG, highlightthickness=3, highlightbackground=BG, cursor="hand2")
            cell.bind("<Button-1>", lambda e, k=k: self._choice_show(k))
            self._choice_cells.append(cell)
        # the grip in the lower right corner: the pictures larger or smaller, in proportion (user 10.12.)
        grip = self.l_choice_grip = corner_grip(win, MUTED, 10, self._px(9))
        foot = self._choice_foot = ttk.Frame(body)
        # room below the buttons as high as the grip: with less it stood on Discard all (user 10.12.)
        grip.update_idletasks()         # Tk works the grip's size out only when idle: before that it reads 1
        self._choice_foot_room = grip.winfo_reqheight()
        foot.pack(fill="x", pady=(8, self._choice_foot_room))
        self.v_choice_note = tk.StringVar(value="")
        self.l_choice_note = ttk.Label(foot, textvariable=self.v_choice_note, justify="left")
        self.l_choice_note.pack(anchor="w", pady=(0, 6))
        self.b_choice_apply = ttk.Button(foot, text="Apply", style="SetAccent.TButton", command=self._choice_apply,
                                         state="disabled")
        Tooltip(self.b_choice_apply, CHOICE_APPLY_TIP)
        self.b_choice_all = ttk.Button(foot, text=CHOICE_ALL, command=self._choice_keep_all, state="disabled")
        Tooltip(self.b_choice_all, CHOICE_ALL_TIP)
        self.b_choice_none = ttk.Button(foot, text=CHOICE_DISCARD, command=self._choice_close, state="disabled")
        Tooltip(self.b_choice_none, CHOICE_DISCARD_TIP)
        grip.lift()
        grip.place(relx=1.0, rely=1.0, x=-2, y=-1, anchor="se")
        grip.bind("<ButtonPress-1>", self._choice_grip_start)
        grip.bind("<B1-Motion>", self._choice_grip_move)
        grip.bind("<ButtonRelease-1>", self._choice_grip_end)
        Tooltip(grip, CHOICE_GRIP_TIP)
        self._choice_px = self._choice_thumb(len(items))
        self._choice_layout()
        for k in range(min(len(items), 9)):
            win.bind(str(k + 1), lambda e, k=k: self._choice_show(k))
        win.bind("<Return>", lambda e: self._choice_apply())
        win.bind("<KP_Enter>", lambda e: self._choice_apply())
        win.bind("<Escape>", lambda e: self._choice_close())
        self._choice_work(0, CHOICE_PLACING, self.bridge.variant_place_all)

    def _choice_thumb(self, n: int, view: str | None = None) -> int:
        """The longer side of each picture: the saved size of the view (CHOICE_THUMB at first), smaller when n of them
        would leave the screen (below PxC's top edge one below the other, its width side by side)."""
        view = view or getattr(self, "_choice_view", None) or choice_view()
        return self._choice_fit(n, view, self._px(choice_size(view)))

    def _choice_fit(self, n: int, view: str, px: int) -> int:
        """px within CHOICE_THUMB_MIN, CHOICE_THUMB_MAX and the room the screen has for n pictures in this view."""
        px = min(int(px), self._px(CHOICE_THUMB_MAX))
        try:
            if view == "h":
                room = int(self.root.winfo_screenwidth()) - self._px(CHOICE_CHROME_W)
                px = min(px, room // max(1, n) - self._px(12),
                         int(self.root.winfo_screenheight()) - max(0, int(self.root.winfo_rooty())) - self._px(CHOICE_CHROME))
            else:
                room = int(self.root.winfo_screenheight()) - max(0, int(self.root.winfo_rooty())) - self._px(CHOICE_CHROME)
                px = min(px, room // max(1, n) - self._px(12),
                         int(self.root.winfo_screenwidth()) - self._px(CHOICE_CHROME_W))
        except (tk.TclError, TypeError, ValueError):
            pass
        return max(self._px(CHOICE_THUMB_MIN), px)

    def _choice_layout(self):
        """Puts the pictures (at self._choice_px), their numbers, the texts and the buttons in the order of the view:
        one below the other (the number left of each picture, the buttons stacked) or side by side (the number above,
        the buttons in a row)."""
        if not self._alive(getattr(self, "_choice_win", None)):
            return
        h = self._choice_view == "h"
        self._choice_render()
        gap = self._px(4)
        for k, (num, cell) in enumerate(zip(self._choice_nums, self._choice_cells)):
            num.grid_forget()
            cell.grid_forget()
            if h:
                num.grid(row=0, column=k, sticky="w", padx=(0 if k == 0 else gap, 0))
                cell.grid(row=1, column=k, sticky="n", padx=(0 if k == 0 else gap, 0))
            else:
                num.grid(row=k, column=0, sticky="n", padx=(0, 6), pady=(6, 0))
                cell.grid(row=k, column=1, sticky="w", pady=2)
        n = max(1, len(self._choice_cells))
        wide = self._choice_px * n + gap * (n - 1) if h else self._choice_px
        for lbl in (self.l_choice_hint, self.l_choice_note):
            lbl.configure(wraplength=max(wide, self._px(CHOICE_THUMB_MIN * 2)))
        buttons = (self.b_choice_apply, self.b_choice_all, self.b_choice_none)
        for b in buttons:
            b.pack_forget()
        for i, b in enumerate(buttons):
            if h:
                b.pack(side="left", padx=(0 if i == 0 else 6, 0))
            else:
                b.pack(fill="x", pady=(0 if i == 0 else 6, 0))
        btn = getattr(self, "b_choice_view", None)
        if btn is not None:        # the switch shows the view a click brings
            btn.configure(image=self._icon("view-rows" if h else "view-columns", px=round(SMALL_ICON_PX * 0.9)))
            self._choice_view_tip.text = CHOICE_TO_V_TIP if h else CHOICE_TO_H_TIP

    def _choice_render(self):
        """The pictures again at self._choice_px (the grip, the view switch)."""
        px = self._choice_px
        self._choice_photos = []
        for im, cell in zip(getattr(self, "_choice_src", []), self._choice_cells):
            t = im.copy()
            t.thumbnail((px, px))
            photo = ImageTk.PhotoImage(t)
            self._choice_photos.append(photo)
            try:
                cell.configure(image=photo)
            except tk.TclError:
                pass

    def _choice_flip(self):
        """The view switch in the header: one below the other ↔ side by side; kept for the next window (user 10.12.)."""
        if not self._alive(getattr(self, "_choice_win", None)):
            return
        self._choice_view = "v" if self._choice_view == "h" else "h"
        cfgmod.set_setting(CHOICE_VIEW_KEY, self._choice_view)
        self._choice_px = self._choice_thumb(len(self._choice_cells))
        self._choice_layout()
        win = self._choice_win
        try:
            win.update_idletasks()
            if win.winfo_viewable():
                self._place_side(win)       # wider or narrower now: left or right of PxC again (not when moved by hand)
        except (tk.TclError, AttributeError):
            pass

    def _choice_grip_start(self, e):
        self._choice_drag = (e.x_root, e.y_root, self._choice_px)

    def _choice_grip_move(self, e):
        """Dragging the grip: the pictures grow or shrink in proportion; the corner follows the mouse along the strip's
        long side (each picture takes 1/n of it) or across it, whichever moves further."""
        d = getattr(self, "_choice_drag", None)
        if d is None or not self._choice_cells:
            return
        x0, y0, px0 = d
        n = len(self._choice_cells)
        dx, dy = e.x_root - x0, e.y_root - y0
        a, b = (dx / n, dy) if self._choice_view == "h" else (dx, dy / n)
        step = a if abs(a) >= abs(b) else b
        px = self._choice_fit(n, self._choice_view, round(px0 + step))
        if px != self._choice_px:
            self._choice_px = px
            self._choice_layout()

    def _choice_grip_end(self, e=None):
        """The size is kept for this view (user 10.12., choice "Merken"), at 100 %."""
        if getattr(self, "_choice_drag", None) is None:
            return
        self._choice_drag = None
        sizes = cfgmod.get_setting(CHOICE_SIZE_KEY)
        sizes = dict(sizes) if isinstance(sizes, dict) else {}
        ui = float(getattr(self, "ui", 1.0) or 1.0)
        sizes[self._choice_view] = max(CHOICE_THUMB_MIN, min(CHOICE_THUMB_MAX, round(self._choice_px / ui)))
        cfgmod.set_setting(CHOICE_SIZE_KEY, sizes)

    def _choice_show(self, k: int):
        """Variant k into PhotoCraft (in a thread: PhotoCraft answers slowly); the one shown before is hidden."""
        if not self._alive(getattr(self, "_choice_win", None)) or getattr(self, "_choice_busy", False):
            return
        if k >= len(getattr(self, "_choice_cells", [])):
            return
        self._choice_work(k, CHOICE_BUSY.format(k=k + 1), lambda: self.bridge.variant_show(k))

    def _choice_work(self, k: int, note: str, job):
        """One job in PhotoCraft (it answers slowly) in a thread, after which variant k is the visible one."""
        self._choice_busy = True
        self._choice_mark(k)
        self._choice_buttons("disabled")
        self.v_choice_note.set(note)

        def work():
            try:
                job()
                self.events.put(("choice-shown", (k, "")))
            except Exception as e:        # PhotoCraft gone, document closed …: said in the window, the window stays
                self.events.put(("choice-shown", (k, str(e) or type(e).__name__)))
        threading.Thread(target=work, daemon=True).start()

    def _choice_wait_show(self):
        """The overlay over the PxC window: "Waiting for results…" while the variants are placed in PhotoCraft."""
        self._choice_wait_hide()
        ov = self._choice_overlay = tk.Frame(self.root, bg=BG)
        ov.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Label(ov, text=CHOICE_WAITING, bg=BG, fg=FG, font=font(12)).place(relx=0.5, rely=0.5, anchor="center")
        ov.lift()

    def _choice_wait_hide(self):
        ov, self._choice_overlay = getattr(self, "_choice_overlay", None), None
        if ov is not None:
            try:
                ov.destroy()
            except tk.TclError:
                pass

    def _choice_reveal(self):
        """The variants are placed (or it failed): overlay off, the window on."""
        if getattr(self, "_choice_overlay", None) is None:
            return
        self._choice_wait_hide()
        win = getattr(self, "_choice_win", None)
        if self._alive(win):
            win.deiconify()
            win.lift()

    def _choice_shown(self, data):
        k, err = data
        self._choice_busy = False
        if not self._alive(getattr(self, "_choice_win", None)):
            self._choice_wait_hide()
            return
        self._choice_reveal()
        if err:
            self.v_choice_note.set(err)
            self._choice_mark(self.bridge.variant_shown())
        else:
            self.v_choice_note.set(CHOICE_SHOWN.format(k=k + 1))
        if self.bridge.variant_shown() is not None:
            self._choice_buttons("normal")

    def _choice_buttons(self, state: str):
        for b in (self.b_choice_apply, self.b_choice_all, self.b_choice_none):
            b.configure(state=state)

    def _choice_mark(self, k):
        for i, cell in enumerate(getattr(self, "_choice_cells", [])):
            try:
                cell.configure(highlightbackground=ACCENT if i == k else BG)
            except tk.TclError:
                pass

    def _choice_apply(self):
        """Apply: the shown variant stays as a normal layer; Undo hides it like any Fill or Remove result."""
        if getattr(self, "_choice_busy", False) or self.bridge.variant_shown() is None:
            return
        k = self.bridge.variant_shown()
        name = self.bridge.variant_items()[k]["name"]
        layer = self.bridge.variant_apply()
        threading.Thread(target=self._choice_tidy_quiet, daemon=True).start()       # the other variants' hidden layers
        mode = getattr(self, "_choice_mode", "inpaint")
        if layer is not None:
            self._undo_new_run(mode, {"doc": getattr(self, "_choice_doc", ""), "layer": layer, "name": name})
            self._sync_history_buttons()
            self._status(f"Kept variant {k + 1}.")
        self._choice_end()

    def _choice_keep_all(self):
        """Keep all: every variant stays as a layer, in a group; Undo hides the group."""
        if getattr(self, "_choice_busy", False) or self.bridge.variant_shown() is None:
            return
        self._choice_busy = True
        self._choice_buttons("disabled")
        self.v_choice_note.set(CHOICE_KEEPING)
        n = len(self.bridge.variant_items())

        def work():
            try:
                self.events.put(("choice-kept", (n, self.bridge.variant_keep_all(), "")))
            except Exception as e:
                self.events.put(("choice-kept", (n, None, str(e) or type(e).__name__)))
        threading.Thread(target=work, daemon=True).start()

    def _choice_kept(self, data):
        n, layer, err = data
        self._choice_busy = False
        if err:
            if self._alive(getattr(self, "_choice_win", None)):
                self.v_choice_note.set(err)
                self._choice_buttons("normal")
            return
        if layer is not None:
            self._undo_new_run(getattr(self, "_choice_mode", "inpaint"), {"doc": getattr(self, "_choice_doc", ""), "layer": layer, "name": ""})
            self._sync_history_buttons()
            self._status(f"Kept all {n} variants.")
        self._choice_end()

    def _choice_close(self):
        """✕ / Escape / Discard all: no variant wanted; the shown one is taken away again (in a thread, PhotoCraft)."""
        if getattr(self, "_choice_busy", False):
            return
        threading.Thread(target=self._choice_discard_quiet, daemon=True).start()
        self._choice_end()

    def _choice_discard_quiet(self):
        try:
            self.bridge.variant_discard()
        except Exception:
            pass

    def _choice_tidy_quiet(self):
        try:
            self.bridge.variant_tidy()
        except Exception:
            pass

    def _choice_end(self):
        self._choice_wait_hide()
        win, self._choice_win = getattr(self, "_choice_win", None), None
        self.b_choice_view, self._choice_drag, self._choice_src = None, None, []
        self._choice_photos, self._choice_cells = [], []
        if self._alive(win):
            win.destroy()
        self._focus_plugin()

    def _choice_blocks(self, show: bool = False) -> bool:
        """True (and says so in the status line) while the variant window is open: no new run, no queueing (G46).
        `show`: the window comes to the front too (a click on Generate)."""
        if not self._alive(getattr(self, "_choice_win", None)):
            return False
        self._status(CHOICE_FIRST, error=True)
        if not show:
            return True
        try:
            self._raise_small(self._choice_win)
        except (tk.TclError, AttributeError):
            pass
        return True

    def _choice_settle(self):
        """A new run starts (or a new window opens) while the window is still open: a shown variant stays as if applied,
        with nothing shown the variants are dropped; the window goes."""
        if not self._alive(getattr(self, "_choice_win", None)):
            return
        if self.bridge.variant_shown() is not None and not getattr(self, "_choice_busy", False):
            self._choice_apply()
            self._choice_tidy_quiet()        # at once: the new run must not find the hidden layers (its Undo snapshot)
        else:
            self._choice_discard_quiet()
            self._choice_end()
