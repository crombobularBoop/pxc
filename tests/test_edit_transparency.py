# tags: edit, photocraft, queue, qwen
"""Issue pxc #10 (7.12.): Qwen Image 2.1 can draw real transparency; Edit keeps it when a clear part of the result is
see-through, every other result stays opaque as before.

    python tests/test_edit_transparency.py
"""
import io
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from pccomfy import imaging, jobqueue, workflows  # noqa: E402
from pccomfy.bridge import Request  # noqa: E402
from pccomfy.comfy import ComfyUI  # noqa: E402
import test_process_image as P  # noqa: E402
import test_reference_mode as T  # noqa: E402

SIZE = (96, 64)


def cut(alpha=0, share=0.5):
    """An opaque red picture whose left `share` has this alpha (white under it, as a model leaves it)."""
    im = Image.new("RGBA", SIZE, (200, 30, 30, 255))
    im.paste((255, 255, 255, alpha), (0, 0, round(SIZE[0] * share), SIZE[1]))
    return im


def helper_checks():
    assert imaging.edit_result(Image.new("RGB", SIZE)).mode == "RGB"
    out = imaging.edit_result(cut())
    assert out.mode == "RGBA" and out.getpixel((2, 2))[3] == 0 and out.getpixel((90, 2)) == (200, 30, 30, 255)
    assert imaging.edit_result(cut(alpha=240, share=1)).mode == "RGB"      # slightly uneven alpha all over: a normal edit
    assert imaging.edit_result(cut(share=0.01)).mode == "RGB"              # a few stray pixels
    soft = cut()
    soft.paste((1, 2, 3, 252), (60, 0, 70, 64))
    soft.paste((1, 2, 3, 130), (70, 0, 80, 64))
    soft = imaging.edit_result(soft)
    assert soft.getpixel((65, 5))[3] == 255 and soft.getpixel((75, 5))[3] == 130    # solid is solid, a soft edge stays


def run_checks():
    """A whole Edit run from the simulated PhotoCraft: the alpha of the layer it places."""
    srv, fake = P.server()
    try:
        for pic, clear in ((cut(), True), (cut(alpha=240, share=1), False), (Image.new("RGB", SIZE, "red"), False)):
            fake.out_image = lambda n, pic=pic: pic
            pc, _, b = T.make(tempfile.mkdtemp(), with_sel=False)
            b.comfy = ComfyUI(f"http://127.0.0.1:{srv.server_port}")
            req = Request(mode="edit", workflow=str(ROOT / "workflows" / "qwen-image-21-edit.json"), enhance=False)
            req.params = workflows.GenParams(prompt="remove the background", seed=7)
            res = b.run(req)
            alpha = pc._layer(pc.doc, res["layers"][0])["img"].getchannel("A")
            assert alpha.getpixel((10, 60)) == (0 if clear else 255), (clear, alpha.getpixel((10, 60)))
            assert alpha.getpixel((190, 60)) == 255
    finally:
        srv.shutdown()


def queue_checks():
    f = jobqueue.QueueRunner._file_image
    edit, refine = SimpleNamespace(mode="edit"), SimpleNamespace(mode="refine")
    out = f(edit, cut(), (192, 128))
    assert out.mode == "RGBA" and out.size == (192, 128) and out.getpixel((4, 4))[3] == 0
    assert f(refine, cut(), SIZE).mode == "RGB" and f(edit, cut(alpha=240, share=1), SIZE).mode == "RGB"
    # opened as a new document (the picture's document is closed): the file keeps the alpha
    tmp, opened = tempfile.mkdtemp(), []
    pc = SimpleNamespace(open=opened.append)
    q = SimpleNamespace(bridge=SimpleNamespace(exchange=tmp, _tmp=[], pc=SimpleNamespace(connect=lambda: pc)))
    jobqueue.QueueRunner._open_file(q, out, "x")
    with Image.open(Path(tmp) / opened[0]) as im:
        assert im.mode == "RGBA"
    # saved as JPG: the see-through part is white
    from pccomfy import savefile
    data, kw, pil = savefile._encode(out, "jpg")
    data.save(io.BytesIO(), format=pil, **kw)
    assert data.getpixel((4, 4)) == (255, 255, 255)


if __name__ == "__main__":
    helper_checks()
    run_checks()
    queue_checks()
    print("ok")
