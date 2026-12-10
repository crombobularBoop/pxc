"""Native Tk editor for MOSS-Image JSON/bounding-box prompts.

Each item's ``bbox`` is stored in MOSS' native
``abs_centralized`` / ``yxyx`` coordinate space from creation onward.
The canvas maps pointer positions to and from that coordinate space for
interaction and drawing; prompt export writes the stored bbox unchanged.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageOps, ImageTk

from . import winlink


PRESETS_FILE = "bbox_prompt_presets.json"
BOX_TEMPLATES_FILE = "bbox_prompt_box_templates.json"
LABELS = ("object", "character", "text")
HANDLE_SIZE = 7
HANDLE_HIT_RADIUS = 13
MIN_BOX = 2
GRID_SPACINGS = (8, 16, 32, 64, 128)
TYPE_OUTLINE_COLORS = {
    "object": "#56B4E9",     # blue
    "character": "#E76F51", # vermilion / coral
    "text": "#C792EA",      # purple
}


def empty_state(width: int, height: int) -> dict:
    """An empty editor document with its source PhotoCraft dimensions."""
    return {"width": max(1, int(width)), "height": max(1, int(height)),
            "summary": {"caption": ""}, "items": []}


def _number(value):
    """MOSS examples use integer pixel coordinates; retain that representation."""
    return int(round(float(value)))


def bbox_from_canvas_edges(left: float, top: float, right: float, bottom: float,
                           width: int, height: int) -> list[int]:
    """Create a native MOSS [y1, x1, y2, x2] bbox from image-space edge points.

    This is used only when a user draws or resizes a box. The returned list is
    the editor's stored representation and the exact representation MOSS gets.
    """
    W, H = float(width), float(height)
    x1, x2 = sorted((float(left), float(right)))
    y1, y2 = sorted((float(top), float(bottom)))
    return [_number(y1 - H / 2), _number(x1 - W / 2),
            _number(y2 - H / 2), _number(x2 - W / 2)]


def bbox_to_canvas_edges(bbox, width: int, height: int) -> tuple[float, float, float, float]:
    """Map a native MOSS bbox to image-space edges for canvas display/hit testing."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox must contain four yxyx coordinates")
    y1, x1, y2, x2 = (float(v) for v in bbox)
    return x1 + width / 2, y1 + height / 2, x2 + width / 2, y2 + height / 2


def bbox_offset(bbox, dx: float, dy: float, width: int, height: int) -> list[int]:
    """Move a native MOSS bbox, keeping its size and its native coordinate order."""
    y1, x1, y2, x2 = (float(v) for v in bbox)
    box_w, box_h = x2 - x1, y2 - y1
    half_w, half_h = float(width) / 2, float(height) / 2
    new_x1 = max(-half_w, min(half_w - box_w, x1 + dx))
    new_y1 = max(-half_h, min(half_h - box_h, y1 + dy))
    return clamp_bbox([new_y1, new_x1, new_y1 + box_h, new_x1 + box_w], width, height)


def clamp_bbox(bbox, width: int, height: int) -> list[int]:
    """Clamp a native MOSS bbox to the document while keeping at least 2 px sides."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox must contain four yxyx coordinates")
    y1, x1, y2, x2 = (float(v) for v in bbox)
    W, H = float(width), float(height)
    y1 = max(-H / 2, min(H / 2 - MIN_BOX, y1))
    x1 = max(-W / 2, min(W / 2 - MIN_BOX, x1))
    y2 = max(y1 + MIN_BOX, min(H / 2, y2))
    x2 = max(x1 + MIN_BOX, min(W / 2, x2))
    return [_number(y1), _number(x1), _number(y2), _number(x2)]


def scale_bbox(bbox, old_width: int, old_height: int, width: int, height: int) -> list[int]:
    """Scale native centered pixel coordinates to a new document resolution."""
    sx, sy = float(width) / max(1, int(old_width)), float(height) / max(1, int(old_height))
    y1, x1, y2, x2 = (float(v) for v in bbox)
    return clamp_bbox([y1 * sy, x1 * sx, y2 * sy, x2 * sx], width, height)


def _normalise_item(item: dict, width: int, height: int) -> dict:
    label = str(item.get("label", "object"))
    if label not in LABELS:
        label = "object"
    bbox = item.get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        bbox = [-height / 8, -width / 8, height / 8, width / 8]
    bbox = clamp_bbox(bbox, width, height)
    tags = item.get("tags", [])
    if isinstance(tags, str):
        tags = [x.strip() for x in tags.split(",") if x.strip()]
    if not isinstance(tags, list):
        tags = []
    out = {"label": label, "caption": str(item.get("caption", "")),
           "tags": [str(x).strip() for x in tags if str(x).strip()],
           "bbox": bbox,
           # These are editor metadata, deliberately excluded from build_prompt().
           "locked": bool(item.get("locked", False)),
           "visible": bool(item.get("visible", True)),
           "include_in_prompt": bool(item.get("include_in_prompt", True))}
    if label == "text":
        out["text"] = str(item.get("text", ""))
    return out


def normalise_state(state: dict | None, width: int, height: int) -> dict:
    """Return safe native-MOSS editor state for the current document dimensions."""
    W, H = max(1, int(width)), max(1, int(height))
    if not isinstance(state, dict):
        return empty_state(W, H)
    old_w = max(1, int(state.get("width", W) or W))
    old_h = max(1, int(state.get("height", H) or H))
    summary = state.get("summary")
    if isinstance(summary, str):
        summary = {"caption": summary}
    if not isinstance(summary, dict):
        summary = {}
    items = []
    raw_items = state.get("items", [])
    if isinstance(raw_items, list):
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            bbox = item.get("bbox")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            if (old_w, old_h) != (W, H):
                item["bbox"] = scale_bbox(bbox, old_w, old_h, W, H)
            items.append(_normalise_item(item, W, H))
    out = {"width": W, "height": H,
           "summary": {"caption": str(summary.get("caption", ""))}, "items": items}
    if state.get("background_path"):
        out["background_path"] = str(state["background_path"])
    return out


def build_prompt(state: dict, width: int | None = None, height: int | None = None) -> str:
    """Build MOSS JSON; editor-hidden/excluded/locked metadata never leaks to the workflow."""
    W = int(width or state.get("width") or 1024)
    H = int(height or state.get("height") or 1024)
    s = normalise_state(state, W, H)
    items = []
    for item in s["items"]:
        if not item.get("include_in_prompt", True):
            continue
        row = {"label": item["label"], "caption": item["caption"]}
        if item["tags"]:
            row["tags"] = list(item["tags"])
        if item["label"] == "text":
            row["text"] = item.get("text", "")
        row["bbox"] = list(item["bbox"])
        items.append(row)
    payload = {
        "summary": {"caption": s["summary"]["caption"]},
        "items": items,
        "bbox_coord_space": "abs_centralized",
        "bbox_format": "yxyx",
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)



def _ideogram46_bbox(bbox, width: int, height: int) -> list[int]:
    """Convert centered MOSS pixel yxyx coordinates to Ideogram's normalized 0..1000 yxyx grid."""
    left, top, right, bottom = bbox_to_canvas_edges(bbox, width, height)
    def x(v):
        return max(0, min(1000, round(float(v) * 1000 / max(1, width))))
    def y(v):
        return max(0, min(1000, round(float(v) * 1000 / max(1, height))))
    return [y(top), x(left), y(bottom), x(right)]


def _ideogram46_description(item: dict) -> str:
    """Carry the editor's extra tags into the model's per-region description."""
    desc = str(item.get("caption", "") or "").strip()
    tags = item.get("tags", [])
    if isinstance(tags, list):
        extra = ", ".join(str(tag).strip() for tag in tags if str(tag).strip())
        if extra:
            desc = f"{desc}; {extra}" if desc else extra
    if item.get("label") == "text":
        exact = str(item.get("text", "") or "").strip()
        if exact and f'"{exact}"' not in desc:
            desc = f'{desc}; exact text "{exact}"' if desc else f'exact text "{exact}"'
    return desc


def build_ideogram46_prompt(state: dict, width: int, height: int, mode: str) -> str:
    """Build the native Ideogram 4.6 structured caption for Text to Image or Edit."""
    if mode not in ("txt2img", "edit"):
        raise ValueError("Ideogram 4.6 BBox prompts support Text to Image and Edit only.")
    W, H = max(1, int(width)), max(1, int(height))
    s = normalise_state(state, W, H)
    items = [item for item in s["items"] if item.get("include_in_prompt", True)]

    if mode == "txt2img":
        elements = []
        for item in items:
            is_text = item["label"] == "text"
            element = {
                "type": "text" if is_text else "obj",
                "bbox": _ideogram46_bbox(item["bbox"], W, H),
            }
            if is_text:
                element["text"] = str(item.get("text", "") or "")
            element["desc"] = _ideogram46_description(item)
            elements.append(element)
        caption = {}
        overview = s["summary"]["caption"].strip()
        if overview:
            caption["high_level_description"] = overview
        caption["compositional_deconstruction"] = {
            "background": "",
            "elements": elements,
        }
        return json.dumps(caption, ensure_ascii=False, separators=(",", ":"))

    # KJNodes' Ideogram 4.6 Edit Prompt Builder emits this wrapped instruction
    # caption and uses these four lists. The BBox editor has change targets but
    # no separate keep/style categories, so its regions become content changes.
    changes = []
    for item in items:
        is_text = item["label"] == "text"
        changes.append({
            "type": "text" if is_text else "obj",
            "bbox": _ideogram46_bbox(item["bbox"], W, H),
            "desc": _ideogram46_description(item),
        })
    instruction = {
        "high_level_instruction": s["summary"]["caption"].strip(),
        "content_change_instructions": changes,
        "content_that_stay_the_same": [],
        "style_change_instructions": [],
        "style_that_stay_the_same": [],
    }
    return json.dumps({"instruction_caption": instruction}, ensure_ascii=False, separators=(",", ":"))


def is_ideogram46_bbox_prompt(prompt: str, mode: str) -> bool:
    """Recognize the native Ideogram 4.6 structured caption used by the selected generation route."""
    try:
        data = json.loads(prompt)
    except (TypeError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    if mode == "txt2img":
        composition = data.get("compositional_deconstruction")
        return (isinstance(composition, dict) and isinstance(composition.get("background"), str)
                and isinstance(composition.get("elements"), list))
    if mode == "edit":
        caption = data.get("instruction_caption")
        if not isinstance(caption, dict):
            return False
        keys = ("content_change_instructions", "content_that_stay_the_same",
                "style_change_instructions", "style_that_stay_the_same")
        return (isinstance(caption.get("high_level_instruction"), str)
                and all(isinstance(caption.get(key), list) for key in keys))
    return False


def supports_bbox_editor(model_key: str, mode: str) -> bool:
    """Whether the visual JSON/BBox editor is offered for this model and mode."""
    return (model_key == "moss" and mode == "bbox_prompt") or (model_key == "ideogram46" and mode in ("txt2img", "edit"))


def is_bbox_prompt(prompt: str) -> bool:
    """Whether `prompt` is a valid structured BBox JSON payload understood by the editor."""
    try:
        data = json.loads(prompt)
    except (TypeError, ValueError):
        return False
    return (isinstance(data, dict) and isinstance(data.get("summary"), dict)
            and isinstance(data.get("items"), list)
            and data.get("bbox_coord_space") == "abs_centralized"
            and data.get("bbox_format") == "yxyx")


def parse_prompt(prompt: str, width: int, height: int) -> dict | None:
    """Recover editor data from an existing native MOSS prompt, or return None."""
    if not is_bbox_prompt(prompt):
        return None
    data = json.loads(prompt)
    return normalise_state(data, width, height)


def load_presets(config_dir: str | Path) -> dict:
    path = Path(config_dir) / PRESETS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(data, dict) else {}


def save_presets(config_dir: str | Path, presets: dict) -> bool:
    path = Path(config_dir) / PRESETS_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError):
        return False


def load_box_templates(config_dir: str | Path) -> dict:
    """Load named single-BBox templates, separate from whole-editor presets."""
    path = Path(config_dir) / BOX_TEMPLATES_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def save_box_templates(config_dir: str | Path, templates: dict) -> bool:
    """Persist named per-box templates independently of the editor's full-scene presets."""
    path = Path(config_dir) / BOX_TEMPLATES_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(templates, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError):
        return False


def make_box_template(item: dict, width: int, height: int) -> dict:
    """Store one box's editable content and relative size, never its absolute canvas position."""
    clean = _normalise_item(item, width, height)
    left, top, right, bottom = bbox_to_canvas_edges(clean["bbox"], width, height)
    result = {"label": clean["label"], "caption": clean["caption"], "tags": list(clean["tags"]),
              "size_ratio": [max(0.01, (right - left) / width), max(0.01, (bottom - top) / height)],
              "include_in_prompt": clean["include_in_prompt"]}
    if clean["label"] == "text":
        result["text"] = clean.get("text", "")
    return result


def apply_box_template(item: dict | None, template: dict, width: int, height: int,
                       center: tuple[float, float] | None = None) -> dict:
    """Apply template contents and relative size to a box, preserving its center by default."""
    source = _normalise_item(template, width, height)
    if item is None:
        cx, cy = center or (width / 2, height / 2)
    else:
        left, top, right, bottom = bbox_to_canvas_edges(item["bbox"], width, height)
        cx, cy = (left + right) / 2, (top + bottom) / 2
    ratio = template.get("size_ratio", [0.2, 0.2])
    try:
        rw, rh = float(ratio[0]), float(ratio[1])
    except (TypeError, ValueError, IndexError):
        rw, rh = 0.2, 0.2
    box_w = max(MIN_BOX, min(width, rw * width))
    box_h = max(MIN_BOX, min(height, rh * height))
    bbox = bbox_from_canvas_edges(cx - box_w / 2, cy - box_h / 2,
                                  cx + box_w / 2, cy + box_h / 2, width, height)
    return {"label": source["label"], "caption": source["caption"], "tags": list(source["tags"]),
            "bbox": bbox, "locked": False if item is None else bool(item.get("locked", False)),
            "visible": True if item is None else bool(item.get("visible", True)),
            "include_in_prompt": bool(template.get("include_in_prompt", True)),
            **({"text": source.get("text", "")} if source["label"] == "text" else {})}


def snap_value(value: float, spacing: int) -> float:
    """Snap one document-space coordinate to the nearest grid line."""
    step = max(1, int(spacing))
    return float(round(float(value) / step) * step)


def snap_bbox_to_grid(bbox, spacing: int, width: int, height: int) -> list[int]:
    """Snap a box's top-left anchor while preserving its size and staying inside the document."""
    left, top, _right, _bottom = bbox_to_canvas_edges(bbox, width, height)
    new_left, new_top = snap_value(left, spacing), snap_value(top, spacing)
    # bbox_offset clamps to the canvas without shrinking the box. At a non-grid-aligned
    # image edge, keeping the whole box inside takes precedence over exact grid alignment.
    return bbox_offset(bbox, new_left - left, new_top - top, width, height)


def box_intersects_rect(bbox, rect, width: int, height: int) -> bool:
    """Whether a native MOSS BBox intersects an image-space marquee rectangle."""
    left, top, right, bottom = bbox_to_canvas_edges(bbox, width, height)
    x1, y1, x2, y2 = rect
    return not (right < x1 or left > x2 or bottom < y1 or top > y2)


def bbox_indices_intersecting_rect(items: list[dict], rect, width: int, height: int) -> set[int]:
    """Return visible boxes intersecting an image-space marquee rectangle."""
    return {i for i, item in enumerate(items)
            if item.get("visible", True) and box_intersects_rect(item["bbox"], rect, width, height)}


def toggle_selection_index(indices: set[int], index: int) -> set[int]:
    """Return a copy of a multi-selection with one index toggled."""
    updated = set(indices)
    if index in updated:
        updated.remove(index)
    else:
        updated.add(index)
    return updated


UI_PREFS_FILE = "bbox_prompt_ui.json"
DEFAULT_SASH_FRACTION = 0.65
DEFAULT_DETAIL_SASH_FRACTION = 0.27  # upper BBox list share; Selected box gets the larger lower pane


def load_ui_preferences(config_dir: str | Path) -> dict:
    """Load non-document editor preferences such as splitter position."""
    path = Path(config_dir) / UI_PREFS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    try:
        fraction = float(data.get("sash_fraction", DEFAULT_SASH_FRACTION))
    except (TypeError, ValueError):
        fraction = DEFAULT_SASH_FRACTION
    try:
        detail_fraction = float(data.get("detail_sash_fraction", DEFAULT_DETAIL_SASH_FRACTION))
    except (TypeError, ValueError):
        detail_fraction = DEFAULT_DETAIL_SASH_FRACTION
    try:
        grid_spacing = int(data.get("grid_spacing", 32))
    except (TypeError, ValueError):
        grid_spacing = 32
    if grid_spacing not in GRID_SPACINGS:
        grid_spacing = 32
    return {
        "sash_fraction": max(0.30, min(0.82, fraction)),
        "detail_sash_fraction": max(0.18, min(0.65, detail_fraction)),
        "show_prompts": bool(data.get("show_prompts", False)),
        "show_grid": bool(data.get("show_grid", False)),
        "snap_grid": bool(data.get("snap_grid", False)),
        "grid_spacing": grid_spacing,
    }


def save_ui_preferences(config_dir: str | Path, preferences: dict) -> bool:
    path = Path(config_dir) / UI_PREFS_FILE
    try:
        fraction = float(preferences.get("sash_fraction", DEFAULT_SASH_FRACTION))
        detail_fraction = float(preferences.get("detail_sash_fraction", DEFAULT_DETAIL_SASH_FRACTION))
        payload = {
            "sash_fraction": max(0.30, min(0.82, fraction)),
            "detail_sash_fraction": max(0.18, min(0.65, detail_fraction)),
            "show_prompts": bool(preferences.get("show_prompts", False)),
            "show_grid": bool(preferences.get("show_grid", False)),
            "snap_grid": bool(preferences.get("snap_grid", False)),
            "grid_spacing": int(preferences.get("grid_spacing", 32)),
        }
        if payload["grid_spacing"] not in GRID_SPACINGS:
            payload["grid_spacing"] = 32
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError):
        return False


def bbox_indices_at_point(items: list[dict], x: float, y: float,
                          width: int, height: int, visible_only: bool = True) -> list[int]:
    """Return all hit boxes, topmost first (reverse paint order)."""
    matches = []
    for index in range(len(items) - 1, -1, -1):
        if visible_only and not items[index].get("visible", True):
            continue
        left, top, right, bottom = bbox_to_canvas_edges(items[index]["bbox"], width, height)
        if left <= x <= right and top <= y <= bottom:
            matches.append(index)
    return matches


def next_bbox_under_pointer(indices: list[int], current_index: int) -> int:
    """Select the next box beneath the current selection, wrapping at the bottom."""
    if not indices:
        return -1
    if current_index not in indices:
        return indices[0]
    return indices[(indices.index(current_index) + 1) % len(indices)]


def bbox_group_bounds(bboxes, width: int, height: int) -> tuple[float, float, float, float] | None:
    """Return the image-space union rectangle of a collection of native MOSS boxes."""
    edges = [bbox_to_canvas_edges(bbox, width, height) for bbox in bboxes]
    if not edges:
        return None
    return (min(edge[0] for edge in edges), min(edge[1] for edge in edges),
            max(edge[2] for edge in edges), max(edge[3] for edge in edges))


def uniform_scale_bbox_group(bboxes: dict[int, list[int]], handle: str, pointer: tuple[float, float],
                             width: int, height: int) -> dict[int, list[int]]:
    """Uniformly scale a group of native MOSS boxes from a shared resize handle.

    The opposite corner is the anchor for corner handles; the opposite edge's
    midpoint is the anchor for side handles. Every box receives the same scale
    factor, preserving relative positions, sizes and aspect ratios. Grid snapping
    is intentionally not applied per box because doing so would distort the group.
    """
    if len(bboxes) < 2 or handle not in {"nw", "n", "ne", "e", "se", "s", "sw", "w"}:
        return {int(i): list(bbox) for i, bbox in bboxes.items()}
    edges = {int(i): bbox_to_canvas_edges(bbox, width, height) for i, bbox in bboxes.items()}
    bounds = bbox_group_bounds(list(bboxes.values()), width, height)
    if bounds is None:
        return {int(i): list(bbox) for i, bbox in bboxes.items()}
    left, top, right, bottom = bounds
    group_w, group_h = right - left, bottom - top
    if group_w < MIN_BOX or group_h < MIN_BOX:
        return {int(i): list(bbox) for i, bbox in bboxes.items()}

    px, py = float(pointer[0]), float(pointer[1])
    if handle in ("nw", "ne", "sw", "se"):
        ax = right if "w" in handle else left
        ay = bottom if "n" in handle else top
        moving_x = left if "w" in handle else right
        moving_y = top if "n" in handle else bottom
        vx, vy = moving_x - ax, moving_y - ay
        denominator = vx * vx + vy * vy
        factor = ((px - ax) * vx + (py - ay) * vy) / denominator if denominator else 1.0
    elif handle == "e":
        ax, ay = left, (top + bottom) / 2
        factor = (px - ax) / group_w
    elif handle == "w":
        ax, ay = right, (top + bottom) / 2
        factor = (ax - px) / group_w
    elif handle == "s":
        ax, ay = (left + right) / 2, top
        factor = (py - ay) / group_h
    else:  # north: anchor at the bottom midpoint
        ax, ay = (left + right) / 2, bottom
        factor = (ay - py) / group_h

    min_factor = 0.0
    for box_left, box_top, box_right, box_bottom in edges.values():
        min_factor = max(min_factor, MIN_BOX / max(MIN_BOX, box_right - box_left),
                         MIN_BOX / max(MIN_BOX, box_bottom - box_top))
    max_factor = float("inf")
    for low, high, anchor, limit in ((left, right, ax, float(width)),
                                     (top, bottom, ay, float(height))):
        if low < anchor - 1e-9:
            max_factor = min(max_factor, anchor / (anchor - low))
        if high > anchor + 1e-9:
            max_factor = min(max_factor, (limit - anchor) / (high - anchor))
    if max_factor < min_factor:
        return {int(i): list(bbox) for i, bbox in bboxes.items()}
    factor = max(min_factor, min(max_factor, factor))

    result = {}
    for index, (box_left, box_top, box_right, box_bottom) in edges.items():
        scaled = (ax + (box_left - ax) * factor, ay + (box_top - ay) * factor,
                  ax + (box_right - ax) * factor, ay + (box_bottom - ay) * factor)
        result[index] = bbox_from_canvas_edges(*scaled, width, height)
    return result


def word_delete_count(text: str, backwards: bool = True) -> int:
    """Number of characters Ctrl+Backspace/Delete removes, including adjacent whitespace.

    A word is treated as a non-whitespace run. This makes punctuation and emoji
    sequences part of the token being deleted instead of leaving stray symbols.
    """
    value = str(text or "")
    if not value:
        return 0
    if backwards:
        index = len(value) - 1
        while index >= 0 and value[index].isspace():
            index -= 1
        while index >= 0 and not value[index].isspace():
            index -= 1
        return len(value) - index - 1
    index = 0
    while index < len(value) and value[index].isspace():
        index += 1
    while index < len(value) and not value[index].isspace():
        index += 1
    return index


def choose_emoji_font_family(families) -> str | None:
    """Choose an installed emoji-capable font for text fields, without requiring one on every OS."""
    available = {str(name).casefold(): str(name) for name in families}
    for candidate in ("Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji",
                      "Noto Emoji", "Segoe UI Symbol", "Symbola"):
        if candidate.casefold() in available:
            return available[candidate.casefold()]
    return None


def type_outline_color(label: str) -> str:
    """High-contrast, type-specific BBox outline color for the dark canvas."""
    return TYPE_OUTLINE_COLORS.get(str(label), TYPE_OUTLINE_COLORS["object"])


def resize_cursor(handle: str) -> str:
    """Return a Tk cursor shape that signals the handle's resize direction."""
    return {
        "nw": "top_left_corner", "se": "bottom_right_corner",
        "ne": "top_right_corner", "sw": "bottom_left_corner",
        "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
        "e": "sb_h_double_arrow", "w": "sb_h_double_arrow",
    }.get(handle, "sizing")


BBOX_TREEVIEW_STYLE = "BBoxPrompt.Treeview"
BBOX_TREEVIEW_HEADING_STYLE = "BBoxPrompt.Treeview.Heading"
BBOX_LIST_BACKGROUND = "#292929"
BBOX_LIST_FOREGROUND = "#eeeeee"
BBOX_LIST_SELECTED_BACKGROUND = "#3d657d"
BBOX_LIST_HEADING_BACKGROUND = "#353535"


def configure_bbox_treeview_style(style):
    """Give the BBox list an explicit dark palette instead of inheriting Tk's white Treeview defaults.

    PxC's regular widgets use the clam theme, but Treeview's row and field colours are separate from
    the ordinary ttk defaults. Set both explicitly and define selected-state colours independently.
    """
    style.configure(
        BBOX_TREEVIEW_STYLE,
        background=BBOX_LIST_BACKGROUND,
        fieldbackground=BBOX_LIST_BACKGROUND,
        foreground=BBOX_LIST_FOREGROUND,
        bordercolor="#505050",
        lightcolor=BBOX_LIST_BACKGROUND,
        darkcolor=BBOX_LIST_BACKGROUND,
        rowheight=24,
        relief="flat",
    )
    style.map(
        BBOX_TREEVIEW_STYLE,
        background=[("selected", BBOX_LIST_SELECTED_BACKGROUND), ("!selected", BBOX_LIST_BACKGROUND)],
        foreground=[("selected", "#ffffff"), ("!selected", BBOX_LIST_FOREGROUND)],
    )
    style.configure(
        BBOX_TREEVIEW_HEADING_STYLE,
        background=BBOX_LIST_HEADING_BACKGROUND,
        foreground=BBOX_LIST_FOREGROUND,
        bordercolor="#505050",
        lightcolor=BBOX_LIST_HEADING_BACKGROUND,
        darkcolor=BBOX_LIST_HEADING_BACKGROUND,
        relief="flat",
        padding=(5, 4),
    )
    style.map(
        BBOX_TREEVIEW_HEADING_STYLE,
        background=[("active", "#454545"), ("!active", BBOX_LIST_HEADING_BACKGROUND)],
        foreground=[("active", "#ffffff"), ("!active", BBOX_LIST_FOREGROUND)],
    )


class BBoxPromptEditor:
    """Resizable modal editor. `show()` returns editor state when accepted, else None."""

    def __init__(self, parent, state: dict, width: int, height: int, config_dir: str | Path,
                 canvas_image_callback=None):
        self.parent = parent
        self.width, self.height = max(1, int(width)), max(1, int(height))
        self.config_dir = Path(config_dir)
        self.canvas_image_callback = canvas_image_callback
        self.state = normalise_state(state, self.width, self.height)
        self.presets = load_presets(self.config_dir)
        self.box_templates = load_box_templates(self.config_dir)
        self.ui_preferences = load_ui_preferences(self.config_dir)
        self.result = None
        self.selected = -1
        self.selected_indices: set[int] = set()
        self._undo = []
        self._redo = []
        self._clipboard = None
        self._background = None
        self._background_photo = None
        self._view = (0.0, 0.0, 1.0)
        self._drag = None
        self._drawn = []
        self._loading_fields = False
        self._field_edit_before = None
        self._divider_initialised = False
        self._detail_divider_initialised = False
        self._marquee = None

        self.win = tk.Toplevel(parent)
        self.win.title("JSON / Bounding boxes")
        self.win.transient(parent)
        self.win.geometry("1180x790")
        self.win.minsize(860, 600)
        self.win.rowconfigure(1, weight=1)
        self.win.columnconfigure(0, weight=1)
        self.win.protocol("WM_DELETE_WINDOW", self._cancel)
        self._build()
        self._restore_background()
        self._refresh()
        # The Text/Entry class binding runs before the Toplevel binding. If a
        # text field owns the event, let its normal Delete action finish and stop
        # this editor-level shortcut from deleting the selected BBox as well.
        self.win.bind("<Delete>", self._delete_key)
        self.win.bind("<Control-z>", lambda e: self.undo())
        self.win.bind("<Control-y>", lambda e: self.redo())
        self.win.bind("<Control-d>", self._duplicate_shortcut)
        # Apply native ownership only after Tk has created and laid out the
        # Toplevel HWND. Keep it above its PxC/PhotoCraft owner, not globally
        # topmost; this is a z-order relationship, not an input grab.
        try:
            self.win.update_idletasks()
            if winlink.available():
                winlink.own(self.win, parent)
        except Exception:
            pass
        self.win.grab_set()

    def show(self):
        self.win.wait_window()
        return self.result

    def _build(self):
        top = ttk.Frame(self.win, padding=8)
        top.grid(row=0, column=0, sticky="ew")
        controls = [
            ("Add box", self.add_box), ("Duplicate", self.duplicate_selected), ("Delete", self.delete_selected),
            ("Undo", self.undo), ("Redo", self.redo), ("Copy", self.copy_selected), ("Paste", self.paste_box),
            ("Clear all", self.clear_all),
        ]
        for i, (label, command) in enumerate(controls):
            ttk.Button(top, text=label, command=command).grid(row=0, column=i, padx=(0, 4))
        ttk.Button(top, text="PhotoCraft image", command=self.use_photocraft_image).grid(row=0, column=len(controls), padx=(8, 4))
        ttk.Button(top, text="Import background…", command=self.import_background).grid(row=0, column=len(controls) + 1, padx=4)
        self.v_show_bg = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Show background", variable=self.v_show_bg, command=self._draw_canvas).grid(row=0, column=len(controls) + 2, padx=8)
        ttk.Label(top, text=f"Document: {self.width} × {self.height} px").grid(row=0, column=len(controls) + 3, padx=(8, 0))

        grid_controls = ttk.Frame(top)
        grid_controls.grid(row=1, column=0, columnspan=len(controls) + 4, sticky="w", pady=(6, 0))
        self.v_show_grid = tk.BooleanVar(value=bool(self.ui_preferences.get("show_grid", False)))
        self.v_snap_grid = tk.BooleanVar(value=bool(self.ui_preferences.get("snap_grid", False)))
        self.v_grid_spacing = tk.IntVar(value=int(self.ui_preferences.get("grid_spacing", 32)))
        ttk.Checkbutton(grid_controls, text="Show grid", variable=self.v_show_grid,
                        command=self._grid_preferences_changed).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(grid_controls, text="Snap to grid", variable=self.v_snap_grid,
                        command=self._grid_preferences_changed).pack(side="left", padx=(0, 10))
        ttk.Label(grid_controls, text="Grid spacing").pack(side="left", padx=(0, 4))
        self.cb_grid_spacing = ttk.Combobox(grid_controls, width=6, state="readonly",
                                            values=[str(n) for n in GRID_SPACINGS],
                                            textvariable=self.v_grid_spacing)
        self.cb_grid_spacing.pack(side="left")
        self.cb_grid_spacing.bind("<<ComboboxSelected>>", self._grid_preferences_changed)

        self.body = ttk.Panedwindow(self.win, orient="horizontal")
        self.body.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        left = ttk.Frame(self.body, padding=(0, 0, 8, 0))
        right = ttk.Frame(self.body, padding=(8, 0, 0, 0))
        self.body.add(left, weight=4)
        self.body.add(right, weight=2)
        self.body.bind("<Configure>", self._restore_divider_position, add="+")
        self.body.bind("<ButtonRelease-1>", lambda _e: self.win.after_idle(self._save_ui_preferences), add="+")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(left, bg="#202020", highlightthickness=1, highlightbackground="#555555", cursor="crosshair")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw_canvas())
        self.canvas.bind("<ButtonPress-1>", self._canvas_press)
        self.canvas.bind("<B1-Motion>", self._canvas_motion)
        self.canvas.bind("<ButtonRelease-1>", self._canvas_release)
        self.canvas.bind("<Motion>", self._canvas_hover)
        self.canvas.bind("<Leave>", self._canvas_leave, add="+")
        self.canvas.bind("<Enter>", self._canvas_hover, add="+")
        self.canvas.bind("<Button-3>", self._canvas_context_menu)
        footer = ttk.Frame(left)
        footer.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        ttk.Label(footer, text="Drag to draw/move; handles resize. Select multiple with Shift. Drag group handles to scale together. Ctrl+drag draws on top.").pack(side="left", anchor="w")
        self.v_show_prompts = tk.BooleanVar(value=bool(self.ui_preferences.get("show_prompts", False)))
        ttk.Checkbutton(footer, text="Show prompts inside boxes", variable=self.v_show_prompts,
                        command=self._toggle_prompt_preview).pack(side="right", padx=(8, 0))

        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        summary = ttk.LabelFrame(right, text="Summary prompt", padding=6)
        summary.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        summary.columnconfigure(0, weight=1)
        # Prefer an installed system emoji font in editable fields. Unicode is
        # preserved as text and in UTF-8/JSON regardless of whether a font exists.
        default_font = tkfont.nametofont("TkDefaultFont", root=self.win).actual()
        emoji_family = choose_emoji_font_family(tkfont.families(self.win))
        self._text_font = (emoji_family or default_font.get("family", "TkDefaultFont"),
                           int(default_font.get("size", 9)))
        text_style = dict(bg="#292929", fg="#eeeeee", insertbackground="#ffffff", selectbackground="#3d657d",
                          relief="flat", highlightthickness=1, highlightbackground="#505050", padx=5, pady=4,
                          font=self._text_font)
        self.t_summary = tk.Text(summary, height=3, wrap="word", undo=True, **text_style)
        self.t_summary.grid(row=0, column=0, sticky="ew")
        self.t_summary.insert("1.0", self.state["summary"]["caption"])
        self._bind_summary_text(self.t_summary, self._summary_changed)

        # A second, vertical splitter gives the user independent control over
        # the BBox list and the Selected box editor. The lower pane is larger
        # by default so there is room to write longer captions/prompts.
        self.detail_split = ttk.Panedwindow(right, orient="vertical")
        self.detail_split.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        self.detail_split.bind("<Configure>", self._restore_detail_divider_position, add="+")
        self.detail_split.bind("<ButtonRelease-1>",
                               lambda _e: self.win.after_idle(self._save_ui_preferences), add="+")

        listing = ttk.LabelFrame(self.detail_split, text="Bounding boxes", padding=6)
        self.detail_split.add(listing, weight=1)
        listing.rowconfigure(0, weight=1)
        listing.columnconfigure(0, weight=1)
        # A Treeview gives the list real status columns instead of mixing
        # lock/visibility flags into the caption text. The three status states
        # are: blank = visible and included, crossed eye = hidden on canvas,
        # red cross = excluded from the final prompt. Both status icons are
        # shown when both flags are off.
        self._list_style = ttk.Style(self.win)
        configure_bbox_treeview_style(self._list_style)
        self.listbox = ttk.Treeview(listing, columns=("state", "box"),
                                    show="headings", selectmode="extended", height=7,
                                    style=BBOX_TREEVIEW_STYLE)
        # Lock, canvas visibility and prompt inclusion share one compact State column.
        # Unlocked + visible + included is intentionally represented by an empty cell.
        self.listbox.heading("state", text="State", anchor="center")
        self.listbox.heading("box", text="Bounding box", anchor="w")
        self.listbox.column("state", width=90, minwidth=76, stretch=False, anchor="center")
        self.listbox.column("box", width=220, minwidth=100, stretch=True, anchor="w")
        self.listbox.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(listing, orient="vertical", command=self.listbox.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.bind("<<TreeviewSelect>>", self._list_select)
        self.listbox.bind("<Button-3>", self._list_context_menu)

        self.fields = ttk.LabelFrame(self.detail_split, text="Selected box", padding=6)
        fields = self.fields
        self.detail_split.add(fields, weight=4)
        fields.columnconfigure(1, weight=1)
        fields.rowconfigure(1, weight=2)
        fields.rowconfigure(3, weight=3)
        ttk.Label(fields, text="Type").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        type_frame = ttk.Frame(fields)
        type_frame.grid(row=0, column=1, sticky="w", pady=2)
        self.type_buttons = {}
        for label in LABELS:
            btn = tk.Button(type_frame, text=label.title(), command=lambda value=label: self.set_label(value),
                            bg="#3d3d3d", fg="#eeeeee", activebackground="#527f98", activeforeground="#ffffff",
                            relief="raised", bd=1, padx=12, pady=3, takefocus=True)
            btn.pack(side="left", padx=(0, 5))
            self.type_buttons[label] = btn

        ttk.Label(fields, text="Prompt").grid(row=1, column=0, sticky="nw", padx=(0, 6), pady=2)
        self.t_caption = tk.Text(fields, height=3, wrap="word", undo=True, **text_style)
        self.t_caption.grid(row=1, column=1, sticky="nsew", pady=2)
        self._bind_live_text(self.t_caption, self._caption_changed)

        ttk.Label(fields, text="Tags").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        self.v_tags = tk.StringVar()
        self.v_tags.trace_add("write", self._variable_field_changed)
        self.e_tags = ttk.Entry(fields, textvariable=self.v_tags, font=self._text_font)
        self.e_tags.grid(row=2, column=1, sticky="ew", pady=2)
        self._bind_live_entry(self.e_tags)

        self.lbl_text_render = ttk.Label(fields, text="Text to render")
        self.lbl_text_render.grid(row=3, column=0, sticky="nw", padx=(0, 6), pady=2)
        self.t_text_render = tk.Text(fields, height=5, wrap="word", undo=True, **text_style)
        self.t_text_render.grid(row=3, column=1, sticky="nsew", pady=2)
        self._bind_live_text(self.t_text_render, self._text_render_changed)

        self.v_box_visible = tk.BooleanVar(value=True)
        self.v_include_prompt = tk.BooleanVar(value=True)
        flag_row = ttk.Frame(fields)
        flag_row.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        self.cb_box_visible = ttk.Checkbutton(flag_row, text="Visible on canvas", variable=self.v_box_visible,
                                              command=self._selected_visibility_changed)
        self.cb_box_visible.pack(side="left", padx=(0, 12))
        self.cb_include_prompt = ttk.Checkbutton(flag_row, text="Include in prompt", variable=self.v_include_prompt,
                                                 command=self._selected_include_changed)
        self.cb_include_prompt.pack(side="left")

        template_row = ttk.Frame(fields)
        template_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        template_row.columnconfigure(1, weight=1)
        ttk.Label(template_row, text="Single-box template").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.v_box_template = tk.StringVar(value="")
        self.cb_box_template = ttk.Combobox(template_row, textvariable=self.v_box_template,
                                            values=sorted(self.box_templates), state="readonly")
        self.cb_box_template.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        self.cb_box_template.bind("<<ComboboxSelected>>", self._box_template_selection_changed)
        self.b_save_box_template = ttk.Button(template_row, text="Save…", command=self.save_box_template)
        self.b_save_box_template.grid(row=0, column=2, padx=2)

        template_actions = ttk.Frame(fields)
        template_actions.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(3, 0))
        self.b_apply_box_template = ttk.Button(template_actions, text="Apply", command=self.apply_selected_box_template)
        self.b_apply_box_template.pack(side="left", padx=(0, 4))
        self.b_new_box_template = ttk.Button(template_actions, text="New box", command=self.create_box_from_template)
        self.b_new_box_template.pack(side="left", padx=4)
        self.b_rename_box_template = ttk.Button(template_actions, text="Rename", command=self.rename_box_template)
        self.b_rename_box_template.pack(side="left", padx=4)
        self.b_delete_box_template = ttk.Button(template_actions, text="Delete", command=self.delete_box_template)
        self.b_delete_box_template.pack(side="left", padx=4)

        bottom = ttk.Frame(right)
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.columnconfigure(1, weight=1)
        ttk.Button(bottom, text="Save preset…", command=self.save_preset).grid(row=0, column=0, padx=(0, 4))
        self.v_preset = tk.StringVar(value="")
        self.cb_preset = ttk.Combobox(bottom, textvariable=self.v_preset, values=sorted(self.presets), state="readonly")
        self.cb_preset.grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(bottom, text="Load", command=self.load_preset).grid(row=0, column=2, padx=4)
        ttk.Button(bottom, text="Delete", command=self.delete_preset).grid(row=0, column=3, padx=(4, 0))

        actions = ttk.Frame(self.win, padding=(8, 0, 8, 8))
        actions.grid(row=2, column=0, sticky="ew")
        ttk.Button(actions, text="Cancel", command=self._cancel).pack(side="right", padx=(4, 0))
        ttk.Button(actions, text="Use prompt", command=self._accept).pack(side="right")

        # Tk's Text and Entry class bindings give Ctrl+D their own delete-character
        # action. Bind at the widget tag first so the editor shortcut duplicates the
        # selected box instead of also deleting text under the insertion cursor.
        for widget in (self.t_summary, self.t_caption, self.t_text_render, self.e_tags,
                       self.cb_box_template, self.cb_preset, self.cb_grid_spacing):
            widget.bind("<Control-d>", self._duplicate_shortcut, add="+")
        for widget in (self.t_summary, self.t_caption, self.t_text_render, self.e_tags):
            widget.bind("<Control-BackSpace>", self._delete_previous_word, add="+")
            widget.bind("<Control-Delete>", self._delete_next_word, add="+")

    def _is_text_edit_widget(self, widget) -> bool:
        return any(widget is getattr(self, name, None)
                   for name in ("t_summary", "t_caption", "t_text_render", "e_tags"))

    def _delete_key(self, event=None):
        if event is not None and self._is_text_edit_widget(getattr(event, "widget", None)):
            return "break"  # the Text/Entry class binding has already edited the text
        self.delete_selected()
        return "break"

    def _delete_previous_word(self, event=None):
        return self._delete_word(event, backwards=True)

    def _delete_next_word(self, event=None):
        return self._delete_word(event, backwards=False)

    def _delete_word(self, event, backwards: bool):
        widget = getattr(event, "widget", None)
        if not self._is_text_edit_widget(widget):
            return "break"
        self._begin_field_edit()
        try:
            if isinstance(widget, tk.Text):
                selection = widget.tag_ranges("sel")
                if selection:
                    start, end = selection[0], selection[1]
                    widget.delete(start, end)
                    widget.mark_set("insert", start)
                elif backwards:
                    before = widget.get("1.0", "insert")
                    count = word_delete_count(before, True)
                    if count:
                        widget.delete(f"insert - {count} chars", "insert")
                else:
                    after = widget.get("insert", "end-1c")
                    count = word_delete_count(after, False)
                    if count:
                        widget.delete("insert", f"insert + {count} chars")
                widget.see("insert")
            else:
                if widget.selection_present():
                    start, end = widget.index("sel.first"), widget.index("sel.last")
                    widget.delete(start, end)
                    widget.icursor(start)
                else:
                    value = widget.get()
                    cursor = widget.index("insert")
                    if backwards:
                        count = word_delete_count(value[:cursor], True)
                        if count:
                            widget.delete(cursor - count, cursor)
                            widget.icursor(cursor - count)
                    else:
                        count = word_delete_count(value[cursor:], False)
                        if count:
                            widget.delete(cursor, cursor + count)
                            widget.icursor(cursor)
            self._schedule_live_commit()
        except (tk.TclError, AttributeError, TypeError):
            pass
        return "break"

    def _duplicate_shortcut(self, _event=None):
        self.duplicate_selected()
        return "break"

    def _bind_live_text(self, widget, callback):
        widget.bind("<FocusIn>", self._begin_field_edit, add="+")
        widget.bind("<FocusOut>", self._finish_field_edit, add="+")
        widget.bind("<KeyRelease>", callback, add="+")
        widget.bind("<<Paste>>", self._schedule_live_commit, add="+")
        widget.bind("<<Cut>>", self._schedule_live_commit, add="+")

    def _bind_summary_text(self, widget, callback):
        """Begin an undo transaction only when the user edits the summary.

        Moving focus into or out of this field without changing its text should
        not create an undo step or otherwise manipulate window activation.
        """
        # No raise/lift on FocusIn: the window manager's native owner chain
        # keeps this dialog above its PxC/PhotoCraft owner without stealing or
        # bouncing activation when a text control is clicked.
        widget.bind("<FocusOut>", self._finish_field_edit, add="+")
        widget.bind("<KeyPress>", self._begin_field_edit, add="+")
        widget.bind("<KeyRelease>", callback, add="+")
        widget.bind("<<Paste>>", self._begin_and_schedule_live_commit, add="+")
        widget.bind("<<Cut>>", self._begin_and_schedule_live_commit, add="+")

    def _begin_and_schedule_live_commit(self, _event=None):
        self._begin_field_edit()
        self._schedule_live_commit()

    def _bind_live_entry(self, widget):
        widget.bind("<FocusIn>", self._begin_field_edit, add="+")
        widget.bind("<FocusOut>", self._finish_field_edit, add="+")
        widget.bind("<KeyRelease>", self._schedule_live_commit, add="+")
        widget.bind("<<Paste>>", self._schedule_live_commit, add="+")
        widget.bind("<<Cut>>", self._schedule_live_commit, add="+")

    def _schedule_live_commit(self, _event=None):
        self.win.after_idle(self._commit_live_fields)

    def _begin_field_edit(self, _event=None):
        if self._field_edit_before is None:
            self._commit_live_fields()
            self._field_edit_before = copy.deepcopy(self.state)

    def _finish_field_edit(self, _event=None):
        if self._field_edit_before is None:
            self._commit_live_fields()
            return
        self._commit_live_fields()
        before = self._field_edit_before
        self._field_edit_before = None
        if before != self.state:
            self._undo.append(before)
            if len(self._undo) > 100:
                self._undo.pop(0)
            self._redo.clear()

    def _commit_live_fields(self):
        if hasattr(self, "t_summary"):
            try:
                self.state["summary"]["caption"] = self.t_summary.get("1.0", "end-1c")
            except tk.TclError:
                pass
        item = self._selected_item()
        if item is None:
            return
        try:
            item["caption"] = self.t_caption.get("1.0", "end-1c")
        except (AttributeError, tk.TclError):
            pass
        if hasattr(self, "v_tags"):
            tags = self.v_tags.get()
            item["tags"] = [x.strip() for x in tags.split(",") if x.strip()]
        if item.get("label") == "text" and hasattr(self, "t_text_render"):
            try:
                item["text"] = self.t_text_render.get("1.0", "end-1c")
            except tk.TclError:
                pass

    def _summary_changed(self, _event=None):
        self._commit_live_fields()

    def _caption_changed(self, _event=None):
        self._commit_live_fields()
        self._update_list_item(self.selected)

    def _text_render_changed(self, _event=None):
        self._commit_live_fields()
        self._update_list_item(self.selected)

    def _variable_field_changed(self, *_args):
        if self._loading_fields:
            return
        self._commit_live_fields()
        self._update_list_item(self.selected)

    def _update_list_item(self, index):
        if not (0 <= index < len(self.state["items"])) or not hasattr(self, "listbox"):
            return
        item = self.state["items"][index]
        caption = " ".join(str(item.get("caption", "")).split())
        label = item.get("label", "object")
        values = self._list_row_values(index, item, label, caption)
        iid = str(index)
        if self.listbox.exists(iid):
            self.listbox.item(iid, values=values)

    def _snapshot(self):
        self._commit_live_fields()
        return copy.deepcopy(self.state)

    def _push_undo(self):
        self._finish_field_edit()
        self._undo.append(self._snapshot())
        if len(self._undo) > 100:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self):
        self._finish_field_edit()
        if not self._undo:
            return
        self._redo.append(self._snapshot())
        self.state = self._undo.pop()
        self.selected = min(self.selected, len(self.state["items"]) - 1)
        self.selected_indices = {self.selected} if self.selected >= 0 else set()
        self._refresh(sync_summary=True)

    def redo(self):
        self._finish_field_edit()
        if not self._redo:
            return
        self._undo.append(self._snapshot())
        self.state = self._redo.pop()
        self.selected = min(self.selected, len(self.state["items"]) - 1)
        self.selected_indices = {self.selected} if self.selected >= 0 else set()
        self._refresh(sync_summary=True)

    def add_box(self):
        w, h = max(MIN_BOX, self.width // 5), max(MIN_BOX, self.height // 5)
        left, top = (self.width - w) / 2, (self.height - h) / 2
        spacing = int(self.v_grid_spacing.get()) if self.v_snap_grid.get() else None
        if spacing:
            w, h = max(spacing, round(w / spacing) * spacing), max(spacing, round(h / spacing) * spacing)
        bbox = bbox_from_canvas_edges(left, top, left + w, top + h, self.width, self.height)
        if spacing:
            bbox = snap_bbox_to_grid(bbox, spacing, self.width, self.height)
        self._push_undo()
        self.state["items"].append({"label": "object", "caption": "", "tags": [], "bbox": bbox,
                                    "locked": False, "visible": True, "include_in_prompt": True})
        self.selected = len(self.state["items"]) - 1
        self.selected_indices = {self.selected}
        self._refresh()

    def duplicate_selected(self):
        selected = self._selected_items()
        if not selected:
            return
        self._push_undo()
        dx, dy = max(8, self.width // 100), max(8, self.height // 100)
        clones = []
        for _index, item in selected:
            clone = copy.deepcopy(item)
            clone["bbox"] = bbox_offset(clone["bbox"], dx, dy, self.width, self.height)
            if self.v_snap_grid.get():
                clone["bbox"] = snap_bbox_to_grid(clone["bbox"], int(self.v_grid_spacing.get()), self.width, self.height)
            clone["locked"] = False
            clone["visible"] = True
            clones.append(clone)
        insert_at = max(index for index, _ in selected) + 1
        self.state["items"][insert_at:insert_at] = clones
        new_indices = set(range(insert_at, insert_at + len(clones)))
        self._set_selection(new_indices, max(new_indices))
        self._refresh()

    def delete_selected(self):
        deletable = [i for i, item in self._selected_items() if not item.get("locked")]
        if not deletable:
            return
        self._push_undo()
        for index in reversed(deletable):
            del self.state["items"][index]
        self.selected_indices = set()
        self.selected = -1
        self._refresh()

    def clear_all(self):
        if not any(not item.get("locked") for item in self.state["items"]):
            return
        self._push_undo()
        self.state["items"] = [item for item in self.state["items"] if item.get("locked")]
        self.selected_indices = set()
        self.selected = -1
        self._refresh()

    def copy_selected(self):
        item = self._selected_item()
        self._clipboard = copy.deepcopy(item) if item else None

    def paste_box(self):
        if not self._clipboard:
            return
        self._push_undo()
        item = copy.deepcopy(self._clipboard)
        item["bbox"] = bbox_offset(item["bbox"], 16, 16, self.width, self.height)
        if self.v_snap_grid.get():
            item["bbox"] = snap_bbox_to_grid(item["bbox"], int(self.v_grid_spacing.get()), self.width, self.height)
        item["locked"] = False
        item["visible"] = True
        self.state["items"].append(item)
        self.selected = len(self.state["items"]) - 1
        self.selected_indices = {self.selected}
        self._refresh()

    def _selected_item(self):
        return self.state["items"][self.selected] if 0 <= self.selected < len(self.state["items"]) else None

    def _list_select(self, _event=None):
        sel = self.listbox.selection()
        if sel:
            self._finish_field_edit()
            indices = {int(i) for i in sel}
            active_iid = self.listbox.focus()
            active = int(active_iid) if active_iid else -1
            self._set_selection(indices, active if active in indices else max(indices))
            self._show_fields()
            self._draw_canvas()
        else:
            self._finish_field_edit()
            self._set_selection(set())
            self._show_fields()
            self._draw_canvas()

    def _set_selection(self, indices, primary=None, refresh_list=False):
        valid = {int(i) for i in indices if 0 <= int(i) < len(self.state["items"])}
        self.selected_indices = valid
        if primary in valid:
            self.selected = int(primary)
        elif valid:
            self.selected = max(valid)
        else:
            self.selected = -1
        if hasattr(self, "listbox"):
            current = self.listbox.selection()
            current_indices = {int(iid) for iid in current if iid.isdigit()}
            # Treeview emits <<TreeviewSelect>> whenever its selection changes.
            # Avoid clearing/re-setting an already matching selection from that
            # event handler, which would otherwise recurse indefinitely.
            if current_indices != valid:
                if current:
                    self.listbox.selection_remove(*current)
                if valid:
                    self.listbox.selection_set(*(str(index) for index in sorted(valid)))
            if self.selected >= 0:
                self.listbox.focus(str(self.selected))
                self.listbox.see(str(self.selected))
        if refresh_list and hasattr(self, "listbox"):
            self._refresh()

    def select_all(self):
        self._finish_field_edit()
        self._set_selection(range(len(self.state["items"])))
        self._show_fields()
        self._draw_canvas()

    def _grid_preferences_changed(self, _event=None):
        try:
            spacing = int(self.v_grid_spacing.get())
        except (TypeError, ValueError, tk.TclError):
            spacing = 32
        if spacing not in GRID_SPACINGS:
            spacing = 32
            self.v_grid_spacing.set(spacing)
        self.ui_preferences.update(show_grid=bool(self.v_show_grid.get()),
                                   snap_grid=bool(self.v_snap_grid.get()), grid_spacing=spacing)
        self._save_ui_preferences()
        self._draw_canvas()

    def _grid_snap(self, value, limit=None):
        if not self.v_snap_grid.get():
            snapped = float(value)
        else:
            snapped = snap_value(value, int(self.v_grid_spacing.get()))
        return max(0.0, min(float(limit), snapped)) if limit is not None else snapped

    def _selected_visibility_changed(self):
        item = self._selected_item()
        if item is None:
            return
        self._push_undo()
        item["visible"] = bool(self.v_box_visible.get())
        self._update_list_item(self.selected)
        self._draw_canvas()

    def _selected_include_changed(self):
        item = self._selected_item()
        if item is None or item.get("locked"):
            return
        self._push_undo()
        item["include_in_prompt"] = bool(self.v_include_prompt.get())
        self._update_list_item(self.selected)
        self._draw_canvas()

    def _selected_items(self):
        indices = self.selected_indices or ({self.selected} if self.selected >= 0 else set())
        return [(i, self.state["items"][i]) for i in sorted(indices) if 0 <= i < len(self.state["items"])]

    def _toggle_lock_selected(self):
        selected = self._selected_items()
        if not selected:
            return
        new_locked = any(not item.get("locked", False) for _, item in selected)
        self._push_undo()
        for _, item in selected:
            item["locked"] = new_locked
        self._refresh()

    def _set_selected_visibility(self, visible=None):
        selected = self._selected_items()
        if not selected:
            return
        if visible is None:
            visible = any(not item.get("visible", True) for _, item in selected)
        if all(bool(item.get("visible", True)) == bool(visible) for _, item in selected):
            return
        self._push_undo()
        for _, item in selected:
            item["visible"] = bool(visible)
        self._refresh()

    def _set_all_visibility(self, visible: bool):
        if all(bool(item.get("visible", True)) == bool(visible) for item in self.state["items"]):
            return
        self._push_undo()
        for item in self.state["items"]:
            item["visible"] = bool(visible)
        self._refresh()

    def _set_selected_prompt_inclusion(self, include=None):
        selected = self._selected_items()
        if not selected:
            return
        if include is None:
            include = any(not item.get("include_in_prompt", True) for _, item in selected)
        if all(bool(item.get("include_in_prompt", True)) == bool(include) for _, item in selected):
            return
        self._push_undo()
        for _, item in selected:
            item["include_in_prompt"] = bool(include)
        self._refresh()

    def _list_context_menu(self, event):
        iid = self.listbox.identify_row(event.y)
        index = int(iid) if iid and iid.isdigit() else -1
        row_box = self.listbox.bbox(iid) if 0 <= index < len(self.state["items"]) else None
        if row_box and row_box[1] <= event.y <= row_box[1] + row_box[3]:
            if index not in self.selected_indices:
                self._finish_field_edit()
                self._set_selection({index}, index)
                self._show_fields()
                self._draw_canvas()
        self._show_context_menu(event)
        return "break"

    def _canvas_context_menu(self, event):
        kind, _handle, value = self._hit_test(event.x, event.y)
        if kind == "box":
            indices = list(value)
            clicked = indices[0]
            if clicked not in self.selected_indices:
                self._finish_field_edit()
                self._set_selection({clicked}, clicked)
                self._show_fields()
                self._draw_canvas()
        self._show_context_menu(event)
        return "break"

    def _show_context_menu(self, event):
        items = self._selected_items()
        count = len(items)
        some_unlocked = any(not item.get("locked") for _, item in items)
        any_locked = any(item.get("locked") for _, item in items)
        any_visible = any(item.get("visible", True) for _, item in items)
        any_hidden = any(not item.get("visible", True) for _, item in items)
        any_included = any(item.get("include_in_prompt", True) for _, item in items)
        any_excluded = any(not item.get("include_in_prompt", True) for _, item in items)
        menu = tk.Menu(self.win, tearoff=False)
        self._context_menu = menu
        menu.add_command(label=f"Duplicate{f' {count} boxes' if count > 1 else ''}",
                         command=self.duplicate_selected, state="normal" if count else "disabled")
        menu.add_command(label="Lock selected" if some_unlocked else "Unlock selected",
                         command=self._toggle_lock_selected, state="normal" if count else "disabled")
        menu.add_command(label="Hide selected" if any_visible else "Show selected",
                         command=lambda: self._set_selected_visibility(False if any_visible else True),
                         state="normal" if count else "disabled")
        menu.add_command(label="Include in prompt" if any_excluded else "Hide from prompt",
                         command=lambda: self._set_selected_prompt_inclusion(True if any_excluded else False),
                         state="normal" if count and not any_locked else "disabled")
        menu.add_separator()
        menu.add_command(label="Select all", command=self.select_all)
        menu.add_command(label="Show all boxes", command=lambda: self._set_all_visibility(True))
        menu.add_command(label="Hide all boxes", command=lambda: self._set_all_visibility(False))
        menu.add_separator()
        menu.add_command(label="Save selected as single-box template…", command=self.save_box_template,
                         state="normal" if count == 1 else "disabled")
        menu.add_command(label="Apply selected single-box template", command=self.apply_selected_box_template,
                         state="normal" if self.v_box_template.get() and count <= 1 and not any_locked else "disabled")
        menu.add_command(label="Create new box from template", command=self.create_box_from_template,
                         state="normal" if self.v_box_template.get() else "disabled")
        menu.add_separator()
        menu.add_command(label="Delete selected", command=self.delete_selected,
                         state="normal" if some_unlocked else "disabled")
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    def save_box_template(self):
        if self.selected < 0 or self.selected >= len(self.state["items"]):
            return
        self._finish_field_edit()
        item = self._selected_item()
        name = simpledialog.askstring("Save single-box template", "Template name:", parent=self.win)
        if not name or not name.strip():
            return
        self.box_templates[name.strip()] = make_box_template(item, self.width, self.height)
        if not save_box_templates(self.config_dir, self.box_templates):
            messagebox.showerror("Single-box templates", "The template file could not be written.", parent=self.win)
            return
        self.cb_box_template["values"] = sorted(self.box_templates)
        self.v_box_template.set(name.strip())
        self._sync_box_template_buttons()

    def apply_selected_box_template(self):
        name = self.v_box_template.get()
        if name not in self.box_templates:
            return
        selected = self._selected_item()
        if selected is not None and selected.get("locked"):
            return
        self._finish_field_edit()
        self._push_undo()
        if selected is None:
            item = apply_box_template(None, self.box_templates[name], self.width, self.height)
            if self.v_snap_grid.get():
                item["bbox"] = snap_bbox_to_grid(item["bbox"], int(self.v_grid_spacing.get()), self.width, self.height)
            self.state["items"].append(item)
            index = len(self.state["items"]) - 1
        else:
            item = apply_box_template(selected, self.box_templates[name], self.width, self.height)
            if self.v_snap_grid.get():
                item["bbox"] = snap_bbox_to_grid(item["bbox"], int(self.v_grid_spacing.get()), self.width, self.height)
            self.state["items"][self.selected] = item
            index = self.selected
        self._set_selection({index}, index)
        self._refresh()

    def create_box_from_template(self):
        name = self.v_box_template.get()
        if name not in self.box_templates:
            return
        self._finish_field_edit()
        self._push_undo()
        item = apply_box_template(None, self.box_templates[name], self.width, self.height)
        # Offset new boxes slightly from the canvas centre if there is already one there.
        if self.state["items"]:
            item["bbox"] = bbox_offset(item["bbox"], 16, 16, self.width, self.height)
        if self.v_snap_grid.get():
            item["bbox"] = snap_bbox_to_grid(item["bbox"], int(self.v_grid_spacing.get()), self.width, self.height)
        self.state["items"].append(item)
        index = len(self.state["items"]) - 1
        self._set_selection({index}, index)
        self._refresh()

    def delete_box_template(self):
        name = self.v_box_template.get()
        if name not in self.box_templates:
            return
        if not messagebox.askyesno("Delete single-box template", f"Delete “{name}”?", parent=self.win):
            return
        removed = self.box_templates.pop(name)
        if not save_box_templates(self.config_dir, self.box_templates):
            self.box_templates[name] = removed
            messagebox.showerror("Single-box templates", "The template file could not be written.", parent=self.win)
            return
        self.cb_box_template["values"] = sorted(self.box_templates)
        self.v_box_template.set("")
        self._sync_box_template_buttons()

    def rename_box_template(self):
        old_name = self.v_box_template.get()
        if old_name not in self.box_templates:
            return
        new_name = simpledialog.askstring("Rename single-box template", "New template name:",
                                          initialvalue=old_name, parent=self.win)
        if not new_name or not new_name.strip():
            return
        new_name = new_name.strip()
        if new_name in self.box_templates and new_name != old_name:
            messagebox.showwarning("Rename single-box template", f'A template named “{new_name}” already exists.', parent=self.win)
            return
        if new_name != old_name:
            self.box_templates[new_name] = self.box_templates.pop(old_name)
            if not save_box_templates(self.config_dir, self.box_templates):
                # Restore the in-memory name if persistence failed.
                self.box_templates[old_name] = self.box_templates.pop(new_name)
                messagebox.showerror("Single-box templates", "The template file could not be written.", parent=self.win)
                return
        self.cb_box_template["values"] = sorted(self.box_templates)
        self.v_box_template.set(new_name)
        self._sync_box_template_buttons()

    def _refresh(self, sync_summary=False):
        children = self.listbox.get_children("")
        if children:
            self.listbox.delete(*children)
        for i, item in enumerate(self.state["items"]):
            cap = " ".join(str(item.get("caption", "")).split())
            label = item.get("label", "object")
            self.listbox.insert("", "end", iid=str(i), values=self._list_row_values(i, item, label, cap))
        if self.selected >= len(self.state["items"]):
            self.selected = len(self.state["items"]) - 1
        self.selected_indices = {i for i in self.selected_indices if 0 <= i < len(self.state["items"])}
        if self.selected >= 0:
            self.selected_indices.add(self.selected)
        if not self.selected_indices and self.selected >= 0:
            self.selected_indices = {self.selected}
        if self.selected not in self.selected_indices:
            self.selected = max(self.selected_indices) if self.selected_indices else -1
        if self.selected_indices:
            self.listbox.selection_set(*(str(index) for index in sorted(self.selected_indices)))
        if self.selected >= 0:
            self.listbox.focus(str(self.selected))
        if sync_summary and hasattr(self, "t_summary"):
            self.t_summary.delete("1.0", "end")
            self.t_summary.insert("1.0", self.state["summary"]["caption"])
        self._show_fields()
        self._draw_canvas()

    def _show_fields(self):
        item = self._selected_item()
        self._loading_fields = True
        try:
            self.t_caption.configure(state="normal")
            self.t_caption.delete("1.0", "end")
            if item is None:
                self.t_caption.configure(state="disabled")
                self.v_tags.set("")
                self.t_text_render.configure(state="normal")
                self.t_text_render.delete("1.0", "end")
                self.t_text_render.configure(state="disabled")
                self.e_tags.configure(state="disabled")
                for button in self.type_buttons.values():
                    button.configure(state="disabled")
                self.v_box_visible.set(True)
                self.v_include_prompt.set(True)
                self.cb_box_visible.configure(state="disabled")
                self.cb_include_prompt.configure(state="disabled")
            else:
                editable = not item.get("locked", False)
                self.t_caption.configure(state="normal" if editable else "disabled")
                self.t_caption.insert("1.0", item.get("caption", ""))
                self.v_tags.set(", ".join(item.get("tags", [])))
                self.t_text_render.configure(state="normal")
                self.t_text_render.delete("1.0", "end")
                self.t_text_render.insert("1.0", item.get("text", ""))
                self.e_tags.configure(state="normal" if editable else "disabled")
                for button in self.type_buttons.values():
                    button.configure(state="normal" if editable else "disabled")
                self.v_box_visible.set(bool(item.get("visible", True)))
                self.v_include_prompt.set(bool(item.get("include_in_prompt", True)))
                self.cb_box_visible.configure(state="normal")
                self.cb_include_prompt.configure(state="normal" if editable else "disabled")
        finally:
            self._loading_fields = False
        self._sync_text_field()
        self._sync_type_buttons()
        self._sync_box_template_buttons()

    def _box_template_selection_changed(self, _event=None):
        self._sync_box_template_buttons()

    def _sync_box_template_buttons(self):
        if not hasattr(self, "b_save_box_template"):
            return
        item = self._selected_item()
        has_item = item is not None
        single_selection = len(self.selected_indices) <= 1
        has_template = bool(self.v_box_template.get())
        self.b_save_box_template.configure(state="normal" if has_item and single_selection else "disabled")
        self.b_apply_box_template.configure(state="normal" if has_template and has_item and single_selection and not item.get("locked") else "disabled")
        self.b_new_box_template.configure(state="normal" if has_template else "disabled")
        self.b_rename_box_template.configure(state="normal" if has_template else "disabled")
        self.b_delete_box_template.configure(state="normal" if has_template else "disabled")

    def _sync_type_buttons(self):
        item = self._selected_item()
        current = item.get("label", "object") if item else None
        for label, button in self.type_buttons.items():
            if current == label:
                button.configure(bg="#3d657d", fg="#ffffff", relief="sunken",
                                 activebackground="#527f98", activeforeground="#ffffff")
            else:
                button.configure(bg="#3d3d3d", fg="#eeeeee", relief="raised",
                                 activebackground="#527f98", activeforeground="#ffffff")

    def _sync_text_field(self):
        item = self._selected_item()
        is_text = bool(item and item.get("label") == "text")
        if is_text:
            self.lbl_text_render.grid()
            self.t_text_render.grid()
            self.t_text_render.configure(state="normal" if not item.get("locked") else "disabled")
            # 2:3 grid weights give Prompt about 40% and the
            # multiline rendered-text editor about 60% of the vertical space.
            self.t_caption.configure(height=3)
            self.t_text_render.configure(height=5)
            self._fields_rowconfigure(2, 3)
        else:
            self.lbl_text_render.grid_remove()
            self.t_text_render.grid_remove()
            self.t_caption.configure(height=5)
            self._fields_rowconfigure(1, 0)

    def set_label(self, label):
        item = self._selected_item()
        if item is None or item.get("locked") or label not in LABELS or item.get("label") == label:
            return
        self._push_undo()
        item["label"] = label
        if label == "text":
            item.setdefault("text", "")
        else:
            item.pop("text", None)
        self._loading_fields = True
        try:
            self.t_text_render.configure(state="normal")
            self.t_text_render.delete("1.0", "end")
            self.t_text_render.insert("1.0", item.get("text", ""))
        finally:
            self._loading_fields = False
        self._sync_type_buttons()
        self._sync_text_field()
        self._update_list_item(self.selected)

    def _fields_rowconfigure(self, caption_weight: int, render_weight: int):
        self.fields.rowconfigure(1, weight=caption_weight)
        self.fields.rowconfigure(3, weight=render_weight)

    @staticmethod
    def _list_row_values(index, item, label=None, caption=None):
        """Combined State column: lock, canvas visibility and prompt inclusion."""
        if label is None:
            label = item.get("label", "object")
        if caption is None:
            caption = " ".join(str(item.get("caption", "")).split())
        state_icons = []
        if item.get("locked", False):
            state_icons.append("🔒")  # unlocked boxes intentionally have no lock icon
        if not item.get("visible", True):
            state_icons.append("◉̸")  # crossed-eye: hidden on the canvas
        if not item.get("include_in_prompt", True):
            state_icons.append("❌")  # excluded from the final prompt
        preview = f"{index + 1:02d}  {label}  {caption[:84]}"
        return " ".join(state_icons), preview

    def _canvas_box(self):
        cw, ch = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        pad = 18
        scale = min((cw - 2 * pad) / self.width, (ch - 2 * pad) / self.height)
        scale = max(0.001, scale)
        dw, dh = self.width * scale, self.height * scale
        ox, oy = (cw - dw) / 2, (ch - dh) / 2
        self._view = (ox, oy, scale)
        return ox, oy, scale, dw, dh

    def _doc_xy(self, x, y):
        ox, oy, scale = self._view
        return ((x - ox) / scale, (y - oy) / scale)

    def _handles(self, x, y, w, h):
        return {"nw": (x, y), "n": (x + w / 2, y), "ne": (x + w, y),
                "e": (x + w, y + h / 2), "se": (x + w, y + h), "s": (x + w / 2, y + h),
                "sw": (x, y + h), "w": (x, y + h / 2)}

    def _group_resize_indices(self):
        indices = self.selected_indices or ({self.selected} if self.selected >= 0 else set())
        return sorted(i for i in indices if 0 <= i < len(self.state["items"])
                      and not self.state["items"][i].get("locked", False))

    def _group_resize_bounds(self, indices=None):
        indices = self._group_resize_indices() if indices is None else list(indices)
        return bbox_group_bounds([self.state["items"][i]["bbox"] for i in indices],
                                 self.width, self.height)

    def _hit_test(self, cx, cy):
        # Ignore stale/outside-canvas pointer coordinates. The <Leave> handler
        # also resets the cursor so a resize cursor never suggests a dead handle
        # after the pointer has moved into an adjacent panel.
        if not (0 <= cx < self.canvas.winfo_width() and 0 <= cy < self.canvas.winfo_height()):
            return None, None, []
        ox, oy, scale = self._view
        group_indices = self._group_resize_indices()
        if len(group_indices) >= 2:
            bounds = self._group_resize_bounds(group_indices)
            if bounds is not None:
                left, top, right, bottom = bounds
                for name, (hx, hy) in self._handles(left, top, right - left, bottom - top).items():
                    if (cx - (ox + hx * scale)) ** 2 + (cy - (oy + hy * scale)) ** 2 <= HANDLE_HIT_RADIUS ** 2:
                        return "group_handle", name, group_indices
        elif group_indices:
            index = group_indices[0]
            selected_item = self.state["items"][index]
            if selected_item.get("visible", True):
                x1, y1, x2, y2 = bbox_to_canvas_edges(selected_item["bbox"], self.width, self.height)
                for name, (hx, hy) in self._handles(x1, y1, x2 - x1, y2 - y1).items():
                    if (cx - (ox + hx * scale)) ** 2 + (cy - (oy + hy * scale)) ** 2 <= HANDLE_HIT_RADIUS ** 2:
                        return "handle", name, index
        px, py = self._doc_xy(cx, cy)
        indices = bbox_indices_at_point(self.state["items"], px, py, self.width, self.height)
        if indices:
            return "box", None, indices
        return None, None, []

    def _canvas_hover(self, event):
        if self._drag:
            return
        ox, oy, scale = self._view
        inside_image = (ox <= event.x <= ox + self.width * scale
                        and oy <= event.y <= oy + self.height * scale)
        if event.state & 0x0004 and inside_image:  # Control: draw a new box on top of existing boxes.
            cursor = "crosshair"
        else:
            kind, handle, _value = self._hit_test(event.x, event.y)
            if kind in ("handle", "group_handle"):
                cursor = resize_cursor(handle)
            elif not inside_image:
                cursor = "arrow"  # no draw affordance in canvas padding, but edge handles still work
            elif kind == "box":
                topmost = self.state["items"][_value[0]] if _value else None
                cursor = "arrow" if topmost and topmost.get("locked") else "fleur"
            else:
                cursor = "crosshair"
        try:
            self.canvas.configure(cursor=cursor)
        except tk.TclError:
            pass

    def _canvas_leave(self, _event=None):
        if self._drag:
            return
        try:
            self.canvas.configure(cursor="arrow")
        except tk.TclError:
            pass

    def _canvas_press(self, event):
        self._finish_field_edit()
        cx, cy = event.x, event.y
        ox, oy, scale = self._view
        inside_image = (ox <= cx <= ox + self.width * scale
                        and oy <= cy <= oy + self.height * scale)
        # Ctrl+drag always starts a new box, even over an existing box or its handle.
        if event.state & 0x0004:
            if not inside_image:
                return
            raw_start = self._doc_xy(cx, cy)
            snapped_start = ((self._grid_snap(raw_start[0], self.width), self._grid_snap(raw_start[1], self.height))
                             if self.v_snap_grid.get() else raw_start)
            self._drag = {"kind": "draw", "start": snapped_start}
            self._drawn = [snapped_start[0], snapped_start[1], snapped_start[0], snapped_start[1]]
            return

        raw_start = self._doc_xy(cx, cy)
        # Shift+click toggles a box and Shift+drag starts a marquee, even when
        # the pointer happens to be near a resize handle.
        if event.state & 0x0001 and inside_image:
            px, py = self._doc_xy(cx, cy)
            hits = bbox_indices_at_point(self.state["items"], px, py, self.width, self.height)
            self._drag = {"kind": "shift_pending", "start": raw_start, "press_xy": (cx, cy),
                          "hit_indices": hits, "base_selection": set(self.selected_indices)}
            self._marquee = (raw_start[0], raw_start[1], raw_start[0], raw_start[1])
            return

        # Test resize handles before the image-boundary check. Handles centered
        # on the document edge can then be grabbed from their outer half, too.
        kind, handle, value = self._hit_test(cx, cy)
        if kind == "group_handle":
            indices = list(value)
            self._push_undo()
            self._drag = {"kind": "group_resize", "handle": handle,
                          "bboxes": {i: list(self.state["items"][i]["bbox"]) for i in indices}}
        elif kind == "handle":
            index = value
            if self.state["items"][index].get("locked"):
                return
            self._push_undo()
            self.selected = index
            self.selected_indices = {index}
            resize_start = (max(0.0, min(self.width, raw_start[0])),
                            max(0.0, min(self.height, raw_start[1])))
            self._drag = {"kind": "resize", "index": index, "handle": handle, "start": resize_start,
                          "bbox": list(self.state["items"][index]["bbox"])}
            self._refresh()
        elif not inside_image:
            return
        else:
            snapped_start = ((self._grid_snap(raw_start[0], self.width), self._grid_snap(raw_start[1], self.height))
                             if self.v_snap_grid.get() else raw_start)
            if kind == "box":
                indices = list(value)
                # Keep the selected box as the drag target. A stationary click cycles
                # to the next box underneath; movement past the threshold moves this box.
                target = self.selected if self.selected in indices else indices[0]
                self._drag = {"kind": "pending_box", "index": target, "indices": indices,
                              "selected_at_press": self.selected, "selection_at_press": set(self.selected_indices),
                              "start": raw_start,
                              "press_xy": (cx, cy)}
            else:
                self.selected = -1
                self.selected_indices = set()
                self._drag = {"kind": "draw", "start": snapped_start}
                self._refresh()

    def _canvas_motion(self, event):
        if not self._drag:
            return
        x, y = self._doc_xy(event.x, event.y)
        x, y = max(0, min(self.width, x)), max(0, min(self.height, y))
        d = self._drag
        if d["kind"] == "shift_pending":
            dx_screen = event.x - d["press_xy"][0]
            dy_screen = event.y - d["press_xy"][1]
            if (dx_screen * dx_screen + dy_screen * dy_screen) < 9:
                return
            d["kind"] = "marquee"
        if d["kind"] == "marquee":
            self._marquee = (d["start"][0], d["start"][1], x, y)
            self._draw_canvas()
            return
        if d["kind"] == "pending_box":
            dx_screen = event.x - d["press_xy"][0]
            dy_screen = event.y - d["press_xy"][1]
            if (dx_screen * dx_screen + dy_screen * dy_screen) < 9:
                return
            index = d["index"]
            if self.state["items"][index].get("locked"):
                d["kind"] = "locked_pending"
                return
            keep_group = index in d["selection_at_press"]
            self._push_undo()
            if not keep_group:
                self._set_selection({index}, index)
            moving = {i for i in self.selected_indices if not self.state["items"][i].get("locked")}
            if not moving:
                d["kind"] = "locked_pending"
                return
            d.update({"kind": "move", "moving_indices": sorted(moving),
                      "bboxes": {i: list(self.state["items"][i]["bbox"]) for i in moving},
                      "anchor": index})
            self._show_fields()
        if d["kind"] == "draw":
            ex, ey = (self._grid_snap(x, self.width), self._grid_snap(y, self.height)) if self.v_snap_grid.get() else (x, y)
            self._drawn = [d["start"][0], d["start"][1], ex, ey]
        elif d["kind"] == "locked_pending":
            return
        elif d["kind"] == "group_resize":
            scaled = uniform_scale_bbox_group(d["bboxes"], d["handle"], (x, y),
                                              self.width, self.height)
            for index, bbox in scaled.items():
                self.state["items"][index]["bbox"] = bbox
        else:
            if d["kind"] == "move":
                index = d["anchor"]
                anchor_bbox = d["bboxes"][index]
                anchor_left, anchor_top, anchor_right, anchor_bottom = bbox_to_canvas_edges(
                    anchor_bbox, self.width, self.height)
                dx, dy = x - d["start"][0], y - d["start"][1]
                if self.v_snap_grid.get():
                    dx = self._grid_snap(anchor_left + dx, self.width - (anchor_right - anchor_left)) - anchor_left
                    dy = self._grid_snap(anchor_top + dy, self.height - (anchor_bottom - anchor_top)) - anchor_top
                for move_index in d["moving_indices"]:
                    self.state["items"][move_index]["bbox"] = bbox_offset(
                        d["bboxes"][move_index], dx, dy, self.width, self.height)
            else:
                index = d["index"]
                item = self.state["items"][index]
                left, top, right, bottom = bbox_to_canvas_edges(d["bbox"], self.width, self.height)
                handle_name = d["handle"]
                dx, dy = x - d["start"][0], y - d["start"][1]
                if "w" in handle_name: left = max(0, min(right - MIN_BOX, left + dx))
                if "e" in handle_name: right = max(left + MIN_BOX, min(self.width, right + dx))
                if "n" in handle_name: top = max(0, min(bottom - MIN_BOX, top + dy))
                if "s" in handle_name: bottom = max(top + MIN_BOX, min(self.height, bottom + dy))
                if self.v_snap_grid.get():
                    if "w" in handle_name: left = max(0, min(right - MIN_BOX, self._grid_snap(left, right - MIN_BOX)))
                    if "e" in handle_name: right = max(left + MIN_BOX, min(self.width, self._grid_snap(right, self.width)))
                    if "n" in handle_name: top = max(0, min(bottom - MIN_BOX, self._grid_snap(top, bottom - MIN_BOX)))
                    if "s" in handle_name: bottom = max(top + MIN_BOX, min(self.height, self._grid_snap(bottom, self.height)))
                item["bbox"] = bbox_from_canvas_edges(left, top, right, bottom, self.width, self.height)
        self._draw_canvas()

    def _canvas_release(self, event):
        if not self._drag:
            return
        d = self._drag
        release_x, release_y = self._doc_xy(event.x, event.y)
        release_x = max(0, min(self.width, release_x))
        release_y = max(0, min(self.height, release_y))
        if d["kind"] == "pending_box":
            next_index = next_bbox_under_pointer(d["indices"], d["selected_at_press"])
            self._set_selection({next_index} if next_index >= 0 else set(), next_index)
        elif d["kind"] == "shift_pending":
            if d["hit_indices"]:
                index = d["hit_indices"][0]
                selection = toggle_selection_index(d["base_selection"], index)
                self._set_selection(selection, index if index in selection else (max(selection) if selection else -1))
        elif d["kind"] == "locked_pending":
            self._set_selection({d["index"]}, d["index"])
        elif d["kind"] == "marquee":
            rect = (min(d["start"][0], release_x), min(d["start"][1], release_y),
                    max(d["start"][0], release_x), max(d["start"][1], release_y))
            hits = bbox_indices_intersecting_rect(self.state["items"], rect, self.width, self.height)
            selection = set(d["base_selection"]) | hits
            self._set_selection(selection, max(hits) if hits else self.selected)
        elif d["kind"] == "draw" and self._drawn:
            x0, y0, x1, y1 = self._drawn
            left, top = min(x0, x1), min(y0, y1)
            w, h = abs(x1 - x0), abs(y1 - y0)
            if w >= MIN_BOX and h >= MIN_BOX:
                self._push_undo()
                bbox = bbox_from_canvas_edges(left, top, left + w, top + h, self.width, self.height)
                self.state["items"].append({"label": "object", "caption": "", "tags": [], "bbox": bbox,
                                            "locked": False, "visible": True, "include_in_prompt": True})
                self.selected = len(self.state["items"]) - 1
                self.selected_indices = {self.selected}
        self._drawn = []
        self._marquee = None
        self._drag = None
        self._refresh()
        self._canvas_hover(event)

    def _draw_canvas(self):
        if not hasattr(self, "canvas"):
            return
        try:
            self.canvas.delete("all")
            ox, oy, scale, dw, dh = self._canvas_box()
            self.canvas.create_rectangle(ox, oy, ox + dw, oy + dh, outline="#999999", width=1, fill="#171717")
            if self._background is not None and self.v_show_bg.get():
                resampling = getattr(Image, "Resampling", Image)
                fitted = ImageOps.fit(self._background.convert("RGB"), (max(1, round(dw)), max(1, round(dh))), method=resampling.LANCZOS)
                self._background_photo = ImageTk.PhotoImage(fitted)
                self.canvas.create_image(ox, oy, image=self._background_photo, anchor="nw")
            if self.v_show_grid.get():
                spacing = max(1, int(self.v_grid_spacing.get()))
                display_step = spacing * scale
                skip = max(1, int(5 / max(0.001, display_step)))
                for n in range(0, self.width // spacing + 1, skip):
                    gx = ox + n * spacing * scale
                    self.canvas.create_line(gx, oy, gx, oy + dh, fill="#454545", dash=(1, 3), width=1)
                for n in range(0, self.height // spacing + 1, skip):
                    gy = oy + n * spacing * scale
                    self.canvas.create_line(ox, gy, ox + dw, gy, fill="#454545", dash=(1, 3), width=1)
            for i, item in enumerate(self.state["items"]):
                if not item.get("visible", True):
                    continue
                left, top, right, bottom = bbox_to_canvas_edges(item["bbox"], self.width, self.height)
                x0, y0, x1, y1 = ox + left * scale, oy + top * scale, ox + right * scale, oy + bottom * scale
                is_selected = i in self.selected_indices or i == self.selected
                colour = type_outline_color(item.get("label", "object"))
                dashed = bool(item.get("locked") or not item.get("include_in_prompt", True))
                self.canvas.create_rectangle(x0, y0, x1, y1, outline=colour,
                                             width=3 if i == self.selected else 2 if is_selected else 1,
                                             dash=(3, 2) if dashed else "")
                self.canvas.create_rectangle(x0, y0, x0 + 25, y0 + 16, fill=colour, outline=colour)
                self.canvas.create_text(x0 + 12, y0 + 8, text=f"{i + 1:02d}", fill="#111111", font=("TkDefaultFont", 8, "bold"))
                if self.v_show_prompts.get():
                    prompt_preview = " ".join(str(item.get("caption", "")).split())
                    if item.get("label") == "text" and item.get("text"):
                        prompt_preview = (prompt_preview + "  " + str(item.get("text"))).strip()
                    if prompt_preview:
                        box_w, box_h = max(1, x1 - x0), max(1, y1 - y0)
                        chars_per_line = max(1, int(max(1, box_w - 8) / 5))
                        visible_lines = max(1, int(max(1, box_h - 25) / 11))
                        max_chars = min(180, max(24, chars_per_line * visible_lines))
                        if len(prompt_preview) > max_chars:
                            prompt_preview = prompt_preview[:max_chars - 1].rstrip() + "…"
                        self.canvas.create_text(x0 + 4, y0 + 21, text=prompt_preview, anchor="nw",
                                                width=max(24, box_w - 8), fill="#ffffff",
                                                font=(self._text_font[0], 8), justify="left")
            # The multi-selection frame provides one set of handles. Dragging
            # any of them scales all selected, unlocked boxes by the same factor.
            group_indices = self._group_resize_indices()
            if len(group_indices) >= 2:
                bounds = self._group_resize_bounds(group_indices)
                if bounds is not None:
                    left, top, right, bottom = bounds
                    gx0, gy0, gx1, gy1 = ox + left * scale, oy + top * scale, ox + right * scale, oy + bottom * scale
                    self.canvas.create_rectangle(gx0, gy0, gx1, gy1, outline="#f2f2f2", width=1, dash=(5, 3))
                    for hx, hy in self._handles(left, top, right - left, bottom - top).values():
                        px, py = ox + hx * scale, oy + hy * scale
                        self.canvas.create_rectangle(px - HANDLE_SIZE / 2, py - HANDLE_SIZE / 2,
                                                     px + HANDLE_SIZE / 2, py + HANDLE_SIZE / 2,
                                                     fill="#ffffff", outline="#202020")
            elif group_indices:
                index = group_indices[0]
                item = self.state["items"][index]
                if item.get("visible", True):
                    left, top, right, bottom = bbox_to_canvas_edges(item["bbox"], self.width, self.height)
                    for hx, hy in self._handles(left, top, right - left, bottom - top).values():
                        px, py = ox + hx * scale, oy + hy * scale
                        self.canvas.create_rectangle(px - HANDLE_SIZE / 2, py - HANDLE_SIZE / 2,
                                                     px + HANDLE_SIZE / 2, py + HANDLE_SIZE / 2,
                                                     fill="#ffffff", outline="#202020")
            if self._drawn:
                x0, y0, x1, y1 = self._drawn
                self.canvas.create_rectangle(ox + x0 * scale, oy + y0 * scale,
                                             ox + x1 * scale, oy + y1 * scale,
                                             outline="#56b6e8", dash=(4, 3), width=2)
            if self._marquee:
                mx0, my0, mx1, my1 = self._marquee
                self.canvas.create_rectangle(ox + mx0 * scale, oy + my0 * scale,
                                             ox + mx1 * scale, oy + my1 * scale,
                                             outline="#f2cb72", fill="#f2cb72", stipple="gray25",
                                             dash=(3, 2), width=1)
        except (tk.TclError, ValueError, OSError):
            pass

    def _restore_divider_position(self, _event=None):
        if self._divider_initialised:
            return
        try:
            width = self.body.winfo_width()
            if width <= 600:
                self.win.after(50, self._restore_divider_position)
                return
            fraction = float(self.ui_preferences.get("sash_fraction", DEFAULT_SASH_FRACTION))
            position = int(width * max(0.30, min(0.82, fraction)))
            position = max(360, min(width - 320, position))
            self.body.sashpos(0, position)
            self._divider_initialised = True
        except (tk.TclError, ValueError):
            pass

    def _restore_detail_divider_position(self, _event=None):
        """Restore the BBox-list / Selected-box split once the panes have a real height."""
        if self._detail_divider_initialised:
            return
        try:
            height = self.detail_split.winfo_height()
            if height <= 300:
                self.win.after(50, self._restore_detail_divider_position)
                return
            fraction = float(self.ui_preferences.get(
                "detail_sash_fraction", DEFAULT_DETAIL_SASH_FRACTION))
            position = int(height * max(0.18, min(0.65, fraction)))
            # Keep enough room for both the list and the caption/tags/text controls.
            position = max(105, min(height - 235, position))
            self.detail_split.sashpos(0, position)
            self._detail_divider_initialised = True
        except (tk.TclError, ValueError, AttributeError):
            pass

    def _save_ui_preferences(self):
        try:
            width = max(1, self.body.winfo_width())
            self.ui_preferences["sash_fraction"] = max(0.30, min(0.82, self.body.sashpos(0) / width))
            detail_height = max(1, self.detail_split.winfo_height())
            self.ui_preferences["detail_sash_fraction"] = max(
                0.18, min(0.65, self.detail_split.sashpos(0) / detail_height))
            self.ui_preferences["show_prompts"] = bool(self.v_show_prompts.get())
            self.ui_preferences["show_grid"] = bool(self.v_show_grid.get())
            self.ui_preferences["snap_grid"] = bool(self.v_snap_grid.get())
            self.ui_preferences["grid_spacing"] = int(self.v_grid_spacing.get())
            save_ui_preferences(self.config_dir, self.ui_preferences)
        except (tk.TclError, AttributeError, ValueError):
            pass

    def _toggle_prompt_preview(self):
        self._save_ui_preferences()
        self._draw_canvas()

    def _restore_background(self):
        self._background = None
        self._background_photo = None
        path = self.state.get("background_path")
        if path and Path(path).is_file():
            try:
                with Image.open(path) as im:
                    self._background = ImageOps.exif_transpose(im).copy()
            except (OSError, ValueError):
                self._background = None

    def import_background(self):
        path = filedialog.askopenfilename(parent=self.win, title="Choose a background image",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"), ("All files", "*.*")])
        if not path:
            return
        try:
            with Image.open(path) as im:
                self._background = ImageOps.exif_transpose(im).copy()
            self.state["background_path"] = path
            self.v_show_bg.set(True)
            self._draw_canvas()
        except (OSError, ValueError) as e:
            messagebox.showerror("Background image", f"Could not open image: {e}", parent=self.win)

    def use_photocraft_image(self):
        if not callable(self.canvas_image_callback):
            messagebox.showinfo("PhotoCraft image", "No PhotoCraft image source is available.", parent=self.win)
            return
        try:
            image = self.canvas_image_callback()
            self._background = image.copy() if isinstance(image, Image.Image) else Image.open(image).copy()
            self.state.pop("background_path", None)
            self.v_show_bg.set(True)
            self._draw_canvas()
        except Exception as e:
            messagebox.showerror("PhotoCraft image", f"Could not read the PhotoCraft canvas: {e}", parent=self.win)

    def save_preset(self):
        self._finish_field_edit()
        self._commit_live_fields()
        name = simpledialog.askstring("Save bbox preset", "Preset name:", parent=self.win)
        if not name or not name.strip():
            return
        self.presets[name.strip()] = self._snapshot()
        if not save_presets(self.config_dir, self.presets):
            messagebox.showerror("Save preset", "The preset file could not be written.", parent=self.win)
            return
        self.cb_preset["values"] = sorted(self.presets)
        self.v_preset.set(name.strip())

    def load_preset(self):
        name = self.v_preset.get()
        if name not in self.presets:
            return
        self._push_undo()
        self.state = normalise_state(self.presets[name], self.width, self.height)
        self.selected = -1
        self.selected_indices = set()
        self._refresh(sync_summary=True)
        self._restore_background()
        self._draw_canvas()

    def delete_preset(self):
        name = self.v_preset.get()
        if name not in self.presets:
            return
        if not messagebox.askyesno("Delete preset", f"Delete “{name}”?", parent=self.win):
            return
        del self.presets[name]
        save_presets(self.config_dir, self.presets)
        self.cb_preset["values"] = sorted(self.presets)
        self.v_preset.set("")

    def _accept(self):
        self._finish_field_edit()
        self._commit_live_fields()
        self.result = normalise_state(self.state, self.width, self.height)
        self._save_ui_preferences()
        self.win.destroy()

    def _cancel(self):
        self.result = None
        self._save_ui_preferences()
        self.win.destroy()
