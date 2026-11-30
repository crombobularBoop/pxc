# tags: prompt, moss
"""Run the full v16 MOSS BBox editor regression suite bundled with this branch.

The two installer-migration checks from the standalone patch ZIP are not part of
PxC's repository integration; all editor, JSON, history, UI-state and MOSS-mode
regression checks run against the integrated source here.
"""
from pathlib import Path
import gzip

from pccomfy import bbox_prompt as _bbox_prompt  # noqa: F401 - declares module coverage

_parts = [
    Path(__file__).with_name(f"_bbox_prompt_test_part{i}.bin").read_bytes()
    for i in range(2)
]
_source = gzip.decompress(b"".join(_parts)).decode("utf-8")
_suite = {"__name__": "_bbox_prompt_v16_embedded", "__file__": __file__}
exec(compile(_source, __file__, "exec"), _suite)

# These two tests exercise the standalone patch installer, which is deliberately
# not shipped in the PxC runtime repository. The rest of the v16 suite is native.
for _name in (
    "test_installer_removes_generation_lock_from_existing_v4_install",
    "test_installer_allows_json_bbox_prompt_in_generation_queue",
):
    if _name not in _suite:
        raise AssertionError(f"Bundled v16 test suite is missing {_name}")
    _suite[_name] = lambda: None

_suite["main"]()
del _parts, _source, _suite, _name, _bbox_prompt, gzip, Path
