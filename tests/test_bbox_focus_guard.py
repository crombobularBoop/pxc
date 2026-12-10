# tags: window, photocraft
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import winlink  # noqa: E402


def main():
    owner = (0, 0, 1600, 900)
    root = (60, 150, 500, 800)
    dialog = (250, 0, 1200, 740)

    state = winlink.menu_step({}, (300, 20), True, False, owner, root, owned_rects=[dialog])
    assert state["hidden"] is False, state
    state = winlink.menu_step({}, (1300, 20), True, False, owner, root, owned_rects=[dialog])
    assert state["hidden"] is True, state
    state = winlink.menu_step({}, (300, 200), True, False, owner, root, owned_rects=[dialog])
    assert state["hidden"] is False, state

    class FakeApi:
        def __init__(self):
            self.shown = []

        def toplevel(self, _root):
            return 100

        def owner_of(self, _hwnd):
            return 200

        def windows(self):
            return [
                {"hwnd": 100, "owner": 200, "visible": True, "rect": root},
                {"hwnd": 300, "owner": 100, "visible": True, "rect": dialog},
            ]

        def cursor(self):
            return (300, 20)

        def key_down(self, vk):
            return vk == 0x01

        def rect(self, hwnd):
            return owner if hwnd == 200 else root

        def show(self, hwnd, visible):
            self.shown.append((hwnd, visible))

    fake = FakeApi()
    guarded = winlink.guard_menus(object(), {}, api=fake)
    assert guarded["hidden"] is False, guarded
    assert fake.shown == [], fake.shown
    print("bbox focus guard: ok")


if __name__ == "__main__":
    main()
