"""Pick object (SAM 3 click window, user 25.11.; docs/plan/sam3-klick.md): the button in the footer and the small window in
which a click on a thing selects it. Left click adds what is under it, right click takes it away (choice 1A), a word in
Find finds what it names; the blue overlay is SAM 3's mask after each click, "Use as selection" makes it the selection in
PhotoCraft (it replaces the one there, choice 4A; PxC's Undo brings that back). The click logic is pccomfy/sampick.py, the
jobs Bridge.pick_open / pick_masks / pick_use (bridge_tools.py). Locked while a run is on (choice 2A); clicks that come
while SAM 3 works are computed together afterwards (choice 3A)."""
from __future__ import annotations

import queue

from PIL import Image

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from . import hostos, sampick

PICK_VIEW_W, PICK_VIEW_H = 600, 440      # the largest the picture opens at (px before scaling; user 25.11.: smaller than 760 × 560)
PICK_MIN_W = 360                         # the window is never narrower (its buttons), a fallback before Tk knows their width
PICK_MIN_H = 160                         # a tall picture shrinks to this height at most (px before scaling)
PICK_MAX_SCALE = 2.0                     # the grip enlarges the picture at most this much
PICK_SCREEN_GAP = 12                     # room kept to the edges of the work area (px before scaling)
PICK_OVERLAY = 0.5                       # how strongly the picked area is tinted blue
PICK_POLL_MS = 40
PICK_DOT = 5                             # radius of a click mark (px before scaling)
PICK_ADD_COLOR, PICK_SUB_COLOR = "#39A95D", "#e5484d"
PICK_HINT = ("Click an object to select it (it turns blue). Right-click an object to deselect it, or a point to remove it. "
             "Enter: use the blue area as the selection.")
PICK_BUSY = "Finding…"
PICK_EMPTY_CLICK = "Nothing found at that point: click right on the object."
PICK_NOTHING = "Nothing is picked yet: click on the object (or type a word in Find)."
PICK_WAIT = "Still finding: one moment."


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

    def _update_pick_button(self):
        """Grey while the file or the SAM 3 node is missing, and while a run is on (choice 2A); the tooltip says why."""
        b = getattr(self, "b_pick", None)
        if b is None:
            return
        reason = (PICK_NO_NODE if not self._pick_node_ok() else PICK_MISSING if not self._pick_ckpt()
                  else CUT_NOT_IN_RUN if self._something_runs() else "")
        try:
            b.configure(state="disabled" if reason else "normal")
        except tk.TclError:
            return
        self.tt_pick.text = PICK_TIP + ("\n\n" + reason if reason else "")

    # ---------- the window ----------

    def open_pick(self):
        win = getattr(self, "_pick_win", None)
        if self._alive(win):
            self._raise_small(win)
            return
        if self._something_runs() or (self.worker and self.worker.is_alive()) or self._blocked_by_batch():
            self._status(CUT_NOT_IN_RUN)
            return
        if not self._pick_node_ok():
            self._status(PICK_NO_NODE, error=True)
            return
        ckpt = self._pick_ckpt()
        if not ckpt:
            self._status(PICK_MISSING, error=True)
            return
        win, body = self._small_window("Pick object", self._pick_close, at="settings")
        try:
            win.withdraw()      # shown once it is built and laid out (below): no half-drawn first frame, user 25.11.
        except tk.TclError:
            pass
        self._pick_win = win
        self._pk_q = queue.Queue()
        self._pk_state = None
        self._pk_image = None
        self._pk_scale = 1.0
        self._pk_photo = self._pk_view = self._pk_drag = None
        self._pk_rough = False
        self._pk_busy = self._pk_dirty = self._pk_using = False
        self._pk_poll_job = None

        # the tools on top, the picture, the hint, then Cancel / Use and the grip (user 25.11.: "alle Optionen nach oben")
        tools = ttk.Frame(body)
        tools.pack(fill="x", pady=(0, 6))
        ttk.Label(tools, text="Find:").pack(side="left")
        self.v_pick_find = tk.StringVar(value="")
        self.e_pick_find = ttk.Entry(tools, textvariable=self.v_pick_find, width=16)
        self.e_pick_find.pack(side="left", fill="x", expand=True, padx=(6, 4))
        self.e_pick_find.bind("<Return>", lambda e: (self._pick_enter(), "break")[1])
        Tooltip(self.e_pick_find, "A word for what to select, like \"dog\" or \"cup\". Several with commas; \"cup:2\" takes at most two.")
        self.b_pick_find = ttk.Button(tools, text="Find", style="SetSmall.TButton", command=self._pick_find)
        self.b_pick_find.pack(side="left")
        self.b_pick_clear = ttk.Button(tools, text="Clear points", style="SetSmall.TButton", command=self._pick_clear)
        self.b_pick_clear.pack(side="right")
        Tooltip(self.b_pick_clear, "Takes every point and the Find word away.")
        self.b_pick_undo = ttk.Button(tools, text="Undo point", style="SetSmall.TButton", command=self._pick_undo)
        self.b_pick_undo.pack(side="right", padx=(12, 4))
        Tooltip(self.b_pick_undo, "Takes the last point back (Ctrl+Z).")

        self.cv_pick = tk.Canvas(body, width=self._px(PICK_MIN_W), height=self._px(220), bg=PANEL, highlightthickness=0,
                                 cursor="crosshair", takefocus=1)
        self.cv_pick.pack(anchor="w")
        self.cv_pick.bind("<Button-1>", lambda e: self._pick_click(e, True))
        self.cv_pick.bind("<Button-3>", lambda e: self._pick_click(e, False))
        self.lbl_pick = ttk.Label(body, text="Reading the picture from PhotoCraft…", style="SetMuted.TLabel",
                                  wraplength=self._px(PICK_MIN_W), justify="left")
        self.lbl_pick.pack(anchor="w", fill="x", pady=(6, 0))

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.b_pick_use = ttk.Button(row, text="Use as selection", style="SetAccent.TButton", command=self._pick_use)
        self.b_pick_use.pack(side="right", padx=(0, self._px(10)))      # room for the grip in the corner
        Tooltip(self.b_pick_use, "The blue area becomes the selection in PhotoCraft (it replaces the selection there; "
                                 "Undo brings that back).")
        self.b_pick_cancel = ttk.Button(row, text="Cancel", style="SetSmall.TButton", command=self._pick_close)
        self.b_pick_cancel.pack(side="right", padx=(0, 4))
        self._pk_rows = (tools, row)

        # the grip in the bottom right corner: drag it to make the picture larger or smaller, in proportion (user 25.11.)
        grip = self.pick_grip = tk.Label(win, text="◢", bg=BG, fg=MUTED, font=font(10), cursor=hostos.GRIP_CURSOR)
        grip.place(relx=1.0, rely=1.0, x=-2, y=-1, anchor="se")
        grip.bind("<ButtonPress-1>", self._pick_grip_start)
        grip.bind("<B1-Motion>", self._pick_grip_move)
        grip.bind("<ButtonRelease-1>", self._pick_grip_end)
        Tooltip(grip, "Drag to make the window larger or smaller.")

        # keys: a window without a title bar gets no keyboard focus from a click by itself, so every click anywhere in it
        # takes it (user 25.11.: Enter and Ctrl+Z did nothing after a click in the picture, Escape nothing after a click
        # into the plugin and back onto this window); the keys go to Find when it was clicked, else to the picture
        win.bind("<ButtonPress>", lambda e: self._pick_focus(e.widget if e.widget is self.e_pick_find else self.cv_pick),
                 add="+")
        win.bind("<Control-z>", lambda e: self._pick_undo())
        win.bind("<Control-Z>", lambda e: self._pick_undo())
        win.bind("<Return>", lambda e: self._pick_use())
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
        for b in (self.b_pick_undo, self.b_pick_clear, self.b_pick_use, self.b_pick_find):
            try:
                b.configure(state="normal" if on else "disabled")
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
        self._pk_limits = pick_scale_limits(im.size, start, self._pk_min_w, self._px(PICK_MIN_H), room)
        # hidden while it grows from the small "Reading…" window to the picture's size and moves into the work area: a
        # window without a title bar showed broken drawing there (a large picture, opened again after Escape, user 25.11.)
        win = self._pick_win
        try:
            pos = int(win.winfo_rootx()), int(win.winfo_rooty())
            win.withdraw()
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pos = None
        self._pick_fit(start)
        self._pick_buttons(True)
        self._pick_say(("The area of your selection. " if got.get("selection") else "") + PICK_HINT)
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

    def _pick_draw(self):
        """The picture, the picked area tinted blue, and the click marks (green adds, red takes away)."""
        if self._pk_image is None:
            return
        view = self._pk_view
        mask = self._pk_state.combined()
        if mask is not None and mask.getbbox() is not None:
            m = mask.resize(view.size, Image.NEAREST)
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
        for x, y, add in self._pk_state.points:
            cx, cy = ox + x * self._pk_scale, oy + y * self._pk_scale
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=PICK_ADD_COLOR if add else PICK_SUB_COLOR,
                           outline="#ffffff", width=2)

    def _pick_click(self, e, add: bool):
        if self._pk_state is None or self._pk_using:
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

    def _pick_use(self):
        if self._pk_state is None or self._pk_using:
            return
        if self._pk_busy:
            self._pick_say(PICK_WAIT)
            return
        mask = self._pk_state.combined()
        if mask is None:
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
        self._pick_say("Selecting in PhotoCraft…")
        q, bridge = self._pk_q, self.bridge

        def work():
            try:
                q.put(("used", bridge.pick_use(mask)))
            except (BridgeError, PhotoCraftError, ValueError, OSError) as e:
                q.put(("error", f"Error: {e}"))
            except Exception as e:
                q.put(("error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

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
        if self._alive(win):
            win.destroy()
        self._focus_plugin()
