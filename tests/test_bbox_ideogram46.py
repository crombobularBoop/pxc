# tags: prompt, moss, ideogram
"""Structured BBox prompts are supported by MOSS and Ideogram 4.6 routes."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pccomfy import bbox_prompt, models, workflows  # noqa: E402


def main():
    assert bbox_prompt.supports_bbox_editor("moss", "bbox_prompt")
    assert bbox_prompt.supports_bbox_editor("ideogram46", "txt2img")
    assert bbox_prompt.supports_bbox_editor("ideogram46", "edit")
    assert not bbox_prompt.supports_bbox_editor("ideogram46", "layout")
    assert not bbox_prompt.supports_bbox_editor("moss", "txt2img")

    state = bbox_prompt.empty_state(1024, 768)
    state["summary"]["caption"] = "A room"
    state["items"] = [
        {"label": "object", "caption": "chair", "bbox": [-120, -180, 120, 180]},
        {"label": "text", "caption": "a red sign", "text": "OPEN", "bbox": [-20, 100, 60, 300]},
    ]
    moss_prompt = bbox_prompt.build_prompt(state, 1024, 768)
    assert bbox_prompt.is_bbox_prompt(moss_prompt)
    assert bbox_prompt.parse_prompt(moss_prompt, 1024, 768) is not None

    t2i_prompt = bbox_prompt.build_ideogram46_prompt(state, 1024, 768, "txt2img")
    t2i = json.loads(t2i_prompt)
    elements = t2i["compositional_deconstruction"]["elements"]
    assert t2i["high_level_description"] == "A room"
    assert elements[0]["bbox"] == [344, 324, 656, 676]
    assert elements[1]["type"] == "text" and elements[1]["text"] == "OPEN"
    assert bbox_prompt.is_ideogram46_bbox_prompt(t2i_prompt, "txt2img")
    assert not bbox_prompt.is_ideogram46_bbox_prompt(t2i_prompt, "edit")

    edit_prompt = bbox_prompt.build_ideogram46_prompt(state, 1024, 768, "edit")
    edit = json.loads(edit_prompt)["instruction_caption"]
    assert edit["high_level_instruction"] == "A room"
    assert edit["content_change_instructions"][0]["bbox"] == [344, 324, 656, 676]
    assert edit["content_change_instructions"][1]["type"] == "text"
    assert edit["content_that_stay_the_same"] == []
    assert bbox_prompt.is_ideogram46_bbox_prompt(edit_prompt, "edit")
    assert not bbox_prompt.is_ideogram46_bbox_prompt(edit_prompt, "txt2img")
    assert not bbox_prompt.is_ideogram46_bbox_prompt("ordinary prompt text", "edit")

    assert "txt2img" in models.IDEOGRAM46.modes and "edit" in models.IDEOGRAM46.modes
    assert models.MOSS.modes["bbox_prompt"].run_as == "txt2img"

    # Both Ideogram graphs route their writer output into the encoder. The
    # no-enhancement path strips Magic Prompt and feeds the structured JSON in directly.
    for name, prompt in (("ideogram46-t2i.json", t2i_prompt), ("ideogram46-edit.json", edit_prompt)):
        graph = workflows.load_template(ROOT / "workflows" / name)
        assert workflows.prompt_writers(graph)
        bypassed = workflows.bypass_prompt_writer(graph, prompt)
        assert not workflows.prompt_writers(bypassed)
        encoder = next(node for node in bypassed.values() if node["class_type"] == "CLIPTextEncode")
        assert encoder["inputs"]["text"] == prompt


if __name__ == "__main__":
    main()
