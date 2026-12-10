# tags: comfy, release
"""Issue pxc #9 (1.12.): "The job finished without output images" on every run of one user. ComfyUI sends
"execution_success" before it writes the run into /history (execution.py, then main.py task_done; with
--disable-smart-memory it unloads all models in between), so the one /history read right after the message came back
empty. ComfyUI.wait now asks again until the run is there, and gives up after HISTORY_SETTLE_S.

    python tests/test_issue9_history_settle.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from pccomfy import comfy  # noqa: E402

DONE = {"status": {"completed": True, "status_str": "success"},
        "outputs": {"187": {"images": [{"filename": "ComfyUI_temp_x_00001_.png", "subfolder": "", "type": "temp"}]}}}


class FakeWS:
    def __init__(self, msgs):
        self.msgs = list(msgs)

    def recv(self):
        return self.msgs.pop(0)


def success_ws():
    return FakeWS([json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}})])


def client(answers):
    """A ComfyUI whose /history gives the answers in turn (the last one again and again)."""
    c = comfy.ComfyUI("http://127.0.0.1:1")
    logged = []
    c._log = lambda event, **k: logged.append(event)
    asked = []

    def history(pid):
        asked.append(pid)
        return answers[min(len(asked), len(answers)) - 1]
    c.history = history
    return c, asked, logged


def check_late_history():
    """Empty three times (ComfyUI still unloading), then written: wait() returns the written run."""
    c, asked, logged = client([None, {}, {}, DONE])
    h = c.wait("p", ws=success_ws())
    assert h == DONE, h
    assert len(asked) == 4, asked
    assert "history_late" in logged, logged


def check_at_once():
    """Written at once (the usual case): one read, no wait."""
    c, asked, logged = client([DONE])
    assert c.wait("p", ws=success_ws()) == DONE
    assert len(asked) == 1 and "history_late" not in logged, (asked, logged)


def check_error_after_wait():
    """A run that ended in an error and is written late still reports the error."""
    err = {"status": {"completed": False, "status_str": "error",
                      "messages": [["execution_error", {"exception_message": "boom"}]]}}
    c, asked, _ = client([{}, err])
    try:
        c.wait("p", ws=success_ws())
        raise AssertionError("an error run must raise")
    except comfy.ComfyError as e:
        assert "boom" in str(e), e


def check_gives_up():
    """Never written: wait() stops after HISTORY_SETTLE_S worth of tries and gives an empty entry (no hang)."""
    c, asked, logged = client([{}])
    h = c.wait("p", ws=success_ws())
    assert h == {}, h
    assert len(asked) == round(comfy.HISTORY_SETTLE_S / comfy.HISTORY_SETTLE_POLL_S), len(asked)
    assert "history_missing" in logged, logged


def main():
    comfy.HISTORY_SETTLE_POLL_S = 0.001          # the waits of the test; the tries stay as in the plugin
    real_s = comfy.HISTORY_SETTLE_S
    check_late_history()
    check_at_once()
    check_error_after_wait()
    comfy.HISTORY_SETTLE_S = 0.2                  # 200 tries of 1 ms
    check_gives_up()
    comfy.HISTORY_SETTLE_S = real_s
    print("ALL OK (issue #9: wait() asks /history again until the run is written)")


if __name__ == "__main__":
    main()
