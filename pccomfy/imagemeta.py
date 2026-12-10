"""PxC's own settings inside a saved image (docs/plan/ausgabe-speichern.md, user 4.12.): every image PxC saves carries the
settings of the run that made it, so dropping the file on PxC can load them again (only the prompt, or all settings).

PNG: a text chunk ``pxc`` with the JSON. JPG and WebP: the same JSON in the EXIF field UserComment (0x9286), marked with
the prefix ``pxc:``. Never a path or a user name: only the window's settings, the model key and label, the function, the
seed and (Layout to image) the boxes. Pillow only, no Tk.
"""
from __future__ import annotations

import json
from pathlib import Path

KEY = "pxc"
VERSION = 1
_EXIF_USER_COMMENT = 0x9286
_EXIF_IFD = 0x8769
_PREFIX = "pxc:"


def make(*, model: str, model_label: str, function: str, settings: dict, llm: str = "", seed=None,
         layout: dict | None = None) -> dict:
    """The data that goes into a file: one run's settings (gui_state._collect), its model and function."""
    s = dict(settings or {})
    if seed is not None:
        s["seed"] = seed
    out = {KEY: VERSION, "model": str(model or ""), "model_label": str(model_label or ""), "function": str(function or ""),
           "settings": s, "llm": str(llm or "").strip()}
    if layout:
        out["layout"] = layout
    return out


def save_kwargs(data: dict | None, pil_format: str, image=None) -> dict:
    """The keyword arguments for Pillow's save that put ``data`` into the file of ``pil_format``."""
    if not data:
        return {}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if pil_format == "PNG":
        from PIL import PngImagePlugin
        info = PngImagePlugin.PngInfo()
        info.add_itxt(KEY, text)
        return {"pnginfo": info}
    from PIL import Image
    exif = (image.getexif() if image is not None else Image.Exif())
    ifd = exif.get_ifd(_EXIF_IFD)
    ifd[_EXIF_USER_COMMENT] = _PREFIX + text
    return {"exif": exif.tobytes()}


def _parse(text) -> dict | None:
    if isinstance(text, bytes):
        for enc in ("utf-8", "utf-16-be", "utf-16-le"):
            try:
                text = text.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            return None
    text = str(text or "").strip("\x00 ")
    for head in ("UNICODE\x00", "ASCII\x00\x00\x00"):      # EXIF's character code in front of UserComment
        if text.startswith(head):
            text = text[len(head):]
    if text.startswith(_PREFIX):
        text = text[len(_PREFIX):]
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) and data.get(KEY) and isinstance(data.get("settings"), dict) else None


def read(path) -> dict | None:
    """PxC's data in the image file at ``path``, or None (no PxC image, not an image, unreadable)."""
    try:
        from PIL import Image
        with Image.open(Path(path)) as im:
            text = (getattr(im, "text", None) or {}).get(KEY) or im.info.get(KEY)
            if text:
                return _parse(text)
            try:
                raw = im.getexif().get_ifd(_EXIF_IFD).get(_EXIF_USER_COMMENT)
            except Exception:
                raw = None
            return _parse(raw) if raw else None
    except Exception:
        return None


def prompt_of(data: dict) -> str:
    """The prompt to load: what the prompt writer wrote when there was one, else the typed text."""
    return str(data.get("llm") or data.get("settings", {}).get("prompt") or "")
