# tags: prompt, moss
"""Regression tests for the integrated MOSS JSON/BBox prompt editor."""
import json

from pccomfy import bbox_prompt


def main():
    width, height = 512, 384
    state = bbox_prompt.empty_state(width, height)
    assert state["width"] == width and state["height"] == height

    bbox = bbox_prompt.bbox_from_canvas_edges(80, 40, 260, 300, width, height)
    assert bbox_prompt.bbox_to_canvas_edges(bbox, width, height) == (80.0, 40.0, 260.0, 300.0)

    state["summary"]["caption"] = "A quiet street"
    state["items"] = [{
        "label": "object",
        "caption": "A red bicycle",
        "tags": ["bicycle", "red"],
        "bbox": bbox,
        "locked": True,
        "visible": False,
        "include_in_prompt": True,
    }]
    prompt = bbox_prompt.build_prompt(state)
    payload = json.loads(prompt)
    assert payload["bbox_coord_space"] == "abs_centralized"
    assert payload["bbox_format"] == "yxyx"
    assert payload["items"][0]["bbox"] == bbox
    assert "locked" not in payload["items"][0]
    assert "visible" not in payload["items"][0]

    restored = bbox_prompt.parse_prompt(prompt, width, height)
    assert restored is not None
    assert restored["summary"]["caption"] == "A quiet street"
    assert restored["items"][0]["bbox"] == bbox
    assert restored["items"][0]["locked"] is False
    assert restored["items"][0]["visible"] is True

    assert bbox_prompt.parse_prompt("not JSON", width, height) is None
    print("ALL OK (MOSS JSON/BBox prompt editor)")


if __name__ == "__main__":
    main()
