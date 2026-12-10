"""SDXL: which of ComfyUI's checkpoints are SDXL checkpoints (SX2), which one PxC uses and its settings (SX3); user 30.11.,
docs/plan/sdxl-varianten.md.

Detection (choice 1A): with ComfyUI's folder on this computer, PxC reads only the header of each checkpoint file (8 bytes
length + the JSON list of the weights, ``sthead.read_header``; never the gigabytes behind it). An SDXL checkpoint has the
second text encoder, weights named ``conditioner.embedders.1.*``; SD 1.5 (``cond_stage_model.*``), SAM 3 and the like do not.
Finetunes that are technically SDXL are found too (wanted). A pickle file (.ckpt, .pt) is never opened and never counts.
In network mode (ComfyUI on another computer, no folder) there is nothing to read: every checkpoint ComfyUI lists is offered.
No Tk here.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import comfydir, manifest, sthead

SDXL_KEY = "conditioner.embedders.1."       # the second text encoder (OpenCLIP ViT-bigG) of SDXL
FOLDER = "checkpoints"
# what a locked SDXL model misses (status line, tooltip): no file of models.json, any SDXL checkpoint will do
ANY_FILE = manifest.File("an SDXL checkpoint (any)", "checkpoint", note="any SDXL checkpoint in ComfyUI's checkpoints folder")

VPRED_KEY = "v_pred"                # the mark ComfyUI reads for a v-prediction checkpoint (an empty tensor of this name)
_CACHE: dict[str, tuple[int, int, bool, bool]] = {}    # path -> (mtime_ns, size, is SDXL, v_pred mark): read once until it changes


def is_sdxl_header(head: dict | None) -> bool:
    """True when the tensor table of a safetensors file holds SDXL's second text encoder."""
    return bool(head) and any(str(k).startswith(SDXL_KEY) for k in head)


def _marks(path: str | Path) -> tuple[bool, bool]:
    """(is SDXL, has the v_pred mark) of a file, from its header only; cached by time and size. A missing, broken or pickle
    file is neither."""
    p = Path(path)
    try:
        st = os.stat(p)
    except OSError:
        return False, False
    key = str(p)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2], hit[3]
    head = sthead.read_header(p)
    result = (is_sdxl_header(head), bool(head) and VPRED_KEY in head)
    _CACHE[key] = (st.st_mtime_ns, st.st_size, *result)
    return result


def is_sdxl_file(path: str | Path) -> bool:
    """True when the file is a safetensors checkpoint with SDXL's weights (only its header is read; cached by time and
    size). A missing, broken or pickle file is no SDXL checkpoint."""
    return _marks(path)[0]


def is_vpred_file(path: str | Path) -> bool:
    """True when the file's header carries the v_pred mark (a v-prediction checkpoint, SX8)."""
    return _marks(path)[1]


def checkpoint_dirs(models_dir: str | Path) -> list[Path]:
    """The folders ComfyUI reads checkpoints from: ``models/checkpoints`` and the extra ones of its extra_model_paths.yaml."""
    base = Path(models_dir)
    return [base / FOLDER, *comfydir.extra_model_dirs(base, FOLDER)]


def file_of(name: str, dirs) -> Path | None:
    """The file on disk of a checkpoint as ComfyUI lists it ("sub\\x.safetensors"), in the first of ``dirs`` that has it."""
    rel = str(name).replace("\\", "/")
    for d in dirs:
        try:
            if (Path(d) / rel).is_file():
                return Path(d) / rel
        except OSError:
            continue
    return None


def detect(names, models_dir: str | Path | None) -> list[str]:
    """The SDXL checkpoints among ``names`` (ComfyUI's list, its order kept). ``models_dir`` None (network mode, or the
    folder is not known): every name, unfiltered. Otherwise only the files whose header shows SDXL; a name whose file is
    in none of the folders is left out (it cannot be checked)."""
    names = [str(n) for n in names or ()]
    if models_dir is None:
        return names
    dirs = checkpoint_dirs(models_dir)
    out = []
    for n in names:
        f = file_of(n, dirs)
        if f is not None and is_sdxl_file(f):
            out.append(n)
    return out


# ---------- which checkpoint PxC uses, and its own settings (SX3; the window parts are SX4 and SX5) ----------
# The gear window (SX4: one row per checkpoint with "Hide in PxC") and the main window (SX5: the checkpoint dropdown,
# "Save settings" per checkpoint, choice 3B) read and write them only through these.
HIDDEN_KEY = "sdxl_hidden"          # settings.json: the checkpoints ticked "Hide in PxC" (a list of names as ComfyUI lists them)
CHOSEN_KEY = "sdxl_checkpoint"      # settings.json: the checkpoint picked in the main window ("" / missing = the first one)
SETTINGS_KEY = "sdxl_settings"      # settings.json: {checkpoint: {saved settings}} ("Save settings" per checkpoint, 3B)
START = {"clip_skip": -1, "prediction": "auto"}      # the settings of a checkpoint with none saved (user 30.11.)
# the Hires fix of an SD 1.5 / SDXL file (user 9.12.): off, factor 1.5, 4x-UltraSharp, denoise 0.5 (user 9.12. after the
# forest test: "nehmen wir 4x-UltraSharp, Denoise 0,5 als standard"); saved per checkpoint like Clip skip
HIRES_START = {"hires": False, "hires_factor": 1.5, "hires_method": "model", "hires_denoise": 0.5}
EXTENSIONS = (".safetensors",)


def _config():
    from . import config
    return config


def hidden() -> set[str]:
    h = _config().get_setting(HIDDEN_KEY, [])
    return {str(x) for x in h} if isinstance(h, list) else set()


def set_hidden(name: str, hide: bool) -> None:
    h = hidden()
    (h.add if hide else h.discard)(str(name))
    _config().set_setting(HIDDEN_KEY, sorted(h) or None)


# The rows of SDXL in the gear window (SX4, user 30.11.): one row per checkpoint; every SDXL checkpoint found is entered
# automatically once (SEEN_KEY remembers it), so a row the user deleted with x stays deleted; "+" adds an empty row ("").
ENTRIES_KEY = "sdxl_entries"        # settings.json: the names of the rows, in their order ("" = a row with no checkpoint yet)
SEEN_KEY = "sdxl_seen"              # settings.json: every checkpoint entered automatically once


def _names(key: str) -> list[str]:
    v = _config().get_setting(key, [])
    return [str(x) for x in v] if isinstance(v, list) else []


def entries(found) -> list[str]:
    """The rows: the saved ones, then every checkpoint of ``found`` (the SDXL list) never entered before (not written)."""
    rows, seen = _names(ENTRIES_KEY), set(_names(SEEN_KEY))
    return rows + [str(n) for n in dict.fromkeys(found or ()) if str(n) not in seen and str(n) not in rows]


def sync(found) -> list[str]:
    """Write the rows with the newly found checkpoints entered (the window calls it when ComfyUI's lists come); the rows."""
    rows = entries(found)
    seen = list(dict.fromkeys(_names(SEEN_KEY) + [str(n) for n in found or ()]))
    if rows != _names(ENTRIES_KEY) or seen != _names(SEEN_KEY):
        _config().set_setting(ENTRIES_KEY, rows or None)
        _config().set_setting(SEEN_KEY, seen or None)
    return rows


def find_all(found) -> list[str]:
    """ "Find models" (CM6, user 5.12. evening): every file of ``found`` gets a row again, also one removed with x before;
    the rows there stay in their order, empty rows go, and no preset pick changes ("Nur leere füllen": a file without a pick
    follows the preset PxC recognises anyway). The rows."""
    rows = [r for r in _names(ENTRIES_KEY) if r]
    rows += [str(n) for n in dict.fromkeys(found or ()) if str(n) not in rows]
    seen = list(dict.fromkeys(_names(SEEN_KEY) + [str(n) for n in found or ()]))
    _config().set_setting(ENTRIES_KEY, rows or None)
    _config().set_setting(SEEN_KEY, seen or None)
    return rows


def set_entry(index: int, name: str, found) -> None:
    """The dropdown of row ``index`` picked ``name``."""
    rows = sync(found)
    if 0 <= index < len(rows):
        rows[index] = str(name)
        _config().set_setting(ENTRIES_KEY, rows)


def add_entry(found) -> None:
    """ "+": a new empty row at the end."""
    _config().set_setting(ENTRIES_KEY, sync(found) + [""])


def delete_entry(index: int, found) -> None:
    """x: the row goes; its checkpoint is not entered again by itself (it stays in SEEN_KEY). Its preset pick goes with it
    (G21, user 3.12.: added again, the checkpoint gets PxC's suggestion), unless another row still has the checkpoint."""
    rows = sync(found)
    if 0 <= index < len(rows):
        name = rows.pop(index)
        _config().set_setting(ENTRIES_KEY, rows or [])
        if name and name not in rows:
            set_preset(name, None)


def visible(found) -> list[str]:
    """The checkpoints the model offers: the rows (``entries``) whose checkpoint is in ``found`` (the SDXL list) and not
    hidden, each once, in the order of the rows."""
    h, have = hidden(), {str(n) for n in found or ()}
    return [n for n in dict.fromkeys(entries(found)) if n and n in have and n not in h]


def chosen(found) -> str:
    """The checkpoint a run uses: the one picked (CHOSEN_KEY) while it is there and not hidden, else the first visible one;
    "" when there is none."""
    vis = visible(found)
    pick = str(_config().get_setting(CHOSEN_KEY, "") or "")
    return pick if pick in vis else (vis[0] if vis else "")


def set_chosen(name: str) -> None:
    _config().set_setting(CHOSEN_KEY, str(name) or None)


def display_name(name: str) -> str:
    """The name shown for a checkpoint: as ComfyUI lists it (with its sub-folder), without ``.safetensors`` (tentative,
    open question to the user)."""
    n = str(name)
    return next((n[: -len(e)] for e in EXTENSIONS if n.lower().endswith(e)), n)


def saved_settings(name: str) -> dict:
    """The settings saved for this checkpoint ({} = none: the SDXL start values count)."""
    s = _config().get_setting(SETTINGS_KEY, {})
    page = s.get(str(name)) if isinstance(s, dict) else None
    return dict(page) if isinstance(page, dict) else {}


def set_saved_settings(name: str, values: dict | None) -> None:
    s = _config().get_setting(SETTINGS_KEY, {})
    s = dict(s) if isinstance(s, dict) else {}
    if values:
        s[str(name)] = dict(values)
    else:
        s.pop(str(name), None)
    _config().set_setting(SETTINGS_KEY, s or None)


NEGATIVE_KEY = "sdxl_negative"      # settings.json: {checkpoint: negative prompt}, kept as typed (user 3.12.: "muss je sdxl
                                    # model gespeichert bleiben"), without "Save settings"


def negative(name: str) -> str:
    """The negative prompt kept for this checkpoint; one saved with "Save settings" before 3.12. counts while none is kept."""
    s = _config().get_setting(NEGATIVE_KEY, {})
    if isinstance(s, dict) and str(name) in s:
        return str(s[str(name)] or "")
    return str(saved_settings(name).get("negative", "") or "")


def set_negative(name: str, text: str) -> None:
    if not name:
        return
    s = _config().get_setting(NEGATIVE_KEY, {})
    s = dict(s) if isinstance(s, dict) else {}
    if s.get(str(name)) == str(text) and str(name) in s:
        return
    s[str(name)] = str(text)
    _config().set_setting(NEGATIVE_KEY, s)


# ---------- CM5 (user 4.12.): the old model "Anima" moves into Custom model ----------
# Anima was a model of its own (IA2, 3.12.) with its negative kept per model and "Save settings" per page. Its file is a
# Custom model file now: what was kept for the model goes to the Anima file once ComfyUI lists it (take_over_anima), the
# window that was on Anima opens on Custom model with that file (old_anima_state). Nothing kept for the file is overwritten.
OLD_ANIMA = "anima"
ANIMA_FILES = ("anima-turbo-v1.2b.safetensors", "anima-turbo-v1.2.safetensors")    # the files the model used, preferred first
MODEL_NEGATIVE_KEY = "model_negative"     # settings.json until CM5: {"anima": negative prompt}
ANIMA_PICK_KEY = "anima_pick"             # settings.json: the window was on Anima, pick its file when it is found


def old_anima_state(state: dict) -> dict:
    """The window state of a start: a window saved on the model "Anima" opens on Custom model (its file picked when found,
    take_over_anima). Changes ``state`` in place and returns it."""
    if isinstance(state, dict) and state.get("model") == OLD_ANIMA:
        state["model"] = "sdxl"
        if str(state.get("workflow", "")) == "anima-t2i.json":
            state["workflow"] = "sdxl-t2i.json"
        _config().set_setting(ANIMA_PICK_KEY, True)
    return state


def anima_file(found) -> str:
    """The Anima file among the files ComfyUI lists (the preferred one first; a sub-folder counts), else ""."""
    by_base = {str(n).replace("\\", "/").rsplit("/", 1)[-1].lower(): str(n) for n in found or ()}
    return next((by_base[f] for f in ANIMA_FILES if f in by_base), "")


def take_over_anima(found) -> str:
    """What was kept for the old model "Anima" goes to its file in ``found``: the negative prompt, the saved settings of
    its Text to image page, and the pick when the window was on Anima. Returns the file when something old was waiting for
    it ("" otherwise; the LoRA list follows in the window, gui_sdxl). Without the file everything waits."""
    cfg = _config()
    neg = cfg.get_setting(MODEL_NEGATIVE_KEY, {})
    neg = dict(neg) if isinstance(neg, dict) else {}
    pages = cfg.get_setting("saved_pages", {})
    pages = dict(pages) if isinstance(pages, dict) else {}
    page_key = f"{OLD_ANIMA}|txt2img"
    pick = bool(cfg.get_setting(ANIMA_PICK_KEY, False))
    if OLD_ANIMA not in neg and page_key not in pages and not pick:
        return ""
    name = anima_file(found)
    if not name:
        return ""
    if OLD_ANIMA in neg:
        text = str(neg.pop(OLD_ANIMA) or "")
        kept = cfg.get_setting(NEGATIVE_KEY, {})
        if text and not (isinstance(kept, dict) and name in kept):
            set_negative(name, text)
        cfg.set_setting(MODEL_NEGATIVE_KEY, neg or None)
    if page_key in pages:
        page = pages.pop(page_key)
        if isinstance(page, dict) and page and not saved_settings(name):
            set_saved_settings(name, page)
        cfg.set_setting("saved_pages", pages or None)
    if pick:
        set_chosen(name)
        cfg.set_setting(ANIMA_PICK_KEY, None)
    return name


def run_settings(name: str, models_dir: str | Path | None = None) -> dict:
    """Clip skip and prediction of a checkpoint for a run: its saved ones over its preset's (SX8) over the start values."""
    start = {k: v for k, v in start_values(name, models_dir).items() if k in START}
    return {**START, **start, **{k: v for k, v in saved_settings(name).items() if k in START}}


# ---------- value presets per checkpoint (SX8, user 3.12.: ways (a)+(b)+(c)) ----------
# A checkpoint's start values come from its preset: what a fresh start and "Load defaults" give; the values saved for it with
# "Save settings" still go on top (3B). The user picks the preset per checkpoint in the gear window (or "Custom": the standard
# values, his own ones saved in the Advanced settings). Without a pick, PxC suggests one from the file name and the header's
# marks only (c); the gear window shows the suggestion with a hint that it may not fit. The values are proposals from the
# research (3.12.), the GPU probe SX6 checks them (docs/plan/sdxl-varianten.md).
PRESET_KEY = "sdxl_preset"          # settings.json: {checkpoint: preset key} the user picked in the gear window
STANDARD, FAST, ILLUSTRATION, ILLUSTRATION_V, CUSTOM = "standard", "fast", "illustration", "illustration_v", "custom"
PRESETS = {         # proposals (3.12.), checked by SX6
    STANDARD: {"sampler": "dpmpp_2m", "scheduler": "karras", "steps": 30, "cfg": 5.0, "clip_skip": -1, "prediction": "auto"},
    FAST: {"sampler": "dpmpp_sde", "scheduler": "karras", "steps": 6, "cfg": 2.0, "clip_skip": -1, "prediction": "auto"},
    ILLUSTRATION: {"sampler": "euler_ancestral", "scheduler": "normal", "steps": 28, "cfg": 5.5, "clip_skip": -2,
                   "prediction": "auto"},
    # v-prediction: euler, CFG 4.5 and RescaleCFG 0.7 drew best in the probe (tests/live_sdxl_probe.py, user 3.12. "alle drei")
    ILLUSTRATION_V: {"sampler": "euler", "scheduler": "normal", "steps": 28, "cfg": 4.5, "clip_skip": -2,
                     "prediction": "v-prediction", "rescale": 0.7},
}
PRESETS[CUSTOM] = dict(PRESETS[STANDARD])     # Custom: the standard values; the user's own come with Save settings
PRESET_LABELS = {STANDARD: "Standard", FAST: "Fast (few steps)", ILLUSTRATION: "Illustration",
                 ILLUSTRATION_V: "Illustration (v-prediction)", CUSTOM: "Custom"}
FAST_WORDS = ("lightning", "turbo", "hyper", "lcm")    # few-step checkpoints name themselves so (c)
# a word on its own (not "hyperreal"), "xl" / "sdxl" may stick to it ("turboxl")
_FAST_RE = re.compile(r"(?<![a-z])(?:" + "|".join(FAST_WORDS) + r")(?:sdxl|xl)?(?![a-z])")


def _cm():
    from . import custom_model
    return custom_model


def info(name: str, models_dir: str | Path | None = None):
    """The custom_model.Info of a file (CM4): read from its header in the checkpoints or diffusion_models folder; with no
    folder known (network mode) an SDXL checkpoint, as before CM4."""
    cm = _cm()
    if models_dir is None:
        return cm.Info(cm.SDXL, True, True)
    if not name:
        return cm.NONE
    for folder in cm.FOLDERS:
        f = cm.file_of(name, cm.folder_dirs(models_dir, folder))
        if f is not None:
            return cm.info_of_file(f)
    return cm.NONE


def family(name: str, models_dir: str | Path | None = None) -> str:
    """The family key of a file ("" = not recognised)."""
    return info(name, models_dir).family


def suggest(name: str, models_dir: str | Path | None = None) -> str:
    """The preset PxC suggests for a file (CM2, "family:name"): from the words of its name and the header's v_pred mark;
    "" for a file not recognised."""
    return _cm().suggest(name, info(name, models_dir)) if name else ""


_OLD_KEYS = {STANDARD, FAST, ILLUSTRATION, ILLUSTRATION_V, CUSTOM}     # picks saved before CM4 (SX8): SDXL presets


def picked_preset(name: str) -> str:
    """The preset the user picked for this file ("" = none: the suggestion counts); a pick saved before CM4 ("fast") is the
    SDXL preset of that name."""
    s = _config().get_setting(PRESET_KEY, {})
    key = s.get(str(name), "") if isinstance(s, dict) else ""
    if key in _OLD_KEYS:
        key = f"{_cm().SDXL}:{key}"
    return key if key in _cm().PRESETS else ""


def set_preset(name: str, key: str | None, models_dir: str | Path | None = None) -> None:
    """The gear window's pick for a file (None or "": back to the suggestion). Picking the suggestion is no pick (G21,
    user 3.12.): the file keeps "(suggested)" and follows the suggestion."""
    if not name:
        return
    s = _config().get_setting(PRESET_KEY, {})
    s = dict(s) if isinstance(s, dict) else {}
    if key in _cm().PRESETS and key != suggest(name, models_dir):
        s[str(name)] = key
    else:
        s.pop(str(name), None)
    _config().set_setting(PRESET_KEY, s or None)


def preset(name: str, models_dir: str | Path | None = None) -> tuple[str, bool]:
    """(preset key, only suggested): the user's pick while it belongs to the file's family, else PxC's suggestion (True)."""
    key, hint = picked_preset(name), suggest(name, models_dir)
    fam = hint.partition(":")[0]
    if key and key != hint and (not fam or key.startswith(fam + ":")):
        return key, False
    return hint, True


def preset_values_text(key: str) -> str:
    """The values of a preset in one line, for the tooltip of the gear window's preset dropdown (G22, user 4.12.)."""
    return _cm().preset_values_text(key)


def start_values(name: str, models_dir: str | Path | None = None) -> dict:
    """The start values of a file: its preset's (what Load defaults returns to; saved settings go on top). A file with the
    v_pred mark keeps Prediction auto under a v-prediction preset: ComfyUI reads the mark itself, forcing it again is only for
    files without it (user 3.12., choice A). {} for a file not recognised."""
    if not name:
        return {}
    key = preset(name, models_dir)[0]
    if key not in _cm().PRESETS:
        return {}
    out = dict(_cm().PRESETS[key])
    if out.get("prediction") == "v-prediction" and _has_vpred_mark(name, models_dir):
        out["prediction"] = "auto"
    return out


def _has_vpred_mark(name: str, models_dir: str | Path | None) -> bool:
    """True when the file (folder known) carries the v_pred mark."""
    return models_dir is not None and bool(name) and info(name, models_dir).vpred


def rescale(name: str, models_dir: str | Path | None = None) -> float:
    """RescaleCFG multiplier of a file's preset (0 = no RescaleCFG node; only the v-prediction preset has one)."""
    return float(start_values(name, models_dir).get("rescale", 0.0) or 0.0) if name else 0.0


def guidance(name: str, models_dir: str | Path | None = None) -> float:
    """FluxGuidance of a file's preset (Flux 1; 0 = the graph's own value)."""
    return float(start_values(name, models_dir).get("guidance", 0.0) or 0.0) if name else 0.0
