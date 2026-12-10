"""Custom model in the main window (CM4, user 4.12.: the SDXL model of SX5 became "Custom model", its key stays "sdxl";
docs/plan/custom-model.md). What follows says "checkpoint" for any model file it runs: an SD 1.5, SDXL, SD 3.5, Flux 1,
Chroma or Anima file; the list offers only the files that run (choice A, 4.12.), Clip skip and Prediction only for SD 1.5
and SDXL. Since SX5 (user 30.11.; the gear window part is in ui_settings.py):

* the checkpoint list under the function and model chips, in the look of the Edit list: the checkpoints of the SDXL entry in
  the gear window that are found and not hidden (sdxl.visible); a pick is remembered (sdxl.set_chosen) and a run uses it;
* the negative prompt under the prompt, with "Negative prompt" in the empty field; only for SDXL; it opens and closes like
  the Advanced settings, its height is dragged like the prompt's, and it is kept per checkpoint as typed, without "Save
  settings" (user 3.12.); what the old model Anima kept moves to its file (CM5, sdxl.take_over_anima, _anima_loras_to);
* a checkpoint name too long for the chip ends in "…"; the tooltip names it in full (user 3.12.);
* Clip skip and Prediction in the Advanced settings, only for SDXL (start -1 and auto);
* every checkpoint has its own custom LoRAs (the LoRA list follows the checkpoint) and its own "Save settings" (choice 3B):
  the saved values of a checkpoint replace the start values, Clip skip and Prediction included;
* the start values of a checkpoint are its value preset (SX8, picked in the gear window, else PxC's suggestion,
  sdxl.start_values): what a start and Load defaults give, the saved values go on top.

``SdxlMixin`` stands before RefSlotsMixin in App's bases: it wraps ``_on_mode_ui`` after the Edit list has set its gaps.
"""
from __future__ import annotations

from . import sdxl, workflows
from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from .manifest import ANY_CHECKPOINT

SDXL_KEY = ANY_CHECKPOINT[0]                 # "sdxl"
NEG_PLACEHOLDER = "Negative prompt"          # grey in the empty negative field (user 30.11.)
NEG_TIP = ("Show or hide the negative prompt: what the picture should not show. Each model file keeps its own, as you "
           "type it. Used only at a CFG above 1.")        # proposal (CM4)
CHIP_TIP = ("The model file Your models uses. Add, hide or remove files in the settings (gear), page Your models.")     # proposal (CM4)
ELLIPSIS = "…"
CLIP_SKIP_TIP = ("Clip skip: -1 is off. -1 and -2 give the same picture for SDXL (it reads the second-to-last layer anyway); "
                 "lower values leave out more layers. Saved per checkpoint with Save settings.")      # user 3.12.; G23 "-1 is off"
CLIP_SKIP_OFF_TEXT = "off"                   # grey beside Clip skip at -1 (G23, user 3.12.)
PREDICTION_TIP = ("auto: ComfyUI reads it from the checkpoint. v-prediction: for a v-prediction checkpoint whose file does not "
                  "say so (grey pictures with auto). Saved per checkpoint with Save settings.")
HIRES_TEXT = "Hires fix"
HIRES_TIP = ("Draws small first, then again larger with more detail. Slower. Starts at the model's own size nearest the "
             "shape of your canvas (SDXL e.g. 1216×832), then 1.5 or 2 times that, not the canvas size. The result opens "
             "as a new document.")   # user 9.12., fixed text
# the way the first picture is made larger (user 9.12.: 4x-UltraSharp as the start, Lanczos to choose)
HIRES_METHOD_LABELS = {"model": "4x-UltraSharp", "pixel": "Lanczos"}
HIRES_METHOD_TIP = ("4x-UltraSharp: an upscale model makes the first picture larger, sharper in the second pass. Lanczos: "
                    "plain resizing, softer. Uses 4x-UltraSharpV2.safetensors (folder upscale_models).")      # user 9.12., fixed text
HIRES_MODEL_MISSING = "file missing: Lanczos"     # grey beside the box while 4x-UltraSharpV2 is not there (user 9.12., fixed text)
HIRES_DENOISE_TIP = ("How much the second, larger pass may change the picture: low keeps it, high adds more new detail.")   # proposal
NO_CHECKPOINT = "No model file"              # the chip when none is offered (CM4, proposal)


def hires_label(factor: float) -> str:
    """1.5 -> "1.5×", 2.0 -> "2×"."""
    return f"{float(factor):g}×"


def hires_method(value) -> str:
    """ "model" or "pixel" from a key or a label ("4x-UltraSharp", "Lanczos"); anything else: the start value."""
    v = str(value)
    for key, label in HIRES_METHOD_LABELS.items():
        if v in (key, label):
            return key
    return sdxl.HIRES_START["hires_method"]


def hires_factor(value) -> float:
    """A factor of workflows.HIRES_FACTORS from a label or number ("2×", 2, "1.5"); anything else: the start value."""
    try:
        v = float(str(value).replace("×", "").replace("x", "").strip())
    except ValueError:
        return float(sdxl.HIRES_START["hires_factor"])
    return v if v in workflows.HIRES_FACTORS else float(sdxl.HIRES_START["hires_factor"])


class SdxlMixin:
    # ---------- which model ----------

    def _sdxl_on(self) -> bool:
        return self.v_model.get() == SDXL_KEY

    def _neg_on(self) -> bool:
        """The negative field is shown: Custom model (per model file) and a model variant that takes one (Z-Image Base,
        user 9.12.); since CM5 no other model has one."""
        return self._sdxl_on() or self._neg_variant() is not None

    def _neg_variant(self):
        """The running model variant that takes a negative prompt (variants.Variant.negative), else None."""
        if self._sdxl_on() or not hasattr(self, "_variant"):
            return None
        try:
            v = self._variant()
        except Exception:      # noqa: BLE001  no inventory yet
            return None
        return v if v is not None and v.negative else None

    def _anima_loras_to(self, name: str):
        """CM5: the custom LoRAs of the old model Anima become the LoRA list of its file (once; a list the file has already
        stays)."""
        by = getattr(self, "_lora_by_model", None)
        if not name or not isinstance(by, dict) or sdxl.OLD_ANIMA not in by:
            return
        rows = by.pop(sdxl.OLD_ANIMA)
        key = f"{SDXL_KEY}|{name}"
        if rows and not by.get(key):
            by[key] = rows
            if getattr(self, "_lora_model", None) == key:
                self._set_loras(rows)

    def _sdxl_list(self) -> list[str]:
        """The model files that run (inventory.sdxl_checkpoints, CM4)."""
        inv = getattr(self, "inv", None)
        return inv.sdxl_checkpoints() if inv is not None else []

    def _sdxl_chosen(self) -> str:
        return sdxl.chosen(self._sdxl_list())

    # ---------- the widgets (made the first time SDXL is chosen) ----------

    def _sdxl_ensure(self):
        if getattr(self, "f_sdxl", None) is not None:
            return
        from .popmenu import PopMenu
        from .refslots import EDTAB_PADX
        self.f_sdxl = ttk.Frame(self.sep_prompt.master)
        self.b_sdxl = ttk.Button(self.f_sdxl, style="Pick.TButton", command=self._sdxl_menu)
        self.b_sdxl.pack(fill="x", padx=EDTAB_PADX)
        self.b_sdxl.bind("<Configure>", lambda e: self._sdxl_show(), add="+")
        self.tt_sdxl = Tooltip(self.b_sdxl, CHIP_TIP)
        self.m_sdxl = PopMenu(self.root, scale=getattr(self, "ui", 1.0), checks=False, chosen_fg=PICK_CHOSEN, font_size=10)
        self.v_sdxl = tk.StringVar(value="")
        self._neg_ensure()

    def _neg_ensure(self):
        """The placeholder, the key bindings and the tooltip of the negative field (Custom model, the first time)."""
        if getattr(self, "_neg_ph", None) is not None:
            return
        # the placeholder of the negative field, as the prompt's (gui_prompt._build_prompt_placeholder)
        t = self.t_neg
        self._neg_ph = tk.Label(t, text=NEG_PLACEHOLDER, fg=DISABLED, bg=PANEL, bd=0, padx=0, pady=0, font=t.cget("font"),
                                cursor="xterm", justify="left", anchor="nw")
        self._neg_ph.bind("<Button-1>", lambda e: (t.focus_set(), "break")[1])
        t.bind("<FocusIn>", lambda e: self._neg_placeholder(focused=True), add="+")
        for ev in ("<FocusOut>", "<KeyRelease>"):
            t.bind(ev, lambda e: self._neg_placeholder(), add="+")
        t.bind("<KeyRelease>", lambda e: self._neg_store(), add="+")      # kept per checkpoint as typed (user 3.12.)
        for ev in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            t.bind(ev, lambda e: idle(t, self._neg_store), add="+")
        self.tt_neg = Tooltip(self.btn_neg, NEG_TIP)
        self._neg_poll()

    def _sdxl_adv_ensure(self):
        """Clip skip and Prediction: one row of the Advanced settings (adv_body row 8, between the switch box and the LoRAs)."""
        if getattr(self, "f_sdxl_adv", None) is not None:
            return
        f = self.f_sdxl_adv = ttk.Frame(self.adv_body)
        f.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        f.columnconfigure((1, 3), weight=1)
        lb = self._adv_anchor["clip_skip"] = ttk.Label(f, text="Clip skip", style="Muted.TLabel")
        lb.grid(row=0, column=0, sticky="w")
        hold = ttk.Frame(f)
        hold.grid(row=0, column=1, sticky="w", padx=6)
        self.w_clip_skip = self._spin(hold, self.v_clip_skip, -24, -1, 1, 4)
        self.w_clip_skip.pack(side="left")
        # -1 is off (no CLIPSetLastLayer): grey "off" beside the box (G23, user 3.12.)
        self.l_clip_off = ttk.Label(hold, text="", style="Muted.TLabel", foreground=DISABLED)
        self.l_clip_off.pack(side="left", padx=(6, 0))
        self.v_clip_skip.trace_add("write", lambda *_: self._clip_off_show())
        self._clip_off_show()
        lp = self._adv_anchor["prediction"] = ttk.Label(f, text="Prediction", style="Muted.TLabel")
        lp.grid(row=0, column=2, sticky="w")
        self.cb_prediction = ttk.Combobox(f, textvariable=self.v_prediction, values=list(workflows.SDXL_PREDICTIONS),
                                          state="readonly", width=12)
        self.cb_prediction.grid(row=0, column=3, sticky="ew", padx=(6, 0))
        for w in (lb, self.w_clip_skip, self.l_clip_off):
            Tooltip(w, CLIP_SKIP_TIP)
        for w in (lp, self.cb_prediction):
            Tooltip(w, PREDICTION_TIP)
        # the Hires fix (user 9.12.): the tick and its factor on the left, its denoise on the right
        hold = self.f_hires = ttk.Frame(f)
        hold.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.cb_hires =ttk.Checkbutton(hold, text=HIRES_TEXT, variable=self.v_hires, command=self._hires_show)
        self.cb_hires.pack(side="left")
        self.cb_hires_factor = ttk.Combobox(hold, textvariable=self.v_hires_factor, values=[hires_label(x) for x in
                                            workflows.HIRES_FACTORS], state="readonly", width=5)
        self.cb_hires_factor.pack(side="left", padx=(6, 0))
        self.cb_hires_method = ttk.Combobox(hold, textvariable=self.v_hires_method, values=list(HIRES_METHOD_LABELS.values()),
                                            state="readonly", width=13)
        self.cb_hires_method.pack(side="left", padx=(6, 0))
        self.l_hires_missing = ttk.Label(hold, text="", style="Muted.TLabel", foreground=DISABLED)
        self.l_hires_missing.pack(side="left", padx=(6, 0))
        self.v_hires_method.trace_add("write", lambda *_: self._hires_show())
        ld = self.l_hires_denoise = self._adv_anchor["hires_denoise"] = ttk.Label(f, text="Denoise", style="Muted.TLabel")
        ld.grid(row=1, column=2, sticky="w", pady=(6, 0))
        self.w_hires_denoise = self._spin(f, self.v_hires_denoise, 0.05, 1.0, 0.05, 5)
        self.w_hires_denoise.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=(6, 0))
        for w in (self.cb_hires, self.cb_hires_factor):
            Tooltip(w, HIRES_TIP)
        for w in (self.cb_hires_method, self.l_hires_missing):
            Tooltip(w, HIRES_METHOD_TIP)
        for w in (ld, self.w_hires_denoise):
            Tooltip(w, HIRES_DENOISE_TIP)
        self._hires_show()
        f.grid_remove()

    def _hires_show(self):
        """Factor, way and denoise can be changed only while the Hires fix is ticked; "file missing" beside the way while
        4x-UltraSharp is chosen and its file is not there (the run then uses Lanczos)."""
        on = bool(self.v_hires.get())
        boxes = (getattr(self, "cb_hires_factor", None), getattr(self, "cb_hires_method", None))
        for w in (*boxes, getattr(self, "w_hires_denoise", None)):
            if w is None:
                continue
            try:
                w.configure(state=("readonly" if w in boxes else "normal") if on else "disabled")
            except tk.TclError:
                pass
        lb = getattr(self, "l_hires_missing", None)
        if lb is not None:
            missing = hires_method(self.v_hires_method.get()) == "model" and not self._hires_model_there()
            try:
                lb.configure(text=HIRES_MODEL_MISSING if missing else "")
            except tk.TclError:
                pass

    def _hires_model_there(self) -> bool:
        """4x-UltraSharpV2 is in ComfyUI's list (no inventory yet: assumed there, the run checks again)."""
        inv = getattr(self, "inv", None)
        return inv is None or inv.has(workflows.HIRES_MODEL)

    def _clip_off_show(self):
        """ "off" beside Clip skip while it is -1 (or a value that counts as -1), else nothing."""
        lb = getattr(self, "l_clip_off", None)
        if lb is None:
            return
        try:
            off = workflows.clip_skip_value(self.v_clip_skip.get()) == workflows.CLIP_SKIP_OFF
        except (tk.TclError, ValueError):
            off = False
        try:
            lb.configure(text=CLIP_SKIP_OFF_TEXT if off else "")
        except tk.TclError:
            pass

    @property
    def v_clip_skip(self):
        v = self.__dict__.get("_v_clip_skip")
        if v is None:
            v = self._v_clip_skip = tk.IntVar(value=sdxl.START["clip_skip"])
        return v

    @property
    def v_prediction(self):
        v = self.__dict__.get("_v_prediction")
        if v is None:
            v = self._v_prediction = tk.StringVar(value=sdxl.START["prediction"])
        return v

    @property
    def v_hires(self):
        v = self.__dict__.get("_v_hires")
        if v is None:
            v = self._v_hires = tk.BooleanVar(value=sdxl.HIRES_START["hires"])
        return v

    @property
    def v_hires_factor(self):
        v = self.__dict__.get("_v_hires_factor")
        if v is None:
            v = self._v_hires_factor = tk.StringVar(value=hires_label(sdxl.HIRES_START["hires_factor"]))
        return v

    @property
    def v_hires_method(self):
        v = self.__dict__.get("_v_hires_method")
        if v is None:
            v = self._v_hires_method = tk.StringVar(value=HIRES_METHOD_LABELS[sdxl.HIRES_START["hires_method"]])
        return v

    @property
    def v_hires_denoise(self):
        v = self.__dict__.get("_v_hires_denoise")
        if v is None:
            v = self._v_hires_denoise = tk.DoubleVar(value=sdxl.HIRES_START["hires_denoise"])
        return v

    # ---------- show / hide ----------

    def _on_mode_ui(self):
        super()._on_mode_ui()
        self._sdxl_pick_update()

    def _sdxl_pick_update(self):
        """Model or checkpoints changed: the checkpoint chip, the negative field and the two Advanced rows come with SDXL and
        go without it; a checkpoint other than the one whose settings are loaded (picked, hidden, removed, or found only
        now) loads its settings and LoRAs."""
        on = self._sdxl_on()
        if not hasattr(self, "adv_body") or not hasattr(self, "t_neg"):
            return
        if not on:
            if getattr(self, "f_sdxl", None) is not None:
                self.f_sdxl.pack_forget()
                self.f_sdxl_adv.grid_remove()
            self._sdxl_loaded = None           # back to SDXL: its checkpoint's settings are loaded again
            nv = self._neg_variant()
            if nv is not None:                 # Z-Image Base: the negative field, kept for its file (user 9.12.)
                self._neg_ensure()
                if getattr(self, "_neg_for", None) != nv.file:
                    self._neg_store()
                    self._neg_load(nv.file)
                self._update_negative_box()
                self._neg_placeholder()
                if hasattr(self, "f_i2i"):
                    self._sync_start_denoise()
                return
            if getattr(self, "_neg_for", None) is not None:
                self._neg_for = None           # its negative is kept (sdxl.negative) and comes back with its model
                self.t_neg.delete("1.0", "end")     # the other models take no negative prompt (user 2.11.)
            self._update_negative_box()
            return
        self._sdxl_ensure()
        self._sdxl_adv_ensure()
        name = self._sdxl_chosen()
        self.v_sdxl.set(name)
        if hasattr(self, "_lora_by_model"):
            self._lora_follow_model()      # the LoRA list of this checkpoint
        if getattr(self, "_sdxl_loaded", None) != name and not getattr(self, "_booting", False) \
                and not getattr(self, "_sdxl_loading", False):
            self._sdxl_reload()
        if getattr(self, "_neg_for", None) != name:
            self._neg_load(name)
        self._sdxl_show()
        self.f_sdxl.pack(fill="x", padx=10, before=self.sep_prompt)
        if hasattr(self, "f_i2i"):
            self._sync_start_denoise()      # Your models: Denoise above the negative prompt (user 9.12.)
        self._sdxl_gaps()
        if hasattr(self, "f_native"):
            self._update_native_row()      # SD 1.5 / SDXL: no size row, the other families keep it (user 9.12.)
        if self._custom_clip_rows():
            self.f_sdxl_adv.grid()
        else:
            self.f_sdxl_adv.grid_remove()
        for w in (self.f_hires, self.l_hires_denoise, self.w_hires_denoise):     # SDXL only (user 9.12.)
            w.grid() if self._hires_allowed() else w.grid_remove()
        self._update_negative_box()
        self._neg_placeholder()

    def _custom_clip_rows(self) -> bool:
        """Clip skip and Prediction belong to SD 1.5 and SDXL files (CM4): their graphs have CLIPSetLastLayer and
        ModelSamplingDiscrete; the other families have neither."""
        from . import custom_model
        name = self._sdxl_chosen()
        return bool(name) and sdxl.family(name, self._sdxl_models_dir_known()) in (custom_model.SD15, custom_model.SDXL)

    def _hires_allowed(self) -> bool:
        """The Hires fix belongs to SDXL files only, not SD 1.5 (user 9.12.: "lassen wir hiresfix für sd 1.5 weg")."""
        from . import custom_model
        name = self._sdxl_chosen()
        return bool(name) and sdxl.family(name, self._sdxl_models_dir_known()) == custom_model.SDXL

    def _sdxl_gaps(self):
        """The gaps of the Edit list (refslots._edtab_gaps): above and below the chip as wide as between the two chips."""
        from . import spacing
        g = int(self._px(PICK_GAP))
        across = spacing.scale(g - g // 2) + spacing.scale(g // 2)
        try:
            self.f_sdxl.pack_configure(pady=(spacing.Keep(max(0, across - spacing.scale(2))), spacing.Keep(max(0, across - 2))))
            self.sep_prompt.pack_configure(pady=(0, 0))
        except tk.TclError:
            pass

    def _custom_experimental(self, name: str) -> bool:
        """The chosen file's family or preset is not tested with PxC (the flask, user 4.12.)."""
        from . import custom_model
        inv = getattr(self, "inv", None)
        if not name or inv is None or not hasattr(inv, "custom_info"):
            return False
        try:
            fam = inv.custom_info(name)[1].family
            key = sdxl.preset(name, self._sdxl_models_dir_known())[0]
        except Exception:      # noqa: BLE001  an inventory that cannot read the file: no sign
            return False
        return custom_model.is_experimental(fam, key)

    def _sdxl_show(self):
        b = getattr(self, "b_sdxl", None)
        if b is None:
            return
        offered = sdxl.visible(self._sdxl_list())
        name = self.v_sdxl.get()
        label = sdxl.display_name(name) if name else NO_CHECKPOINT
        tt = getattr(self, "tt_sdxl", None)
        if tt is not None:     # the whole name on hover, also when the chip shows it cut (user 3.12.)
            from . import custom_model
            exp = f"\n\n{custom_model.EXPERIMENTAL_TIP}" if self._custom_experimental(name) else ""
            tt.text = f"{label}{exp}\n\n{CHIP_TIP}" if name else CHIP_TIP
        try:
            room = self._sdxl_room(b)
            if room is not None and self._pick_measure(label) > room:
                text = self._pick_text(self._sdxl_cut(label, room), room)
            else:
                text = self._pick_text(label, self._pick_room(b, [sdxl.display_name(n) for n in offered] or [label]))
            if str(b.cget("text")) != text:
                b.configure(text=text)
        except Exception:      # noqa: BLE001  the stubbed Tk of the tests
            pass

    def _sdxl_room(self, b) -> int | None:
        """Pixels the chip has for its text at its drawn width (None: not drawn yet)."""
        try:
            w = int(b.winfo_width())
            if w <= 1:
                return None
            frame = int(b.winfo_reqwidth()) - self._pick_measure(str(b.cget("text")))
            return max(0, w - frame - self._pick_measure(PICK_ARROW) - self._px(3))
        except (AttributeError, TypeError, ValueError, tk.TclError):
            return None

    def _sdxl_cut(self, label: str, room: int) -> str:
        """`label` cut at the end with "…" so that it fits into `room` pixels."""
        measure = self._pick_measure
        n = len(label)
        while n > 1 and measure(label[:n].rstrip() + ELLIPSIS) > room:
            n -= 1
        return label[:n].rstrip() + ELLIPSIS

    def _sdxl_menu(self):
        """The chip was clicked: the checkpoints offered, the chosen one light blue (as the Edit list)."""
        menu = self.m_sdxl
        menu.delete(0, "end")
        for n in sdxl.visible(self._sdxl_list()):
            menu.add_radiobutton(label=sdxl.display_name(n), value=n, variable=self.v_sdxl, command=lambda k=n: self._sdxl_pick(k))
        self._menu_below(menu, self.b_sdxl)

    def _flask_photo(self):
        """The flask as a Tk image for the menu (a menu takes no ttk image spec); made once."""
        img = getattr(self, "_flask_img", None)
        if img is None:
            from . import icons
            from .gui_theme import ICON_PX
            # 85 % of its former 80 % of a button icon (user 8.12.): 14 px at 100 %, everywhere (one image for all places)
            img = self._flask_img = icons.photo(self.root, "flask", FG, self._px(round(ICON_PX * 0.68)))
        return img

    def _sdxl_pick(self, name: str):
        self._neg_store()                  # what was typed for the last checkpoint stays with it
        sdxl.set_chosen(name)
        self._sdxl_pick_update()

    def _sdxl_reload(self):
        """The settings of the chosen checkpoint: its start values and what was saved for it (Save settings); the prompt, the
        seed and the number of variants stay (as at a start, gui_modes._start_fresh)."""
        self._sdxl_loading = True
        try:
            t = self.t_prompt
            text = t.get("1.0", "end").strip()
            seed, variants = self.v_seed.get(), self.v_variants.get()
            status = self.v_status.get()
            self._reset_settings()
            if text and str(t.cget("state")) != "disabled":
                t.delete("1.0", "end")
                t.insert("1.0", text)
            self.v_seed.set(seed)
            self.v_variants.set(variants)
            self.v_status.set(status)
        finally:
            self._sdxl_loading = False

    # ---------- the negative field ----------

    def _update_negative_box(self):
        if not self._neg_on():
            super()._update_negative_box()
            return
        before = (self.btn_neg.winfo_manager(), self.neg_body.winfo_manager())
        if not before[0]:
            # the head row as "Advanced settings": a chevron and the name, opened or closed (user 3.12.)
            self.btn_neg.configure(style="Adv.Link.TButton")
            self.btn_neg.pack(anchor="w", padx=10, pady=(6, 0))
        self._show_negative()
        if (self.btn_neg.winfo_manager(), self.neg_body.winfo_manager()) != before and getattr(self, "_sized", False):
            self._fit_height()

    def _show_negative(self):
        super()._show_negative()
        if self._neg_on() and self.v_neg_open.get():
            self.neg_body.pack(fill="x", padx=10, pady=(4, 0))
            self._neg_placeholder()

    def _neg_placeholder(self, focused: bool | None = None):
        ph = getattr(self, "_neg_ph", None)
        if ph is None:
            return
        t = self.t_neg
        try:
            if focused is None:
                focused = self.root.focus_get() is t
        except (KeyError, tk.TclError):
            focused = False
        want = not focused and not t.get("1.0", "end").strip()
        if want and not ph.winfo_manager():
            ph.place(x=0, y=0)
        elif not want and ph.winfo_manager():
            ph.place_forget()

    def _neg_load(self, name: str):
        """The negative prompt kept for this checkpoint into the field."""
        t = self.t_neg
        t.delete("1.0", "end")
        text = self._neg_kept(name)
        if text:
            t.insert("1.0", text)
        self._neg_for = name
        self._neg_placeholder()

    @staticmethod
    def _neg_kept(name: str) -> str:
        return sdxl.negative(name) if name else ""

    def _neg_store(self):
        """The field's text is kept for the checkpoint it belongs to (only while it is shown and nothing loads)."""
        name = getattr(self, "_neg_for", None)
        if not name or not self._neg_on() or getattr(self, "_sdxl_loading", False):
            return
        try:
            sdxl.set_negative(name, self.t_neg.get("1.0", "end").strip())
        except tk.TclError:
            pass

    def _neg_poll(self):
        """Text set by the program (history) fires no key event: look again now and then, and keep it."""
        self._neg_placeholder()
        self._neg_store()
        try:
            self.root.after(300, self._neg_poll)
        except Exception:      # noqa: BLE001
            pass

    # ---------- settings: per checkpoint ----------

    def _lora_list_key(self) -> str:
        """The LoRA list of SDXL belongs to the checkpoint (user 30.11.: "LoRAs je Checkpoint eine eigene Liste")."""
        key = super()._lora_list_key()
        return f"{key}|{self._sdxl_chosen()}" if key == SDXL_KEY else key

    def _saved_page(self, model: str, mode: str) -> dict:
        if model != SDXL_KEY:
            return super()._saved_page(model, mode)
        name = self._sdxl_chosen()
        self._sdxl_loaded = name
        return sdxl.saved_settings(name) if name else {}

    def _page_preset(self, model: str, mode: str) -> dict:
        """SDXL: the preset of the chosen checkpoint gives its start values (SX8, user 3.12.); Load defaults comes back to
        them, the saved settings go on top."""
        if model != SDXL_KEY:
            return super()._page_preset(model, mode)
        name = self._sdxl_chosen()
        self._sdxl_loaded = name
        return sdxl.start_values(name, self._sdxl_models_dir_known())

    def _sdxl_models_dir_known(self):
        """The models folder the inventory reads checkpoint headers in (None: network mode or not known yet)."""
        inv = getattr(self, "inv", None)
        return getattr(inv, "models_dir", None) if inv is not None else None

    def _sdxl_run_values(self) -> dict:
        """Clip skip and Prediction as the Advanced rows show them (a broken box: the start value)."""
        try:
            skip = workflows.clip_skip_value(self.v_clip_skip.get())
        except (tk.TclError, ValueError):
            skip = sdxl.START["clip_skip"]
        pred = str(self.v_prediction.get())
        return {"clip_skip": skip, "prediction": pred if pred in workflows.SDXL_PREDICTIONS else sdxl.START["prediction"],
                **self._hires_values()}

    def _hires_values(self) -> dict:
        """The Hires fix as the Advanced row shows it (a broken box: its start value)."""
        try:
            den = round(max(0.05, min(1.0, float(self.v_hires_denoise.get()))), 2)
        except (tk.TclError, ValueError):
            den = sdxl.HIRES_START["hires_denoise"]
        method = hires_method(self.v_hires_method.get())     # as chosen (saved so); the run falls back to Lanczos
        return {"hires": bool(self.v_hires.get()), "hires_factor": hires_factor(self.v_hires_factor.get()),
                "hires_method": method, "hires_denoise": den}

    def _collect(self) -> dict:
        return {**super()._collect(), **self._sdxl_run_values()}

    def _apply_settings(self, s: dict) -> list[str]:
        if "clip_skip" in s:
            self.v_clip_skip.set(workflows.clip_skip_value(s["clip_skip"]))
        if s.get("prediction") in workflows.SDXL_PREDICTIONS:
            self.v_prediction.set(s["prediction"])
        if "hires" in s:
            self.v_hires.set(bool(s["hires"]))
        if "hires_factor" in s:
            self.v_hires_factor.set(hires_label(hires_factor(s["hires_factor"])))
        if "hires_method" in s:
            self.v_hires_method.set(HIRES_METHOD_LABELS[hires_method(s["hires_method"])])
        if "hires_denoise" in s:
            try:
                self.v_hires_denoise.set(round(max(0.05, min(1.0, float(s["hires_denoise"]))), 2))
            except (TypeError, ValueError):
                pass
        self._hires_show()
        return super()._apply_settings(s)

    def _reset_settings(self):
        self.v_clip_skip.set(sdxl.START["clip_skip"])      # first: the saved values of the checkpoint go on top in super()
        self.v_prediction.set(sdxl.START["prediction"])
        self.v_hires.set(sdxl.HIRES_START["hires"])
        self.v_hires_factor.set(hires_label(sdxl.HIRES_START["hires_factor"]))
        self.v_hires_method.set(HIRES_METHOD_LABELS[sdxl.HIRES_START["hires_method"]])
        self.v_hires_denoise.set(sdxl.HIRES_START["hires_denoise"])
        self._hires_show()
        super()._reset_settings()
        name = getattr(self, "_neg_for", None)
        if name and self._neg_on():        # the negative is no setting: a reset or Load defaults leaves it (user 3.12.)
            self._neg_load(name)

    def save_settings(self):
        """SDXL: "Save settings" belongs to the checkpoint (choice 3B), with Clip skip and Prediction (the negative prompt is
        kept as typed, _neg_store)."""
        if not self._sdxl_on():
            return super().save_settings()
        name = self._sdxl_chosen()
        if not name:
            self._status("Choose a model file first.", error=True)
            return
        try:
            now = {k: v for k, v in self._collect().items() if k not in PAGE_NOT_SAVED}
            std = self._page_standard()
        except (tk.TclError, ValueError, TypeError) as e:
            self._status(f"Could not save the settings: {e}", error=True)
            return
        changed = {k: v for k, v in now.items() if std.get(k) != v}
        sdxl.set_saved_settings(name, changed or None)
        self._adv_baseline()
        page = f"Your models · {sdxl.display_name(name)}"
        self._status(f"Saved {len(changed)} changed setting{'s' if len(changed) != 1 else ''} for {page}." if changed
                     else f"Nothing differs from the PxC standard settings of {page}: nothing saved.")

    def reset_settings(self, factory: bool = False):
        if factory and self._sdxl_on() and self._sdxl_chosen():      # Load defaults: this checkpoint's saved settings go
            sdxl.set_saved_settings(self._sdxl_chosen(), None)
        super().reset_settings(factory)
