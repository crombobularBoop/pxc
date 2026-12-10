"""Runs every tests/test_*.py in its own Python process and prints one line per file and a summary.
Run: python tests/run_all.py            (all files)
     python tests/run_all.py bars round  (only files whose name contains one of the words)
     python tests/run_all.py -j 4        (four files at a time; the files use their own temp folders and ports)
     python tests/run_all.py --tag queue,undo   (files with one of these tags on their first line; mixes with name words)
     python tests/run_all.py --tags      (lists the tags and how many files carry each)
     python tests/run_all.py -j 6 --changed   (the tests of what is not committed yet: changed names, importers)
     python tests/run_all.py -j 6 --changed-day   (the same for everything since next)
PCCOMFY_SLOW_TESTS=1 also runs the slow parts (test_scribble on the real round 6 photos, the full matrix of
test_fill_mask_variants); without it they are skipped or sampled. Only test_*.py files are collected
(tests/selfcheck_*.py and tests/live_*.py are run by hand).
Exit code 0 = all green. The tests use a stubbed Tk and a fake PhotoCraft: the real window and real generations are not covered."""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


# Skipped on GitHub's machines only (GITHUB_ACTIONS=true, the install matrix; user 24.11.: "auf CI überspringen"): they
# check sizes to the pixel, which are 1 px off with the fonts there (or no font loads at all), not an install problem.
# Locally they run as always. Details: docs/plan/kleinkram.md.
CI_SKIP = {
    "test_head_chips.py": "chip width 1 px wider with the Fedora/Arch fonts",
    "test_cancel_all.py": "queue row buttons 2 px wider with the Fedora/Arch fonts",
    "test_ui_tweaks_16_11.py": "progress bar exactly half the button height, odd heights there",
    "test_atpick.py": "the Arch container cannot allocate a font",
    # the README is changed on pxc through the API between releases (user 25.11.), but pxc keeps the tests of its last
    # release: these pin the README text, so every such change turned the matrix red (user 29.11.: "den roten test auf dem
    # public release wegbekommen"); they run here before every export
    "test_readme_links.py": "pins the README text, which pxc changes between releases",
    "test_readme_downloads.py": "pins the README text, which pxc changes between releases",
}
CI_RETRIES = 1      # GitHub only: a red file runs once more; the window tests sometimes miss a timing there (1.1.1: 1 of 10 jobs)


def ci_skipped(files: list[Path], env=os.environ) -> tuple[list[Path], list[str]]:
    """The files to run and the names skipped because the run is on GitHub (see CI_SKIP)."""
    if env.get("GITHUB_ACTIONS") != "true":
        return files, []
    return [p for p in files if p.name not in CI_SKIP], [p.name for p in files if p.name in CI_SKIP]


def child_env(home: str) -> dict:
    """Environment of one test process. PCCOMFY_HOME always points at a throw-away folder: pccomfy.config reads it at import
    time, so a test that imports pccomfy before it sets its own would otherwise use (and could overwrite) the real data/ folder.
    A test that sets its own PCCOMFY_HOME simply overrides this one."""
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PCCOMFY_NO_TIPS": "1", "PCCOMFY_NO_WATCH": "1", "PCCOMFY_NO_UPDATE_CHECK": "1", "PCCOMFY_HOME": home}


def run_one(p: Path, env=os.environ) -> tuple[Path, bool, str, float]:
    """One file; on GitHub a red file runs again up to CI_RETRIES times and counts as green when a later run is."""
    tries = 1 + (CI_RETRIES if env.get("GITHUB_ACTIONS") == "true" else 0)
    for n in range(tries):
        p, ok, out, secs = run_once(p)
        if ok:
            return p, ok, (f"(green in try {n + 1})\n" if n else "") + out, secs
    return p, ok, out, secs


def run_once(p: Path) -> tuple[Path, bool, str, float]:
    t0 = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="pccomfy-test-home-") as home:
            # UTF-8 both ways: on Windows the console code page cannot hold the tests' "·" and "→"
            r = subprocess.run([sys.executable, "-B", str(p)], cwd=ROOT, capture_output=True, text=True, timeout=300,
                               encoding="utf-8", errors="replace", env=child_env(home))
        ok, out = r.returncode == 0, (r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        ok, out = False, "timeout after 300 s"
    return p, ok, out, time.monotonic() - t0


TIMES_FILE = Path(tempfile.gettempdir()) / "pccomfy-test-times.json"     # outside the repo and data/ (tempo plan T1, 24.11.)


def load_times(path: Path = TIMES_FILE) -> dict[str, float]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_times(new: dict[str, float], path: Path = TIMES_FILE) -> None:
    try:
        path.write_text(json.dumps({**load_times(path), **new}, indent=0, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def start_order(files: list[Path], times: dict[str, float]) -> list[Path]:
    """The slowest files of the last run start first, so the long ones do not start at the end and make the whole run wait
    (tempo plan T1, 24.11.). A file without a time (new) counts as slow. Same files, only another order."""
    return sorted(files, key=lambda p: (-times.get(p.name, float("inf")), p.name))


TAGS = {       # the topic tags of the first line "# tags: a, b" of every test file (user 24.11.: "Tag your tests")
    "window": "the Tk window: layout, look, fonts, scale, menus, head",
    "settings": "the gear window: Model Links, Other settings, downloads, settings.json",
    "start": "start values, factory and own startup settings",
    "queue": "runs one after another: job queue, batch, Generate queue, Cancel, progress, history",
    "undo": "Undo / Redo and history snapshots",
    "comfy": "the ComfyUI client: address, dot, connections, websocket, live preview, its folder",
    "photocraft": "the PhotoCraft link: commands, layers, clipboard, window linking, Quick Mask",
    "models": "manifest, models.json, inventory, variants, optional files, downloads",
    "workflows": "the ComfyUI graphs in workflows/ and how the bridge fills them",
    "prompt": "the prompt field, the prompt writer, custom prompts",
    "styles": "styles.json, the style picker and the styles overview",
    "mask": "selection, layer masks, feather, mask density, BBOX",
    "pick": "Pick object: the SAM 3 click window and its selection",
    "save": "Save image",
    "t2i": "Text to image", "edit": "Edit image", "multiedit": "Multi image edit and reference slots",
    "fill": "Fill selection", "expand": "Expand", "remove": "Remove", "upscale": "Upscale", "refine": "Refine",
    "sketch": "Sketch to image and the Scribble tabs",
    "qwen": "Qwen Image 2.1", "flux2": "Flux 2", "flux3": "Flux 3", "fibo": "Fibo", "moss": "MOSS", "minimax": "MiniMax H3",
    "ming": "Ming Image 0.2 Design",
    "zimage": "Z-Image Turbo",
    "anima": "Anima (a Custom model family since CM5: its graph and the move of the old model's values)",
    "ideogram": "Ideogram 4 (Text to image, Layout to Image)",
    "sdxl": "SDXL: any SDXL checkpoint (Text to image, detection by file header)",
    "custom": "Custom model: any model file with presets per family (SD 1.5 to Anima), detection by file header",
    "linux": "the Linux side",
    "mac": "the macOS side (docs/plan/mac.md)",
    "release": "README, setup scripts, install matrix, export, app name, update check",
    "tools": "tools/ scripts, the test runner and the test guards",
}


# --changed picks by names (user 3.12., choice A: "das soll zielgerichteter ablaufen"; replaces the module tags of 24.11.,
# which ran about half of all files for one changed window file): the changed test files, the tests that NAME a changed
# function, method or constant, and the tests that import a changed module. The topic tags are added only by hand
# (--tag); the full run in the evening catches the rest (tools/find_breaker.py names the commit).
BROAD_MODULES = {"gui", "gui_common", "bridge"}     # imported by most tests: their importers are not picked, only names
SKIP_NAMES = {"main", "__init__", "__main__", "run", "setUp", "tearDown"}   # in every test file, mean nothing here
DOC_FILES_TESTED = {"README.md", "CHANGELOG.md"}    # the only .md files a test reads; other docs: no test (user 17.11.)


def _git(*a: str) -> str:
    r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout if r.returncode == 0 else ""


def fork_point(base: str = "HEAD") -> str:
    """The commit a change is counted from: HEAD (what is not committed yet) or where the day branch left `base`."""
    return (_git("merge-base", base, "HEAD").split() or ["HEAD"])[0]


def changed_files(base: str = "HEAD") -> list[str]:
    """Files changed since `base` (HEAD: what is not committed yet; next: the whole day branch), staged, unstaged and new
    (git-ignored ones and the personal todo*.md left out)."""
    fork = fork_point(base)
    names = (_git("diff", "--name-only", fork) + "\n" + _git("ls-files", "--others", "--exclude-standard")).split("\n")
    return sorted({n.strip() for n in names if n.strip() and not Path(n.strip()).name.lower().startswith("todo")})


def changed_lines(diff: str) -> set[int]:
    """The line numbers of the new side that a `git diff -U0` touches (a pure deletion counts the line it sits at)."""
    lines: set[int] = set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        first, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        lines |= set(range(first, first + max(count, 1)))
    return lines


def names_at(source: str, lines: set[int] | None) -> set[str]:
    """The innermost functions/methods around the changed lines and the constants (module or class level) on them;
    lines None = a new file: every name in it."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    span = lambda n: set(range(n.lineno, (n.end_lineno or n.lineno) + 1))        # noqa: E731
    touched = lambda n: lines is None or bool(lines & span(n))                     # noqa: E731
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, funcs) and touched(node):
            inner = [c for c in ast.walk(node) if c is not node and isinstance(c, funcs) and touched(c)]
            if not inner or lines is None:
                names.add(node.name)
        elif isinstance(node, (ast.Module, ast.ClassDef)):
            for st in node.body:
                if isinstance(st, (ast.Assign, ast.AnnAssign)) and touched(st):
                    targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                    names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return {n for n in names if len(n) > 3 and n not in SKIP_NAMES}


def changed_names(name: str, fork: str) -> set[str]:
    """The names of what changed in one .py file since `fork` (working tree included)."""
    path = ROOT / name
    if not path.exists():
        return set()
    source = path.read_text(encoding="utf-8", errors="replace")
    if not _git("ls-files", name).strip():                        # new, not tracked yet
        return names_at(source, None)
    return names_at(source, changed_lines(_git("diff", "-U0", fork, "--", name)))


def imported_modules(text: str) -> set[str]:
    """pccomfy modules a test names: `pccomfy.x`, `from pccomfy import a, b as c` (also in brackets over several lines)."""
    mods = set(re.findall(r"pccomfy\.(\w+)", text))
    for in_brackets, one_line in re.findall(r"from pccomfy import (?:\(([^)]*)\)|([^\n#]*))", text):
        group = re.sub(r"#[^\n]*", "", in_brackets or one_line)
        mods |= {part.split()[0] for part in group.replace("\n", " ").split(",") if part.split()}
    return mods


def changed_selection(changed: list[str], files: list[Path], names_of=None) -> tuple[list[Path], list[str]]:
    """The tests of a change (user 3.12., choice A): changed test files; for a changed module of pccomfy/ the tests that
    name a changed function or constant of it (`names_of(file)`) and the tests that import it (except BROAD_MODULES);
    for another .py file (a tool, a test helper, a live_ probe) the tests that name it; for any other changed file
    (graph, json, script, README) the tests that name the file. Other .md files pick nothing. Returns (files, names)."""
    names_of = names_of or (lambda name, _fork=fork_point(): changed_names(name, _fork))
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in files}
    names_seen = lambda word: {p for p, t in texts.items() if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", t)}  # noqa: E731
    hit: set[Path] = set()
    used: set[str] = set()
    for name in changed:
        path = Path(name)
        if path.parts[0] == "tests" and path.name.startswith("test_") and path.suffix == ".py":
            hit |= {p for p in files if p.name == path.name}
        elif path.suffix == ".py" and path.parts[0] == "pccomfy":
            names = names_of(name)
            used |= names
            for n in names:
                hit |= names_seen(n)
            if path.stem not in BROAD_MODULES:
                hit |= {p for p, t in texts.items() if path.stem in imported_modules(t)}
        elif path.suffix == ".py":          # a tool or a helper: its own names (ROOT, main, build_graph) say nothing
            hit |= names_seen(path.stem)
        elif path.suffix == ".md" and path.name not in DOC_FILES_TESTED:
            continue
        else:
            hit |= names_seen(path.name) | (names_seen(path.stem) if path.parts[0] == "workflows" else set())
    return sorted(hit), sorted(used)


def tags_of(p: Path) -> list[str]:
    """The tags on the first line of a test file ("# tags: window, queue"); [] when the line is missing."""
    try:
        with p.open(encoding="utf-8") as f:
            line = f.readline()
    except OSError:
        return []
    if not line.startswith("# tags:"):
        return []
    return [t.strip() for t in line[len("# tags:"):].split(",") if t.strip()]


def pick(files: list[Path], words: list[str], tags: list[str]) -> list[Path]:
    """Files whose name contains one of the words OR that carry one of the tags; everything when neither is given."""
    if not words and not tags:
        return sorted(files)
    return sorted(p for p in files if any(w in p.name for w in words) or set(tags) & set(tags_of(p)))


def main(args: list[str]) -> int:
    try:        # a test output the console cannot show (umlauts on GitHub's Windows, cp1252) must not stop the run (29.11.)
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    jobs = 1
    if "-j" in args:
        i = args.index("-j")
        jobs = max(1, int(args[i + 1]))
        del args[i:i + 2]
    if "--tags" in args:
        all_files = list(HERE.glob("test_*.py"))
        for t, what in TAGS.items():
            print(f"{t:<11} {sum(t in tags_of(p) for p in all_files):3} files  {what}")
        return 0
    tags: list[str] = []
    while "--tag" in args:
        i = args.index("--tag")
        tags += [t.strip() for t in args[i + 1].split(",") if t.strip()]
        del args[i:i + 2]
    unknown = [t for t in tags if t not in TAGS]
    if unknown:
        print("Unknown tag:", ", ".join(unknown), "(python tests/run_all.py --tags lists them)")
        return 2
    if "--changed" in args or "--changed-day" in args:
        since = "next" if "--changed-day" in args else "HEAD"
        args = [a for a in args if a not in ("--changed", "--changed-day")]
        changed = changed_files(since)
        all_files = list(HERE.glob("test_*.py"))
        files, used = changed_selection(changed, all_files)
        if args or tags:                                        # name words and --tag add to the selection
            files = sorted(set(files) | set(pick(all_files, args, tags)))
        shown = ", ".join(used[:12]) + (f" (+{len(used) - 12})" if len(used) > 12 else "")
        print(f"changed since {since}: {len(changed)} files, names {shown or '-'} -> {len(files)} test files")
        if not files:
            print(f"No code changed since {since}: nothing to test.")
            return 0
    else:
        files = pick(list(HERE.glob("test_*.py")), args, tags)
    if not files:
        print("No test file matches:", " ".join(args + tags))
        return 2
    files, skipped = ci_skipped(files)
    for name in skipped:
        print(f"skip {name:<34} on GitHub: {CI_SKIP[name]}")
    failed = []
    secs_of: dict[str, float] = {}
    t_all = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {p: pool.submit(run_one, p) for p in start_order(files, load_times())}
        for p in files:                                         # results are printed in file order
            _p, ok, out, secs = futures[p].result()
            secs_of[p.name] = round(secs, 1)
            print(f"{'ok  ' if ok else 'FAIL'} {p.name:<34} {secs:5.1f} s")
            if not ok:
                failed.append(p.name)
                print("     " + "\n     ".join(out.strip().splitlines()[-12:]))
    save_times(secs_of)
    print(f"\n{len(files) - len(failed)} of {len(files)} test files green in {time.monotonic() - t_all:.0f} s"
          + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
