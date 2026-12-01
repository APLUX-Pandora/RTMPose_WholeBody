# SPDX-License-Identifier: Apache-2.0
"""Input image validation helpers."""

from __future__ import annotations

import os
from typing import Any

import numpy as np
from PIL import Image, ImageOps

MAX_IMAGE_SIDE = 16384


def _validate_size(width: int, height: int) -> None:
    if not (1 <= width <= MAX_IMAGE_SIDE and 1 <= height <= MAX_IMAGE_SIDE):
        raise ValueError(
            f"Image dimensions must be within 1..{MAX_IMAGE_SIDE} px per side; got {width}x{height}"
        )


def prepare_image(image: Any) -> tuple[np.ndarray, tuple[int, int]]:
    """Return a C-contiguous HxWx3 uint8 RGB array and (width, height)."""
    if isinstance(image, (str, os.PathLike)):
        with Image.open(image) as im:
            im = ImageOps.exif_transpose(im)
            width, height = im.size
            _validate_size(width, height)
            rgb = im.convert("RGB")
            arr = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))
            return arr, (width, height)

    if isinstance(image, Image.Image):
        width, height = image.size
        _validate_size(width, height)
        rgb = image.convert("RGB")
        arr = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))
        return arr, (width, height)

    if isinstance(image, np.ndarray):
        if image.dtype != np.uint8:
            raise ValueError(f"numpy image must have dtype uint8; got {image.dtype}")
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError(f"numpy image must have shape (H, W, 3); got {image.shape}")
        height, width = int(image.shape[0]), int(image.shape[1])
        _validate_size(width, height)
        return np.ascontiguousarray(image), (width, height)

    raise TypeError(
        "image must be a file path (str/PathLike), PIL.Image.Image, or HxWx3 uint8 numpy.ndarray"
    )
