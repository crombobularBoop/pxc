"""Model tabs, modes, workflow choice, stages and the controls that depend on them. (moved out of gui.py unchanged; see PLAN.md, phase 0)."""
from __future__ import annotations

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from .gui_theme import ICON_PX  # noqa: E402  (the head chips' list, 20.11.)
from .workflows import lora_subgraph as workflows_lora_subgraph, stage_subgraph as workflows_stage_subgraph
from .workflows import writer_samples as workflows_writer_samples
from .workflows import cfg_fixed as workflows_cfg_fixed
from .workflows import IDEOGRAM_PRESETS
from . import variants


TURBO_BASE_KEYS = ("steps", "cfg", "sampler", "scheduler")      # what the Turbo switch sets (_turbo_baseline)


class ModeMixin:
    def _switch_context(self, mode: str):
        """Keep each mode's own Context value: store the old one, show the new one's."""
        try:
            self._ctx[self._ctx_mode] = float(self.v_context.get())
        except tk.TclError:
            pass
        if mode != self._ctx_mode:
            self.v_context.set(self._ctx.get(mode, self._ctx_default))
            self._ctx_mode = mode

    def _on_mode_ui(self):
        mode = self.v_mode.get()
        self._switch_context(mode)
        if mode in SCALE_MODES:
            self._scale_mode = mode
        self.v_fn.set(self._fn_key())
        self._sync_fac()
        if mode == "upscale":        # Upscale: the factor row; Refine Image has one prompt per model and no row (user 24.11.)
            up = True
            for w in (self.lbl_fac, self.f_fac):
                w.grid() if up else w.grid_remove()
            for w in (self.lbl_refine, self.f_refine):
                w.grid_remove() if up else w.grid()
            self.f_scale.pack(fill="x", padx=10, pady=4, after=self._below_prompt())   # under the LLM row, above the LoRA
        else:
            self.f_scale.pack_forget()
        if self._gen_wanted():       # MiniMax: the size row and "Downsize to canvas" instead of "Use canvas size up to"
            self.f_gen.pack(fill="x", padx=10, pady=4, after=self._below_prompt())
        else:
            self.f_gen.pack_forget()
        if mode in SCALE_MODES:              # also Fibo Refine, which runs as Edit (user 28.10.)
            self._pack_post(self.f_detail)
        else:
            self.f_detail.pack_forget()
        self._update_native_row()
        self.w_denoise.configure(state="disabled" if mode in T2I_MODES or self._ignores_mask() else "normal")   # an editor always runs at 1.0
        self._sync_start_denoise()
        self._update_layout_row()
        expand = mode == "outpaint"        # Expand image: the plugin's own defaults, none of the finishing options
        if self._run_mode() in ("txt2img", "edit") + SCALE_MODES or expand:    # nothing to blend into / a new document / the whole picture: no layer mask
            self.f_lm.pack_forget()
        else:
            self._pack_post(self.f_lm)                 # the last row of the finishing options
        self._show_enhance_box(self._llm_row_wanted())
        self._update_prompt_hint()
        self._sync_prompt_field(mode)
        self._update_feather_state()
        self._update_availability()
        if self._sized:
            self._fit_height()

    def _update_factor_buttons(self):
        """The factors need a model with Upscale and stay within its largest factor (Fibo: 3x since 10.11.)."""
        mm = self._model()
        for key, rb in getattr(self, "rb_scale", {}).items():
            rb.configure(state="normal" if (mm is None or self._custom_workflow() or self._factor_ok(mm, key)) else "disabled")
        for rb in getattr(self, "rb_refine", {}).values():
            rb.configure(state="normal" if (mm is None or "refine" in mm.modes or self._custom_workflow()) else "disabled")

    @staticmethod
    def _factor_ok(model, key: str) -> bool:
        """The factor button `key` ("x 1.5") is offered for `model`: it has Upscale and the factor is within its largest one."""
        spec = model.modes.get("upscale") if model else None
        if spec is None:
            return False
        try:
            return not spec.max_scale or float(str(key).lstrip("xX ").strip()) <= spec.max_scale + 1e-9
        except ValueError:
            return True

    def _sync_fac(self):
        """One choice over both rows: while Refine runs, its button is lit ("r:<label>"), else the factor in v_scale."""
        if self.v_mode.get() == "refine":
            labels = list(getattr(self, "rb_refine", {}))
            want = "r:" + (self._rpick if self._rpick in labels else (labels[0] if labels else "Default"))
        else:
            want = self.v_scale.get()
        if self.v_fac.get() != want:
            self.v_fac.set(want)

    def _fn_key(self) -> str:
        """The function button that is lit: Fill, Edit (its tabs) or none (the mode's own button, v_mode). Multi Image Edit
        with the BBOX tick (Insert reference until FR4, 7.12.) still lights Fill."""
        mode = self.v_mode.get()
        m = self._model()
        if mode == "inpaint" or (mode == "multi_edit" and m is not None and m.bbox
                                 and getattr(self, "v_bbox", None) is not None and self.v_bbox.get()):
            return "inpaint"
        return "edit" if mode in EDIT_MODES else ""

    def _on_fill_fn(self):
        """The Fill button was clicked: Fill Selection (no tabs since FR4, 7.12.; a reference image goes in its own slot)."""
        self.v_mode.set("inpaint")
        if getattr(self, "v_bbox", None) is not None:
            self.v_bbox.set(False)
        self._on_mode()

    def _on_edit_fn(self):
        """The Edit button was clicked: it always opens on the tab "Edit image" (user 7.11.); the other two tabs are under the prompt."""
        self.v_mode.set("edit")
        if getattr(self, "v_bbox", None) is not None:
            self.v_bbox.set(False)
        self._on_mode()

    def _on_factor(self):
        """A factor button runs Upscale, a Refine button runs Refine (two inner modes behind one function, PLAN.md 2). The
        switch takes the other mode's start settings (steps, Turbo, stages), then the chosen factor goes back in. A Refine
        button also puts its prompt in (the whole field, like the switches did), except when it only switches from Upscale
        to the first button: then the usual rule applies (your own text stays)."""
        pick = self.v_fac.get()
        mode = "refine" if pick.startswith("r:") else "upscale"
        was = self.v_mode.get()
        if mode == "upscale":
            self.v_scale.set(pick)
        else:
            self._rpick = pick[2:]
        if mode != self.v_mode.get():
            self.v_mode.set(mode)
            self._on_mode()
            if mode == "upscale":
                self.v_scale.set(pick)      # the mode's start settings put 1.5x back
        if mode == "refine":
            spec = self._model().modes.get("refine") if self._model() else None
            texts = {lb: text for lb, text, _ in (spec.prompts if spec else ())}
            if self._rpick in texts and (was == "refine" or self._rpick != next(iter(texts))):
                self._insert_prompt(texts[self._rpick])
        self._sync_fac()
        self._on_scale_pick()

    def _gen_wanted(self) -> bool:
        """The model's mode draws a chosen area (gen_mp in its start settings: MiniMax Text to image, PLAN 2.0b) and its
        own workflow is chosen: the size row and "Downsize to canvas" are shown and sent."""
        m = self._model()
        spec = m.modes.get(self.v_mode.get()) if m else None
        return bool(spec and "gen_mp" in spec.settings and self.v_workflow.get() == spec.workflow)

    def _native_wanted(self) -> bool:
        """"Original size" applies to every function that sends a re-scaled picture to the model: not to Upscale and
        Refine, which always work at full size (Fibo Refine runs as Edit, but is the function Refine: also full size).
        Not for Flux 3 either (NO_NATIVE_MODELS, user 13.11.), except its Text to image, Expand and Fill (to test, 8.12.)."""
        if self.v_model.get() in NO_NATIVE_MODELS and self.v_mode.get() not in NATIVE_KEEP_MODES:
            return False
        if self.v_model.get() == "sdxl" and self._run_mode() == "txt2img" and getattr(self, "_custom_clip_rows", lambda: False)():
            return False    # SD 1.5 and SDXL draw at their trained sizes (pc_sizes, workflows.snap_size): the row would do nothing (user 9.12.)
        return self._run_mode() not in SCALE_MODES and self.v_mode.get() not in SCALE_MODES

    def _update_native_row(self):
        """Show the "Use canvas size up to" / "Original size" row only where it does something."""
        self._update_native_text()
        if self._native_wanted() and not self._gen_wanted() and self.v_mode.get() != "outpaint":    # Expand: fixed cap, no row (user 13.11.)
            self._pack_post(self.f_native)
        else:
            self.f_native.pack_forget()

    def _native_max(self) -> float:
        """The top of the "up to" box for the chosen model and function on this GPU (NATIVE_MAX_BY_VRAM)."""
        return native_max_mp(self.v_model.get(), self._run_mode(), getattr(self, "_vram_gb", None))

    def _update_native_max(self):
        """Set the box's top; a value above it comes down to it (Qwen below 20 GB: 4 MP, user 8.12. late)."""
        top = self._native_max()
        try:
            self.w_native_mp.configure(to=top)
            if float(self.v_native_mp.get()) > top:
                self.v_native_mp.set(top)
        except (AttributeError, tk.TclError, ValueError):
            pass

    def _update_native_text(self):
        """Text to image works on the whole canvas, so the switch says "Canvas size"; the other functions work on the
        area around the selection ("Original size"). Same switch and value either way (user 4.11.)."""
        t2i = self._run_mode() == "txt2img"
        sel = False
        if t2i:         # no switch: Text to image always uses the canvas size, only the limit can be set
            self.cb_native.pack_forget()
            self.lbl_canvas.pack(side="left", before=self.w_native_mp)
        else:
            self.lbl_canvas.pack_forget()
            sel = self.v_mode.get() in NATIVE_SEL_MODES      # Fill and Remove send the area around the selection (user 8.12.)
            self.cb_native.configure(text=NATIVE_LABEL_SEL if sel else NATIVE_LABEL)
            self.cb_native.pack(side="left", before=self.w_native_mp)
        tip = NATIVE_TIP_CANVAS + NATIVE_TIP_END if t2i else NATIVE_TIP_SEL if sel else NATIVE_TIP   # the short canvas tip has its own VRAM words (user 29.11.)
        for tt in self.tt_native:
            tt.text = tip + (NATIVE_TIP_EXPERIMENTAL if t2i else "")
        self._update_native_max()   # the switch tips start with their warning (user 8.12. late)

    def _native_mp(self) -> float:
        if self.v_mode.get() == "outpaint":      # fixed cap of Expand: a saved value (My settings, old state) is ignored
            return expand_mp(self.v_model.get())
        try:
            return min(self._native_max(), max(1.0, float(self.v_native_mp.get())))
        except (tk.TclError, ValueError):
            return NATIVE_MP

    def _on_native(self):
        """The switch changed: the megapixel box is only usable while it is on."""
        try:
            self.w_native_mp.configure(state="normal" if (self.v_native.get() or self._run_mode() == "txt2img") else "disabled")
        except (AttributeError, tk.TclError):
            pass

    def _run_mode(self) -> str:
        """The mode the bridge runs: the selected one, unless the model's mode says otherwise (Fibo Refine runs as Edit)."""
        mode = self.v_mode.get()
        m = self._model()
        spec = m.modes.get(mode) if m else None
        return (spec.run_as if spec and spec.run_as else mode)

    def _scale(self) -> float:
        try:
            return min(8.0, max(1.0, float(str(self.v_scale.get()).strip().lstrip("xX×").strip().replace(",", "."))))
        except ValueError:
            return 2.0

    def _model(self):
        return models.BY_KEY.get(self.v_model.get())

    def _seam_mode(self) -> str:
        """The seam correction for the chosen model: "on" or "off" (a workflow of your own: off)."""
        m = self._model()
        return m.seam if m else "off"

    def _custom_workflow(self) -> bool:
        """A workflow of your own is chosen (no model): every function is offered as it is."""
        return not self.v_model.get() and self.v_workflow.get() not in ("", BUILTIN)

    def _update_mode_radios(self):
        """The functions are always listed; "Image -> image" only for a workflow of your own. In the model list, a model that
        cannot do the chosen function is grey but clickable in its place (_update_model_chips), and so is a function the chosen model cannot do (_fn_dim). A function is greyed out when every
        model that can do it is hidden (right-click menu, gear window)."""
        hidden = cfgmod.hidden_tabs()
        order = []
        for key, _label in MODE_LABELS:
            item = self.rb_modes[key]
            item.shown = False
            if key == "img2img" and not self._custom_workflow():
                continue                   # no model uses it
            if key in ("multi_edit", "sketch", "scribble"):        # tabs of the Edit function (refslots.py), no entry of their own
                item.state = "normal"
                continue
            own = EDIT_MODES if key == "edit" else (key,)
            offered = self._custom_workflow() or any(any(k in x.modes for k in own) and x.key not in hidden for x in models.MODELS)
            item.state = "normal" if offered else "disabled"
            item.shown = True
            order.append(key)
        self._mode_order = order
        self._update_model_chips()

    def _update_model_chips(self):
        """A hidden model (right-click menu, gear window) leaves the model list; a model that cannot do the chosen function
        stays in its place, grey but clickable (user 20.11.)."""
        mode = self.v_mode.get()
        hidden = cfgmod.hidden_tabs()
        for m in models.MODELS:
            item = self.rb_tabs.get(m.key)
            if item is None:
                continue
            item.shown = m.key not in hidden
            ok = mode in m.modes or self._custom_workflow()
            # grey but clickable (user 20.11., A): a click takes the model and its last function
            item.state, item.dim = "normal", not ok
        self._show_picks()

    def _pick_mode_key(self) -> str:
        """The function the function chip shows: Edit for its tabs, Fill also for Insert reference, else the mode itself
        (Upscale and Refine are two functions again since 22.11.)."""
        mode = self.v_mode.get()
        try:
            key = self._fn_key()
        except (AttributeError, tk.TclError):      # the window is still being built
            key = ""
        return key or mode

    def _pick_measure(self, text: str) -> int:
        """Pixels of `text` in the chips' font (without a real Tk: its length)."""
        fnt = self.__dict__.get("_pick_font")
        if fnt is None:
            from tkinter import font as tkfont
            fnt = self._pick_font = tkfont.Font(root=self.root, font=font(10))
        try:
            return int(fnt.measure(text))
        except (AttributeError, TypeError, tk.TclError):
            return len(text)

    def _pick_width(self, labels) -> int:
        """Pixels of the longest of `labels`: the chip keeps this width whatever it shows (user 20.11.)."""
        return max((self._pick_measure(t) for t in labels), default=0)

    def _pick_room(self, button, labels) -> int:
        """Pixels the text of a head chip is filled up to: its longest entry, or more when the chip is wider (both chips share
        the width, user 20.11.), so the arrow sits at the chip's right edge."""
        want = self._pick_width(labels)
        try:
            w, req = int(button.winfo_width()), int(button.winfo_reqwidth())
            frame = req - self._pick_measure(str(button.cget("text")))      # padding, border and symbol: what is not text
        except (AttributeError, TypeError, tk.TclError):
            return want
        if w <= 1:                                  # not drawn yet
            return want
        return max(want, w - frame - self._pick_measure(PICK_ARROW) - self._px(3))

    def _pick_text(self, text: str, width: int) -> str:
        """`text`, filled up with thin spaces to `width` pixels, then the arrow: so the arrow sits at the same place for every
        entry and the chip does not change its width."""
        fill = " " if self._pick_measure(" ") > 0 else " "
        return self._pick_fill(text, width, fill) + PICK_ARROW

    def _pick_fill(self, text: str, width: int, fill: str) -> str:
        """`text` plus as many `fill` characters as fit into `width` pixels (at most 400). The count is worked out from the
        widths first and then checked with a measure or two each way, instead of one measure per character (tempo plan P3,
        24.11.: up to 400 measures per chip). The result is the same as adding one character at a time."""
        measure = self._pick_measure
        one = measure(fill)
        n = max(0, min(400, (width - measure(text)) // one)) if one > 0 else 0
        while n > 0 and measure(text + fill * n) > width:              # never past `width`: the chip must not grow
            n -= 1
        while n < 400 and measure(text + fill * (n + 1)) <= width:
            n += 1
        return text + fill * n

    def _show_picks(self):
        """The two chips in the head show the chosen function (with its symbol) and the chosen model."""
        b_mode, b_model = getattr(self, "b_mode", None), getattr(self, "b_model", None)
        if b_mode is None or b_model is None:
            return
        try:
            key = self._pick_mode_key()
            item = self.rb_modes.get(key)
            texts = [x.text for k, x in self.rb_modes.items() if k not in ("multi_edit", "sketch", "scribble")]
            pic = self._function_icon(key)
            mode_text = self._pick_text(item.text if item else key, self._pick_room(b_mode, texts))
            if str(b_mode.cget("text")) != mode_text or str(b_mode.cget("image")) != str(pic[0]):
                b_mode.configure(text=mode_text, image=pic)
            m = self._model()
            names = [MODEL_PICK_EMPTY] + [x.text for x in self.rb_tabs.values()]
            label = self._model_label() or MODEL_PICK_EMPTY      # with Turbo / Base for Z-Image (user 9.12.)
            model_text = self._pick_text(label, self._pick_room(b_model, names + [label]))
            state = "normal" if any(x.shown for x in self.rb_tabs.values()) else "disabled"
            if str(b_model.cget("text")) != model_text or str(b_model.cget("state")) != state:
                b_model.configure(text=model_text, state=state)
        except tk.TclError:
            pass
        self._show_adv_context()

    # ---------- Advanced settings: whose values, what changed (user 20.11., A, B and C) ----------

    ADV_FN = FN_NAMES       # as the picker names them (user 25.11.)

    def _show_adv_context(self):
        """The head row of the Advanced settings names the function and model its values belong to ("Fill · Qwen Image 2.1",
        function first, user 22.11.; only the function when the row is too narrow)."""
        lbl = getattr(self, "lbl_adv_ctx", None)
        if lbl is None:
            return
        m, mode = self._model(), self.v_mode.get()
        fn = self.ADV_FN.get(mode, mode)
        # too narrow for the whole model name: it is cut with "…" ("Remove Selection · Fibo 2.0 Edit T…", user 25.11.); only
        # the function when not even a few letters of it fit
        texts = ([f"{fn} · {m.label}"] + [f"{fn} · {m.label[:k].rstrip()}…" for k in range(len(m.label) - 1, 2, -1)] + [fn]
                 if m is not None else [""])
        try:
            from tkinter import font as tkfont
            fnt = tkfont.Font(root=self.root, font=ttk.Style().lookup("Muted.TLabel", "font") or None)
            room = int(self.f_adv_head.winfo_width()) - int(self.btn_adv.winfo_reqwidth()) - self._px(16)
            text = next((t for t in texts if room <= self._px(20) or fnt.measure(t) <= room), texts[-1])
            if str(lbl.cget("text")) != text:
                lbl.configure(text=text)
        except (AttributeError, TypeError, ValueError, tk.TclError):
            pass

    def _adv_values(self) -> dict:
        """What the Advanced settings hold, by name (compared with the startup values for the blue dots)."""
        def g(v):
            try:
                x = v.get()
            except (tk.TclError, ValueError):
                return None
            return round(float(x), 4) if isinstance(x, float) else x
        out = {k: g(v) for k, v in (("steps", self.v_steps), ("cfg", self.v_cfg), ("seed", self.v_seed), ("sampler", self.v_sampler),
                                     ("scheduler", self.v_scheduler), ("turbo", self.v_turbo), ("lora_str", self.v_lora_str),
                                     ("detail", self.v_detail), ("context", self.v_context), ("feather", self.v_feather),
                                     ("lmask", self.v_lmask), ("native", self.v_native),
                                     ("native_mp", self.v_native_mp))}
        for i, v in enumerate(self.stage_vars):
            out[f"stage{i}"], out[f"sstr{i}"] = g(v), g(self.v_sstr[i])
        return out          # no LoRAs: they are not page settings, each model keeps its own list (user 27.11.)

    def _adv_baseline(self, later: bool = True):
        """The startup values of this model and function, taken right after they were set (a switch, Reset, the start)."""
        if later:
            job = getattr(self, "_adv_base_job", None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
            self._adv_base_job = self.root.after_idle(lambda: self._adv_baseline(False))
            return
        self._adv_base_job = None
        self._adv_base = self._adv_values()
        if not getattr(self, "_adv_watching", False):       # any change of a value redraws the dots
            self._adv_watching = True
            for v in [self.v_steps, self.v_cfg, self.v_seed, self.v_sampler, self.v_scheduler, self.v_turbo, self.v_lora_str,
                      self.v_detail, self.v_context, self.v_feather, self.v_lmask, self.v_native,
                      self.v_native_mp, self.v_adv_open] + list(self.stage_vars) + list(self.v_sstr):
                v.trace_add("write", lambda *a: self._adv_dots(later=True))
            self.adv_body.bind("<Configure>", lambda e: self._adv_dots(later=True), add="+")
        self._adv_dots()

    def _adv_dots(self, later: bool = False):
        """A small blue dot left of every caption in the Advanced settings whose value differs from the startup value of this
        model and function (the "Reset" beside them in the head row was removed 25.11., user)."""
        if later:
            if getattr(self, "_adv_dot_job", None) is None:
                self._adv_dot_job = self.root.after_idle(self._adv_dots)
            return
        self._adv_dot_job = None
        base = getattr(self, "_adv_base", None)
        if base is None or not hasattr(self, "_adv_anchor"):
            return

        def belongs(w):          # packed / gridded somewhere inside the Advanced settings
            n = 0
            while w is not None and n < 12:
                if w is self.adv_body:
                    return True
                mgr = w.winfo_manager()
                if not mgr:
                    return False
                info = {"pack": w.pack_info, "grid": w.grid_info, "place": w.place_info}.get(mgr, dict)()
                w = self.root.nametowidget(str(info["in"])) if info.get("in") else None
                n += 1
            return False
        now = self._adv_values()
        changed = {k for k, v in now.items() if v != base.get(k)}
        a = self._adv_anchor
        anchors = {k: [a[k]] for k in ("steps", "cfg", "seed", "sampler", "scheduler", "detail", "context", "feather",
                                         "lmask")}
        anchors["turbo"] = anchors["lora_str"] = [self.cb_turbo]
        anchors["native"] = anchors["native_mp"] = [self.cb_native, self.lbl_canvas]
        for i in range(len(self.stage_vars)):
            anchors[f"stage{i}"] = anchors[f"sstr{i}"] = [self.stage_adv_cbs[i], self.stage_cbs[i]]
        dots = self.__dict__.setdefault("_dot_w", {})
        want = set()
        try:
            for k in changed:
                for w in anchors.get(k, []):
                    if w.winfo_manager() and belongs(w):
                        want.add(w)
                        break
            for w in want:
                d = dots.get(w)
                if d is None:          # a small blue circle in the gap left of the caption (the window's 10 px edge)
                    size = max(5, self._px(4))
                    try:
                        bg = ttk.Style().lookup("TFrame", "background") or BG
                    except tk.TclError:
                        bg = BG
                    d = dots[w] = tk.Canvas(self.f_body, width=size, height=size, highlightthickness=0, bd=0, bg=bg)
                    d.create_oval(0, 0, size - 1, size - 1, fill=ACCENT_TEXT, outline=ACCENT_TEXT)
                    Tooltip(d, "Changed: differs from the startup settings of this model and function.")
                if not d.winfo_manager():
                    d.place(in_=w, x=-max(2, self._px(1.5)), rely=0.5, anchor="e")
                d.tk.call("raise", d._w)      # (Canvas.lift raises canvas items, not the widget)
            for w, d in dots.items():
                if w not in want and d.winfo_manager():
                    d.place_forget()
        except tk.TclError:
            pass

    def _menu_below(self, menu, widget):
        """The list under its chip, as wide as the chip at least (rows filled edge to edge), its entries starting where the
        chip's symbol / text starts (user 20.11.: the symbols in line with the chip's symbol)."""
        # the chip's symbol (or text) starts after its padding and border: half of what is not symbol and text; the list has a
        # 1 px border and scales its padding itself
        try:
            pic = widget.cget("image")          # the function chip: a state list (light, "selected", white, ...)
            pic = pic[0] if isinstance(pic, (tuple, list)) and pic else str(pic).split()[0] if str(pic).strip() else ""
            pic_w = int(self.root.tk.call("image", "width", str(pic))) if pic else 0
            off = (int(widget.winfo_reqwidth()) - pic_w - self._pick_measure(str(widget.cget("text")))) / 2
            # the list's symbols are 90 % of the chip's and centred in their square like it: their drawn edge sits further in
            # never closer to the edge than the chip's own padding (G57, Mac VM 9.12.: the measured offset came out near 0
            # there and the model names touched the list's left edge; on Windows it is above this)
            menu.pad_x = max(float(PICK_PAD_X), (off - 1) / (menu.scale or 1) + ICON_PX * (1 - PICK_ICON) / 2 * (1 if pic_w else 0))
        except (AttributeError, TypeError, ValueError, tk.TclError):
            menu.pad_x = PICK_PAD_X
        try:        # exactly as wide as the chip, wider only when an entry needs it (user 21.11.)
            menu.min_width = int(widget.winfo_width())
        except (AttributeError, TypeError, ValueError, tk.TclError):
            menu.min_width = 0
        try:
            menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())
        except tk.TclError:
            pass

    def _mode_menu(self):
        """The function chip was clicked: the list of the functions, the chosen one light blue (not bold), each with its symbol
        (90 % of the chip's, user 20.11.)."""
        menu = self.m_mode
        menu.delete(0, "end")
        self.v_pick_mode.set(self._pick_mode_key())
        for key in self._mode_order:
            item = self.rb_modes[key]
            pics = self._function_icon(key, size=PICK_ICON, gap=False)   # (light, "selected", white, "disabled", grey)
            off = item.state == "disabled"
            dim = not off and self._fn_dim(key)      # the chosen model cannot do it: grey, a click switches the model (user 20.11.)
            menu.add_radiobutton(label=item.text, value=key, variable=self.v_pick_mode, state=item.state,
                                 icon=pics[4] if (off or dim) else pics[0], icon_hot=None if off else pics[2],
                                 fg=DISABLED if dim else None, command=lambda k=key: self._pick_mode(k))
        self._menu_below(menu, self.b_mode)

    def _fn_dim(self, key: str) -> bool:
        """A function entry the chosen model cannot do (user 20.11., A): grey in the list but clickable; the click takes the
        model last used for the function (_on_mode). Not with a workflow of your own or before a model is chosen."""
        m = self._model()
        if m is None or self._custom_workflow():
            return False
        own = EDIT_MODES if key == "edit" else (key,)
        return not any(k in m.modes for k in own)

    def _pick_mode(self, key: str):
        """A function was chosen in the list: what a click on its button did."""
        before = self.v_mode.get()
        if key == "edit":
            self._on_edit_fn()
        elif key == "inpaint":
            self._on_fill_fn()
        else:
            self.v_mode.set(key)
            self._on_mode()
        self._choice_follow_mode(before)      # Fill / Remove start at ×3 (user 5.12.)

    def _model_menu(self):
        """The model chip was clicked: the models that are not hidden, alphabetical, Your models at the end behind a thin line
        (user 8.12.); greyed out when they cannot do the chosen function, red when their files are missing (as the chips were)."""
        menu = self.m_model
        menu.delete(0, "end")
        listed = 0
        for m in models.PICK_ORDER:
            item = self.rb_tabs.get(m.key)
            if item is None or not item.shown:
                continue
            if m.key == "sdxl" and listed:
                menu.add_separator()
            listed += 1
            kw = {"image": self._flask_photo(), "compound": "right"} if m.key == "sdxl" else {}      # G36: the flask only here
            menu.add_radiobutton(label=self._menu_model_label(m, item.text), value=m.key, variable=self.v_model, state=item.state,
                                 fg=NA_RED if item.missing else DISABLED if item.dim else None, command=self._on_model, **kw)
        self._menu_below(menu, self.b_model)

    def _menu_model_label(self, m, text: str) -> str:
        """The name in the model list: a model with a word for its weights says which ones run, like the chip ("Z-Image
        Turbo" / "Z-Image Base" after the file in Model Links, user 9.12.); only the settings say the label alone."""
        if not m.chip_word or text != m.label:
            return text
        word = m.chip_word
        found = getattr(getattr(self, "inv", None), "found", None)
        if found is not None:
            for wf in m.workflows():
                try:
                    graphs = [load_template(w) for w in resolve(self.workflows_dir / wf)]
                except (OSError, ValueError, KeyError):
                    continue
                v = next((v for v in (variants.in_use(g, found) for g in graphs) if v is not None), None)
                if v is not None:
                    word = v.chip_word or word
                    break
        return f"{m.label} {word}"

    def _chip_menu(self, key: str, event):
        """Right-click on a model chip (L3, user 29.10.): hide the model (it comes back in the gear window, tab "Models").
        The favourite was removed 12.11.; saving and loading the settings went to the bottom of the Advanced settings
        ("Save settings", "Load defaults", user 25.11.)."""
        m = models.BY_KEY.get(key)
        if m is None:
            return
        menu = self.m_chip
        menu.delete(0, "end")
        menu.add_command(label="Hide this model", command=lambda: self._set_model_hidden(key, True))
        menu.tk_popup(event.x_root, event.y_root)

    def save_settings(self):
        """"Save settings" (bottom of the Advanced settings, user 25.11.): what differs from the PxC standard settings of this
        model and function becomes their start settings; every time the page opens they come back. Only what was changed is
        kept (a later PxC standard value reaches every value you left alone); never the prompt, the seed, the variants or the
        reference images (PAGE_NOT_SAVED; the slots are not settings). Nothing changed: the saved settings are forgotten."""
        key, mode = self.v_model.get(), self.v_mode.get()
        m = models.BY_KEY.get(key)
        if m is None or mode not in m.modes:
            self._status("Choose a model for this function first.", error=True)
            return
        try:
            now = {k: v for k, v in self._collect().items() if k not in PAGE_NOT_SAVED}
            std = self._page_standard()
        except (tk.TclError, ValueError, TypeError) as e:
            self._status(f"Could not save the settings: {e}", error=True)
            return
        changed = {k: v for k, v in now.items() if std.get(k) != v}
        cfgmod.set_saved_page(key, mode, changed or None)
        self._adv_baseline()               # the saved values are the start values now: no blue dots
        page = f"{FN_NAMES.get(mode, mode)} · {m.label}"
        self._status(f"Saved {len(changed)} changed setting{'s' if len(changed) != 1 else ''} for {page}." if changed
                     else f"Nothing differs from the PxC standard settings of {page}: nothing saved.")

    def _saved_page(self, model: str, mode: str) -> dict:
        """What "Save settings" kept for this model and function (SDXL: for its checkpoint, gui_sdxl.py)."""
        return cfgmod.saved_page(model, mode)

    def _page_preset(self, model: str, mode: str) -> dict:
        """Start values of this page that come before the saved ones and stay with Load defaults ({}; SDXL: the preset of
        its checkpoint, gui_sdxl.py)."""
        return {}

    def _page_standard(self) -> dict:
        """The PxC standard settings of this page as _collect has them: loaded for a moment without the saved ones, then the
        window is put back exactly as it was (values, prompt, negative, BBOX, the Refine pick, the status line)."""
        cur = self._collect()
        t = self.t_prompt
        keep = {"prompt": t.get("1.0", "end-1c"), "kept": getattr(self, "_prompt_kept", ""), "neg": self.t_neg.get("1.0", "end-1c"),
                "status": self.v_status.get(), "written": getattr(self, "_written_for", ""), "rpick": getattr(self, "_rpick", ""),
                "fac": self.v_fac.get(), "cmp": (self.v_cmp_res.get(), self.v_cmp_ctx.get()),
                "sketch": self.v_sketch.get() if getattr(self, "v_sketch", None) is not None else None,
                "bbox": bool(self.v_bbox.get()) if getattr(self, "v_bbox", None) is not None else None}
        undo = t.cget("undo")
        t.configure(undo=False)            # the prompt's Ctrl+Z history does not see the round trip
        self._factory = True
        try:
            self._reset_settings()
            return self._collect()
        finally:
            self._factory = False
            try:
                self._apply_settings({k: v for k, v in cur.items() if k not in ("prompt", "negative")})
                if keep["sketch"] is not None:
                    self.v_sketch.set(keep["sketch"])
                state = str(t.cget("state"))
                t.configure(state="normal")
                t.delete("1.0", "end")
                t.insert("1.0", keep["prompt"])
                t.configure(state=state)
                self._prompt_kept = keep["kept"]
                self.t_neg.delete("1.0", "end")
                self.t_neg.insert("1.0", keep["neg"])
                self._written_for, self._rpick = keep["written"], keep["rpick"]
                self.v_fac.set(keep["fac"])
                self.v_cmp_res.set(keep["cmp"][0])
                self.v_cmp_ctx.set(keep["cmp"][1])
                if keep["bbox"] is not None and bool(self.v_bbox.get()) != keep["bbox"]:
                    self.v_bbox.set(keep["bbox"])
                    self._refs_bbox_changed()
                self._update_prompt_hint()
                self.v_status.set(keep["status"])
            finally:
                t.configure(undo=undo)

    def _set_model_hidden(self, key: str, hidden: bool):
        """Hide or show a model chip. Hiding the chosen model chooses another one for the function (_model_for_mode), else
        the first model still shown; with every model hidden, none is chosen."""
        cfgmod.set_tab_hidden(key, hidden)
        if hidden and self.v_model.get() == key:
            shown = [m.key for m in models.MODELS if m.key not in cfgmod.hidden_tabs()]
            new = self._model_for_mode(self.v_mode.get()) or (shown[0] if shown else "")
            self.v_model.set(new)
            if new:
                self._on_model()
            else:
                self.v_workflow.set(BUILTIN)
                if hasattr(self, "_apply_start_state"):
                    self._apply_start_state()
        self._update_mode_radios()
        self._fit_height()

    def _model_for_mode(self, mode: str) -> str:
        """The model a function opens with when the chosen one cannot do it: the one last used for the function, else the first in the fixed order of the tabs.
        Hidden models are left out; a model whose files are missing comes last."""
        hidden = cfgmod.hidden_tabs()
        usable = [m.key for m in models.MODELS if mode in m.modes and m.key not in hidden]
        if not usable:
            return ""
        last = self.__dict__.setdefault("_mode_model", dict(self.state.get("model_by_mode") or {})).get(mode)
        ok = getattr(self, "_model_usable", lambda key, mode: True)
        for key in [k for k in (last,) if k in usable] + usable:
            if ok(key, mode):
                return key
        return usable[0]

    def _remember_model_for_mode(self):
        key, mode = self.v_model.get(), self.v_mode.get()
        if key and not getattr(self, "_booting", False):
            m = models.BY_KEY.get(key)
            if m is not None and mode not in m.modes and not self._custom_workflow():
                return          # a grey model clicked: it is not the model of this function (it was taken as one before, 20.11.)
            mm = self.__dict__.setdefault("_mode_model", dict(self.state.get("model_by_mode") or {}))
            mm[mode] = key
            if m is not None:      # and the function last used with the model (a grey model's click, 20.11.)
                self.__dict__.setdefault("_model_mode", dict(self.state.get("mode_by_model") or {}))[key] = mode

    def _on_model(self):
        """A model was clicked: keep the function when the model has it, else its first one; start with the model's settings."""
        m = self._model()
        if m is None:
            return
        self._written_for = ""
        self._remember_model_for_mode()
        self._reset_detail()
        if (self.v_mode.get() == "multi_edit" and getattr(self, "v_bbox", None) is not None and self.v_bbox.get()
                and not m.bbox and "inpaint" in m.modes):
            self.v_bbox.set(False)               # Insert reference is a tab of Fill: a model without it stays on Fill
            self.v_mode.set("inpaint")
        if self.v_mode.get() in ("multi_edit", "sketch", "scribble") and self.v_mode.get() not in m.modes and "edit" in m.modes:
            self.v_mode.set("edit")              # this model has no reference images (or no Sketch): plain Edit image
        if self.v_mode.get() not in m.modes:
            # the function last used with this model (user 20.11.), else its first
            last = self.__dict__.setdefault("_model_mode", dict(self.state.get("mode_by_model") or {})).get(m.key)
            self.v_mode.set(last if last in m.modes else next(iter(m.modes)))
        self._remember_model_for_mode()
        self._apply_model_mode(force=True)
        self._on_mode_ui()
        self._on_workflow()
        self._fit_height()

    def _apply_model_mode(self, force: bool = False):
        """The mode (or tab) changed: its workflow (unless you picked another one of this model under Advanced) and its
        starting settings. Settings you never touch stay what the model's mode defines."""
        m = self._model()
        if m is None or getattr(self, "_booting", False):
            return
        mode = self.v_mode.get()
        if mode not in m.modes:
            mode = next(iter(m.modes))
            self.v_mode.set(mode)
        spec = m.modes[mode]
        wf = self.v_workflow.get()
        keep = wf in m.workflows() and wf == spec.workflow
        s = dict(spec.settings)
        # a mode without a Context of its own starts at the function's default, not at what the tab before had
        # (Fibo Fill showed 0.4 after Qwen and 0.2 after Reset)
        s.setdefault("context", FILL_CONTEXT if mode == "inpaint" else self._ctx_default)
        s.setdefault("native", native_default(mode))   # "Original size" belongs to the function too: capped at 2 MP (user 4.11.); off for Fill and Remove (13.11.)
        s.setdefault("native_mp", native_mp_default(mode))
        s.setdefault("ref_native", REF_NATIVE_DEFAULT)   # Multi Image Edit: reference images in original size, each up to 2 MP; off at the start (13.11.)
        s.setdefault("ref_mp", REF_MP)
        s.setdefault("reroll_every", False)    # "Reroll every run" starts off on every page unless saved there (30.11.)
        if not keep:
            s["workflow"] = spec.workflow
        elif not force:
            s.pop("enhance", None)       # same workflow: the "Enhance my Prompt with LLM" checkbox keeps what you set (Expand ignores it)
            s.pop("reroll_every", None)  # ... and "Reroll every run" beside it
        preset = self._page_preset(m.key, mode)     # SDXL: its checkpoint's preset (SX8), also for Load defaults
        saved = {} if getattr(self, "_factory", False) else self._saved_page(m.key, mode)   # Shift + "Reset page": not the saved ones
        saved = {k: v for k, v in saved.items() if k != "loras"}    # an old save's LoRA rows: the model's own list wins (user 27.11.)
        saved = {**preset, **saved}                       # the saved settings win over the preset (SX8)
        s.update(saved)                                   # settings the user saved for this page (chip menu) replace the starting ones
        self._switch_context(mode)   # first: the context memory belongs to the mode, the defaults below overwrite its value
        self._apply_settings(s)
        own = {k: saved[k] for k in ("steps", "cfg", "sampler", "scheduler") if k in saved}
        if own:
            # the workflow's own steps / CFG / sampler / scheduler are read for the new workflow now, then the saved ones go on
            # top; read later (_on_workflow) they would overwrite the saved ones (PLAN 2.5, 4.11.: "saved steps did not come back")
            self._sync_sampler_fields()
            for k, var, conv in (("steps", self.v_steps, int), ("cfg", self.v_cfg, float),
                                 ("sampler", self.v_sampler, str), ("scheduler", self.v_scheduler, str)):
                if k in own:
                    try:
                        var.set(conv(own[k]))
                    except (tk.TclError, ValueError, TypeError):
                        pass
        t = self.t_prompt
        first = spec.prompts[0] if spec.prompts else None      # Flux 2 Refine: always starts on its "Default" prompt
        prev, self._prompt_mode = getattr(self, "_prompt_mode", None), mode
        changed = prev is not None and prev != mode
        v = getattr(self, "v_sketch", None)
        if mode == "scribble" and not changed and v is not None and v.get() == models.REF_SCRIBBLE_LABEL:
            if models.offers_ref_scribble(m):
                # a model change or Reset in Reference at scribble keeps the chip: its text, with the new model's tag (15.11.)
                first = (models.REF_SCRIBBLE_LABEL, models.ref_scribble_text(m.tag_style), "")
            else:
                v.set(models.SCRIBBLE_PROMPTS[0][0])     # Fibo has no tab with reference (user 15.11.): back to Scribble on photo
        if changed and getattr(self, "_prompt_layout_off", False) and mode != "layout":
            # coming from Layout to Image: the field takes typing again and keeps the prompt written in the Layout window
            self._prompt_layout_off = False
            t.configure(state="normal", fg=FG)
        if (changed and str(t.cget("state")) == "disabled" and not getattr(self, "_prompt_layout_off", False)
                and not (mode == "remove" and not spec.remove_text)):
            # coming from Remove object: its kept text is back in the field now, so the rules below see it as your text
            t.configure(state="normal")
            t.delete("1.0", "end")
            if getattr(self, "_prompt_kept", ""):
                t.insert("1.0", self._prompt_kept)
            self._prompt_kept = ""
        cur = t.get("1.0", "end").strip() if str(t.cget("state")) != "disabled" else ""
        # Remove with a named object (user 21.11.): picking it always empties the field, so "Name what to remove" shows;
        # your text waits aside like with Expand, and the object typed in Remove is dropped when you leave it
        blank = mode == "outpaint" or self._named_remove(mode, spec)
        if changed and self._named_remove(prev, m.modes.get(prev)):
            cur = ""
            self._replace_prompt("")
        # The stock text of a function (Upscale, Refine, Scribble on photo, the style of Sketch to image) always wins over
        # your own text (user 11.11.; until then your text stayed, user 3.11.). Your text waits aside and comes back with the
        # next function that has no stock text; Expand (no text) does the same. Ctrl+Z in the field brings it back too.
        stock = self._stock_prompt(mode, spec)
        prev_stock = changed and getattr(self, "_prompt_stock", False)
        self._prompt_stock = bool(stock)
        own = changed and cur and cur not in models.STOCK_PROMPTS and str(t.cget("state")) != "disabled"
        # the text of Sketch to image / Scribble on photo belongs to the scribble, edited or not: it waits aside and comes
        # back with its tab (user 10.11., P6)
        aside = self.__dict__.setdefault("_sketch_away", {})
        away = getattr(self, "_away_prompt", "")
        # the text of Multi image edit names the reference images: it waits aside too and comes back with Multi image edit
        # (user 23.11.: "changing from multi image to another mode shouldn't keep the text"; choice A)
        multi_back = changed and mode == "multi_edit" and bool(aside.get(mode))
        # to Multi image edit: its own text of this session, else an empty field (user 24.11. evening, "Letzter
        # Multi-Prompt"; the text of Scribble on photo had stayed); the text that was there waits aside as before
        to_multi = changed and mode == "multi_edit" and str(t.cget("state")) != "disabled"
        if to_multi:
            if own and prev in ("sketch", "scribble"):
                aside[prev] = cur
            elif own and not (prev_stock and away):
                self._away_prompt = cur
            if cur:
                self._replace_prompt("")
            cur = ""
        elif own and (prev == "multi_edit" or (prev in ("sketch", "scribble") and (stock or (blank and mode != "outpaint")
                                                                                or (prev_stock and away and mode != "outpaint")))):
            aside[prev] = cur
            cur = ""
        elif own and (stock or blank):
            if not (prev_stock and away):      # an edited stock text of the function before never pushes your own text out
                self._away_prompt = cur
            cur = ""
        elif own and prev_stock and away and mode != "outpaint":
            cur = ""                           # leaving a function with a stock text: your own text comes back (below)
        if first is not None and str(t.cget("state")) != "disabled" and (cur == "" or cur in models.STOCK_PROMPTS):
            self._replace_prompt(first[1])
            if mode == "refine":
                self._rpick = first[0]
            elif mode == "scribble":
                self._sketch_pick(first[0], insert=False)
        elif ((cur == "" or (cur in models.STOCK_PROMPTS and not (not changed and not stock and any(cur in d.values() for d in getattr(self, "_mode_styles", {}).values()))))
              and str(t.cget("state")) != "disabled"):   # an unedited stock text is replaced
            # (a style from the Styles menu counts as stock text for a function change, but a model change inside the same
            # function keeps it like typed text; the field shows what is sent, user 13.11.)
            new = spec.prompt_hint
            if not new and changed and not blank and not stock and not to_multi and getattr(self, "_away_prompt", ""):
                new, self._away_prompt = self._away_prompt, ""
            if t.get("1.0", "end").strip() != new:
                self._replace_prompt(new)
        back = aside.get(mode) if changed else None
        if back and str(t.cget("state")) != "disabled" and t.get("1.0", "end").strip() in ({""} | models.STOCK_PROMPTS):
            self._replace_prompt(back)
        if changed:
            aside.pop(mode, None)
        if mode == "sketch":
            self._sketch_style_fill()       # Sketch to image: the style chosen last, with what the sketch shows (plan B, 10.11.)
        if v is not None and (changed or mode != "scribble"):
            # a new tab starts on Text at scribble, unless its text that came back names the reference (15.11.)
            from . import refslots
            back_text = t.get("1.0", "end") if str(t.cget("state")) != "disabled" else ""
            ref = (mode == "scribble" and models.offers_ref_scribble(m)
                   and (any(k in back_text for k in models.OLD_REF_MARKS) or refslots.mentions_reference(back_text)))   # SUBJECT is in both (22.11.)
            v.set(models.REF_SCRIBBLE_LABEL if ref else models.SCRIBBLE_PROMPTS[0][0])
        self._update_mode_radios()
        self._update_prompt_choices()
        self._update_prompt_hint()
        self._adv_baseline()          # these are the startup values the blue dots compare with (user 20.11., C)

    @staticmethod
    def _named_remove(mode, spec) -> bool:
        """Remove where you name the object (Qwen, Flux 2, Flux 3, Fibo): the field takes the name, not your prompt."""
        return mode == "remove" and spec is not None and bool(spec.remove_text)

    def _replace_prompt(self, text: str):
        """Put `text` into the prompt field as ONE undo step: Ctrl+Z in the field brings the text before back (Tk's automatic
        separators would split delete + insert into two steps, the first leaving an empty field)."""
        t = self.t_prompt
        auto = t.cget("autoseparators")
        t.configure(autoseparators=False)
        try:
            t.edit_separator()
            t.delete("1.0", "end")
            if text:
                t.insert("1.0", text)
            t.edit_separator()
        finally:
            t.configure(autoseparators=auto)

    def _stock_prompt(self, mode: str, spec) -> str:
        """The stock text the field shows in `mode` ("" = none, your own text stays): the first ready-made prompt, the mode's
        prompt hint, or in Sketch to image the style chosen last (plan B, 10.11.)."""
        if spec is None:
            return ""
        if spec.prompts:
            return spec.prompts[0][1]
        if spec.prompt_hint:
            return spec.prompt_hint
        if mode == "sketch":
            name = cfgmod.get_setting(STYLE_KEY + "sketch", "")
            return getattr(self, "_mode_styles", {}).get("sketch", {}).get(name, "") if isinstance(name, str) else ""
        return ""

    def _sync_model(self):
        """The window was set from a preset / the saved state / the workflow list: show the tab that belongs to it."""
        wf = self.v_workflow.get()
        m = models.model_for_workflow(wf) if wf and wf != BUILTIN else None
        cur = self._model()
        if m is not None and (cur is None or wf not in cur.workflows()):
            self.v_model.set(m.key)
        elif m is None and wf and cur is not None and wf not in cur.workflows():
            self.v_model.set("")        # a workflow of your own: no tab, nothing restricted
        self._update_mode_radios()

    def _show_advanced(self):
        opened = bool(self.v_adv_open.get())
        self.btn_adv.configure(text="Advanced settings", compound="left",
                               image=self._icon("chevron-down" if opened else "chevron-right", MUTED))
        if opened:
            self.adv_body.pack(fill="x", pady=(4, 0))
        else:
            self.adv_body.pack_forget()
        pl = getattr(self, "f_pl_row", None)     # the progress row follows directly: a smaller gap under the closed row (user 25.11.)
        if pl is not None:
            pl.pack_configure(pady=(PL_GAP_OPEN if opened else PL_GAP_CLOSED, 0))

    def _toggle_advanced(self):
        self.v_adv_open.set(not self.v_adv_open.get())
        self._show_advanced()
        self._fit_height()
        if self.v_adv_open.get():
            self._scroll_into_view(self.f_adv)

    def _letter_key_ok(self, e=None) -> bool:
        """A single-letter key of the plugin window (A, C, L) acts: not typed into a field (there it is just a letter), not
        with Ctrl or Alt held, not while the window is minimised to its header."""
        from .gui_queuewin import TYPING
        try:
            w = self.root.focus_get()
            cls = w.winfo_class() if w is not None else ""
        except (tk.TclError, KeyError):
            cls = ""
        state = int(getattr(e, "state", 0) or 0)
        # Alt: 0x20000 on Windows (there 0x8 is NumLock), Mod1 0x8 on X11
        alt = 0x8 if str(self.root.tk.call("tk", "windowingsystem")) == "x11" else 0x20000
        return not (cls in TYPING or state & 0x4 or state & alt or getattr(self, "_minimized", False))

    LETTER_KEYS = (("q", "_queue_key"), ("a", "_adv_key"), ("c", "_cut_key"), ("l", "_layout_key"))

    def _bind_letter_keys(self, win) -> None:
        """Q, A, C and L in the window `win` as in the plugin window: the plugin window itself and every small window
        and the settings (G19, user 3.12.: "shortcuts für queue etc soll sich auch öffnen wenn ein anderes fenster von pxc
        im fokus liegt"). Typed into a field they stay letters (each handler checks the focus)."""
        for letter, name in self.LETTER_KEYS:
            fn = getattr(self, name, None)
            if fn is None:
                continue
            for key in (f"<KeyPress-{letter}>", f"<KeyPress-{letter.upper()}>"):
                try:
                    win.bind(key, fn, add="+")
                except (tk.TclError, AttributeError):
                    pass

    def _cut_key(self, e=None):
        """C opens the Cut out window (G11, user 2.12.: "das Cut out fenster soll sich mit C öffnen") and closes it when
        it is open (G18, user 3.12.: "C dasselbe bei cut out")."""
        if not self._letter_key_ok(e):
            return None
        if self._alive(getattr(self, "_pick_win", None)):
            self._pick_close()
        else:
            self.open_pick()
        return "break"

    def _layout_key(self, e=None):
        """L opens the Layout window while Layout to Image is the function (G11, user 2.12.: "das layoutfenster soll sich
        mit L öffnen, wenn layout to image aktiv ist") and closes it when it is open (G18, user 3.12.: "L soll layout
        nicht nur öffnen, sondern auch wieder schließen"); in other functions L does nothing."""
        if self.v_mode.get() != "layout" or not self._letter_key_ok(e):
            return None
        if self._alive(getattr(self, "_layout_win", None)):
            self._ly_close()
        else:
            self.open_layout()
        return "break"

    def _adv_key(self, e=None):
        """A opens and closes the Advanced settings (user 29.11.), like Q the queue: typed into a field it is just a letter;
        with Ctrl or Alt held, or while the window is minimised to its header, it does nothing."""
        from .gui_queuewin import TYPING
        try:
            w = self.root.focus_get()
            cls = w.winfo_class() if w is not None else ""
        except (tk.TclError, KeyError):
            cls = ""
        state = int(getattr(e, "state", 0) or 0)
        # Alt: 0x20000 on Windows (there 0x8 is NumLock), Mod1 0x8 on X11
        alt = 0x8 if str(self.root.tk.call("tk", "windowingsystem")) == "x11" else 0x20000
        if cls in TYPING or state & 0x4 or state & alt or getattr(self, "_minimized", False):
            return None
        self._toggle_advanced()
        return "break"

    def _scroll_into_view(self, w):
        """When the body scrolls (screen too small for the whole window), brings `w` into view: all of it, or its top
        when it is taller than the view (user 3.11.: Advanced settings opened under the status line, out of sight)."""
        cv = self.cv_body
        try:
            self.root.update_idletasks()
            body, view = self.f_body.winfo_height(), cv.winfo_height()
            y0 = w.winfo_rooty() - self.f_body.winfo_rooty()
            y1 = y0 + w.winfo_height()
            first = cv.yview()[0] * body
            if body <= view or (y0 >= first and y1 <= first + view):
                return
            cv.yview_moveto(max(0, y0 if y1 - y0 > view else y1 - view) / body)
        except (TypeError, ValueError, ZeroDivisionError, tk.TclError):
            pass

    def _reset_detail(self):
        """"Mix source image/new image" starts at 100 % (only the new image) whenever a function or tab is chosen."""
        if not getattr(self, "_booting", False):
            self.v_detail.set(1.0)
            self._on_detail()

    def _on_mode(self):
        """A function was clicked. When the chosen model cannot do it (or none is chosen yet), the function picks its model
        (_model_for_mode) and opens with that model's settings; otherwise the model stays."""
        m = self._model()
        mode = self.v_mode.get()
        self._written_for = ""              # another function: a loaded written prompt no longer counts (Sketch, user 10.11.)
        if not getattr(self, "_booting", False) and not self._custom_workflow() and (m is None or mode not in m.modes):
            key = self._model_for_mode(mode)
            if key:
                self.v_model.set(key)
                self._on_model()
                return
        self._remember_model_for_mode()
        self._reset_detail()
        if self.v_model.get():
            self._apply_model_mode()
        else:
            self._couple_workflow()
        self._on_mode_ui()
        self._on_workflow()
        self._mode_denoise()

    def _mode_denoise(self):
        """The Denoise a function starts with (after the workflow's own value was read)."""
        mode = self.v_mode.get()
        if mode in ("inpaint", "remove", "outpaint", "edit", "multi_edit") + T2I_MODES:
            self.v_denoise.set(1.0)  # full denoise inside the mask; lower it to keep more of the original (text to image: always 1.0)
        elif mode == "img2img" and self.v_denoise.get() >= 0.99 and not self._ignores_mask():
            self.v_denoise.set(0.6)   # not for Fibo-type editors: below 1.0 they produce a different, broken picture

    def reset_settings(self, factory: bool = False):
        """Everything in the window back to what a fresh start has: this tab and function stay, their starting settings come back,
        the prompt, the negative prompt, seed and the finishing sliders are cleared; the custom LoRAs stay (each model's own list, 27.11.). Also while a run is on
        (user 30.10.): the run took its own copy of the settings at Generate, Generate stays grey until it is done."""
        if factory:        # the standard settings are kept after the next start too: forget the startup settings of this page
            cfgmod.set_saved_page(self.v_model.get(), self.v_mode.get(), None)
        self._factory = factory
        try:
            self._reset_settings()
        finally:
            self._factory = False
        if factory:
            self._status("Loaded the PxC standard settings; your saved settings for this function and model are forgotten.")

    def _start_fresh(self):
        """At every start the sliders, sampler, steps and the other starting settings (not the custom LoRAs: each model keeps its own list, 27.11.) are the standard ones of the
        function and model, not what the last run left; "Set current settings as my standard settings" is loaded, as before (user 4.11., evening: the factory
        start had ignored it). Model, function, prompt, the number of variants and the chosen workflow stay as they were. The
        settings window is not touched."""
        t = self.t_prompt
        text = t.get("1.0", "end").strip() if str(t.cget("state")) != "disabled" else None
        variants, wf = self.v_variants.get(), self.v_workflow.get()
        self._reset_settings()
        if text and str(t.cget("state")) != "disabled":
            t.delete("1.0", "end")
            t.insert("1.0", text)
        self.v_variants.set(variants)
        if wf in list(self.cb_workflow["values"]) and wf != self.v_workflow.get():
            self.v_workflow.set(wf)
            self._on_workflow()
        self.v_status.set("")

    def _reset_settings(self):
        d = self.cfg["defaults"]
        self.v_seed.set(-1)
        self.v_writer_seed.set(WRITER_SEED_DEFAULT)
        self.v_reroll_every.set(False)
        self.v_variants.set(int(d["variants"]))
        self.v_grow.set(int(d["mask_grow"]))
        self.v_blur.set(int(d["mask_blur"]))
        self.v_overlap.set(int(d["overlap"]))
        self.v_res.set(int(d["base_res"]))
        self.v_native.set(native_default(self.v_mode.get()))
        self.v_native_mp.set(native_mp_default(self.v_mode.get()))
        self.v_ref_native.set(REF_NATIVE_DEFAULT)
        self.v_ref_mp.set(REF_MP)
        self.v_gen_mp.set(models.GEN_MP_STEPS[0])
        self.v_downsize.set(False)
        self.v_denoise.set(1.0)       # as a new window has it; the workflow's own value and the function's rule follow below
        self.v_start_denoise.set(1.0)  # Denoise in Text to image starts at 1.0: a new picture (user 26.11.)
        self.v_feather.set(2.0)
        self.v_live.set(True)
        self.v_detail.set(1.0)
        self.v_lmask.set(LAYER_MASKS["soft"])       # the model's function sets its own below
        self.v_cmp_res.set("")
        self.v_cmp_ctx.set("")
        self.v_scale.set(scale_text(1.5))
        # as a new window has them: the workflow's own sampler / scheduler follow below; a workflow without them (Ming Edit's
        # SamplerLCM, 30.11.) keeps the greyed field at the start value instead of the last one
        self.v_sampler.set(d["sampler"])
        self.v_scheduler.set(d["scheduler"])
        self.t_neg.delete("1.0", "end")
        if str(self.t_prompt.cget("state")) != "disabled":
            self.t_prompt.delete("1.0", "end")
        self._prompt_kept = ""
        # the custom LoRAs stay: each model keeps its own list, Load defaults and the start do not clear it (user 27.11.)
        # what the tab's settings may leave as they were: back to a fresh start too (the panels you opened stay open)
        self.v_enhance.set(False)          # off like every start value (user 30.10.)
        self.v_turbo.set(True)
        if getattr(self, "v_bbox", None) is not None:      # BBOX (Flux 3 Multi Image Edit), made with the reference slots
            self.v_bbox.set(False)
            self._refs_bbox_changed()
        self.v_clip.set(CLIP_DEFAULT)
        self._rpick = ""
        self.v_lora_str.set(1.0)
        self._lora_wf = None                     # the LoRA slider starts at the value the workflow ships with (else 1.0)
        self._ctx.pop(self.v_mode.get(), None)      # only this function forgets its Context value; the others keep theirs
        self._ctx.setdefault("inpaint", FILL_CONTEXT)
        self.v_context.set(self._ctx.get(self.v_mode.get(), d["context"]))
        self._ctx_mode = self.v_mode.get()
        self._vals_key = None                    # steps / CFG / sampler / scheduler are read from the workflow again
        # a LoRA stage's slider (MOSS UltraReal) starts at the strength the workflow ships with, not at the last run's
        # value (user 29.11.: "still starts at 0.47, it should start at 0.5"); saved page settings go on top below
        self._sstr_wf = None
        if self.v_model.get():
            self._apply_model_mode(force=True)
        self._on_mode_ui()
        self._on_workflow()
        self._mode_denoise()
        self._on_feather()
        self._on_start_denoise()    # the Denoise box shows the value again, not the old one (Fenstertest 27.11.)
        self._fit_height()
        self._status("Reset to the startup settings.")
        self._adv_baseline()

    def _pack_post(self, frame):
        """Show one of the finishing rows in its place: Mix source/new, Context, Edge feather, Layer mask (Qwen's switch box
        with its Turbo LoRA sits under "Sampling" since 20.11., f_samp)."""
        def shown(f):
            if not hasattr(f, "winfo_manager"):
                return False
            return bool(f.winfo_manager())
        if shown(frame):
            return
        order = [f for f in (getattr(self, n, None) for n in ("f_detail", "f_ctx", "f_feather", "f_lm", "f_native")) if f is not None]
        later = [f for f in order[order.index(frame) + 1:] if shown(f)] if frame in order else []
        frame.pack(fill="x", pady=(2, 0), **({"before": later[0]} if later else {"in_": self.f_post}))

    def _uses_soft_mask(self) -> bool:
        """True when the new layer really gets the soft (feathered) layer mask, i.e. the feather has an effect."""
        choice = layer_mask_key(self.v_lmask.get())
        if self.v_mode.get() in T2I_MODES:
            return False
        return choice == "soft"

    def _ignores_mask(self) -> bool:
        """True when the selected workflow never uses the mask (a Fibo-type instruction editor)."""
        wf = self.v_workflow.get()
        if wf == BUILTIN:
            return False
        try:
            return not any(mask_is_used(load_template(w)) for w in resolve(self.workflows_dir / wf))
        except (OSError, ValueError, KeyError):
            return False

    def _update_feather_state(self):
        """The edge feather is shown only while it has an effect (a soft layer mask is used)."""
        on = self._uses_soft_mask() and self.v_mode.get() not in ("outpaint", "upscale", "refine")
        self.w_feather.configure(state="normal" if on else "disabled")
        shown = bool(self.f_feather.winfo_manager()) if hasattr(self.f_feather, "winfo_manager") else False
        if on and not shown:
            self._pack_post(self.f_feather)
        elif not on and shown:
            self.f_feather.pack_forget()
        b = getattr(self, "b_fprev", None)
        if b is not None and hasattr(b, "winfo_manager"):
            if on and not b.winfo_manager():
                b.pack(side="left")
            elif not on and b.winfo_manager():
                b.pack_forget()
        if getattr(self, "_fprev_on", False):    # the feather preview follows: new settings shown, or ended with the slider
            if on:
                self._refresh_feather_preview()
            else:
                self.toggle_feather_preview(show=False)
        if on != shown and getattr(self, "_sized", False):
            self._fit_height()

    def _on_detail(self, _value=None):
        self.lbl_detail.configure(text=f"{round(float(self.v_detail.get()) * 100)} %")

    def _wf_templates(self):
        wf = self.v_workflow.get()
        if wf == BUILTIN:
            return []
        try:
            return [load_template(w) for w in resolve(self.workflows_dir / wf)]
        except (OSError, ValueError, KeyError):
            return []

    def _variant(self):
        """The known model variant (pccomfy/variants.py) the selected workflow really runs with: the file ComfyUI lists for our
        diffusion model is a variant (picked in Model Links, or the only one there). None = our own file, or not known yet."""
        inv = getattr(self, "inv", None)
        if inv is None:
            return None
        for t in self._wf_templates():
            v = variants.in_use(t, inv.found)
            if v is not None:
                return v
        return None

    def _switch_missing(self) -> dict:
        """What the window's switches need that ComfyUI does not have: {"turbo", "enhance" or "stage<i>": (label, [file or node names])}.
        A switch needs the loaders of its LoRA / stage nodes (and the node classes of a stage); "Enhance my Prompt with LLM" the
        text model of the prompt writer. Nothing is checked while the
        inventory was not read or the workflow is not one of ours."""
        out: dict = {}
        if getattr(self, "inv", None) is None:
            return out

        def names(sub):
            files, classes = self.inv.check_workflow(sub)
            return [n for _k, n in files] + list(classes)

        for t in self._wf_templates():
            sub = workflows_lora_subgraph(t)
            if sub and names(sub):
                out["turbo"] = (self._lora_label(), names(sub))
            for i, st in enumerate(stage_info(t)[:3]):
                miss = names(workflows_stage_subgraph(t, st["id"]))
                if miss:
                    out[f"stage{i}"] = (st["label"], miss)
            writer = prompt_phase_nodes(t)       # the text model that writes the prompt (Enhance my Prompt with LLM)
            if writer and self._llm_row_wanted():
                miss = names({nid: t[nid] for nid in writer if nid in t})
                if miss:
                    out["enhance"] = ("Enhance my Prompt with LLM", miss)
            break
        return out

    def _enforce_switch_files(self) -> list[str]:
        """A switch whose files are missing is greyed out with the file in its tooltip and cannot be on: the mode itself keeps
        working with the standard settings. A switch that a loaded setting (history, preset, saved page) wanted on is switched
        off and named in the returned notes, so the user sees why (user 30.10.)."""
        if not hasattr(self, "stage_cbs"):
            return []
        miss = self._switch_missing()
        notes: list[str] = []
        variant = self._variant()
        built_in = variant is not None and variant.lora_off        # Qwen Turbo: the LoRA box stays off and grey (user 20.11.)
        rows = [("turbo", self.cb_turbo, self.v_turbo, self.tt_turbo, self._has_lora_switch() and not built_in),
                ("enhance", self.cb_enhance, self.v_enhance, self.tt_enhance, self._llm_row_wanted() and not self._enhance_fixed())]
        stages = self._stages()
        rows += [(f"stage{i}", cb, self.stage_vars[i], self.stage_tips[i], i < len(stages)) for i, cb in enumerate(self.stage_cbs)]
        for key, cb, var, tip, exists in rows:
            if not exists:
                continue
            if key in miss:
                label, names = miss[key]
                cb.configure(state="disabled")
                tip.text = (tip.text + "\n\n" if tip.text else "") + f"Needs {', '.join(names[:3])}: download it in the settings (gear)."
                if var.get():
                    var.set(False)
                    notes.append(f"{label} needs {', '.join(names[:2])}")
            else:
                cb.configure(state="normal")
        for i, cb in enumerate(self.stage_cbs):     # the twin in the Advanced settings looks the same (state and tip)
            self.stage_adv_cbs[i].configure(state=str(cb.cget("state")))
            self.stage_adv_tips[i].text = self.stage_tips[i].text
            if getattr(self, "_stage_row_live", False):     # so does the one in the stage row of Upscale (Fibo)
                self.stage_row_cbs[i].configure(state=str(cb.cget("state")))
                self.stage_row_tips[i].text = self.stage_tips[i].text
        if notes:
            self._on_turbo()
            self._update_stage_scales()
        return notes

    def _stages(self) -> list[dict]:
        """The switchable stages of the selected workflow ({id, label, tip, default_on}), at most three."""
        for t in self._wf_templates():
            info = stage_info(t)
            if info:
                return info[:3]
        return []

    def _stage_row(self) -> tuple[list[dict], bool]:
        """The stages shown in one row of the Upscale / Refine box (a model whose Upscale mode says `stage_row`, Fibo 8.11.) and whether
        they are live: Upscale runs them (the row works), Refine runs another workflow (the same row, greyed out, so nothing moves).
        ([], False) everywhere else."""
        mm = self._model()
        spec = mm.modes.get("upscale") if mm else None
        mode = self.v_mode.get()
        if spec is None or not spec.stage_row or mode != "upscale" or self._custom_workflow():
            return [], False      # Refine is its own function again (22.11.): no grey copy of the Upscale stages
        return self._stages(), True

    def _show_stage_row(self):
        """Fills the stage row of the Upscale / Refine box (see _stage_row) or hides it with its line."""
        row, live = self._stage_row()
        self._stage_row_live = live and bool(row)
        was = bool(self.f_stage_row.winfo_manager())
        for i, cb in enumerate(self.stage_row_cbs):
            if i < len(row):
                cb.configure(text=row[i]["label"], state="normal" if live else "disabled")
                self.stage_row_tips[i].text = row[i]["tip"] or STAGE_TIP
                cb.pack(side="left", padx=(0, 12))
            else:
                cb.pack_forget()
        for w in (self.f_stage_row, self.sep_stage_row):
            if row:
                w.grid()
            else:
                w.grid_remove()
        if was != bool(row) and getattr(self, "_sized", False):
            self._fit_height()

    def _update_stage_scales(self, reset: bool = False):
        """The strength slider of a stage that is a LoRA: shown beside its checkbox, usable while the stage is on.
        `reset`, or another workflow than the sliders were last set for (`_sstr_wf`; a model switch to MOSS included, user
        29.11.): the slider starts at the strength the workflow ships with."""
        stages = self._stages()
        if self.v_workflow.get() != getattr(self, "_sstr_wf", None):
            self._sstr_wf, reset = self.v_workflow.get(), True
        for i, (sf, sc, lb) in enumerate(self.stage_scales):
            st = stages[i] if i < len(stages) else None
            if st is None or st.get("strength") is None:
                sf.grid_remove()
                if st is not None and not st.get("advanced") and not self._stage_row_live:      # (a stage in the Advanced settings or in the stage row has no place in this box: grid_configure would show it again)
                    self.stage_cbs[i].grid_configure(columnspan=2)     # no slider: its text may use the slider's room
                continue
            if not st.get("advanced") and not self._stage_row_live:
                self.stage_cbs[i].grid_configure(columnspan=1)
            if reset:
                self.v_sstr[i].set(min(1.0, st["strength"]))
            sf.grid()
            sc.configure(state="normal" if self.stage_vars[i].get() else "disabled")
            lb.configure(text=f"{float(self.v_sstr[i].get()):.2f}")

    def _stage_strengths(self) -> dict:
        """{stage node id: strength} of the stages that have a slider."""
        return {st["id"]: round(float(self.v_sstr[i].get()), 2) for i, st in enumerate(self._stages())
                if st.get("strength") is not None}

    def _stage_label(self) -> str:
        st = self._stages()
        return st[0]["label"] if st else ""

    def _on_context(self, _value=None):
        """The Context slider moved: it goes in steps of 0.05."""
        try:
            v = float(self.v_context.get())
        except (tk.TclError, ValueError):
            return
        snapped = min(1.0, max(0.0, round(v * 20) / 20))
        if abs(snapped - v) > 1e-9:
            self.v_context.set(snapped)
        self._show_context()

    def _show_context(self):
        box = getattr(self, "lbl_context", None)
        if box is not None:
            try:
                box.configure(text=f"{round(float(self.v_context.get()) * 100)} %")
            except (tk.TclError, ValueError):
                pass

    def _on_start_denoise(self, _value=None):
        """Denoise in Text to image: kept on steps of 0.1 (user 26.11.), the box shows it."""
        try:
            raw = float(self.v_start_denoise.get())
        except (tk.TclError, ValueError):
            raw = 1.0
        v = min(1.0, max(0.1, round(raw * 10) / 10))
        if abs(v - raw) > 1e-9:
            self.v_start_denoise.set(v)
        self.lbl_i2i_val.configure(text=f"{v:.1f}")

    def _sync_start_denoise(self):
        """The Denoise row: only in Text to image, directly above the Advanced settings (Your models: above the negative
        prompt); never grey (user 27.11.: Text to image runs only on an
        open picture anyway, like every function but the folder batch)."""
        f = getattr(self, "f_i2i", None)
        if f is None:
            return
        want = self.v_mode.get() == "txt2img"
        # above Custom LoRAs and Advanced settings (3.12.); Your models: above its negative prompt (user 9.12.)
        anchor = self.f_neg if getattr(self, "_neg_on", lambda: False)() else self.f_lora
        if want and (not f.winfo_manager() or getattr(self, "_i2i_anchor", None) is not anchor):
            f.pack(fill="x", padx=10, pady=(4, 2), before=anchor)
            self._i2i_anchor = anchor
            if getattr(self, "_sized", False):
                self.root.after_idle(self._fit_height)
        elif not want and f.winfo_manager():
            f.pack_forget()
            if getattr(self, "_sized", False):
                self.root.after_idle(self._fit_height)

    def _start_denoise_value(self) -> float:
        """What the run gets: below 1.0 only in Text to image."""
        if self.v_mode.get() != "txt2img":
            return 1.0
        try:
            return min(1.0, max(0.1, round(float(self.v_start_denoise.get()) * 10) / 10))
        except (tk.TclError, ValueError):
            return 1.0

    def _on_feather(self, _value=None):
        v = round(float(self.v_feather.get()) * 2) / 2
        self.lbl_feather.configure(text="hard" if v <= 0 else f"{v:g} %")
        self._refresh_feather_preview()

    def _wf_has_upscale(self, name: str) -> bool:
        if name == BUILTIN:
            return False
        try:
            return any(has_upscale_slot(load_template(w)) for w in resolve(self.workflows_dir / name))
        except (OSError, ValueError, KeyError):
            return False

    def _wf_has_tag(self, tag: str) -> bool:
        """True when the selected workflow has a node titled pc:<tag> (the built-in graph has all of them)."""
        wf = self.v_workflow.get()
        if wf == BUILTIN:
            return True
        try:
            return any(tag in workflows_tags(n) for w in resolve(self.workflows_dir / wf)
                       for n in load_template(w).values() if isinstance(n, dict))
        except (OSError, ValueError, KeyError):
            return False

    def _couple_workflow(self):
        """Upscale / Refine only run with an upscale workflow and no other mode runs with one: the mode takes the
        right workflow along (and gives the previous one back)."""
        mode, wf = self.v_mode.get(), self.v_workflow.get()
        has = self._wf_has_upscale(wf)
        if mode in SCALE_MODES and not has:
            names = [n for n in self.cb_workflow["values"] if self._wf_has_upscale(n)]
            if not names:
                self._status("No upscale workflow in the workflows folder (flux3-klein-upscale.json).", error=True)
                return
            self._edit_wf = wf
            last = getattr(self, "_scale_wf", "")
            self.v_workflow.set(last if last in names else next((n for n in names if "flux3" in n), names[0]))
        elif mode not in SCALE_MODES and has:
            self._scale_wf = wf
            back = getattr(self, "_edit_wf", "")
            self.v_workflow.set(back if back in list(self.cb_workflow["values"]) and not self._wf_has_upscale(back) else BUILTIN)

    def _workflow_picked(self):
        """The Workflow list was used: an upscale workflow puts the window in Upscale, any other takes it out of it."""
        wf, mode = self.v_workflow.get(), self.v_mode.get()
        has = self._wf_has_upscale(wf)
        if has:
            self._scale_wf = wf
        else:
            self._edit_wf = wf
        if has and mode not in SCALE_MODES:
            self.v_mode.set("upscale")
            self._on_mode()
        elif not has and mode in SCALE_MODES:
            self.v_mode.set("inpaint")
            self._on_mode()
        else:
            self._on_workflow()
        self._sync_model()

    def _update_availability(self):
        """Grey out what has no effect in the current mode with the current workflow."""
        if not hasattr(self, "w_adv"):
            return
        self._update_factor_buttons()
        mode = self._run_mode()
        scale = mode in SCALE_MODES
        masked = mode in ("inpaint", "remove", "outpaint")
        editor = self._ignores_mask()

        def on(widget, yes, normal="normal"):
            widget.configure(state=normal if yes else "disabled")

        on(self.w_denoise, not (mode in T2I_MODES or editor or scale))
        # grey while a run is on (part of Generate, also after Defaults or a tab change); Upscale and Refine run their variants one
        # after the other (Bridge._run_sequence, user 2.11.)
        on(self.w_variants, not getattr(self, "_running", False))
        on(self.w_adv["Base res."], not scale)               # the picture goes in at its own size
        t2i = mode in T2I_MODES            # Context, Mask grow and Mask blur mean nothing without a picture: not shown
        for k in ("Context", "Mask grow", "Mask blur"):
            for w in (self.l_adv[k], self.w_adv[k]):
                if t2i:
                    w.grid_remove()
                else:
                    w.grid()
        on(self.w_adv["Context"], masked)
        if masked:                         # Context (under Edge feather) only where there is a selection around which to look
            self._pack_post(self.f_ctx)
        elif hasattr(self.f_ctx, "pack_forget"):
            self.f_ctx.pack_forget()
        on(self.w_adv["Mask grow"], masked and not editor)
        on(self.w_adv["Mask blur"], masked and not editor)
        on(self.cb_lm, mode != "upscale", "readonly")        # Upscale opens a new document: no layer to mask
        self._update_negative_box()
        self._sync_post_box()

    def _sync_post_box(self):
        """The finishing rows' box (``f_post``, first row of the Advanced settings) is in the grid only while a row is packed in it.
        Tk keeps the last size of a box that lost all its rows, so MiniMax (no Context, Edge feather, layer mask or Original size
        row) showed an empty line before Steps (user 18.11.)."""
        for f in (getattr(self, "f_post", None), getattr(self, "f_samp", None)):     # f_samp: Qwen's switch box under "Sampling"
            try:
                used = bool(f.pack_slaves())
                if used and not f.winfo_manager():
                    f.grid()
                elif not used and f.winfo_manager():
                    f.grid_remove()
            except (AttributeError, tk.TclError):
                pass
        steps = getattr(self, "f_steps", None)       # Steps as the first row: no gap under the head row (user 29.11.: MiniMax)
        try:
            row = int(steps.grid_info()["row"])
            above = any(w.winfo_manager() == "grid" and int(w.grid_info()["row"]) < row
                        for w in self.adv_body.grid_slaves() or ())
            steps.grid_configure(pady=(STEPS_GAP if above else 0, 0))
        except (AttributeError, KeyError, TypeError, ValueError, tk.TclError):     # before the rows exist, or a test's stand-in
            pass

    def _update_negative_box(self):
        """No model shows a "Negative prompt" row (user 2.11.; a workflow keeps its own negative text). The frame stays packed,
        empty and without padding, because other boxes are packed after it."""
        if self.btn_neg.winfo_manager() or self.neg_body.winfo_manager():
            self.btn_neg.pack_forget()
            self.neg_body.pack_forget()
            # Tk keeps the size of a frame that lost all its content: an empty line stood where SDXL's negative field was
            # (user 3.12.: "leerraum ... entferne diesen"); setting a height makes the frame ask for its size again (1 px)
            try:
                self.f_neg.configure(height=1)
                self.f_neg.configure(height=0)
            except (AttributeError, tk.TclError):
                pass
            if getattr(self, "_sized", False):
                self._fit_height()

    def _on_workflow(self):
        # a custom workflow carries its own model/steps/CFG/sampler – these fields apply to the built-in one only
        state = "normal" if self.v_workflow.get() == BUILTIN else "disabled"
        self._sync_sampler_fields()
        # the text model applies to custom workflows (nodes tagged pc:clip), not to the built-in graph, and only
        # while the prompt enhancement is on
        # no text model here, or a fixed / ready-made prompt: the row is hidden, never a greyed-out box (user 30.10.)
        has_writer = self._llm_row_wanted()
        self._show_enhance_box(has_writer)
        name = next((n for n in (writer_name(t) for t in self._wf_templates()) if n), "")
        # the model's name only in the tooltip, never in the checkbox (user 30.10.); one short line (user 18.11., choice C)
        samples = any(workflows_writer_samples(t) for t in self._wf_templates())      # Fibo: no Reroll prompt, no sentence
        self.tt_enhance.text = enhance_tip(self.v_model.get(), name, samples)
        self.cb_enhance.configure(text="Enhance my Prompt with LLM")
        self._sync_enhance_fixed()       # Ideogram: its own tip over the one just set
        has_lora = self._has_lora_switch()
        variant = self._variant()
        built_in = has_lora and variant is not None and variant.lora_off     # Qwen Turbo: the LoRA is in the file (user 20.11.)
        if built_in:
            self.v_turbo.set(False)
        self.cb_turbo.configure(state="normal" if has_lora and not built_in else "disabled", text=self._lora_label())
        # (no LoRA of its own in this workflow: _update_options_box hides its row, no greyed-out box)
        if self.v_workflow.get() != self._lora_wf:   # another workflow: the slider starts at the value it ships with
            self._lora_wf = self.v_workflow.get()
            for t in self._wf_templates():
                d0 = lora_strength(t)
                if d0 is not None:
                    self.v_lora_str.set(min(1.0, d0))
                    self._on_lora_str()
                    break
        self.w_lora_str.configure(state="normal" if has_lora and self.v_turbo.get() else "disabled")
        m = self._model()
        spec = m.modes.get(self.v_mode.get()) if m else None
        self.tt_steps.text = (variant.steps_tip if variant is not None and variant.steps_tip else "") or (spec.steps_tip if spec else "")
        tip = next((t for t in (lora_tip(x) for x in self._wf_templates()) if t), "")
        self.tt_turbo.text = (variant.tip if built_in else "") or tip or LORA_TIP
        if self._steps_fixed(variant):
            self.tt_steps.text = STEPS_FIXED_TIP
        stages = self._stages()
        reset_str = False
        if self.v_workflow.get() != self._stage_wf:   # another workflow: its stages start the way it says
            self._stage_wf = self.v_workflow.get()
            reset_str = True
            for var, st in zip(self.stage_vars, stages):
                var.set(st["default_on"])
        self._show_stage_row()
        moved = False
        for i, cb in enumerate(self.stage_cbs):
            twin = self.stage_adv_cbs[i]
            was = bool(twin.winfo_manager())
            if i < len(stages):
                cb.configure(state="normal", text=stages[i]["label"])
                self.stage_tips[i].text = stages[i]["tip"] or STAGE_TIP
                if stages[i].get("advanced"):      # the checkbox sits at the top of the Advanced settings (MOSS' skip-layer guidance, user 7.11.)
                    cb.grid_remove()
                    twin.configure(state="normal", text=stages[i]["label"])
                    self.stage_adv_tips[i].text = self.stage_tips[i].text
                    twin.grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))     # under "Sampling" (user 20.11.)
                elif self._stage_row_live:      # the checkbox sits in the row of the Upscale / Refine box (Fibo, 8.11.)
                    cb.grid_remove()
                    twin.grid_remove()
                else:
                    twin.grid_remove()
                    cb.grid()
            else:
                cb.configure(state="disabled", text="Stage")
                cb.grid_remove()          # a workflow without that stage shows nothing (the stages belong to MOSS / Flux 3 upscale)
                twin.grid_remove()
            moved = moved or was != bool(twin.winfo_manager())
        if moved and getattr(self, "_sized", False):
            self._fit_height()
        self._update_stage_scales(reset=reset_str)
        self._enforce_switch_files()
        # Qwen Turbo (the LoRA is in the file): no LoRA row at all, not a grey one (user 8.12.)
        self._update_options_box(has_lora and not built_in, [] if self._stage_row_live else stages)
        self.w_detail.configure(state="normal" if self._run_mode() in SCALE_MODES else "disabled")
        enhancing = has_writer and bool(self.v_enhance.get())
        self.cb_clip.configure(state="readonly" if (state == "disabled" and enhancing) else "disabled")
        self._update_feather_state()
        self._update_availability()

    def _on_scale_pick(self):
        """A click on an Upscale factor: Flux 3 starts the "Mix source/new image" lower the larger the factor is (1.5x 70 %, 2x 60 %,
        3x and more 50 %: at 3x the new image was too sharp, user 1.11.). Other models keep the mix as it is."""
        if self.v_model.get() == "flux3" and self.v_mode.get() == "upscale":
            f = self._scale()
            self.v_detail.set(0.7 if f <= 1.5 else 0.6 if f <= 2 else 0.5)
            self._on_detail()

    def _on_turbo(self):
        """The workflow's own LoRA (DMD2, Turbo ...) switched on or off: Steps and CFG take the workflow's values for that
        case (pc_no_lora: e.g. 25 steps instead of 8), and its strength slider follows the checkbox."""
        self._sync_sampler_fields()
        self.w_lora_str.configure(state="normal" if self._has_lora_switch() and self.v_turbo.get() else "disabled")
        self._turbo_baseline()

    def _turbo_baseline(self):
        """The values the Turbo switch put into Steps, CFG, Sampler and Scheduler count as their startup values: no blue dot
        beside them for the switch alone, only when you change them afterwards (user 27.11., Wahl A: "Turbo = Startwert").
        The switch itself keeps its dot where it sits in the Advanced settings (Qwen). The startup values are the workflow's
        own for the switch's state, so a run loaded from History with Turbo on gets no dots for them either, only for what
        that run changed afterwards (window test 27.11. noon)."""
        base = getattr(self, "_adv_base", None)
        if base is None:
            return
        now, own = self._adv_values(), getattr(self, "_wf_vals", None) or {}
        for k in TURBO_BASE_KEYS:
            v = own.get(k, now.get(k))
            base[k] = round(float(v), 4) if isinstance(v, float) else v
        self._adv_dots(later=True)

    def _variant_baseline(self, before):
        """ComfyUI's file list came after the page's startup values were taken (window start, Refresh, Model Links) and
        brought another model variant than ``before`` (Qwen Turbo: Steps 8 fixed, LoRA off): the values the variant set
        count as startup values too, no blue dot for them (issue pxc #9, 4.12.); a value changed afterwards gets its dot."""
        now = self._variant()
        if (now.file if now else "") == (before.file if before else ""):
            return
        base = getattr(self, "_adv_base", None)
        if base is not None and now is not None and now.lora_off:
            base["turbo"] = False           # the LoRA box the variant switched off and greyed out
        self._turbo_baseline()

    def _on_stage(self, i: int):
        """A stage checkbox was clicked: stages that exclude each other switch the others off, the strength sliders follow."""
        stages = self._stages()
        st = stages[i] if i < len(stages) else None
        if st and st.get("excludes") and self.stage_vars[i].get():     # "excludes": stages that cannot run together with this one
            for j, other in enumerate(stages):
                if j != i and other["id"] in st["excludes"]:
                    self.stage_vars[j].set(False)
        self._update_stage_scales()
        self._update_llm_button()       # Describe Canvas goes while Upscale makes the picture in tiles (P4, 10.11. evening)

    def _sync_sampler_fields(self):
        """Steps, CFG, Denoise (and sampler / scheduler) show what the selected workflow runs with - without its speed LoRA
        when that is switched off. Steps, CFG, sampler and scheduler can be changed (under Advanced)."""
        if self.v_workflow.get() == BUILTIN:
            self._wf_vals, self._vals_key = {}, None
            for w in self.recipe_widgets:
                w.configure(state="normal")
            return
        variant = self._variant()
        speed = (bool(self.v_turbo.get()) or not self._has_lora_switch()) and not (variant is not None and variant.lora_off)
        key = (self.v_workflow.get(), speed, variant.file if variant else "")
        vals = {}
        tpls = self._wf_templates()
        for t in tpls:
            vals = sampler_values(t if speed else bypass_lora(t))
            if vals:
                break
        # Z-Image Turbo: CFG 1 only (user 3.12.: "grau"); its Base variant takes a CFG (user 9.12.)
        self._cfg_fixed = any(workflows_cfg_fixed(t) for t in tpls) and not (variant is not None and variant.cfg_free)
        if variant is not None and vals:      # a known variant: its own values stand in the fields (user 20.11.)
            vals = {**vals, **variants.sampler_values(variant, speed)}
        self._wf_vals = vals
        if key != self._vals_key:
            self._vals_key = key
            for var, k in ((self.v_steps, "steps"), (self.v_cfg, "cfg"), (self.v_denoise, "denoise"),
                           (self.v_sampler, "sampler"), (self.v_scheduler, "scheduler")):
                if k in vals:
                    try:
                        var.set(vals[k])
                    except (tk.TclError, ValueError):
                        pass
        for w in (self.w_steps, self.w_cfg):
            w.configure(state="normal" if "steps" in vals else "disabled")
        if self._cfg_fixed:
            self.w_cfg.configure(state="disabled")
        if self._steps_fixed(variant):          # Qwen Turbo: 8 steps fixed by its sigma schedule (user 20.11.)
            self.w_steps.configure(state="disabled")
        # Sampler and Scheduler can be changed (under Advanced); Flux 2 Klein's own scheduler is "Flux2Scheduler" in the list
        names = [n for n in getattr(self, "_sched_names", []) if n != FLUX2_SCHEDULER]
        preset = vals.get("scheduler") in IDEOGRAM_PRESETS     # Ideogram 4 (LB3, user 30.11.): Quality / Default / Turbo
        self._adv_anchor["scheduler"].configure(text="Preset" if preset else "Scheduler")
        self.cb_sched["values"] = (list(IDEOGRAM_PRESETS) if preset else ([FLUX2_SCHEDULER] + names)
                                   if vals.get("scheduler") == FLUX2_SCHEDULER else names)
        self.cb_sampler.configure(state="readonly" if "sampler" in vals else "disabled")
        self.cb_sched.configure(state="readonly" if "scheduler" in vals else "disabled")

    def _on_sched_picked(self):
        """An Ideogram 4 preset was picked: its steps go into the Steps field (a typed value afterwards wins)."""
        p = IDEOGRAM_PRESETS.get(str(self.v_scheduler.get()))
        if p and str(self._wf_vals.get("scheduler")) in IDEOGRAM_PRESETS:
            self.v_steps.set(p[0])
            self._adv_dots(later=True)

    def _steps_fixed(self, variant) -> bool:
        """True when the variant's fixed sigma schedule sets the steps (full denoise: not Refine / Upscale)."""
        return bool(variants.sigmas_for(variant, self.v_mode.get()))

    def _sampler_override(self) -> dict:
        """Steps / CFG the user typed over the workflow's own (only what differs from what the fields showed)."""
        out = {}
        try:
            if "steps" in self._wf_vals and int(self.v_steps.get()) != int(self._wf_vals["steps"]):
                out["steps"] = int(self.v_steps.get())
            if "cfg" in self._wf_vals and not getattr(self, "_cfg_fixed", False) and abs(float(self.v_cfg.get()) - float(self._wf_vals["cfg"])) > 1e-6:
                out["cfg"] = float(self.v_cfg.get())
        except (tk.TclError, ValueError):
            pass
        for key, var in (("sampler", self.v_sampler), ("scheduler", self.v_scheduler)):
            val = str(var.get() or "").strip()
            if key in self._wf_vals and val and val != str(self._wf_vals[key]):
                out[key] = val
        return out

    def _llm_row_wanted(self) -> bool:
        """The "Enhance my Prompt with LLM" row is shown only where the workflow has a text model that writes the prompt and the
        function takes the user's own prompt (not in NO_LLM_MODES)."""
        return self.v_mode.get() not in NO_LLM_MODES and self._has_text_model()

    def _has_text_model(self) -> bool:
        """True when the selected workflow (or one of a group) contains a text model that writes the prompt."""
        wf = self.v_workflow.get()
        if wf == BUILTIN:
            return False
        try:
            return any(prompt_phase_nodes(load_template(w)) for w in resolve(self.workflows_dir / wf))
        except (OSError, ValueError, KeyError):
            return False
