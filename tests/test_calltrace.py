# tags: start
"""The call trace for hard crashes (calltrace.py, 2.12.): off without the switch file; with it, the last calls land in
the memory-mapped ring and can be read back, oldest first.

    python tests/test_calltrace.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pccomfy import calltrace  # noqa: E402


def marker_function_xyz():
    return len("abc")


def test_off_without_switch():
    d = Path(tempfile.mkdtemp())
    assert calltrace.start(d) is None and not (d / "calltrace.bin").exists()
    print("ok off without switch")


def test_trace_and_read():
    d = Path(tempfile.mkdtemp())
    calltrace.switch_file(d).write_text("", encoding="utf-8")
    path = calltrace.start(d)
    try:
        assert path == d / "calltrace.bin"
        for _ in range(calltrace.SLOTS + 50):          # more calls than slots: the ring wraps
            marker_function_xyz()
    finally:
        calltrace.stop()
    rows = calltrace.read(path, last=calltrace.SLOTS)
    assert len(rows) == calltrace.SLOTS, len(rows)
    assert any("marker_function_xyz" in r for r in rows) and any(" C len " in r for r in rows), rows[-3:]
    nums = [int(r[:10]) for r in rows]
    assert nums == sorted(nums) and nums[-1] - nums[0] == calltrace.SLOTS - 1
    print("ok trace and read")


if __name__ == "__main__":
    test_off_without_switch()
    test_trace_and_read()
    print("ok")
