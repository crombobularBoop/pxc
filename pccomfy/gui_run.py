"""A run: build the request, generate, undo/redo, stop, poll, progress and status line. (moved out of gui.py unchanged; see PLAN.md, phase 0)."""
from __future__ import annotations
import copy

from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401
from . import icons, spacing
from .gui_layout import LAYOUT_EMPTY
from .bridge import SAME_RUN, SameRun
from . import jobqueue
from . import workflows
from . import sdxl
from .manifest import ANY_CHECKPOINT as SDXL_KEYS
from . import history as runhistory
from . import imagemeta, models, savefile
from .listpopup import ListPopup


class RunMixin:
    def _status(self, msg: str, error: bool = False):
        """The status line. An error gets a red "!" badge and red text, it never opens a dialog."""
        self._status_error = bool(error and msg)
        self._status_stale = False      # a message of its own: the progress of the run that is on leaves it (_poll)
        self.lbl_status.configure(style="Error.TLabel" if error else "TLabel")
        self.v_status.set(msg)          # shows or hides the line (_show_status_line, a trace on v_status)

    def _dismiss_error(self, event=None):
        """A left click on the status line (its text or the red "!") clears it: an error always (user 12.11.), any other
        message too, except while a run or a batch works, whose progress text would come right back (user 13.11.).
        Right-click Copy (gui_theme._copy_menu) is a separate binding and still works."""
        if getattr(self, "_status_error", False):
            self._status("")
            return
        worker = getattr(self, "worker", None)
        busy_batch = getattr(self, "_batch_busy", None)
        if (getattr(self, "_running", False) or (worker is not None and worker.is_alive())
                or (busy_batch is not None and busy_batch())):
            return
        self._status("")

    def _fit_status_wrap(self, _e=None):
        """A long message wraps at the right edge of the status line (the width of the separator lines above), less the red "!" and
        its gap while an error shows it: the wrap width was a fixed 20 px short (user 13.11.)."""
        try:
            w = int(self.f_status.winfo_width())
            if w > 1:
                if self.lbl_err.winfo_manager():
                    w -= int(self.lbl_err.winfo_reqwidth()) + self._px(8)
                if int(self.lbl_status.cget("wraplength")) != w:
                    self.lbl_status.configure(wraplength=max(1, w))
        except (tk.TclError, ValueError, AttributeError):
            pass

    def _show_status_line(self):
        """The status line between the progress bar and the footer is shown only while it has text (user 8.11.): empty, it
        shrinks to 1 px without its gap, so the footer sits right under the bar; the window is one line higher during a message."""
        if not hasattr(self, "f_status"):
            return
        text = bool(str(self.v_status.get()).strip())
        packed = bool(self.lbl_status.winfo_manager())
        if text:
            if getattr(self, "_status_error", False):
                self.lbl_err.pack(side="left", anchor="n", padx=(0, 8), before=self.lbl_status if packed else None)
            else:
                self.lbl_err.pack_forget()
            if not packed:
                self.lbl_status.pack(side="left", fill="x", expand=True)
            self._fit_status_wrap()
        else:
            self._status_error = False          # the error is over: a later plain text (a direct set) gets no red "!"
            self.lbl_err.pack_forget()
            self.lbl_status.pack_forget()
            self.f_status.configure(height=1)       # a frame keeps its last size when its last child goes (Tk)
        if self.f_status.winfo_manager():       # (the window follows by itself: <Configure> -> _on_content_size)
            self.f_status.pack_configure(pady=(4, 0) if text else 0)

    # ---------- generation ----------

    def _writer_runs(self) -> bool:
        """Does the run's text model write the prompt? Sketch and Scribble: always (not Fibo, not with a prompt loaded back from
        the history) and Ideogram Text to image (user 1.12.); elsewhere "Enhance my Prompt with LLM" decides."""
        m = self._model()
        spec = m.modes.get(self.v_mode.get()) if m else None
        if self.v_mode.get() == "bbox_prompt" or self._bbox_prompt_active():
            return False
        if self._writer_always_mode():
            return bool(spec is not None and spec.settings.get("enhance", True)) and self._has_text_model() and not self._written_active()
        return bool(self.v_enhance.get()) and self._llm_row_wanted()

    def _writer_seed_value(self) -> int:
        """The Prompt writer seed in the box; an empty or broken box counts as the start value."""
        try:
            return int(self.v_writer_seed.get())
        except (tk.TclError, ValueError):
            return WRITER_SEED_DEFAULT

    def _autosave_meta(self) -> dict | None:
        """What an automatically saved file carries (imagemeta.make, the seed is set per picture by the bridge): only when the
        switch is on and the mode is Text to image or Layout to image (user 4.12.); else None."""
        mode = self.v_mode.get()
        if not savefile.auto_on() or mode not in savefile.AUTO_MODES:
            return None
        try:
            settings = self._collect()
        except (tk.TclError, ValueError, TypeError):
            return None
        m = self._model()
        meta = imagemeta.make(model=self.v_model.get(), model_label=(models.SHORT.get(m.key) or m.label) if m else "",
                              function=mode, settings=settings,
                              llm=settings.get("prompt", "") if self._written_active() else "",
                              layout=copy.deepcopy(self._layout_get()) if mode == "layout" else None)
        return meta

    def _custom_run(self, name: str, models_dir, wf_path) -> dict | None:
        """Custom model (CM4): what the run needs of the chosen file: its folder, family, what it brings itself, the separate
        text encoder and VAE files PxC found, Flux 1's guidance of its preset, and the graph of its family (from the
        workflows folder in use, else PxC's own). None without a file or inventory."""
        from . import custom_model as cm
        from .inventory import BUNDLED_WORKFLOWS_DIR
        inv = getattr(self, "inv", None)
        if not name or inv is None:
            return None
        folder, info = inv.custom_info(name)
        if not info.family:
            return None
        file = cm.WORKFLOWS[info.family]
        here = Path(wf_path).parent / file if wf_path else None
        graph = here if here is not None and here.is_file() else BUNDLED_WORKFLOWS_DIR / file
        return {"folder": folder, "name": name, "family": info.family, "encoders": info.encoders, "vae": info.vae,
                "parts": inv.custom_parts(name), "guidance": sdxl.guidance(name, models_dir), "workflow": str(graph)}

    def _request(self) -> Request:
        wf = self.v_workflow.get()
        wf_path = None if wf == BUILTIN else str(self.workflows_dir / wf)
        if self.v_mode.get() == "bbox_prompt":
            from .bbox_prompt import is_bbox_prompt
            if not is_bbox_prompt(self.t_prompt.get("1.0", "end").strip()):
                raise ValueError("Click Edit boxes to create a valid structured JSON/BBox prompt before generating.")
        p = GenParams(prompt=self.t_prompt.get("1.0", "end").strip(), negative=self.t_neg.get("1.0", "end").strip(),
                      checkpoint=self.v_ckpt.get().strip(), steps=int(self.v_steps.get()), cfg=float(self.v_cfg.get()),
                      sampler=self.v_sampler.get(), scheduler=self.v_scheduler.get(), seed=int(self.v_seed.get()),
                      denoise=1.0 if self.v_mode.get() in T2I_MODES else float(self.v_denoise.get()))
        p.clip = "" if self.v_clip.get() in ("", CLIP_DEFAULT) else self.v_clip.get().strip()
        p.writer_seed = self._writer_seed_value()
        m = self._model()
        spec = m.modes.get(self.v_mode.get()) if m else None
        target = p.prompt if (self.v_mode.get() == "remove" and spec is not None and spec.remove_text) else ""
        style = spec.remove_style if (self.v_mode.get() == "remove" and spec is not None and spec.remove_text) else ""
        req = Request(mode=self._run_mode(), params=p, remove_target=target, remove_style=style,
                      remove_writer=self._llm_file() if style else "", workflow=wf_path, base_res=int(self.v_res.get()),
                       native=(bool(self.v_native.get()) or self.v_mode.get() == "outpaint") and self._native_wanted(), native_mp=self._native_mp(),
                       gen_mp=float(self.v_gen_mp.get()) if self._gen_wanted() else 0.0,
                       new_document=self._gen_wanted() and not bool(self.v_downsize.get()),
                       full_size=self.v_mode.get() in SCALE_MODES,
                       context=min(1.0, max(0.0, round(float(self.v_context.get()) * 20) / 20)),   # the slider's range and steps (an old saved 2.0 too)
                       mask_grow=int(self.v_grow.get()), mask_blur=int(self.v_blur.get()),
                       overlap=int(self.v_overlap.get()), variants=int(self.v_variants.get()),
                       enhance=self._writer_runs(),
                       turbo=bool(self.v_turbo.get()), scale=self._scale(),
                       lora_strength=(round(float(self.v_lora_str.get()), 2) if self._has_lora_switch() else None),
                       stage_on=bool(self.v_stage.get()) or not self._stage_label(), stages_off=self._stages_off(), stage_strengths=self._stage_strengths(), sampler_override=self._sampler_override(), variant=getattr(self._variant(), "file", ""), doc_tag=self._doc_tag(), loras=[tuple(x) for x in self._loras()], detail=round(float(self.v_detail.get()), 2) if self.v_mode.get() in SCALE_MODES else 1.0,
                       layer_mask=layer_mask_key(self.v_lmask.get()),
                       feather_pct=round(float(self.v_feather.get()) * 2) / 2,
                       seam_fixed=self._seam_mode() == "on" and self._run_mode() in ("inpaint", "remove", "outpaint"),
                       preview=bool(self.v_live.get()), preview_method=m.preview if m else "taesd",
                       start_denoise=self._start_denoise_value())
        req.variants = min(req.variants, self._choice_limit())
        req.choose = self._choice_wanted(self._run_mode(), req.variants)    # Fill / Remove ×n: the variant window (5.12.)
        if m is not None and m.key in SDXL_KEYS:      # SDXL (SX5): the checkpoint of the list under the chips, its Advanced rows
            name = sdxl.chosen(self.inv.sdxl_checkpoints() if getattr(self, "inv", None) is not None else [])
            p.checkpoint = name or p.checkpoint
            st = self._sdxl_run_values() if hasattr(self, "_sdxl_run_values") else sdxl.run_settings(name)
            req.clip_skip, req.prediction = workflows.clip_skip_value(st["clip_skip"]), str(st["prediction"])
            if st.get("hires") and getattr(self, "_hires_allowed", lambda: False)():    # SDXL only (user 9.12.)
                req.hires, req.hires_denoise = float(st["hires_factor"]), float(st["hires_denoise"])
                req.hires_method = st.get("hires_method", "pixel")
                if req.hires_method == "model" and not getattr(self, "_hires_model_there", lambda: False)():
                    req.hires_method = "pixel"     # 4x-UltraSharpV2 missing: Lanczos (the grey note in the window says so)
            # RescaleCFG comes with the preset only (the v-prediction one), no field of its own (user 3.12.)
            md = self._sdxl_models_dir_known() if hasattr(self, "_sdxl_models_dir_known") else None
            req.rescale = sdxl.rescale(name, md)
            req.custom = self._custom_run(name, md, wf_path)
            if req.custom and req.custom.get("workflow"):
                req.workflow = req.custom.pop("workflow")     # the graph of the file's family (CM4)
        elif (m is None or not m.negative) and not (hasattr(self, "_neg_variant") and self._neg_variant() is not None):
            # only Custom model shows a negative prompt (user 2.11. / 30.11. / 3.12.; Anima in it, CM5), and Z-Image Base (9.12.)
            p.negative = ""
        req.scribble = self.v_mode.get() == "scribble"      # its own tab since plan B (10.11.)
        req.autosave = self._autosave_meta()          # "Save every image from these modes automatically" (user 4.12.)
        # ×n one after the other (user 24.11., A), Fill, Remove and Expand too (user 28.11.: "x3 dass 3 bilder erzeugt werden",
        # each with its own row, ✕ and ↻)
        req.one_by_one = self.v_mode.get() in ("sketch", "scribble", "multi_edit", "inpaint", "remove", "outpaint")
        req.scribble_object = bool(req.scribble and spec is not None and spec.scribble_object_mask)   # MiniMax (user 21.11.)
        req.fill_object = bool(spec is not None and spec.fill_object_mask and req.mode == "inpaint" and not req.remove)   # Qwen (user 21.11.)
        req.remove_fix = bool(spec is not None and spec.remove_fix and self.v_mode.get() == "remove")   # kanten-1B (8.12.)
        req.blend_outside = bool(spec is not None and spec.blend_outside and req.mode == "inpaint")   # Flux 3 (user 8.12.)
        req.fill_empty = spec.fill_empty if (spec is not None and req.mode == "inpaint") else ""     # Qwen, Flux 3 (7.12.)
        req.fill_box = bool(spec is not None and spec.fill_box and req.mode == "inpaint")    # Flux 3 Fill: the box <obj_1> (plan B step 4)
        req.fill_flat = bool(spec is not None and spec.fill_flat and req.mode == "inpaint")  # Ideogram 4.6 Fill: flat, no red outline (10.12.)
        if self.v_mode.get() == "layout":      # Layout to Image (LB1): the drawn boxes and the model's KJNodes builder
            # a copy: a queued click keeps the boxes of the moment it was clicked (Layout to Image queues since 2.12.)
            req.box_layout, req.layout_builder = copy.deepcopy(self._layout_get()), self._layout_builder()
            req.layout_compact = bool(self._ly_view()["compact"])
        return req

    def _doc_tag(self) -> str:
        """Model and options for the name of an upscaled document: "Flux3Klein x1.5 SeedVR2 Restore0.8"."""
        m = self._model()
        parts = [re.sub(r'[\\/:*?"<>|]+', "", m.label) if m else "AI"]
        if self.v_mode.get() == "upscale":
            parts.append(f"x{self._scale():g}")
        for var, st in zip(self.stage_vars, self._stages()):
            if var.get():
                parts.append(st["label"].split()[0])
        if self._has_lora_switch() and self.v_turbo.get():
            try:
                parts.append(f"{self._lora_label().split()[0]}{float(self.v_lora_str.get()):.2g}")
            except (tk.TclError, ValueError):
                pass
        try:
            if self._run_mode() in SCALE_MODES and float(self.v_detail.get()) < 0.995:
                parts.append(f"mix{round(float(self.v_detail.get()) * 100)}")
        except (tk.TclError, ValueError):
            pass
        return " ".join(parts)

    def _layer_prefix(self) -> str:
        """The name the result layers start with (presets are hidden): "Qwen Image 2.1 Fill", then " #<running number>"."""
        m = self._model()
        name, short = (m.label if m else "AI"), SHORT_MODES.get(self.v_mode.get(), self.v_mode.get())
        return name if short in name.split() else f"{name} {short}"      # "Fibo 2.0 Edit Turbo" + Edit stays "Fibo 2.0 Edit Turbo"

    def _stages_off(self) -> list[str]:
        """Node ids of the second and third switchable stage when their checkboxes are off (the first one is stage_on)."""
        st = self._stages()
        return [s["id"] for s, var in zip(st[1:], self.stage_vars[1:]) if not var.get()]

    def _show_variants(self):
        """The grey piece on the right of Generate says how many pictures a run makes: "×3 ▾", also "×1 ▾" (user 30.10.)."""
        try:
            n = int(self.v_variants.get())
        except (TypeError, ValueError, tk.TclError):
            n = 1
        self.w_variants.configure(text=f"×{n} ▾")
        self._fit_go_row()          # its natural width may change with the number

    def _variants_menu(self):
        """A click on the piece beside Generate: the choice 1 to 8 (Fill and Remove 1 to 3), opening under it."""
        b = self.w_variants
        m = self.m_variants
        m.delete(0, "end")
        for n in range(1, self._choice_limit() + 1):        # Fill and Remove: at most 3 (user 7.12.)
            m.add_radiobutton(label=str(n), value=n, variable=self.v_variants)
        self.m_variants.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    # ---------- Generate while a run is on: "Add to queue" (docs/plan/generate-queue.md, step 1) ----------

    def _something_runs(self) -> bool:
        """A run of this window or the queue (a batch, queued Generate clicks) is on: Generate queues instead of running."""
        return bool(getattr(self, "_running", False)) or self._batch_busy()

    def _queue_refusal(self) -> str:
        """Why Generate can't wait in the queue with this function ("" = it can). User 23.11. evening (choice D): only
        Refine, Upscale, Edit and Text to image (Layout to Image too since 2.12.), and only behind the same function (the
        model may differ); Fill, Remove,
        Expand need the selection of the moment the run starts (user 22.11.), Insert reference too; Multi Edit, Sketch and
        Scribble never queue."""
        mode = self.v_mode.get()
        fn = FN_NAMES.get(mode, mode)          # as the picker names it (user 25.11.)
        if mode in ("inpaint", "remove", "outpaint"):
            return QUEUE_LOCKED.format(fn=fn)
        try:
            if mode != "bbox_prompt" and self._bbox_on():
                return QUEUE_NO_BBOX
        except Exception:
            pass
        if mode not in QUEUE_WINDOW_MODES or self._run_mode() not in jobqueue.QUEUE_MODES:
            return QUEUE_LOCKED.format(fn=fn)
        other = sorted(m for m in self._open_modes() if m != mode)
        locked = [m for m in other if m not in QUEUE_WINDOW_MODES]      # Fill, Remove …: what runs can't wait in the queue itself
        if locked:
            return QUEUE_NOTHING.format(run=QUEUE_FN_NAMES.get(locked[0], locked[0]))
        if other:
            return QUEUE_OTHER_FN.format(run=QUEUE_FN_NAMES.get(other[0], other[0]))
        return ""

    def _open_modes(self) -> set:
        """The functions that run or wait now: the direct run of this window (its window mode) and the batches and queued
        Generate clicks of the queue (their run mode; for the four queue functions it is the window mode)."""
        modes = set()
        if getattr(self, "_running", False):
            modes.add(str(getattr(self, "_run_wmode", "") or ""))
        runner = getattr(self, "runner", None)
        try:
            if runner is not None:
                modes |= set(runner.open_modes())
        except Exception:
            pass
        modes.discard("")
        return modes

    def _enqueue(self, rest: int = 0, shared: dict | None = None) -> str:
        """Generate while a run is on (user 22.11., choice A): the picture of the document in front and every setting are
        taken now and wait in the queue as a "batch" of its own (×n = n jobs); each result comes as a new layer (Upscale: a
        new document), and Undo hides it again. rest: a direct Generate with ×n has just started its first picture; the
        other rest pictures wait here as jobs of their own (user 23.11., choice A). Returns the batch id ("" = none)."""
        jobqueue.qlog(self.bridge, "q_click", rest=rest)
        reason = self._queue_refusal()
        if reason:
            self._status(reason, error=True)
            return
        if not rest and time.monotonic() - getattr(self, "_stop_armed", 0.0) < STOP_GUARD_S:
            return                  # a double click on Generate: the second click comes right after the run started
        try:
            req = self._request()
            n = rest or max(1, int(self.v_variants.get()))
        except (tk.TclError, ValueError) as e:
            self._status(f"Invalid value: {e}", error=True)
            return
        seed = req.params.seed
        if rest and seed is not None and int(seed) >= 0:       # a fixed seed: the direct picture has it, these the next ones
            req.params.seed = (int(seed) + 7919) % (2**31)
        req.preset = self._layer_prefix()
        runs = dict(self.state.get("runs", {}))
        short = SHORT_MODES.get(self.v_mode.get(), self.v_mode.get())
        if req.preset:      # n running numbers, one per job ("Refine 7", "Refine 8")
            req.run_no = int(runs.get(req.preset, 0)) + 1
            runs[req.preset] = req.run_no + n - 1
            req.group_name = f"{short} {req.run_no}"
        m = self._model()
        label = self._fn_label()
        spec = jobqueue.BatchSpec(request=req, source=jobqueue.SOURCE_ACTIVE, dry_run=False, kind=jobqueue.K_GENERATE,
                                  copies=n, label=label, model=m.label if m else "", shared=shared)
        try:
            bid = self.runner.start_batch(spec)
        except (ValueError, BridgeError) as e:
            self._status(str(e), error=True)
            return
        self.state["runs"] = runs
        try:
            self._save_state(req)
        except Exception:
            pass
        if not rest:            # a Generate clicked while a run is on: a new run of this window (rest: the same click)
            self._new_own_run()
        self._mark_epoch(bid)
        self._batch_mine = getattr(self, "_batch_mine", set()) | {bid}
        try:            # the history entry of each job is written when it is done, with the prompt its writer wrote
            settings = self._collect()
            self._queued_hist = dict(getattr(self, "_queued_hist", {}) or {})
            self._queued_hist[bid] = runhistory.entry(req.group_name or short, m.label if m else "", settings,
                                                      llm=settings.get("prompt", "") if self._written_active() else "")
        except (tk.TclError, ValueError, TypeError):
            pass
        if rest:
            self._status(VARIANTS_QUEUED.format(n=n))
        else:
            self._status(f"Added to the queue: {label}" + (f" ×{n}" if n > 1 else "") + ".")
        self._batch_sync()
        self._queue_dirty()
        return bid

    def _fn_label(self) -> str:
        """Function and model of the settings now ("Refine Image · Qwen Image 2.1"): the queue window's Function column, with
        the function as the picker names it (user 25.11.)."""
        short = FN_NAMES.get(self.v_mode.get(), self.v_mode.get())
        m = self._model()
        return f"{short} · {m.label}" if m else short

    def _queued_done(self, job: dict):
        """A job of a queued Generate is done: its run goes in front of the last runs (the clock), with the prompt its
        writer wrote and its own group name."""
        e = (getattr(self, "_queued_hist", None) or {}).get(job.get("batch_id"))
        seen = self._queued_seen = getattr(self, "_queued_seen", set())
        if not e or job.get("id") in seen:
            return
        seen.add(job.get("id"))
        e = dict(e)
        if job.get("group"):
            e["title"] = job["group"]
        if str(job.get("written") or "").strip():
            e["llm"] = str(job["written"]).strip()
        runhistory.add(cfgmod.HISTORY_FILE, e)

    def generate(self):
        jobqueue.qlog(self.bridge, "q_generate_click")
        if self.v_mode.get() == "layout" and not self._layout_get()["boxes"]:
            self._status(LAYOUT_EMPTY, error=True)      # Layout to Image without a box is Text to image: no run (LB1)
            self.open_layout()
            return
        if self._choice_blocks(show=True):     # the variant window waits for a choice (G46, user 8.12.)
            return
        self._reroll_on_click()             # "Reroll every run" (30.11.): a new writer seed per click, the queue keeps it
        if self._something_runs():          # Add to queue (user 22.11.; replaces "Generate locked while a batch is on", 12.11.)
            self._enqueue()
            return
        if self.worker and self.worker.is_alive():
            return
        if self._blocked_by_batch():
            return
        if self._needs_description() and not self.t_prompt.get("1.0", "end").strip():
            # an empty prompt fills the margin with unrelated things (A/B test 29.10.): no run, say what to do
            m = self._model()
            self._status(f"{m.label if m else 'This model'} needs a description of the surroundings: "
                         "click Describe or type one.", error=True)
            return
        if self.v_mode.get() == "sketch" and not self.t_prompt.get("1.0", "end").strip():
            self._status(models.NO_STYLE, error=True)       # Sketch to image without a style or text: no run (plan B, 10.11.)
            return
        try:
            req = self._request()
        except (tk.TclError, ValueError) as e:
            self._status(f"Invalid value: {e}", error=True)
            return
        rest = self._variants_rest(req)
        if rest:
            req.variants = 1        # ×n: this picture now, the others as jobs of their own in the queue (user 23.11.)
        req.preset = self._layer_prefix()
        if req.preset:   # running number per model and function, kept between sessions
            runs = dict(self.state.get("runs", {}))
            req.run_no = int(runs.get(req.preset, 0)) + 1
            runs[req.preset] = req.run_no
            req.group_name = f"{SHORT_MODES.get(self.v_mode.get(), self.v_mode.get())} {req.run_no}"   # "Fill Selection 3"
            self.state["runs"] = runs
        self._run_number = (req.preset, req.run_no) if req.preset else None    # given back when nothing ran (G30)
        self._save_state(req)
        self._history_begin(req)
        if getattr(self, "_fprev_on", False):   # the run ends the feather preview first (Bridge._run): the button follows
            if getattr(self, "_fprev_after", None):
                self.root.after_cancel(self._fprev_after)
                self._fprev_after = None
            self._fprev_on, self._fprev_dirty = False, None
            self.b_fprev.configure(text="Show feather")
        self._new_own_run()             # ↻ of earlier runs ends here (user 28.11.)
        self._choice_settle()           # the variant window of the run before closes (a shown variant stays, user 5.12.)
        self._run_epoch = self._retry_epoch
        self._running = True
        self._status_stale = True      # the first progress of this run clears what the status line said before (_poll)
        self._run_req_mode = "remove" if req.remove else req.mode     # Undo after it: a history snapshot (not Upscale)
        self._other_pc = self._other_photocraft()       # a second PhotoCraft open: the hint after the run (gui.py, 16.11.)
        self._run_label = self._model_label()           # the bar names the model of this run, not one picked meanwhile (window test E)
        self._run_fn = self._fn_label()                 # the queue window's Function of this run (window test 23.11.)
        self._run_fn_base = self._run_fn                # ... without "· 1/3": the label of a ↻ of one of its variants
        self._run_wmode = self.v_mode.get()             # only this function may wait in the queue meanwhile (user 23.11., D)
        self._run_doc, self._run_t0 = "", time.time()   # its Document (set by the worker) and start: the row stays when it ends
        self._run_placed = None                         # the result layer of this run, for Undo (set by the worker)
        self.w_variants.configure(state="disabled")     # part of Generate: grey while a run is on
        self._sync_history_buttons()
        self._go_stop(True)
        self.bridge.reset_cancel_all()
        self._reset_progress()

        def progress(f, msg, phase="", phase_fraction=-1.0, elapsed=0.0):
            self.events.put(("progress", (f, msg, phase, phase_fraction, elapsed)))
        self.bridge.on_preview = lambda im: self.events.put(("preview", im))

        runs = sweep_requests(req, parse_list(self.v_cmp_res.get(), int), parse_list(self.v_cmp_ctx.get(), float))
        if len(runs) > 1:
            if req.params.seed is None or req.params.seed < 0:
                req.params.seed = random.randint(0, 10**8 - 1)   # one seed for the whole series: only the value differs

        # runs that follow one another (variants of Upscale / Refine, a comparison): Generate says "Stop run", "Stop batch" beside it
        seq = (req.mode in SCALE_MODES or req.one_by_one) and int(req.variants) > 1
        if self._stop_batch_for(len(runs), seq, rest):
            self._show_stop_all(True)
        # ×n one after the other: the queue window shows a row per variant at once (user 24.11. evening, choice C)
        self._run_seq = int(req.variants) if seq and len(runs) == 1 else 0
        self._run_single = len(runs) == 1               # a comparison series keeps no ↻ (each value is a run of its own)
        self.bridge.seq_rows = []
        self._seq_base = None          # where the block of variant rows stands in the queue window (gui_queuewin.py)

        def work():
            jobqueue.qlog(self.bridge, "q_direct_begin")
            try:
                self._run_doc = self._active_doc_name()      # the queue window's Document of this run (user 23.11.)
            except Exception:
                pass
            try:
                total = docs = 0
                res = None
                handed = False
                t_start = time.monotonic()
                for k, rq in enumerate(runs):
                    if self.bridge.cancel_all_requested():
                        raise Cancelled()
                    if len(runs) > 1:
                        self.events.put(("progress", (0.0, f"Comparison {k + 1}/{len(runs)}: {rq.label}", "prepare", -1.0, 0.0)))
                    try:
                        res = self.bridge.run(rq, progress)
                    except Cancelled:
                        if len(runs) == 1 or self.bridge.cancel_all_requested():
                            raise
                        continue          # "Stop" ends this comparison run only
                    total += len(res["layers"])
                    docs += int(res.get("documents") or 0)      # Upscale: new documents, no layers
                if res is not None and len(runs) == 1 and res.get("layers"):
                    # Undo hides this result like a queued one (user 23.11.: "jedes undo blendet die zuletzt generierte
                    # ebene aus"); a comparison series keeps the snapshot
                    self._run_placed = {"doc": self._run_doc, "layer": res.get("group") or res["layers"][0],
                                        "name": f"{req.preset} #{req.run_no}" if req.preset else "",
                                        "scribble": res.get("scribble_layer")}
                if res is None:
                    raise Cancelled()
                choose = int(res.get("choose") or 0) if len(runs) == 1 else 0     # Fill / Remove: the window places one
                self.events.put(("vgl", res.get("vgl", "")))
                self.events.put(("seed", res.get("seed")))
                self.events.put(("lastrun", {"mode": "remove" if req.remove else req.mode, "seed": res.get("seed"),
                                             "doc": self._active_doc_name()}))      # Save image names the file after it (gui.py)
                seam = res.get("seam")     # the seam correction's A/B: the tone jump of #1 in levels, before → after
                seam_text = f" · seam {seam[0]:.0f} → {seam[1]:.0f}" if seam else ""
                # how Scribble on photo found the scribble is no longer in the line (user 10.11.: it made the line too long, cut off)
                made = f"{choose} variants to choose from" if choose else made_text(total, docs)
                zoom = zoom_text(res.get("zoomed"), choose or max(1, total)) if len(runs) == 1 else ""
                self.events.put(("done", f"Done · seed {res['seed']} · {made}{seam_text} · {duration_text(time.monotonic() - t_start)}{zoom}"))
                handed = True
                if choose:
                    self.events.put(("choose", {"n": choose, "mode": "remove" if req.remove else req.mode,
                                                "doc": getattr(self, "_run_doc", "")}))
            except Cancelled:
                self.events.put(("done", "Cancelled."))
            except SameRun as e:            # G30: nothing was sent; a hint, no error
                self.events.put(("done", str(e)))
            except (BridgeError, ComfyError, PhotoCraftError, ValueError, OSError) as e:
                self.events.put(("done", f"Error: {e}"))
            except Exception as e:  # unexpected – show it instead of dying silently
                self.events.put(("done", f"Unexpected error: {type(e).__name__}: {e}"))
            finally:
                if req.choose and len(runs) == 1 and not handed:      # stopped or failed: the variants done so far are not lost
                    try:
                        n_left, _layer = self.bridge.variant_finish()
                        if n_left:
                            self.events.put(("choose", {"n": n_left, "mode": "remove" if req.remove else req.mode,
                                                        "doc": getattr(self, "_run_doc", "")}))
                    except Exception:
                        pass
                if shared is not None and not shared["done"].is_set():
                    self.bridge.on_taken = None     # no picture (an error before the export): the variants export their own
                    shared["done"].set()
                keep = getattr(self, "_run_retry", None)
                if keep is not None and self.bridge.on_taken is keep.get("capture"):
                    self.bridge.on_taken = None     # never let a queue job's export land in this run's ↻
        self._run_rest_bid = None          # the variants of this run in the queue: Stop batch ends them with it
        shared = None
        if rest:        # queued before the run starts: begin() of the check must not meet the run's own (Scribble layer)
            self._direct_pending = True         # the queue waits for this run (gate in gui.py)
            if jobqueue.needs_picture(req.mode, req):
                # the variants take the picture this run exports, not one of their own: the run waited for that second
                # export (window test 23.11. evening: "wenn ich 2 varianten starte, dann starten sie erst nach einer pause")
                shared = {"done": threading.Event(), "pic": None, "index": None, "name": ""}

                def taken(pic, index, name, shared=shared):
                    shared.update(pic=pic.copy(), index=index, name=name)
                    shared["done"].set()
                self.bridge.on_taken = taken
            self._run_rest_bid = self._enqueue(rest, shared=shared)
            if not self._run_rest_bid and shared is not None:
                self.bridge.on_taken = None
            if self._run_rest_bid:      # ×3: this run is 1/3, its queued pictures 2/3 and 3/3 (window test 23.11. late)
                self._rest_of = dict(getattr(self, "_rest_of", {}) or {})
                self._rest_of[self._run_rest_bid] = rest + 1
                self._run_fn = f"{self._run_fn} · 1/{rest + 1}"
        self._run_retry = keep = self._retry_keep(req, runs)
        if keep is not None and jobqueue.needs_picture(req.mode, req):
            prev = self.bridge.on_taken         # the variants' hand-over (above) still gets the picture

            def capture(pic, index, name, keep=keep, prev=prev):
                keep.update(pic=pic.copy(), index=index, name=name)
                if prev is not None:
                    prev(pic, index, name)
            self.bridge.on_taken = capture
            keep["capture"] = capture
        try:
            self.worker = threading.Thread(target=work, daemon=True)
            self.worker.start()
        finally:
            self._direct_pending = False
        self._ahead_start()         # "N jobs of others ahead" while the job waits at ComfyUI (gui_batch.py)

    def _retry_keep(self, req, runs) -> dict | None:
        """What ↻ in the queue window needs to send a cancelled or failed direct run again (window test 23.11. late: after
        "Stop batch" only the queued picture had ↻): its settings and, filled by the run's export, its picture with the
        document. Only for a function that can wait in the queue, one picture, no comparison series; None otherwise."""
        try:
            if self._queue_refusal() or len(runs) != 1 or int(req.variants or 1) != 1:
                return None
            m = self._model()
            return {"req": copy.deepcopy(req), "label": self._fn_label(), "model": m.label if m else "",
                    "pic": None, "index": None, "name": ""}
        except Exception:
            return None

    # ---------- ↻ only for a short while (user 28.11.) ----------

    def _new_own_run(self) -> None:
        """A new run of this window starts (Generate, Add to queue, a batch; not ↻): ↻ of everything before ends, and the
        pictures kept for it are let go (user 28.11.: "solang noch nichts weiteres in die queue geladen wurde")."""
        self._retry_epoch = getattr(self, "_retry_epoch", 0) + 1
        try:
            self.runner.forget_plans()
        except Exception:
            pass
        getattr(self, "_queue_dirty", lambda: None)()       # the open queue window drops the old ↻ at once (F3, 28.11.)

    def _mark_epoch(self, bid: str, epoch: int | None = None) -> None:
        """A queued batch of this window belongs to the run started last (its ↻ ends with the next one)."""
        if bid:
            self._batch_epoch = dict(getattr(self, "_batch_epoch", {}) or {})
            self._batch_epoch[bid] = getattr(self, "_retry_epoch", 0) if epoch is None else epoch

    def _retry_alive(self, d: dict | None) -> bool:
        """↻ on the row of a direct run: only until this window starts its next run."""
        return bool(d) and d.get("epoch", getattr(self, "_retry_epoch", 0)) == getattr(self, "_retry_epoch", 0)

    def _job_retry_alive(self, j: dict | None) -> bool:
        """↻ on a picture of a queued Generate of this window: only until its next run; a batch of the ⋯ menu keeps it."""
        if not j:
            return False
        ep = (getattr(self, "_batch_epoch", None) or {}).get(j.get("batch_id"))
        return ep is None or ep == getattr(self, "_retry_epoch", 0)

    def _doc_still_there(self, name: str, size) -> bool:
        """The run's document is open with the run's size (a ↻ result is placed with that size and place, user 28.11.).
        True when PhotoCraft can't be asked: placing checks again."""
        if not name or not size:
            return True
        try:
            pc = self.bridge.pc.connect()
            before = pc.session().get("active")
            try:
                return self.runner._find_open(name, None, list(size)) is not None
            finally:
                if before is not None and pc.session().get("active") != before:
                    pc.activate(before)
        except Exception:
            return True

    def _own_retry(self, d: dict) -> bool:
        """↻ on a row of a direct run that was cancelled or failed: the same settings and the same picture of the same
        document wait in the queue as a new job (as ↻ on a queued picture does). Text to image takes the document in front.
        A variant of any function (keep["plan"], user 28.11.) waits as a job of its own made from its run's plan."""
        keep = d.get("retry")
        if not keep or not self._retry_alive(d):
            return False
        if keep.get("plan") is not None:
            return self._plan_retry(d, keep)
        pic = keep.get("pic")
        if pic is not None and not self._doc_still_there(keep.get("name", ""), pic.size):
            d["retry"] = None
            self._status(jobqueue.PLAN_CHANGED, error=True)
            return False
        req = copy.deepcopy(keep["req"])
        runs = dict(self.state.get("runs", {}))
        if req.preset:          # a new running number, like every run ("Edit 8")
            req.run_no = int(runs.get(req.preset, 0)) + 1
            runs[req.preset] = req.run_no
            req.group_name = f"{SHORT_MODES.get(req.mode, req.mode)} {req.run_no}"
        shared = None
        if keep.get("pic") is not None:
            shared = {"done": threading.Event(), "pic": keep["pic"].copy(), "index": keep.get("index"), "name": keep.get("name", "")}
            shared["done"].set()
        spec = jobqueue.BatchSpec(request=req, source=jobqueue.SOURCE_ACTIVE, dry_run=False, kind=jobqueue.K_GENERATE,
                                  copies=1, label=keep["label"], model=keep["model"], shared=shared)
        try:
            bid = self.runner.start_batch(spec)
        except (ValueError, BridgeError) as e:
            self._status(str(e), error=True)
            return False
        self.state["runs"] = runs
        self._mark_epoch(bid, d.get("epoch"))
        self._batch_mine = getattr(self, "_batch_mine", set()) | {bid}
        d["retry"] = None           # its ↻ is used: the new job has its own row
        self._status(f"Added to the queue: {keep['label']}.")
        self._batch_sync()
        self._queue_dirty()
        return True

    def _plan_retry(self, d: dict, keep: dict) -> bool:
        """↻ on one variant (user 28.11.): it waits in the queue like a queued Generate, whatever the function, made from
        the run's own picture, mask and scribble with its own seed; only while the run's document is open at its size."""
        plan = keep["plan"]
        if not self._doc_still_there(plan["doc"], plan["size"]):
            d["retry"] = None
            self._status(jobqueue.PLAN_CHANGED, error=True)
            return False
        spec = jobqueue.BatchSpec(request=plan["req"], source=jobqueue.SOURCE_ACTIVE, dry_run=False,
                                  kind=jobqueue.K_GENERATE, label=keep.get("label", ""), model=keep.get("model", ""),
                                  plan=plan, plan_k=int(keep.get("k", 0)))
        try:
            bid = self.runner.start_batch(spec)
        except (ValueError, BridgeError) as e:
            self._status(str(e), error=True)
            return False
        self._mark_epoch(bid, d.get("epoch"))
        self._batch_mine = getattr(self, "_batch_mine", set()) | {bid}
        d["retry"] = None           # its ↻ is used: the new job has its own row
        self._status(f"Added to the queue: {keep.get('label', '')}.")
        self._batch_sync()
        self._queue_dirty()
        return True

    @staticmethod
    def _stop_batch_for(n_runs: int, seq: bool, rest: int) -> bool:
        """"Stop batch" beside "Stop run" from the start of a direct run: a comparison over several values, ×n one after
        the other in this run (Upscale, Refine, Sketch, Scribble, Multi Edit), or ×n whose other pictures wait in the queue
        (Edit ×3: picture 1 here, 2 and 3 queued; bug 26.11.: "only shows the stop run button, after i press this once it
        shows stop batch too")."""
        return n_runs > 1 or bool(seq) or rest > 0

    def _variants_rest(self, req) -> int:
        """A direct Generate with ×n of a function that can wait in the queue (user 23.11., choice A: "einzelne Einträge,
        die ich einzeln abbrechen kann"): how many pictures go to the queue after the first one (n - 1); 0 = one run as
        before (×1, Fill, Remove, Expand, Multi Edit with BBOX, a comparison over several values)."""
        try:
            n = int(req.variants or 1)
            if n < 2 or self._queue_refusal():
                return 0
            if len(sweep_requests(req, parse_list(self.v_cmp_res.get(), int), parse_list(self.v_cmp_ctx.get(), float))) > 1:
                return 0
        except (tk.TclError, ValueError, AttributeError):
            return 0
        return n - 1

    # ---------- Undo / Redo: result layers of queued runs and the history snapshot (docs/plan/generate-queue.md, choice B) ----------
    #
    # Two stacks, newest last. An entry is {"kind": "layers", "doc", "layer", "name"} (a queued result: Undo hides its layer or
    # group, Redo shows it again; no limit) or {"kind": "snap"} (where the history snapshot of a run of this window stands:
    # Bridge.undo_last / redo_last as before, one step). With no entry the snapshot rule of 18.11. decides alone (_last_step and
    # the bridge), as after a batch of the ⋯ menu.

    def _stacks(self) -> tuple[list, list]:
        if not hasattr(self, "_undo_stack"):
            self._undo_stack, self._redo_stack = [], []
        return self._undo_stack, self._redo_stack

    @staticmethod
    def _is_layers(e) -> bool:
        return isinstance(e, dict) and e.get("kind") == "layers"

    def _undo_new_run(self, mode: str, placed: dict | None = None):
        """A run of this window is done: its snapshot is the newest step back (Upscale takes none: a new document); older
        snapshot entries no longer count (the bridge keeps one), and the redo chain ends. placed: the result layer of a
        function that can wait in the queue (user 23.11.), and of Fill and Remove (user 23.11. late: "wenn ich nach remove
        "undo" mache, wird die jüngste ebene nicht ausgeblendet sondern gelöscht"): Undo hides it like a queued result, no
        snapshot step; Expand too since 28.11. (F2, choice B: the group is hidden, the larger canvas stays); Cut out keeps the snapshot."""
        undo, redo = self._stacks()
        undo[:] = [e for e in undo if self._is_layers(e)]
        redo.clear()
        self._run_placed = None
        if placed and placed.get("layer") is not None and mode in jobqueue.QUEUE_MODES + UNDO_HIDE_MODES:   # run modes:
            # Multi Edit, Sketch and Scribble run as "edit" and keep this Undo
            self._undo_push_layers(placed)
            return
        if mode != "upscale":
            undo.append({"kind": "snap"})

    def _undo_push_layers(self, d: dict):
        """A queued run placed its result layer (jobqueue "batch-placed"): Undo hides it next; the redo chain ends, also a
        snapshot's redo (it would bring back a state without this layer)."""
        undo, redo = self._stacks()
        entry = {"kind": "layers", "doc": str(d.get("doc") or ""), "layer": d.get("layer"), "name": str(d.get("name") or "")}
        if d.get("scribble") is not None:       # a direct Scribble on photo: Undo shows its scribble layer again
            entry["scribble"] = d.get("scribble")
        undo.append(entry)
        redo.clear()
        if getattr(self, "_last_step", None) == "undo":
            self._last_step = "stale"
        self._sync_history_buttons()

    def undo_edit(self):
        self._history_go("undo")

    def redo_edit(self):
        self._history_go("redo")

    def _pack_history_head(self):
        """Undo and Redo in the header (user 25.11.): left of the gear, a thin vertical line between them and the gear.
        Packed from the right, so after the gear: the line, Redo, Undo."""
        self.sep_history.pack(side="right", fill="y", padx=(10, 10), pady=4)     # more room on both sides (user 25.11.)
        self.b_redo.pack(side="right")
        self.b_undo.pack(side="right", padx=(0, 2))

    def _history_locked(self) -> bool:
        """A run or a batch is on: Undo and Redo are locked (user 24.11.)."""
        try:
            return bool(getattr(self, "_running", False) or self._batch_busy())
        except Exception:
            return bool(getattr(self, "_running", False))

    def _history_grey_click(self, e, step: str):
        """A click on the grey Undo or Redo (a grey ttk button calls no command): during a run the status line says why,
        like the key does (user 25.11., "Klick + Tooltip"). Grey for another reason (nothing to undo, a step on): silent."""
        b = e.widget
        try:
            if not b.instate(["disabled"]) or not (0 <= e.x < b.winfo_width() and 0 <= e.y < b.winfo_height()):
                return
        except tk.TclError:
            return
        if self._history_locked():
            self._history_go(step)

    def _history_go(self, step: str):
        on = self._history_locked()
        if on:          # also by a key while the buttons are grey (user 24.11.: Undo and Redo locked during a run)
            if getattr(self, "_running", False) or getattr(self.runner, "only_generate", False) or not self._blocked_by_batch():
                self._status(CUT_NOT_IN_RUN)       # (a batch of the ⋯ menu says so itself, _blocked_by_batch)
            return
        undo, redo = self._stacks()
        stack = undo if step == "undo" else redo
        top = stack[-1] if stack else None
        if not self._is_layers(top):
            self._history_step(self.bridge.undo_last if step == "undo" else self.bridge.redo_last, step)
            return
        if self.worker and self.worker.is_alive():
            return
        self._history_busy = True
        self._sync_history_buttons()
        bridge = self.bridge

        def work():
            try:
                res = bridge.set_result_visible(top, step == "redo")
                self.events.put(("undo-layer", (step, top, res)))
            except (BridgeError, PhotoCraftError) as e:
                self.events.put(("note-error", f"Error: {e}"))
            except Exception as e:
                self.events.put(("note-error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _undo_layer_done(self, step: str, entry: dict, res: str):
        """The answer of a layer step (the worker): the entry moves to the other stack, or goes when it can't be used."""
        undo, redo = self._stacks()
        src, dst = (undo, redo) if step == "undo" else (redo, undo)
        if src and src[-1] is entry:
            src.pop()
        name, doc = entry.get("name") or "the result", entry.get("doc") or "?"
        error = res in ("gone", "closed")
        if res == "ok":
            dst.append(entry)
            msg = f"Undo: “{name}” is hidden." if step == "undo" else f"Redo: “{name}” is visible again."
        elif res == "already":
            msg = f"“{name}” was {'hidden' if step == 'undo' else 'visible'} already: nothing changed."
        elif res == "gone":
            msg = f"“{name}” is no longer in “{doc}” (deleted or merged): nothing to {'hide' if step == 'undo' else 'show'}."
        else:
            msg = f"“{doc}” is not open any more: “{name}” stays as it is."
        self._history_busy = False
        self._status(msg, error=error)
        self._sync_history_buttons()
        self._batch_sync()

    def _undo_snap_done(self, step: str):
        """A snapshot step worked: its entry moves to the other stack."""
        undo, redo = self._stacks()
        src, dst = (undo, redo) if step == "undo" else (redo, undo)
        if src and not self._is_layers(src[-1]):
            src.pop()
        dst.append({"kind": "snap"})

    def _history_step(self, fn, step: str | None = None):
        if (self.worker and self.worker.is_alive()) or self._blocked_by_batch():
            return
        self._history_busy = True
        self._sync_history_buttons()
        step = step or ("undo" if fn == self.bridge.undo_last else "redo")

        def work():
            try:
                note = fn()
                self._last_step = step          # only after a step that worked: a failed one ("note-error") leaves it
                self.events.put(("undo-snap", step))
                self.events.put(("note", note))
            except (BridgeError, PhotoCraftError) as e:
                self.events.put(("note-error", f"Error: {e}"))
            except Exception as e:
                self.events.put(("note-error", f"Unexpected error: {type(e).__name__}: {e}"))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    # ---------- the last runs (the clock in the header, history.py) ----------

    def _history_begin(self, req):
        """Generate was clicked: keep every setting of the window for the history; written once the run is done."""
        try:
            settings = self._collect()
        except (tk.TclError, ValueError, TypeError):
            self._hist_run = None
            return
        m = self._model()
        title = req.group_name or SHORT_MODES.get(self.v_mode.get(), self.v_mode.get())
        self._hist_run = runhistory.entry(title, m.label if m else "", settings,
                                          llm=settings.get("prompt", "") if self._written_active() else "")   # loads back without the upsampler
        # what "Save image" writes into the file when it saves this run's picture (user 4.12.: the prompt loads from it)
        self._run_meta = imagemeta.make(model=self.v_model.get(), model_label=(models.SHORT.get(m.key) or m.label) if m else "",
                                        function=self.v_mode.get(), settings=settings, llm=self._hist_run.get("llm", ""),
                                        layout=copy.deepcopy(self._layout_get()) if self.v_mode.get() == "layout" else None)

    def _history_end(self, ok: bool):
        """The run is over: a finished one goes in front of the last runs; a cancelled or failed one is left out."""
        e, self._hist_run = getattr(self, "_hist_run", None), None
        if ok and e:
            runhistory.add(cfgmod.HISTORY_FILE, e)

    def _history_rows(self) -> list[tuple[str, object, str]]:
        """The rows of the list: "Erase history" first, then the last 20 runs, newest first (listpopup.py kinds)."""
        runs = runhistory.load(cfgmod.HISTORY_FILE)
        rows = [("Erase history", self.erase_history, "action" if runs else "disabled")]
        rows += [(runhistory.label(e), lambda e=e: self.load_history(e), "item") for e in runs]
        if not runs:
            rows.append(("No runs yet.", None, "disabled"))
        return rows

    def _history_menu(self):
        """"History" in the ⋯ menu (the clock in the footer until 24.11. evening): the list of the last runs above the menu
        button; with the mouse wheel and a scroll bar when it is long. Picked again while it is open, it closes."""
        old, self._history_popup = self._history_popup, None
        if old is not None and not old.closed:
            old.close()
            return
        self._history_popup = ListPopup(self.root, self.b_menu, self._history_rows(), scale=getattr(self, "ui", 1.0), above=True)

    def erase_history(self):
        runhistory.clear(cfgmod.HISTORY_FILE)
        self._status("History erased.")

    def load_history(self, e: dict, keep_seed: bool = False):
        """A run from the clock's menu back into the window: every setting, a new seed, the text model's prompt with Enhance
        off when there was one (user 30.10.). Nothing starts; Ctrl+Z in the prompt field brings the old text back.
        ``keep_seed``: the run's own seed (a picture dropped on PxC, "All settings": the same picture again)."""
        s = runhistory.settings_to_load(e)
        if keep_seed and "seed" in e.get("settings", {}):
            s["seed"] = e["settings"]["seed"]
        s.pop("reroll_every", None)     # a run from the history brings its text back: the checkbox stays as it is (30.11.)
        prompt, negative = str(s.pop("prompt", "")), str(s.pop("negative", ""))
        notes = self._apply_settings(s)
        self._turbo_baseline()      # the Turbo values of the run are startup values, like a click of the switch (27.11.)
        if str(self.t_prompt.cget("state")) == "disabled":      # Remove object: the field is empty, the text is kept aside
            self._prompt_kept = prompt
        else:
            self.t_prompt.edit_separator()
            self.t_prompt.delete("1.0", "end")
            self.t_prompt.insert("1.0", prompt)
            self.t_prompt.edit_separator()
        self.t_neg.delete("1.0", "end")
        self.t_neg.insert("1.0", negative)
        # Sketch: the prompt the upsampler wrote runs as it is, not expanded a second time (user 10.11., way A)
        self._written_for = self.v_model.get() if (e.get("llm") and self.v_mode.get() in ("sketch", "scribble")) else ""
        self._update_prompt_hint()
        name = e.get("title") or "the run"
        if notes:
            self._status(f"Loaded “{name}”, but: {', '.join(notes)}.", error=True)
        elif keep_seed:
            self._status(f"Loaded “{name}” with its seed. Click Generate to run it.")
        else:
            self._status(f"Loaded “{name}” with a new seed. Click Generate to run it.")

    # ---------- settings from a saved picture (imagemeta.py; user 4.12., docs/plan/ausgabe-speichern.md) ----------

    def _meta_setup_dnd(self) -> bool:
        """A picture dropped anywhere on the window (not on the reference slots, they take it as a reference) loads its
        settings. Needs the optional package tkinterdnd2, like the slots; the menu row "Load from image…" works without.
        tkinterdnd2 gives its methods to every widget but not to a plain tk.Tk (only to its own TkinterDnD.Tk): the root
        had no drop_target_register, the AttributeError was swallowed and no drop ever reached PxC (window test 7.12., G37).
        The root's class gets the methods here."""
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD
            TkinterDnD._require(self.root)
            if not isinstance(self.root, TkinterDnD.DnDWrapper):
                self.root.__class__ = type("DnDRoot", (self.root.__class__, TkinterDnD.DnDWrapper), {})
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<DropEnter>>", self._meta_drop_enter)
            self.root.dnd_bind("<<Drop>>", self._meta_on_drop)
            self._dnd_log(f"window drop target: on (hwnd {self.root.winfo_id()})")
            return True
        except Exception as e:
            self._dnd_log(f"window drop target: OFF ({type(e).__name__}: {e})")
            return False

    def _dnd_log(self, text: str):
        """data/exchange/dnd.log (G37, 9.12.: a drop on the window did nothing on PC A and PC B, the test could not show
        why): the setup and every drop that reaches PxC, the last 200 lines."""
        try:
            path = cfgmod.EXCHANGE_DIR / "dnd.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text(encoding="utf-8").splitlines()[-199:] if path.exists() else []
            lines = old + [time.strftime("%Y-%m-%d %H:%M:%S ") + text]
            path.write_text("".join(x + "\n" for x in lines), encoding="utf-8")
        except OSError:
            pass

    def _meta_drop_enter(self, event):
        self._dnd_log(f"enter over {getattr(event, 'widget', '?')} types {getattr(event, 'types', '?')}")
        return getattr(event, "action", "copy")

    def _meta_on_drop(self, event):
        self._dnd_log(f"drop over {getattr(event, 'widget', '?')}: {str(getattr(event, 'data', ''))[:200]}")
        try:
            paths = [Path(p) for p in self.root.tk.splitlist(event.data)]
        except Exception:
            from .refslots import parse_drop_data
            paths = parse_drop_data(str(getattr(event, "data", "")))
        if paths:
            x, y = getattr(event, "x_root", None), getattr(event, "y_root", None)
            self.root.after_idle(lambda: self.load_from_image(paths[0], at=(x, y) if x is not None else None))
        return getattr(event, "action", "copy")

    def load_from_image_dialog(self):
        """"Load from image…" in the ⋯ menu: pick a picture PxC saved."""
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.root, title="Load settings from an image",
                                          filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")])
        if path:
            self.load_from_image(Path(path))

    def load_from_image(self, path, at=None):
        """A picture with PxC's settings inside: ask "Only the prompt" or "All settings" (user 4.12.) in the small modal window
        "Load settings", docked at the top beside PxC like the other small windows (window test 7.12., G37); a picture
        without them only gets a note. ``at`` (the drop point) is no longer used: the window has its fixed place."""
        data = imagemeta.read(path)
        if data is None:
            self._status(LOAD_IMAGE_NONE.format(name=Path(path).name), error=True)
            return
        name = Path(path).name

        def close():
            w, self._load_win = getattr(self, "_load_win", None), None
            if self._alive(w):
                try:
                    w.grab_release()
                except tk.TclError:
                    pass
                w.destroy()

        def pick(everything: bool):
            close()
            self._meta_load(data, name, everything=everything)
        close()                         # a second drop replaces the open question
        win, body = self._small_window(LOAD_IMAGE_TITLE, close, at="settings")
        self._load_win = win
        ttk.Label(body, text=LOAD_IMAGE_FROM.format(name=name), style="SetText.TLabel", wraplength=self._px(320),
                  justify="left").pack(anchor="w")
        row = self._button_row(body)
        full_ok = data.get("function") in savefile.AUTO_MODES or bool(data.get("settings"))
        self.b_load_prompt = ttk.Button(row, text=LOAD_IMAGE_PROMPT, style="SetSmall.TButton", command=lambda: pick(False))
        self.b_load_prompt.pack(side="left")
        self.b_load_all = ttk.Button(row, text=LOAD_IMAGE_ALL, style="SetSmall.TButton", command=lambda: pick(True),
                                     state="normal" if full_ok else "disabled")
        self.b_load_all.pack(side="left", padx=(8, 0))

        def modal():
            if self._alive(win) and win is getattr(self, "_load_win", None):
                try:
                    win.grab_set()      # modal: PxC waits for the answer (✕ or Escape closes it)
                except tk.TclError:     # not viewable yet (X11): once more a moment later
                    later(win, 200, modal)
        later(win, 750, modal)          # after _side_visible (700 ms) at the latest the window is on screen

    def _meta_load(self, data: dict, name: str, everything: bool):
        prompt = imagemeta.prompt_of(data)
        if not everything:
            if str(self.t_prompt.cget("state")) == "disabled":      # Remove object: no prompt field
                self._prompt_kept = prompt
            else:
                self.t_prompt.edit_separator()
                self.t_prompt.delete("1.0", "end")
                self.t_prompt.insert("1.0", prompt)
                self.t_prompt.edit_separator()
            self._update_prompt_hint()
            self._status(f"Loaded the prompt of “{name}”.")
            return
        key = str(data.get("model") or "")
        if key and key != self.v_model.get() and any(m.key == key for m in models.MODELS):
            self.v_model.set(key)
            self._on_model()
        is_layout = bool(data.get("layout") and data.get("function") == "layout")
        if is_layout:
            self._layout_set(data["layout"])       # Layout to image brings its boxes back (user 4.12.)
        self.load_history({"title": name, "settings": dict(data.get("settings") or {}), "llm": str(data.get("llm") or "")},
                          keep_seed=True)
        if is_layout and self.v_mode.get() == "layout":
            self.open_layout()          # and opens its window with them (user 9.12.: "soll sich ... das layout to image fenster öffnen")

    # ---------- feather preview ----------

    def toggle_feather_preview(self, show: bool | None = None):
        """Show feather / Hide feather: the bridge shows the soft edge as Quick Mask in PhotoCraft and brings the user's
        selection back afterwards. Runs in the worker like undo (PhotoCraft is busy for a moment)."""
        show = (not getattr(self, "_fprev_on", False)) if show is None else show
        if self._blocked_by_batch():
            return
        if self.worker and self.worker.is_alive():
            if getattr(self, "_fprev_on", False):
                self._fprev_dirty = show   # a shown preview is busy: done once the worker is free (see _feather_done)
            return
        try:
            req = self._request()
        except (tk.TclError, ValueError) as e:
            self._status(f"Invalid value: {e}", error=True)
            return
        self._fprev_dirty = None
        self.b_fprev.configure(state="disabled")

        def work():
            try:
                msg = self.bridge.show_feather(req) if show else self.bridge.hide_feather()
                self.events.put(("feather", (self.bridge.feather_shown, msg, False)))
            except (BridgeError, PhotoCraftError) as e:
                self.events.put(("feather", (self.bridge.feather_shown, f"Error: {e}", True)))
            except Exception as e:
                self.events.put(("feather", (self.bridge.feather_shown, f"Unexpected error: {type(e).__name__}: {e}", True)))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _refresh_feather_preview(self):
        """A setting changed while the preview is shown: show it anew, once the slider has stopped for a moment."""
        if not getattr(self, "_fprev_on", False):
            return
        if getattr(self, "_fprev_after", None):
            self.root.after_cancel(self._fprev_after)
        self._fprev_after = self.root.after(400, lambda: (setattr(self, "_fprev_after", None),
                                                          self.toggle_feather_preview(show=True)))

    def _feather_done(self, shown: bool, msg: str, error: bool):
        self._fprev_on = shown
        self.b_fprev.configure(text="Hide feather" if shown else "Show feather", state="normal")
        if msg:
            self._status(msg, error=error)
        pending, self._fprev_dirty = getattr(self, "_fprev_dirty", None), None
        if pending is not None and shown:    # the slider moved (show anew) or Hide was clicked while it was busy
            self.toggle_feather_preview(show=pending)

    def _same_run_undo_number(self):
        """G30: the run stopped before ComfyUI got it: its running number (the layer group's "Fill Selection 3") is given
        back, so the next run takes it."""
        pn, self._run_number = getattr(self, "_run_number", None), None
        if not pn:
            return
        runs = dict(self.state.get("runs", {}))
        if int(runs.get(pn[0], 0) or 0) == pn[1]:
            runs[pn[0]] = pn[1] - 1
            self.state["runs"] = runs

    def _set_last_seed(self, seed):
        """The seed of the run that just finished: the icon beside the seed field can put it back (user 1.11.)."""
        try:
            self._last_seed = int(seed)
        except (TypeError, ValueError):
            return
        self.b_last_seed.configure(state="normal")

    def random_seed(self):
        """The die beside the seed field: back to a random seed (-1)."""
        self.v_seed.set(-1)

    def _random_seed_show(self):
        """The die only while the seed is not -1 (a box being typed into that holds no number counts as -1)."""
        b = getattr(self, "b_random_seed", None)
        if b is None:
            return
        try:
            on = int(self.v_seed.get()) != -1
        except (tk.TclError, ValueError):
            on = False
        try:
            if on and not b.winfo_manager():
                b.grid(row=0, rowspan=2, column=4, sticky="nw", pady=(spacing.Keep(getattr(self, "_random_seed_pady", 0)), 0))
            elif not on and b.winfo_manager():
                b.grid_remove()
        except tk.TclError:
            pass

    def use_last_seed(self):
        """The icon beside the seed field: the next run uses the seed of the last one (same settings, same picture)."""
        if getattr(self, "_last_seed", None) is not None:
            self.v_seed.set(self._last_seed)

    def _cutout_ok(self, key: str) -> bool:
        """False only when ComfyUI was read and a file of the model is not there; not read yet (or not reachable): the click tries."""
        inv = getattr(self, "inv", None)
        return inv is None or all(inv.has(f) for f in workflows.CUTOUT_FILES[key])

    def _update_cut_button(self):
        """The Cut out button follows the moments that change it (a reading of ComfyUI, a run starts or ends): gui_pick."""
        self._update_pick_button()

    def _cut_lock_sync(self):
        """A run or a queue job starts or ends: the Cut out button and the Cut out icons of the slots follow (grey while
        something runs, user 23.11.: "während eines laufs soll kein cutout möglich sein")."""
        on = self._something_runs()
        self._update_cut_button()
        if on == getattr(self, "_cut_locked", False):
            return              # the slots are redrawn only when it changes
        self._cut_locked = on
        try:
            self._refs_redraw()
        except Exception:
            pass

    def stop(self):
        """Stop: the run, or the text model while it describes a picture (the LLM and Describe buttons, the slots' Describe);
        while a batch of the ⋯ menu is on, its picture at ComfyUI now (the next one follows, user 20.11.)."""
        if (self.worker and self.worker.is_alive()) or getattr(self, "_describing", False) or getattr(self, "_ref_busy", None):
            self.bridge.cancel()
            self._status("Cancelling…")
        elif self._batch_busy():
            job = self.runner.running_job
            if job:
                self.runner.cancel(job["id"])
                self._status("Cancelling…")
            else:
                self._status("No picture of the batch is running right now.")

    def _stop_click(self, batch: bool = False):
        """A click on the grey "Stop" / "Stop run" (batch=False) or "Stop batch" (user 20.11.): taken only STOP_GUARD_S after
        the run started, so a double click on Generate does not stop the run it just started. The keys stop at once."""
        if time.monotonic() - getattr(self, "_stop_armed", 0.0) < STOP_GUARD_S:
            return
        jobqueue.qlog(self.bridge, "q_stop_click", all=int(bool(batch)))
        (self.stop_all if batch else self.stop)()

    def _go_stop(self, on: bool):
        """Generate during a run (user 20.11., no Stop button any more): grey, "Stop" (or "Stop run" while "Stop batch" is
        shown), a click stops; afterwards blue "Generate" again. A text model run (Describe) makes it "Stop" too; it stays
        "Stop" while a run or a text model run is still on."""
        self._cut_lock_sync()
        if not on and (getattr(self, "_running", False) or getattr(self, "_describing", False)
                       or getattr(self, "_ref_busy", None) or self._batch_keeps_stop()):
            return
        if on and not self._anything_on():
            on = False          # nothing runs any more (a late "on", e.g. after a function switch): blue Generate (Fehler 4, 1.12.)
        row = self._queue_row_kind() if on else ""
        if row:
            self._go_queue_row(locked=row == "locked")
            self._log_go_row()
            return
        self._go_queueing = False
        self._grid_stop_run(False)
        self._grid_stop_all(bool(getattr(self, "_stop_all_wanted", False)) or (on and self._batch_busy()))
        batch = on and self.b_stop_all.winfo_manager() == "grid"
        try:
            if on:
                if not getattr(self, "_go_stopping", False):
                    self._stop_armed = time.monotonic()       # the double-click guard starts when Generate turns into Stop
                self.b_go.configure(text=GO_STOP_RUN_TEXT if batch else GO_STOP_TEXT, width=GO_WIDTH_CH, style="GoStop.TButton",
                                    command=self._stop_click, state="normal")
                if self.w_variants.winfo_manager():
                    self.w_variants.grid_remove()           # the variants piece is gone while a run is on (user 20.11.)
            else:
                self.b_go.configure(text="Generate", width=GO_WIDTH_CH, style="Accent.TButton", command=self.generate, state="normal")
                if not self.w_variants.winfo_manager():
                    self.w_variants.grid()
                if not getattr(self, "_running", False):
                    self.w_variants.configure(state="normal")       # grey in the locked queue row (user 23.11.)
        except (tk.TclError, AttributeError):
            return
        tt = getattr(self, "tt_go", None)
        if tt is not None:
            tt.text = (GO_STOP_RUN_TIP if batch else GO_STOP_TIP) if on else GO_TIP
        self._go_stopping = on
        self._fit_go_row()
        self._log_go_row()

    def _stop_all_shown(self) -> bool:
        """"Stop all" in the "Add to queue" row: with a batch or variants, or when something of the window waits (A2)."""
        return bool(getattr(self, "_stop_all_wanted", False)) or self._own_waiting()

    def _own_waiting(self) -> bool:
        """Something of this window waits behind what runs now (A2, user 1.12.): a queued Generate click (or the variants
        of a direct run) while the window's own run is on, or a waiting picture of such a click while one of them runs."""
        bids = set(self._own_generate_batches())
        rest = getattr(self, "_run_rest_bid", None)
        if rest:
            bids.add(str(rest))
        if not bids:
            return False
        if getattr(self, "_running", False):
            return True
        try:
            return any(j.get("batch_id") in bids and j.get("status") in (jobqueue.WAITING, jobqueue.PAUSED)
                       for j in self.runner.jobs())
        except Exception:
            return False

    def _sync_stop_all(self):
        """The "Add to queue" row follows what waits (a click queued, a picture done): "Stop all" comes and goes."""
        if not getattr(self, "_go_queueing", False):
            return
        want = self._stop_all_shown()
        try:
            shown = self.b_stop_all.winfo_manager() == "grid"
        except (tk.TclError, AttributeError):
            return
        if want != shown:
            self._grid_stop_all(want, GO_ROW_GAP_PX)
            self._fit_go_row()
            self._log_go_row()

    def _anything_on(self) -> bool:
        """Something of the window or the queue is on: its run (or its worker), a text model, a slot job, a batch."""
        try:
            return bool(getattr(self, "_running", False) or (self.worker and self.worker.is_alive())
                        or getattr(self, "_describing", False) or getattr(self, "_ref_busy", None) or self._batch_busy())
        except Exception:
            return False

    def _log_go_row(self):
        """The Generate row as text into comfy-net.log, only when it changes (window test 1.12., Fehler 4: "Add to queue"
        stayed after switching functions, and the log did not show how the row got there)."""
        try:
            parts = []
            for w in (self.b_go, self.w_variants, getattr(self, "b_stop_run", None), self.b_stop_all):
                if w is not None and w.winfo_manager():
                    grey = str(w.cget("state")) == "disabled"
                    parts.append((str(w.cget("text")) or "×n") + ("(grey)" if grey else ""))
            text = " | ".join(parts)
        except (tk.TclError, AttributeError):
            return
        if text != getattr(self, "_go_row_logged", None):
            self._go_row_logged = text
            jobqueue.qlog(self.bridge, "q_row", row=text.replace(" ", "_"), mode=self.v_mode.get(),
                          running=int(bool(getattr(self, "_running", False))), busy=int(self._batch_busy()))

    def _batch_keeps_stop(self) -> bool:
        """A batch of the ⋯ menu is still on: Generate stays "Stop run" when a Describe ends meanwhile (review 21.11.; it was
        blue and clickable until the next _batch_sync)."""
        try:
            return bool(getattr(self, "_batch_stopping", False) and self._batch_busy())
        except Exception:
            return False

    def _show_stop_all(self, on: bool):
        """"Stop batch" beside Generate (which says "Stop run" then); the row shares out its width anew, so it still fits
        the window with Undo and Redo. Only with a batch or variants, in the "Add to queue" row too (user 25.11.)."""
        self._stop_all_wanted = bool(on)
        self._grid_stop_all(on)          # with a batch or variants only, in the queue row too (user 25.11.)
        if getattr(self, "_go_stopping", False):
            self._go_stop(True)          # the text follows: "Stop run" with "Stop batch", "Stop" without
        self._fit_go_row()

    def _grid_stop_all(self, on: bool, gap: int = GO_ROW_GAP_PX):
        """gap: px before it (before the display scaling); the same gap as every button of the row (user 25.11.)."""
        try:
            if on:
                if self.b_stop_all.winfo_manager() != "grid":
                    self.b_stop_all.grid(row=0, column=GO_COL_STOP_ALL, sticky="nsew")
                self.b_stop_all.grid_configure(padx=(self._keep(gap), 0))
            elif self.b_stop_all.winfo_manager():
                self.b_stop_all.grid_forget()
        except (tk.TclError, AttributeError):
            pass

    def _grid_stop_run(self, on: bool):
        b = getattr(self, "b_stop_run", None)
        if b is None:
            return
        try:
            if on and b.winfo_manager() != "grid":
                b.grid(row=0, column=GO_COL_STOP_RUN, sticky="nsew", padx=(self._keep(GO_ROW_GAP_PX), 0))
            elif not on and b.winfo_manager():
                b.grid_forget()
        except (tk.TclError, AttributeError):
            pass

    def _queue_row_kind(self) -> str:
        """The Generate row while something runs: "open" (the function can wait in the queue), "locked" (Fill, Remove,
        Expand, Multi Edit with BBOX: the same row with a grey "Add to queue", user 23.11.), "" (nothing runs)."""
        try:
            if not self._something_runs():
                return ""
            return "locked" if self._queue_refusal() else "open"
        except (tk.TclError, AttributeError):
            return ""

    def _go_queue_row(self, locked: bool = False):
        """Generate during a run (user 22.11., Variant 1): blue "Add to queue", the variants piece (×n = n jobs), then grey
        "Stop run", and "Stop batch" only while a batch or variants are sent (user 25.11.). locked: the function can't wait in the queue (user 23.11., choice A): the same row,
        "Add to queue" and ×n grey; the status line says why when the function is picked (_go_follow)."""
        try:
            if not getattr(self, "_go_stopping", False):
                self._stop_armed = time.monotonic()       # a double click on Generate must not queue a second run
            text = ADD_QUEUE_SHORT if str(self.b_go.cget("text")) == ADD_QUEUE_SHORT else ADD_QUEUE_TEXT   # keeps "Queue" (_queue_text_fits)
            self.b_go.configure(text=text, width=0 if text == ADD_QUEUE_SHORT else GO_WIDTH_CH, style="Accent.TButton", command=self.generate,
                                state="disabled" if locked else "normal")
            if not self.w_variants.winfo_manager():
                self.w_variants.grid()
            self.w_variants.configure(state="disabled" if locked else "normal")
            self._grid_stop_run(True)
            # "Stop all" while a batch or variants are sent (user 25.11.), and from the start as soon as something of the
            # window waits in the queue (A2, user 1.12.)
            self._grid_stop_all(self._stop_all_shown(), GO_ROW_GAP_PX)
        except (tk.TclError, AttributeError):
            return
        tt = getattr(self, "tt_go", None)
        if tt is not None:
            tt.text = (self._queue_refusal() or ADD_QUEUE_TIP) if locked else ADD_QUEUE_TIP
        self._go_stopping = self._go_queueing = True
        self._fit_go_row()

    def _go_follow(self):
        """Another function or model while a run is on: the row becomes "Add to queue" or "Stop" (Fill, Remove, Expand)."""
        if getattr(self, "_go_stopping", False) and not getattr(self, "_go_follow_job", None):
            def later():
                self._go_follow_job = None
                if getattr(self, "_go_stopping", False):
                    self._go_stop(True)
                    self._batch_sync_soon()
                    if self._queue_row_kind() == "locked":     # why "Add to queue" is grey (user 23.11.)
                        self._status(self._queue_refusal())
            try:
                self._go_follow_job = self.root.after_idle(later)
            except (tk.TclError, AttributeError):
                self._go_follow_job = None

    def _fit_go_row(self):
        """The Generate row over the full width (user 18.11., decision 1a; Undo and Redo went to the header 25.11.): the
        variants piece at VARIANTS_GROW_MAX of its natural width, "Stop run" / "Stop batch" when shown, Generate the rest.
        Where the row is short ("Stop batch" shown, a large scale), Generate, then the variants piece give room back, down
        to their natural width."""
        bf = getattr(self, "f_go", None)
        if bf is None:
            return

        def pad(w) -> int:
            """The padding a button has in its grid cell (both sides): a column's minsize includes it, and spacing.py may
            have scaled a gap given at build time, so it is read back rather than worked out."""
            v = w.grid_info().get("padx", 0)
            v = v if isinstance(v, (tuple, list)) else str(v).split() or [0]
            return sum(int(float(str(x))) for x in v) if len(v) > 1 else 2 * int(float(str(v[0])))

        try:
            total = int(bf.winfo_width())
            side = int(self.b_go.winfo_reqheight())
            n_go, n_var = (int(w.winfo_reqwidth()) for w in (self.b_go, self.w_variants))
            p_go, p_var = (pad(w) for w in (self.b_go, self.w_variants))
            if not self.w_variants.winfo_manager():     # hidden during a run (user 20.11.): Generate takes its room
                n_var = p_var = 0
            fixed = 0           # "Stop run" and "Stop batch" beside Generate and the variants piece, when shown
            for b in (self.b_stop_all, getattr(self, "b_stop_run", None)):
                if b is not None and b.winfo_manager() == "grid":
                    fixed += pad(b) + int(b.winfo_reqwidth())
        except (tk.TclError, AttributeError, ValueError, KeyError, TypeError):      # TypeError: no real Tk (the test stubs)
            return
        key = (total, side, n_go, n_var, fixed)
        if total <= 1 or key == getattr(self, "_go_row_key", None):
            return
        self._go_row_key = key
        var = n_var + int(n_var * (VARIANTS_GROW_MAX - 1)) + p_var       # the variants column (its padding included)
        go = max(n_go + p_go, total - var - fixed)                         # Generate takes the rest of the row (user 25.11.)
        short = max(0, go + var + fixed - total)                           # the row is too short: Generate, then variants give back
        cut = min(short, max(0, go - n_go - p_go))
        go, short = go - cut, short - cut
        give = min(short, max(0, var - n_var - p_var))
        var, short = var - give, short - give              # short > 0: even at their natural widths the row is too short
        if self._queue_text_fits(short):
            return                  # the text of "Add to queue" changed: _fit_go_row runs again with the new width
        bf.grid_columnconfigure(0, minsize=go)
        bf.grid_columnconfigure(1, minsize=var)
        bf.grid_columnconfigure(GO_COL_GAP, minsize=0)
        bf.grid_rowconfigure(0, minsize=side)

    def _queue_text_fits(self, short: int) -> bool:
        """"Add to queue" where the row has room for it, else "Queue" (user 25.11.: a batch on and an Interface scale under
        100 %); back to the long text once it fits again. True when the text changed."""
        if not getattr(self, "_go_queueing", False):
            return False
        try:
            now = str(self.b_go.cget("text"))
            if now not in (ADD_QUEUE_TEXT, ADD_QUEUE_SHORT):
                return False
            if now == ADD_QUEUE_TEXT and short > 0:
                new = ADD_QUEUE_SHORT
            elif now == ADD_QUEUE_SHORT:
                from tkinter import font as tkfont
                f = tkfont.Font(root=self.root, font=ttk.Style(self.root).lookup(str(self.b_go.cget("style")), "font"))
                more = f.measure(ADD_QUEUE_TEXT) - f.measure(ADD_QUEUE_SHORT)
                new = ADD_QUEUE_TEXT if self._go_room() >= more else ADD_QUEUE_SHORT
            else:
                return False
            if new == now:
                return False
            self.b_go.configure(text=new, width=0 if new == ADD_QUEUE_SHORT else GO_WIDTH_CH)
        except (tk.TclError, AttributeError, TypeError):
            return False
        self._go_row_key = None
        self.root.after_idle(self._fit_go_row)      # Tk knows the new width of Generate only after an idle round
        return True

    def _go_room(self) -> int:
        """The px Generate could still grow by in the row: the room after its last button, and what Generate is wider
        than "Queue" needs (it takes the rest of the row since 25.11.)."""
        try:
            last = max((w for w in (self.b_go, self.w_variants, getattr(self, "b_stop_run", None), self.b_stop_all)
                        if w is not None and w.winfo_manager() == "grid"), key=lambda w: w.winfo_x())
            room = int(self.f_go.winfo_width()) - (int(last.winfo_x()) + int(last.winfo_width()))
            return room + max(0, int(self.b_go.winfo_width()) - int(self.b_go.winfo_reqwidth()))
        except (tk.TclError, AttributeError, ValueError):
            return 0

    def _sync_history_buttons(self):
        """Undo and Redo (user 18.11., decision 2a): grey while a run, an Undo/Redo step or a batch is on; otherwise one of
        them is blue at a time: after a run Undo, after Undo Redo, after Redo Undo again; at the start both grey. The bridge
        has to agree too (can_undo / can_redo): undo_last keeps its snapshot and redo_last its redo, so those alone do not
        say which one comes next."""
        if not hasattr(self, "b_redo"):
            return
        # flags, not worker.is_alive(): the worker may still be ending when its last event ("done", "note") is read here
        busy = getattr(self, "_running", False) or getattr(self, "_history_busy", False)
        queue = False
        try:
            # grey while anything runs, queued Generate clicks too (user 24.11.: "am besten sperren wir redo/undo während
            # eines laufs komplett"; until then a queued result layer could be hidden meanwhile, 22.11.)
            busy = busy or bool(self._batch_busy())
        except Exception:
            pass
        undo = redo = False
        if not busy:
            last = getattr(self, "_last_step", None)
            bridge = getattr(self, "bridge", None)
            ustack, rstack = self._stacks()
            ut, rt = (ustack[-1] if ustack else None), (rstack[-1] if rstack else None)
            try:
                if self._is_layers(ut):
                    undo = True
                elif not queue and (ut is not None or last not in ("undo", "stale")):
                    undo = bool(bridge and bridge.can_undo())
            except Exception:
                undo = False
            try:
                if self._is_layers(rt):
                    redo = True
                elif not queue and (rt is not None or last == "undo"):
                    redo = bool(bridge and bridge.can_redo())
            except Exception:
                redo = False
        try:
            self.b_undo.configure(state="normal" if undo else "disabled")
            self.b_redo.configure(state="normal" if redo else "disabled")
        except tk.TclError:
            pass
        # the tooltip names the lock during a run, like the scissors (user 25.11.)
        extra = "\n\n" + CUT_NOT_IN_RUN if self._history_locked() else ""
        for tt, base in ((getattr(self, "tt_undo", None), HISTORY_UNDO_TIP), (getattr(self, "tt_redo", None), HISTORY_REDO_TIP)):
            if tt is not None:
                tt.text = base + extra

    def stop_all(self):
        """Stop all (A2, user 1.12.; was "Stop batch", only the running batch, 23.11. evening): the batch that runs now (a
        direct run with its comparison runs and the variants it sent to the queue; else the batch of the picture at
        ComfyUI, user 21.11.) and every queued Generate click of this window that is not over. Batches of the ⋯ menu that
        wait go on."""
        for bid in self._own_generate_batches():
            try:
                self.runner.cancel_batch(bid)
            except Exception:
                pass
        if self.worker and self.worker.is_alive():
            self.bridge.cancel_all()
            rest = getattr(self, "_run_rest_bid", None)
            if rest:
                self.runner.cancel_batch(rest)
            self._status("Cancelling…")
        elif self._batch_busy():
            bid = self._batch_now()
            if bid:
                self.runner.cancel_batch(bid)
            self._status("Cancelling the batch…")

    def _batch_now(self) -> str:
        """The batch "Stop batch" ends (user 21.11.: only this one, other batches go on): the batch of the picture at
        ComfyUI now; between two pictures, the batch of the next one in the line; else the oldest one not over."""
        job = self.runner.running_job
        if job and job.get("batch_id"):
            return str(job["batch_id"])
        try:
            for j in self.runner.jobs():
                if j.get("status") == "waiting" and j.get("batch_id"):
                    return str(j["batch_id"])
        except Exception:
            pass
        for b in self.runner.batches():
            if b.get("state") not in ("done", "cancelled"):
                return str(b["id"])
        return ""

    def _poll(self):
        frame = None                # the newest live preview frame of this round (older ones are skipped)
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "preview":
                    frame = data
                elif kind == "progress":
                    f, msg, phase, pf, elapsed = data
                    self._set_progress(f, msg, phase, pf, elapsed)
                    # the bar's label names the step, the line below it says nothing then (no second copy of the same words);
                    # only what was there when the run started (or a step text of its own) goes, once: a message written
                    # meanwhile stays (window test 23.11.: "Insert reference can't wait in the queue" was gone at once)
                    if msg and msg.startswith(("Comparison", "Object still")):
                        self._status(msg)
                        self._status_stale = True
                    elif getattr(self, "_status_stale", False):
                        self._status("")
                elif kind in ("note", "note-error"):
                    self._status(data, error=(kind == "note-error"))
                    self._history_busy = False
                    self._sync_history_buttons()
                    self._batch_sync()          # a batch that started meanwhile keeps Undo and Redo grey
                elif kind == "done":
                    frame = None
                    self._hide_preview()            # the result is in PhotoCraft now (user 29.10., option A)
                    same = data == SAME_RUN         # G30: the same as the last run, nothing ran (a hint, not an error)
                    ok = not same and not data.startswith(("Error", "Cancel", "Unexpected"))
                    self._reset_progress(done=ok, text=data if ok else "")      # the success line sits above the bar, nothing below it
                    self._status("" if ok else data, error=data.startswith(("Error", "Unexpected")))
                    if same:
                        self._same_run_undo_number()
                    if ok and getattr(self, "_other_pc", False):
                        self._status(self.OTHER_PC_HINT, error=True)
                    self._running = False
                    self._queue_note_own_done(data)    # the run stays in the queue window as Done / Cancelled (user 23.11.)
                    self.w_variants.configure(state="normal")
                    if ok and getattr(self, "_run_req_mode", "") != "upscale":
                        # Upscale stays out of Undo / Redo (user 24.11.: "upscale sollte aus redo/undo ausgenommen werden"):
                        # its new document has nothing to undo, and the steps of before keep their state
                        self._last_step = None      # a new result: Undo is the blue one again (decision 2a, 18.11.)
                        self._undo_new_run(getattr(self, "_run_req_mode", ""), getattr(self, "_run_placed", None))
                    self._sync_history_buttons()
                    self._show_stop_all(False)
                    self._go_stop(False)
                    self._history_end(ok)
                    self._ahead_stop()
                    self._batch_sync()          # a batch that waited for this run keeps Generate grey
                elif kind == "choose":        # Fill / Remove with ×n: the variant window (user 5.12.)
                    self._choice_mode, self._choice_doc = data["mode"], data["doc"]
                    self._choice_open(data["n"])
                elif kind == "choice-shown":
                    self._choice_shown(data)
                elif kind == "choice-kept":
                    self._choice_kept(data)
                elif kind == "undo-snap":
                    self._undo_snap_done(data)
                elif kind == "undo-layer":
                    self._undo_layer_done(*data)
                elif kind == "seed":
                    self._set_last_seed(data)
                elif kind == "lastrun":
                    self._last_result = data
                    self._last_meta = getattr(self, "_run_meta", None)
                elif kind == "vgl":
                    self._last_vgl = str(data or "")      # not shown in the window; the copy button next to the LLM checkbox takes it
                    self._sync_copy()
                    if getattr(self, "_hist_run", None):
                        self._hist_run["llm"] = self._last_vgl.strip()
                    if getattr(self, "_run_meta", None):
                        self._run_meta["llm"] = self._last_vgl.strip()
                elif kind == "refresh":
                    self._apply_refresh(data)
                elif kind == "pc-alive":
                    self._photocraft_alive(data)
                elif kind == "alive":
                    self._comfy_alive(*data)
                elif kind == "comfyroot":
                    self._comfy_root_done(data)
                elif kind == "comfyaddr":
                    self._comfy_address_done(data)
                elif kind == "download":
                    self._download_event(data)
                elif kind == "filecheck":
                    self._check_event(data)
                elif kind == "update":
                    self._update_done(data)
                elif kind == "update-git":
                    self._update_git_done(*data)
                elif kind == "feather":
                    self._feather_done(*data)
                elif kind.startswith(("queue-", "batch-", "gen-")):
                    self._batch_event(kind, data)       # the batch queue and the hint at the bar (gui_batch.py)
        except queue.Empty:
            pass
        if frame is not None and self._preview_wanted():
            self._show_preview(frame)
        self.root.after(100, self._poll)

    def _preview_wanted(self) -> bool:
        """A live preview frame is shown only while a run is on (the window's own or a queued one): a frame that arrives
        after the run ended or was stopped does not bring the preview back (user 25.11.: it stayed after a run)."""
        if getattr(self, "_running", False):
            return True
        try:
            return self.runner.running_job is not None
        except Exception:
            return False

    def _show_preview(self, im):
        """A live preview frame: as wide as the window and at most PREVIEW_MAX_H high (a tall picture stays narrower), above
        the status line. The area appears with the first frame and the window grows with it; minimised, nothing is shown."""
        if getattr(self, "_minimized", False):
            return
        try:
            w = max(int(self.root.winfo_width()), self._px(MIN_W)) - self._px(20)
        except (tk.TclError, TypeError, ValueError):
            w = self._px(MIN_W - 20)
        from PIL import ImageOps
        try:
            screen_h = int(self.root.winfo_screenheight())
        except (tk.TclError, TypeError, ValueError):
            screen_h = 1080
        shown = ImageOps.contain(im, (w, max(1, min(self._px(PREVIEW_MAX_H), round(screen_h * 0.245)))))
        self._preview_photo = icons.photo(self.root, None, "", 0, image=shown)     # Tk drops an image Python no longer holds
        self.lbl_preview.configure(image=self._preview_photo)
        if not self.f_preview.winfo_manager():
            self.f_preview.pack(fill="x", padx=10, pady=(6, 0), before=self.f_status)
            self._fit_height()

    def _hide_preview(self):
        self.lbl_preview.configure(image="")
        self._preview_photo = None          # also when minimised (the frame is not packed then): nothing old comes back
        if self.f_preview.winfo_manager():
            self.f_preview.pack_forget()
            self._fit_height()

    def _reset_progress(self, done: bool = False, text: str = ""):
        self._bar_value = 1.0 if done else 0.0
        self.pb.configure(value=self._bar_value)
        self._mini_bar_sync()
        full = (text or "Done") if done else ""
        word, rest = (full[:4], full[4:]) if full.startswith("Done") else (full, "")      # only the word "Done" is green
        self.v_pl.set(word)
        self._set_rest(rest)
        self._pl_style("Done.TLabel" if done else "Muted.TLabel")
        self._show_pl_line()

    MINI_BAR_PX = 3

    def _mini_bar_sync(self):
        """Minimised, the progress is a thin blue line along the window's bottom edge, growing from the left (user 24.11.
        evening, choice A: "nur die blaue linie", no grey track behind it, no text, the header no higher). Shown while the
        bar is between 0 and 1 (a run, a queued job or a batch); gone at the end, when cancelled and when shown again."""
        line = getattr(self, "f_mini_bar", None)
        if line is None:
            return
        f = float(getattr(self, "_bar_value", 0.0) or 0.0)
        try:
            if getattr(self, "_minimized", False) and 0.0 < f < 1.0:
                line.place(relx=0, rely=1.0, anchor="sw", relwidth=f, height=self._px(self.MINI_BAR_PX))
                line.lift()
            elif line.winfo_manager():
                line.place_forget()
        except tk.TclError:
            pass

    def _show_pl_line(self):
        """The line above the bar takes room only while it says something (the step, or "Done"): no empty line before the
        first run."""
        top = getattr(self, "f_pl_top", None)
        if top is None:
            return
        shown = bool(top.winfo_manager())
        if self.v_pl.get() and not shown:
            top.pack(fill="x", before=self.pb)
        elif not self.v_pl.get() and shown:
            top.pack_forget()

    def _set_rest(self, text: str):
        v = getattr(self, "v_pl_rest", None)
        if v is not None and v.get() != text:
            v.set(text)

    def _model_label(self) -> str:
        """The model's name as the chip and the runs say it: with the word of the weights that run ("Z-Image Turbo", "Z-Image
        Base", user 9.12.); the settings and the model list say the label alone."""
        try:
            m = self._model()
        except Exception:
            m = None
        if m is None:
            return ""
        try:
            v = self._variant()
        except Exception:      # noqa: BLE001  no inventory yet
            v = None
        word = v.chip_word if (v is not None and v.chip_word) else m.chip_word
        return f"{m.label} {word}" if word else m.label

    def _generating_word(self) -> str:
        """The words before the step while the image model works: "<model> is generating" (user 4.11.), with the model the run
        started with: a model chosen during the run must not rename it (window test E, 11.11.)."""
        label = getattr(self, "_run_label", None)
        if not getattr(self, "_running", False):
            # a job of the queue: the model it was queued with (docs/plan/generate-queue.md)
            label = getattr(self, "_queue_label", None) if getattr(self, "_batch_shown", None) else None
        if not label:
            label = self._model_label()
        return f"{label} is generating" if label else "Generating"

    def _set_progress(self, fraction: float, msg: str | None, phase: str, phase_fraction: float, elapsed: float | None):
        """Move the single bar and name the step. Idempotent and only forward: Tk is touched only when the value or the
        text really changed (stop()/mode switches on the bar made it blink), and the bar never jumps back when a
        phase has no real progress (-1)."""
        secs = f"{elapsed:.0f} s" if elapsed is not None else ""
        if phase == "prompt":
            text = f"Expanding Prompt · {secs}"
        elif phase == "image":
            step = (msg or "").split("…")[0].strip()
            text = f"{self._generating_word()} · " + (step if phase_fraction >= 0 and step else secs)
        elif phase == "stage":
            text = f"{msg} · {secs}" if secs else (msg or "Working")
        elif phase == "place":
            text = "Placing the result"
        else:
            text = "Preparing"
        self._pl_args = (fraction, msg, phase, phase_fraction, elapsed)     # the hint below can change on its own (gui_batch.py)
        hint = getattr(self, "_progress_hint", None)
        text += hint() if hint else ""      # " · Batch 3 of 12 · ~4 min", " · 2 jobs of others ahead"
        if self.v_pl.get() != text:
            self.v_pl.set(text)
            self._show_pl_line()
        self._set_rest("")
        self._pl_style("Muted.TLabel")
        if fraction is not None and fraction > self._bar_value:
            self._bar_value = round(fraction, 3)
            self.pb.configure(value=self._bar_value)
            self._mini_bar_sync()
