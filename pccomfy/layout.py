"""Layout to Image (LB1, user 30.11.; docs/plan/layout-boxen.md): boxes drawn on a black canvas say where objects, figures
and texts go. This module is the part without Tk: the boxes, which one a click picks, moving and resizing, the JSON the
Layout window shows, and the layouts kept in the settings. The window is gui_layout.py, the graph part
workflows.add_box_layout (the KJNodes prompt builder of the model, Weg K: the boxes go in as text, `elements_data`).

A layout is {"meta": "tags, of the whole picture", "boxes": [...]} (no canvas kind since round 2 of the probe, user
30.11.: "Raus"; an old saved layout with "canvas" still loads, the key is dropped);
a box is the KJNodes editor's format: {"x", "y", "w", "h"} as shares of the picture (0..1, top left), "type"
("object", "character", "text"), "desc" (what it is), "text" (the exact words of a text box), "tags" (comma separated
keywords) and "palette" (colours as "#rrggbb"). The order of the boxes is the drawing order: the background first."""
from __future__ import annotations

import json

# neon outlines on the black canvas, always handed out in this order (user 30.11.); the list and the canvas use the same
NEON = ("#FF2BD6", "#00F0FF", "#39FF14", "#FFE600", "#FF7A00", "#A64DFF", "#FF3131", "#4DA6FF")
TYPES = ("object", "character", "text")
TYPE_LABELS = {"object": "Object", "character": "Character", "text": "Text"}
# the builder's canvas kind: always none (round 2 of the probe: 1 of 8 pairs better, 7 the same; user 30.11.: "Raus")
BUILDER_CANVAS = "none"
# the box types each model knows (a type that is not here is greyed out in the window) and its KJNodes prompt builder
MODEL_TYPES = {"moss": ("object", "character", "text"), "ideogram": ("object", "text"),    # Ideogram: obj and text only
               "ideogram46": ("object", "text"),     # Ideogram 4.6 (user 9.12.): the same caption JSON as Ideogram 4
               "flux3": ("object", "text")}       # Flux 3 Klein (LB2b): no types in its table, a text box is a description
# Ideogram 4 (LB3): its builder is always in its graph (the model reads only JSON); add_box_layout fills that one
FLUX3_BUILDER = "Flux3PromptBuilderKJ"    # Flux 3 Klein (LB2b, probe LB2a variant A): scene text + box table, no writer
BUILDERS = {"moss": "MossImagePromptBuilderKJ", "ideogram": "Ideogram4PromptBuilderKJ", "ideogram46": "Ideogram4PromptBuilderKJ",
            "flux3": FLUX3_BUILDER}
MIN_SIDE = 0.01          # a box is never smaller than this share of the picture (a click without a drag draws none)
MAX_COLORS = 5           # colours per box
HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")
SETTING_LAST = "layout_last"      # the layout in use (kept until it is cleared, user 30.11.: 6C)
SETTING_SAVED = "layout_saved"    # {name: layout}: layouts saved under a name


def color(i: int) -> str:
    """The neon colour number `i` (from the first again after the last)."""
    return NEON[i % len(NEON)]


def box_color(box: dict) -> str:
    """The colour a box is drawn in (user 1.12. evening, like KJNodes): its first own colour, else the neon colour it got
    when it was drawn; it stays with the box when the order changes."""
    pal = [p for p in (box.get("palette") or []) if p]
    return pal[0] if pal else color(int(box.get("neon", 0) or 0))


def next_neon(boxes: list, start: int = 0) -> int:
    """The first neon colour from `start` on that no box has (all taken: `start`)."""
    used = {b.get("neon") for b in boxes}
    for k in range(len(NEON)):
        n = (start + k) % len(NEON)
        if n not in used:
            return n
    return start % len(NEON)


def ink_on(fill: str) -> str:
    """Black or white, whichever reads on `fill` (#rrggbb)."""
    try:
        r, g, b = (int(fill[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, TypeError, IndexError):
        return "#000000"
    return "#000000" if 0.299 * r + 0.587 * g + 0.114 * b > 120 else "#ffffff"


def new_layout() -> dict:
    return {"meta": "", "boxes": []}


def new_box(x: float, y: float, w: float, h: float, kind: str = "object") -> dict:
    return clamp({"x": x, "y": y, "w": w, "h": h, "type": kind, "desc": "", "text": "", "tags": "", "palette": []})


def clamp(box: dict) -> dict:
    """The box with positive sides, at least MIN_SIDE, inside the picture (moved in, not cut, when it fits)."""
    b = dict(box)
    x, y, w, h = (float(b.get(k, 0.0) or 0.0) for k in ("x", "y", "w", "h"))
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    w, h = min(1.0, max(MIN_SIDE, w)), min(1.0, max(MIN_SIDE, h))
    b["x"], b["y"] = min(1.0 - w, max(0.0, x)), min(1.0 - h, max(0.0, y))
    b["w"], b["h"] = w, h
    return b


def area(box: dict) -> float:
    return float(box["w"]) * float(box["h"])


def contains(box: dict, fx: float, fy: float) -> bool:
    return box["x"] <= fx <= box["x"] + box["w"] and box["y"] <= fy <= box["y"] + box["h"]


def at_point(boxes: list, fx: float, fy: float) -> list[int]:
    """The boxes at the point (shares of the picture), the smallest first; of two the same size the one drawn later
    (it lies on top)."""
    hits = [i for i, b in enumerate(boxes) if contains(b, fx, fy)]
    return sorted(hits, key=lambda i: (area(boxes[i]), -i))


def pick(boxes: list, fx: float, fy: float, current: int | None = None, cycle: bool = False) -> int | None:
    """The box a click takes (user 30.11., W-A): the smallest at the point, so a box inside another one is reached with a
    plain click; Alt+click (`cycle`) takes the next one under it, after `current`, from the first again after the last."""
    hits = at_point(boxes, fx, fy)
    if not hits:
        return None
    if cycle and current in hits:
        return hits[(hits.index(current) + 1) % len(hits)]
    return hits[0]


def handle_at(box: dict, fx: float, fy: float, tol_x: float, tol_y: float) -> str | None:
    """The handle of `box` at the point ("nw", "n" ... "w"), or None; `tol_*`: how near counts, as shares of the picture.
    The corners win over the sides."""
    x0, y0, x1, y1 = box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]
    if not (x0 - tol_x <= fx <= x1 + tol_x and y0 - tol_y <= fy <= y1 + tol_y):
        return None
    left, right = abs(fx - x0) <= tol_x, abs(fx - x1) <= tol_x
    top, bottom = abs(fy - y0) <= tol_y, abs(fy - y1) <= tol_y
    mid_x, mid_y = abs(fx - (x0 + x1) / 2) <= tol_x, abs(fy - (y0 + y1) / 2) <= tol_y
    if top and left:
        return "nw"
    if top and right:
        return "ne"
    if bottom and right:
        return "se"
    if bottom and left:
        return "sw"
    if top and mid_x:
        return "n"
    if bottom and mid_x:
        return "s"
    if left and mid_y:
        return "w"
    if right and mid_y:
        return "e"
    return None


def on_edge(box: dict, fx: float, fy: float, tol_x: float, tol_y: float) -> bool:
    """The point lies on the outline of `box` (at most `tol_*` from it, inside or outside)."""
    x0, y0, x1, y1 = box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]
    near = x0 - tol_x <= fx <= x1 + tol_x and y0 - tol_y <= fy <= y1 + tol_y
    inner = x0 + tol_x < fx < x1 - tol_x and y0 + tol_y < fy < y1 - tol_y
    return near and not inner


def edge_box(boxes: list, fx: float, fy: float, tol_x: float, tol_y: float, current: int | None = None) -> int | None:
    """The box whose outline is at the point (dragging it moves the box, user 30.11.): the chosen one first, then the
    smallest; None when no outline is there (a drag there draws a new box, also inside another one)."""
    hits = [i for i, b in enumerate(boxes) if on_edge(b, fx, fy, tol_x, tol_y)]
    if not hits:
        return None
    if current in hits:
        return current
    return min(hits, key=lambda i: (area(boxes[i]), -i))


def moved(box: dict, dx: float, dy: float) -> dict:
    """`box` moved by (dx, dy), kept inside the picture."""
    b = dict(box)
    b["x"] = min(1.0 - b["w"], max(0.0, b["x"] + dx))
    b["y"] = min(1.0 - b["h"], max(0.0, b["y"] + dy))
    return b


def resized(box: dict, handle: str, dx: float, dy: float) -> dict:
    """`box` with the edges of `handle` moved by (dx, dy); the opposite edges stay, an edge never crosses the other one
    (the box keeps MIN_SIDE) and never leaves the picture."""
    x0, y0, x1, y1 = box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]
    if "w" in handle:
        x0 = min(x1 - MIN_SIDE, max(0.0, x0 + dx))
    if "e" in handle:
        x1 = max(x0 + MIN_SIDE, min(1.0, x1 + dx))
    if "n" in handle:
        y0 = min(y1 - MIN_SIDE, max(0.0, y0 + dy))
    if "s" in handle:
        y1 = max(y0 + MIN_SIDE, min(1.0, y1 + dy))
    b = dict(box)
    b.update(x=x0, y=y0, w=x1 - x0, h=y1 - y0)
    return b


def label(box: dict, i: int) -> str:
    """How the list names a box: its number, type and what it is ("2  Text  “SUMMER 1962”")."""
    kind = TYPE_LABELS.get(box.get("type"), "Object")
    what = f"“{box['text']}”" if box.get("type") == "text" and box.get("text") else box.get("desc", "")
    return f"{i + 1}  {kind}" + (f"  {what}" if what else "")


def summary(layout: dict | None) -> str:
    """The line under the prompt field: "3 boxes: red car, “SUMMER 1962”, …" or "No boxes yet"."""
    boxes = (layout or {}).get("boxes") or []
    if not boxes:
        return "No boxes yet"
    names = [f"“{b['text']}”" if b.get("type") == "text" and b.get("text") else (b.get("desc") or TYPE_LABELS.get(b.get("type"), "Object").lower())
             for b in boxes]
    text = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
    return f"{len(boxes)} box{'es' if len(boxes) != 1 else ''}: {text}"


# ---------- JSON (what the window shows and takes back, user 30.11.: 3B) and what the builder gets ----------

_BOX_KEYS = ("x", "y", "w", "h", "type", "desc", "text", "tags", "palette")


def _clean_box(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Every box must be an object with x, y, w and h.")
    try:
        x, y, w, h = (float(raw[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        raise ValueError("Every box needs x, y, w and h as numbers from 0 to 1.") from None
    kind = raw.get("type", "object")
    if kind not in TYPES:
        raise ValueError(f"Unknown box type \"{kind}\": use {', '.join(TYPES)}.")
    pal = raw.get("palette") or []
    if isinstance(pal, str):
        pal = [p.strip() for p in pal.split(",") if p.strip()]
    if not isinstance(pal, list):
        raise ValueError("A palette is a list of colours like \"#ff0000\".")
    box = new_box(x, y, w, h, kind)
    box.update(desc=str(raw.get("desc", "") or ""), text=str(raw.get("text", "") or ""),
               tags=str(raw.get("tags", "") or ""), palette=[str(p) for p in pal][:MAX_COLORS])
    neon = raw.get("neon")          # the window's own colour of the box: kept, never sent to the builder
    if isinstance(neon, int) and not isinstance(neon, bool) and 0 <= neon < len(NEON):
        box["neon"] = neon
    return box


def clean(raw) -> dict:
    """A layout from saved or typed data, checked: ValueError with a sentence for the window when something is wrong."""
    if isinstance(raw, list):
        raw = {"boxes": raw}
    if not isinstance(raw, dict):
        raise ValueError("The layout must be a JSON object with \"boxes\".")
    boxes = raw.get("boxes", [])
    if not isinstance(boxes, list):
        raise ValueError("\"boxes\" must be a list.")
    out = [_clean_box(b) for b in boxes]
    for i, b in enumerate(out):        # a box without its neon colour (new, older saved data) gets a free one
        if "neon" not in b:
            b["neon"] = next_neon(out, i)
    return {"meta": str(raw.get("meta", "") or ""), "boxes": out}


def to_json(layout: dict, compact: bool = False) -> str:
    """The layout as the window's JSON section shows it (rounded to 4 places); `compact`: one line (Output ▾)."""
    lay = clean(layout)
    for b in lay["boxes"]:
        for k in ("x", "y", "w", "h"):
            b[k] = round(b[k], 4)
    data = {"meta": lay["meta"], "boxes": [{k: b[k] for k in _BOX_KEYS} for b in lay["boxes"]]}
    if compact:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(data, ensure_ascii=False, indent=2)


def from_json(text: str) -> dict:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"The JSON is not valid (line {e.lineno}: {e.msg}).") from None
    return clean(raw)


def elements_data(layout: dict) -> str:
    """The boxes as the KJNodes builder reads them (its `elements_data` field)."""
    return json.dumps([{k: b[k] for k in _BOX_KEYS} for b in clean(layout)["boxes"]], ensure_ascii=False)


# ---------- Flux 3 Klein (LB2b, user 3.12.: "A bauen"; probe LB2a variant A, 6 of 6 good) ----------
# The FLUX.3 builder merges boxes with the same `id` (KJNodes flux3_nodes._rows), so every box needs its own one. BFL style:
# the class noun + an index ("sky_1", "woman_2"), a text block "En_Text_n". Box types and tags do not exist there; the words
# of a text box go in quotes into its description.

# words after which a description stops naming its thing ("young woman with red hair" -> woman)
_ID_STOP = {"with", "over", "under", "on", "in", "at", "of", "holding", "reading", "wearing", "and", "behind", "near",
            "next", "beside", "above", "below", "from", "for", "against", "by", "that", "which", "who", "while", "to",
            "into", "across", "along", "around", "between", "inside", "outside", "made", "showing", "saying"}


def _id_noun(desc: str) -> str:
    """The thing a description names, for the box id: the last plain word before the first comma or linking word
    ("glossy amber glass bottle with a black cap" -> "bottle"); "obj" when there is none."""
    import re
    import unicodedata
    plain = unicodedata.normalize("NFKD", str(desc or "")).encode("ascii", "ignore").decode("ascii").lower()
    head = re.split(r"[,;:.()\-]", plain, maxsplit=1)[0]
    words = []
    for w in re.findall(r"[a-z]+", head):
        if w in _ID_STOP and words:
            break
        words.append(w)
    words = [w for w in words if w not in _ID_STOP and w not in ("a", "an", "the")]
    return words[-1][:24] if words else "obj"


def flux3_desc(box: dict) -> str:
    """A box's description for Flux 3: a text box's words in quotes after its style ('bold serif title reading
    "SUMMER 1962"'), unless the description already holds them in quotes."""
    desc, text = str(box.get("desc", "") or "").strip(), str(box.get("text", "") or "").strip()
    if box.get("type") != "text" or not text or f'"{text}"' in desc:
        return desc
    return f'{desc} reading "{text}"' if desc else f'text reading "{text}"'


def flux3_boxes(layout: dict) -> list[dict]:
    """The boxes as the KJNodes FLUX.3 editor keeps them: shares of the picture, an own id, one description, view 0 (the
    output canvas). Types other than text count as objects; tags and colours are not sent (probe LB2a variant A)."""
    out, count = [], {}
    for b in clean(layout)["boxes"]:
        noun = "En_Text" if b["type"] == "text" else _id_noun(b["desc"])
        count[noun] = count.get(noun, 0) + 1
        out.append({"x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "id": f"{noun}_{count[noun]}",
                    "desc": flux3_desc(b), "view": 0})
    return out


def flux3_elements(layout: dict) -> str:
    """The boxes as the FLUX.3 builder reads them (its `elements_data` field)."""
    return json.dumps(flux3_boxes(layout), ensure_ascii=False)


# ---------- kept in the settings ----------

def load_last(get_setting) -> dict:
    try:
        return clean(get_setting(SETTING_LAST, None) or new_layout())
    except ValueError:
        return new_layout()


def save_last(set_setting, layout: dict) -> None:
    set_setting(SETTING_LAST, clean(layout))


def saved(get_setting) -> dict:
    """{name: layout} of the layouts saved under a name (a broken one is left out)."""
    out = {}
    raw = get_setting(SETTING_SAVED, {}) or {}
    for name, lay in (raw.items() if isinstance(raw, dict) else ()):
        try:
            out[str(name)] = clean(lay)
        except ValueError:
            pass
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


def save_named(get_setting, set_setting, name: str, layout: dict) -> None:
    name = " ".join(str(name).split())
    if not name:
        raise ValueError("Type a name for the layout.")
    raw = dict(get_setting(SETTING_SAVED, {}) or {})
    raw[name] = clean(layout)
    set_setting(SETTING_SAVED, raw)


def delete_named(get_setting, set_setting, name: str) -> None:
    raw = dict(get_setting(SETTING_SAVED, {}) or {})
    raw.pop(name, None)
    set_setting(SETTING_SAVED, raw)
