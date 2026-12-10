# tags: window, start
"""Qwen's top of "Original size, up to" follows the GPU memory (user 8.12. late, choice C: below 20 GB 4 MP, from 20 GB on
6 MP; Qwen Fill with 4 MP ended ComfyUI on 16 GB). Other models and Text to image keep NATIVE_MAX_MP.
Run: python tests/test_native_vram_cap.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gui_presets  # noqa: F401  (installs the tkinter stubs)
from pccomfy import comfy, gui_common, gui_modes

f = gui_common.native_max_mp
# 1. the rule
assert f("qwen", "inpaint", 15.99) == 4.0 and f("qwen", "remove", None) == 4.0 and f("qwen", "edit", 11.9) == 4.0
assert f("qwen", "inpaint", 20.0) == 6.0 and f("qwen", "edit", 23.99) == 6.0 and f("qwen", "multi_edit", 80) == 6.0
assert f("qwen", "txt2img", 15.99) == gui_common.NATIVE_MAX_MP          # Text to image: part K decides
assert all(f(m, "inpaint", 15.99) == gui_common.NATIVE_MAX_MP for m in ("flux2", "flux3", "fibo", "minimax"))


# 2. ComfyUI's /system_stats -> GiB, None when it says nothing
class Fake(comfy.ComfyUI):
    def __init__(self, stats):
        self._stats = stats

    def system_stats(self):
        if isinstance(self._stats, Exception):
            raise self._stats
        return self._stats


assert abs(Fake({"devices": [{"vram_total": 17171480576}]}).vram_gb() - 15.99) < 0.01
assert Fake({"devices": []}).vram_gb() is None and Fake({}).vram_gb() is None
assert Fake({"devices": [{"vram_total": 0}]}).vram_gb() is None
assert Fake(comfy.ComfyError("down")).vram_gb() is None


# 3. the window: the box's top follows model, function and memory; a value above it comes down
class Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class Spin:
    def __init__(self):
        self.to = None

    def configure(self, **kw):
        self.to = kw.get("to", self.to)


def app(model, mode, vram, mp):
    a = SimpleNamespace(v_model=Var(model), v_mode=Var(mode), v_native_mp=Var(mp), w_native_mp=Spin(), _vram_gb=vram)
    a._run_mode = lambda: mode
    a._native_max = lambda: gui_modes.ModeMixin._native_max(a)
    gui_modes.ModeMixin._update_native_max(a)
    return a


a = app("qwen", "inpaint", 15.99, 8.0)
assert a.w_native_mp.to == 4.0 and a.v_native_mp.get() == 4.0
assert gui_modes.ModeMixin._native_mp(a) == 4.0
a = app("qwen", "inpaint", 24.0, 8.0)
assert a.w_native_mp.to == 6.0 and a.v_native_mp.get() == 6.0
a = app("qwen", "edit", 15.99, 2.0)
assert a.w_native_mp.to == 4.0 and a.v_native_mp.get() == 2.0          # below the top: untouched
a = app("flux2", "inpaint", 15.99, 8.0)
assert a.w_native_mp.to == gui_common.NATIVE_MAX_MP and a.v_native_mp.get() == 8.0
print("test_native_vram_cap: ok")
