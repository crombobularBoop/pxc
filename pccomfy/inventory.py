"""Model detection: what ComfyUI has installed, and what each tab and mode therefore can do.

``Inventory`` holds one cached reading of the four loader lists (and the node classes) from ComfyUI's /object_info.
Everything here is plain Python, so the tests run it against a fake ComfyUI answer.

Statuses: ``ready`` (nothing missing) and ``missing`` (the tab's own files are missing, or ANY of its modes lacks a file its
standard settings need: the whole model is locked, so every function of an offered model has been tested with its standard
settings; user 30.10.). ``partial`` is no longer produced.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import manifest, models, sdxl, workflows

BUNDLED_WORKFLOWS_DIR = Path(__file__).resolve().parent.parent / "workflows"

LIST_KINDS = tuple(manifest.KINDS)       # unet, clip, vae, lora, preview


def norm(name: str) -> str:
    """Case, separator and spaces tolerant form of a file name."""
    return name.replace("\\", "/").strip().lower()


GGUF_LOADER = "UnetLoaderGGUF"          # the loader node of the ComfyUI-GGUF pack (city96)


def is_gguf(name) -> bool:
    return isinstance(name, str) and name.lower().endswith(".gguf")


def resolve(name: str, available: list[str], mapping: dict | None = None, aliases: tuple = ()) -> str | None:
    """The name ComfyUI lists for ``name``, or None. Tries, in this order: the user's own mapping (name -> local file),
    an exact match, a match ignoring case and ``\\`` / ``/``, an alias, and a unique match on the bare file name
    (the file lies in another sub-folder)."""
    if mapping and mapping.get(name) in available:
        return mapping[name]
    if name in available:
        return name
    table = {}
    for a in available:
        table.setdefault(norm(a), a)
    for cand in (name, *aliases):
        if norm(cand) in table:
            return table[norm(cand)]
    for cand in (name, *aliases):
        base = norm(cand).rpartition("/")[2]
        hits = [a for a in available if norm(a).rpartition("/")[2] == base]
        if len(hits) == 1:
            return hits[0]
    return None


@dataclass(frozen=True)
class Status:
    state: str                                   # "ready" | "partial" | "missing"
    missing: tuple = ()                          # manifest.File objects that block it
    optional_missing: tuple = ()                 # manifest.File objects of switches (a note only)
    nodes: tuple = ()                            # missing node classes that block it
    detail: dict = field(default_factory=dict)   # for "partial": mode key -> Status of that mode


class Inventory:
    def __init__(self, lists: dict, nodes=None, mapping: dict | None = None, models_dir=None):
        self.lists = {k: list(lists.get(k) or []) for k in LIST_KINDS}
        # ComfyUI's models folder on this computer (SDXL detection reads checkpoint headers there); None = network mode or not
        # known yet: every checkpoint counts (SX2). The window sets it once the folder is known (SX4).
        self.models_dir = models_dir
        self._sdxl: tuple | None = None
        # None = node classes not read; a comfy.NodeProbe asks ComfyUI one class at a time (no 5 MB /object_info)
        self.nodes = None if nodes is None else (nodes if hasattr(nodes, "_known") else set(nodes))
        self.mapping = dict(mapping or {})

    # ---------- single files ----------

    def found(self, filename: str) -> str | None:
        f = manifest.FILES.get(filename)
        if f is None:
            return None
        return resolve(f.name, self.lists[f.kind], self.mapping, f.aliases)

    def has(self, filename: str) -> bool:
        return self.found(filename) is not None

    def missing(self, names) -> tuple:
        return tuple(manifest.FILES[n] for n in names if n in manifest.FILES and not self.has(n))

    def missing_nodes(self, classes) -> tuple:
        if self.nodes is None:
            return ()
        return tuple(c for c in classes if c not in self.nodes)

    # ---------- Custom model (CM4, user 4.12.; docs/plan/custom-model.md): the model files the user brings ----------
    # The model keeps its key "sdxl" (choice A, 4.12.); it takes every file custom_model.detect recognises in ComfyUI's
    # checkpoints and diffusion_models folders. The gear window lists them all (a file not recognised or missing a part with a
    # warning sign); the main window offers only the runnable ones (choice A, 4.12.).

    def custom_files(self) -> list[tuple]:
        """(folder, name, custom_model.Info) of every custom model file, checkpoints first. In network mode (no folder) every
        checkpoint counts as an SDXL checkpoint with its encoders and VAE (as before CM4: nothing can be read). Read once
        per inventory and folder."""
        from . import custom_model as cm
        if self._sdxl is None or self._sdxl[0] != self.models_dir:
            lists = {"checkpoints": self.lists.get("checkpoint", []), "diffusion_models": self.lists.get("unet", [])}
            found = cm.detect(lists, self.models_dir, skip=_own_model_files())
            if self.models_dir is None:
                found = [(f, n, cm.Info(cm.SDXL, True, True)) for f, n, _i in found]
            self._sdxl = (self.models_dir, found)
        return list(self._sdxl[1])

    def custom_info(self, name: str) -> tuple:
        """(folder, Info) of a custom model file ("checkpoints", NONE when it is not among them)."""
        from . import custom_model as cm
        return next(((f, i) for f, n, i in self.custom_files() if n == name), ("checkpoints", cm.NONE))

    def custom_names(self) -> list[str]:
        """Every custom model file, as ComfyUI lists it (the choices of the gear window's rows)."""
        return list(dict.fromkeys(n for _f, n, _i in self.custom_files()))

    def custom_missing(self, name: str) -> list[str]:
        """What keeps a custom model file from running, as words for the window ([] = it runs)."""
        from . import custom_model as cm
        return cm.missing_for(self.custom_info(name)[1], self.lists.get("clip", []), self.lists.get("vae", []))

    def custom_parts(self, name: str) -> dict:
        """The separate text encoder and VAE files PxC found for a custom model file ({part: file})."""
        from . import custom_model as cm
        return cm.find_parts(self.custom_info(name)[1], self.lists.get("clip", []), self.lists.get("vae", []))[0]

    def sdxl_checkpoints(self) -> list[str]:
        """The custom model files that run (recognised, nothing missing): what the model offers in the main window (the
        name is the one of SX2, when only SDXL checkpoints counted)."""
        return [n for n in self.custom_names() if not self.custom_missing(n)]

    # ---------- tabs and modes ----------

    def mode_status(self, key: str, mode: str) -> Status:
        miss = self.missing(mode_files(key, mode))
        nodes = self.missing_nodes(manifest.mode_nodes(key, mode))
        opt = self.missing(manifest.mode_optional(key, mode))
        return Status("missing" if (miss or nodes) else "ready", miss, opt, nodes)

    def tab_status(self, key: str) -> Status:
        m = models.BY_KEY.get(key)
        if m is None or key not in manifest.TABS:
            return Status("ready")
        if key in manifest.ANY_CHECKPOINT:      # SDXL (SX3): free once one SDXL checkpoint is found and not hidden
            opt = self.missing(manifest.TABS[key].optional)
            return Status("ready", (), opt) if sdxl.visible(self.sdxl_checkpoints()) else Status("missing", (sdxl.ANY_FILE,), opt)
        own = self.missing(manifest.tab_required(key))
        if own:
            return Status("missing", own)
        per = {mode: self.mode_status(key, mode) for mode in m.modes}
        bad = {mode: s for mode, s in per.items() if s.state == "missing" and not manifest.mode_alone(key, mode)}
        opt = self.missing(manifest.TABS[key].optional)
        if not bad:
            return Status("ready", (), opt)
        files = tuple(dict.fromkeys(f for s in bad.values() for f in s.missing))
        nodes = tuple(dict.fromkeys(c for s in bad.values() for c in s.nodes))
        return Status("missing", files, opt, nodes, bad)           # one function without its files locks the model

    # ---------- a whole workflow graph ----------

    def check_workflow(self, graph: dict) -> tuple[list, list]:
        """(missing model files as (kind, name), missing node classes) of an API-format graph."""
        files, classes = [], []
        loaders = {cls: (kind, fld) for kind, (cls, fld, _f) in manifest.KINDS.items()}
        for node in graph.values():
            if not isinstance(node, dict):
                continue
            cls = node.get("class_type", "")
            if cls in loaders:
                kind, fld = loaders[cls]
                val = (node.get("inputs") or {}).get(fld)
                if isinstance(val, str) and resolve(val, self.lists[kind], self.mapping) is None and (kind, val) not in files:
                    files.append((kind, val))
                real = resolve(val, self.lists[kind], self.mapping) if kind == "unet" and isinstance(val, str) else None
                if is_gguf(real) and self.nodes is not None and GGUF_LOADER not in self.nodes and GGUF_LOADER not in classes:
                    classes.append(GGUF_LOADER)         # a linked GGUF needs the ComfyUI-GGUF pack
            if self.nodes is not None and cls and cls not in self.nodes and cls not in classes:
                classes.append(cls)
        return files, classes

    def apply_names(self, graph: dict) -> int:
        """Rewrite the loader fields of a graph to the names ComfyUI lists (user mapping, other case, other sub-folder).
        Returns how many fields changed. The bridge calls this once before it queues a graph."""
        changed = 0
        for node in graph.values():
            if not isinstance(node, dict):
                continue
            for kind, (cls, fld, _f) in manifest.KINDS.items():
                if node.get("class_type") != cls:
                    continue
                inputs = node.get("inputs") or {}
                val = inputs.get(fld)
                if not isinstance(val, str):
                    continue
                f = manifest.FILES.get(val)
                real = resolve(val, self.lists[kind], self.mapping, f.aliases if f else ())
                if real is not None and real != val:
                    inputs[fld] = real
                    changed += 1
                if kind == "unet" and is_gguf(inputs.get(fld)):       # a GGUF file: ComfyUI-GGUF's loader instead of UNETLoader
                    node["class_type"] = GGUF_LOADER
                    inputs.pop("weight_dtype", None)
                    changed += 1
                    break
            if node.get("class_type") == "AUSBOSS_NODES_LoraLoader":     # its LoRAs are a JSON list (Flux 3 Restore LoRA)
                inputs = node.get("inputs") or {}
                try:
                    items = json.loads(inputs.get("loras") or "[]")
                except (TypeError, ValueError):
                    continue
                hit = 0
                for lo in items:
                    if isinstance(lo, dict) and isinstance(lo.get("name"), str):
                        f = manifest.FILES.get(lo["name"])
                        real = resolve(lo["name"], self.lists["lora"], self.mapping, f.aliases if f else ())
                        if real is not None and real != lo["name"]:
                            lo["name"] = real
                            hit += 1
                if hit:
                    inputs["loras"] = json.dumps(items)
                    changed += hit
        return changed

    # ---------- the settings overlay ----------

    def rows(self) -> list[dict]:
        """One row per tab for the overlay: its status and every manifest file with found / missing."""
        out = []
        for m in models.PICK_ORDER:       # the order of the model chip (user 22.11.)
            st = self.tab_status(m.key)
            names = list(manifest.TABS[m.key].required) if m.key in manifest.TABS else []
            modes = manifest.TABS[m.key].modes if m.key in manifest.TABS else {}
            for mode in modes:
                if not manifest.mode_alone(m.key, mode):
                    names += [n for n in manifest.mode_extra(m.key, mode) if n not in names]
            opt = [n for n in (manifest.TABS[m.key].optional if m.key in manifest.TABS else ()) if n not in names]
            for mode in modes:      # a mode that locks only itself (Sketch): its files are listed with the additional features
                more = manifest.mode_optional(m.key, mode) + (manifest.mode_extra(m.key, mode) if manifest.mode_alone(m.key, mode) else ())
                opt += [n for n in more if n not in names and n not in opt]
            files = ([(manifest.FILES[n], self.found(n), "required") for n in names if n in manifest.FILES]
                     + [(manifest.FILES[n], self.found(n), "optional") for n in opt
                        if n in manifest.FILES and manifest.FILES[n].kind not in manifest.ADDITIONAL_KINDS])
            kinds = list(manifest.KINDS)       # diffusion models first, then text encoders, VAEs, LoRAs, the rest (user 30.10.)
            files.sort(key=lambda t: kinds.index(t[0].kind))     # stable: required before optional within a kind
            out.append({"key": m.key, "label": m.label, "status": st, "files": files})
        return out

    def additional_rows(self) -> list[tuple]:
        """The helpers several models share ("Additional models"): (file, found, what it is for, model keys using it)."""
        # a tool's file of another kind (RMBG-3.0 is a diffusion model, 30.11.) shows its own use line
        return [(f, self.found(f.name), manifest.ADDITIONAL_KINDS.get(f.kind) or manifest.ADDITIONAL_USE.get(f.name, ""),
                 manifest.used_by(f.name))
                for f in manifest.FILES.values()
                if f.name in manifest.TOOL_FILES or (f.kind in manifest.ADDITIONAL_KINDS and manifest.used_by(f.name))]


# ---------- reading ComfyUI ----------

_BUNDLED_CLASSES: list = []


def bundled_classes() -> list:
    """The node classes the shipped workflows use (asked from ComfyUI up front, in the background thread of the reading)."""
    if not _BUNDLED_CLASSES:
        seen: dict = {}
        for p in sorted(BUNDLED_WORKFLOWS_DIR.glob("*.json")):
            try:
                graph = workflows.read_graph(p)
            except (OSError, ValueError):
                continue
            for node in graph.values() if isinstance(graph, dict) else ():
                if isinstance(node, dict) and node.get("class_type"):
                    seen[node["class_type"]] = None
        _BUNDLED_CLASSES.extend(seen)
    return _BUNDLED_CLASSES


def fetch(comfy, mapping: dict | None = None, models_dir=None) -> Inventory:
    """Read the lists from a ``comfy.ComfyUI``. Raises ComfyError when the server cannot be reached. ``models_dir``: ComfyUI's
    models folder on this computer, for the SDXL detection (None = every checkpoint counts)."""
    raw = comfy.inventory_raw(bundled_classes())
    if os.environ.get("PCCOMFY_SIMULATE_NO_MODELS"):    # test start of a new user ("test new user.bat"):
        raw = {**raw, **{k: [] for k in LIST_KINDS}}     # ComfyUI answers, but its model folders look empty
    return Inventory({k: raw.get(k) for k in LIST_KINDS}, raw.get("nodes"), mapping, models_dir)


# ---------- messages ----------

def _one(f: manifest.File) -> str:
    s = f"{f.name} -> ComfyUI\\{f.target}"
    if f.url:
        s += f" (download: {f.url})"
    return s


_SWITCH_CACHE: dict = {}


def mode_files(key: str, mode: str) -> tuple:
    """Everything a mode needs to run with its standard settings: the manifest's list plus what the switches that start on need."""
    return tuple(dict.fromkeys(manifest.mode_required(key, mode) + default_switch_files(key, mode)))


def default_switch_files(key: str, mode: str) -> tuple:
    """The files a mode needs only because its STANDARD settings switch something on: the speed LoRA (the window's `turbo`,
    on unless the mode's start values say otherwise) and the stages that start on (SeedVR2, a realism LoRA ...). A model is
    offered only when its standard settings can run (user 30.10.); a switch that starts off needs its files only once the user
    turns it on (the switch is then greyed out while they are missing). Read from the bundled workflow of the mode."""
    if (key, mode) in _SWITCH_CACHE:
        return _SWITCH_CACHE[(key, mode)]
    out: list = []
    m = models.BY_KEY.get(key)
    spec = m.modes.get(mode) if m else None
    if spec is not None:
        try:
            tpl = workflows.load_template(BUNDLED_WORKFLOWS_DIR / spec.workflow)
        except (OSError, ValueError, KeyError):
            tpl = None
        if tpl is not None:
            subs = []
            if spec.settings.get("turbo", True):
                subs.append(workflows.lora_subgraph(tpl))
            for i, st in enumerate(workflows.stage_info(tpl)[:3]):
                if spec.settings.get(("stage_on", "stage2_on", "stage3_on")[i], st["default_on"]):
                    subs.append(workflows.stage_subgraph(tpl, st["id"]))
            for sub in subs:
                out += [name for _kind, name in _loader_files(sub)]
    _SWITCH_CACHE[(key, mode)] = result = tuple(dict.fromkeys(n for n in out if n in manifest.FILES))
    return result


def _loader_files(graph: dict) -> list[tuple[str, str]]:
    """(kind, file name) of every model loader in a graph, the AusBoss LoRA loader's JSON list included."""
    loaders = {cls: (kind, fld) for kind, (cls, fld, _f) in manifest.KINDS.items() if cls}
    out = []
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        cls, inp = node.get("class_type", ""), node.get("inputs") or {}
        if cls in loaders and isinstance(inp.get(loaders[cls][1]), str):
            out.append((loaders[cls][0], inp[loaders[cls][1]]))
        elif isinstance(inp.get("loras"), str):
            try:
                out += [("lora", r["name"]) for r in json.loads(inp["loras"]) if isinstance(r, dict) and r.get("enabled", True)
                        and isinstance(r.get("name"), str)]
            except ValueError:
                pass
    return out


def _own_model_files() -> tuple:
    """The diffusion and checkpoint files of PxC's own models (no custom model; SAM 3 and the like are no model either)."""
    return tuple(x for n, f in manifest.FILES.items() if f.kind in ("unet", "checkpoint") for x in (n, *f.aliases))


def preflight(inv: Inventory | None, key: str, mode: str) -> list[str]:
    """What stops a run of this tab and mode, as readable lines (empty = go). A tab that is not in the manifest (a workflow
    of your own) and an inventory that was never read (ComfyUI not reachable) never stop anything."""
    if inv is None or key not in manifest.TABS:
        return []
    if key in manifest.ANY_CHECKPOINT:          # SDXL (SX3): no fixed files, one SDXL checkpoint that is not hidden
        return [] if sdxl.visible(inv.sdxl_checkpoints()) else [f"missing: {_one(sdxl.ANY_FILE)}"]
    lines = [f"missing: {_one(f)}" for f in inv.missing(mode_files(key, mode))]
    lines += [f"missing node {c}" + (f": install {p[0]}" + (f" ({p[1]})" if p[1] else "") if (p := manifest.node_pack(c)) else "")
              for c in inv.missing_nodes(manifest.mode_nodes(key, mode))]
    return lines


def short_message(lines: list[str], label: str = "") -> str:
    """The one clear status line: the first problem with its folder and link, the rest only counted."""
    if not lines:
        return ""
    head = (label + ": " if label else "") + lines[0]
    more = len(lines) - 1
    return head + (f" (+{more} more, see Settings)" if more else "") + ". Restart ComfyUI after copying files."


def tooltip_text(st: Status, what: str = "") -> str:
    """The extra tooltip lines of a greyed-out tab or mode."""
    if st.state == "ready":
        return ""
    names = [f.name for f in st.missing] + list(st.nodes)
    shown = ", ".join(names[:3]) + (f" (+{len(names) - 3} more)" if len(names) > 3 else "")
    return f"Missing{(' for ' + what) if what else ''}: {shown}. Set in settings (gear)."


# ---------- helpers ----------

def load_workflow(path: str | Path) -> dict:
    return workflows.read_graph(path)
