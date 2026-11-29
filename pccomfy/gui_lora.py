"""The extra LoRA rows and the LoRA switch. (moved out of gui.py unchanged; see PLAN.md, phase 0)."""
from __future__ import annotations

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from .gui_theme import ICON_PX

LORA_SEARCH_TIP = "Type to search, click a LoRA to take it."      # the name box's tooltip while it is empty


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
        row.pack(fill="x", pady=1)
        row.columnconfigure(1, weight=1)
        v_name, v_str = tk.StringVar(value=name), tk.StringVar(value=f"{float(strength):g}")   # text: "0,2" can be typed
        v_on = tk.BooleanVar(value=bool(on))
        rec = {"frame": row, "name": v_name, "strength": v_str, "on": v_on, "list": None, "box": None}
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
        btn = ttk.Button(row, image=self._icon("chevron-down", MUTED), style="Link.TButton", command=lambda: self._lora_toggle(rec))
        btn.grid(row=0, column=2, padx=(2, 0))
        rec["btn"] = btn
        sp = ttk.Spinbox(row, textvariable=v_str, from_=0.0, to=1.5, increment=0.05, width=4)     # 5 -> 3 (user 28.11.: "ca. 1/3"), then 15 % wider again: 4 (45 -> 51 px)
        sp.grid(row=0, column=3, padx=4)
        rec["spin"] = sp
        try:      # numbers only, comma or point (user 28.10.); the arrows and Up/Down step from the typed value
            sp.configure(validate="key", validatecommand=(sp.register(number_typed_ok), "%d", "%S", "%P"))
        except (AttributeError, tk.TclError):
            pass
        for ev in ("<FocusOut>", "<Return>", "<Up>", "<Down>", "<ButtonPress-1>"):
            sp.bind(ev, lambda e, r=rec: self._lora_strength_text(r), add="+")
        rm = ttk.Button(row, image=self._icon("remove", MUTED, px=round(ICON_PX * 0.85)), style="Link.TButton", command=lambda: self._remove_lora_row(rec))   # 85 % of the usual icon (user 29.11.)
        rm.grid(row=0, column=4)
        # typing opens a list under the row that narrows with every key; a click (or Down, Enter) takes the entry
        ent.bind("<KeyRelease>", lambda e: self._lora_key(rec, e))
        ent.bind("<Down>", lambda e: self._lora_focus_list(rec))
        ent.bind("<Escape>", lambda e: (self._lora_hide(rec), "break")[1])
        Tooltip(rm, "Remove this LoRA")
        Tooltip(btn, "Show all LoRAs")
        # hovering shows the LoRA's full name, which the narrow box cuts off (user 27.11.); an empty box keeps the hint
        tip = rec["tip"] = Tooltip(ent, "")
        def name_tip(*_a, t=tip, v=v_name):
            t.text = v.get().strip() or LORA_SEARCH_TIP
        v_name.trace_add("write", name_tip)
        name_tip()
        self.lora_rows.append(rec)
        self._lora_on_changed(rec)
        self.b_addlora.configure(state="normal" if len(self.lora_rows) < self.LORA_MAX else "disabled")

    def _lora_on_changed(self, rec: dict):
        """The row's tick: unticked, its name, list button and strength are grey (the tick and the × stay usable)."""
        on = bool(rec["on"].get())
        if not on:
            self._lora_hide(rec)
        for k in ("entry", "btn", "spin"):
            try:
                rec[k].configure(state="normal" if on else "disabled")
            except (KeyError, tk.TclError):
                pass
        if hasattr(self, "_adv_dots"):
            self._adv_dots(later=True)      # the blue "changed" dot of Custom LoRAs

    def _lora_key(self, rec: dict, e):
        if getattr(e, "keysym", "") in ("Return", "Escape", "Tab", "Up", "Down", "Left", "Right", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        self._lora_show(rec, rec["name"].get())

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
                self._lora_hide(rec)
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
            rec["name"].set(lb.get(sel[0]))
        self._lora_hide(rec)
        rec["entry"].focus_set()

    def _lora_hide(self, rec: dict):
        box = rec.get("box")
        if box is not None:
            box.destroy()
            rec["box"] = rec["list"] = None
            if self._sized:
                self._fit_height()

    def _lora_outside(self, e):
        """A click anywhere but in a LoRA row or its list closes the lists."""
        for rec in list(self.lora_rows):
            if rec.get("box") is None:
                continue
            w = str(e.widget)
            if w.startswith(str(rec["box"])) or w in (str(rec["entry"]), str(rec["btn"])):
                continue
            self._lora_hide(rec)

    def _remove_lora_row(self, rec: dict):
        if rec in self.lora_rows:
            self.lora_rows.remove(rec)
            self._lora_hide(rec)
            rec["frame"].destroy()
            if not self.lora_rows:
                # Tk keeps the height of a frame whose last packed child is gone: the empty line stayed. A new
                # height makes it shrink (1 px, nothing visible).
                self.f_xl_rows.configure(height=1)
        self.b_addlora.configure(state="normal")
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

    def _lora_follow_model(self):
        """The model changed: the rows shown go to the list of the model before, the new model's list is shown."""
        key = self.v_model.get()
        if key == getattr(self, "_lora_model", key):
            return
        if self._lora_model is not None:
            self._lora_by_model[self._lora_model] = self._lora_saved()
        self._lora_model = key
        self._set_loras(self._lora_by_model.get(key, []))

    def _lora_lists(self) -> dict:
        """What the window state keeps: {model: rows} for every model with at least one LoRA, the rows shown included."""
        if getattr(self, "_lora_model", None) is not None:
            self._lora_by_model[self._lora_model] = self._lora_saved()
        return {k: v for k, v in getattr(self, "_lora_by_model", {}).items() if v}

    def _set_loras(self, items):
        for r in list(self.lora_rows):
            self._remove_lora_row(r)
        for item in (items or [])[: self.LORA_MAX]:
            n, st = item[0], item[1]
            self._add_lora_row(str(n), float(st), on=bool(item[2]) if len(item) > 2 else True)

    def _on_lora_str(self, _value=None):
        self.lbl_lora_str.configure(text=f"{float(self.v_lora_str.get()):.2f}")

    def _opts_in_advanced(self) -> bool:
        """The switch box sits in the Advanced settings for Flux 3 Upscale (SeedVR2), every function of Qwen Image 2.1 (Turbo LoRA) and
        Flux 2 Upscale / Refine (Ultra real LoRA) (user 6.11.); the other workflows keep it under the prompt."""
        m = self._model()
        return bool(m is not None and (m.key == "qwen" or (m.key == "flux3" and self.v_mode.get() == "upscale")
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
