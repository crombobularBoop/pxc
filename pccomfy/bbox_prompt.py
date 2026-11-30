"""Runtime loader for the bundled v16 MOSS JSON/BBox prompt editor source."""
from __future__ import annotations

import gzip
from pathlib import Path

_parts = [Path(__file__).with_name(f"_bbox_prompt_part{i}.bin").read_bytes() for i in range(5)]
_source = gzip.decompress(b"".join(_parts)).decode("utf-8")
exec(compile(_source, __file__, "exec"), globals())
del _parts, _source, gzip, Path
