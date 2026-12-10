"""Is a newer PxC out? (docs/plan/update.md, user 19.11.: A1 + A2, H2, B1 first, B3 too). No Tk here.

A1: at the start, at most once a day (`due`), in the background; A2: the button "Check now" in Other settings. Both ask the
GitHub releases of the public repo (`RELEASES_API`) for the latest release; GitHub sees the IP address and the user agent
"PxC/<version>", nothing else. The tick "Check for updates" (Other settings, ticked from the factory) switches A1 off.
B1: the line in Other settings opens the release page; the steps stand under it. B3: a folder from `git clone` of the public
repo is updated with `git pull --ff-only` (`git_update`); never in any other git folder (the private working repo).

A test script never reaches GitHub (`fetch_latest` refuses the real address under testguard); tests start their own server."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__, appinfo, config, testguard

REPO = "phil-haderer/pxc"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
TIMEOUT_S = 10               # was 5 (F10, user 28.11. choice B)
RETRY_WAIT_S = 1.0           # no connection: one more try after this pause (F10)
LOG_NAME = "update.log"      # data/exchange/update.log: every failed try with its real reason (F10)
LOG_MAX_BYTES = 64 * 1024
IS_WINDOWS = os.name == "nt"  # the curl.exe way after a certificate failure is for Windows only (F10)
DAY_S = 24 * 3600
START_DELAY_MS = 8000        # the start check waits until the window has settled
ROOT = Path(__file__).resolve().parent.parent

# keys in settings.json (config.get_setting / set_setting)
KEY_OFF = "update_check_off"        # True = the tick "Check for updates" is off (absent = on, the factory setting)
KEY_SKIP = "update_skip"            # the version the user skipped ("Skip this version")
# keys in state.json
KEY_LAST = "update_last_check"      # time.time() of the last automatic check
KEY_FOUND = "update_found"          # the last newer release found: {"version", "url"} (the blue dot survives a restart)

UPDATE_STEPS = {
    # the ZIP holds one folder (pxc-<version>, PxC): its content goes into the PxC folder, not the folder itself (user 26.11.);
    # {folder} is this install's own folder, so the user sees where (user 28.11., F9: "mach es klarer, was ist this folder")
    "zip": "To update: download Source code (zip) on the release page. Open it and copy everything in its folder "
           "pxc-<version> into your PxC folder {folder} (replace the files). Then restart PxC. Your settings stay.",
    "git": "Update now runs git pull in your PxC folder {folder}; then restart PxC.",
    # the portable ZIP (docs/plan/portable.md PT7, user 26.11.): no setup script, the ZIP brings its own Python
    "portable": "To update: download the portable ZIP on the release page. Open it and copy everything in its folder PxC "
                "into your PxC folder {folder} (replace the files). Then restart PxC. Your settings in data stay.",
}


def steps_text(kind: str, root: Path = ROOT) -> str:
    """The update steps for this install, with its folder written out (user 28.11., F9)."""
    return UPDATE_STEPS[kind].format(folder=str(root))


class UpdateError(RuntimeError):
    pass


@dataclass
class Release:
    version: str        # "1.0.7" (the tag without "v")
    url: str            # the release page
    notes: str = ""     # the release text (the CHANGELOG entry)


def short_reason(e: BaseException) -> str:
    """A few words for the window why there was no connection (F10: the plain "No connection" hid the cause)."""
    r = getattr(e, "reason", None)
    err = r if isinstance(r, BaseException) else e
    if isinstance(err, (TimeoutError, socket.timeout)) or "timed out" in str(err).lower():
        return "timed out"
    if isinstance(err, ssl.SSLCertVerificationError):
        return "certificate check failed"
    if isinstance(err, ssl.SSLError):
        return "secure connection failed"
    if isinstance(err, socket.gaierror):
        return "github.com not found, DNS"
    if isinstance(err, ConnectionRefusedError):
        return "refused"
    if isinstance(err, (ConnectionResetError, ConnectionAbortedError)):
        return "connection broken off"
    return type(err).__name__


def log_line(text: str) -> None:
    """One line in data/exchange/update.log; kept small (the older half goes past LOG_MAX_BYTES). Never raises."""
    try:
        path = Path(config.EXCHANGE_DIR) / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            keep = path.read_bytes()[-LOG_MAX_BYTES // 2:]
            path.write_bytes(keep[keep.find(b"\n") + 1:])
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} PxC {__version__}: {text}\n")
    except OSError:
        pass


def curl_exe() -> str | None:
    """Windows' own curl.exe (System32, Windows 10 1803 and newer): it checks certificates the Windows way (Schannel)."""
    own = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    return str(own) if own.is_file() else shutil.which("curl.exe")


def _fetch_with_curl(url: str, timeout: float):
    """F10 (user 28.11. choice A): Python checks certificates only against the roots Windows already holds, but Windows
    loads a root only when a Windows program needs it (GitHub's chain to Sectigo E46 failed so). curl.exe uses the
    Windows check, which loads the root, so Python works again afterwards too. Returns the JSON dict, or None (logged)
    when curl is missing or fails; an HTTP error from GitHub raises UpdateError like urllib does."""
    exe = curl_exe()
    if not exe:
        log_line("curl: no curl.exe")
        return None
    cmd = [exe, "-sS", "-L", "-m", str(int(timeout)), "-H", f"User-Agent: PxC/{__version__}",
           "-H", "Accept: application/vnd.github+json", "-w", "\n%{http_code}", url]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}       # CREATE_NO_WINDOW
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout + 5, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        log_line(f"curl could not run ({type(e).__name__}: {e})")
        return None
    body, _, code = r.stdout.decode("utf-8", "replace").rpartition("\n")
    if r.returncode != 0 or not code.strip().isdigit():
        log_line(f"curl failed (exit {r.returncode}): {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
        return None
    if code.strip() != "200":
        log_line(f"curl: GitHub answered {code.strip()}")
        raise UpdateError(f"GitHub answered {code.strip()}.")
    try:
        data = json.loads(body)
    except ValueError:
        log_line("curl: the answer is no JSON")
        raise UpdateError("GitHub sent an answer PxC cannot read.") from None
    log_line("curl ok")
    return data


def fetch_latest(url: str = RELEASES_API, timeout: float = TIMEOUT_S, retry_wait: float = RETRY_WAIT_S) -> Release:
    """The latest published release (drafts and pre-releases are not returned by GitHub's /releases/latest).
    Without a connection it tries once more after `retry_wait` s (F10); each failed try goes to update.log with its reason."""
    if url == RELEASES_API and testguard.is_test_script() and not os.environ.get("PCCOMFY_ALLOW_UPDATE_CHECK"):
        raise UpdateError("Blocked: a test must not ask GitHub.")
    req = urllib.request.Request(url, headers={"User-Agent": f"PxC/{__version__}", "Accept": "application/vnd.github+json"})
    for attempt in (1, 2):
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            if attempt > 1:
                log_line(f"try {attempt} ok after {time.monotonic() - start:.1f} s")
            break
        except urllib.error.HTTPError as e:
            log_line(f"try {attempt}: GitHub answered {e.code}")
            raise UpdateError(f"GitHub answered {e.code}.") from None
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            reason = short_reason(e)
            inner = e.reason if isinstance(getattr(e, "reason", None), BaseException) else e    # URLError wraps the real one
            log_line(f"try {attempt} failed after {time.monotonic() - start:.1f} s: {reason} ({type(inner).__name__}: {inner})")
            if reason == "certificate check failed" and IS_WINDOWS:
                data = _fetch_with_curl(url, timeout)
                if data is not None:
                    break
            if attempt == 2:
                raise UpdateError(f"No connection to GitHub ({reason}).") from None
            time.sleep(retry_wait)
        except ValueError:
            log_line(f"try {attempt}: the answer is no JSON")
            raise UpdateError("GitHub sent an answer PxC cannot read.") from None
    tag = str(data.get("tag_name") or "") if isinstance(data, dict) else ""
    if not appinfo.parse_version(tag):
        raise UpdateError("GitHub sent no version number.")
    return Release(tag[1:] if tag[:1] in "vV" else tag, str(data.get("html_url") or RELEASES_PAGE), str(data.get("body") or ""))


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = appinfo.parse_version(latest), appinfo.parse_version(current)
    return bool(a and b and a > b)


def is_dev(version: str | None = None) -> bool:
    """The working folder (its version ends in "-dev"; a release export always writes the tag's version): no check at the
    start and no blue dot from a release found earlier (user 21.11.); "Check now" by hand still asks."""
    return str(__version__ if version is None else version).strip().lower().endswith("-dev")


def due(last, now: float | None = None) -> bool:
    """The start check runs when the last one is a day old (or there was none, or the clock went back)."""
    now = time.time() if now is None else now
    try:
        last = float(last)
    except (TypeError, ValueError):
        return True
    return now - last >= DAY_S or now < last


def to_show(found, skipped: str = "", current: str = __version__):
    """The release to announce (dict {"version", "url"}) or None: newer than this one and not skipped."""
    if not isinstance(found, dict) or not is_newer(str(found.get("version", "")), current):
        return None
    if skipped and str(skipped) == str(found.get("version")):
        return None
    return found


# ---------- B3: a folder from git clone ----------

def _git(root: Path, *args, timeout: float = 60) -> subprocess.CompletedProcess:
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}       # CREATE_NO_WINDOW: no console flashes up
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout, **kw)


def install_kind(root: Path = ROOT) -> str:
    """"portable" for the portable ZIP (portable.txt next to the code, docs/plan/portable.md), "git" for a clone of the
    public repo on its main branch with git on PATH, else "zip" (B1: the release page)."""
    if config.is_portable(root):
        return "portable"
    if not (root / ".git").exists() or not shutil.which("git"):
        return "zip"
    try:
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD", timeout=10).stdout.strip()
        remote = _git(root, "config", "--get", f"branch.{branch}.remote", timeout=10).stdout.strip()
        url = _git(root, "remote", "get-url", remote, timeout=10).stdout.strip() if remote else ""
    except (OSError, subprocess.SubprocessError):
        return "zip"
    return "git" if branch == "main" and is_public_repo_url(url) else "zip"


def is_public_repo_url(url: str) -> bool:
    """https://github.com/phil-haderer/pxc(.git) or git@github.com:phil-haderer/pxc(.git); not pxc-dev or pxc-test."""
    m = re.match(r"^(?:https?://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+)/([^/]+?)(?:\.git)?/?$",
                 str(url or "").strip(), re.I)
    return bool(m) and f"{m.group(1)}/{m.group(2)}".lower() == REPO


def git_update(root: Path = ROOT) -> tuple[bool, str]:
    """git pull --ff-only in a clone of the public repo. Refuses (changes nothing) when files were changed in the folder.
    Returns (ok, text for the window); the text says when the setup must run again (requirements.txt changed)."""
    if install_kind(root) != "git":
        return False, "This folder is not a git clone of PxC; use the release page."
    try:
        dirty = _git(root, "status", "--porcelain", "--untracked-files=no", timeout=20).stdout.strip()
        if dirty:
            return False, "Files in the PxC folder were changed, so git pull was not run. Use the release page instead."
        before = _git(root, "rev-parse", "HEAD", timeout=10).stdout.strip()
        r = _git(root, "pull", "--ff-only", timeout=120)
        if r.returncode != 0:
            return False, "git pull failed: " + (r.stderr.strip().splitlines() or ["unknown error"])[-1][:200]
        after = _git(root, "rev-parse", "HEAD", timeout=10).stdout.strip()
        if before == after:
            return True, "Already up to date."
        changed = _git(root, "diff", "--name-only", before, after, timeout=20).stdout.split()
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"git could not run ({type(e).__name__})."
    setup = "setup-windows.bat" if os.name == "nt" else ("./setup-mac.sh" if sys.platform == "darwin" else "./setup-linux.sh")
    if "requirements.txt" in changed:
        return True, f"Updated. Run {setup} again, then restart PxC."
    return True, "Updated. Restart PxC to use the new version."
