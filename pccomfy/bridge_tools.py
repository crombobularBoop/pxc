"""The jobs of the Bridge beside a run (moved out of bridge.py unchanged, tempo plan S3, 24.11.): the feather preview in
Quick Mask mode, the cut-out of the background (reference slots), the Cut out window (SAM 3 clicks and the background removers on the
picked area, 25. and 30.11.) and the descriptions by the text model (LLM button, Describe, the slot tools). Bridge inherits them from BridgeToolsMixin.

The names of bridge.py these methods use are imported at the end of this file: bridge.py imports this module just before its
class Bridge, so the class must already stand here when that happens (the methods look the names up only when they run)."""
from __future__ import annotations

import dataclasses
import json
import uuid
from pathlib import Path

from PIL import Image

from . import imaging, models, refslots, sampick, workflows
from .comfy import ComfyUI
from .photocraft import PhotoCraft, PhotoCraftError


class BridgeToolsMixin:
    # ---------- feather preview ----------

    @property
    def feather_shown(self) -> bool:
        return self._preview is not None

    def show_feather(self, req: Request) -> str:
        """Feather preview: the layer mask the next run would give its result (the same computation), shown in PhotoCraft
        in Quick Mask mode: red where the picture stays, the soft edge as a gradient. The user's selection is saved in a
        channel first and comes back with hide_feather (also at the start of the next run). Called again while it is
        shown (the slider moved), it only computes the mask anew: no second export."""
        pc = self.pc.connect()
        if req.mode == "remove":
            req = dataclasses.replace(req, mode="inpaint", remove=True)
        sess = pc.session()
        orig = sess.get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        name = sess["documents"][orig]["name"]
        if self._preview and (self._preview["doc"], self._preview.get("index")) != (name, orig):
            self.hide_feather()      # another document is active now (two may share a name): end the old preview
        tag = uuid.uuid4().hex[:8]
        try:
            if self._preview:
                mask = self._preview["mask"]
                pc.execute("select.editInQuickMaskMode", {"on": False})
            else:
                quick = self._quick_mask_off()      # the user's own Quick Mask: off first, else the check sees no selection
                if not pc.document().get("hasSelection"):
                    raise BridgeError(QUICK_MASK_NO_SELECTION if quick else
                                      "Select an area first: the preview shows the soft edge the result gets there.")
                _, mask = self._export(orig, tag, need_mask=True)
                if imaging.mask_bbox(mask) is None:
                    raise BridgeError("The selection is empty.")
                channel = f"pccomfy-preview-{tag}"
                pc.execute("select.saveSelection", {"name": channel})
                self._preview = {"doc": name, "index": orig, "channel": channel, "mask": mask}
            W, H = mask.size
            bbox = imaging.mask_bbox(mask)
            region = imaging.grow_box(bbox, (W, H), req.context) if req.mode in ("inpaint", "outpaint") else bbox
            wf_paths = workflows.resolve(req.workflow) if req.workflow else [None]
            lm_mode = effective_layer_mask(req.layer_mask, req.mode, is_editor(wf_paths), True)
            if req.bbox and req.mode == "edit":      # BBOX: the result is the whole canvas, the box (grown) is where it counts
                region = imaging.Box(0, 0, W, H)
                if lm_mode == "soft":
                    shown = imaging.box_margin_mask(bbox, (W, H), BBOX_MARGIN, req.feather_pct, outside=True)
                elif lm_mode == "selection":
                    shown = mask
                else:
                    shown = Image.new("L", (W, H), 255)
            elif lm_mode == "soft" and (req.remove or (is_blend(req) and req.fill_empty == "flat")):   # Qwen with an empty field; Remove (kanten-1B)
                shown = flat_layer_mask(req, mask, region, bbox)
            elif lm_mode == "soft" and is_blend(req):      # Flux 3 with an empty field: the edge its result gets
                shown = imaging.blend_mask(mask, region)
            elif lm_mode == "soft" and req.fill_box and req.mode == "inpaint":    # Flux 3 Fill: the box plus a margin
                shown = imaging.box_margin_mask(bbox, (W, H), BBOX_MARGIN, req.feather_pct).crop(region.pil())
            elif lm_mode == "soft":
                shown = soft_layer_mask(req, wf_paths, mask, region, bbox)
            elif lm_mode == "selection":
                shown = mask.crop(region.pil())
            else:   # no layer mask: the result covers its whole rectangle
                shown = Image.new("L", (region.w, region.h), 255)
            helper_im = Image.new("RGBA", shown.size, (255, 255, 255, 0))
            helper_im.putalpha(shown.convert("L"))
            active = pc.document().get("activeLayer")
            helper = self._place_png(orig, helper_im, region, tag, "feather")
            try:
                pc.execute("select.loadSelection", {"channel": "transparency", "layer": helper})
            finally:
                self._try("layer.delete", {"layer": helper})
                if active is not None:
                    self._try("layer.select", {"layer": active})
            pc.execute("select.editInQuickMaskMode", {"on": True})
        except Exception:
            if self._preview:   # never leave the user with a changed selection
                try:
                    self.hide_feather()
                except (BridgeError, PhotoCraftError):
                    pass
            raise
        finally:
            self._cleanup()
        what = {"soft": "Soft edge", "selection": "Hard edge (layer mask: hard)", "none": "No layer mask: the whole rectangle"}
        return f"{what.get(lm_mode, 'Edge')} shown in red in PhotoCraft. Hide feather or Generate brings your selection back."

    def hide_feather(self) -> str:
        """End the feather preview: Quick Mask off, the user's selection back from its channel, the channel deleted. The
        document that is active stays active."""
        prev, self._preview = self._preview, None
        if not prev:
            return ""
        pc = self.pc.connect()
        sess = pc.session()
        current = sess.get("active")
        # the document by its place first, then by name; several open documents may share a name ("Untitled-1"):
        # the one that really holds the saved selection is it (live finding 28.10.: the first one was taken, the run
        # broke off and the saved selection stayed behind as a channel)
        same = [d["index"] for d in sess.get("documents", []) if d["name"] == prev["doc"]]
        order = ([prev["index"]] if prev.get("index") in same else []) + [i for i in same if i != prev.get("index")]
        doc = None
        for i in order:
            if i != current:
                pc.activate(i)
            try:
                names = [c.get("name") for c in pc.document().get("channels", {}).get("alpha", []) if isinstance(c, dict)]
            except (PhotoCraftError, AttributeError, TypeError):
                names = []
            if prev["channel"] in names:
                doc = i
                break
            if i != current:
                pc.activate(current)
        if doc is None:
            return "Feather preview ended (its document was closed)."
        try:
            self._try("select.editInQuickMaskMode", {"on": False})
            try:
                pc.execute("select.loadSelection", {"channel": prev["channel"]})
            except PhotoCraftError as e:
                raise BridgeError(f"Could not bring your selection back (channel {prev['channel']}): {e}") from None
            self._try("channel.delete", {"channel": prev["channel"]})
        finally:
            if current is not None and doc != current:
                pc.activate(current)
        return "Feather preview off: your selection is back."

    # ---------- cut-out (reference slots) ----------

    def remove_background(self, im: Image.Image, progress: Progress | None = None, workflow: str | Path | None = None,
                          crop: bool = True, model: str = "birefnet", note: str = "", hard: bool = False) -> Image.Image:
        """The picture with its background cut away (RGBA), made by ComfyUI's own background-removal nodes (birefnet-remove-bg.json,
        model `birefnet.safetensors`, or rmbg2-remove-bg.json with `rmbg-2.0.safetensors`, both in models/background_removal;
        `model` is a key of workflows.CUTOUT_MODELS, an explicit `workflow` wins). Used by the reference slots: it needs no PhotoCraft.
        The edge colours are cleaned (imaging.defringe: no bright rim from the old background, 6.11.).
        `crop`: the result ends at the subject (slots); the Cut out window keeps the full size (crop=False).
        RMBG-3.0 (user 30.11.): `note` about the subject switches its writer on, `hard` cuts the matte at 0.5."""
        progress = progress or (lambda f, m, **kw: None)
        self._cancel.clear()
        wf = Path(workflow) if workflow else workflows.cutout_model(model)[3]
        tpl = workflows.load_template(wf)
        name = self.comfy.upload_image(im.convert("RGB") if im.mode not in ("RGB", "RGBA") else im, f"pcc-{uuid.uuid4().hex[:8]}-cut.png")
        graph, out_node = workflows.apply_template(tpl, workflows.GenParams(), name, None)
        if not workflow and model == "rmbg3":
            workflows.rmbg3_options(graph, note, hard)
        progress(0.1, "Cutting out the background")
        hist = self._queue_wait(graph, wf, progress)
        out = self.comfy.output_images(hist, out_node)[0]
        progress(1.0, "Background removed")
        out = imaging.defringe(out.convert("RGBA"))
        return imaging.crop_to_alpha(out) if crop else out      # the picture ends at the subject's outermost pixels (user 1.11.)

    # ---------- the Cut out window (SAM 3 clicks 25.11., one window with the background removers 30.11.) ----------

    def pick_open(self, ckpt: str = sampick.SAM3_FILE) -> dict:
        """Opens a pick: the visible picture of the active document (with a selection only its box, lasso or
        rectangle, without a margin: sampick.CONTEXT, user 30.11.), scaled to sampick.MAX_SIDE, uploaded once. Returns {"image": the picture the
        window shows, "region": where it lies in the document, "selection": bool}. pick_masks and pick_use work on it."""
        self._pick = None
        pc = self.pc.connect()
        sess = pc.session()
        orig = sess.get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        tag = uuid.uuid4().hex[:8]
        try:
            self._quick_mask_off()
            has_sel = bool(pc.document().get("hasSelection"))
            src, mask = self._export(orig, f"{tag}-pick", need_mask=has_sel)
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._cleanup()
        W, H = src.size
        bbox = imaging.mask_bbox(mask) if mask is not None else None
        if bbox is None:
            region = imaging.Box(0, 0, W, H)
        else:
            region = imaging.grow_box(bbox, (W, H), sampick.CONTEXT) if sampick.CONTEXT > 0 else bbox
        full = crop = src.convert("RGB").crop(region.pil())
        f = sampick.scale_for(crop.size)
        if f < 1.0:
            crop = crop.resize((max(1, round(crop.width * f)), max(1, round(crop.height * f))), Image.LANCZOS)
        name = self.comfy.upload_image(crop, f"pcc-{tag}-pick.png")
        self._pick = {"index": orig, "doc": sess["documents"][orig]["name"], "region": region, "size": crop.size,
                      "upload": name, "ckpt": ckpt, "doc_size": (W, H), "full": full}
        return {"image": crop, "region": region, "selection": bbox is not None}

    def pick_masks(self, items: list, progress: Progress | None = None) -> dict:
        """The SAM 3 mask of every item (sampick items: a point or the word) in one job, each at the picture's size."""
        pick = getattr(self, "_pick", None)
        if not pick:
            raise BridgeError("No picture to pick in: open Cut out again.")
        if not items:
            return {}
        progress = progress or (lambda f, m, **kw: None)
        self._cancel.clear()
        tpl = workflows.load_template(sampick.PICK_WORKFLOW)
        graph, outs = sampick.build_graph(tpl, pick["upload"], list(items), pick["ckpt"])
        hist = self._queue_wait(graph, sampick.PICK_WORKFLOW, progress)
        masks = {}
        for node, it in outs.items():
            ims = self.comfy.output_images(hist, node)
            masks[it] = sampick.binary(ims[0], pick["size"])
        return masks

    def pick_cutout(self, model: str, note: str = "", hard: bool = False, progress: Progress | None = None) -> Image.Image:
        """The Cut out window's background removers (user 30.11.): the soft mask of `model` (a key of
        workflows.CUTOUT_MODELS) for the picked area, at its full size (not scaled like SAM 3's picture)."""
        pick = getattr(self, "_pick", None)
        if not pick:
            raise BridgeError("No picture to pick in: open Cut out again.")
        cut = self.remove_background(pick["full"], progress, crop=False, model=model, note=note, hard=hard)
        if cut.size != pick["full"].size:
            raise BridgeError(f"The cut-out has another size than the picture ({cut.size} against {pick['full'].size}).")
        return cut.getchannel("A") if cut.mode == "RGBA" else Image.new("L", cut.size, 255)

    def _pick_mask(self, mask: Image.Image, soft: bool) -> Image.Image:
        """The window's mask at the region's size: SAM 3's hard (choice 5A), a background remover's soft."""
        region = self._pick["region"]
        if not soft:
            return sampick.binary(mask, (region.w, region.h))
        m = mask.convert("L")
        return m if m.size == (region.w, region.h) else m.resize((region.w, region.h), Image.BILINEAR)

    def pick_use(self, mask: Image.Image, soft: bool = False) -> str:
        """The picked mask becomes the selection of the document it was picked in (choice 4A: it replaces the selection;
        PxC's Undo brings the one before back, one snapshot like the scissors). The mask goes back to the region's size,
        hard (choice 5A), as the transparency of a helper layer that is loaded as the selection and deleted again."""
        pick = getattr(self, "_pick", None)
        if not pick:
            raise BridgeError("No picture to pick in: open Cut out again.")
        region = pick["region"]
        m = self._pick_mask(mask, soft)
        if m.getbbox() is None:
            raise BridgeError("Nothing is picked yet: click on the object (or type a word in Find).")
        pc = self.pc.connect()
        sess = pc.session()
        docs = sess.get("documents", [])
        if not (0 <= pick["index"] < len(docs) and docs[pick["index"]]["name"] == pick["doc"]):
            raise BridgeError(f"The document \"{pick['doc']}\" is no longer open in PhotoCraft.")
        if sess.get("active") != pick["index"]:
            pc.activate(pick["index"])
        tag = uuid.uuid4().hex[:8]
        try:
            self._quick_mask_off()
            doc = pc.document()
            if (doc.get("width"), doc.get("height")) != tuple(pick["doc_size"]):
                raise BridgeError("The document changed its size since the pick: open Cut out again.")
            self._snapshot(pick["doc"])
            active = doc.get("activeLayer")
            helper_im = Image.new("RGBA", m.size, (255, 255, 255, 0))
            helper_im.putalpha(m)
            helper = self._place_png(pick["index"], helper_im, region, tag, "pick")
            try:
                pc.execute("select.loadSelection", {"channel": "transparency", "layer": helper})
            finally:
                self._try("layer.delete", {"layer": helper})
                if active is not None:
                    self._try("layer.select", {"layer": active})
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._cleanup()
        return "Object selected in PhotoCraft."

    def pick_layer(self, mask: Image.Image, soft: bool = False) -> str:
        """"Create layer with mask" (user 30.11.): like the scissors, a copy of the visible picture as a new layer on top
        whose editable layer mask is the picked mask (hard, at the region's place, nothing outside it). The user's selection
        stays (_keep_selection); one snapshot makes Undo possible."""
        pick = getattr(self, "_pick", None)
        if not pick:
            raise BridgeError("No picture to pick in: open Cut out again.")
        region = pick["region"]
        m = self._pick_mask(mask, soft)
        if m.getbbox() is None:
            raise BridgeError("Nothing is picked yet: click on the object (or type a word in Find).")
        pc = self.pc.connect()
        sess = pc.session()
        docs = sess.get("documents", [])
        if not (0 <= pick["index"] < len(docs) and docs[pick["index"]]["name"] == pick["doc"]):
            raise BridgeError(f"The document \"{pick['doc']}\" is no longer open in PhotoCraft.")
        if sess.get("active") != pick["index"]:
            pc.activate(pick["index"])
        tag = uuid.uuid4().hex[:8]
        try:
            self._quick_mask_off()
            img, _ = self._export(pick["index"], tag, need_mask=False)
            if img.size != tuple(pick["doc_size"]):
                raise BridgeError("The document changed its size since the pick: open Cut out again.")
            full = Image.new("L", img.size, 0)
            full.paste(m, (region.x, region.y))
            self._snapshot(pick["doc"])
            above = None        # a group on top would take the copy into itself (as with the scissors): out of it, above it
            try:
                top = pc.document()["layers"][0]
                self._try("layer.select", {"layer": top["id"]})
                above = top["id"] if top.get("kind") == "Group" else None
            except (KeyError, IndexError, TypeError, PhotoCraftError):
                pass
            with self._keep_selection(tag, on=True):
                self._import(pick["index"], img, imaging.Box(0, 0, img.width, img.height), "soft", "Picked object",
                             tag, 0, first=True, layer_mask=full, above=above)
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._cleanup()
        return "New layer with the picked object's mask."

    def pick_close(self) -> None:
        self._pick = None

    def canvas_size(self) -> tuple[int, int] | None:
        """The size of the active document in PhotoCraft (the Layout window draws in its shape), None without one."""
        try:
            pc = self.pc.connect()
            if pc.session().get("active") is None:
                return None
            doc = pc.document()
            return int(doc["width"]), int(doc["height"])
        except (PhotoCraftError, KeyError, TypeError, ValueError, OSError):
            return None

    def describe_image(self, im: Image.Image, progress: Progress | None = None, question: str = "",
                       workflow: str | Path | None = None, clip: str = "", seed: int | None = None) -> str:
        """What the picture shows, in a sentence or two, written by the text model of describe-image.json (Qwen 3.5 9B reads
        the picture itself; checked live). `question` replaces the workflow's own request. Used by the reference slots.
        Without a seed the model takes its likeliest words (the same picture gives the same text); with one it samples,
        so another seed gives another description."""
        self._cancel.clear()
        return self._describe(im, progress, question, workflow, clip, seed)

    def _describe(self, im: Image.Image, progress: Progress | None = None, question: str = "",
                  workflow: str | Path | None = None, clip: str = "", seed: int | None = None) -> str:
        """describe_image without resetting Cancel (also used inside a run: Remove names the object first)."""
        progress = progress or (lambda f, m, **kw: None)
        wf = Path(workflow) if workflow else workflows.DESCRIBE_WORKFLOW
        tpl = workflows.load_template(wf)
        small = refslots.prepare_image(im, 32, 768)   # a description needs no more pixels (and ~1 s less)
        name = self.comfy.upload_image(small, f"pcc-{uuid.uuid4().hex[:8]}-describe.png")
        graph, _ = workflows.apply_template(tpl, workflows.GenParams(prompt=question.strip(), clip=clip), name, None)
        if seed is not None:
            workflows.text_sampling(graph, seed)
        progress(0.1, "Describing the picture")
        hist = self._queue_wait(graph, wf, progress)
        text = " ".join(self._vgl_text(graph, hist).split())
        if not text:
            raise BridgeError("The text model returned no description.")
        progress(1.0, "Described")
        return text

    def describe_canvas(self, clip: str = "", progress: Progress | None = None) -> str:
        """The "LLM" button: what the active document shows (all visible layers as one picture), in a sentence or two, written
        by the text model file `clip` (empty: the workflow's own)."""
        pc = self.pc.connect()
        orig = pc.session().get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        tag = uuid.uuid4().hex[:8]
        try:
            src, _ = self._export(orig, f"{tag}-describe", need_mask=False)
            return self.describe_image(imaging.to_rgb(src), progress, clip=clip)
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._cleanup()

    def describe_scene(self, progress: Progress | None = None) -> str:
        """Krea 2 / MOSS Expand (Describe button): the surroundings of the active picture without its main subject, as the
        prompt (SCENE_QUESTION). Only the original is described, not the empty margin: where content_box finds it, else
        where the last Expand of this document put it (its result fills the margin)."""
        pc = self.pc.connect()
        orig = pc.session().get("active")
        if orig is None:
            raise BridgeError("Open a document in PhotoCraft first.")
        tag = uuid.uuid4().hex[:8]
        try:
            src, _ = self._export(orig, f"{tag}-describe", need_mask=False)
            keep = imaging.content_box(src)
            last = self._last_expand
            if keep is None and last and tuple(last["size"]) == src.size:
                keep = last["keep"]
            im = src.crop(keep.pil()) if keep is not None else src
            return self.describe_image(imaging.to_rgb(im), progress, question=SCENE_QUESTION)
        except PhotoCraftError as e:
            raise BridgeError(str(e)) from None
        finally:
            self._cleanup()


from .bridge import (BBOX_MARGIN, QUICK_MASK_NO_SELECTION, SCENE_QUESTION, BridgeError, Progress, Request,  # noqa: E402  (see the module text)
                     effective_layer_mask, is_blend, is_editor, flat_layer_mask, soft_layer_mask)
