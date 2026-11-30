# tags: prompt, moss
"""Pure helpers for the MOSS visual JSON/BBOX prompt editor."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pccomfy import bbox_prompt, history, models  # noqa: E402


def test_boxes_are_created_in_native_moss_coordinates():
    # The user's example convention: [y1, x1, y2, x2], abs_centralized.
    bbox = bbox_prompt.bbox_from_canvas_edges(100, 200, 500, 600, 1024, 1024)
    assert bbox == [-312, -412, 88, -12]
    assert bbox_prompt.bbox_to_canvas_edges(bbox, 1024, 1024) == (100.0, 200.0, 500.0, 600.0)


def test_native_bbox_is_written_to_json_unchanged():
    state = bbox_prompt.empty_state(1024, 768)
    state["summary"]["caption"] = "A woman in a bedroom."
    native_character = [-284, -462, 316, -112]
    native_text = [-80, 120, 40, 260]
    state["items"] = [
        {"label": "character", "caption": "the woman standing in the bedroom.",
         "tags": ["35 years old", "grin"], "bbox": native_character},
        {"label": "text", "caption": "a label on a bottle", "text": "Dasani",
         "bbox": native_text},
    ]
    payload = json.loads(bbox_prompt.build_prompt(state))
    assert payload["summary"]["caption"] == "A woman in a bedroom."
    assert payload["bbox_coord_space"] == "abs_centralized"
    assert payload["bbox_format"] == "yxyx"
    assert payload["items"][0]["bbox"] == native_character
    assert payload["items"][1]["bbox"] == native_text
    assert payload["items"][1]["text"] == "Dasani"
    assert "tags" not in payload["items"][1]


def test_editor_metadata_is_preserved_but_only_prompt_exclusion_affects_export():
    state = bbox_prompt.empty_state(1024, 768)
    state["items"] = [
        {"label": "object", "caption": "visible and included", "bbox": [-80, -100, 80, 100]},
        {"label": "character", "caption": "hidden but included", "bbox": [-60, 120, 80, 260], "visible": False},
        {"label": "text", "caption": "visible but excluded", "text": "TEST", "bbox": [-30, -240, 30, -180],
         "include_in_prompt": False, "locked": True},
    ]
    normalized = bbox_prompt.normalise_state(state, 1024, 768)
    assert normalized["items"][1]["visible"] is False
    assert normalized["items"][2]["locked"] is True
    assert normalized["items"][2]["include_in_prompt"] is False
    payload = json.loads(bbox_prompt.build_prompt(normalized))
    assert [item["caption"] for item in payload["items"]] == ["visible and included", "hidden but included"]
    assert all(not ({"visible", "locked", "include_in_prompt"} & set(item)) for item in payload["items"])


def test_single_box_template_round_trip_and_relative_size(tmp_path: Path):
    item = {"label": "character", "caption": "woman in a red coat", "tags": ["red coat", "smiling"],
            "bbox": [-100, -200, 200, 100], "include_in_prompt": False, "locked": True}
    template = bbox_prompt.make_box_template(item, 1000, 800)
    assert "bbox" not in template  # single-box template stores no absolute position
    assert template["size_ratio"] == [0.3, 0.375]
    assert "locked" not in template and "visible" not in template  # new boxes from templates start unlocked and visible
    assert bbox_prompt.save_box_templates(tmp_path, {"Red coat woman": template})
    loaded = bbox_prompt.load_box_templates(tmp_path)["Red coat woman"]
    target = {"label": "object", "caption": "old", "tags": [], "bbox": [-50, -100, 50, 100],
              "visible": False, "locked": False}
    applied = bbox_prompt.apply_box_template(target, loaded, 2000, 1600)
    assert applied["label"] == "character"
    assert applied["caption"] == "woman in a red coat"
    assert applied["tags"] == ["red coat", "smiling"]
    assert applied["include_in_prompt"] is False
    assert applied["visible"] is False  # applying a template does not unexpectedly unhide an existing box
    left, top, right, bottom = bbox_prompt.bbox_to_canvas_edges(applied["bbox"], 2000, 1600)
    assert round(right - left) == 600
    assert round(bottom - top) == 600
    new_box = bbox_prompt.apply_box_template(None, loaded, 2000, 1600)
    assert new_box["locked"] is False and new_box["visible"] is True
    assert new_box["include_in_prompt"] is False
    assert (tmp_path / bbox_prompt.BOX_TEMPLATES_FILE).exists()
    assert not (tmp_path / bbox_prompt.PRESETS_FILE).exists()


def test_editor_metadata_survives_preset_round_trip(tmp_path: Path):
    state = bbox_prompt.empty_state(800, 600)
    state["items"] = [
        {"label": "object", "caption": "locked hidden", "bbox": [-80, -100, 80, 100],
         "locked": True, "visible": False, "include_in_prompt": False},
    ]
    assert bbox_prompt.save_presets(tmp_path, {"Iteration": state})
    restored = bbox_prompt.normalise_state(bbox_prompt.load_presets(tmp_path)["Iteration"], 800, 600)
    item = restored["items"][0]
    assert item["locked"] is True
    assert item["visible"] is False
    assert item["include_in_prompt"] is False


def test_grid_snapping_and_marquee_hit_testing():
    assert bbox_prompt.snap_value(39, 16) == 32
    assert bbox_prompt.snap_value(41, 16) == 48
    original = bbox_prompt.bbox_from_canvas_edges(37, 45, 237, 245, 1000, 800)
    snapped = bbox_prompt.snap_bbox_to_grid(original, 16, 1000, 800)
    assert bbox_prompt.bbox_to_canvas_edges(snapped, 1000, 800) == (32.0, 48.0, 232.0, 248.0)
    edge_box = bbox_prompt.bbox_from_canvas_edges(950, 750, 1000, 800, 1000, 800)
    edge_snapped = bbox_prompt.bbox_to_canvas_edges(
        bbox_prompt.snap_bbox_to_grid(edge_box, 64, 1000, 800), 1000, 800)
    assert edge_snapped == (950.0, 750.0, 1000.0, 800.0)  # canvas bounds take precedence at a non-grid-aligned edge
    items = [
        {"bbox": bbox_prompt.bbox_from_canvas_edges(10, 10, 50, 50, 100, 100)},
        {"bbox": bbox_prompt.bbox_from_canvas_edges(60, 60, 90, 90, 100, 100), "visible": False},
    ]
    assert bbox_prompt.bbox_indices_intersecting_rect(items, (0, 0, 55, 55), 100, 100) == {0}
    assert bbox_prompt.bbox_indices_at_point(items, 75, 75, 100, 100) == []
    assert bbox_prompt.bbox_indices_at_point(items, 75, 75, 100, 100, visible_only=False) == [1]
    assert bbox_prompt.toggle_selection_index({0, 2}, 1) == {0, 1, 2}
    assert bbox_prompt.toggle_selection_index({0, 2}, 2) == {0}


def test_existing_moss_json_is_loaded_without_bbox_format_conversion():
    native_bbox = [-312, -412, 88, -12]
    prompt = json.dumps({
        "summary": {"caption": "A bedroom."},
        "items": [{"label": "object", "caption": "a bed", "bbox": native_bbox}],
        "bbox_coord_space": "abs_centralized",
        "bbox_format": "yxyx",
    })
    state = bbox_prompt.parse_prompt(prompt, 1024, 1024)
    assert state["items"][0]["bbox"] == native_bbox
    assert json.loads(bbox_prompt.build_prompt(state))["items"][0]["bbox"] == native_bbox


def test_native_bbox_rescales_with_document_resolution():
    state = bbox_prompt.empty_state(2000, 1000)
    original = [-200, -800, 200, 800]
    state["items"] = [{"label": "object", "caption": "bed", "bbox": original}]
    scaled = bbox_prompt.normalise_state(state, 1000, 500)
    assert scaled["items"][0]["bbox"] == [-100, -400, 100, 400]


def test_native_bbox_move_keeps_moss_format_and_size_at_canvas_edge():
    original = [-312, -412, 88, -12]
    moved = bbox_prompt.bbox_offset(original, 20, 15, 1024, 1024)
    assert moved == [-297, -392, 103, 8]
    pushed_to_edge = bbox_prompt.bbox_offset(original, 1000, 1000, 1024, 1024)
    assert pushed_to_edge == [112, 112, 512, 512]  # 400 × 400 px retained, flush with right/bottom edges


def test_preset_round_trip(tmp_path: Path):
    state = bbox_prompt.empty_state(640, 480)
    state["summary"]["caption"] = "A room"
    state["items"] = [{"label": "object", "caption": "window", "bbox": [-80, -100, 80, 100]}]
    presets = {"Room": state}
    assert bbox_prompt.save_presets(tmp_path, presets)
    loaded = bbox_prompt.load_presets(tmp_path)["Room"]
    assert loaded["summary"]["caption"] == "A room"
    assert loaded["items"][0]["bbox"] == [-80, -100, 80, 100]


def test_history_restores_editor_state(tmp_path: Path):
    state = bbox_prompt.empty_state(1024, 768)
    state["summary"]["caption"] = "A woman in a bedroom."
    state["items"] = [{"label": "character", "caption": "the woman", "bbox": [-324, -412, 276, -112]}]
    entry = history.entry("JSON BBox 1", "MOSS Image", {
        "mode": "bbox_prompt", "prompt": bbox_prompt.build_prompt(state), "bbox_prompt_data": state,
    })
    path = tmp_path / "history.json"
    history.add(path, entry)
    restored = history.settings_to_load(history.load(path)[0])
    assert restored["mode"] == "bbox_prompt"
    assert restored["bbox_prompt_data"] == state
    assert restored["bbox_prompt_data"]["items"][0]["bbox"] == [-324, -412, 276, -112]
    assert restored["prompt"] == bbox_prompt.build_prompt(state)


def test_bbox_function_is_only_offered_by_moss_and_runs_as_text_to_image():
    spec = models.MOSS.modes["bbox_prompt"]
    assert spec.workflow == "moss-image-t2i.json"
    assert spec.run_as == "txt2img"
    assert spec.settings["enhance"] is False
    assert all("bbox_prompt" not in m.modes for m in models.MODELS if m.key != "moss")


def test_editor_controls_are_immediate_and_uncluttered():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert "Prompt preview" not in source
    assert "Apply box fields" not in source
    assert "MOSS bbox (y1 / x1 / y2 / x2)" not in source
    assert "def apply_fields" not in source
    assert "def _update_preview" not in source
    assert "def set_label(self, label):" in source
    assert "def _commit_live_fields(self):" in source
    assert "self._bind_live_text(self.t_caption, self._caption_changed)" in source


def test_editor_uses_native_owned_z_order_without_global_topmost_or_input_capture():
    import inspect

    init_source = inspect.getsource(bbox_prompt.BBoxPromptEditor.__init__)
    assert 'self.win.transient(parent)' in init_source
    assert 'winlink.own(self.win, parent)' in init_source
    assert 'self.win.attributes("-topmost", True)' not in init_source
    assert 'self.win.grab_set()' in init_source  # local to PxC, not desktop-wide
    assert 'grab_set_global' not in init_source


def test_summary_prompt_label_and_focus_handling():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert 'text="Summary prompt"' in source
    assert 'self._bind_summary_text(self.t_summary, self._summary_changed)' in source
    bind_source = inspect.getsource(bbox_prompt.BBoxPromptEditor._bind_summary_text)
    assert '"<FocusIn>"' not in bind_source
    assert '"<KeyPress>", self._begin_field_edit' in bind_source
    assert '"<FocusOut>", self._finish_field_edit' in bind_source
    assert 'def _raise_editor_window' not in source
    assert 'self.win.lift()' not in source



def test_overlapping_box_hits_are_topmost_first_and_cycle_underneath():
    first = {"bbox": [-80, -80, 80, 80]}
    second = {"bbox": [-40, -40, 100, 100]}
    third = {"bbox": [0, 0, 120, 120]}
    stack = bbox_prompt.bbox_indices_at_point([first, second, third], 220, 220, 400, 400)
    assert stack == [2, 1, 0]
    assert bbox_prompt.next_bbox_under_pointer(stack, -1) == 2
    assert bbox_prompt.next_bbox_under_pointer(stack, 2) == 1
    assert bbox_prompt.next_bbox_under_pointer(stack, 1) == 0
    assert bbox_prompt.next_bbox_under_pointer(stack, 0) == 2


def test_ui_preferences_remember_both_dividers_and_prompt_overlay(tmp_path: Path):
    preferences = {"sash_fraction": 0.71, "detail_sash_fraction": 0.24, "show_prompts": True,
                   "show_grid": True, "snap_grid": True, "grid_spacing": 64}
    assert bbox_prompt.save_ui_preferences(tmp_path, preferences)
    restored = bbox_prompt.load_ui_preferences(tmp_path)
    assert restored["sash_fraction"] == 0.71
    assert restored["detail_sash_fraction"] == 0.24
    assert restored["show_prompts"] is True
    assert restored["show_grid"] is True
    assert restored["snap_grid"] is True
    assert restored["grid_spacing"] == 64


def test_old_ui_preferences_get_a_default_selected_box_split(tmp_path: Path):
    path = tmp_path / bbox_prompt.UI_PREFS_FILE
    path.write_text(json.dumps({"sash_fraction": 0.70, "show_prompts": True}), encoding="utf-8")
    restored = bbox_prompt.load_ui_preferences(tmp_path)
    assert restored["detail_sash_fraction"] == bbox_prompt.DEFAULT_DETAIL_SASH_FRACTION
    assert restored["show_grid"] is False
    assert restored["snap_grid"] is False
    assert restored["grid_spacing"] == 32


def test_grid_preferences_reject_unsupported_spacing(tmp_path: Path):
    assert bbox_prompt.save_ui_preferences(tmp_path, {"grid_spacing": 12})
    assert bbox_prompt.load_ui_preferences(tmp_path)["grid_spacing"] == 32


def test_resize_handles_use_directional_cursors():
    assert bbox_prompt.resize_cursor("n") == "sb_v_double_arrow"
    assert bbox_prompt.resize_cursor("e") == "sb_h_double_arrow"
    assert bbox_prompt.resize_cursor("nw") == "top_left_corner"
    assert bbox_prompt.resize_cursor("se") == "bottom_right_corner"


def test_editor_has_ctrl_draw_prompt_overlay_longer_list_preview_and_resizable_selected_box():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert "event.state & 0x0004" in source
    assert "Show prompts inside boxes" in source
    assert "self.v_show_prompts.get()" in source
    assert "caption[:84]" in source
    assert "pending_box" in source
    assert 'ttk.Panedwindow(right, orient="vertical")' in source
    assert 'ttk.LabelFrame(self.detail_split, text="Bounding boxes"' in source
    assert 'ttk.LabelFrame(self.detail_split, text="Selected box"' in source
    assert 'self.detail_split.add(fields, weight=4)' in source
    assert 'fields.rowconfigure(1, weight=2)' in source
    assert 'fields.rowconfigure(3, weight=3)' in source
    assert 'self._fields_rowconfigure(1, 0)' in source
    assert 'self.t_caption.grid(row=1, column=1, sticky="nsew"' in source
    assert 'def _restore_detail_divider_position(self, _event=None):' in source
    assert '"detail_sash_fraction"' in source


def test_editor_ui_has_multiselect_grid_templates_lock_visibility_context_and_prompt_exclusion():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert 'selectmode="extended"' in source
    assert '"<Button-3>", self._canvas_context_menu' in source
    assert '"<Button-3>", self._list_context_menu' in source
    assert '"<Control-d>"' in source
    assert 'widget.bind("<Control-d>", self._duplicate_shortcut, add="+")' in source
    assert 'def _duplicate_shortcut(self, _event=None):' in source
    assert '"Show grid"' in source and '"Snap to grid"' in source
    assert '"Single-box template"' in source
    assert 'ttk.Treeview(listing, columns=("state", "box")' in source
    assert 'self.listbox.heading("state", text="State"' in source
    assert 'self.listbox.heading("lock"' not in source
    assert 'if item.get("locked", False):' in source
    assert 'state_icons.append("🔒")' in source
    assert 'state_icons.append("◉̸")' in source
    assert 'state_icons.append("❌")' in source
    assert '"Include in prompt"' in source
    assert 'text="Prompt"' in source
    assert 'text="Tags"' in source
    assert 'Caption / prompt' not in source
    assert 'comma separated' not in source
    assert 'Include in final prompt' not in source
    assert 'def _toggle_lock_selected(self):' in source
    assert 'def _set_all_visibility(self, visible: bool):' in source
    assert 'def save_box_template(self):' in source
    assert 'def create_box_from_template(self):' in source


def test_bbox_list_combines_lock_visibility_and_prompt_inclusion_in_state_column():
    row_values = bbox_prompt.BBoxPromptEditor._list_row_values
    normal = {"label": "object", "caption": "normal", "locked": False,
              "visible": True, "include_in_prompt": True}
    hidden = dict(normal, visible=False)
    excluded = dict(normal, include_in_prompt=False)
    hidden_excluded = dict(normal, visible=False, include_in_prompt=False)
    locked = dict(normal, locked=True)
    locked_hidden_excluded = dict(normal, locked=True, visible=False, include_in_prompt=False)
    assert row_values(0, normal) == ("", "01  object  normal")
    assert row_values(0, hidden)[0] == "◉̸"
    assert row_values(0, excluded)[0] == "❌"
    assert row_values(0, hidden_excluded)[0] == "◉̸ ❌"
    assert row_values(0, locked)[0] == "🔒"
    assert row_values(0, locked_hidden_excluded)[0] == "🔒 ◉̸ ❌"


def test_bbox_list_has_explicit_dark_row_and_heading_styles():
    class FakeStyle:
        def __init__(self):
            self.configured = {}
            self.mapped = {}

        def configure(self, name, **options):
            self.configured[name] = options

        def map(self, name, **options):
            self.mapped[name] = options

    style = FakeStyle()
    bbox_prompt.configure_bbox_treeview_style(style)
    row = style.configured[bbox_prompt.BBOX_TREEVIEW_STYLE]
    row_map = style.mapped[bbox_prompt.BBOX_TREEVIEW_STYLE]
    heading = style.configured[bbox_prompt.BBOX_TREEVIEW_HEADING_STYLE]
    assert row["background"] == "#292929"
    assert row["fieldbackground"] == "#292929"
    assert row["foreground"] == "#eeeeee"
    assert ("selected", "#3d657d") in row_map["background"]
    assert ("!selected", "#292929") in row_map["background"]
    assert ("selected", "#ffffff") in row_map["foreground"]
    assert heading["background"] == "#353535"
    assert heading["foreground"] == "#eeeeee"
    import inspect
    build_source = inspect.getsource(bbox_prompt.BBoxPromptEditor._build)
    assert 'style=BBOX_TREEVIEW_STYLE' in build_source
    assert 'self.listbox.heading("box", text="Bounding box", anchor="w")' in build_source


def test_text_to_render_is_multiline_and_only_shown_for_text_boxes():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert 'self.t_text_render = tk.Text(fields, height=5, wrap="word", undo=True' in source
    assert 'self.t_text_render.grid_remove()' in source
    assert 'self.lbl_text_render.grid_remove()' in source
    assert 'self._fields_rowconfigure(2, 3)' in source  # 40/60 caption/render allocation
    assert 'self._fields_rowconfigure(1, 0)' in source  # object/character use the full caption area
    assert 'item["text"] = self.t_text_render.get("1.0", "end-1c")' in source
    assert 'self._bind_live_text(self.t_text_render, self._text_render_changed)' in source



def test_installer_removes_generation_lock_from_existing_v4_install():
    import importlib.util

    installer_path = ROOT / "patches" / "apply_bbox_prompt.py"
    spec = importlib.util.spec_from_file_location("apply_bbox_prompt", installer_path)
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    old_guard = (
        '        if (self.worker and self.worker.is_alive()) or self._blocked_by_batch():\n'
        '            self._status("Finish the current run before editing bounding boxes.", error=True)\n'
        '            return\n'
    )
    legacy_method = "    def open_bbox_editor(self):\n" + old_guard + "        from . import config as cfgmod\n"
    updated = installer.replace_once(legacy_method, old_guard, "", label="test", required=False)
    assert "Finish the current run before editing bounding boxes" not in updated


def test_installer_allows_json_bbox_prompt_in_generation_queue():
    import importlib.util
    import inspect

    installer_path = ROOT / "patches" / "apply_bbox_prompt.py"
    spec = importlib.util.spec_from_file_location("apply_bbox_prompt_queue_test", installer_path)
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)

    # The new mode must be added to the same-function queue allowlist.
    common = installer.QUEUE_WINDOW_MODES_OLD + "\n"
    common_updated = installer.replace_once(
        common, installer.QUEUE_WINDOW_MODES_OLD, installer.QUEUE_WINDOW_MODES_NEW,
        label="test queue mode list",
    )
    assert '"bbox_prompt"' in common_updated
    assert '"txt2img"' in common_updated
    assert '"edit"' in common_updated

    # Exempt only Json/bbox prompt; retain the old BBox restriction for other modes.
    run_guard = installer.QUEUE_BBOX_GUARD_OLD
    run_updated = installer.replace_once(
        run_guard, installer.QUEUE_BBOX_GUARD_OLD, installer.QUEUE_BBOX_GUARD_NEW,
        label="test queue guard",
    )
    assert 'mode != "bbox_prompt" and self._bbox_on()' in run_updated
    assert 'return QUEUE_NO_BBOX' in run_updated

    # Ensure apply_to actually applies both focused transformations.
    apply_source = inspect.getsource(installer.apply_to)
    assert "QUEUE_WINDOW_MODES_OLD" in apply_source
    assert "QUEUE_BBOX_GUARD_OLD" in apply_source


def test_text_word_delete_and_delete_key_protection():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert 'self.win.bind("<Delete>", self._delete_key)' in source
    assert 'widget.bind("<Control-BackSpace>", self._delete_previous_word, add="+")' in source
    assert 'widget.bind("<Control-Delete>", self._delete_next_word, add="+")' in source
    assert 'if event is not None and self._is_text_edit_widget(getattr(event, "widget", None)):' in source
    assert bbox_prompt.word_delete_count("hello world  ", True) == 7
    assert bbox_prompt.word_delete_count("  hello world", False) == 7
    assert bbox_prompt.word_delete_count("hello, world!  ", True) == 8
    assert bbox_prompt.word_delete_count("❤️ is nice", False) == 2
    assert bbox_prompt.word_delete_count("", True) == 0


def test_unicode_emoji_survive_bbox_fields_and_json_roundtrip():
    state = bbox_prompt.empty_state(800, 600)
    state["summary"]["caption"] = "A cheerful scene ❤️ 😀"
    state["items"] = [
        {"label": "character", "caption": "café owner smiling ❤️", "tags": ["friendly 😀"],
         "bbox": bbox_prompt.bbox_from_canvas_edges(20, 30, 240, 280, 800, 600)},
        {"label": "text", "caption": "a glowing sign", "text": "Café ❤️ — open!",
         "bbox": bbox_prompt.bbox_from_canvas_edges(300, 40, 500, 140, 800, 600)},
    ]
    prompt = bbox_prompt.build_prompt(state)
    assert "❤️" in prompt and "😀" in prompt and "Café" in prompt
    restored = bbox_prompt.parse_prompt(prompt, 800, 600)
    assert restored["summary"]["caption"] == state["summary"]["caption"]
    assert restored["items"][0]["caption"] == state["items"][0]["caption"]
    assert restored["items"][0]["tags"] == state["items"][0]["tags"]
    assert restored["items"][1]["text"] == state["items"][1]["text"]


def test_emoji_font_selection_is_optional_and_platform_aware():
    assert bbox_prompt.choose_emoji_font_family(["Arial", "Segoe UI Emoji"]) == "Segoe UI Emoji"
    assert bbox_prompt.choose_emoji_font_family(["Noto Color Emoji", "Arial"]) == "Noto Color Emoji"
    assert bbox_prompt.choose_emoji_font_family(["Arial", "TkDefaultFont"]) is None


def test_uniform_group_scaling_preserves_relative_geometry_and_bounds():
    boxes = {
        0: bbox_prompt.bbox_from_canvas_edges(10, 10, 30, 30, 100, 100),
        1: bbox_prompt.bbox_from_canvas_edges(30, 20, 50, 40, 100, 100),
    }
    assert bbox_prompt.bbox_group_bounds(list(boxes.values()), 100, 100) == (10.0, 10.0, 50.0, 40.0)
    scaled = bbox_prompt.uniform_scale_bbox_group(boxes, "se", (90, 70), 100, 100)
    edges = {i: bbox_prompt.bbox_to_canvas_edges(box, 100, 100) for i, box in scaled.items()}
    assert edges[0] == (10.0, 10.0, 50.0, 50.0)
    assert edges[1] == (50.0, 30.0, 90.0, 70.0)
    assert edges[0][0:2] == (10.0, 10.0)  # fixed opposite corner
    assert round(edges[0][2] - edges[0][0], 5) == round(edges[1][2] - edges[1][0], 5)

    # Scaling the east edge also scales height by the same factor around its centre.
    side_scaled = bbox_prompt.uniform_scale_bbox_group(boxes, "e", (70, 25), 100, 100)
    side_edges = {i: bbox_prompt.bbox_to_canvas_edges(box, 100, 100) for i, box in side_scaled.items()}
    assert side_edges[0] == (10.0, 2.0, 40.0, 32.0)
    assert side_edges[1] == (40.0, 18.0, 70.0, 48.0)
    assert (side_edges[0][2] - side_edges[0][0]) == (side_edges[0][3] - side_edges[0][1])

    # A drag beyond the canvas edge is clamped without distorting the group.
    edge_scaled = bbox_prompt.uniform_scale_bbox_group(boxes, "se", (500, 500), 100, 100)
    edge_edges = [bbox_prompt.bbox_to_canvas_edges(b, 100, 100) for b in edge_scaled.values()]
    assert max(edge[2] for edge in edge_edges) <= 100
    assert max(edge[3] for edge in edge_edges) <= 100
    assert bbox_prompt.uniform_scale_bbox_group({0: boxes[0]}, "se", (90, 90), 100, 100) == {0: boxes[0]}


def test_edge_resize_handles_type_outline_palette_and_leave_cursor():
    import inspect

    source = inspect.getsource(bbox_prompt.BBoxPromptEditor)
    assert 'self.canvas.bind("<Leave>", self._canvas_leave, add="+")' in source
    assert 'self.canvas.bind("<Enter>", self._canvas_hover, add="+")' in source
    assert 'if kind == "group_handle":' in source
    assert 'elif kind == "handle":' in source
    press_source = inspect.getsource(bbox_prompt.BBoxPromptEditor._canvas_press)
    hover_source = inspect.getsource(bbox_prompt.BBoxPromptEditor._canvas_hover)
    assert press_source.index('kind, handle, value = self._hit_test') < press_source.index('elif not inside_image:')
    assert hover_source.index('kind, handle, _value = self._hit_test') < hover_source.index('elif not inside_image:')
    assert bbox_prompt.HANDLE_HIT_RADIUS >= bbox_prompt.HANDLE_SIZE + 5
    assert bbox_prompt.type_outline_color("object") == "#56B4E9"
    assert bbox_prompt.type_outline_color("character") == "#E76F51"
    assert bbox_prompt.type_outline_color("text") == "#C792EA"
    assert len({bbox_prompt.type_outline_color(k) for k in bbox_prompt.LABELS}) == 3
    assert 'colour = type_outline_color(item.get("label", "object"))' in source
    assert '"group_resize"' in source and 'uniform_scale_bbox_group(' in source


def main():
    from tempfile import TemporaryDirectory
    test_boxes_are_created_in_native_moss_coordinates()
    test_native_bbox_is_written_to_json_unchanged()
    test_editor_metadata_is_preserved_but_only_prompt_exclusion_affects_export()
    with TemporaryDirectory() as folder:
        test_single_box_template_round_trip_and_relative_size(Path(folder))
    with TemporaryDirectory() as folder:
        test_editor_metadata_survives_preset_round_trip(Path(folder))
    test_grid_snapping_and_marquee_hit_testing()
    test_existing_moss_json_is_loaded_without_bbox_format_conversion()
    test_native_bbox_rescales_with_document_resolution()
    test_native_bbox_move_keeps_moss_format_and_size_at_canvas_edge()
    with TemporaryDirectory() as folder:
        test_preset_round_trip(Path(folder))
        test_history_restores_editor_state(Path(folder))
    test_bbox_function_is_only_offered_by_moss_and_runs_as_text_to_image()
    test_editor_controls_are_immediate_and_uncluttered()
    test_summary_prompt_label_and_focus_handling()
    with TemporaryDirectory() as folder:
        test_overlapping_box_hits_are_topmost_first_and_cycle_underneath()
        test_ui_preferences_remember_both_dividers_and_prompt_overlay(Path(folder))
        test_old_ui_preferences_get_a_default_selected_box_split(Path(folder))
        test_grid_preferences_reject_unsupported_spacing(Path(folder))
    test_resize_handles_use_directional_cursors()
    test_editor_has_ctrl_draw_prompt_overlay_longer_list_preview_and_resizable_selected_box()
    test_editor_ui_has_multiselect_grid_templates_lock_visibility_context_and_prompt_exclusion()
    test_bbox_list_combines_lock_visibility_and_prompt_inclusion_in_state_column()
    test_bbox_list_has_explicit_dark_row_and_heading_styles()
    test_text_word_delete_and_delete_key_protection()
    test_unicode_emoji_survive_bbox_fields_and_json_roundtrip()
    test_emoji_font_selection_is_optional_and_platform_aware()
    test_uniform_group_scaling_preserves_relative_geometry_and_bounds()
    test_edge_resize_handles_type_outline_palette_and_leave_cursor()
    print("test_bbox_prompt: ok")


if __name__ == "__main__":
    main()
