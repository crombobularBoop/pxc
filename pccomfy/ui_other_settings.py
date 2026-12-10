"""The page "Other settings" of the settings window (moved out of ui_settings.py unchanged, tempo plan S2, 24.11.): its
sections Connection (the ComfyUI address with its check, history and reset; your name in the queue), Save image (folder,
format, file name pattern), Appearance (UI scale) and Maintenance. SettingsMixin inherits OtherSettingsMixin; the window
itself and the "Models" page stay in ui_settings.py.

The names of ui_settings.py these methods use are imported at the end of this file: ui_settings.py imports this module just
before its class SettingsMixin, so the class must already stand here then (the methods look the names up only when they run)."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import comfyaddr, jobqueue, savefile, spacing
from .gui_common import *  # noqa: F401,F403
from .gui_common import __all__ as _ALL  # noqa: F401


class OtherSettingsMixin:
    def _other_settings(self, parent):
        """The tab "Other settings" (user 1.11.; sections since 20.11.): the section PxC version (user 29.11.: the version line,
        "Check for updates" and "Check now" with the answer beside it, then "Update X available" while one is known), then
        Connection, Save image, Appearance & Maintenance (one section, user 28.11.), one line between two sections."""
        self._other_head(parent, "PxC version", first=True)     # its own section (user 29.11.; the tick and Check now sat in the chip row)
        self._versions_row(parent)            # "Current version: PxC 1.2.0 · PhotoCraft 0.23.1" (user 28.11., choice A)
        self._update_check_row(parent)        # Check for updates, Check now and its answer right beside it (user 29.11.)
        self._update_note_row(parent)         # "Update X available" under it, only while one is known (user 19.11., H2)
        self._other_sep(parent)
        self._other_head(parent, "Connection")
        self._comfy_address_row(parent)
        self._owner_name_row(parent)
        self._other_sep(parent)
        self._fill_variants_row(parent)       # Fill / Remove with several variants: the choice window or layers (user 7.12.)
        self._other_sep(parent)
        self._other_head(parent, "Appearance & Maintenance")      # one section (user 28.11.)
        self._ui_scale_row(parent)
        self._tips_setting_row(parent, pady=(10, 0))
        self._maintenance_row(parent)
        self._other_sep(parent)
        self._save_image_row(parent)
        self._other_sep(parent)
        self._other_head(parent, "LoRA Manager")      # user 3.12.: status, the auto tick, Open LoRA Manager; at the bottom (G44, user 7.12.)
        self._lora_manager_rows(parent)

    def versions_text(self) -> str:
        """The line on top of Other settings (user 28.11., choice A): this PxC and the PhotoCraft it talks to; the PhotoCraft
        version is the one the last connection read (gui_state.refresh), "unknown" before that or when PhotoCraft does not say."""
        from . import __version__
        return f"Current version: PxC {__version__} · PhotoCraft {getattr(self, '_pc_version_seen', None) or 'unknown'}"

    def _versions_row(self, parent):
        self.lbl_versions = ttk.Label(parent, text=self.versions_text(), style=SET_STYLES["note"])
        self.lbl_versions.pack(side="top", anchor="w", padx=14, pady=(4, 0))

    def _versions_sync(self):
        """After a connection: the PhotoCraft version may be new (another PhotoCraft started, or the first connection)."""
        lbl = getattr(self, "lbl_versions", None)
        try:
            if lbl is not None and lbl.winfo_exists():
                lbl.configure(text=self.versions_text())
        except tk.TclError:
            pass

    @staticmethod
    def _other_sep(parent):
        """The light line (style Sep.TFrame, as in the model tabs) between two sections of Other settings (user 12.11., 20.11.)."""
        ttk.Frame(parent, style="Sep.TFrame", height=1).pack(side="top", fill="x", padx=14, pady=(14, 0))

    @staticmethod
    def _other_head(parent, text: str, first: bool = False):
        """The name of a section of Other settings, in the style of "Save image" (user 20.11.)."""
        ttk.Label(parent, text=text, style=SET_STYLES["head"]).pack(side="top", anchor="w", padx=14, pady=(10 if first else 12, 0))

    MAINTENANCE = (
        ("Show all hidden models", "Brings back every model chip that was hidden (right-click menu of a chip or the tick in the model tab).",
         "_show_hidden_models"),
        ("Reset all modes to default settings", "Forgets every page you saved with “Save settings” (bottom of the Advanced settings): "
         "all models and functions start with the PxC standard settings again. Asks first.", "_reset_all_modes"),
        ("Copy report", "Copies a report to the clipboard for a bug report: PxC version, where it is installed, Python, "
         "which config files it reads and what they change, the ComfyUI address, which model files are missing. No prompts, "
         "no passwords; your user folder is shown as ~.", "_copy_report"))

    def _maintenance_row(self, parent):
        """The buttons of Maintenance side by side; one that does not fit any more goes into the next line (user 20.11.)."""
        box = ttk.Frame(parent)
        box.pack(side="top", fill="x", padx=14, pady=(8, 12))
        self.b_maintenance = []
        for text, tip, name in self.MAINTENANCE:
            b = ttk.Button(box, text=text, style="SetSmall.TButton", command=getattr(self, name))
            Tooltip(b, tip)
            self.b_maintenance.append(b)
        gap = spacing.scale(6)

        def flow(e=None):
            width = (e.width if e is not None else box.winfo_width()) or 0
            x = y = line_h = 0
            for b in self.b_maintenance:
                w, h = b.winfo_reqwidth() or 0, b.winfo_reqheight() or 0
                if x and x + w > width:
                    x, y, line_h = 0, y + line_h + gap, 0
                b.place(x=x, y=y)
                x, line_h = x + w + gap, max(line_h, h)
            box.configure(height=y + line_h)
        box.bind("<Configure>", flow, add="+")
        flow()

    # ---- Save image: folder, format and file name (the hamburger menu and Ctrl+Shift+S, savefile.py) ----

    SAVE_CUSTOM = "Custom…"
    SAVE_FORMATS = {"png": "PNG", "jpg": "JPG", "webp": "WebP"}

    def _save_image_row(self, parent):
        """The section "Save image": the folder (Change… / Default), the format and the file name (one of the patterns of
        savefile.PATTERNS or your own with clickable placeholders), and a live example line under them."""
        cur = savefile.load_settings()
        box = ttk.Frame(parent)
        box.pack(side="top", fill="x", padx=14, pady=(10, 0))
        head = ttk.Frame(box)
        head.pack(anchor="w", fill="x")
        ttk.Label(head, text="Save image", style=SET_STYLES["head"]).pack(side="left")
        # its shortcut right of the heading (user 28.11.)
        self.lbl_save_key = ttk.Label(head, text=SAVE_IMAGE_KEY, style=SET_STYLES["muted"])
        self.lbl_save_key.pack(side="left", padx=(8, 0))
        grid = ttk.Frame(box)
        grid.pack(fill="x", pady=(4, 0))
        ttk.Label(grid, text="Folder", style="SetText.TLabel").grid(row=0, column=0, sticky="nw", padx=(0, 8), pady=2)
        folder = ttk.Frame(grid)
        folder.grid(row=0, column=1, sticky="w", pady=2)
        self.lbl_save_folder = ttk.Label(folder, text=str(cur.folder), style=SET_STYLES["muted"])
        self.lbl_save_folder.pack(anchor="w")
        # the three buttons under the path, else a long path makes the window too narrow (user 5.12.)
        btns = ttk.Frame(folder)
        btns.pack(anchor="w", pady=(4, 0))
        b = self.b_save_folder = ttk.Button(btns, text="Change…", style="SetSmall.TButton", command=self._save_folder_pick)
        b.pack(side="left")
        Tooltip(b, "Where Save image puts the files.")
        b = self.b_save_default = ttk.Button(btns, text="Default", style="SetSmall.TButton", command=self._save_folder_default)
        b.pack(side="left", padx=(6, 0))
        Tooltip(b, "Back to your Downloads folder.")
        b = self.b_save_comfy = ttk.Button(btns, text=SAVE_COMFY_OUTPUT, style="SetSmall.TButton", command=self._save_folder_comfy)
        b.pack(side="left", padx=(6, 0))
        Tooltip(b, "Use ComfyUI's own output folder.")
        ttk.Label(grid, text="Format", style="SetText.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=2)
        fmt = cur.fmt if cur.fmt in savefile.FORMATS else savefile.DEFAULT_FORMAT
        self.v_save_fmt = tk.StringVar(value=self.SAVE_FORMATS[fmt])
        cb = self.cb_save_fmt = ttk.Combobox(grid, textvariable=self.v_save_fmt, values=list(self.SAVE_FORMATS.values()),
                                             state="readonly", width=8)
        cb.grid(row=1, column=1, sticky="w", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_format_pick())
        ttk.Label(grid, text="File name", style="SetText.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=2)
        custom = cur.pattern not in savefile.PATTERNS
        self.v_save_pattern = tk.StringVar(value=self.SAVE_CUSTOM if custom else cur.pattern)
        cb = self.cb_save_pattern = ttk.Combobox(grid, textvariable=self.v_save_pattern,
                                                 values=list(savefile.PATTERNS) + [self.SAVE_CUSTOM], state="readonly", width=34)
        cb.grid(row=2, column=1, sticky="w", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_pattern_pick())
        Tooltip(cb, "How the file is called. The extension follows the format.")
        # your own pattern: a field and the placeholders as buttons (a click puts one in at the cursor)
        self.f_save_custom = ttk.Frame(box)
        self.v_save_custom = tk.StringVar(value=cur.pattern)
        self.e_save_custom = ttk.Entry(self.f_save_custom, textvariable=self.v_save_custom, width=44)
        self.e_save_custom.pack(anchor="w", pady=(2, 0))
        self.v_save_custom.trace_add("write", lambda *a: self._save_custom_changed())
        self.e_save_custom.bind("<ButtonPress-1>", lambda e: idle(self.e_save_custom, self._force_focus, self.e_save_custom), add="+")
        chips = ttk.Frame(self.f_save_custom)
        chips.pack(anchor="w", pady=(4, 0))
        self.b_save_chips = []
        for name in savefile.PLACEHOLDERS:
            b = ttk.Button(chips, text="{" + name + "}", style="SetSmall.TButton", command=lambda n=name: self._save_insert(n))
            b.pack(side="left", padx=(0, 4))
            self.b_save_chips.append(b)
        self.lbl_save_example = ttk.Label(box, text="", style=SET_STYLES["muted"])
        self.lbl_save_example.pack(anchor="w", pady=(4, 0))
        if custom:
            self.f_save_custom.pack(fill="x", before=self.lbl_save_example)
        # every picture of Text to image and Layout to image as a file, its settings inside (user 4.12.)
        self.v_save_auto = tk.BooleanVar(value=savefile.auto_on())
        cb = self.cb_save_auto = ttk.Checkbutton(box, text=SAVE_AUTO_LABEL, variable=self.v_save_auto, style="SetText.TCheckbutton",
                                                 command=lambda: savefile.set_auto(bool(self.v_save_auto.get())))
        cb.pack(anchor="w", pady=(6, 0))
        Tooltip(cb, SAVE_AUTO_TIP)
        self._save_example_update()

    def _save_pattern_now(self) -> str:
        """The pattern the section shows right now (the picked one, or the text of the custom field)."""
        v = self.v_save_pattern.get()
        return self.v_save_custom.get() if v == self.SAVE_CUSTOM else v

    def _save_format_now(self) -> str:
        shown = self.v_save_fmt.get()
        return next((k for k, v in self.SAVE_FORMATS.items() if v == shown), savefile.DEFAULT_FORMAT)

    def _save_example_update(self):
        """"Example: beach-upscale-…png", or the error in its place while the pattern is invalid."""
        pattern = self._save_pattern_now()
        err = savefile.validate_pattern(pattern)
        self.lbl_save_example.configure(text=err if err else "Example: " + savefile.example_name(pattern, self._save_format_now()),
                                        style=SET_STYLES["red"] if err else SET_STYLES["muted"])

    def _save_folder_pick(self):
        from tkinter import filedialog
        chosen = filedialog.askdirectory(parent=self._settings_win or self.root, title="Folder for saved images",
                                         initialdir=str(savefile.load_settings().folder))
        if chosen:
            cfgmod.set_setting(savefile.SAVE_FOLDER_KEY, str(Path(chosen)))
            self.lbl_save_folder.configure(text=str(savefile.load_settings().folder))

    def _save_folder_comfy(self):
        """"Set to ComfyUI output folder": the folder "output" next to ComfyUI's "models" folder (user 4.12.)."""
        models_dir = self._models_dir_now(True)
        if models_dir is None:
            self._status(SAVE_COMFY_UNKNOWN, error=True)
            return
        cfgmod.set_setting(savefile.SAVE_FOLDER_KEY, str(Path(models_dir).parent / "output"))
        self.lbl_save_folder.configure(text=str(savefile.load_settings().folder))

    def _save_folder_default(self):
        cfgmod.set_setting(savefile.SAVE_FOLDER_KEY, None)
        self.lbl_save_folder.configure(text=str(savefile.load_settings().folder))

    def _save_format_pick(self):
        cfgmod.set_setting(savefile.SAVE_FORMAT_KEY, self._save_format_now())
        self._save_example_update()

    def _save_pattern_pick(self):
        if self.v_save_pattern.get() == self.SAVE_CUSTOM:
            self.f_save_custom.pack(fill="x", before=self.lbl_save_example)
            self._save_custom_changed()
        else:
            self.f_save_custom.pack_forget()
            cfgmod.set_setting(savefile.SAVE_PATTERN_KEY, self.v_save_pattern.get())
            self.v_save_custom.set(self.v_save_pattern.get())       # "Custom…" later starts from the last pick
            self._save_example_update()

    def _save_custom_changed(self):
        """Typing in the custom field: a valid pattern is saved, an invalid one only shows its error."""
        pattern = self.v_save_custom.get()
        if savefile.validate_pattern(pattern) is None and self.v_save_pattern.get() == self.SAVE_CUSTOM:
            cfgmod.set_setting(savefile.SAVE_PATTERN_KEY, pattern)
        self._save_example_update()

    def _save_insert(self, name: str):
        """A placeholder button: {name} goes into the custom field at the cursor."""
        e = self.e_save_custom
        e.insert(e.index("insert"), "{" + name + "}")
        e.focus_set()

    # ---- Fill and Remove with several variants: the choice window (gui_variants.py) or all as layers (user 7.12.) ----

    def _fill_variants_row(self, parent):
        from .gui_variants import (CHOICE_HEAD, CHOICE_KEY, CHOICE_LABELS, CHOICE_MODES, CHOICE_ROW, CHOICE_START, CHOICE_START_KEY,
                                   CHOICE_START_MAX, CHOICE_START_ROW, CHOICE_START_TIP, CHOICE_TIP, choice_start)
        self._other_head(parent, CHOICE_HEAD)
        row = ttk.Frame(parent)
        row.pack(side="top", fill="x", padx=14, pady=(4, 0))
        ttk.Label(row, text=CHOICE_ROW, style="SetText.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=2)
        now = "layers" if cfgmod.get_setting(CHOICE_KEY) == "layers" else "window"
        self.v_fill_variants = tk.StringVar(value=CHOICE_LABELS[now])
        cb = self.cb_fill_variants = ttk.Combobox(row, textvariable=self.v_fill_variants, values=list(CHOICE_LABELS.values()),
                                                  state="readonly", width=22)
        cb.grid(row=1, column=1, sticky="w", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: cfgmod.set_setting(
            CHOICE_KEY, "layers" if self.v_fill_variants.get() == CHOICE_LABELS["layers"] else None))
        Tooltip(cb, CHOICE_TIP)
        ttk.Label(row, text=CHOICE_START_ROW, style="SetText.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=2)
        self.v_fill_start = tk.StringVar(value=str(choice_start()))
        st = self.cb_fill_start = ttk.Combobox(row, textvariable=self.v_fill_start, state="readonly", width=4,
                                               values=[str(n) for n in range(1, CHOICE_START_MAX + 1)])
        st.grid(row=0, column=1, sticky="w", pady=2)

        def start_pick(e=None):
            n = int(self.v_fill_start.get())
            cfgmod.set_setting(CHOICE_START_KEY, None if n == CHOICE_START else n)
            if self.v_mode.get() in CHOICE_MODES:      # you are in Fill or Remove: at once
                self.v_variants.set(n)
        st.bind("<<ComboboxSelected>>", start_pick)
        Tooltip(st, CHOICE_START_TIP)

    # ---- the name on the batch jobs (the queue, jobqueue.py; 12.11.) ----

    def _owner_name_row(self, parent):
        """"Name in the queue": the name other PCs on the same ComfyUI see on this plugin's runs, batch and Generate (setting owner_name);
        empty = the login name."""
        box = ttk.Frame(parent)
        box.pack(side="top", fill="x", padx=14, pady=(10, 0))
        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="Name in the queue", style="SetText.TLabel").pack(side="left", padx=(0, 8))
        saved = cfgmod.get_setting(jobqueue.OWNER_SETTING)
        self.v_owner_name = tk.StringVar(value=saved.strip() if isinstance(saved, str) else "")
        # the field colour of the other fields, not the plain ttk grey (user 8.12.)
        e = self.e_owner_name = ttk.Entry(row, textvariable=self.v_owner_name, width=24, style="Field.TEntry")
        e.pack(side="left")
        e.bind("<ButtonPress-1>", lambda ev: idle(e, self._force_focus, e), add="+")
        Tooltip(e, "Other PCs on the same ComfyUI see this name on your batch jobs. Empty: your login name.")
        self.lbl_owner_name = ttk.Label(row, text="", style=SET_STYLES["muted"])
        self.lbl_owner_name.pack(side="left", padx=(8, 0))
        self.v_owner_name.trace_add("write", lambda *a: self._owner_name_changed())
        self._owner_name_hint()

    def _owner_name_changed(self):
        name = self.v_owner_name.get().strip()[:64]
        cfgmod.set_setting(jobqueue.OWNER_SETTING, name or None)
        runner = getattr(self, "runner", None)
        if runner is not None:
            runner.owner = jobqueue.owner_name()      # the next batch carries it
        comfy = getattr(getattr(self, "bridge", None), "comfy", None)
        if comfy is not None:
            comfy.owner = jobqueue.owner_name()       # and the next Generate run (18.11.)
        self._owner_name_hint()

    def _owner_name_hint(self):
        self.lbl_owner_name.configure(text="" if self.v_owner_name.get().strip() else f"Empty: {jobqueue.owner_name()}")

    # ---- LoRA Manager (user 3.12.): is it there, add a picked LoRA's words by itself, open its page ----

    LORA_MANAGER_HELP = "https://github.com/willmiao/ComfyUI-Lora-Manager"

    def lora_manager_status(self) -> str:
        """The status line: what the last question to ComfyUI showed."""
        comfy = getattr(self, "comfy", None)
        found = comfy.lora_manager_found() if comfy is not None and hasattr(comfy, "lora_manager_found") else None
        if found is True:
            return "Found in ComfyUI: trigger words show at your custom LoRAs."
        if found is False:
            return "Not installed in ComfyUI (optional): it keeps the trigger words of your LoRAs."
        return "Not checked yet: pick a custom LoRA, then PxC asks ComfyUI."

    def _lora_manager_rows(self, parent):
        from .gui_lora import LORA_WORDS_AUTO
        self.lbl_lm_status = ttk.Label(parent, text=self.lora_manager_status(), style=SET_STYLES["note"])
        self.lbl_lm_status.pack(side="top", anchor="w", padx=14, pady=(4, 0))
        self.v_lm_auto = tk.BooleanVar(value=bool(cfgmod.get_setting(LORA_WORDS_AUTO)))
        cb = self.cb_lm_auto = ttk.Checkbutton(parent, text="Add trigger words when a LoRA is picked", variable=self.v_lm_auto,
                                               style="SetText.TCheckbutton",
                                               command=lambda: cfgmod.set_setting(LORA_WORDS_AUTO, True if self.v_lm_auto.get() else None))
        cb.pack(side="top", anchor="w", padx=14, pady=(8, 0))
        Tooltip(cb, "When you pick a custom LoRA from the list, its trigger words go into the prompt by themselves "
                    "(you see and can edit them). Off: pick them from the tag icon in the LoRA's row.")
        row = ttk.Frame(parent)
        row.pack(side="top", anchor="w", padx=14, pady=(8, 0))
        b = self.b_lm_open = ttk.Button(row, text="Open LoRA Manager", style="SetSmall.TButton", command=self._lm_open_clicked)
        b.pack(side="left")
        Tooltip(b, "Opens the LoRA Manager page in your browser: there you add or change the trigger words of your LoRAs.")
        h = ttk.Button(row, text="How to install", style="SetSmall.TButton", command=self._lm_help_clicked)
        h.pack(side="left", padx=(spacing.scale(6), 0))
        Tooltip(h, "Opens the LoRA Manager's page on GitHub. It is installed into ComfyUI (ComfyUI Manager: search “lora-manager”).")

    def _lm_open_clicked(self):
        import webbrowser
        comfy = getattr(self, "comfy", None)
        if comfy is not None:
            webbrowser.open(comfy.lora_manager_url())

    def _lm_help_clicked(self):
        import webbrowser
        webbrowser.open(self.LORA_MANAGER_HELP)

    # ---- the interface scale (user 4.11.; Linux and Windows) ----

    UI_SCALE_CHOICES = ("Auto", "50 %", "60 %", "70 %", "80 %", "90 %", "100 %", "110 %", "120 %", "125 %", "150 %", "175 %", "200 %", "250 %", "300 %")

    def _ui_scale_row(self, parent):
        """"Interface scale": Auto takes the scale from the system (Linux: the first source that names one, uiscale.py; Windows: the
        display's own scale, as before). A value here sets the size of the whole window, also below 100 %, and wins over everything
        but the environment variable PCCOMFY_SCALE. The window is built once, so the value counts from the next start."""
        box = ttk.Frame(parent)
        box.pack(side="top", fill="x", padx=14, pady=(10, 0))
        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="Interface scale", style="SetText.TLabel").pack(side="left", padx=(0, 8))
        saved = cfgmod.get_setting("ui_scale")
        shown = f"{round(float(saved) * 100) if float(saved) < 10 else int(float(saved))} %" if saved else "Auto"
        self.v_ui_scale = tk.StringVar(value=shown if shown in self.UI_SCALE_CHOICES else "Auto")
        cb = ttk.Combobox(row, textvariable=self.v_ui_scale, values=self.UI_SCALE_CHOICES, state="readonly", width=8)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._ui_scale_pick())
        Tooltip(cb, "Size of the PxC window, from 50 % to 300 %. Auto follows your system. Pick a value if the window is too big or too small. 100 % is the size your system gives; 120 % is a fifth bigger, 80 % a fifth smaller (on Windows). Counts from the next start.")
        self.lbl_ui_scale = ttk.Label(row, text="", style=SET_STYLES["muted"])
        self.lbl_ui_scale.pack(side="left", padx=(8, 0))

    def _ui_scale_pick(self):
        """Saves the choice ("Auto" forgets it) and says that the plugin has to be started again."""
        v = self.v_ui_scale.get()
        cfgmod.set_setting("ui_scale", None if v == "Auto" else int(v.split()[0]) / 100)
        try:
            self.lbl_ui_scale.configure(text="Applies the next time you start PxC.")
        except (tk.TclError, AttributeError):
            pass

    # ---- the ComfyUI address (user 3.11.) ----

    def _comfy_address_row(self, parent):
        """"ComfyUI address": the field, Refresh and, beside them, what the check found (green tick, red cross, or a yellow hint)."""
        box = ttk.Frame(parent)
        box.pack(side="top", fill="x", padx=14, pady=(10, 0))
        ttk.Label(box, text="ComfyUI address", style="SetText.TLabel").pack(anchor="w")     # not bold, like "Name in the queue" (user 22.11.)
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        self.v_comfy_url = tk.StringVar(value=self.comfy.url)
        # a field with a drop-down list of the addresses that worked before, so one click brings an old one back (user 6.11.)
        ent = ttk.Combobox(row, textvariable=self.v_comfy_url, values=self._url_history(), width=30)
        self.cb_comfy_url = ent
        ent.pack(side="left")
        ent.bind("<<ComboboxSelected>>", lambda e: self._comfy_address_check())
        ent.bind("<Return>", lambda e: self._comfy_address_check())
        # The settings window has no title bar (overrideredirect): Windows does not always make it the active window when the
        # mouse goes into it, so the field got no keyboard (user 5.11.: "the cursor cannot be placed", also after Refresh). A click
        # into the field takes the keyboard (focus -force), after Tk's own focus change.
        ent.bind("<ButtonPress-1>", lambda e: idle(ent, self._force_focus, ent), add="+")
        # Refresh and Reset to default side by side, equally high (window test F, 11.11.); the refresh arrow at 90 %
        btns = ttk.Frame(row)
        btns.pack(side="left", fill="y", padx=(8, 0))
        b = ttk.Button(btns, text="Refresh", image=self._icon("refresh", px=round(SET_ICON_PX * 0.9)), compound="left",
                       style="SetSmall.TButton", command=self._comfy_address_check)
        b.pack(side="left", fill="y")
        Tooltip(b, "Checks the address and, if it is ComfyUI, uses it from now on: PxC reads its models and nodes again.")
        reset = ttk.Button(btns, text="Reset to default", style="SetSmall.TButton", command=self._comfy_address_reset)      # a button like the others (user 6.11.)
        reset.pack(side="left", fill="y", padx=(8, 0))
        Tooltip(reset, "Goes back to the standard address of ComfyUI on this PC.")
        self.b_comfy_refresh, self.b_comfy_reset = b, reset
        # what the check found ("✓ ComfyUI found …"), in its own line under the field (11.11.)
        found = ttk.Frame(box)
        found.pack(fill="x", pady=(4, 0))
        self.lbl_comfy_mark = ttk.Label(found, text="", style=SET_STYLES["green"])
        self.lbl_comfy_mark.pack(side="left")
        self.lbl_comfy_msg = ttk.Label(found, text="", style=SET_STYLES["muted"])
        self.lbl_comfy_msg.pack(side="left", padx=(4, 0))
        self.lbl_comfy_note = ttk.Label(box, text="", style=SET_STYLES["muted"], justify="left", wraplength=self._px(520))
        self._comfy_seq = 0      # the note below is packed only while it has text (no empty line, user 6.11.)
        self._comfy_address_check(apply=False)          # shows at once whether the address in use answers

    URL_HISTORY_MAX = 10

    @staticmethod
    def _url_history() -> list[str]:
        """The addresses that worked before, the newest first (settings.json "comfyui_url_history")."""
        v = cfgmod.get_setting("comfyui_url_history", [])
        return [u for u in v if isinstance(u, str)] if isinstance(v, list) else []

    def _url_remember(self, url: str):
        """Puts an address that answered as ComfyUI at the top of the history (once, at most URL_HISTORY_MAX)."""
        hist = [url] + [u for u in self._url_history() if u != url]
        cfgmod.set_setting("comfyui_url_history", hist[:self.URL_HISTORY_MAX])
        try:
            self.cb_comfy_url.configure(values=self._url_history())
        except (tk.TclError, AttributeError):
            pass

    @staticmethod
    def _force_focus(widget):
        try:
            if widget.winfo_exists():
                widget.focus_force()
        except tk.TclError:
            pass

    def _comfy_address_show(self, mark: str, msg: str, style: str, note: str = ""):
        try:
            self.lbl_comfy_mark.configure(text=mark, style=SET_STYLES["green" if mark == "✓" else "red"])
            self.lbl_comfy_msg.configure(text=msg, style=SET_STYLES[style])
            self.lbl_comfy_note.configure(text=note, style=SET_STYLES["warn" if note.startswith("Unencrypted") else "muted"])
            if note:
                self.lbl_comfy_note.pack(anchor="w", pady=(4, 0))
            else:
                self.lbl_comfy_note.pack_forget()
        except (tk.TclError, AttributeError):
            pass

    def _comfy_address_check(self, apply: bool = True):
        """Refresh: check what is typed, ask the server in the background, and use the address when it is ComfyUI."""
        url, err, warn = comfyaddr.check_format(self.v_comfy_url.get())
        if url is None:
            self._comfy_address_show("✗", err, "bad")
            return
        self._comfy_seq += 1
        seq = self._comfy_seq
        self._comfy_address_show("", "Checking…", "muted")
        import threading

        def work():
            ok, msg = comfyaddr.probe(url)
            self.events.put(("comfyaddr", (seq, url, ok, msg, warn, apply)))
        threading.Thread(target=work, daemon=True).start()

    def _comfy_address_done(self, data):
        seq, url, ok, msg, warn, apply = data
        if seq != self._comfy_seq:
            return              # a newer check is on its way
        note = (f"Unencrypted: {warn.split(': ', 1)[1]}. " if warn else "") + (comfyaddr.REMOTE_NOTE if not comfyaddr.is_local(url) else "")
        if not ok:
            self._comfy_address_show("✗", msg, "bad", note)
            return
        self._comfy_address_show("✓", msg, "muted", note)
        if apply:
            self._url_remember(url)
        if apply and url != self.comfy.url:
            cfgmod.set_setting("comfyui_url", None if url == comfyaddr.DEFAULT_URL else url)
            self.comfy.set_url(url)
            self._comfy_root_reset()
            self.v_comfy_url.set(url)
            self.refresh()
            self._status(f"Using ComfyUI at {url}.")
        elif apply:
            self.refresh()

    def _comfy_address_reset(self):
        self.v_comfy_url.set(comfyaddr.DEFAULT_URL)
        self._comfy_address_check()


from .ui_settings import SET_ICON_PX, SET_STYLES  # noqa: E402
