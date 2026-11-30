# tags: workflows, mask
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def links_resolve(graph):
    return all(
        str(value[0]) in graph
        for node in graph.values()
        for value in node.get("inputs", {}).values()
        if isinstance(value, list) and value
    )


def main():
    for name in ("krea2-selection-refine.json", "moss-selection-refine.json"):
        graph = json.loads((ROOT / "workflows" / name).read_text(encoding="utf-8"))
        assert links_resolve(graph), name
        tagged = {node.get("_meta", {}).get("title", "").lower(): node for node in graph.values()}
        assert any("pc:image" in title for title in tagged), name
        assert any("pc:mask" in title for title in tagged), name
        assert any("pc:prompt" in title for title in tagged), name
        sampler = next(node for node in graph.values() if "pc:sampler" in node.get("_meta", {}).get("title", ""))
        assert sampler["class_type"] == "KSampler" and sampler["inputs"]["denoise"] == 0.6, name
        assert any(node["class_type"] == "SetLatentNoiseMask" for node in graph.values()), name
        assert not any(node["class_type"] == "ImageCompositeMasked" for node in graph.values()), name
        output = next(node for node in graph.values() if "pc:output" in node.get("_meta", {}).get("title", ""))
        assert output["inputs"]["images"][0] == "50", name
    print("ALL OK (selection-refinement workflows)")


if __name__ == "__main__":
    main()
