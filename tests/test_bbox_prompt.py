# tags: prompt, moss
"""Regression tests for the integrated MOSS JSON/BBox prompt editor."""
import json

from pccomfy import bbox_prompt


def main():
    width, height = 512, 384
    state = bbox_prompt.empty_state(width, height)
    prompt = bbox_prompt.build_prompt(state, width, height)
    payload = json.loads(prompt)

    assert payload["bbox_coord_space"] == "abs_centralized"
    assert payload["bbox_format"] == "yxyx"
    assert isinstance(payload["summary"], dict)
    assert isinstance(payload["items"], list)

    restored = bbox_prompt.parse_prompt(prompt, width, height)
    assert restored is not None
    assert restored["width"] == width
    assert restored["height"] == height

    assert bbox_prompt.parse_prompt("not JSON", width, height) is None
    print("ALL OK (MOSS JSON/BBox prompt editor)")


if __name__ == "__main__":
    main()
