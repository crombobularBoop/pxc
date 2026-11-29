# tags: queue
"""↻ in the queue window (user 28.11.): every variant of a direct ×n that was cancelled or failed gets its own ↻ (a plan
job, any function), also a ×1 of a function that can't wait in the queue; ↻ ends when this window starts its next run
(Generate, Add to queue, a batch), not with ↻ itself nor with the queued variants of the same click; a click checks that
the run's document is still open at its size. The window's mixins on a stub, a fake runner and bridge (no Tk, no
PhotoCraft, no ComfyUI).

    python tests/test_retry_window.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from pccomfy import jobqueue  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
from pccomfy.gui_queuewin import QueueWinMixin  # noqa: E402
from pccomfy.gui_run import RunMixin  # noqa: E402
from pccomfy.workflows import GenParams  # noqa: E402


class Runner:
    def __init__(self):
        self.specs, self.forgot, self.retried, self.open = [], 0, [], {("scene.png", (200, 120))}

    def forget_plans(self):
        self.forgot += 1
        return 0

    def start_batch(self, spec):
        self.specs.append(spec)
        return f"b{len(self.specs)}"

    def jobs(self):
        return []

    def retry(self, jid):
        self.retried.append(jid)
        return True

    def _find_open(self, name, index, size):
        return 0 if (name, tuple(size)) in self.open else None


class PC:
    def connect(self):
        return self

    def session(self):
        return {"active": 0, "documents": [{"index": 0, "name": "scene.png"}]}

    def activate(self, i):
        pass


class Bridge:
    def __init__(self):
        self.pc, self.comfy, self.seq_rows, self.last_plan = PC(), None, [], None


class Win(RunMixin, QueueWinMixin):
    def __init__(self):
        self.runner, self.bridge = Runner(), Bridge()
        self.messages, self.state = [], {}
        self._q_entries = []

    def _status(self, msg, error=False):
        self.messages.append((msg, error))

    def _batch_sync(self):
        pass

    def _queue_dirty(self):
        self.dirty = getattr(self, "dirty", 0) + 1


def plan(mode="inpaint", n=3):
    req = Request(mode=mode, params=GenParams(prompt="x", seed=100), variants=1)
    return {"req": req, "p": req.params, "job": object(), "doc": "scene.png", "size": (200, 120), "first_seed": 100, "n": n,
            "written": ""}


def end_run(w, text, seq_status=None, mode="inpaint", keep=None):
    """A direct run of the window starts and ends (what gui_run.generate and the "done" event do)."""
    w._new_own_run()
    w._run_epoch = w._retry_epoch
    w._run_fn = w._run_fn_base = "Fill Selection · Qwen Image 2.1"
    w._run_doc, w._run_t0, w._run_single = "scene.png", time.time(), True
    w._run_retry = keep
    w.bridge.last_plan = plan(mode, len(seq_status or [1]))
    if seq_status:
        w._run_seq = len(seq_status)
        w.bridge.seq_rows = [{"status": s, "t0": 1.0, "t1": 2.0} for s in seq_status]
    else:
        w._run_seq = 0
    w._queue_note_own_done(text)


def rows(w):
    return {d["id"]: d for d in w._q_own_done}


def main():
    w = Win()
    # Fill ×3, variant 2 cancelled: rows 1/3, 2/3, 3/3; only 2/3 has ↻, from the plan with k = 1
    end_run(w, "Done", ["done", "cancelled", "done"])
    r = w._q_own_done
    assert [bool(d["retry"]) for d in r] == [False, True, False], r
    assert r[1]["retry"]["k"] == 1 and r[1]["retry"]["plan"]["doc"] == "scene.png"
    assert r[1]["retry"]["label"] == "Fill Selection · Qwen Image 2.1" and r[1]["retry"]["model"] == "Qwen Image 2.1"
    assert w._row_actions("o:" + str(r[1]["id"])) == {"x": "retry"}
    # ↻ puts one plan job into the queue; it does not end ↻ of the others of the same run
    forgot = w.runner.forgot
    assert w._own_retry(r[1]) is True
    spec = w.runner.specs[-1]
    assert spec.plan is not None and spec.plan_k == 1 and spec.kind == jobqueue.K_GENERATE, spec
    assert w.runner.forgot == forgot, "↻ is not a new run"
    assert w._batch_epoch[spec_bid(w)] == r[1]["epoch"]
    # ×1 of a function that can't wait in the queue (Fill), cancelled: ↻ from the plan
    end_run(w, "Cancelled.")
    d = w._q_own_done[-1]
    assert d["retry"] and d["retry"]["k"] == 0 and d["retry"]["plan"] is not None, d
    # ↻ ends with the next run of this window: the rows before keep no ↻
    old = d
    end_run(w, "Done")
    assert w._row_actions("o:" + str(old["id"])) == {}, "↻ only until the next run"
    assert w._own_retry(old) is False
    # a queued Generate (Add to queue) and a batch count as a new run; their own ↻ stays until the next one
    w._mark_epoch("bq")
    job = {"id": "j1", "batch_id": "bq", "status": jobqueue.CANCELLED, "error": "", "source": {"name": "scene.png", "size": [200, 120]}}
    w._q_jobs = {"j1": job}
    assert w._job_retry_alive(job)
    w._new_own_run()
    assert not w._job_retry_alive(job), "a new run ends ↻ of the queued Generate before"
    assert w._job_retry_alive({"batch_id": "menu-batch"}), "a batch of the ⋯ menu keeps its ↻"
    # the document changed: ↻ says why and goes
    end_run(w, "Cancelled.")
    d = w._q_own_done[-1]
    w.runner.open = set()
    n = len(w.runner.specs)
    assert w._own_retry(d) is False and len(w.runner.specs) == n and d["retry"] is None
    assert w.messages[-1] == (jobqueue.PLAN_CHANGED, True)
    # Text to image keeps its own ↻ (the document in front), no plan
    end_run(w, "Cancelled.", mode="txt2img")
    assert w._q_own_done[-1]["retry"] is None, "Text to image without its keep: no plan ↻"
    # a comparison series: no ↻
    w._new_own_run()
    w._run_epoch, w._run_single = w._retry_epoch, False
    w._run_fn = w._run_fn_base = "Fill Selection · Qwen Image 2.1"
    w._run_doc, w._run_t0, w._run_retry, w._run_seq = "scene.png", time.time(), None, 0
    w.bridge.last_plan = plan()
    w._queue_note_own_done("Cancelled.")
    assert w._q_own_done[-1]["retry"] is None
    # F3 (window test 28.11.: "kreispfeil ist noch da"): the window drew ↻ from the unfiltered actions, so an expired ↻
    # stayed visible (a click did nothing); it draws what a click does, and a new run redraws the open window at once
    import inspect
    fill = inspect.getsource(QueueWinMixin._queue_fill)
    assert "glyphs(self._job_actions(" not in fill and "glyphs(self._own_actions(" not in fill, "draw with _row_actions"
    assert 'glyphs(self._row_actions("j:"' in fill and 'glyphs(self._row_actions("o:"' in fill
    before = getattr(w, "dirty", 0)
    w._new_own_run()
    assert w.dirty == before + 1, "a new run redraws the queue window"
    print("test_retry_window: ok")


def spec_bid(w):
    return f"b{len(w.runner.specs)}"


if __name__ == "__main__":
    main()
