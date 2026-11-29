# tags: release, window
"""The update check (docs/plan/update.md, user 19.11.: A1 + A2, H2, B1, B3). Never asks GitHub: a small server of its own.

    python tests/test_update_check.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="pccomfy-update-")
os.environ["PCCOMFY_HOME"] = TMP
os.environ["PCCOMFY_NO_UPDATE_CHECK"] = "1"       # no start check by itself; the test calls the check
sys.path.insert(0, str(ROOT))

from pccomfy import config, update  # noqa: E402

ANSWER = {"status": 200, "body": {}}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        ANSWER["agent"] = self.headers.get("User-Agent")
        if ANSWER.get("drop", 0) > 0:                 # hang up without an answer (F10: the retry)
            ANSWER["drop"] -= 1
            self.close_connection = True
            return
        body = ANSWER["body"]
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(ANSWER["status"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/releases/latest"


def check_pure():
    assert update.is_newer("1.0.7", "1.0.6") and update.is_newer("v2.0", "1.9.9")
    assert not update.is_newer("1.0.6", "1.0.6") and not update.is_newer("1.0.5", "1.0.6") and not update.is_newer("x", "1.0")
    assert update.is_dev("1.0.6-dev") and update.is_dev("1.0.8-DEV ") and not update.is_dev("1.0.7") and not update.is_dev("0.21-test")
    now = 1_000_000.0
    assert update.due(None, now) and update.due("x", now) and update.due(now - update.DAY_S, now)
    assert not update.due(now - 3600, now) and update.due(now + 60, now)          # the clock went back: check
    assert update.to_show({"version": "99.0", "url": "u"}) == {"version": "99.0", "url": "u"}
    assert update.to_show({"version": "99.0"}, skipped="99.0") is None
    assert update.to_show({"version": "0.1"}) is None and update.to_show(None) is None
    for url in ("https://github.com/phil-haderer/pxc", "https://github.com/phil-haderer/pxc.git",
                "git@github.com:phil-haderer/pxc.git", "https://github.com/Phil-Haderer/PxC/"):
        assert update.is_public_repo_url(url), url
    for url in ("https://github.com/phil-haderer/pxc-dev.git", "https://github.com/phil-haderer/pxc-test",
                "https://example.com/phil-haderer/pxc", "", "C:/repos/pxc"):
        assert not update.is_public_repo_url(url), url
    # the working repo (remote private = pxc-dev, branch next) is never updated with git pull. A release folder can be a
    # clone of pxc on main, where "git" is right (install matrix of pxc, red since 1.0.5): there only check_git_pull's
    # own clones count. CLAUDE.md is never exported, so it marks the working repo; a folder without .git is a ZIP.
    if (ROOT / "CLAUDE.md").exists() or not (ROOT / ".git").exists():
        assert update.install_kind(ROOT) == "zip"
    assert set(update.UPDATE_STEPS) == {"zip", "git", "portable"}
    # the portable ZIP (26.11.): portable.txt makes it "portable", whose steps name the portable ZIP and no setup script
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        assert update.install_kind(folder) == "zip"
        (folder / config.PORTABLE_MARKER).write_text("PxC portable")
        assert update.install_kind(folder) == "portable"
    steps = update.UPDATE_STEPS["portable"]
    assert "portable ZIP" in steps and "setup" not in steps.lower() and "data" in steps
    # the ZIP holds one folder: its content goes over this folder (user 26.11.: "ja, genauer")
    assert "folder PxC into your PxC folder {folder}" in steps and "replace the files" in steps
    assert "Source code (zip)" in update.UPDATE_STEPS["zip"] and "pxc-<version> into your PxC folder" in update.UPDATE_STEPS["zip"]
    # the folder written out (user 28.11., F9: "mach es klarer, was ist this folder"); no setup step (the CHANGELOG says
    # when the setup must run again)
    for kind in update.UPDATE_STEPS:
        text = update.steps_text(kind, Path("D:/somewhere/PxC"))
        assert str(Path("D:/somewhere/PxC")) in text and "{" not in text and "this folder" not in text, (kind, text)
    assert "setup" not in update.steps_text("zip").lower()
    # Open PxC folder: Explorer on Windows, xdg-open elsewhere, False when it cannot start
    from pccomfy import hostos
    calls = []
    assert hostos.open_folder("X", popen=calls.append) and calls == [["explorer" if hostos.IS_WINDOWS else "xdg-open", "X"]]
    def boom(cmd):
        raise OSError("no file manager")
    assert hostos.open_folder("X", popen=boom) is False


def check_fetch(url):
    ANSWER.update(status=200, body={"tag_name": "v1.2.3", "html_url": "https://example.invalid/r", "body": "news"})
    r = update.fetch_latest(url)
    assert (r.version, r.url, r.notes) == ("1.2.3", "https://example.invalid/r", "news"), r
    assert ANSWER["agent"] == f"PxC/{update.__version__}", ANSWER["agent"]      # nothing but the version
    for status, body, want in ((404, {"message": "Not Found"}, "404"), (200, b"{nope", "cannot read"), (200, {"tag_name": ""}, "no version")):
        ANSWER.update(status=status, body=body)
        try:
            update.fetch_latest(url)
            raise AssertionError(f"no error for {status} {body!r}")
        except update.UpdateError as e:
            assert want in str(e), e
    log = Path(config.EXCHANGE_DIR) / update.LOG_NAME
    log.unlink(missing_ok=True)
    try:
        update.fetch_latest("http://127.0.0.1:1/x", timeout=2, retry_wait=0)
        raise AssertionError("no error without a server")
    except update.UpdateError as e:
        assert str(e) == "No connection to GitHub (refused).", e     # the reason in the text (F10, user 28.11. choice B)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and "try 1 failed" in lines[0] and "try 2 failed" in lines[1], lines   # tried twice, both logged
    assert "refused" in lines[0] and "ConnectionRefusedError" in lines[0], lines
    # the first try gets no answer, the second works: the window sees the release, the log keeps the failed try
    log.unlink()
    ANSWER.update(status=200, body={"tag_name": "v1.2.4"}, drop=1)
    assert update.fetch_latest(url, retry_wait=0).version == "1.2.4"
    lines = log.read_text(encoding="utf-8").splitlines()
    assert ANSWER["drop"] == 0 and len(lines) == 2 and "try 1 failed" in lines[0] and "try 2 ok" in lines[1], lines
    assert update.TIMEOUT_S == 10 and update.RETRY_WAIT_S == 1.0
    # the reasons in a few words
    import socket
    import ssl
    import urllib.error
    for err, want in ((urllib.error.URLError(socket.timeout("timed out")), "timed out"), (TimeoutError(), "timed out"),
                      (urllib.error.URLError(ssl.SSLCertVerificationError("bad")), "certificate check failed"),
                      (urllib.error.URLError(ssl.SSLError("x")), "secure connection failed"),
                      (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")), "github.com not found, DNS"),
                      (ConnectionResetError(), "connection broken off"), (OSError("x"), "OSError")):
        assert update.short_reason(err) == want, (err, update.short_reason(err))
    check_cert_fallback(url, log)
    # the log stays small: past LOG_MAX_BYTES the older half goes, whole lines only
    log.write_text("old line\n" * (update.LOG_MAX_BYTES // 9 + 10), encoding="utf-8")
    update.log_line("new")
    data = log.read_text(encoding="utf-8")
    assert len(data.encode()) <= update.LOG_MAX_BYTES // 2 + 200 and data.startswith("old line\n") and data.rstrip().endswith("new")
    try:                                                     # a test never asks the real GitHub
        update.fetch_latest()
        raise AssertionError("the real GitHub was asked")
    except update.UpdateError as e:
        assert "Blocked" in str(e)


def check_cert_fallback(url, log):
    """F10 (user 28.11. choice A): Python lacks a root Windows loads only on demand (GitHub, Sectigo E46). After a
    certificate failure on Windows PxC asks with curl.exe; elsewhere, or without curl, the message names the reason."""
    import ssl
    import urllib.error
    import urllib.request
    real_urlopen, real_win, real_curl = urllib.request.urlopen, update.IS_WINDOWS, update.curl_exe

    def cert_fails(*a, **k):
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed: unable to get issuer certificate"))
    urllib.request.urlopen = cert_fails
    try:
        # Windows with curl.exe: the answer comes through curl (the real curl.exe against the test's own server)
        ANSWER.update(status=200, body={"tag_name": "v1.2.5", "html_url": "https://example.invalid/r5"}, drop=0)
        update.IS_WINDOWS = True
        if update.curl_exe():
            log.unlink(missing_ok=True)
            r = update.fetch_latest(url, retry_wait=0)
            assert (r.version, r.url) == ("1.2.5", "https://example.invalid/r5"), r
            assert ANSWER["agent"] == f"PxC/{update.__version__}", ANSWER["agent"]
            lines = log.read_text(encoding="utf-8").splitlines()
            assert len(lines) == 2 and "certificate check failed" in lines[0] and "curl ok" in lines[1], lines
            ANSWER.update(status=404, body={"message": "Not Found"})       # an HTTP error through curl: as with urllib
            try:
                update.fetch_latest(url, retry_wait=0)
                raise AssertionError("no error for 404 through curl")
            except update.UpdateError as e:
                assert str(e) == "GitHub answered 404.", e
        elif os.name == "nt":
            raise AssertionError("Windows without curl.exe")
        # no curl.exe: two tries, both logged, the reason in the text
        update.curl_exe = lambda: None
        log.unlink(missing_ok=True)
        try:
            update.fetch_latest(url, retry_wait=0)
            raise AssertionError("no error without curl")
        except update.UpdateError as e:
            assert str(e) == "No connection to GitHub (certificate check failed).", e
        assert log.read_text(encoding="utf-8").count("no curl.exe") == 2
        # not Windows (Linux has its roots): curl is never asked
        update.curl_exe = lambda: (_ for _ in ()).throw(AssertionError("curl asked off Windows"))
        update.IS_WINDOWS = False
        try:
            update.fetch_latest(url, retry_wait=0)
            raise AssertionError("no error off Windows")
        except update.UpdateError as e:
            assert "certificate check failed" in str(e), e
    finally:
        urllib.request.urlopen, update.IS_WINDOWS, update.curl_exe = real_urlopen, real_win, real_curl
    if os.name == "nt":
        assert update.curl_exe() and update.curl_exe().lower().endswith(r"system32\curl.exe"), update.curl_exe()


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def check_git_pull():
    if not shutil.which("git"):
        print("SKIPPED git part (no git)")
        return
    base = Path(tempfile.mkdtemp(prefix="pccomfy-upd-git-"))
    origin, work, clone = base / "origin.git", base / "work", base / "clone"
    git(base, "init", "--bare", "-b", "main", str(origin))
    git(base, "clone", str(origin), str(work))
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        git(work, "config", k, v)
    (work / "a.txt").write_text("1\n")
    (work / "requirements.txt").write_text("pillow\n")
    git(work, "add", "a.txt", "requirements.txt")
    git(work, "commit", "-m", "one")
    git(work, "push", "origin", "HEAD:main")
    git(base, "clone", "-b", "main", str(origin), str(clone))
    real = update.is_public_repo_url
    update.is_public_repo_url = lambda u: True          # the local origin stands in for github.com/phil-haderer/pxc
    try:
        assert update.install_kind(clone) == "git"
        assert update.git_update(clone) == (True, "Already up to date.")
        (work / "a.txt").write_text("2\n")
        git(work, "commit", "-am", "two")
        git(work, "push", "origin", "HEAD:main")
        ok, text = update.git_update(clone)
        assert ok and "Restart PxC" in text and (clone / "a.txt").read_text().strip() == "2", text
        (work / "requirements.txt").write_text("pillow\nnumpy\n")
        git(work, "commit", "-am", "three")
        git(work, "push", "origin", "HEAD:main")
        ok, text = update.git_update(clone)
        assert ok and "again" in text, text                              # a new package: run the setup again
        (clone / "a.txt").write_text("changed by hand\n")                # a changed file: nothing is pulled
        (work / "a.txt").write_text("4\n")
        git(work, "commit", "-am", "four")
        git(work, "push", "origin", "HEAD:main")
        ok, text = update.git_update(clone)
        assert not ok and "changed" in text and (clone / "a.txt").read_text() == "changed by hand\n", text
        git(clone, "checkout", "-b", "other")                            # not on main: the release page
        assert update.install_kind(clone) == "zip"
    finally:
        update.is_public_repo_url = real
        shutil.rmtree(base, ignore_errors=True)


def check_window(url):
    try:
        import tkinter
        _r = tkinter.Tk()
        _r.destroy()
    except Exception as e:
        print(f"SKIPPED window part (no Tk window: {e})")
        return
    from pccomfy import config as cfgmod
    from pccomfy import gui
    gui.winlink.available = lambda: False
    cfg = cfgmod.load()
    cfg["comfyui"]["url"] = "http://127.0.0.1:1"
    cfg["photocraft"]["port"] = 1
    app = gui.App(cfg)
    app.root.withdraw()
    app._update_url = url

    def run_check():
        app._update_check(manual=True)
        end = time.time() + 10
        while app._update_busy and time.time() < end:
            app.root.update()
            time.sleep(0.05)
        assert not app._update_busy, "no answer"

    try:
        assert not app.lbl_update_dot.winfo_manager()                     # nothing known: no dot
        app.open_settings()
        app._settings_win.update()
        assert app.cb_update_check.cget("text") == "Check for updates" and app.v_update_check.get()   # ticked from the factory
        assert not app.f_update_note.winfo_manager()
        # the version line on top (user 28.11., choice A): this PxC and the PhotoCraft of the last connection
        from pccomfy import __version__
        # the section PxC version (user 29.11.): its heading, the version line, the row Check for updates / Check now / answer
        box = app.lbl_versions.master
        assert str(box.pack_slaves()[0].cget("text")) == "PxC version"
        assert box.pack_slaves()[1:3] == [app.lbl_versions, app.f_update_check]
        assert app.cb_update_check.master is app.f_update_check and app.b_update_check.master is app.f_update_check
        assert app.lbl_update_status.master is app.f_update_check            # the answer right beside Check now
        assert app.f_update_check.pack_slaves() == [app.cb_update_check, app.b_update_check, app.lbl_update_status]
        assert not app.f_update_check.winfo_ismapped() or app.f_update_check.winfo_toplevel() is app._settings_win
        assert str(app.lbl_versions.cget("text")) == f"Current version: PxC {__version__} · PhotoCraft unknown"
        app._pc_version_seen = "0.23.1"
        app._versions_sync()
        assert str(app.lbl_versions.cget("text")) == f"Current version: PxC {__version__} · PhotoCraft 0.23.1"
        ANSWER.update(status=200, body={"tag_name": "v99.0.0", "html_url": "https://example.invalid/r99", "body": ""})
        run_check()
        assert app._update_found == {"version": "99.0.0", "url": "https://example.invalid/r99"}
        assert app.lbl_update_dot.winfo_manager() == "place"              # H2: the blue dot on the gear
        assert app.f_update_note.winfo_manager() == "pack"
        assert box.pack_slaves()[1:4] == [app.lbl_versions, app.f_update_check, app.f_update_note]   # right under Check now
        assert str(app.b_update_news.cget("text")) == "Open release page" and str(app.b_update_skip.cget("text")) == "Skip this version"
        # the steps for this folder: B1 "unpack it over this folder" in the working repo (zip, pinned in check_pure), git
        # pull in a clone of pxc on main (install matrix of pxc)
        assert str(app.lbl_update_steps.cget("text")) == update.steps_text(update.install_kind())
        if update.install_kind() != "git":
            assert str(app.b_update_folder.cget("text")) == "Open PxC folder"
        assert cfgmod.load_state()[update.KEY_FOUND]["version"] == "99.0.0"      # the dot survives a restart
        app._update_skip()
        assert cfgmod.get_setting(update.KEY_SKIP) == "99.0.0" and not app.lbl_update_dot.winfo_manager()
        assert not app.f_update_note.winfo_manager()
        run_check()                                                         # asked by hand: the skipped one shows again
        assert app._update_found and cfgmod.get_setting(update.KEY_SKIP) is None
        ANSWER.update(body={"tag_name": "v0.0.1", "html_url": "x", "body": ""})
        run_check()
        assert app._update_found is None and "is the latest version" in str(app.lbl_update_status.cget("text"))
        assert not app.lbl_update_dot.winfo_manager()
        ANSWER.update(status=500, body={})
        run_check()
        assert "500" in str(app.lbl_update_status.cget("text"))
        assert app.lbl_update_status.master is app.f_update_check and not app.f_update_note.winfo_manager()   # no note
        app.cb_update_check.invoke()                                        # untick: the start check is off
        assert cfgmod.get_setting(update.KEY_OFF) is True
        app.state[update.KEY_LAST] = 0
        app._update_check_auto()
        assert not app._update_busy
        app.cb_update_check.invoke()
        assert cfgmod.get_setting(update.KEY_OFF) is None
        app.state[update.KEY_LAST] = time.time()                            # checked today: no second check
        app._update_check_auto()
        assert not app._update_busy
        real_version = update.__version__
        try:                                                                # the working folder (user 21.11.): no start check
            update.__version__ = "1.0.6-dev"
            app.state[update.KEY_LAST] = 0
            app._update_check_auto()
            assert not app._update_busy
            # a release folder, ticked, not checked today: the start check really runs (user 29.11.: "prüfen ob check for
            # updates wirklich greift"); unticked it stays off
            update.__version__ = "1.2.0"
            app.cb_update_check.invoke()
            assert cfgmod.get_setting(update.KEY_OFF) is True
            app.state[update.KEY_LAST] = 0
            app._update_check_auto()
            assert not app._update_busy
            app.cb_update_check.invoke()
            app._update_check_auto()
            assert app._update_busy, "ticked and due: the start check must run"
            end = time.time() + 10
            while app._update_busy and time.time() < end:
                app.root.update()
                time.sleep(0.05)
            assert not app._update_busy and app.state[update.KEY_LAST] > 0     # answered; today counts as checked
        finally:
            update.__version__ = real_version
        app._settings_close()
    finally:
        app.root.destroy()


def main():
    srv, url = serve()
    try:
        check_pure()
        check_fetch(url)
        check_git_pull()
        check_window(url)
    finally:
        srv.shutdown()
        shutil.rmtree(TMP, ignore_errors=True)
    print("ok update check")


if __name__ == "__main__":
    main()
