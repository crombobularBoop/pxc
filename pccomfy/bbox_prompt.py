"""Runtime loader for the bundled v16 MOSS JSON/BBox prompt editor source."""
from __future__ import annotations

import gzip
import linecache
from pathlib import Path

_parts = [Path(__file__).with_name(f"_bbox_prompt_part{i}.bin").read_bytes() for i in range(5)]
_source = gzip.decompress(b"".join(_parts)).decode("utf-8")
# Preserve inspect.getsource() support for the loaded editor classes/functions.
linecache.cache[__file__] = (len(_source), None, _source.splitlines(keepends=True), __file__)
exec(compile(_source, __file__, "exec"), globals())
del _parts, _source, gzip, linecache  # Path is used by the bundled editor's file-backed helpers at runtime.
