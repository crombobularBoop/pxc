"""Minimal ComfyUI API client (standard library + Pillow only).

Endpoints used:
  GET  /system_stats, /object_info/<Node>   – connection check, model/sampler lists
  POST /upload/image                         – upload image and mask (land in input/)
  POST /prompt                               – queue an API-format graph
  WS   /ws?clientId=…                        – progress and live preview frames (optional, needs websocket-client)
  GET  /history/<prompt_id>, /view           – fetch results
  POST /interrupt, /queue                    – cancel
  GET  /queue                                – what ComfyUI is running and has waiting (also other users' jobs)
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import socket
import sys
import struct
import threading
import time
from pathlib import Path
import uuid
import urllib.parse
from typing import Callable

from PIL import Image

from .testguard import is_test_script

try:  # `websocket-client` package (Arch: python-websocket-client) – only for the progress bar
    import websocket  # type: ignore
except Exception:  # pragma: no cover
    websocket = None


LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]", "0.0.0.0")


def real_comfy_blocked(host: str, port: int) -> bool:
    """True when a test script (`python tests/<name>.py`, not a `live_*.py` check) would talk to the ComfyUI of this PC (port 8188).
    A test run did that on 3.11.2026 and ended the listening socket of the user's ComfyUI three times (a client that drops
    in the middle of the connection: WinError 64 in asyncio's accept, ComfyUI alive but nothing listens). Tests use ports of
    their own; PCCOMFY_ALLOW_REAL_COMFY=1 lifts the block."""
    if port != 8188 or host not in LOCAL_HOSTS or os.environ.get("PCCOMFY_ALLOW_REAL_COMFY"):
        return False
    return is_test_script()


class ComfyError(RuntimeError):
    """`transient`: True for a network or server failure (no connection, connection reset, timeout, HTTP 5xx), where the
    same job may work when it is sent again; False for a job ComfyUI refused or that failed in a node (the graph)."""

    def __init__(self, *args, transient: bool = False):
        super().__init__(*args)
        self.transient = transient


class Cancelled(Exception):
    pass


WS_HANDSHAKE_S = 10.0       # the websocket handshake (see ComfyUI.open_events)
HISTORY_POLL_S = 0.5        # without a websocket ComfyUI.wait asks /history this often (tests make it shorter)
HISTORY_WS_POLL_S = 5.0     # with a websocket only this often, as a safety net (issue pxc #7: not every heartbeat)
# ComfyUI sends "execution_success" BEFORE it writes the run into /history (execution.py, then main.py task_done; with
# --disable-smart-memory it unloads every model in between). wait() asks again this often, at most this long, until the
# run is there (issue pxc #9: "finished without output images" on every run, 1.12.)
HISTORY_SETTLE_POLL_S = 0.25
HISTORY_SETTLE_S = 60.0
PREVIEW_IMAGE, PREVIEW_IMAGE_WITH_METADATA = 1, 4      # ComfyUI's binary websocket events (protocol.py BinaryEventTypes)


def preview_image(data: bytes, prompt_id: str | None = None) -> Image.Image | None:
    """A live preview frame from a binary websocket message: event 1 = image type (1 JPEG, 2 PNG) + image; event 4 =
    length + JSON metadata (with the prompt id) + image. None for anything else or a frame of another prompt."""
    try:
        if len(data) < 8:
            return None
        event, head = struct.unpack(">II", data[:8])
        if event == PREVIEW_IMAGE:
            body = data[8:]
        elif event == PREVIEW_IMAGE_WITH_METADATA:
            meta = json.loads(data[8:8 + head].decode("utf-8"))
            if prompt_id and meta.get("prompt_id") not in (None, prompt_id):
                return None
            body = data[8 + head:]
        else:
            return None
        im = Image.open(io.BytesIO(body))
        im.load()
        return im.convert("RGB")
    except Exception:
        return None


class NodeProbe:
    """Which node classes ComfyUI has, asked one class at a time (GET /object_info/<class>, an empty answer = not installed) and
    remembered. ``cls in probe`` works like a set. A class that cannot be asked counts as installed: no false alarm."""

    def __init__(self, comfy, classes=()):
        self._comfy, self._known = comfy, {}
        for c in classes:
            c in self

    def __contains__(self, cls) -> bool:
        if cls not in self._known:
            try:
                self._known[cls] = bool(self._comfy.object_info(cls))
            except (ComfyError, ValueError, AttributeError, TypeError):
                self._known[cls] = True
        return self._known[cls]


class ComfyUI:
    def __init__(self, url: str = "http://127.0.0.1:8188", timeout: float = 30.0):
        self.timeout = timeout
        self._local = threading.local()
        self._gen = 0                  # grows with every new address: an open connection of an older one is dropped
        self._set_target(url)
        self._cache: dict = {}
        self._cache_lock = threading.RLock()       # held only for the dict and the address, never across a network request
        self._fetch_lock = threading.Lock()        # one reader of a cached list at a time; a new one per address (set_url)
        self.client_id = uuid.uuid4().hex
        self.upload_hashes: dict[str, str] = {}    # uploaded name -> sha256 of its PNG: the written-prompt key sees the picture, not its name
        self.name_fixer: Callable[[dict], object] | None = None   # called with every graph before it is queued (see inventory.apply_names)
        self.log_file: Path | None = None    # connection log (set by the Bridge: exchange/comfy-net.log); None = no log
        # the owner's name sent with every job in extra_data["pcc_owner"] (other PCs see whose job it is in /queue); None =
        # nothing extra is sent (what Generate always sent). A job_context() of the calling thread overrides it.
        self.owner: str | None = None
        self.last_prompt_id: str | None = None      # the prompt id of the last job queued (any thread)
        self._job_ctx = threading.local()
        self._run_info = threading.local()       # run_info() of the calling thread: pictures per job, "k/n"

    LOG_MAX_BYTES = 200_000

    def _log(self, event: str, **fields) -> None:
        """One line per connection event (websocket opened / closed / failed, a request that found no ComfyUI, the end of a
        wait) in comfy-net.log: to find out afterwards what the plugin was doing when ComfyUI stopped listening (WinError 64).
        Never raises; the file keeps its last half when it grows past LOG_MAX_BYTES."""
        f = self.log_file
        if f is None:
            return
        try:
            line = time.strftime("%Y-%m-%d %H:%M:%S") + f" [{threading.current_thread().name}] {event}"
            line += "".join(f" {k}={v}" for k, v in fields.items())
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists() and f.stat().st_size > self.LOG_MAX_BYTES:
                keep = f.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]
                f.write_text("\n".join(keep) + "\n", encoding="utf-8")
            with f.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except (OSError, ValueError):
            pass

    # ---------- HTTP ----------

    # Lists that rarely change are read at most once per CACHE_SECONDS (start, "Refresh", opening the settings window and a
    # download each ask for them; fired together they were 16 connections within a second, 30.10.). GETs share one
    # keep-alive connection per thread; a POST gets a connection of its own (a stale one must never send a job twice).
    CACHE_SECONDS = 10.0
    _CACHED = ("/system_stats", "/object_info", "/models/")

    def _set_target(self, url: str) -> None:
        self.url = url.rstrip("/")
        parts = urllib.parse.urlsplit(self.url)
        self._https = parts.scheme == "https"
        self._host, self._port = parts.hostname or "127.0.0.1", parts.port or (443 if self._https else 80)

    def set_url(self, url: str) -> None:
        """Talk to another server from now on (Other settings > ComfyUI address): the lists of the old one are forgotten."""
        with self._cache_lock:          # short: a reader still waiting for the old server keeps its own fetch lock (window
            self._gen += 1              # test E, 11.11.: the switch from a network address back to the local one froze the
            self._set_target(url)       # window for a minute, 2 x 30 s of a request to the old server)
            self._cache.clear()
            self._fetch_lock = threading.Lock()

    def invalidate(self) -> None:
        """Forget the cached lists (a file was just added)."""
        with self._cache_lock:
            self._cache.clear()

    def _new_connection(self) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self._https else http.client.HTTPConnection
        return cls(self._host, self._port, timeout=self.timeout)

    def _connection(self, fresh: bool) -> http.client.HTTPConnection:
        if fresh:
            return self._new_connection()
        conn = getattr(self._local, "conn", None)
        if conn is not None and getattr(self._local, "gen", None) != self._gen:
            conn.close()
            conn = None
        if conn is None:
            conn = self._local.conn = self._new_connection()
            self._local.gen = self._gen
        return conn

    def _request(self, path: str, data: bytes | None = None, headers: dict | None = None, method: str | None = None):
        method = method or ("POST" if data is not None else "GET")
        if real_comfy_blocked(self._host, self._port):
            raise ComfyError("Blocked: a test must not talk to the real ComfyUI on port 8188.")
        fresh = method != "GET"
        for attempt in (0, 1):
            conn = self._connection(fresh)
            reused = not fresh and getattr(conn, "sock", None) is not None
            try:
                conn.request(method, path, body=data, headers=headers or {})
                r = conn.getresponse()
                body, status = r.read(), r.status
                break
            except (http.client.HTTPException, OSError) as e:
                conn.close()
                if not fresh:
                    self._local.conn = None
                if reused and attempt == 0:       # the server closed an idle connection: once more on a new one (GET only)
                    continue
                self._log("http_failed", method=method, path=path.split("?")[0], attempt=attempt, error=repr(e)[:160])
                # never the system's own text (strerror is German on a German Windows): our English wording only
                if isinstance(e, (TimeoutError, socket.timeout)):
                    raise ComfyError(f"ComfyUI at {self.url} does not answer. Is it running? Start it, then click Refresh.",
                                     transient=True) from None
                raise ComfyError(f"ComfyUI is not running at {self.url}. Start it, then click Refresh.", transient=True) from None
            finally:
                if fresh:
                    conn.close()
        if status >= 400:
            raise ComfyError(self._explain(status, body.decode(errors="replace")), transient=status >= 500)
        return body

    def _json(self, path: str, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"} if data else {}
        if data is None and path.startswith(self._CACHED):
            with self._cache_lock:
                fetch, gen = self._fetch_lock, self._gen
            with fetch:                   # one reader at a time per address: a second thread gets the first one's answer
                with self._cache_lock:
                    hit = self._cache.get(path) if gen == self._gen else None
                    if hit is not None and time.monotonic() - hit[0] < self.CACHE_SECONDS:
                        return hit[1]
                raw = self._request(path, None, headers)
                out = json.loads(raw) if raw else None
                with self._cache_lock:
                    if gen == self._gen:      # an answer of the old server is not kept for the new one
                        self._cache[path] = (time.monotonic(), out)
                return out
        raw = self._request(path, data, headers)
        return json.loads(raw) if raw else None

    @staticmethod
    def _explain(code: int, body: str) -> str:
        """Readable message from a graph validation error (400 from /prompt)."""
        try:
            j = json.loads(body)
        except ValueError:
            return f"ComfyUI HTTP {code}: {body[:500]}"
        lines = []
        err = j.get("error")
        if isinstance(err, dict):
            lines.append(err.get("message", ""))
            if err.get("details"):
                lines.append(err["details"])
        for node_id, ne in (j.get("node_errors") or {}).items():
            for e in ne.get("errors", []):
                lines.append(f"node {node_id} ({ne.get('class_type')}): {e.get('message')} – {e.get('details')}")
        return "ComfyUI rejected the job:\n" + "\n".join(x for x in lines if x)

    # ---------- info ----------

    def system_stats(self) -> dict:
        return self._json("/system_stats")

    def vram_gb(self) -> "float | None":
        """Total memory of ComfyUI's first GPU in GiB (/system_stats ``devices[0].vram_total``); None when it does not say."""
        try:
            dev = (self.system_stats().get("devices") or [{}])[0]
            total = float(dev.get("vram_total") or 0)
        except (ComfyError, ValueError, TypeError, AttributeError, IndexError):
            return None
        return total / 1024 ** 3 if total > 0 else None

    def object_info(self, node: str) -> dict:
        return self._json(f"/object_info/{urllib.parse.quote(node)}").get(node, {})

    def _choices(self, node: str, field: str) -> list[str]:
        try:
            spec = self.object_info(node)["input"]["required"][field]
        except (KeyError, ComfyError):
            return []
        # old format: [[...list...], {...}], new: ["COMBO", {"options": [...]}]
        if isinstance(spec[0], list):
            return spec[0]
        if len(spec) > 1 and isinstance(spec[1], dict):
            return spec[1].get("options", [])
        return []

    def checkpoints(self) -> list[str]:
        return self._choices("CheckpointLoaderSimple", "ckpt_name")

    def clips(self) -> list[str]:
        return self._choices("CLIPLoader", "clip_name")

    def loras(self) -> list[str]:
        return self._choices("LoraLoaderModelOnly", "lora_name")

    # ---------- LoRA Manager (optional custom node pack by willmiao, docs/plan/lora-manager.md LM1, 30.11.) ----------

    LM_TRIGGER_PATH = "/api/lm/loras/get-trigger-words"

    def lora_trigger_words(self, name: str) -> list[str]:
        """The trigger words the LoRA Manager keeps for one LoRA (``name`` as ComfyUI lists it, sub-folder and ending allowed);
        [] when there are none, the pack is not installed (404 of the route) or anything fails. Never raises. Kept for the
        session per address; a missing pack is remembered too, so the window asks only once. A failed connection is not
        kept (ComfyUI may come back). Asks with the file name without folder and ending: the pack matches that first."""
        stem = str(name).replace("\\", "/").rsplit("/", 1)[-1]
        stem = stem.rsplit(".", 1)[0] if "." in stem else stem
        if not stem:
            return []
        with self._cache_lock:
            gen = self._gen
            store = self._cache.setdefault(("lm", gen), {})
            if store.get(None) is False or stem in store:      # None: is the pack there at all
                return list(store.get(stem, []))
        try:
            raw = self._request(self.LM_TRIGGER_PATH + "?name=" + urllib.parse.quote(stem), None, {})
            j = json.loads(raw) if raw else {}
        except ComfyError as e:
            if e.transient:
                return []
            missing = "404" in str(e).split(":", 1)[0]      # "ComfyUI HTTP 404: ..." = the route does not exist
            with self._cache_lock:
                if gen == self._gen:
                    s = self._cache.setdefault(("lm", gen), {})
                    if missing:
                        s[None] = False
                    else:
                        s[stem] = []
            return []
        except ValueError:
            j = {}
        words = j.get("trigger_words") if isinstance(j, dict) and j.get("success", True) else None
        out = list(dict.fromkeys(w.strip() for w in (words or []) if isinstance(w, str) and w.strip()))
        with self._cache_lock:
            if gen == self._gen:
                s = self._cache.setdefault(("lm", gen), {})
                s[None], s[stem] = True, out
        return list(out)

    def lora_manager_found(self) -> bool | None:
        """Whether the LoRA Manager answered in this session: True (it answered), False (its route is missing: not
        installed), None (not asked yet, or ComfyUI was not reachable)."""
        with self._cache_lock:
            found = self._cache.get(("lm", self._gen), {}).get(None)
        return found if isinstance(found, bool) else None

    def forget_lora_words(self) -> None:
        """Forget the trigger words kept for this session (after they were edited in the LoRA Manager)."""
        with self._cache_lock:
            self._cache.pop(("lm", self._gen), None)

    def lora_manager_url(self) -> str:
        """The LoRA Manager's own page in the browser (it runs inside ComfyUI's server)."""
        return self.url + "/loras"

    def samplers(self) -> list[str]:
        return self._choices("KSampler", "sampler_name")

    def schedulers(self) -> list[str]:
        return self._choices("KSampler", "scheduler")

    def _folder(self, folder: str) -> list[str]:
        """The files in one of ComfyUI's model folders (GET /models/<folder>); [] when it cannot be read."""
        try:
            j = self._json("/models/" + urllib.parse.quote(folder))
        except (ComfyError, ValueError):
            return []
        return [str(x) for x in j] if isinstance(j, list) else []

    def inventory_raw(self, classes=()) -> dict:
        """Model files per loader kind (unet, clip, vae, lora) and ("nodes") a ``NodeProbe`` that answers "is this node class
        installed?" with one small /object_info/<class> call per class (``classes`` are asked up front); the full /object_info
        is 5 MB and took about 2 s. Raises ComfyError when the server cannot be reached, because the empty lists _choices
        gives then would look like "nothing is installed"."""
        self.system_stats()
        out = {
            # the diffusion models, and the GGUF files of ComfyUI-GGUF's own loader (none when that pack is not installed)
            "unet": list(dict.fromkeys(self._choices("UNETLoader", "unet_name") + self._choices("UnetLoaderGGUF", "unet_name"))),
            "clip": self._choices("CLIPLoader", "clip_name"),
            "vae": self._choices("VAELoader", "vae_name"),
            "lora": self._choices("LoraLoaderModelOnly", "lora_name"),
            "preview": self._folder("vae_approx"),      # the live preview decoders (TAESD) have no loader node
            "bg_removal": self._choices("LoadBackgroundRemovalModel", "bg_removal_name"),
            "upscale_model": self._choices("UpscaleModelLoader", "model_name"),
            "checkpoint": self._choices("CheckpointLoaderSimple", "ckpt_name"),     # SAM 3 for Pick object (25.11.)
        }
        out["nodes"] = NodeProbe(self, classes)
        return out

    # ---------- image I/O ----------

    def upload_image(self, image: Image.Image, name: str) -> str:
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in (("overwrite", "true"), ("type", "input"), ("subfolder", "pccomfy")):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            f"Content-Type: image/png\r\n\r\n".encode() + buf.getvalue() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        raw = self._request("/upload/image", b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        j = json.loads(raw)
        out = f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]
        if len(self.upload_hashes) > 200:
            self.upload_hashes.clear()
        import hashlib
        self.upload_hashes[out] = hashlib.sha256(buf.getvalue()).hexdigest()
        return out

    def view(self, filename: str, subfolder: str = "", type_: str = "output") -> Image.Image:
        q = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": type_})
        return Image.open(io.BytesIO(self._request(f"/view?{q}")))

    # ---------- execution ----------

    OWNER_KEY = "pcc_owner"      # our key in a job's extra_data (ComfyUI keeps unknown keys and shows them in /queue, /history)
    BATCH_KEY = "pcc_batch"      # the batch a job belongs to: other PCs show the jobs of one batch as one group (18.11.)
    IMAGES_KEY = "pcc_images"    # how many pictures one job makes (Generate with variants), shown in every queue window
    VARIANT_KEY = "pcc_variant"  # "k/n": variant k of n that run one after the other (Upscale, Refine), same purpose

    @contextlib.contextmanager
    def run_info(self, images: int = 1, variant: tuple[int, int] | None = None):
        """For the jobs the CALLING THREAD queues inside the block: how many pictures each makes (extra_data["pcc_images"],
        sent from 2 on) and, for variants that run one after the other, variant = (k from 1, n) (extra_data["pcc_variant"]
        = "k/n"). Only sent along with an owner's name. Other threads are not affected."""
        old = getattr(self._run_info, "value", None)
        self._run_info.value = {"images": int(images or 1), "variant": f"{int(variant[0])}/{int(variant[1])}" if variant else ""}
        try:
            yield
        finally:
            self._run_info.value = old

    @contextlib.contextmanager
    def job_context(self, owner: str | None = None, on_queued: Callable[[str, dict], None] | None = None,
                    batch: str | None = None):
        """For the jobs the CALLING THREAD queues inside the block: `owner` goes into extra_data["pcc_owner"] (instead of
        self.owner), `batch` into extra_data["pcc_batch"], and on_queued(prompt_id, graph) is called right after ComfyUI
        accepted each job (the batch queue keeps the prompt id at once, so it can cancel exactly that job and pick its
        result up after a crash). Other threads are not affected."""
        old = getattr(self._job_ctx, "value", None)
        self._job_ctx.value = {"owner": owner, "on_queued": on_queued, "batch": batch}
        try:
            yield
        finally:
            self._job_ctx.value = old

    def free_memory(self) -> None:
        """ComfyUI's /free: unload every model and free the GPU memory (bridge.FREE_BEFORE, Fibo)."""
        self._json("/free", {"unload_models": True, "free_memory": True})

    def queue(self, graph: dict, preview: str | None = None) -> str:
        """preview: ComfyUI's preview method for this prompt only ("taesd" uses the TAESD file of the model when it is in
        models/vae_approx and falls back to the coarse latent2rgb colours; "none"); None = ComfyUI's start setting.
        run_info() of the calling thread adds the number of pictures / the variant (every queue window shows them).
        No `number` is sent (user 21.11.): ComfyUI runs the jobs in the order they come in, so the participants take turns.
        The owner's name (job_context, else self.owner) goes along in extra_data; without one the payload is as it always was."""
        if self.name_fixer is not None:
            self.name_fixer(graph)
        ctx = getattr(self._job_ctx, "value", None) or {}
        owner = ctx.get("owner") or self.owner
        payload = {"prompt": graph, "client_id": self.client_id}
        extra = {}
        if preview:
            extra["preview_method"] = preview
        if owner:
            extra[self.OWNER_KEY] = str(owner)
        if ctx.get("batch"):
            extra[self.BATCH_KEY] = str(ctx["batch"])
        info = getattr(self._run_info, "value", None) or {}
        if owner and info.get("images", 1) > 1:
            extra[self.IMAGES_KEY] = info["images"]
        if owner and info.get("variant"):
            extra[self.VARIANT_KEY] = info["variant"]
        if extra:
            payload["extra_data"] = extra
        j = self._json("/prompt", payload)
        if j.get("node_errors"):
            raise ComfyError(self._explain(400, json.dumps(j)))
        pid = j["prompt_id"]
        self.last_prompt_id = pid
        cb = ctx.get("on_queued")
        if cb is not None:
            cb(pid, graph)
        return pid

    def queue_entries(self) -> list[dict]:
        """ComfyUI's queue (GET /queue): the running job(s) first, then the waiting ones in ComfyUI's order. Each entry:
        {"prompt_id", "number", "client_id", "owner", "batch", "kind", "running", "images", "variant"}; images is
        extra_data["pcc_images"] or 1, variant extra_data["pcc_variant"] ("k/n") or ""; owner is extra_data["pcc_owner"] or "" (a
        job of a plain ComfyUI user), batch is extra_data["pcc_batch"] or "", kind is "batch", "generate" (a PxC job
        without a batch) or "" (not from PxC). Raises ComfyError when ComfyUI cannot be reached."""
        j = self._json("/queue") or {}
        out = []
        for key, running in (("queue_running", True), ("queue_pending", False)):
            items = []
            for item in j.get(key) or []:
                if not isinstance(item, (list, tuple)) or len(item) < 2:
                    continue
                extra = item[3] if len(item) > 3 and isinstance(item[3], dict) else {}
                try:
                    number = float(item[0])
                except (TypeError, ValueError):
                    number = 0.0
                batch = str(extra.get(self.BATCH_KEY) or "")
                kind = "batch" if batch else ("generate" if extra.get(self.OWNER_KEY) else "")
                try:
                    images = max(1, int(extra.get(self.IMAGES_KEY) or 1))
                except (TypeError, ValueError):
                    images = 1
                items.append({"prompt_id": str(item[1]), "number": number, "client_id": str(extra.get("client_id") or ""),
                              "owner": str(extra.get(self.OWNER_KEY) or ""), "batch": batch, "kind": kind,
                              "running": running, "images": images,
                              "variant": str(extra.get(self.VARIANT_KEY) or "")})
            out += sorted(items, key=lambda e: e["number"])
        return out

    def jobs_ahead(self, prompt_id: str | None, entries: list[dict] | None = None) -> int:
        """How many jobs of OTHER clients ComfyUI runs or will run before `prompt_id` (for "N jobs of others ahead of
        you"). 0 when the job is not in the queue (done, or not queued yet) or ComfyUI cannot be asked. `entries`: an
        answer of queue_entries() already at hand."""
        if not prompt_id:
            return 0
        if entries is None:
            try:
                entries = self.queue_entries()
            except (ComfyError, ValueError):
                return 0
        n = 0
        for e in entries:
            if e["prompt_id"] == prompt_id:
                return n
            if e["client_id"] != self.client_id:
                n += 1
        return 0

    def interrupt(self, prompt_id: str | None = None) -> None:
        try:
            if prompt_id:
                self._json("/queue", {"delete": [prompt_id]})
            self._json("/interrupt", {"prompt_id": prompt_id} if prompt_id else {})
        except ComfyError:
            pass

    def history(self, prompt_id: str) -> dict | None:
        return self._json(f"/history/{prompt_id}").get(prompt_id)

    def open_events(self):
        """The websocket for progress and preview frames, or None (no websocket-client, or ComfyUI does not answer). Open it
        BEFORE the job is queued, so no early message is lost. The handshake gets WS_HANDSHAKE_S: a busy ComfyUI (loading a
        model) must not see the client give up in the middle of it, that can kill its listening socket on Windows (WinError 64,
        asyncio accept). Afterwards recv() times out after 1 s: the heartbeat of wait()."""
        if websocket is None or real_comfy_blocked(self._host, self._port):
            return None
        ws = None
        t0 = time.monotonic()
        try:
            ws = websocket.create_connection(self.url.replace("http", "ws", 1) + f"/ws?clientId={self.client_id}",
                                             timeout=WS_HANDSHAKE_S)
            ws.settimeout(1)
            self._log("ws_open", id=id(ws) % 10000, ms=round((time.monotonic() - t0) * 1000))
            return ws
        except Exception as e:
            self._log("ws_open_failed", ms=round((time.monotonic() - t0) * 1000), error=repr(e)[:160])
            self.close_events(ws)
            return None

    def close_events(self, ws) -> None:
        """Closes a websocket, whatever its state; never raises."""
        if ws is None:
            return
        try:
            ws.close()
            self._log("ws_close", id=id(ws) % 10000)
        except Exception as e:
            self._log("ws_close_failed", id=id(ws) % 10000, error=repr(e)[:160])

    def wait(self, prompt_id: str, on_progress: Callable[..., None] | None = None,
             cancelled: Callable[[], bool] | None = None, timeout: float = 1800,
             on_preview: Callable[[Image.Image], None] | None = None, ws=None,
             on_output: Callable[[str, dict], None] | None = None) -> dict:
        """Wait for the job to finish. Progress via websocket when available, else poll /history. on_preview gets each
        live preview frame (a PIL image) the sampler sends. `ws`: a websocket the caller opened before queueing
        (open_events; the caller closes it); without one, wait() opens its own and closes it. on_output(node, output) gets
        the output of every node as soon as it is done (websocket only): what the prompt writer wrote is known even when
        the run is stopped afterwards (user 25.11.)."""
        # on_progress(fraction, message, node=<id of the node ComfyUI is executing, or None>);
        # fraction is -1 when the node reports no progress (e.g. a text model writing the prompt).
        on_progress = on_progress or (lambda f, msg, node=None: None)
        current = None
        cancelled = cancelled or (lambda: False)
        deadline = time.monotonic() + timeout
        own = ws is None
        if own:
            ws = self.open_events()
        t_wait = time.monotonic()
        last_hist = float("-inf")
        self._log("wait_start", prompt=prompt_id[:8], ws="yes" if ws is not None else "no (polling)", own=own)
        try:
            while time.monotonic() < deadline:
                if cancelled():
                    self.interrupt(prompt_id)
                    raise Cancelled()
                if ws is not None:
                    try:
                        msg = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        msg = None
                        on_progress(-1, "", current)  # heartbeat (~1/s): lets the UI show elapsed time
                    except Exception as e:
                        self._log("ws_recv_failed", prompt=prompt_id[:8], error=repr(e)[:160])
                        self.close_events(ws)      # a socket that failed is closed, not dropped
                        ws = None
                        msg = None
                    if isinstance(msg, (bytes, bytearray)):
                        im = preview_image(bytes(msg), prompt_id) if on_preview else None
                        if im is not None:
                            on_preview(im)
                        continue
                    if isinstance(msg, str):
                        m = json.loads(msg)
                        d = m.get("data", {})
                        if d.get("prompt_id") not in (None, prompt_id):
                            continue
                        if m["type"] == "executing" and d.get("node") is not None:
                            current = str(d["node"])
                            on_progress(-1, "", current)
                        elif m["type"] == "progress" and d.get("max"):
                            on_progress(d["value"] / d["max"], f"step {d['value']}/{d['max']}",
                                        str(d.get("node") or current or "") or None)
                        elif m["type"] == "executed" and on_output is not None and d.get("node") is not None:
                            try:
                                on_output(str(d["node"]), d.get("output") or {})
                            except Exception:
                                pass
                        elif m["type"] == "execution_error":
                            raise ComfyError(f"Error in node {d.get('node_type')}: {d.get('exception_message')}")
                        elif m["type"] == "executing" and d.get("node") is None:
                            break
                        elif m["type"] == "execution_success":
                            break
                        continue
                else:
                    time.sleep(HISTORY_POLL_S)
                # with a working websocket /history is only the safety net for a missed end message: asked at the first
                # quiet second, then every few seconds, not on every heartbeat (issue pxc #7)
                if ws is not None and time.monotonic() - last_hist < HISTORY_WS_POLL_S:
                    continue
                last_hist = time.monotonic()
                h = self.history(prompt_id)
                if h and h.get("status", {}).get("completed") is not None and (
                        h["status"].get("completed") or h["status"].get("status_str") == "error"):
                    break
                if ws is None:
                    on_progress(-1, "generating…", current)
            else:
                raise ComfyError("Timed out waiting for ComfyUI.", transient=True)
        finally:
            self._log("wait_end", prompt=prompt_id[:8], secs=round(time.monotonic() - t_wait, 1))
            if own:
                self.close_events(ws)
        h = self._settled_history(prompt_id)
        status = h.get("status", {})
        if status.get("status_str") == "error":
            msgs = [m[1].get("exception_message") for m in status.get("messages", []) if m[0] == "execution_error"]
            raise ComfyError("ComfyUI reported an error: " + ("; ".join(x for x in msgs if x) or "unknown"))
        return h

    def _settled_history(self, prompt_id: str) -> dict:
        """The /history entry of a finished run, asked again until ComfyUI has written it (see HISTORY_SETTLE_S). The
        number of tries bounds the wait, not the clock, so a test with a frozen clock cannot hang here."""
        tries = max(1, round(HISTORY_SETTLE_S / HISTORY_SETTLE_POLL_S))
        for n in range(tries):
            h = self.history(prompt_id) or {}
            if "status" in h or h.get("outputs"):
                if n:
                    self._log("history_late", prompt=prompt_id[:8], tries=n + 1)
                return h
            if n + 1 < tries:
                time.sleep(HISTORY_SETTLE_POLL_S)
        self._log("history_missing", prompt=prompt_id[:8], secs=HISTORY_SETTLE_S)
        return {}

    def output_images(self, hist: dict, node_id: str | None = None) -> list[Image.Image]:
        outputs = hist.get("outputs", {})
        ids = [node_id] if node_id and node_id in outputs else list(outputs)
        images = []
        for nid in ids:
            for im in outputs[nid].get("images", []):
                images.append(self.view(im["filename"], im.get("subfolder", ""), im.get("type", "output")))
            if images:
                break
        if not images:
            raise ComfyError("The job finished without output images (no SaveImage/PreviewImage node?).")
        return images
