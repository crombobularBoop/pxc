# tags: models, mask, prompt, window, queue, workflows, photocraft, moss, multiedit
"""Cross-module assertions for the integrated MOSS BBox and Edit Selection features."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source(path):
    return (ROOT / path).read_text(encoding="utf-8")


def main():
    models = source("pccomfy/models.py")
    gui = source("pccomfy/gui.py")
    modes = source("pccomfy/gui_modes.py")
    prompt = source("pccomfy/gui_prompt.py")
    run = source("pccomfy/gui_run.py")
    bridge = source("pccomfy/bridge.py")
    refslots = source("pccomfy/refslots.py")
    common = source("pccomfy/gui_common.py")

    assert '"bbox_prompt": Mode("moss-image-t2i.json"' in models
    assert '"selection_refine": Mode("moss-selection-refine.json"' in models
    assert '"selection_refine": Mode("krea2-selection-refine.json"' in models
    assert "SELECTION_REFINE_TIP" in models

    assert "self.b_bbox = ttk.Button" in gui
    assert "self.w_selection_denoise = Slider" in gui
    assert "variable=self.v_denoise" in gui

    assert "def open_bbox_editor(self)" in prompt
    assert "BBoxPromptEditor" in prompt
    assert "self.v_mode.get() != \"bbox_prompt\"" in prompt

    assert "def _on_selection_denoise" in modes
    assert "variable=self.v_denoise" in gui
    assert 'want_selection = self.v_mode.get() == "selection_refine"' in modes
    assert "self._on_selection_denoise()" in modes

    assert '"selection_refine"' in common and '("selection_refine", "Edit Selection")' in common
    assert '"bbox_prompt"' in common.split("NO_LLM_MODES =", 1)[1].splitlines()[0]
    assert '("selection", "Edit Selection")' in refslots
    assert "selection_refine" in refslots

    assert 'if self.v_mode.get() == "bbox_prompt":' in run
    assert 'mode != "bbox_prompt" and self._bbox_on()' in run

    assert "selection_denoise_mask" in bridge
    assert "selection_blend_mask" in bridge
    assert "selection_masks.build_masks" in bridge
    assert "source_mask = job.selection_denoise_mask" in bridge
    assert "layer_mask = job.selection_blend_mask" in bridge

    for workflow in ("moss-selection-refine.json", "krea2-selection-refine.json"):
        assert (ROOT / "workflows" / workflow).is_file()
    assert (ROOT / "pccomfy" / "bbox_prompt.py").is_file()
    assert (ROOT / "pccomfy" / "selection_masks.py").is_file()
    print("ALL OK (integrated MOSS BBox and Edit Selection)")


if __name__ == "__main__":
    main()
