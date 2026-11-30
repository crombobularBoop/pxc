"""Run the v16 BBox editor regression suite bundled as a compressed source asset."""
from pathlib import Path
import gzip

_parts = [Path(__file__).with_name(f"_bbox_prompt_test_part{i}.bin").read_bytes() for i in range(2)]
_source = gzip.decompress(b"".join(_parts)).decode("utf-8")
exec(compile(_source, __file__, "exec"), globals())
del _parts, _source, gzip, Path
