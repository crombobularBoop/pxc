# tags: window
"""Phase 0 (gui.py split, models fields, Expand off for Flux 3 / Krea 2, footer without document count).
Run: python tests/test_phase0.py"""
import queue
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets  # noqa: F401  (installs the tkinter stubs)
from pccomfy import gui, models
from pccomfy import gui_lora, gui_modes, gui_prompt, gui_run, gui_state, gui_theme

# 1. App is assembled from the six mixins and no method is defined twice
mixins = (gui_theme.ThemeMixin, gui_prompt.PromptMixin, gui_lora.LoraMixin, gui_modes.ModeMixin, gui_state.StateMixin, gui_run.RunMixin)
from pccomfy import ui_settings
# L1: SettingsMixin and (L2) RefSlotsMixin stand in front on purpose: they wrap some methods and call super(), so they are left out of the "defined twice" check
# (SettingsMixin brings the download buttons as its own base, DownloadMixin: it stands right behind it)
assert gui.App.__mro__[1] is ui_settings.SettingsMixin and gui.App.__mro__[2].__name__ == "DownloadMixin", gui.App.__mro__
# (and UpdateMixin, the update check of 19.11., as its second base, right after DownloadMixin)
assert gui.App.__mro__[3].__name__ == "UpdateMixin", gui.App.__mro__
# (and the two parts of the settings window moved out of ui_settings.py, tempo plan S2 24.11.: the "Models" page as data, "Other settings")
assert [c.__name__ for c in gui.App.__mro__[4:6]] == ["SettingsDataMixin", "OtherSettingsMixin"], gui.App.__mro__
# (and SdxlMixin, SDXL in the main window (SX5, 3.12.): it wraps a few methods with super(), so it stands before RefSlotsMixin)
assert gui.App.__mro__[6].__name__ == "SdxlMixin" and gui.App.__mro__[7].__name__ == "RefSlotsMixin", gui.App.__mro__
assert gui.App.__mro__[8:14] == mixins, gui.App.__mro__
names = [n for m in mixins + (gui.App,) for n in vars(m) if callable(vars(m)[n]) and not n.startswith("__")]
dup = sorted({n for n in names if names.count(n) > 1})
assert not (set(vars(gui.RefSlotsMixin)) & set(names) - {"_on_mode_ui", "_request", "generate"}), "RefSlotsMixin wraps only these three (with super())"
assert not (set(vars(gui.SdxlMixin)) & set(names) - {"_on_mode_ui", "_update_negative_box", "_lora_list_key", "_saved_page", "_collect",
                                                   "_apply_settings", "_reset_settings", "save_settings", "reset_settings",
                                                       "_show_negative", "_page_preset"}), \
    "SdxlMixin wraps only these (with super())"
assert not dup, f"defined twice: {dup}"
assert len(names) == 388, len(names)      # + _dnd_log, _meta_drop_enter (dnd.log for G37, 9.12.); + _menu_model_label (the model list says Turbo / Base, 9.12.); + random_seed, _random_seed_show (the die beside the seed, 9.12.); + _enhance_fixed, _sync_enhance_fixed (Ideogram: Enhance ticked and grey, 9.12.); + _lora_take_first, _lora_settle, _lora_left (only a LoRA of the list stays in the field, 9.12.); + _update_native_row (no size row for SD 1.5 / SDXL, 9.12.); + _native_max, _update_native_max (Qwen top by VRAM, 8.12. late); + _mac_corners (macOS: the clam corner pixels, 8.12.); - _on_density (Mask density gone, 8.12.); + _fill_ref_go (Fill with a reference image waits for a prompt, FR1 7.12.); + toggle_layout (G39, 7.12.); + _custom_run (Custom model: the graph and parts of the chosen file, CM4 4.12.); + _autosave_meta, _meta_setup_dnd, _meta_on_drop, load_from_image_dialog, load_from_image, _meta_load (Save output images and loading settings from a picture, 4.12.); + _variant_baseline (a variant from a later file list sets startup values, issue #9 4.12.); + _same_run_undo_number (G30: a run stopped as the same as the last one gives its number back, 4.12.); + _page_preset (SDXL: the value preset of a checkpoint, SX8 3.12.); + _lora_words_toggle, _lora_words_open, _lora_words_hide, _lora_words_add_all, _lora_words_reload, _lora_manager_open (trigger words as a drop-down per LoRA), _show_loras, _toggle_loras, _add_lora_clicked, _lora_count (Custom LoRAs as their own fold-out, 3.12.); + _neg_lines (SDXL's negative field is dragged like the prompt, 3.12.); + _lora_list_key, _saved_page (SDXL: LoRAs and Save settings per checkpoint, SX5 3.12.); + _bind_letter_keys (Q, A, C, L in every PxC window, G19 3.12.); + _letter_key_ok, _cut_key, _layout_key (C and L open Cut out and Layout, G11 2.12.); + _clean_vram_busy, _clean_vram_tip, clean_vram (Clean VRAM in the ⋯ menu, 2.12.); + _writer_always_mode (Ideogram Text to image always writes, 1.12. late); + _close_small_windows (the close question goes with PxC when PhotoCraft closes, 1.12.); + _prompt_placeholder_wrap (a placeholder always wraps, 1.12. evening); + _anything_on, _log_go_row, _stop_all_shown, _own_waiting, _sync_stop_all (Generate row heals itself and logs, "Stop all" when something waits, window test 1.12.); + _on_sched_picked (Ideogram 4 presets set the steps, 30.11.); + _reroll_on_click, _new_writer_seed ("Reroll every run", 30.11.); + _lora_words_later, _lora_words_all, _lora_words_wanted, _lora_words_fetch, _lora_words_show, _lora_word_add (LoRA Manager trigger words, LM2 30.11.); - _cutout_available, _cutout_rows, _cutout_menu, cut_background (the Cut out window instead of the scissors menu, 30.11.); + _copy_key (Ctrl+C copies the canvas, 29.11.); + _adv_key (A opens and closes the Advanced settings, 29.11.); + _new_own_run, _mark_epoch, _retry_alive, _job_retry_alive, _doc_still_there, _plan_retry (↻ only for a short while, every function, 28.11.); - _watch_document, _document_open (Denoise never grey, no asking PhotoCraft, 27.11.); + _turbo_baseline (the Turbo values count as startup values: no blue dot, 27.11.); + _lora_init, _lora_follow_model, _lora_lists (each model keeps its own LoRAs, 27.11.); + _on_start_denoise, _sync_start_denoise, _start_denoise_value, _watch_document, _document_open (Denoise in Text to image, 26.11.); + _stop_batch_for (Stop batch from the start of Edit ×3, 26.11.); + _close_ask, _close_answer, _quit_now (the close question as a PxC window, 26.11.); + _preview_wanted (no live preview after a run or Stop, 25.11.); + _pack_history_head (Undo and Redo in the header left of the gear, 25.11.); - _reset_advanced (Reset in the head row removed, 25.11.); - _save_page, + save_settings, _page_standard ("Save settings" keeps only changes, 25.11.); + _queue_text_fits, _go_room ("Queue" where "Add to queue" does not fit, 25.11.); + _writer_only (Reroll prompt in Sketch and Scribble, 25.11.); + _history_locked, _history_grey_click (a click on the grey Undo/Redo says why, 25.11.); + _mini_bar_sync (the thin blue line while minimised, 24.11. evening); + _pick_fill (chip text filled in one step, tempo plan P3, 24.11.); + _retry_keep, _own_retry (↻ on a direct run's row, 23.11. late); + _cut_lock_sync (no Cut out during a run, 23.11. late); + _open_modes (only the function that runs may wait in the queue, 23.11. evening); + _variants_rest (×n of a direct Generate: the first picture now, the rest as queue jobs, 23.11.); + _fn_label (the Function column names the window's own run, window test 23.11.); - _queue_mode, + _queue_row_kind (Fill during a run: the queue row with a grey "Add to queue", 23.11.); + _something_runs, _queue_refusal, _queue_mode, _enqueue, _queued_done, _stacks, _is_layers, _undo_new_run, _undo_push_layers, _history_go, _undo_layer_done, _undo_snap_done, _grid_stop_all, _grid_stop_run, _go_queue_row, _go_follow (Generate queues while a run is on, Undo hides result layers, 22.11.), with _batch_kind in gui_batch; - _on_scale_fn (Upscale and Refine two functions again, 22.11.); + _hide_until_placed, _reveal, _start_log_begin, _slog and _start_log_tick (no jump from the top left corner at the start, start log; 22.11.); + _named_remove (picking Remove empties the field, 21.11.); + _style_grid_menu, _style_copy, _quiet_status, _prompt_untouched, _remember_pxc_text and _cp_save_text (Custom prompts in the style box, a style replaces an untouched prompt, no status message; 21.11.); + _batch_keeps_stop and _batch_now (Stop during a batch, review 21.11.); + _fn_dim (grey but clickable functions, 20.11.); + _lora_on_changed and _lora_saved (a tick per LoRA row, 20.11.); + _stop_click (no Stop in the first half second) and _sync_copy (the copy icon only with a written prompt, 20.11.); + _go_stop (Generate turns into Stop, no Stop button, 20.11.); + _show_adv_context, _adv_values, _adv_baseline, _adv_dots and _reset_advanced (Advanced settings: head row, groups, changed dots, Reset; 20.11.); + _pick_room (the head chips share the width, 20.11.); - _grid_chip, + _pick_mode_key, _pick_measure, _pick_width, _pick_text, _show_picks, _menu_below, _mode_menu, _pick_mode and _model_menu (function chip and model chip in the head, 20.11.); + _variant and _steps_fixed (known model variants, 20.11.); + _style_grid_open (the style picker under the Styles button, 20.11.); + _fit_go_row, _sync_history_buttons and _icon_on_accent (the Generate row over the full width, Undo/Redo as blue squares, 18.11.); + _focus_frame (the window's frame is blue while the plugin has the focus, 18.11.); + _sync_post_box (the empty finishing-rows box leaves the grid: no blank line before Steps for MiniMax, 18.11.); - _writer_seed_wanted and _update_writer_seed (the seed row went), + _reroll_wanted, _update_reroll and reroll_prompt ("Reroll prompt", 18.11.); - _on_sharpen ("Sharpen result" removed, 17.11.); + _writer_runs, _writer_seed_value, _writer_seed_wanted and _update_writer_seed (Prompt writer seed, 17.11.); + _other_photocraft and _note_done (a second PhotoCraft open: link to the right one and warn, 16.11.); - _reset_click ("Reset page" moved into the hamburger menu, 16.11.); + _cp_context and _cp_switch (Use goes back to function, model and tab, 15.11.); + _x11 (Linux: tied to PhotoCraft over X11, 15.11.); + _fit_status_wrap (the status text wraps at the line's right edge, 13.11.); + _dismiss_error (a click clears an error in the status line, 12.11.); + _active_doc_name, _footer_menu and save_image (Save image, hamburger in the footer, 12.11.); + _fit_grip (the prompt grip only as wide as the text field, 12.11.); - _place_native and _menu_span (the Styles menu is self-drawn, the hover box uses menu.geometry(), 12.11.); + _grid_chip (the model chips without gaps, 12.11.); - _prompt_margin, _match_styles_height, _styles_button_look and _styles_icon (Styles, Save, Describe and the bin are icons in one column right of the field, no margin, 12.11.); + _replace_prompt and _stock_prompt (the stock text of a function wins over your own text, 11.11.); + _fn_key and _on_fill_fn (Fill lights for its tabs, Insert reference under Fill, plan B step 4, 11.11.); + _prompt_focus_back (the prompt field takes clicks again after the Save box, window test F 11.11.); + _match_styles_height (Styles as high as Generate) and _model_label (the run keeps its model name), window test E 11.11.; + _cp_tag, _cp_load, _refresh_custom_menu, _cp_use, save_prompt, _cp_edit, _cp_delete, _cp_finish and _cp_dialog (the Prompt-Saver, 11.11.); + _llm_wanted, _tiles_on, _prompt_margin, _styles_button_look and _styles_icon (the row over the prompt field, 10.11. evening); + _gen_wanted (the size row of MiniMax H3 Image, PLAN 2.0b, 10.11.); + _set_style and _sketch_style_fill (Sketch to image takes a style, plan B 10.11.); - _update_std_switch (the "v10 graph" tick of MOSS Fill, dead since MOSS has only Text to image, 10.11.); + _show_status_line (an empty status line takes no room, 8.11.); + _stage_row and _show_stage_row (the stages in one row of the Upscale / Refine box, Fibo, 8.11.); + _on_edit_fn (the Edit button opens on the tab Edit image, 7.11.); - _restore_away_prompt (Easy Mode removed, 7.11.); + _factor_ok (a factor within the model's largest one: Fibo 2x, 6.11.), + _update_factor_buttons, _sync_fac, _on_scale_fn and _on_factor (one function button "Upscale / Refine" with the factor None, 6.11.), + _cutout_ok, _cutout_rows and _cutout_menu (the scissors' model menu, 6.11.), + _build_prompt_placeholder, _prompt_placeholder and _prompt_placeholder_poll ("Prompt" inside the empty field, 6.11.), + _opts_in_advanced (the switch box in the Advanced settings for Flux 3 Upscale and Qwen, 6.11.), + _initial_comfy_state (the ComfyUI dot is right from the first picture, 5.11.), + cut_background, _cutout_available and _update_cut_button (the scissors in the footer, 5.11.); earlier: + _generating_word (status line "<model> is generating", 4.11.), + _start_fresh (standard settings at every start, 4.11.), + _update_native_text (label and tip follow the function, 4.11.), + _native_wanted, _native_mp and _on_native ("Original size", 4.11.); 106 methods of the old App (without __init__), + _on_body_size and _max_height (scroll bar), + _clear_prompt, + _dialog, + _icon and _spin_arrows, - _scale_clicks (Slider), + _show_pl_line, + _place_window, _place_at_owner and _remember_pos, + _function_icon, _custom_workflow, _update_model_chips, _model_for_mode and _remember_model_for_mode (function first), + toggle_feather_preview, _refresh_feather_preview and _feather_done (feather preview), + _mode_denoise (Reset), + _on_context and _show_context (Context slider), + _pack_post (Context under Edge feather), + _on_density (Mask density), + _lora_strength and _lora_strength_text (LoRA fields), + _needs_description and describe_scene (Krea 2 / MOSS Expand), + _seam_mode (seam correction per model), + _checkbox_look (PhotoCraft checkbox), + _show_variants and _variants_menu (Variants on Generate), + toggle_minimize (header), + _on_turbo (LoRA switch sets steps), + _chip_menu and _set_model_hidden (right-click on the model chips), + copy_canvas (header), + _show_preview and _hide_preview (live preview), + _switch_missing and _enforce_switch_files (switches grey while their files are missing), + _save_page and _load_default_page (chip menu: saved settings per page), + _drop_focus (no focus ring after a click), + _llm_file, _update_llm_button and describe_canvas (LLM button), + _history_begin, _history_end, _history_menu, _history_rows, erase_history and load_history (the last runs), + _below_prompt (LLM row under the prompt), + _llm_row_wanted (row only with a text model), + _drag_start and _drag_move (no title bar), + _set_last_seed and use_last_seed (icon beside the seed), + _reset_click and _reset_settings (Shift + Reset page), + _build_styles_menus, _update_styles_button, _styles_menu, _apply_style, _style_text_at, _style_preview and _style_tip_hide (Styles button), + _monitor_at, _place_native and _menu_span (hover box beside the real menu), + _update_std_switch (Std nodes tick, test A2), + _on_stage (stage with its own sampler values: MOSS 4-step), + _on_scale_pick (mix by upscale factor); - the preset functions (removed 1.11.: refresh_presets, save_preset, save_preset_as, _write_preset, _preset_path, load_preset, delete_preset, preset_blocked; the hidden preset bar), + _flat_tabs (flat settings tabs), + _update_negative_box (the negative prompt row only where it has an effect), + _restore_away_prompt (your own text comes back after Easy mode), + _apply_linux_scale (Linux display scale), + stop_all and _show_stop_all (Cancel all), + _screen_span and _scroll_into_view (the body scrolls when the screen is too small); - _fit_top, _move_top and _max_height (the window no longer moves itself, 4.11.), + _copy_menu (right-click copies a text or link), + _watch_comfy and _comfy_alive (the ComfyUI dot follows the server), + _keep (a gap already scaled, spacing.py), + _watch_photocraft and _photocraft_alive (the window closes with PhotoCraft on Linux)

# 2. what the other tests and callers read from gui.py is still there
for name in ("BUILTIN", "MODE_LABELS", "SHORT_MODES", "LAYER_MASKS", "CLIP_DEFAULT", "ACCENT", "PROMPT_LINES", "FILL_CONTEXT",
             "word_left", "word_right", "sweep_requests", "duration_text", "scale_text", "parse_list", "winlink", "Tooltip", "run_gui", "DONE_GREEN"):
    assert hasattr(gui, name), name

# 3. models: Expand is on for Flux 3 (26.10.), off for Krea 2 and MOSS (blind test 29.10.); the new fields start neutral
by = models.BY_KEY
assert list(by["flux3"].modes) == ["txt2img", "layout", "edit", "multi_edit", "sketch", "scribble", "inpaint", "remove", "outpaint", "upscale", "refine"]
assert list(by["krea2"].modes) == ["txt2img"]
assert list(by["flux2"].modes) == ["txt2img", "edit", "multi_edit", "sketch", "scribble", "inpaint", "remove", "outpaint", "upscale", "refine"]
assert list(by["qwen"].modes) == ["txt2img", "edit", "multi_edit", "sketch", "scribble", "inpaint", "outpaint", "remove", "upscale", "refine"]
assert list(by["moss"].modes) == ["txt2img", "layout"]     # Layout to Image (LB1, 30.11.)
assert [m.key for m in models.ALL_MODELS] == ["flux3", "flux2", "qwen", "fibo", "krea2", "moss", "minimax", "ming", "zimage", "ideogram", "ideogram46", "sdxl"]
for m in models.MODELS:
    assert isinstance(m.requires, tuple) and (m.requires or m.key == "sdxl"), m.key      # SDXL: any checkpoint (3.12.); L1 filled requires (the file names per tab); test_detection.py checks them
    assert (m.max_refs == 0) == (m.tag_style == ""), m.key          # L2: a model with slots names its images
assert {k: (m.max_refs, m.tag_style) for k, m in by.items()} == {
    "qwen": (8, "<image{n}>"), "fibo": (2, "<image_{n}>"), "flux2": (3, "image {n}"), "flux3": (3, "<ref_image_{i}>"),
    "krea2": (0, ""), "moss": (3, "image {n}"), "minimax": (6, "<Picture {n}>"),
    "ming": (0, ""), "zimage": (0, ""), "ideogram": (0, ""), "ideogram46": (3, "image {n}"), "sdxl": (0, "")}   # SDXL: in BY_KEY while hidden (SX3, 3.12.)   # Ming: no Multi image edit yet (MI3)   # MiniMax: Multi image edit (step 4)  # Multi Image Edit: slots per model
assert "outpaint" in by["flux3"].modes and "outpaint" not in by["krea2"].modes and "outpaint" not in by["moss"].modes
assert set(models.PARKED_EXPAND) == {"krea2", "moss"} and all(m.describe for m in models.PARKED_EXPAND.values())   # kept for later


# 4. footer: only "ComfyUI" and its dot (no PhotoCraft mark, no document count)
class FakePC:
    def close(self): pass
    def ping(self): return {"documents": 3}


class FakeComfy:
    def open_events(self):
        return None

    def close_events(self, ws):
        pass

    def checkpoints(self): return ["a.safetensors"]
    def samplers(self): return ["euler"]
    def clips(self): return []
    def loras(self): return []
    def schedulers(self): return ["normal"]


app = object.__new__(gui.App)
app.pc, app.comfy, app.events = FakePC(), FakeComfy(), queue.Queue()
app.refresh()
kind, info = app.events.get(timeout=5)
if kind == "pc-alive":                  # Linux (no winlink): the start ping reports PhotoCraft as seen first
    assert info is True
    kind, info = app.events.get(timeout=5)
assert kind == "refresh" and info["comfy"] is True and "pc" not in info and "err" not in info, info
# "Original size" (user 4.11.): a crop above the model's size is kept up to the cap, a small one is handled as before
from pccomfy import imaging
from pccomfy.bridge import Request
assert Request().native is False and Request().native_mp == 4.0
assert imaging.gen_size(4000, 3000, imaging.native_base(4000, 3000, 1024, 4.0), 16) == (2304, 1728)      # 12 MP -> the 4 MP cap, same aspect
assert imaging.gen_size(1600, 1200, imaging.native_base(1600, 1200, 1024, 4.0), 16) == (1600, 1200)      # 1.9 MP: as it is
assert imaging.gen_size(400, 300, imaging.native_base(400, 300, 1024, 4.0), 16) == imaging.gen_size(400, 300, 1024, 16)   # small: as before
assert imaging.gen_size(800, 800, imaging.native_base(800, 800, 1536, 4.0), 16) == imaging.gen_size(800, 800, 1536, 16)   # never below base_res
# Text to image: the canvas size, at most the limit (4 MP at most), rounded down, never enlarged (user 4.11.)
assert imaging.canvas_size(800, 600, 4.0, 16) == (800, 592)                   # small canvas: not enlarged to the 1 MP base
_cw, _ch = imaging.canvas_size(3456, 2234, 4.0, 16)
assert _cw % 16 == 0 and _ch % 16 == 0 and _cw * _ch <= 4.0e6 and _cw * _ch > 3.8e6 and abs(_cw / _ch - 3456 / 2234) < 0.02, (_cw, _ch)
assert imaging.canvas_size(1920, 1080, 4.0, 16) == (1920, 1072)               # under the cap: the canvas, rounded down
assert imaging.canvas_size(64, 10, 4.0, 16) == (64, 16)                       # never below one multiple
from pccomfy import gui_common as _gc
assert [_gc.native_mp_default(m) for m in ("txt2img", "inpaint", "outpaint", "edit", "remove")] == [4.0, 2.0, 1.0, 2.0, 2.0]   # start limits (user 4.11.)
assert _gc.NATIVE_MAX_MP == 8.0 and _gc.NATIVE_MP <= _gc.NATIVE_MAX_MP
for key, m in models.BY_KEY.items():           # Text to image is generated in the canvas size, the editing functions start with the switch off
    for mode, spec in m.modes.items():
        want = mode in ("txt2img", "layout")     # Layout to Image is Text to image with boxes (LB1)
        assert bool(spec.settings.get("native", False)) is want, (key, mode)
# _drop_focus: on Linux Tk can hand over a path name (a str) instead of a widget; that used to raise AttributeError at every start
from types import SimpleNamespace
assert gui.App._drop_focus(SimpleNamespace(), SimpleNamespace(widget=".!combobox.popdown")) is None
_calls = []
_w = SimpleNamespace(_root=lambda: SimpleNamespace(after_idle=lambda f, *a: _calls.append(f)))   # gui_common.idle: on the root (14.11.)
gui.App._drop_focus(SimpleNamespace(), SimpleNamespace(widget=_w))
assert len(_calls) == 1, "a real widget still gets its after_idle"

import threading
for t in threading.enumerate():      # the refresh thread of the fake must end before the interpreter does (a race made the run abort sometimes)
    if t is not threading.current_thread():
        t.join(5)
print("test_phase0 ok")
