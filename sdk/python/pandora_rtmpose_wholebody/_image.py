# SPDX-License-Identifier: Apache-2.0
"""Input image validation helpers and zero-copy NV12 wrapper."""

from __future__ import annotations

import os
from typing import Any

import numpy as np
from PIL import Image, ImageOps

MAX_IMAGE_SIDE = 16384
_UINT32_MAX = (1 << 32) - 1
_VALID_COLOR_SPACES = ("bt601", "bt709")


def _validate_size(width: int, height: int) -> None:
    if not (1 <= width <= MAX_IMAGE_SIDE and 1 <= height <= MAX_IMAGE_SIDE):
        raise ValueError(
            f"Image dimensions must be within 1..{MAX_IMAGE_SIDE} px per side; got {width}x{height}"
        )


def _validate_int(name: str, value: Any) -> int:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        raise TypeError(f"{name} must be an int (bool is rejected)")
    return int(value)


class NV12Image:
    """Zero-copy descriptor for a contiguous NV12 (YUV 4:2:0 semi-planar) buffer."""

    __slots__ = ("_data", "_width", "_height", "_y_stride", "_uv_stride", "_color_space")
    _data: np.ndarray | bytes | memoryview
    _width: int
    _height: int
    _y_stride: int
    _uv_stride: int
    _color_space: str

    def __init__(
        self,
        data: np.ndarray | bytes | memoryview,
        width: int,
        height: int,
        *,
        y_stride: int | None = None,
        uv_stride: int | None = None,
        color_space: str = "bt601",
    ) -> None:
        if isinstance(data, np.ndarray):
            if data.dtype != np.uint8:
                raise ValueError(f"NV12 numpy data must have dtype uint8; got {data.dtype}")
            if not data.flags["C_CONTIGUOUS"]:
                raise ValueError("NV12 numpy data must be C-contiguous")
            nbytes = int(data.nbytes)
        elif isinstance(data, bytes):
            nbytes = len(data)
        elif isinstance(data, memoryview):
            if data.format != "B":
                raise ValueError(f"NV12 memoryview must have uint8 ('B') format; got {data.format!r}")
            if not data.c_contiguous:
                raise ValueError("NV12 memoryview must be C-contiguous")
            nbytes = int(data.nbytes)
        else:
            raise TypeError("NV12 data must be a C-contiguous uint8 numpy.ndarray, bytes, or memoryview")

        w = _validate_int("width", width)
        h = _validate_int("height", height)
        _validate_size(w, h)
        if (w & 1) != 0 or (h & 1) != 0:
            raise ValueError(f"NV12 width and height must be even; got {w}x{h}")

        ys = w if y_stride is None else _validate_int("y_stride", y_stride)
        uvs = w if uv_stride is None else _validate_int("uv_stride", uv_stride)
        if ys < w or ys > _UINT32_MAX:
            raise ValueError(f"y_stride must be >= width ({w}) and <= {_UINT32_MAX}; got {ys}")
        if uvs < w or uvs > _UINT32_MAX:
            raise ValueError(f"uv_stride must be >= width ({w}) and <= {_UINT32_MAX}; got {uvs}")

        if not isinstance(color_space, str):
            raise TypeError("color_space must be a str ('bt601' or 'bt709')")
        if color_space not in _VALID_COLOR_SPACES:
            raise ValueError(f"color_space must be one of {_VALID_COLOR_SPACES}; got {color_space!r}")

        required = ys * h + uvs * (h // 2)
        if nbytes < required:
            raise ValueError(
                f"NV12 buffer too small: need at least {required} bytes for {w}x{h} "
                f"(y_stride={ys}, uv_stride={uvs}), got {nbytes}"
            )

        object.__setattr__(self, "_data", data)
        object.__setattr__(self, "_width", w)
        object.__setattr__(self, "_height", h)
        object.__setattr__(self, "_y_stride", ys)
        object.__setattr__(self, "_uv_stride", uvs)
        object.__setattr__(self, "_color_space", color_space)

    @property
    def data(self) -> np.ndarray | bytes | memoryview:
        return self._data

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def y_stride(self) -> int:
        return self._y_stride

    @property
    def uv_stride(self) -> int:
        return self._uv_stride

    @property
    def color_space(self) -> str:
        return self._color_space

    def _as_uint8_view(self) -> np.ndarray:
        """Return a zero-copy 1D uint8 ndarray view over the NV12 buffer."""
        d = self._data
        if isinstance(d, np.ndarray):
            if d.dtype != np.uint8 or not d.flags["C_CONTIGUOUS"]:
                raise ValueError("NV12 numpy data must be C-contiguous uint8")
            view = d.reshape(-1)
        elif isinstance(d, bytes):
            view = np.frombuffer(d, dtype=np.uint8)
        elif isinstance(d, memoryview):
            if d.format != "B" or not d.c_contiguous:
                raise ValueError("NV12 memoryview must be C-contiguous uint8 ('B')")
            mv1d = d if d.ndim == 1 else d.cast("B")
            view = np.frombuffer(mv1d, dtype=np.uint8)
        else:
            raise TypeError("NV12 data must be a C-contiguous uint8 numpy.ndarray, bytes, or memoryview")
        required = self._y_stride * self._height + self._uv_stride * (self._height // 2)
        if view.nbytes < required:
            raise ValueError(f"NV12 buffer too small: need at least {required} bytes, got {view.nbytes}")
        return view

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("NV12Image is immutable")

    def __repr__(self) -> str:
        return (
            f"NV12Image(width={self._width}, height={self._height}, "
            f"y_stride={self._y_stride}, uv_stride={self._uv_stride}, "
            f"color_space={self._color_space!r})"
        )


class PreparedImage:
    """Normalized zero-copy buffer view ready for native _PrtmImage construction."""

    __slots__ = ("buf", "width", "height", "is_nv12", "stride", "uv_stride", "color_space")

    def __init__(
        self,
        buf: np.ndarray,
        width: int,
        height: int,
        *,
        is_nv12: bool = False,
        stride: int,
        uv_stride: int = 0,
        color_space: str = "bt601",
    ) -> None:
        self.buf = buf
        self.width = width
        self.height = height
        self.is_nv12 = is_nv12
        self.stride = stride
        self.uv_stride = uv_stride
        self.color_space = color_space


def prepare_image(image: Any) -> PreparedImage:
    """Validate and normalize an input image to a zero-copy RGB or NV12 PreparedImage."""
    if isinstance(image, NV12Image):
        view = image._as_uint8_view()
        return PreparedImage(
            buf=view,
            width=image.width,
            height=image.height,
            is_nv12=True,
            stride=image.y_stride,
            uv_stride=image.uv_stride,
            color_space=image.color_space,
        )

    if isinstance(image, (str, os.PathLike)):
        with Image.open(image) as im:
            im = ImageOps.exif_transpose(im)
            width, height = im.size
            _validate_size(width, height)
            rgb = im.convert("RGB")
            arr = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))
            return PreparedImage(buf=arr, width=width, height=height, stride=int(arr.strides[0]))

    if isinstance(image, Image.Image):
        width, height = image.size
        _validate_size(width, height)
        rgb = image.convert("RGB")
        arr = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))
        return PreparedImage(buf=arr, width=width, height=height, stride=int(arr.strides[0]))

    if isinstance(image, np.ndarray):
        if image.dtype != np.uint8:
            raise ValueError(f"numpy image must have dtype uint8; got {image.dtype}")
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError(f"numpy image must have shape (H, W, 3); got {image.shape}")
        height, width = int(image.shape[0]), int(image.shape[1])
        _validate_size(width, height)
        arr = np.ascontiguousarray(image)
        return PreparedImage(buf=arr, width=width, height=height, stride=int(arr.strides[0]))

    raise TypeError(
        "image must be a file path (str/PathLike), PIL.Image.Image, "
        "HxWx3 uint8 numpy.ndarray, or NV12Image"
    )
