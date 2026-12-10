# tags: tools
"""Every test file carries topic tags on its first line ("# tags: window, queue"; user 24.11.: "Tag your tests"), only
tags that tests/run_all.py knows, and `run_all.py --tag` picks by them; `--changed` picks by changed names (user 3.12.,
CLAUDE.md, "Testing": the targeted run).

    python tests/test_test_tags.py
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import run_all  # noqa: E402


def main():
    files = sorted(HERE.glob("test_*.py"))
    untagged = [p.name for p in files if not run_all.tags_of(p)]
    assert not untagged, f"first line '# tags: ...' missing in: {', '.join(untagged)}"
    unknown = sorted({f"{p.name}: {t}" for p in files for t in run_all.tags_of(p) if t not in run_all.TAGS})
    assert not unknown, f"tags not in run_all.TAGS: {unknown}"
    unused = [t for t in run_all.TAGS if not any(t in run_all.tags_of(p) for p in files)]
    assert not unused, f"tags no file carries (remove them from run_all.TAGS): {unused}"

    with tempfile.TemporaryDirectory() as d:
        a, b, c = (Path(d) / n for n in ("test_alpha.py", "test_beta.py", "test_gamma.py"))
        a.write_text("# tags: queue, undo\n'''x'''\n", encoding="utf-8")
        b.write_text("# tags: window\n", encoding="utf-8")
        c.write_text("'''no tags'''\n# tags: queue\n", encoding="utf-8")       # only the first line counts
        assert run_all.tags_of(a) == ["queue", "undo"] and run_all.tags_of(c) == []
        names = lambda ps: [p.name for p in ps]                                  # noqa: E731
        assert names(run_all.pick([a, b, c], [], ["undo"])) == ["test_alpha.py"]
        assert names(run_all.pick([a, b, c], ["gamma"], ["window"])) == ["test_beta.py", "test_gamma.py"], "name OR tag"
        assert names(run_all.pick([c, b, a], [], [])) == ["test_alpha.py", "test_beta.py", "test_gamma.py"], "all"
    assert run_all.main(["--tag", "no-such-tag"]) == 2, "an unknown tag stops the run"

    # A (user 3.12.): --changed picks by names, not by the topic tags of the module (those only by hand with --tag)
    src = "from pccomfy import (\n    bridge,\n    models as m,\n)\nimport pccomfy.jobqueue as jq\nfrom pccomfy.comfy import X\n"
    assert run_all.imported_modules(src) == {"bridge", "models", "jobqueue", "comfy"}, run_all.imported_modules(src)
    diff = "@@ -3,0 +4,2 @@\n+a\n+b\n@@ -9 +11 @@\n-x\n+y\n@@ -20,3 +21,0 @@\n"
    assert run_all.changed_lines(diff) == {4, 5, 11, 21}
    code = ("LIMIT = 3\nclass A:\n    COLS = (1,)\n    def outer(self):\n        def inner():\n            return 1\n"
            "        return 2\n\ndef main():\n    pass\n")
    assert run_all.names_at(code, {6}) == {"inner"}, "the innermost function around the line"
    assert run_all.names_at(code, {7}) == {"outer"}
    assert run_all.names_at(code, {1, 3}) == {"LIMIT", "COLS"}, "constants of the module and of a class"
    assert run_all.names_at(code, {10}) == set(), "main is in every test: no name"
    assert run_all.names_at(code, None) == {"LIMIT", "COLS", "outer", "inner"}, "a new file: all its names"
    with tempfile.TemporaryDirectory() as d:
        names = ("test_q.py", "test_w.py", "test_tool.py", "test_x.py", "test_gui.py", "test_graph.py", "test_far.py")
        a, b, c, e, g, h, far = (Path(d) / n for n in names)
        a.write_text("# tags: queue\nfrom pccomfy import jobqueue\n", encoding="utf-8")
        b.write_text("# tags: window\napp._queue_order(rows)\n", encoding="utf-8")
        c.write_text("# tags: tools\nimport squash_day\n", encoding="utf-8")
        e.write_text("# tags: styles\n", encoding="utf-8")
        g.write_text("# tags: window\nfrom pccomfy import gui\n", encoding="utf-8")
        h.write_text("# tags: workflows\nload('sdxl-t2i.json')\n", encoding="utf-8")
        far.write_text("# tags: queue, window\n", encoding="utf-8")      # same tags, names nothing: never picked
        fs = [a, b, c, e, g, h, far]
        sel = lambda ch, nm=(): [p.name for p in run_all.changed_selection(ch, fs, lambda _n: set(nm))[0]]  # noqa: E731
        assert sel(["pccomfy/jobqueue.py"]) == ["test_q.py"], "its importer, not every test tagged queue"
        assert sel(["pccomfy/gui_queuewin.py"], {"_queue_order"}) == ["test_w.py"], "a test that names the changed method"
        assert sel(["pccomfy/gui.py"]) == [], "gui is imported everywhere: only names pick"
        assert sel(["tools/squash_day.py"]) == ["test_tool.py"], "a test that names the tool"
        assert sel(["tests/live_probe.py"], {"_queue_order"}) == [], "a helper's own names pick nothing, only its name"
        assert sel(["tests/test_x.py"]) == ["test_x.py"], "a changed test runs itself"
        assert sel(["docs/plan/x.md", "PLAN.md"]) == [], "docs only: no test (CLAUDE.md, user 17.11.)"
        assert sel(["workflows/sdxl-t2i.json"]) == ["test_graph.py"], "a graph: the tests that name it"
    assert run_all.changed_files("HEAD") is not None and all(not Path(n).name.startswith("todo") for n in run_all.changed_files())
    print(f"ok: {len(files)} test files tagged with {len(run_all.TAGS)} known tags")


if __name__ == "__main__":
    main()
