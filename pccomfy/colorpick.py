"""A colour picker in the look of PxC, like the one ComfyUI shows (user 1.12.: "can we get the same color picker as comfyui?
the one we use is the clunky windows one"): a square of saturation (left to right) and brightness (top to bottom), a hue bar
under it, the new colour beside the old one, a Hex field and the colours used last. Enter or OK takes the colour, Escape or
Cancel drops it. The colour maths has no Tk (tested in tests/test_colorpick.py); `ColorPicker` fills a frame the caller
gives it (the Layout window puts it into one of its small windows)."""
from __future__ import annotations

import colorsys
import re

RECENT_SETTING = "recent_colors"     # the colours taken last, newest first (settings.json)
RECENT_MAX = 10
RECENT_PER_ROW = 5          # the last colours in 2 rows of 5 (G12, user 2.12.)
SV_SIZE = (220, 150)                 # the square (px before scaling)
HUE_H = 14                           # the hue bar's height (px before scaling)
_HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def norm_hex(text: str) -> str | None:
    """'#RRGGBB' in lower case from '#rgb', 'rgb', '#rrggbb' or 'rrggbb' (spaces around are ignored); None when it is none."""
    m = _HEX.match((text or "").strip())
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h.lower()


def hex_to_rgb(text: str) -> tuple[int, int, int]:
    h = norm_hex(text) or "#000000"
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def rgb_to_hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v))):02x}" for v in (r, g, b))


def hex_to_hsv(text: str) -> tuple[float, float, float]:
    """Hue, saturation and value of a colour, each 0–1."""
    r, g, b = hex_to_rgb(text)
    return colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)


def hsv_to_hex(h: float, s: float, v: float) -> str:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return rgb_to_hex(r * 255, g * 255, b * 255)


def add_recent(recent: list, color: str) -> list:
    """`color` first in the list of colours used last, without doubles, at most RECENT_MAX."""
    c = norm_hex(color)
    if c is None:
        return list(recent)[:RECENT_MAX]
    return ([c] + [x for x in (norm_hex(y) for y in recent) if x and x != c])[:RECENT_MAX]


def sv_image(hue: float, w: int, h: int):
    """The square for `hue` as a Pillow picture: white to the full colour from left to right, black towards the bottom."""
    from PIL import Image
    base = Image.new("RGB", (w, h), hsv_to_hex(hue, 1.0, 1.0))
    white = Image.new("RGB", (w, h), "#ffffff")
    black = Image.new("RGB", (w, h), "#000000")
    across = Image.linear_gradient("L").rotate(-90).resize((w, h))     # 255 on the left, 0 on the right
    down = Image.linear_gradient("L").resize((w, h))                   # 0 at the top, 255 at the bottom
    return Image.composite(black, Image.composite(white, base, across), down)


def hue_image(w: int, h: int):
    from PIL import Image
    img = Image.new("RGB", (w, 1))
    px = img.load()
    for x in range(w):
        px[x, 0] = hex_to_rgb(hsv_to_hex(x / max(1, w - 1) * 0.9999, 1.0, 1.0))
    return img.resize((w, h))


class ColorPicker:
    """The picker inside `parent` (a ttk frame). `start`: the colour it opens with; `on_done(color or None)`: called once,
    with the colour on OK / Enter, None on Cancel / Escape. `recent`: the colours used last; `px`: scales a size."""

    def __init__(self, parent, start: str, on_done, recent: list | None = None, px=lambda n: n):
        import tkinter as tk
        from tkinter import ttk
        from PIL import ImageTk
        from .gui_common import BG, MUTED, Tooltip, font
        self._tk, self._ImageTk = tk, ImageTk
        self.parent, self.on_done, self.px = parent, on_done, px
        self.old = norm_hex(start) or "#ffffff"
        self.h, self.s, self.v = hex_to_hsv(self.old)
        self._done = False
        self._typing = False
        self.W, self.H = px(SV_SIZE[0]), px(SV_SIZE[1])
        self.HH = px(HUE_H)

        self.cv_sv = tk.Canvas(parent, width=self.W, height=self.H, highlightthickness=1, highlightbackground="#5c5c5c",
                               bg=BG, cursor="crosshair", takefocus=0)
        self.cv_sv.pack(anchor="w")
        self.cv_hue = tk.Canvas(parent, width=self.W, height=self.HH, highlightthickness=1, highlightbackground="#5c5c5c",
                                bg=BG, cursor="sb_h_double_arrow", takefocus=0)
        self.cv_hue.pack(anchor="w", pady=(px(8), 0))
        self._hue_img = ImageTk.PhotoImage(hue_image(self.W, self.HH), master=parent)
        self.cv_hue.create_image(0, 0, image=self._hue_img, anchor="nw")
        for cv, fn in ((self.cv_sv, self._sv_at), (self.cv_hue, self._hue_at)):
            cv.bind("<ButtonPress-1>", fn)
            cv.bind("<B1-Motion>", fn)

        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(px(10), 0))
        sw = tk.Frame(row, bg=BG, highlightthickness=1, highlightbackground="#5c5c5c")
        sw.pack(side="left")
        self.sw_old = tk.Label(sw, bg=self.old, width=3, bd=0, cursor="hand2")
        self.sw_old.pack(side="left")
        self.sw_old.bind("<Button-1>", lambda e: self.set_color(self.old))
        Tooltip(self.sw_old, "The colour before: click to go back to it.")
        self.sw_new = tk.Label(sw, bg=self.old, width=3, bd=0)
        self.sw_new.pack(side="left")
        ttk.Label(row, text="Hex").pack(side="left", padx=(px(12), px(6)))
        self.v_hex = tk.StringVar(value=self.old)
        self.e_hex = ttk.Entry(row, textvariable=self.v_hex, width=9)
        self.e_hex.pack(side="left")
        Tooltip(self.e_hex, "The colour as #RRGGBB (also #RGB).")
        self.v_hex.trace_add("write", lambda *a: self._hex_typed())

        self.recent = [c for c in (norm_hex(x) for x in (recent or [])) if c][:RECENT_MAX]
        if self.recent:
            tk.Label(parent, text="Used last", bg=BG, fg=MUTED, font=font(9)).pack(anchor="w", pady=(px(10), 0))
        # the last colours on the left, Cancel and OK right beside them, level with their last row (G24, user 3.12.: "ok
        # button sollte aber rechts daneben sein, nicht eine zeile darunter"); without colours the buttons alone
        low = tk.Frame(parent, bg=BG)
        low.pack(fill="x", pady=(px(2) if self.recent else px(6), 0))
        self.f_recent = tk.Frame(low, bg=BG)
        if self.recent:
            self.f_recent.pack(side="left", anchor="s")
            for n, c in enumerate(self.recent):      # 2 rows of 5 (G12, user 2.12.)
                b = tk.Label(self.f_recent, bg=c, width=2, bd=0, cursor="hand2", highlightthickness=1,
                             highlightbackground="#5c5c5c")
                b.grid(row=n // RECENT_PER_ROW, column=n % RECENT_PER_ROW, padx=(0, px(4)), pady=(0, px(4)))
                b.bind("<Button-1>", lambda e, c=c: self.set_color(c))
                Tooltip(b, c)

        btns = tk.Frame(low, bg=BG)
        btns.pack(side="right", anchor="s", pady=(0, px(4) if self.recent else 0))     # level with the swatches' bottom
        self.f_buttons = btns          # for the tests
        self.b_ok = ttk.Button(btns, text="OK", style="SetAccent.TButton", command=self.ok)
        self.b_ok.pack(side="right")
        self.b_cancel = ttk.Button(btns, text="Cancel", style="SetSmall.TButton", command=self.cancel)
        self.b_cancel.pack(side="right", padx=(0, px(6)))
        top = parent.winfo_toplevel()
        top.bind("<Return>", lambda e: (self.ok(), "break")[1])
        top.bind("<KP_Enter>", lambda e: (self.ok(), "break")[1])
        top.bind("<Escape>", lambda e: (self.cancel(), "break")[1])
        self._draw_sv()
        self._show()

    # ---------- what it shows ----------

    def color(self) -> str:
        return hsv_to_hex(self.h, self.s, self.v)

    def _draw_sv(self):
        self._sv_img = self._ImageTk.PhotoImage(sv_image(self.h, self.W, self.H), master=self.parent)
        self.cv_sv.delete("sv")
        self.cv_sv.create_image(0, 0, image=self._sv_img, anchor="nw", tags="sv")
        self.cv_sv.tag_lower("sv")

    def _show(self):
        c = self.color()
        x, y = self.s * (self.W - 1), (1 - self.v) * (self.H - 1)
        r = self.px(6)
        self.cv_sv.delete("mark")
        ring = "#000000" if self.v > 0.6 and self.s < 0.5 else "#ffffff"
        self.cv_sv.create_oval(x - r, y - r, x + r, y + r, outline=ring, width=2, tags="mark")
        hx = self.h * (self.W - 1)
        self.cv_hue.delete("mark")
        self.cv_hue.create_rectangle(hx - self.px(3), 1, hx + self.px(3), self.HH, outline="#ffffff", width=2, tags="mark")
        self.sw_new.configure(bg=c)
        if not self._typing and norm_hex(self.v_hex.get()) != c:
            self._typing = True          # the trace must not read the field back
            self.v_hex.set(c)
            self._typing = False

    # ---------- the mouse and the Hex field ----------

    def _sv_at(self, e):
        self.s = max(0.0, min(1.0, e.x / max(1, self.W - 1)))
        self.v = 1 - max(0.0, min(1.0, e.y / max(1, self.H - 1)))
        self._show()

    def _hue_at(self, e):
        self.h = max(0.0, min(0.9999, e.x / max(1, self.W - 1)))
        self._draw_sv()
        self._show()

    def _hex_typed(self):
        if self._typing:
            return
        c = norm_hex(self.v_hex.get())
        if c is None or c == self.color():
            return
        h, self.s, self.v = hex_to_hsv(c)
        if self.s > 0 and self.v > 0:       # grey and black have no hue: the bar stays where it was
            self.h = h
        self._typing = True
        try:
            self._draw_sv()
            self._show()
        finally:
            self._typing = False

    def set_color(self, c: str):
        c = norm_hex(c)
        if c is None:
            return
        h, self.s, self.v = hex_to_hsv(c)
        if self.s > 0 and self.v > 0:
            self.h = h
        self._draw_sv()
        self._show()

    # ---------- the end ----------

    def ok(self):
        if not self._done:
            self._done = True
            self.on_done(norm_hex(self.v_hex.get()) or self.color())

    def cancel(self):
        if not self._done:
            self._done = True
            self.on_done(None)
