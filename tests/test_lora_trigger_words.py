# tags: comfy
"""LoRA Manager LM1 (docs/plan/lora-manager.md, 30.11.): ComfyUI.lora_trigger_words asks the optional pack's route
GET /api/lm/loras/get-trigger-words?name=<stem> on a small local fake server (never port 8188): the words of a known LoRA,
none for an unknown one, nothing and only one request when the pack is missing, nothing and no exception when ComfyUI is down,
and the words are kept per session and per address.

    python tests/test_lora_trigger_words.py
"""
import http.server
import json
import os
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PCCOMFY_HOME"] = tempfile.mkdtemp(prefix="pccomfy-lm1-")
sys.path.insert(0, str(ROOT))

from pccomfy.comfy import ComfyUI  # noqa: E402

WORDS = {"lora_dmd2": ["dmd2 style", " dmd2 style", "", 7, "sharp"], "film_grain": []}


class Handler(http.server.BaseHTTPRequestHandler):
    with_pack = True
    asked: list = []

    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        name = urllib.parse.parse_qs(parts.query).get("name", [""])[0]
        type(self).asked.append(name)
        if not self.with_pack or parts.path != ComfyUI.LM_TRIGGER_PATH:
            code, body = 404, b"404: Not Found"          # aiohttp's text answer for a route that does not exist
        elif name == "broken":
            code, body = 200, b"not json"
        elif name in WORDS:
            code, body = 200, json.dumps({"success": True, "trigger_words": WORDS[name]}).encode()
        else:
            code, body = 404, json.dumps({"success": False, "error": f"LoRA not found: {name}"}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve(with_pack):
    h = type("H", (Handler,), {"with_pack": with_pack, "asked": []})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, h, f"http://127.0.0.1:{srv.server_address[1]}"


def main():
    srv, h, url = serve(True)
    c = ComfyUI(url, timeout=5)
    assert c.lora_manager_found() is None                           # not asked yet (the status line in Other settings)
    assert c.lora_manager_url() == url.rstrip("/") + "/loras"
    # sub-folder (Windows and Linux) and ending are dropped; blanks, doubles and non-strings go
    assert c.lora_trigger_words("Moss\\lora_dmd2.safetensors") == ["dmd2 style", "sharp"], c.lora_trigger_words("Moss\\lora_dmd2.safetensors")
    assert c.lora_trigger_words("Moss/lora_dmd2.safetensors") == ["dmd2 style", "sharp"]
    assert h.asked == ["lora_dmd2"], h.asked                      # the second call came from the session store
    assert c.lora_trigger_words("film_grain.safetensors") == []
    assert c.lora_trigger_words("unknown.safetensors") == []       # 404 with the pack's JSON: this LoRA only
    assert c.lora_trigger_words("unknown.safetensors") == [] and h.asked.count("unknown") == 1
    assert c.lora_trigger_words("broken.safetensors") == []
    assert c.lora_trigger_words("") == [] and c.lora_trigger_words("sub\\") == []
    assert c.lora_manager_found() is True
    n = h.asked.count("lora_dmd2")
    c.forget_lora_words()                                          # "Reload" after an edit in the LoRA Manager asks again
    assert c.lora_trigger_words("lora_dmd2.safetensors") == ["dmd2 style", "sharp"] and h.asked.count("lora_dmd2") == n + 1
    got = c.lora_trigger_words("lora_dmd2.safetensors")
    got.append("x")                                                # a caller changing its list does not change the store
    assert c.lora_trigger_words("lora_dmd2.safetensors") == ["dmd2 style", "sharp"]

    # without the pack: nothing, and the route is asked only once per address
    srv2, h2, url2 = serve(False)
    c.set_url(url2)
    assert c.lora_trigger_words("lora_dmd2.safetensors") == [] and c.lora_trigger_words("other.safetensors") == []
    assert h2.asked == ["lora_dmd2"], h2.asked
    assert c.lora_manager_found() is False

    # back to the server with the pack: a new address forgets the old answers
    c.set_url(url)
    assert c.lora_trigger_words("lora_dmd2.safetensors") == ["dmd2 style", "sharp"] and h.asked.count("lora_dmd2") == 3

    # ComfyUI down: nothing, no exception, and not kept (it may come back)
    srv2.shutdown()
    srv2.server_close()
    c.set_url(url2)
    assert c.lora_trigger_words("lora_dmd2.safetensors") == []
    with c._cache_lock:
        assert "lora_dmd2" not in c._cache.get(("lm", c._gen), {})

    srv.shutdown()
    srv.server_close()

    # the section "LoRA Manager" in Other settings (user 3.12.): its status line follows what ComfyUI answered
    from pccomfy import ui_settings
    st = ui_settings.SettingsMixin.lora_manager_status

    class Fake:
        def __init__(self, found):
            self.comfy = type("C", (), {"lora_manager_found": lambda _s: found})()
    assert st(Fake(True)).startswith("Found in ComfyUI")
    assert st(Fake(False)).startswith("Not installed in ComfyUI (optional)")
    assert st(Fake(None)).startswith("Not checked yet")
    print("test_lora_trigger_words: OK")


if __name__ == "__main__":
    main()
