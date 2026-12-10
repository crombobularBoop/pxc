# tags: prompt, moss, ideogram
"""Structured BBox prompts are supported by MOSS and Ideogram 4.6 routes."""
from pathlib import Path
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
    state["items"] = [{"label": "object", "caption": "chair", "bbox": [-120, -180, 120, 180]}]
    prompt = bbox_prompt.build_prompt(state, 1024, 768)
    assert bbox_prompt.is_bbox_prompt(prompt)
    assert bbox_prompt.parse_prompt(prompt, 1024, 768) is not None
    assert not bbox_prompt.is_bbox_prompt("ordinary prompt text")

    assert "txt2img" in models.IDEOGRAM46.modes and "edit" in models.IDEOGRAM46.modes
    assert models.MOSS.modes["bbox_prompt"].run_as == "txt2img"

    # Both Ideogram graphs route their pc:prompt node through Magic Prompt. The
    # standard no-enhancement path therefore forwards the editor JSON as typed.
    for name in ("ideogram46-t2i.json", "ideogram46-edit.json"):
        graph = workflows.load_template(ROOT / "workflows" / name)
        assert workflows.prompt_writers(graph)
        bypassed = workflows.bypass_prompt_writer(graph, prompt)
        assert not workflows.prompt_writers(bypassed)


if __name__ == "__main__":
    main()
