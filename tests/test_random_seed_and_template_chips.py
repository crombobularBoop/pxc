# tags: window
"""Two window details of 9.12. (real Tk):

- the die beside the seed (user 9.12.: "würfel symbol passt"; "das reset icon muss auch erscheinen wenn man per pfeiltasten
  den seed weg von -1 setzt"): shown whenever the seed is not -1, also after the spin arrows; a click sets -1 and hides it;
  tooltip "Random seed (-1)"
- Prompt Templates (G48, user 8.12.): its group chips start at the height of the main window's function and model chips;
  the window's top edge stays level with PxC's

    python tests/test_random_seed_and_template_chips.py
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
import live_style_test as base  # noqa: E402
from pccomfy import gui  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def pump(app, s=0.3):
    end = time.time() + s
    while time.time() < end:
        app.root.update()
        time.sleep(0.02)


def main():
    app = base.make_app("http://127.0.0.1:1")
    app.root.deiconify()
    app.root.geometry("+200+150")
    pump(app)
    b = app.b_random_seed
    check("die hidden at -1", app.v_seed.get() == -1 and not b.winfo_manager())
    app.w_seed.tk.call("ttk::spinbox::Spin", str(app.w_seed), 1)      # the up arrow
    pump(app, 0.1)
    check("die shown after the up arrow", app.v_seed.get() == 0 and b.winfo_manager() == "grid")
    b.invoke()
    pump(app, 0.1)
    check("a click on the die: -1, hidden", app.v_seed.get() == -1 and not b.winfo_manager())
    app.v_seed.set(4711)
    pump(app, 0.1)
    check("die shown for a typed seed, beside the last-seed icon",
          b.winfo_manager() == "grid" and int(b.grid_info()["column"]) == int(app.b_last_seed.grid_info()["column"]) + 1)
    check("tooltip", gui.RANDOM_SEED_TIP == "Random seed (-1)")

    app.v_model.set("flux3")
    app._on_model()
    app.v_mode.set("edit")
    app._on_mode()
    pump(app, 0.6)
    app.b_styles.invoke()
    pump(app, 0.6)
    g = getattr(app, "style_grid", None)
    if g is None or g.top is None:
        check("Prompt Templates opened", False)
    else:
        check("Prompt Templates: top level with PxC", g.top.winfo_rooty() == app.root.winfo_rooty(),
              (g.top.winfo_rooty(), app.root.winfo_rooty()))
        check("Prompt Templates: chips level with the function and model chips",
              abs(g.f_chips.winfo_rooty() - app.b_mode.winfo_rooty()) <= 1, (g.f_chips.winfo_rooty(), app.b_mode.winfo_rooty()))
        # its title level with the titles of Queue and Layout to Image (G55, user 9.12.: "Überall Queue-Höhe")
        t_mid = g.l_title.winfo_rooty() + g.l_title.winfo_height() // 2
        g.close()
        app.open_queue()
        pump(app, 0.8)
        head = app._queue_win._pcc_head
        q_mid = head.winfo_rooty() + head.winfo_height() // 2
        check("Queue opens at PxC's top edge", app._queue_win.winfo_rooty() == app.root.winfo_rooty(),
              (app._queue_win.winfo_rooty(), app.root.winfo_rooty()))
        check("Prompt Templates: title level with the Queue's title", abs(t_mid - q_mid) <= 2, (t_mid, q_mid))
        app._queue_close()
    app.root.destroy()


if __name__ == "__main__":
    main()
    print(f"\n{'ALL OK' if not FAILS else f'{len(FAILS)} FAILED'}")
    sys.exit(1 if FAILS else 0)
