"""Krita-style selection masks for regional img2img refinement.

The denoise mask is expanded and linearly feathered for latent-noise masking.
The composite mask is derived separately by thresholding, eroding and
Gaussian-feathering the denoise mask for the returned layer alpha.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PIL import Image, ImageFilter

SELECTION_FEATHER_PERCENT = 10
SELECTION_MIN_TRANSITION = 32
SELECTION_GROW_OFFSET = 4
SELECTION_BLEND_PX = 25
SELECTION_PADDING_PERCENT = 6
SELECTION_MIN_CONTEXT = 256


@dataclass(frozen=True)
class MaskParameters:
    grow: int
    feather: int
    blend: int

    @property
    def support(self) -> int:
        return self.grow + self.feather // 2


@dataclass(frozen=True)
class SelectionMasks:
    denoise: Image.Image
    composite: Image.Image
    parameters: MaskParameters


def calculate_parameters(
    selection_width: int,
    selection_height: int,
    strength: float,
    *,
    feather_percent: int = SELECTION_FEATHER_PERCENT,
    min_transition: int = SELECTION_MIN_TRANSITION,
    grow_offset: int = SELECTION_GROW_OFFSET,
    blend_px: int = SELECTION_BLEND_PX,
) -> MaskParameters:
    """Mirror Krita's calc_selection_pre_process parameter calculation."""
    width, height = int(selection_width), int(selection_height)
    if width <= 0 or height <= 0:
        raise ValueError("Selection bounds must have positive width and height")
    strength = max(0.0, min(1.0, float(strength)))
    diagonal = math.hypot(width, height)
    feather = int((float(feather_percent) / 100.0) * diagonal * strength)
    feather = max(feather, round(int(min_transition) * strength))
    grow = int(grow_offset) + feather // 2
    blend = min(int(blend_px), grow + feather // 2)
    return MaskParameters(max(0, grow), max(0, feather), max(0, blend))


def context_padding(
    selection_width: int,
    selection_height: int,
    params: MaskParameters,
    context_fraction: float = SELECTION_PADDING_PERCENT / 100.0,
) -> int:
    """Context padding plus fixed offset and complete denoise-mask support."""
    longest = max(int(selection_width), int(selection_height))
    fraction = max(SELECTION_PADDING_PERCENT / 100.0, float(context_fraction))
    relative = round(longest * fraction)
    min_size_pad = max(
        0,
        math.ceil((SELECTION_MIN_CONTEXT - int(selection_width)) / 2),
        math.ceil((SELECTION_MIN_CONTEXT - int(selection_height)) / 2),
    )
    contextual_pad = max(relative + SELECTION_GROW_OFFSET, min_size_pad)
    return contextual_pad + params.support + 1


def _odd(size: int) -> int:
    return size + 1 if size > 0 and size % 2 == 0 else size


def _morph(mask: np.ndarray, radius: int, *, dilate: bool) -> np.ndarray:
    """Square binary dilation/erosion with ComfyUI Inpaint Nodes' edge rules."""
    radius = max(0, int(radius))
    binary = np.asarray(mask, dtype=bool)
    if radius == 0:
        return binary.copy()
    fill = 0 if dilate else 255
    padded = np.pad(
        binary.astype(np.uint8) * 255,
        ((radius, radius), (radius, radius)),
        mode="constant",
        constant_values=fill,
    )
    image = Image.fromarray(padded, mode="L")
    size = radius * 2 + 1
    filtered = image.filter(ImageFilter.MaxFilter(size) if dilate else ImageFilter.MinFilter(size))
    cropped = np.asarray(filtered.crop((radius, radius, radius + binary.shape[1], radius + binary.shape[0])))
    return cropped > 0 if dilate else cropped >= 255


def _kernel(size: int, kind: str) -> np.ndarray:
    size = _odd(max(0, int(size)))
    if size <= 2:
        return np.ones(1, dtype=np.float32)
    if kind == "linear":
        if size == 3:
            weights = np.ones(3, dtype=np.float32)
        else:
            half = size // 2
            left = np.linspace(1.0 / half, (half - 1.0) / half, half, dtype=np.float32)
            weights = np.concatenate((left, np.ones(1, dtype=np.float32), left[::-1]))
    elif kind == "gaussian":
        sigma = 0.3 * (size - 1) + 0.8
        x = np.arange(-(size // 2), size // 2 + 1, dtype=np.float32)
        weights = np.exp(-(x * x) / (2.0 * sigma * sigma))
    else:
        raise ValueError(f"Unknown mask blur kernel: {kind}")
    total = float(weights.sum())
    return weights / total if total else np.ones(1, dtype=np.float32)


def _blur(mask: np.ndarray, size: int, *, kind: str) -> np.ndarray:
    """Separable blur with reflect padding, matching Krita's Comfy nodes."""
    weights = _kernel(size, kind)
    if len(weights) <= 1:
        return np.asarray(mask, dtype=np.float32).copy()
    radius = len(weights) // 2
    array = np.asarray(mask, dtype=np.float32)

    def convolve_axis(source: np.ndarray, axis: int) -> np.ndarray:
        pad_width = [(0, 0)] * source.ndim
        pad_width[axis] = (radius, radius)
        mode = "reflect" if source.shape[axis] > 1 else "edge"
        padded = np.pad(source, pad_width, mode=mode)
        if len(weights) <= 31:
            moved = np.moveaxis(padded, axis, -1)
            out = np.apply_along_axis(lambda row: np.convolve(row, weights, mode="valid"), -1, moved)
            return np.moveaxis(out, -1, axis)
        full_length = padded.shape[axis] + len(weights) - 1
        nfft = 1 << (full_length - 1).bit_length()
        spectrum = np.fft.rfft(padded, n=nfft, axis=axis)
        kernel_spectrum = np.fft.rfft(weights, n=nfft)
        shape = [1] * source.ndim
        shape[axis] = kernel_spectrum.shape[0]
        full = np.fft.irfft(spectrum * kernel_spectrum.reshape(shape), n=nfft, axis=axis)
        indices = np.arange(len(weights) - 1, len(weights) - 1 + source.shape[axis])
        return np.take(full, indices, axis=axis).astype(np.float32, copy=False)

    return convolve_axis(convolve_axis(array, 1), 0)


def build_masks(
    selection: Image.Image,
    strength: float,
    *,
    params: MaskParameters | None = None,
) -> SelectionMasks:
    """Build the latent denoise mask and final layer-composite mask."""
    source = selection.convert("L")
    original = np.asarray(source, dtype=np.uint8)
    if params is None:
        bounds = source.getbbox()
        if bounds is None:
            raise ValueError("The selection mask is empty")
        params = calculate_parameters(bounds[2] - bounds[0], bounds[3] - bounds[1], strength)
    if not np.any(original):
        raise ValueError("The selection mask is empty")

    grown = _morph(original > 0, params.grow, dilate=True).astype(np.float32) * 255.0
    denoise = _blur(grown, params.feather, kind="linear") if params.feather > 0 else grown
    denoise_u8 = np.clip(np.rint(denoise), 0, 255).astype(np.uint8)

    nonzero = denoise > 0.0
    eroded = _morph(nonzero, params.blend // 2, dilate=False).astype(np.float32) * 255.0
    composite = _blur(eroded, params.blend, kind="gaussian") if params.blend > 0 else eroded
    composite_u8 = np.clip(np.rint(composite), 0, 255).astype(np.uint8)

    return SelectionMasks(
        denoise=Image.fromarray(denoise_u8, mode="L"),
        composite=Image.fromarray(composite_u8, mode="L"),
        parameters=params,
    )
