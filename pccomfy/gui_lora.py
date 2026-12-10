"""The extra LoRA rows and the LoRA switch. (moved out of gui.py unchanged; see PLAN.md, phase 0)."""
from __future__ import annotations

import re

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from .gui_theme import ICON_PX

LORA_SEARCH_TIP = "Type to search, click a LoRA to take it."      # the name box's tooltip while it is empty
# LoRA Manager (docs/plan/lora-manager.md): the trigger words of a LoRA in a drop-down behind a tag icon in its row (user
# 3.12.: "Dropdown je LoRA"; until then small buttons under the row, LM2). A trigger can be a word, several, a whole sentence
# or none: the icon shows only when there are words, the list shows each one whole and wrapped.
LORA_WORD_TIP = "Trigger word from LoRA Manager. Click to add it to the prompt."
LORA_TAG_TIP = "Trigger words of this LoRA (from LoRA Manager): click to pick one for the prompt."
LORA_WORDS_MAX = 40           # words in the list at most
LORA_WORDS_DELAY_MS = 400     # wait after the last key in the name box before asking
LORA_WORDS_AUTO = "lora_words_auto"     # setting: add a picked LoRA's words to the prompt by itself (user 3.12., off at start)
LORA_FILE_ENDINGS = (".safetensors", ".ckpt", ".pt", ".bin")
LORA_ICON_SCALE = 0.85        # the icons of a LoRA row: list, trigger words, x (G42, user 8.12.: rows closer together)
LORA_REFOCUS_MS = 150         # after a pick the name field takes the focus once more after this (G42, window test 8.12.)


def lora_word_present(text: str, word: str, siblings=()) -> bool:
    """Whether a trigger word is already in the prompt: as a whole word, any case. Where another, longer trigger word of
    the same LoRA stands in the prompt, it does not count: "cyborg style" there does not hold back "cyborg" (window test
    7.12., G43: "Add all" of the LoRA cyborg_style_xl added "cyborg style" and "android" but not "cyborg")."""
    w = word.strip()
    if not w:
        return True

    def whole(x: str) -> str:
        return r"(?<!\w)" + re.escape(x) + r"(?!\w)"
    key = w.casefold()
    longer = sorted({s.strip() for s in siblings if isinstance(s, str) and len(s.strip()) > len(w)
                     and s.strip().casefold() != key}, key=len, reverse=True)
    for s in longer:
        text = re.sub(whole(s), ",", text, flags=re.IGNORECASE)
    return re.search(whole(w), text, re.IGNORECASE) is not None


class LoraMixin:
    # ---------- extra LoRAs ----------

    LORA_MAX = 6     # 4 -> 6 (user 29.11.)

    LORA_HINTS = {"qwen": ("qwen",), "flux2": ("flux 2", "flux2", "flux_2"), "flux3": ("flux 3", "flux3", "flux_3"),
                  "moss": ("moss",), "fibo": ("fibo", "bria")}

    def _lora_choices(self, typed: str = "") -> list[str]:
        """The LoRA list for a drop-down: this model's folder first, filtered by what was typed (all words, any case)."""
        hints = self.LORA_HINTS.get(self.v_model.get(), ())
        names = sorted(self.all_loras, key=lambda n: (not any(h in n.lower() for h in hints), n.lower()))
        words = typed.lower().split()
        return [n for n in names if all(w in n.lower() for w in words)]

    def _add_lora_row(self, name: str = "", strength: float = 1.0, on: bool = True):
        if len(self.lora_rows) >= self.LORA_MAX:
            return
        row = ttk.Frame(self.f_xl_rows)
        row.pack(fill="x", pady=1)         # G42 (user 8.12.): the rows closer together through LORA_ICON_SCALE and LoraIcon
        row.columnconfigure(1, weight=1)
        v_name, v_str = tk.StringVar(value=name), tk.StringVar(value=f"{float(strength):g}")   # text: "0,2" can be typed
        v_on = tk.BooleanVar(value=bool(on))
        rec = {"frame": row, "name": v_name, "strength": v_str, "on": v_on, "list": None, "box": None,
               "words": None, "word_list": [], "word_btns": [], "words_for": None, "words_job": None,
               "words_asking": None, "auto_add": False}
        # the tick in front (user 20.11.): unticked, the row stays (grey) but its LoRA is not sent; the state is saved
        cb = ttk.Checkbutton(row, variable=v_on, command=lambda: self._lora_on_changed(rec))
        cb.grid(row=0, column=0, padx=(0, 2))
        rec["cb"] = cb
        Tooltip(cb, "Use this LoRA. Untick to switch it off without removing it.")
        # the name box in the field colour like a drop-down (user 28.11.)
        ent = ttk.Entry(row, textvariable=v_name, style="Field.TEntry")
        ent.grid(row=0, column=1, sticky="ew")
        rec["entry"] = ent
        # the arrow only white, without a background of its own (user 28.11.: "braucht keinen hintergrund")
        btn = ttk.Button(row, image=self._icon("chevron-down", MUTED, px=round(ICON_PX * LORA_ICON_SCALE)), style="LoraIcon.TButton",
                         command=lambda: self._lora_toggle(rec))     # 85 % like the tag and the × (G42: the full size made the row high)
        btn.grid(row=0, column=2, padx=(2, 0))
        rec["btn"] = btn
        # the tag icon: the trigger words' drop-down; in the grid only while the LoRA Manager has words for this LoRA
        tag = ttk.Button(row, image=self._icon("tag", MUTED, px=round(ICON_PX * LORA_ICON_SCALE)), style="LoraIcon.TButton",
                         command=lambda: self._lora_words_toggle(rec))
        tag.grid(row=0, column=3, padx=(4, 0))
        tag.grid_remove()
        rec["tag"] = tag
        rec["tag_tip"] = Tooltip(tag, LORA_TAG_TIP)
        sp = ttk.Spinbox(row, textvariable=v_str, from_=0.0, to=1.5, increment=0.05, width=4)     # 5 -> 3 (user 28.11.: "ca. 1/3"), then 15 % wider again: 4 (45 -> 51 px)
        sp.grid(row=0, column=4, padx=4)
        rec["spin"] = sp
        try:      # numbers only, comma or point (user 28.10.); the arrows and Up/Down step from the typed value
            sp.configure(validate="key", validatecommand=(sp.register(number_typed_ok), "%d", "%S", "%P"))
        except (AttributeError, tk.TclError):
            pass
        for ev in ("<FocusOut>", "<Return>", "<Up>", "<Down>", "<ButtonPress-1>"):
            sp.bind(ev, lambda e, r=rec: self._lora_strength_text(r), add="+")
        rm = ttk.Button(row, image=self._icon("remove", MUTED, px=round(ICON_PX * LORA_ICON_SCALE)), style="LoraIcon.TButton", command=lambda: self._remove_lora_row(rec))   # 85 % of the usual icon (user 29.11.)
        rm.grid(row=0, column=5)
        # typing opens a list under the row that narrows with every key; a click (or Down, Enter) takes the entry
        ent.bind("<KeyRelease>", lambda e: self._lora_key(rec, e))
        ent.bind("<Down>", lambda e: self._lora_focus_list(rec))
        ent.bind("<Return>", lambda e: self._lora_take_first(rec))
        ent.bind("<Escape>", lambda e: (self._lora_hide(rec), "break")[1])
        ent.bind("<FocusOut>", lambda e: self._lora_left(rec), add="+")
        Tooltip(rm, "Remove this LoRA")
        Tooltip(btn, "Show all LoRAs")
        # hovering shows the LoRA's full name, which the narrow box cuts off (user 27.11.); an empty box keeps the hint
        tip = rec["tip"] = Tooltip(ent, "")
        def name_tip(*_a, t=tip, v=v_name):
            t.text = v.get().strip() or LORA_SEARCH_TIP
        v_name.trace_add("write", name_tip)
        v_name.trace_add("write", lambda *_a, r=rec: self._lora_words_later(r))
        v_name.trace_add("write", lambda *_a: self._lora_count())
        name_tip()
        self.lora_rows.append(rec)
        self._lora_words_later(rec, 0)
        self._lora_on_changed(rec)
        self.b_addlora.configure(state="normal" if len(self.lora_rows) < self.LORA_MAX else "disabled")
        if len(self.lora_rows) == 1:
            self._show_loras()           # the first row: the head is no longer dimmed (user 3.12.)

    def _lora_on_changed(self, rec: dict):
        """The row's tick: unticked, its name, list button and strength are grey (the tick and the × stay usable)."""
        on = bool(rec["on"].get())
        if not on:
            self._lora_hide(rec)
        for k in ("entry", "btn", "spin", "tag"):
            try:
                rec[k].configure(state="normal" if on else "disabled")
            except (KeyError, tk.TclError):
                pass
        if not on:
            self._lora_words_hide(rec)
        self._lora_count()
        if hasattr(self, "_adv_dots"):
            self._adv_dots(later=True)      # the blue "changed" dot of Custom LoRAs

    def _lora_key(self, rec: dict, e):
        if getattr(e, "keysym", "") in ("Return", "Escape", "Tab", "Up", "Down", "Left", "Right", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        rec["typed"] = True             # typed by hand: only a LoRA of the list may stay (_lora_settle, user 9.12.)
        self._lora_show(rec, rec["name"].get())

    def _lora_take_first(self, rec: dict):
        """Enter in the name field takes the first LoRA of the list (user 9.12.)."""
        names = self._lora_choices(rec["name"].get())
        if names:
            rec["typed"] = False
            rec["auto_add"] = True
            rec["name"].set(names[0])
            self._lora_search_ready(rec)
        self._lora_hide(rec)
        return "break"

    def _lora_settle(self, rec: dict):
        """A typed name that is no LoRA does not stay (user 9.12.: "flux3" stood in the field and a run failed; "entweder der
        user lädt ein lora, oder nicht"): exactly one LoRA matches = that one, otherwise the field is emptied."""
        if not rec.pop("typed", False) or not self._alive(rec.get("frame")):
            return
        n = rec["name"].get().strip()
        if not n or n in self.all_loras:
            return
        names = self._lora_choices(n)
        rec["name"].set(names[0] if len(names) == 1 else "")

    def _lora_left(self, rec: dict):
        """The name field lost the focus: once Tk is idle, unless the focus went into its own list, the list closes and a
        typed name is checked (_lora_settle)."""
        def check():
            if not self._alive(rec.get("frame")):
                return
            try:
                f = self.root.focus_get()
            except (tk.TclError, KeyError):
                f = None
            box = rec.get("box")
            if f is not None and (f is rec["entry"] or (box is not None and str(f).startswith(str(box)))):
                return
            self._lora_hide(rec)
        try:
            self.root.after_idle(check)
        except tk.TclError:
            pass

    def _lora_toggle(self, rec: dict):
        if rec.get("box") is not None:
            self._lora_hide(rec)
        else:
            self._lora_show(rec, "")

    def _lora_show(self, rec: dict, typed: str = ""):
        """The list under a LoRA row: the matches for what was typed (scrollable; a click takes one)."""
        try:
            names = self._lora_choices(typed)[:400]
            if not names:
                self._lora_hide(rec, settle=False)     # still typing: the text stays until the field is left
                return
            box = rec.get("box")
            if box is None:
                box = ttk.Frame(self.f_xl_rows)
                lb = tk.Listbox(box, height=8, exportselection=False, activestyle="none", bg=FIELD_BG, fg=FG,
                                selectbackground=ACCENT, selectforeground="#1b1b1b", relief="flat", highlightthickness=1,
                                highlightbackground="#454545", font=font(9))
                sb = ttk.Scrollbar(box, orient="vertical", command=lb.yview)
                lb.configure(yscrollcommand=sb.set)
                sb.pack(side="right", fill="y")
                lb.pack(side="left", fill="both", expand=True)
                box.pack(fill="x", after=rec["frame"])
                lb.bind("<ButtonRelease-1>", lambda e: self._lora_pick(rec))
                lb.bind("<Return>", lambda e: self._lora_pick(rec))
                lb.bind("<Escape>", lambda e: (self._lora_hide(rec), rec["entry"].focus_set(), "break")[2])
                rec["box"], rec["list"] = box, lb
            lb = rec["list"]
            lb.configure(height=max(1, min(8, len(names))))
            lb.delete(0, "end")
            for n in names:
                lb.insert("end", n)
            if self._sized:
                self._fit_height()
        except Exception as e:      # shown instead of silently doing nothing
            self._status(f"LoRA list: {e}", error=True)

    def _lora_focus_list(self, rec: dict):
        if rec.get("box") is None:
            self._lora_show(rec, rec["name"].get())
        lb = rec.get("list")
        if lb is not None:
            lb.focus_set()
            lb.selection_set(0)
            lb.activate(0)
        return "break"

    def _lora_pick(self, rec: dict):
        lb = rec.get("list")
        if lb is None:
            return
        sel = lb.curselection()
        if sel:
            rec["typed"] = False
            rec["auto_add"] = True          # picked by hand: its words may go into the prompt by themselves (setting)
            rec["name"].set(lb.get(sel[0]))
        # the focus into the name field BEFORE the list goes (G42, window test 8.12.: "funktioniert noch nicht"): destroying
        # the list while it held the focus gave the focus to the window, after the field had taken it
        self._lora_search_ready(rec)
        self._lora_hide(rec)

    def _lora_search_ready(self, rec: dict):
        """After a LoRA is taken (G42, user 7.12.): the name field has the focus at once and its text is selected, so the next
        key press starts a new search. Once now and once when Tk is idle: the list was destroyed just before, which can
        take the focus away again."""
        def ready():
            if not self._alive(rec.get("frame")):
                return
            try:
                e = rec["entry"]
                e.focus_force() if str(e.cget("state")) == "normal" else None
                e.selection_range(0, "end")
                e.icursor("end")
            except (tk.TclError, KeyError):
                pass
        ready()
        try:        # again once Tk is idle and a moment later: Windows can still hand the focus to the window meanwhile
            self.root.after_idle(ready)
            self.root.after(LORA_REFOCUS_MS, ready)
        except tk.TclError:
            pass

    def _lora_hide(self, rec: dict, settle: bool = True):
        if settle:
            self._lora_settle(rec)
        box = rec.get("box")
        if box is not None:
            box.destroy()
            rec["box"] = rec["list"] = None
            if self._sized:
                self._fit_height()

    def _lora_outside(self, e):
        """A click anywhere but in a LoRA row or its list closes the lists."""
        for rec in list(self.lora_rows):
            wb = rec.get("words")
            if wb is not None:
                w = str(e.widget)
                if not (w.startswith(str(wb)) or w == str(rec.get("tag"))):
                    self._lora_words_hide(rec)
            if rec.get("box") is None:
                continue
            w = str(e.widget)
            if w.startswith(str(rec["box"])) or w in (str(rec["entry"]), str(rec["btn"])):
                continue
            self._lora_hide(rec)

    # ---------- trigger words from the LoRA Manager (LM2) ----------

    def _lora_words_later(self, rec: dict, delay: int = LORA_WORDS_DELAY_MS):
        """Ask for the row's trigger words a moment after the name stops changing (typing does not ask per key)."""
        job = rec.get("words_job")
        if job is not None:
            try:
                self.root.after_cancel(job)
            except (tk.TclError, ValueError):
                pass
        rec["words_job"] = self.root.after(delay, lambda: self._lora_words_fetch(rec))

    def _lora_words_all(self):
        """The LoRA list was read again (start, Refresh): rows whose words are not known yet ask once more."""
        for rec in list(getattr(self, "lora_rows", [])):
            if rec.get("words_for") is None:
                self._lora_words_later(rec, 0)

    def _lora_words_wanted(self, name: str) -> bool:
        """A whole LoRA name, not a half-typed search: one of ComfyUI's LoRAs, or a file name with its ending."""
        return bool(name) and (name in self.all_loras or name.lower().endswith(LORA_FILE_ENDINGS))

    def _lora_words_fetch(self, rec: dict):
        rec["words_job"] = None
        if rec not in self.lora_rows:
            return
        name = rec["name"].get().strip()
        if not self._lora_words_wanted(name):
            rec["words_for"] = None
            self._lora_words_show(rec, [])
            return
        if name in (rec.get("words_for"), rec.get("words_asking")):
            return          # known, or its answer is on the way (a Refresh while asking)
        rec["words_asking"] = name
        box: dict = {}
        comfy = self.comfy

        def work():        # in the background: a ComfyUI that does not answer would hold the window up to 30 s
            try:
                box["words"] = comfy.lora_trigger_words(name)
            except Exception:       # lora_trigger_words never raises; a stand-in in a test might
                box["words"] = []

        threading.Thread(target=work, daemon=True, name="pcc-lora-words").start()

        def check():
            if "words" not in box:
                self.root.after(100, check)
                return
            if rec.get("words_asking") == name:
                rec["words_asking"] = None
            if rec not in self.lora_rows or rec["name"].get().strip() != name:
                return          # the row is gone or holds another LoRA now: its own request answers for it
            rec["words_for"] = name
            self._lora_words_show(rec, box["words"])

        self.root.after(50, check)

    def _lora_words_show(self, rec: dict, words: list):
        """The row's trigger words arrived: the tag icon shows when there are any (none = no icon, the row keeps its height);
        a LoRA just picked from the list gets them in the prompt at once when "Add trigger words when a LoRA is picked" is on."""
        self._lora_words_hide(rec)
        words = list(words)[:LORA_WORDS_MAX]
        rec["word_list"] = words
        tag = rec.get("tag")
        if tag is not None:
            try:
                if words:
                    tag.grid()
                    n = len(words)
                    rec["tag_tip"].text = LORA_TAG_TIP if n > 1 else "Trigger word of this LoRA (from LoRA Manager): click to add it to the prompt."
                    tag.configure(state="normal" if rec["on"].get() else "disabled")
                else:
                    tag.grid_remove()
            except tk.TclError:
                pass
        if rec.get("auto_add"):
            rec["auto_add"] = False
            if words and rec["on"].get() and cfgmod.get_setting(LORA_WORDS_AUTO):
                for w in words:
                    self._lora_word_add(w, words)
        if getattr(self, "_sized", False):
            self._fit_height()

    def _lora_words_toggle(self, rec: dict):
        if rec.get("words") is not None:
            self._lora_words_hide(rec)
        else:
            self._lora_words_open(rec)

    def _lora_words_open(self, rec: dict):
        """The drop-down under the row: every trigger word whole (a long one wraps), a click adds it to the prompt and closes
        the list; "Add all" when there are several; at the bottom "Edit in LoRA Manager" and "Reload"."""
        words = rec.get("word_list") or []
        if not words:
            return
        for r in self.lora_rows:          # one list open at a time
            self._lora_hide(r)
            if r is not rec:
                self._lora_words_hide(r)
        box = tk.Frame(self.f_xl_rows, bg=FIELD_BG, highlightthickness=1, highlightbackground="#454545")
        box.pack(fill="x", after=rec["frame"], pady=(0, 2))
        rec["words"], rec["word_btns"] = box, []
        wrap = max(self._px(120), int(rec["frame"].winfo_width() or self._px(300)) - self._px(16))

        def item(text, cmd, fg=FG, tip=""):
            lb = tk.Label(box, text=text, anchor="w", justify="left", wraplength=wrap, bg=FIELD_BG, fg=fg, font=font(9),
                          padx=self._px(6), pady=self._px(2), cursor="hand2")
            lb.pack(fill="x")
            lb.bind("<Enter>", lambda e: lb.configure(bg=ACCENT, fg=ON_ACCENT), add="+")
            lb.bind("<Leave>", lambda e: lb.configure(bg=FIELD_BG, fg=fg), add="+")
            lb.bind("<ButtonRelease-1>", lambda e: cmd(), add="+")
            if tip:
                Tooltip(lb, tip)
            rec["word_btns"].append(lb)
            return lb
        if len(words) > 1:
            item("Add all", lambda: (self._lora_words_add_all(rec), self._lora_words_hide(rec)), fg=MUTED,
                 tip="Adds every trigger word of this LoRA to the prompt.")
        for w in words:
            item(w, lambda x=w: (self._lora_word_add(x, words), self._lora_words_hide(rec)), tip=LORA_WORD_TIP)
        foot = tk.Frame(box, bg=FIELD_BG)
        foot.pack(fill="x", pady=(2, 0))
        for text, cmd, tip in (("Edit in LoRA Manager", self._lora_manager_open,
                                "Opens the LoRA Manager page in your browser, where you can change the trigger words."),
                               ("Reload", self._lora_words_reload, "Reads the trigger words again (after you changed them in LoRA Manager).")):
            lb = tk.Label(foot, text=text, bg=FIELD_BG, fg=MUTED, font=font(8), padx=self._px(6), pady=self._px(2), cursor="hand2")
            lb.pack(side="left")
            lb.bind("<Enter>", lambda e, w=lb: w.configure(fg=FG), add="+")
            lb.bind("<Leave>", lambda e, w=lb: w.configure(fg=MUTED), add="+")
            lb.bind("<ButtonRelease-1>", lambda e, c=cmd: c(), add="+")
            Tooltip(lb, tip)
        if getattr(self, "_sized", False):
            self._fit_height()

    def _lora_words_hide(self, rec: dict):
        box = rec.get("words")
        if box is not None:
            try:
                box.destroy()
            except tk.TclError:
                pass
            rec["words"], rec["word_btns"] = None, []
            if getattr(self, "_sized", False):
                self._fit_height()

    def _lora_words_add_all(self, rec: dict):
        words = list(rec.get("word_list") or [])
        for w in words:
            self._lora_word_add(w, words)

    def _lora_words_reload(self):
        """Forget the kept words and ask again for every row (after an edit in the LoRA Manager)."""
        try:
            self.comfy.forget_lora_words()
        except AttributeError:
            pass
        for r in list(self.lora_rows):
            self._lora_words_hide(r)
            r["words_for"] = None
            self._lora_words_later(r, 0)

    def _lora_manager_open(self):
        """The LoRA Manager's page in the browser (it runs inside ComfyUI)."""
        import webbrowser
        try:
            webbrowser.open(self.comfy.lora_manager_url())
        except Exception as e:      # shown instead of silently doing nothing
            self._status(f"LoRA Manager: {e}", error=True)

    # ---------- the fold-out "Custom LoRAs" (user 3.12.) ----------

    def _show_loras(self):
        empty = not self.lora_rows
        if empty:
            self.v_lora_open.set(False)      # no LoRA, nothing to show: the fold stays closed (user 3.12.)
        opened = bool(self.v_lora_open.get())
        self.btn_lora.configure(text="Custom LoRAs", compound="left",
                                image=self._icon("chevron-down" if opened else "chevron-right", DISABLED if empty else MUTED))
        tt = getattr(self, "tt_lora", None)
        if tt is not None:
            tt.text = LORA_FOLD_EMPTY_TIP if empty else LORA_FOLD_TIP
        if opened:
            self.f_xl.pack(fill="x", pady=(2, 0))
        else:
            self.f_xl.pack_forget()
        self._lora_count()

    def _toggle_loras(self):
        if not self.lora_rows:       # nothing to open: only "Add" opens it (user 3.12.)
            return
        self.v_lora_open.set(not self.v_lora_open.get())
        self._show_loras()
        self._fit_height()
        if self.v_lora_open.get():
            self._scroll_into_view(self.f_lora)

    def _add_lora_clicked(self):
        """"Add" in the head row: opens the fold when it is closed, then adds a row whose name field has the focus and whose
        list is open at once: typing narrows it (user 9.12.)."""
        n = len(self.lora_rows)
        self._add_lora_row()
        if not self.v_lora_open.get():
            self.v_lora_open.set(True)
            self._show_loras()
        if len(self.lora_rows) > n:
            rec = self.lora_rows[-1]
            self._lora_show(rec, "")
            self._lora_search_ready(rec)
        self._fit_height()

    def _lora_count(self):
        """Closed, the head shows how many LoRAs are switched on ("2 on"), so a LoRA in use is never hidden."""
        lbl = getattr(self, "lbl_lora_count", None)
        if lbl is None:
            return
        n = sum(1 for r in getattr(self, "lora_rows", []) if r["on"].get() and r["name"].get().strip())
        try:
            lbl.configure(text=f"{n} on" if n and not self.v_lora_open.get() else "")
        except tk.TclError:
            pass

    def _lora_word_add(self, word: str, siblings=()):
        """Adds the word at the end of the prompt (visible and editable, "Prompt always visible"), after ", " when the prompt
        has text; nothing when the prompt field is locked or the word is already in it (`lora_word_present`; `siblings`
        are the other trigger words of the same LoRA)."""
        t = self.t_prompt
        if str(t.cget("state")) == "disabled":
            return
        text = t.get("1.0", "end-1c")
        if lora_word_present(text, word, siblings):
            return
        body = text.rstrip()
        sep = "" if not body else (" " if body.endswith(",") else ", ")
        if body != text:
            t.delete("1.0", "end")
            t.insert("1.0", body)
        t.insert("end-1c", sep + word)
        t.see("end")

    def _remove_lora_row(self, rec: dict):
        if rec in self.lora_rows:
            self.lora_rows.remove(rec)
            if rec.get("words_job") is not None:
                try:
                    self.root.after_cancel(rec["words_job"])
                except (tk.TclError, ValueError):
                    pass
            self._lora_hide(rec)
            self._lora_words_hide(rec)
            rec["frame"].destroy()
            if not self.lora_rows:
                # Tk keeps the height of a frame whose last packed child is gone: the empty line stayed. A new
                # height makes it shrink (1 px, nothing visible).
                self.f_xl_rows.configure(height=1)
                self._show_loras()       # the last row is gone: the fold closes, the head is dimmed (user 3.12.)
        self.b_addlora.configure(state="normal")
        self._lora_count()
        self._fit_height()

    def _loras(self) -> list[list]:
        """What a run sends: [[file, strength], ...] for the ticked rows with a name."""
        return [x[:2] for x in self._lora_saved() if len(x) < 3 or x[2]]

    def _lora_saved(self) -> list[list]:
        """What is saved: [[file, strength], ...] for the rows with a name; an unticked row gets a third item False."""
        out = []
        for r in self.lora_rows:
            n = r["name"].get().strip()
            if n:
                out.append([n, self._lora_strength(r)] + ([] if r["on"].get() else [False]))
        return out

    @staticmethod
    def _lora_strength(rec: dict) -> float:
        """A LoRA row's strength: comma or point, kept in 0..1.5; nothing usable typed = 1.0."""
        v = parse_number(rec["strength"].get())
        return 1.0 if v is None else round(min(1.5, max(0.0, v)), 2)

    def _lora_strength_text(self, rec: dict):
        """The strength field shows the number as the spin arrows read it ("0,2" -> "0.2")."""
        text = rec["strength"].get()
        if parse_number(text) is not None or not text.strip():
            v = f"{self._lora_strength(rec):g}"
            if v != text:
                rec["strength"].set(v)

    def _lora_init(self):
        """Each model keeps its own custom LoRAs (issue pxc #3, user 27.11.): the list of every model is kept in the window
        state ("loras_by_model"), through function changes, Save settings, Load defaults and a restart; switching the model
        shows that model's list. No check whether a LoRA fits the model. The first start after the update gives the one old
        list ("loras") to the model chosen then; the other models start empty."""
        by = self.state.get("loras_by_model")
        if isinstance(by, dict):
            self._lora_by_model = {str(k): list(v) for k, v in by.items() if isinstance(v, list)}
        else:
            self._lora_by_model = {}
            if self.state.get("loras"):
                self._lora_by_model[str(self.state.get("model") or "")] = list(self.state["loras"])
        self._lora_model = None
        self.v_model.trace_add("write", lambda *_: self._lora_follow_model())
        self._lora_follow_model()
        if self.lora_rows and self.state.get("lora_open"):      # the saved "open" counts only with rows (user 3.12.)
            self.v_lora_open.set(True)
            self._show_loras()

    def _lora_follow_model(self):
        """The model changed: the rows shown go to the list of the model before, the new model's list is shown."""
        key = self._lora_list_key()
        if key == getattr(self, "_lora_model", key):
            return
        if self._lora_model is not None:
            self._lora_by_model[self._lora_model] = self._lora_saved()
        self._lora_model = key
        self._set_loras(self._lora_by_model.get(key, []))

    def _lora_list_key(self) -> str:
        """Whose list the rows are: the model's key (SDXL: one list per checkpoint, gui_sdxl.py)."""
        return self.v_model.get()

    def _lora_lists(self) -> dict:
        """What the window state keeps: {model: rows} for every model with at least one LoRA, the rows shown included."""
        if getattr(self, "_lora_model", None) is not None:
            self._lora_by_model[self._lora_model] = self._lora_saved()
        return {k: v for k, v in getattr(self, "_lora_by_model", {}).items() if v}

    def _set_loras(self, items):
        was_open = bool(self.v_lora_open.get())
        for r in list(self.lora_rows):
            self._remove_lora_row(r)
        for item in (items or [])[: self.LORA_MAX]:
            n, st = item[0], item[1]
            self._add_lora_row(str(n), float(st), on=bool(item[2]) if len(item) > 2 else True)
        if self.lora_rows and was_open:      # emptying closed the fold on its way: a model with LoRAs keeps it as it was
            self.v_lora_open.set(True)
        self._show_loras()                   # no rows: closed and dimmed (user 3.12.)

    def _on_lora_str(self, _value=None):
        self.lbl_lora_str.configure(text=f"{float(self.v_lora_str.get()):.2f}")

    def _opts_in_advanced(self) -> bool:
        """The switch box sits in the Advanced settings for Flux 3 Upscale (SeedVR2) and Flux 2 Upscale / Refine (Ultra real LoRA)
        (user 6.11.); the other workflows keep it under the prompt. Qwen's Turbo LoRA is back in the main window, after
        "Enhance my Prompt" (user 8.12.; it was in the Advanced settings from 6.11.)."""
        m = self._model()
        return bool(m is not None and ((m.key == "flux3" and self.v_mode.get() == "upscale")
                                       or (m.key == "flux2" and self.v_mode.get() in ("upscale", "refine"))))

    def _update_options_box(self, has_lora: bool, stages: list):
        """The box with the workflow's LoRA / stage switches is shown only when there is something in it: under the prompt,
        or (see _opts_in_advanced) in the Advanced settings, below Sampler and Scheduler."""
        m = self._model()
        # the LoRA row in the switch box: row 1 above the stages, for MOSS row 6 under its stages, so the Turbo LoRA sits
        # under the UltraReal LoRA, under the prompt (user 26.11., issue pxc #2; until then alone in the Advanced settings)
        row = 6 if m is not None and m.key == "moss" else 1
        turbo = getattr(self, "f_turbo", None)
        if turbo is not None and hasattr(turbo, "winfo_manager"):
            now_t = turbo.winfo_manager()
            try:
                now_row = int(turbo.grid_info().get("row", -1)) if now_t == "grid" else -1
            except (AttributeError, TypeError, ValueError, tk.TclError):
                now_row = -1
            if has_lora and (now_t != "grid" or now_row != row):
                turbo.grid(in_=self.f_opts, row=row, column=1, columnspan=2, sticky="ew", pady=(2, 0))
                turbo.lift()
            elif not has_lora and now_t:
                turbo.grid_forget()
            if now_t != turbo.winfo_manager():
                self._sync_post_box()
                if getattr(self, "_sized", False):
                    self.root.after_idle(self._fit_height)
        want = bool(has_lora or stages)
        # Qwen (user 17.11.): at the top of the Advanced settings, under "Sampling" since 20.11. (f_samp)
        place = (("post" if m is not None and m.key == "qwen" else "adv") if self._opts_in_advanced() else "main") if want else ""
        now = {"pack": "main", "grid": "adv"}.get(self.f_opts.winfo_manager(), "")      # read from Tk
        if now == "main" and getattr(self, "_opts_place", "") == "post":
            now = "post"
        if place != now:
            self.f_opts.pack_forget()
            self.f_opts.grid_forget()
            self._opts_place = ""
            if place == "main":
                self.f_opts.pack(fill="x", padx=10, pady=4, after=self.f_scale if self.f_scale.winfo_manager() else self._below_prompt())
            elif place == "post":
                self.f_opts.pack(in_=self.f_samp, fill="x", pady=(2, 0))     # under "Sampling" (user 20.11., B)
                self._opts_place = "post"
                self.f_opts.lift()     # a child of the window body: without this it hides behind the Advanced settings
            elif place == "adv":
                self.f_opts.grid(in_=self.adv_body, row=7, column=0, columnspan=2, sticky="ew", pady=(6, 0))
                self.f_opts.lift()     # it is a child of the window body, not of adv_body: without this it hides behind the Advanced settings (blank line)
        if place == "main":
            # directly under the LLM row only the rows' own 2 px (like between two LoRAs, user 12.11.); elsewhere 4 px more
            under_llm = not self.f_scale.winfo_manager() and self._below_prompt() is self.f_enh
            self.f_opts.pack_configure(pady=(0 if under_llm else 4, 4))
        if turbo is not None and hasattr(turbo, "winfo_manager") and turbo.winfo_manager():
            turbo.lift()           # always above the switch box it sits in (that box is lifted above the Advanced settings)
        if place != now:
            self._sync_post_box()
        if place != now and getattr(self, "_sized", False):
            self._fit_height()

    def _lora_label(self) -> str:
        """The checkbox text: the workflow names its LoRA (pc_lora_label in the _meta of the pc:lora node)."""
        wf = self.v_workflow.get()
        if wf != BUILTIN:
            try:
                for w in resolve(self.workflows_dir / wf):
                    for nid in lora_switches(load_template(w)):
                        label = str(load_template(w)[nid].get("_meta", {}).get("pc_lora_label", "")).strip()
                        if label:
                            return label
            except (OSError, ValueError, KeyError):
                pass
        return "LoRA"

    def _has_lora_switch(self) -> bool:
        """True when the selected workflow (or one of a group) has a speed LoRA the window can switch off (pc:lora)."""
        wf = self.v_workflow.get()
        if wf == BUILTIN:
            return False
        try:
            return any(lora_switches(load_template(w)) for w in resolve(self.workflows_dir / wf))
        except (OSError, ValueError, KeyError):
            return False
