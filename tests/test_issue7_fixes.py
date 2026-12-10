# tags: photocraft, comfy, release
"""The code review in issue pxc #7 (30.11.): the points that were real, each pinned here.

1. Bridge._wait_file: a file PhotoCraft never wrote gives a clear BridgeError, a file still being written is read again.
2. PhotoCraft.call after a lost connection: a request that changes the document is sent again only when it never left,
   read-only ones (and saving the same file) are repeated as before. A connection PhotoCraft already closed (quiet
   during a long run, Fibo Upscale 30.11.) is renewed before sending, so the request goes out once and works.
3. ComfyUI.wait with a working websocket asks /history at the first quiet second and then only every few seconds,
   not on every heartbeat.
4. launcher.create_shortcut: PowerShell without error but without output gives a LaunchError, not an IndexError.
5. comfydir.extra_model_dirs: a "#" inside a path stays part of it; "# ..." after a space is still a comment.

    python tests/test_issue7_fixes.py
"""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pccomfy import testguard  # noqa: E402

testguard.isolate_home()
from PIL import Image  # noqa: E402

import websocket  # noqa: E402

import subprocess  # noqa: E402

from pccomfy import comfy, comfydir, launcher, photocraft  # noqa: E402
from pccomfy.bridge import Bridge, BridgeError  # noqa: E402


def check_wait_file(tmp: Path):
    missing = tmp / "never.png"
    t0 = time.monotonic()
    try:
        Bridge._wait_file(None, missing, timeout=0.3)
        raise AssertionError("a missing file must raise")
    except BridgeError as e:
        assert "did not save" in str(e), e
    assert time.monotonic() - t0 < 2

    good = tmp / "good.png"
    Image.new("RGB", (8, 8), "red").save(good)
    assert Bridge._wait_file(None, good, timeout=1).size == (8, 8)

    # half written at first, complete a moment later: the second try reads it
    late = tmp / "late.png"
    Image.new("RGB", (64, 64), "blue").save(late)
    data = late.read_bytes()
    late.write_bytes(data[: len(data) // 3])
    threading.Timer(0.2, lambda: late.write_bytes(data)).start()
    assert Bridge._wait_file(None, late, timeout=1).size == (64, 64)

    broken = tmp / "broken.png"
    broken.write_bytes(b"not a picture")
    try:
        Bridge._wait_file(None, broken, timeout=1)
        raise AssertionError("an unreadable file must raise")
    except BridgeError as e:
        assert "cannot be read" in str(e), e


class FlakyPC(photocraft.PhotoCraft):
    """The first request fails with `first_error`, the next ones answer ok; counts what was sent."""

    def __init__(self, first_error):
        super().__init__()
        self.first_error, self.sent, self.connects = first_error, [], 0

    def _connect(self):
        self.connects += 1
        return self

    def _roundtrip(self, method, params, req_id=None):
        self.sent.append((method, (params or {}).get("command")))
        if len(self.sent) == 1 and self.first_error is not None:
            raise self.first_error
        return {"ok": True, "result": {"done": True}}


def check_photocraft_retry():
    lost = photocraft._Closed("PhotoCraft closed the connection.")
    # a changing command whose reply was lost: not sent a second time
    pc = FlakyPC(lost)
    try:
        pc.execute("layer.new.layer", {"name": "x"})
        raise AssertionError("a changing command must not be repeated")
    except photocraft.PhotoCraftError as e:
        assert "not sent again" in str(e), e
    assert pc.sent == [("engine.execute", "layer.new.layer")], pc.sent
    # the same with a reset from the socket (an OSError while reading the reply)
    pc = FlakyPC(ConnectionResetError(10054, "reset"))
    try:
        pc.call("app.open", {"path": "a.png"})
        raise AssertionError("app.open must not be repeated")
    except photocraft.PhotoCraftError:
        pass
    assert len(pc.sent) == 1
    # never sent: repeated, also for a changing command
    pc = FlakyPC(photocraft._NotSent("could not send"))
    assert pc.execute("layer.new.layer", {"name": "x"}) == {"done": True}
    assert len(pc.sent) == 2
    # read-only and saving: repeated after a lost reply, as before (PhotoCraft restarted)
    for method, params in (("ui.inspect", None), ("app.save", {"path": "a.png"}),
                           ("engine.execute", {"command": "document.inspect"}),
                           ("engine.execute", {"command": "session.inspect"}),
                           ("engine.execute", {"command": "updates.status"})):
        pc = FlakyPC(lost)
        assert pc.call(method, params) == {"done": True}, method
        assert len(pc.sent) == 2, (method, pc.sent)
    assert not photocraft.safe_to_repeat("engine.execute", {"command": "edit.fill"})
    assert not photocraft.safe_to_repeat("ui.dialog.confirm", {})

    # _roundtrip: a send that fails is _NotSent, a timeout is not (the request may be running)
    class Sock:
        def __init__(self, err):
            self.err = err

        def sendall(self, data):
            raise self.err

        def close(self):
            pass
    pc = photocraft.PhotoCraft()
    pc._sock = Sock(ConnectionAbortedError(10053, "aborted"))
    try:
        pc._roundtrip("ui.inspect", None)
        raise AssertionError("must raise")
    except photocraft._NotSent:
        pass
    pc._sock = Sock(TimeoutError("timed out"))
    try:
        pc._roundtrip("ui.inspect", None)
        raise AssertionError("must raise")
    except photocraft._NotSent:
        raise AssertionError("a timeout is not 'not sent'")
    except photocraft.PhotoCraftError as e:
        assert "No reply" in str(e), e


def check_closed_before_send():
    """PhotoCraft closed the quiet connection during a long run (Fibo Upscale, 30.11.): the next request goes out once,
    on a new connection, instead of failing with "not sent again"."""
    import socket
    mine, theirs = socket.socketpair()
    pc = photocraft.PhotoCraft()
    pc._sock = mine
    assert not pc._peer_closed()                  # open and quiet
    theirs.sendall(b'{"id": 99}\n')
    time.sleep(0.05)
    assert not pc._peer_closed()                  # data waiting is not a closed socket, and it stays unread
    assert mine.recv(64).startswith(b'{"id": 99}')
    theirs.close()
    time.sleep(0.05)
    assert pc._peer_closed()

    class Fresh(photocraft.PhotoCraft):
        def __init__(self, sock):
            super().__init__()
            self._sock, self.connects, self.sent = sock, 0, []

        def _connect(self):
            if self._sock is None:
                self.connects += 1
                self._sock = "new"
            return self

        def _peer_closed(self):
            return self._sock == "old-closed"

        def close(self):
            self._sock = None

        def _roundtrip(self, method, params, req_id=None):
            self.sent.append((self._sock, method))
            return {"ok": True, "result": {"done": True}}
    pc = Fresh("old-closed")
    assert pc.call("app.open", {"path": "a.png"}) == {"done": True}
    assert pc.sent == [("new", "app.open")] and pc.connects == 1, pc.sent
    pc = Fresh("old-open")
    pc.call("app.open", {"path": "a.png"})
    assert pc.sent == [("old-open", "app.open")] and pc.connects == 0, pc.sent
    mine.close()


def check_history_polling():
    clock = [0.0]

    class QuietWS:
        """Every recv is a heartbeat timeout of one (fake) second; after `beats` of them the run ends."""
        def __init__(self, beats):
            self.beats = beats

        def recv(self):
            clock[0] += 1.0
            self.beats -= 1
            if self.beats < 0:
                return '{"type": "execution_success", "data": {"prompt_id": "p1"}}'
            raise websocket.WebSocketTimeoutException("quiet")

    c = comfy.ComfyUI.__new__(comfy.ComfyUI)
    asked = []
    c._log = lambda *a, **k: None
    ws = QuietWS(20)
    # empty while the run goes on, written once it is over (wait() asks again until it is there, issue pxc #9)
    c.history = lambda pid: asked.append(clock[0]) or ({"status": {"completed": True}} if ws.beats < 0 else {})
    real = comfy.time.monotonic
    comfy.time.monotonic = lambda: clock[0]
    try:
        c.wait("p1", ws=ws, timeout=1000)
    finally:
        comfy.time.monotonic = real
    during = asked[:-1]                     # the last one is wait()'s own read of the result
    assert during and during[0] == 1.0, asked                   # the first quiet second asks once
    gaps = [b - a for a, b in zip(during, during[1:])]
    assert all(g >= comfy.HISTORY_WS_POLL_S for g in gaps), asked
    assert len(during) <= 1 + 20 / comfy.HISTORY_WS_POLL_S, asked    # 5 instead of 20


def check_shortcut_no_output(tmp: Path):
    real = launcher.subprocess.run
    launcher.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0] if a else [], 0, stdout="  \n", stderr="")
    try:
        launcher.create_shortcut(r"C:\PhotoCraft\PhotoCraft.exe", folder=str(tmp))
        raise AssertionError("no output must raise LaunchError")
    except launcher.LaunchError as e:
        assert "did not name" in str(e), e
    finally:
        launcher.subprocess.run = real


def check_hash_in_model_path(tmp: Path):
    (tmp / "models").mkdir()
    (tmp / "extra_model_paths.yaml").write_text(
        "# my folders\n"
        "mine:   # the second disk\n"
        "    base_path: D:/AI#2/\n"
        "    loras: loras  # LoRAs\n"
        "    vae: |\n"
        "        D:/vae#old\n"
        "        # not a folder\n"
        "        'E:/quoted # path'\n"
        "#other:\n"
        "#    loras: X:/never\n", encoding="utf-8")
    loras = comfydir.extra_model_dirs(tmp / "models", "loras")
    assert loras == [Path("D:/AI#2/") / "loras"], loras
    vae = comfydir.extra_model_dirs(tmp / "models", "vae")
    assert vae == [Path("D:/vae#old"), Path("E:/quoted # path")], vae
    assert comfydir._strip_comment("a: b#c # note") == "a: b#c"
    assert comfydir._strip_comment('a: "x # y" # z') == 'a: "x # y"'
    assert comfydir._strip_comment("#all") == ""


def main():
    with tempfile.TemporaryDirectory() as d:
        check_wait_file(Path(d))
        check_shortcut_no_output(Path(d))
        check_hash_in_model_path(Path(d))
    check_photocraft_retry()
    check_closed_before_send()
    check_history_polling()
    print("ALL OK (issue 7 fixes)")


if __name__ == "__main__":
    main()
