"""Client for PhotoCraft's control channel (JSON lines over TCP).

PhotoCraft started with `--control <port>` listens on 127.0.0.1:<port>. The first frame must be
`auth` with the token, then every request is one JSON line:
    {"id": 1, "method": "engine.execute", "params": {"command": "...", "params": {...}}}
and every reply is one line {"id": 1, "ok": true, "result": ...}.

The same class also talks to `photocraft-cli serve --port` (headless, used by the tests):
only the file methods differ (app.open/app.save vs doc.open/doc.save).
"""

from __future__ import annotations

import json
import select
import socket
import threading
from pathlib import Path


MIN_VERSION = "0.23.1"      # the OLDEST PhotoCraft this plugin supports (user 28.11.: "wir setzen künftig 0.23.1 voraus"; 0.20.2 before). Minimum only (user 13.11.): do NOT raise it after a PhotoCraft update; raise it only when the user says so.


def _version_tuple(s) -> tuple | None:
    """"0.20.2" -> (0, 20, 2); None when it does not look like a version (a suffix such as "-beta" is cut off)."""
    parts = str(s or "").strip().lstrip("vV").split("-", 1)[0].split(".")
    try:
        return tuple(int(p) for p in parts) if parts and all(p.isdigit() for p in parts) else None
    except ValueError:
        return None


def version_note(current, minimum: str = MIN_VERSION) -> str | None:
    """A hint only when the running PhotoCraft is older than the minimum; None when equal, newer or unknown (never blocks anything)."""
    cur, low = _version_tuple(current), _version_tuple(minimum)
    if not cur or not low or cur >= low:
        return None
    return f"PhotoCraft {current} is older than {minimum}, the oldest version PxC supports. Updating PhotoCraft is recommended."


# PhotoCraft refuses document commands while the Crop tool extends or crops the canvas and waits for Enter: it answers
# with this text although no dialog is shown, and ui.inspect says tool "Crop" (found 17.11. with PhotoCraft 0.23.1)
MODAL_REFUSAL = "unavailable while a modal dialog is open"
CROP_PENDING = ("PhotoCraft is still cropping or extending the canvas: press Enter to apply it (or Esc to cancel), "
                "then press Generate again.")
MODAL_OPEN = "Close the open dialog in PhotoCraft first, then press Generate again."


class PhotoCraftError(RuntimeError):
    pass


class _Closed(PhotoCraftError):
    pass


class _NotSent(_Closed):
    """The request could not be sent: PhotoCraft never saw it, so sending it again is safe."""


# requests that change nothing (or only write the same file again): repeated after a lost connection. Any other one
# may already have run before the reply was lost; sent twice it would e.g. paste a second layer (issue pxc #7)
SAFE_METHODS = frozenset({"ui.inspect", "session.list", "app.save", "doc.save"})
SAFE_COMMANDS = frozenset({"document.inspect", "session.inspect", "updates.status"})


def safe_to_repeat(method: str, params: dict | None) -> bool:
    if method in SAFE_METHODS:
        return True
    if method == "engine.execute":
        cmd = str((params or {}).get("command") or "")
        return cmd in SAFE_COMMANDS or cmd.endswith(".inspect")
    return False


class PhotoCraft:
    def __init__(self, host: str = "127.0.0.1", port: int = 7878, token: str | None = None,
                 token_file: str | Path | None = None, timeout: float = 90.0, headless: bool = False):
        self.host, self.port, self.timeout, self.headless = host, port, timeout, headless
        self.token = token
        self.token_file = Path(token_file).expanduser() if token_file else None
        self._sock: socket.socket | None = None
        self._buf = b""
        self._next_id = 0
        # one request at a time on the one socket: two threads that asked at once read each other's reply away, and one
        # waited until something else came (window test 23.11. evening: x2 with Text to image started 18 to 30 s late,
        # the run's document name and the queue's snapshot met)
        self._io_lock = threading.RLock()

    # ---------- transport ----------

    def connect(self) -> "PhotoCraft":
        with self._lock():
            return self._connect()

    def _lock(self):
        lock = getattr(self, "_io_lock", None)
        if lock is None:            # a PhotoCraft made without __init__ (tests)
            lock = self._io_lock = threading.RLock()
        return lock

    def _connect(self) -> "PhotoCraft":
        if self._sock:
            return self
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=5)
        except OSError as e:
            raise PhotoCraftError(
                f"Can't connect to PhotoCraft at {self.host}:{self.port} ({e}). "
                "Is PhotoCraft running with --control?") from e
        self._sock.settimeout(self.timeout)
        token = self.token
        if token is None and self.token_file and self.token_file.exists():
            token = self.token_file.read_text().strip()  # read on every connect: PhotoCraft may have renewed it
        if not token:
            self.close()
            raise PhotoCraftError(f"No control-channel token (file {self.token_file}).")
        reply = self._roundtrip("auth", {"token": token}, req_id="auth")
        if not reply.get("ok"):
            self.close()
            raise PhotoCraftError(f"PhotoCraft rejected the token: {reply.get('error')}")
        return self

    def close(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            finally:
                self._sock = None
                self._buf = b""

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    def _peer_closed(self) -> bool:
        """True when PhotoCraft has already closed this socket (it drops a connection that stayed quiet, e.g. during a
        77 s Fibo Upscale run, window test 30.11.). Checked before sending, so the request goes out on a fresh
        connection and only once; without it the send seems to work and the reply is lost (issue pxc #7)."""
        sock = self._sock
        if sock is None:
            return False
        try:
            readable, _, _ = select.select([sock], [], [], 0)
            if not readable:
                return False
            return sock.recv(1, socket.MSG_PEEK) == b""
        except (BlockingIOError, InterruptedError, socket.timeout):
            return False
        except (OSError, ValueError):
            return True

    def _readline(self) -> bytes:
        while b"\n" not in self._buf:
            chunk = self._sock.recv(1 << 16)
            if not chunk:
                raise _Closed("PhotoCraft closed the connection.")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line

    def _roundtrip(self, method: str, params: dict | None, req_id=None) -> dict:
        if req_id is None:
            self._next_id += 1
            req_id = self._next_id
        frame = json.dumps({"id": req_id, "method": method, "params": params or {}}) + "\n"
        try:
            try:
                self._sock.sendall(frame.encode())
            except socket.timeout:
                raise
            except OSError as e:
                raise _NotSent(f"Could not send `{method}` to PhotoCraft ({e}).") from e
            while True:
                reply = json.loads(self._readline())
                if reply.get("id") == req_id:
                    return reply
        except socket.timeout as e:
            self.close()
            raise PhotoCraftError(f"No reply from PhotoCraft to `{method}`.") from e

    def call(self, method: str, params: dict | None = None):
        with self._lock():
            if self._peer_closed():
                self.close()
            self._connect()
            try:
                reply = self._roundtrip(method, params)
            except (OSError, ConnectionError, _Closed) as e:
                # PhotoCraft may have been restarted: reconnect once. The request is sent again only when PhotoCraft
                # cannot have run it yet, or when running it twice does no harm (issue pxc #7)
                self.close()
                if not (isinstance(e, _NotSent) or safe_to_repeat(method, params)):
                    raise PhotoCraftError(
                        f"The connection to PhotoCraft broke off during `{method}`. It is not sent again, so nothing "
                        "happens twice: check the document in PhotoCraft, then press Generate again.") from e
                self._connect()
                reply = self._roundtrip(method, params)
        if not reply.get("ok"):
            raise PhotoCraftError(f"{method}: {reply.get('error')}")
        return reply.get("result")

    def execute(self, command: str, params: dict | None = None):
        try:
            return self.call("engine.execute", {"command": command, "params": params or {}})
        except PhotoCraftError as e:
            if MODAL_REFUSAL in str(e):
                raise PhotoCraftError(self._modal_message()) from None
            raise PhotoCraftError(f"{command}: {e}") from None

    def _modal_message(self) -> str:
        """The clear message for a command PhotoCraft refused because it is in a modal state: CROP_PENDING while the Crop
        tool is active (an extended or cropped canvas waits for Enter, user 17.11., choice A), else MODAL_OPEN."""
        try:
            res = self.call("ui.inspect")
            tool = res.get("tool") if isinstance(res, dict) else None
        except (PhotoCraftError, OSError):
            tool = None
        return CROP_PENDING if str(tool or "").lower() == "crop" else MODAL_OPEN

    # ---------- shared operations (desktop and headless) ----------

    def session(self) -> dict:
        """{"active": index, "documents": [{index, name, width, height, ...}]}"""
        if self.headless:
            return self.call("session.list")
        try:
            return self.call("ui.inspect")["session"]
        except (PhotoCraftError, KeyError, TypeError):
            # newer PhotoCraft builds: the same data as an engine command
            res = self.execute("session.inspect")
            return res.get("session", res) if isinstance(res, dict) else res

    def document(self) -> dict:
        return self.execute("document.inspect")

    def save(self, path: str) -> dict:
        """Save the active document under the automation write root (format from the extension)."""
        return self.call("doc.save" if self.headless else "app.save", {"path": path})

    def open(self, path: str) -> dict:
        """Open a file from the automation read root as a new (active) document."""
        return self.call("doc.open" if self.headless else "app.open", {"path": path})

    def close_active(self) -> None:
        """Close the active document without saving."""
        self.execute("file.close")
        if not self.headless:
            # If the app asks about unsaved changes after all, answer "Don't Save".
            try:
                dialogs = self.call("ui.inspect").get("dialogs", [])
                if any(d.get("id") == "discard" for d in dialogs):
                    self.call("ui.dialog.confirm", {"dialog": "discard", "choice": "dontSave"})
            except PhotoCraftError:
                pass

    def activate(self, index: int) -> None:
        self.execute("document.activate", {"document": index})

    def version(self) -> str | None:
        """The running PhotoCraft's version ("0.20.2"). PhotoCraft 0.24 names it in ui.inspect under "updates" and has no
        command `updates.status` any more: asked for it, 0.24.2 shows "unknown command" in its own window (window test 7.12.,
        G41). So ui.inspect comes first, and `updates.status` (0.23.x and older) is asked only when ui.inspect has no
        "updates" part at all. Headless builds have no ui.inspect: there only `updates.status`. None when nothing says."""
        if not getattr(self, "headless", False):
            try:
                ui = self.call("ui.inspect")
            except (PhotoCraftError, AttributeError, TypeError):
                ui = None
            if isinstance(ui, dict) and "updates" in ui:
                v = (ui.get("updates") or {}).get("currentVersion") if isinstance(ui.get("updates"), dict) else None
                return str(v) if v else None
        try:
            res = self.execute("updates.status")
            v = res.get("currentVersion") if isinstance(res, dict) else None
            return str(v) if v else None
        except PhotoCraftError:
            return None

    def ping(self) -> dict:
        s = self.session()
        return {"documents": len(s.get("documents", [])), "active": s.get("active")}
