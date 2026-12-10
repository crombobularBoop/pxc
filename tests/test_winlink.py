# tags: photocraft
"""Window linking: picking PhotoCraft's main window and (un)linking through a fake API.

    python tests/test_winlink.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import winlink  # noqa: E402


def w(hwnd, exe, title="x", visible=True, owner=0, exstyle=0, area=100):
    return dict(hwnd=hwnd, exe=exe, title=title, visible=visible, owner=owner, exstyle=exstyle, area=area)


class Fake:
    def __init__(self, infos):
        self.infos, self.calls, self.owners, self.ready = infos, [], {}, True

    def windows(self):
        return self.infos

    def toplevel(self, root):
        return 777 if self.ready else 0

    def owner_of(self, h):
        return self.owners.get(h, 0)

    def set_owner(self, h, o):
        self.calls.append((h, o))
        self.owners[h] = o


def popup_test():
    pc = r"C:\PhotoCraft\PhotoCraft.exe"
    r = lambda x0, y0, x1, y1: (x0, y0, x1, y1)

    def win(h, rect, exe=pc, visible=True):
        return dict(hwnd=h, exe=exe, visible=visible, rect=rect)
    po = winlink.popups_over
    ours, main_w = 777, 42
    # z-order, topmost first: ours, then a menu below it overlapping, then the main window
    infos = [win(ours, r(0, 0, 100, 100), "py.exe"), win(9, r(50, 50, 200, 200)), win(main_w, r(0, 0, 900, 900))]
    assert po(infos, "photocraft.exe", ours, main_w) == 9
    assert po([win(9, r(50, 50, 200, 200)), win(ours, r(0, 0, 100, 100), "py.exe"), win(main_w, r(0, 0, 900, 900))],
              "photocraft.exe", ours, main_w) is None                       # the menu is already above us
    assert po([win(ours, r(0, 0, 100, 100), "py.exe"), win(9, r(300, 300, 400, 400)), win(main_w, r(0, 0, 900, 900))],
              "photocraft.exe", ours, main_w) is None                       # no overlap
    assert po([win(ours, r(0, 0, 100, 100), "py.exe"), win(9, r(50, 50, 200, 200), "other.exe")],
              "photocraft.exe", ours, main_w) is None                       # another program
    assert po([win(ours, r(0, 0, 100, 100), "py.exe"), win(9, r(50, 50, 200, 200), visible=False)],
              "photocraft.exe", ours, main_w) is None
    infos = [win(ours, r(0, 0, 100, 100), "py.exe"), win(9, r(50, 50, 200, 200)), win(10, r(60, 60, 80, 80)), win(main_w, r(0, 0, 900, 900))]
    assert po(infos, "photocraft.exe", ours, main_w) == 10                  # several: below the lowest

    class F:
        placed = []

        def toplevel(self, root):
            return ours

        def windows(self, everything=False):
            return [dict(win(ours, r(0, 0, 100, 100), "py.exe"), title="bridge"), win(9, r(50, 50, 200, 200)),
                    dict(win(main_w, r(0, 0, 900, 900)), title="PhotoCraft", owner=0, exstyle=0, area=810000)]

        def place_below(self, h, above):
            self.placed.append((h, above))
    f = F()
    assert winlink.yield_to_popups(object(), f) is True and f.placed == [(ours, 9)]


def activate_test():
    """The Layout window becomes the active window of Windows on a click (window test 1.12.: after a run no window was in
    front and every key went nowhere)."""
    class A:
        def __init__(self, fg, allow=True):
            self.fg, self.allow, self.asked = fg, allow, []

        def wrapper_of(self, win):
            return 55

        def foreground(self):
            return self.fg

        def set_foreground(self, h):
            self.asked.append(h)
            if self.allow:
                self.fg = h
            return self.allow
    a = A(0)
    assert winlink.activate(object(), api=a) == "ok" and a.asked == [55] and a.fg == 55
    assert winlink.activate(object(), api=a) == "already" and a.asked == [55]
    assert winlink.activate(object(), api=A(0, allow=False)) == "refused"



def real_window_test():
    """On Windows a real frameless window above the plugin can become the active window (style WS_POPUP, not WS_CHILD)."""
    if not winlink.available():
        return
    import ctypes
    import tkinter as tk
    from pccomfy.gui_common import stay_above
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    try:
        root.overrideredirect(True)
        root.attributes("-alpha", 0.0)
        t = tk.Toplevel(root)
        t.overrideredirect(True)
        t.attributes("-alpha", 0.0)
        stay_above(t, root)
        root.update()
        api = winlink.Win32Api()
        h = api.wrapper_of(t)
        style = ctypes.windll.user32.GetWindowLongW(h, -16) & 0xFFFFFFFF
        assert not style & 0x40000000, hex(style)                            # no WS_CHILD
        assert api.owner_of(h) == api.wrapper_of(root)
    finally:
        root.destroy()


def main():
    winlink.exe_name = lambda: "photocraft.exe"     # the fakes are Windows windows; on Linux the name is "photocraft" (15.11.)
    popup_test()
    activate_test()
    real_window_test()
    pick = winlink.pick_window
    pc = r"C:\Program Files\PhotoCraft\PhotoCraft.exe"
    assert pick([w(1, pc), w(2, r"C:\x\other.exe", area=999)], "photocraft.exe") == 1
    assert pick([w(1, pc, area=10), w(2, pc, area=500)], "photocraft.exe") == 2          # largest wins
    assert pick([w(1, pc, visible=False)], "photocraft.exe") is None
    assert pick([w(1, pc, owner=5)], "photocraft.exe") is None                           # owned = not the main window
    assert pick([w(1, pc, title="")], "photocraft.exe") is None
    assert pick([w(1, pc, exstyle=winlink.WS_EX_TOOLWINDOW)], "photocraft.exe") is None
    assert pick([w(1, "PHOTOCRAFT.EXE")], "photocraft.exe") == 1                         # case-insensitive
    assert pick([], "photocraft.exe") is None

    f = Fake([w(42, pc)])
    assert winlink.link(object(), f) is True and f.calls == [(777, 42)]
    assert winlink.link(object(), f) is True and f.calls == [(777, 42)]   # already tied: nothing is set again
    f.owners[777] = 5                                                      # lost (Tk rebuilt its window): tied again
    assert winlink.link(object(), f) is True and f.calls[-1] == (777, 42)
    f = Fake([w(42, pc)])
    f.ready = False                                                        # Tk's window not there yet: later
    assert winlink.link(object(), f) is False and f.calls == []
    f = Fake([w(1, "other.exe")])
    assert winlink.link(object(), f) is False and f.calls == []                          # not found -> free window
    f = Fake([w(42, pc)])
    winlink.unlink(object(), f)
    assert f.calls == [(777, 0)]

    # a small window (batch, dry run, queue) is owned by the plugin window and brought up: above the plugin, never under it
    f = Fake([w(42, pc)])
    f.wrapper_of = lambda widget: 888
    f.placed = []
    f.place_below = lambda h, above: f.placed.append((h, above))
    # owned, then sorted: the small window below the plugin, then the plugin below it (HWND_TOP is refused in the background)
    assert winlink.own(object(), object(), f) is True and f.calls == [(888, 777)] and f.placed == [(888, 777), (777, 888)]
    assert winlink.own(object(), object(), f) is True and f.calls == [(888, 777)] and len(f.placed) == 4   # owned: only sorted
    # the window opened last is in front (user 13.11.): an open queue goes under the new window, the plugin under both
    new, queue = object(), object()
    f.wrapper_of = lambda widget: 888 if widget is new else 555
    f.placed = []
    assert winlink.own(new, object(), f, others=[queue]) is True
    assert f.placed == [(888, 777), (555, 888), (777, 555)], f.placed
    f.wrapper_of = lambda widget: 0                                        # not created yet
    assert winlink.own(object(), object(), f) is False
    f.ready, f.wrapper_of = False, (lambda widget: 888)                     # the plugin's window not there yet
    assert winlink.own(object(), object(), f) is False
    
# menus: a click in the menu bar hides the bridge window while it overlaps the menu area; the next click elsewhere,
# Escape, or leaving PhotoCraft brings it back
owner, win = (0, 0, 1600, 900), (60, 150, 500, 800)
st = {}
st = winlink.menu_step(st, (300, 20), False, False, owner, win)           # hovering: nothing
assert not st["hidden"]
st = winlink.menu_step(st, (300, 20), True, False, owner, win)            # click on a menu
assert st["hidden"]
st = winlink.menu_step(st, (300, 120), False, False, owner, win)          # moving over the open menu
assert st["hidden"]
st = winlink.menu_step(st, (300, 120), True, False, owner, win)           # click on a menu item
assert st["hidden"] is False
st = winlink.menu_step({}, (300, 20), True, False, owner, win)
st = winlink.menu_step(st, (300, 400), False, True, owner, win)           # Escape
assert st["hidden"] is False
st = winlink.menu_step({}, (300, 20), True, False, owner, win)
st = winlink.menu_step(st, (1900, 400), False, False, owner, win)         # pointer left PhotoCraft
assert st["hidden"] is False
far = (60, 800, 500, 880)                                                  # a window below the menu area is left alone
assert not winlink.menu_step({}, (300, 20), True, False, owner, far)["hidden"]
st = winlink.menu_step({"hidden": True, "l": True}, (300, 20), True, False, owner, win)   # button held: no new click
assert st["hidden"]
up = (60, 0, 500, 650)                                                      # the bridge window lies over the menu bar:
assert not winlink.menu_step({}, (300, 20), True, False, owner, up)["hidden"]   # a click on its own title bar is no menu click
assert winlink.menu_step({}, (700, 20), True, False, owner, up)["hidden"]       # a click in the menu bar beside it still is
# the small windows count too (window test 2.12.: "queue, cut out, und layout bleiben noch vor PhotoCraftmenüs"): the
# plugin far down, the queue over the menu area: a menu click hides them all; a click on the queue's title is no menu click
queue = (900, 0, 1200, 400)
assert winlink.menu_step({}, (300, 20), True, False, owner, [far, queue])["hidden"]
assert not winlink.menu_step({}, (300, 20), True, False, owner, [far, (900, 820, 1200, 880)])["hidden"]
assert not winlink.menu_step({}, (1000, 20), True, False, owner, [far, queue])["hidden"]

# start position: first start top right inside PhotoCraft under the menu bar; a saved place in the menu bar moves down
assert winlink.first_position((0, 0, 1600, 900), 380) == (16, winlink.MENU_BAND + 16)
assert winlink.first_position((100, 50, 1700, 950), 570, 1.5) == (100 + 24, 50 + round(winlink.MENU_BAND * 1.5) + 24)
assert winlink.below_menu_bar((40, 10), 380, (0, 0, 1600, 900)) == (40, winlink.MENU_BAND + 16)
assert winlink.below_menu_bar((40, 300), 380, (0, 0, 1600, 900)) == (40, 300)          # below the band: stays
assert winlink.below_menu_bar((1700, 10), 380, (0, 0, 1600, 900)) == (1700, 10)        # beside PhotoCraft: stays
print("ALL OK (menu guard)")


# 64-bit Windows exports SetWindowLongPtrW, 32-bit Windows only SetWindowLongW (user fix 3.11., PhotoCraft has x86 builds)
import ctypes  # noqa: E402
from types import SimpleNamespace  # noqa: E402

wt = SimpleNamespace(HWND=object())
f64, f32 = SimpleNamespace(), SimpleNamespace()
user64 = SimpleNamespace(SetWindowLongPtrW=f64, SetWindowLongW=SimpleNamespace())
assert winlink.set_long_function(user64, ctypes, wt) is f64 and f64.restype is ctypes.c_void_p
user32bit = SimpleNamespace(SetWindowLongW=f32)                                # no SetWindowLongPtrW at all
assert winlink.set_long_function(user32bit, ctypes, wt) is f32
assert f32.restype is ctypes.c_long and f32.argtypes[2] is ctypes.c_long

# the menu guard waits while PhotoCraft is minimised (user 29.11.: PhotoCraft's own minimise button lies in the menu band;
# the guard hid PxC on that click and showed it again 70 ms later over the desktop, because the pointer was no longer
# "in PhotoCraft")
class GuardFake:
    def __init__(self):
        self.cur, self.button, self.minimised, self.shown = (2000, 10), False, False, []

    def toplevel(self, root):
        return 7

    def owner_of(self, h):
        return 1

    def rect(self, h):
        return (0, 0, 2200, 1200) if h == 1 else (100, 190, 440, 430)

    def cursor(self):
        return self.cur

    def key_down(self, vk):
        return self.button if vk == 0x01 else False

    def state_of(self, h):
        return True, self.minimised

    def show(self, h, visible):
        self.shown.append(visible)


g = GuardFake()
st = winlink.guard_menus(object(), {}, 1.0, api=g)
g.button = True                                                     # click on PhotoCraft's minimise button (top right)
st = winlink.guard_menus(object(), st, 1.0, api=g)
assert st["hidden"] and g.shown == [False] and st["min"] is False
g.button, g.minimised, g.cur = False, True, (2000, 1300)            # PhotoCraft minimised, pointer over the taskbar
for _ in range(3):
    st = winlink.guard_menus(object(), st, 1.0, api=g)
assert st["hidden"] and g.shown == [False], f"PxC shown while PhotoCraft is minimised: {g.shown}"
assert st["min"] is True          # the window takes its small windows away now (2.12.), not on the guard's own hiding
g.minimised = False                                                 # restored from the taskbar: the rule runs on
st = winlink.guard_menus(object(), st, 1.0, api=g)
assert not st["hidden"] and g.shown == [False, True] and st["min"] is False
# guard_menus reads the rectangles of the open small windows (visible ones only)
g2 = GuardFake()
g2.cur = (300, 10)
g2.toplevel = lambda w: {"root": 7, "q": 9}.get(w if isinstance(w, str) else "root", 0)
g2.rect = lambda h: {1: (0, 0, 2200, 1200), 7: (100, 900, 440, 1100), 9: (1500, 100, 1800, 500)}[h]
st = winlink.guard_menus("root", {}, 1.0, api=g2, small=["q"])
g2.button = True
st = winlink.guard_menus("root", st, 1.0, api=g2, small=["q"])
assert st["hidden"] and g2.shown == [False], "a menu click with only the queue over the menu kept PxC"
# G8 (2.12.): PhotoCraft's window turns invisible while it closes: PxC hides at once ("gone"), not after the watchdog's
# second miss (about 3 s); it comes back if the window shows again
g3 = GuardFake()
g3.vis = True
g3.state_of = lambda h: (g3.vis if h == 1 else True, False)
st = winlink.guard_menus(object(), {}, 1.0, api=g3)
assert not st.get("gone") and g3.shown == []
g3.vis = False
st = winlink.guard_menus(object(), st, 1.0, api=g3)
st = winlink.guard_menus(object(), st, 1.0, api=g3)
assert st["gone"] and g3.shown == [False], g3.shown
g3.vis = True
st = winlink.guard_menus(object(), st, 1.0, api=g3)
assert not st.get("gone") and g3.shown == [False, True], g3.shown
print("winlink ok")


if __name__ == "__main__":
    main()
