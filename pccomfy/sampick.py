"""Pick object (SAM 3, user 25.11.): the clicks and the word of the pick window and how their masks add up. No Tk here.

Every left click adds the thing under it, every right click takes the thing under it away (choice 1A: the same with and
without a word; SAM 3's own negative points are not used, ComfyUI unites them with a word's mask anyway). The word finds
what it names (SAM 3 text: "dog", "cup:2, plate"). Each click and the word are one SAM 3 detection of their own, cached:
a new click computes only its own mask (choice 3A: what is not cached yet goes in one job, the latest state only).
The picture is the one the window shows (the box of the selection, lasso or rectangle, or the whole canvas), scaled down to MAX_SIDE."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from PIL import Image, ImageChops

PICK_WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "sam3-pick.json"
SAM3_FILE = "sam3.1_multiplex_fp16.safetensors"     # the official file (choice 6A); another sam3*.safetensors is taken too
SAM3_NODE = "SAM3_Detect"
MAX_SIDE = 2048         # the picture sent to SAM 3 (it works at 1008 inside; the mask comes back at this size, smooth)
CONTEXT = 0.0           # with a selection: exactly its box, no margin (window test 30.11., user: "Kein Rand"; 40 % before)


def sam3_file(checkpoints) -> str | None:
    """The SAM 3 file ComfyUI has: the official one first, else any other sam3 checkpoint (the int8 one), else None."""
    names = list(checkpoints or ())
    if SAM3_FILE in names:
        return SAM3_FILE
    return next((n for n in names if Path(n.replace("\\", "/")).name.lower().startswith("sam3")), None)


def scale_for(size: tuple[int, int], max_side: int = MAX_SIDE) -> float:
    """The factor the picture is scaled by before it goes to SAM 3 (never up)."""
    return min(1.0, max_side / max(size))


class PickState:
    """The points (x, y in the sent picture, add True/False) and the word; the masks already computed, by item."""

    def __init__(self, size: tuple[int, int]):
        self.size = tuple(size)
        self.points: list[tuple[int, int, bool]] = []
        self.text = ""
        self.cache: dict[tuple, Image.Image] = {}

    @staticmethod
    def point_item(x: int, y: int) -> tuple:
        return ("pt", int(x), int(y))

    @staticmethod
    def text_item(text: str) -> tuple:
        return ("text", " ".join(text.split()))

    def add(self, x: int, y: int, add: bool = True) -> None:
        x = max(0, min(self.size[0] - 1, int(x)))
        y = max(0, min(self.size[1] - 1, int(y)))
        self.points.append((x, y, bool(add)))

    def undo(self) -> bool:
        """Takes the last point away; False when there was none."""
        if not self.points:
            return False
        self.points.pop()
        return True

    def remove_near(self, x: float, y: float, radius: float) -> bool:
        """Takes away the point nearest to (x, y) when it lies within radius (picture px); False when none is that near.
        Right-click on a mark removes it (user 29.11.: "einen punkt mit rechtsklick zu entfernen")."""
        best, dist = None, radius * radius
        for i, (px, py, _) in enumerate(self.points):
            d = (px - x) ** 2 + (py - y) ** 2
            if d <= dist:
                best, dist = i, d
        if best is None:
            return False
        del self.points[best]
        return True

    def clear(self) -> None:
        self.points.clear()
        self.text = ""

    def set_text(self, text: str) -> None:
        self.text = " ".join((text or "").split())

    @property
    def empty(self) -> bool:
        return not self.points and not self.text

    def items(self) -> list[tuple]:
        """Every detection the current state needs (the word first, then the points in their order, each once)."""
        out = [self.text_item(self.text)] if self.text else []
        for x, y, _ in self.points:
            it = self.point_item(x, y)
            if it not in out:
                out.append(it)
        return out

    def needed(self) -> list[tuple]:
        """The detections not computed yet."""
        return [it for it in self.items() if it not in self.cache]

    def store(self, masks: dict) -> None:
        for it, m in masks.items():
            self.cache[it] = binary(m, self.size)

    def combined(self) -> Image.Image | None:
        """The mask of the current state (L, 0/255, the sent picture's size), or None while a needed mask is missing.
        (word ∪ left clicks) minus right clicks; a right click alone selects nothing."""
        if self.needed():
            return None
        out = Image.new("L", self.size, 0)
        if self.text:
            out = ImageChops.lighter(out, self.cache[self.text_item(self.text)])
        for x, y, add in self.points:
            if add:
                out = ImageChops.lighter(out, self.cache[self.point_item(x, y)])
        for x, y, add in self.points:
            if not add:
                out = ImageChops.subtract(out, self.cache[self.point_item(x, y)])
        return out

    def last_click_empty(self) -> bool:
        """The last click found nothing (SAM 3 gives an empty mask when the click lies beside every object)."""
        if not self.points:
            return False
        m = self.cache.get(self.point_item(*self.points[-1][:2]))
        return m is not None and m.getbbox() is None

    def text_empty(self) -> bool:
        m = self.cache.get(self.text_item(self.text)) if self.text else None
        return m is not None and m.getbbox() is None


def binary(mask: Image.Image, size: tuple[int, int] | None = None) -> Image.Image:
    """A mask as L 0/255 (SAM 3 is hard already; this also takes RGB from MaskToImage), at `size` when given."""
    m = mask.convert("L")
    if size is not None and m.size != tuple(size):
        m = m.resize(tuple(size), Image.BILINEAR)
    return m.point(lambda v: 255 if v > 127 else 0)


def build_graph(template: dict, image_name: str, items: list[tuple], ckpt: str) -> tuple[dict, dict]:
    """One job for all `items`: the template's SAM 3 node (pc:sam3), its mask picture and output are copied once per item.
    Returns (graph, {output node id: item})."""
    g = copy.deepcopy(template)
    load = next(k for k, n in g.items() if n["class_type"] == "LoadImage")
    ckpt_node = next(k for k, n in g.items() if n["class_type"] == "CheckpointLoaderSimple")
    det = next(k for k, n in g.items() if n["class_type"] == SAM3_NODE)
    to_img = next(k for k, n in g.items() if n["class_type"] == "MaskToImage")
    out = next(k for k, n in g.items() if n["class_type"] == "PreviewImage")
    enc = next(k for k, n in g.items() if n["class_type"] == "CLIPTextEncode")
    g[load]["inputs"]["image"] = image_name
    g[ckpt_node]["inputs"]["ckpt_name"] = ckpt
    base_det, base_img, base_out, base_enc = (g.pop(k) for k in (det, to_img, out, enc))
    outputs = {}
    nid = max(int(k) for k in template) + 1
    for it in items:
        d = copy.deepcopy(base_det)
        d["inputs"].pop("positive_coords", None)
        d["inputs"].pop("negative_coords", None)
        d["inputs"].pop("conditioning", None)
        if it[0] == "pt":
            d["inputs"]["positive_coords"] = json.dumps([{"x": it[1], "y": it[2]}])
        else:
            e = copy.deepcopy(base_enc)
            e["inputs"]["text"] = it[1]
            g[str(nid)] = e
            d["inputs"]["conditioning"] = [str(nid), 0]
            nid += 1
        g[str(nid)] = d
        i = copy.deepcopy(base_img)
        i["inputs"]["mask"] = [str(nid), 0]
        g[str(nid + 1)] = i
        o = copy.deepcopy(base_out)
        o["inputs"]["images"] = [str(nid + 1), 0]
        g[str(nid + 2)] = o
        outputs[str(nid + 2)] = it
        nid += 3
    return g, outputs
