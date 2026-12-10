# tags: queue, comfy, window
"""Closing PxC during a run (user 25.11.: "comfyui rechnet weiter wenn ein lauf läuft, und ich photocraft und pxc
währenddessen schließe"; choice "Ask when closing PxC"): closing by hand asks in a small PxC window (since 26.11., choice A):
"Stop run & close" / "Close & let it finish" / "Keep open"; PhotoCraft gone closes without a question and stops the window's runs. The stop reaches ComfyUI at
once by the prompt id (the worker thread dies with the process), queued Generate clicks are cancelled, a batch of the
⋯ menu at ComfyUI goes on.

    python tests/test_close_during_run.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def bridge_checks():
    from pccomfy import bridge as bridgemod
    calls = []
    b = bridgemod.Bridge.__new__(bridgemod.Bridge)
    import threading
    b._cancel, b._cancel_all = threading.Event(), threading.Event()
    b.comfy = SimpleNamespace(interrupt=lambda pid=None: calls.append(pid))
    b.running_prompt = None
    assert b.stop_at_comfy() is False and calls == []            # nothing at ComfyUI: no bare /interrupt
    assert b._cancel.is_set() and b._cancel_all.is_set()        # the variants that would follow stop too
    b.running_prompt = "p1"
    assert b.stop_at_comfy() is True and calls == ["p1"]        # by its prompt id

    # _wait keeps the prompt id while it waits and drops it afterwards
    seen = []
    b._wait_inner = lambda pid, *a, **k: seen.append(b.running_prompt) or "res"
    assert b._wait("p2", {}, "", 0, 1, "", None) == "res" and seen == ["p2"] and b.running_prompt is None


class Worker:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


def gui_checks():
    import test_gui_presets as t  # noqa: E402  (installs the Tk stub and a temporary PCCOMFY_HOME)
    gui = t.gui
    app = gui.App(t.cfgmod.load())
    stopped, destroyed, asked, cancelled = [], [], [], []
    app.bridge.stop_at_comfy = lambda: stopped.append(1) or True
    app.bridge.cancel = lambda: None
    app.root.destroy = lambda: destroyed.append(1)
    answer = {"v": None}

    sure = {"v": True}

    def ask(run=True):              # the close window opens; the test clicks its button at once
        asked.append(gui.CLOSE_RUN_ASK if run else gui.CLOSE_SURE_ASK)
        app._close_answer(answer["v"] if run else sure["v"])
    app._close_ask = ask
    app._batch_shutdown = lambda: False

    def reset():
        app._closing = False
        stopped.clear(), destroyed.clear(), asked.clear(), cancelled.clear()

    # no run: "Are you sure?" (user 26.11.); Close closes, Keep open does not; nothing at ComfyUI to stop
    app.worker = None
    app._quit()
    assert destroyed and asked == [gui.CLOSE_SURE_ASK]
    reset()
    sure["v"] = None
    app._quit()
    assert asked == [gui.CLOSE_SURE_ASK] and not destroyed and not app._closing
    sure["v"] = True
    # a run of the window: Cancel keeps PxC open
    reset()
    app.worker = Worker(True)
    answer["v"] = None
    app._quit()
    assert asked == [gui.CLOSE_RUN_ASK] and not destroyed and not stopped and not app._closing
    # Yes: stopped at ComfyUI, then closed
    reset()
    answer["v"] = True
    app._quit()
    assert stopped and destroyed
    # No: ComfyUI finishes it, PxC closes
    reset()
    answer["v"] = False
    app._quit()
    assert asked and destroyed and not stopped
    # PhotoCraft is gone: no question, stopped
    reset()
    app._quit(ask=False)
    assert not asked and stopped and destroyed

    # queued Generate clicks (×n, Add to queue) of this window: asked too; Yes cancels them; a ⋯ batch at ComfyUI goes on
    from pccomfy import jobqueue
    batches = {"g1": {"id": "g1", "state": "running", "kind": jobqueue.K_GENERATE},
               "m1": {"id": "m1", "state": "running", "kind": jobqueue.K_BATCH}}
    runner = SimpleNamespace(batches=lambda: list(batches.values()), batch=lambda bid: batches.get(bid),
                             cancel_batch=lambda bid: cancelled.append(bid) or True, running_job={"batch_id": "g1"},
                             shutdown=lambda *a: None, jobs=lambda *a: [],
                             note_ended=lambda *a: noted.append(a) or "j")
    noted = []
    app.runner = runner
    app._batch_mine = {"g1", "m1"}
    reset()
    app.worker = None
    answer["v"] = True
    app._quit()
    assert asked and cancelled == ["g1"] and stopped and destroyed, (asked, cancelled, stopped)
    assert noted == [], noted                   # no direct run: nothing to note
    # only the ⋯ batch is at ComfyUI: no run question ("Are you sure?" only) and no stop (its result is picked up later)
    batches["g1"]["state"] = "done"
    runner.running_job = {"batch_id": "m1"}
    reset()
    app._quit()
    assert asked == [gui.CLOSE_SURE_ASK] and not stopped and not cancelled and destroyed
    reset()
    app._quit(ask=False)                    # PhotoCraft gone: still no stop for the ⋯ batch
    assert not stopped and not cancelled and destroyed
    # PhotoCraft gone during a direct run: it stays in the list as Cancelled (window test 26.11.: "Both as Cancelled")
    reset()
    app.worker = Worker(True)
    app._run_t0, app._run_fn, app._run_doc = 100.0, "Edit · Flux 2", "photo.png"
    app._quit(ask=False)
    assert stopped and destroyed and len(noted) == 1 and noted[0][1:] == ("Edit · Flux 2", "photo.png", 100.0), noted
    assert app._run_t0 is None, "the done event does not add a second row"

    # the close question is open and PhotoCraft is closed (user 1.12.): the question goes first, before the slow stop at
    # ComfyUI, together with the plugin window; the run is stopped and PxC closes as before
    order = []

    class Dlg:
        def __init__(self):
            self.alive = True

        def winfo_exists(self):
            return self.alive

        def destroy(self):
            self.alive = False
            order.append("dialog")
    dlg = Dlg()
    reset()
    app._close_dlg = dlg
    app.root.withdraw = lambda: order.append("hide")
    app.bridge.stop_at_comfy = lambda: order.append("stop") or True
    app._quit(ask=False)
    assert order[:2] == ["dialog", "hide"] and "stop" in order and destroyed, order
    assert not dlg.alive and app._close_dlg is None


def main():
    bridge_checks()
    gui_checks()            # the close window itself (real Tk): test_close_window.py
    print("test_close_during_run: ok")


if __name__ == "__main__":
    main()
