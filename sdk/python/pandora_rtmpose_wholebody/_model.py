# SPDX-License-Identifier: Apache-2.0
"""ctypes binding to libpandora_rtmpose.so (built-in RTMDet person detector + RTMPose WholeBody)."""

from __future__ import annotations

import ctypes as _C
import math
import os
from functools import lru_cache
from pathlib import Path
import threading
from typing import Any, Iterator, Sequence, overload

import numpy as np

from ._image import PreparedImage, prepare_image
from ._runtime import Runtime, load_library as _load_runtime_library

_PRTM_OK = 0
_PRTM_INVALID_ARGUMENT = -1
_PRTM_MODEL_ERROR = -2
_PRTM_BACKEND_ERROR = -3
_PRTM_STATE_ERROR = -4
_PRTM_INTERNAL_ERROR = -5

_PRTM_FORMAT_RGB = 0
_PRTM_FORMAT_NV12 = 2
_PRTM_COLOR_BT601 = 0
_PRTM_COLOR_BT709 = 1
_PRTM_MAX_BATCH = 32


class _PrtmImage(_C.Structure):
    _fields_ = [
        ("format", _C.c_int),
        ("width", _C.c_uint32),
        ("height", _C.c_uint32),
        ("data", _C.POINTER(_C.c_uint8)),
        ("stride", _C.c_uint32),
        ("uv", _C.POINTER(_C.c_uint8)),
        ("uv_stride", _C.c_uint32),
        ("color", _C.c_int),
    ]


class _PrtmBbox(_C.Structure):
    _fields_ = [
        ("x1", _C.c_float),
        ("y1", _C.c_float),
        ("x2", _C.c_float),
        ("y2", _C.c_float),
    ]


class _PrtmPose(_C.Structure):
    _fields_ = [
        ("keypoints", _C.POINTER(_C.c_float)),
        ("scores", _C.POINTER(_C.c_float)),
        ("capacity", _C.c_uint32),
        ("num_keypoints", _C.c_uint32),
    ]


class _PrtmModelInfo(_C.Structure):
    _fields_ = [
        ("input_width", _C.c_uint32),
        ("input_height", _C.c_uint32),
        ("num_keypoints", _C.c_uint32),
        ("simcc_split_ratio", _C.c_float),
        ("name", _C.c_char_p),
        ("precision", _C.c_char_p),
        ("target", _C.c_char_p),
    ]


class _PrtmDetBox(_C.Structure):
    _fields_ = [
        ("x1", _C.c_float),
        ("y1", _C.c_float),
        ("x2", _C.c_float),
        ("y2", _C.c_float),
        ("score", _C.c_float),
    ]


class _PrtmDetList(_C.Structure):
    _fields_ = [
        ("boxes", _C.POINTER(_PrtmDetBox)),
        ("capacity", _C.c_uint32),
        ("count", _C.c_uint32),
    ]


class _PrtmDetectorInfo(_C.Structure):
    _fields_ = [
        ("input_width", _C.c_uint32),
        ("input_height", _C.c_uint32),
        ("default_score_threshold", _C.c_float),
        ("default_iou_threshold", _C.c_float),
        ("name", _C.c_char_p),
        ("precision", _C.c_char_p),
        ("target", _C.c_char_p),
    ]


def _find_native_library() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "lib" / "libpandora_rtmpose.so",
        here.parent.parent / "lib" / "libpandora_rtmpose.so",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise OSError(f"libpandora_rtmpose.so not found in {[str(c) for c in candidates]}")


@lru_cache(maxsize=1)
def _native() -> _C.CDLL:
    _load_runtime_library()
    lib = _C.CDLL(str(_find_native_library()))

    lib.prtm_version.argtypes = []
    lib.prtm_version.restype = _C.c_char_p

    lib.prtm_last_error.argtypes = []
    lib.prtm_last_error.restype = _C.c_char_p

    lib.prtm_last_inference_ms.argtypes = []
    lib.prtm_last_inference_ms.restype = _C.c_double

    lib.prtm_open.argtypes = [_C.c_char_p, _C.c_char_p, _C.c_void_p, _C.POINTER(_C.c_void_p)]
    lib.prtm_open.restype = _C.c_int

    lib.prtm_model_info.argtypes = [_C.c_void_p, _C.POINTER(_PrtmModelInfo)]
    lib.prtm_model_info.restype = _C.c_int

    lib.prtm_keypoint_name.argtypes = [_C.c_void_p, _C.c_uint32]
    lib.prtm_keypoint_name.restype = _C.c_char_p

    lib.prtm_estimate_batch.argtypes = [
        _C.c_void_p,
        _C.POINTER(_PrtmImage),
        _C.POINTER(_PrtmBbox),
        _C.c_size_t,
        _C.POINTER(_PrtmPose),
    ]
    lib.prtm_estimate_batch.restype = _C.c_int

    lib.prtm_close.argtypes = [_C.c_void_p]
    lib.prtm_close.restype = _C.c_int

    lib.prtm_detector_open.argtypes = [_C.c_char_p, _C.c_char_p, _C.c_void_p, _C.POINTER(_C.c_void_p)]
    lib.prtm_detector_open.restype = _C.c_int

    lib.prtm_detector_info.argtypes = [_C.c_void_p, _C.POINTER(_PrtmDetectorInfo)]
    lib.prtm_detector_info.restype = _C.c_int

    lib.prtm_detector_detect_batch.argtypes = [
        _C.c_void_p,
        _C.POINTER(_PrtmImage),
        _C.c_size_t,
        _C.c_float,
        _C.c_float,
        _C.c_uint32,
        _C.POINTER(_PrtmDetList),
    ]
    lib.prtm_detector_detect_batch.restype = _C.c_int

    lib.prtm_detector_close.argtypes = [_C.c_void_p]
    lib.prtm_detector_close.restype = _C.c_int
    return lib


def _raise_for_rc(lib: _C.CDLL, rc: int) -> None:
    if rc == _PRTM_OK:
        return
    raw = lib.prtm_last_error()
    msg = raw.decode("utf-8", "replace") if raw else f"native error ({rc})"
    if rc == _PRTM_INVALID_ARGUMENT:
        raise ValueError(msg)
    if rc == _PRTM_MODEL_ERROR:
        raise OSError(msg)
    raise RuntimeError(msg)


def _validate_threshold(name: str, value: Any, low_open: bool, high_open: bool) -> float:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise TypeError(f"{name} must be a real number")
    fv = float(value)
    if not math.isfinite(fv):
        raise ValueError(f"{name} must be finite")
    lo_ok = fv > 0.0 if low_open else fv >= 0.0
    hi_ok = fv < 1.0 if high_open else fv <= 1.0
    if not (lo_ok and hi_ok):
        bounds = f"{'(' if low_open else '['}0, 1{')' if high_open else ']'}"
        raise ValueError(f"{name} must be in {bounds}; got {fv}")
    return fv


def _validate_max_detections(value: Any) -> int:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        raise TypeError("max_detections must be an int (bool is rejected)")
    iv = int(value)
    if not (1 <= iv <= 300):
        raise ValueError(f"max_detections must be in 1..300; got {iv}")
    return iv


def _normalize_boxes(raw_boxes: Any) -> list[tuple[float, float, float, float]]:
    """Validate and convert an image's boxes to a list of (x1, y1, x2, y2) float tuples."""
    if isinstance(raw_boxes, np.ndarray):
        if raw_boxes.dtype == np.bool_:
            raise TypeError("boxes must contain real numbers, not booleans")
        if raw_boxes.size == 0:
            if raw_boxes.ndim == 1 or (raw_boxes.ndim == 2 and raw_boxes.shape[1] == 4):
                return []
            raise ValueError(f"Empty boxes array must have shape (0, 4) or (0,); got {raw_boxes.shape}")
        if raw_boxes.ndim != 2 or raw_boxes.shape[1] != 4:
            raise ValueError(f"boxes array must have shape (N, 4) with [x1, y1, x2, y2]; got {raw_boxes.shape}")
        if not np.issubdtype(raw_boxes.dtype, np.number):
            raise TypeError("boxes must contain real numbers")
        arr = np.asarray(raw_boxes, dtype=np.float64)
        if not np.all(np.isfinite(arr)):
            raise ValueError("boxes coordinates must be finite")
        result: list[tuple[float, float, float, float]] = []
        for idx, row in enumerate(arr):
            x1, y1, x2, y2 = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            if x2 <= x1 or y2 <= y1:
                raise ValueError(f"boxes[{idx}] must satisfy x2 > x1 and y2 > y1; got {(x1, y1, x2, y2)}")
            result.append((x1, y1, x2, y2))
        return result

    if isinstance(raw_boxes, (str, bytes, bytearray)) or not isinstance(raw_boxes, Sequence):
        raise TypeError("boxes must be a sequence of [x1, y1, x2, y2] or an (N, 4) numpy.ndarray")

    result = []
    for idx, item in enumerate(raw_boxes):
        if isinstance(item, np.ndarray):
            if item.dtype == np.bool_ or item.ndim != 1 or item.shape[0] != 4:
                raise ValueError(f"boxes[{idx}] must have 4 numeric coordinates [x1, y1, x2, y2]")
            vals = item.tolist()
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) == 4:
            vals = list(item)
        else:
            raise ValueError(f"boxes[{idx}] must be a 4-element [x1, y1, x2, y2] sequence")
        coords: list[float] = []
        for v in vals:
            if isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, float, np.integer, np.floating)):
                raise TypeError(f"boxes[{idx}] coordinates must be real numbers")
            fv = float(v)
            if not math.isfinite(fv):
                raise ValueError(f"boxes[{idx}] coordinates must be finite")
            coords.append(fv)
        x1, y1, x2, y2 = coords
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"boxes[{idx}] must satisfy x2 > x1 and y2 > y1; got {(x1, y1, x2, y2)}")
        result.append((x1, y1, x2, y2))
    return result


class Pose:
    """Immutable 2D whole-body pose estimation for a single detected person."""

    __slots__ = ("_keypoints", "_scores", "_box", "_det_score", "_image_size", "_inference_ms")
    _keypoints: np.ndarray
    _scores: np.ndarray
    _box: tuple[float, float, float, float]
    _det_score: float
    _image_size: tuple[int, int]
    _inference_ms: float

    def __init__(
        self,
        keypoints: np.ndarray,
        scores: np.ndarray,
        box: tuple[float, float, float, float],
        det_score: float,
        image_size: tuple[int, int],
        inference_ms: float,
    ) -> None:
        keypoints.setflags(write=False)
        scores.setflags(write=False)
        object.__setattr__(self, "_keypoints", keypoints)
        object.__setattr__(self, "_scores", scores)
        object.__setattr__(self, "_box", box)
        object.__setattr__(self, "_det_score", float(det_score))
        object.__setattr__(self, "_image_size", image_size)
        object.__setattr__(self, "_inference_ms", float(inference_ms))

    @property
    def keypoints(self) -> np.ndarray:
        """Read-only float32 array of shape (K, 2) with (x, y) in source-image pixels."""
        return self._keypoints

    @property
    def scores(self) -> np.ndarray:
        """Read-only float32 array of shape (K,) with SimCC peak confidence per keypoint."""
        return self._scores

    @property
    def box(self) -> tuple[float, float, float, float]:
        """Detected person bounding box (x1, y1, x2, y2) in source-image pixels."""
        return self._box

    @property
    def det_score(self) -> float:
        """Person detection confidence in (0, 1)."""
        return self._det_score

    @property
    def image_size(self) -> tuple[int, int]:
        """Source image size as (width, height)."""
        return self._image_size

    @property
    def inference_ms(self) -> float:
        """Total native QNN graphExecute duration (detection + pose) in milliseconds."""
        return self._inference_ms

    def __len__(self) -> int:
        return int(self._scores.shape[0])

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("Pose is immutable")

    def __repr__(self) -> str:
        return (
            f"Pose(num_keypoints={len(self)}, box={self._box}, det_score={self._det_score:.3f}, "
            f"image_size={self._image_size}, inference_ms={self._inference_ms:.3f})"
        )


class Poses:
    """Immutable container of all 0..N persons detected and estimated on one image."""

    __slots__ = (
        "_keypoints",
        "_scores",
        "_boxes",
        "_det_scores",
        "_image_size",
        "_detection_ms",
        "_pose_ms",
    )
    _keypoints: np.ndarray
    _scores: np.ndarray
    _boxes: np.ndarray
    _det_scores: np.ndarray
    _image_size: tuple[int, int]
    _detection_ms: float
    _pose_ms: float

    def __init__(
        self,
        keypoints: np.ndarray,
        scores: np.ndarray,
        boxes: np.ndarray,
        det_scores: np.ndarray,
        image_size: tuple[int, int],
        detection_ms: float,
        pose_ms: float,
    ) -> None:
        keypoints.setflags(write=False)
        scores.setflags(write=False)
        boxes.setflags(write=False)
        det_scores.setflags(write=False)
        object.__setattr__(self, "_keypoints", keypoints)
        object.__setattr__(self, "_scores", scores)
        object.__setattr__(self, "_boxes", boxes)
        object.__setattr__(self, "_det_scores", det_scores)
        object.__setattr__(self, "_image_size", image_size)
        object.__setattr__(self, "_detection_ms", float(detection_ms))
        object.__setattr__(self, "_pose_ms", float(pose_ms))

    @property
    def keypoints(self) -> np.ndarray:
        """Read-only float32 array of shape (N, K, 2) with (x, y) in source-image pixels."""
        return self._keypoints

    @property
    def scores(self) -> np.ndarray:
        """Read-only float32 array of shape (N, K) with SimCC peak scores."""
        return self._scores

    @property
    def boxes(self) -> np.ndarray:
        """Read-only float32 array of shape (N, 4) with [x1, y1, x2, y2] person boxes."""
        return self._boxes

    @property
    def det_scores(self) -> np.ndarray:
        """Read-only float32 array of shape (N,) with person detection confidences."""
        return self._det_scores

    @property
    def image_size(self) -> tuple[int, int]:
        """Source image size as (width, height)."""
        return self._image_size

    @property
    def detection_ms(self) -> float:
        """Native QNN graphExecute duration of person detection in milliseconds."""
        return self._detection_ms

    @property
    def pose_ms(self) -> float:
        """Native QNN graphExecute duration of pose estimation in milliseconds."""
        return self._pose_ms

    @property
    def inference_ms(self) -> float:
        """Total native QNN graphExecute duration (detection_ms + pose_ms) in milliseconds."""
        return self._detection_ms + self._pose_ms

    def __len__(self) -> int:
        return int(self._boxes.shape[0])

    @overload
    def __getitem__(self, index: int) -> Pose: ...

    @overload
    def __getitem__(self, index: slice) -> "Poses": ...

    def __getitem__(self, index: int | slice) -> Pose | "Poses":
        if isinstance(index, slice):
            return Poses(
                self._keypoints[index].copy(),
                self._scores[index].copy(),
                self._boxes[index].copy(),
                self._det_scores[index].copy(),
                self._image_size,
                self._detection_ms,
                self._pose_ms,
            )
        if not isinstance(index, (int, np.integer)) or isinstance(index, bool):
            raise TypeError("Poses indices must be int or slice")
        b = self._boxes[index]
        return Pose(
            self._keypoints[index].copy(),
            self._scores[index].copy(),
            (float(b[0]), float(b[1]), float(b[2]), float(b[3])),
            float(self._det_scores[index]),
            self._image_size,
            self.inference_ms,
        )

    def __iter__(self) -> Iterator[Pose]:
        for i in range(len(self)):
            yield self[i]

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("Poses is immutable")

    def __repr__(self) -> str:
        return (
            f"Poses(count={len(self)}, num_keypoints={self._scores.shape[1]}, "
            f"image_size={self._image_size}, inference_ms={self.inference_ms:.3f})"
        )


class PoseEstimationModel:
    """RTMPose WholeBody (133-keypoint) model with optional built-in RTMDet person detector."""

    _TOKEN = object()

    def __init__(self, _token: Any = None) -> None:
        if _token is not self._TOKEN:
            raise TypeError(
                "PoseEstimationModel cannot be constructed directly; "
                "use PoseEstimationModel.from_pretrained(model_dir, detector=..., ...)"
            )
        self._lib: _C.CDLL | None = None
        self._handle = _C.c_void_p()
        self._det_handle = _C.c_void_p()
        self._runtime: Runtime | None = None
        self._owns_runtime = False
        self._lock = threading.Lock()
        self._pid = os.getpid()
        self._name = ""
        self._precision = ""
        self._target = ""
        self._input_size = (0, 0)
        self._num_keypoints = 0
        self._keypoint_names: tuple[str, ...] = ()
        self._det_name: str | None = None
        self._det_precision: str | None = None
        self._det_input_size: tuple[int, int] | None = None
        self._default_score_threshold = 0.5
        self._default_iou_threshold = 0.5

    @classmethod
    def from_pretrained(
        cls,
        model_dir: str | os.PathLike[str],
        detector: str | os.PathLike[str] | None = None,
        *,
        precision: str | None = None,
        detector_precision: str | None = None,
        runtime: Runtime | None = None,
    ) -> "PoseEstimationModel":
        """Load an RTMPose WholeBody folder and an optional built-in RTMDet person detector.

        When ``detector`` is omitted (``None``), only the pose model is loaded and callers
        supply person bounding boxes via ``boxes=...`` in ``__call__`` or ``estimate_batch``.
        """
        if not isinstance(model_dir, (str, os.PathLike)):
            raise TypeError("model_dir must be a str or os.PathLike")
        if detector is not None and not isinstance(detector, (str, os.PathLike)):
            raise TypeError("detector must be a str, os.PathLike, or None")
        if precision is not None and not isinstance(precision, str):
            raise TypeError("precision must be a str or None")
        if detector_precision is not None and not isinstance(detector_precision, str):
            raise TypeError("detector_precision must be a str or None")
        if runtime is not None and not isinstance(runtime, Runtime):
            raise TypeError("runtime must be a Runtime instance or None")

        lib = _native()
        model_path = os.fsencode(os.fspath(model_dir))
        det_path = None if detector is None else os.fsencode(os.fspath(detector))
        prec_bytes = None if precision is None else precision.encode("utf-8")
        det_prec_bytes = None if detector_precision is None else detector_precision.encode("utf-8")

        owns_runtime = runtime is None
        effective_runtime = Runtime() if owns_runtime else runtime
        assert effective_runtime is not None

        pose_handle = _C.c_void_p()
        det_handle = _C.c_void_p()
        dinfo: _PrtmDetectorInfo | None = None
        try:
            with effective_runtime.borrow_handle() as runtime_handle:
                rc = lib.prtm_open(model_path, prec_bytes, runtime_handle, _C.byref(pose_handle))
            _raise_for_rc(lib, rc)

            info = _PrtmModelInfo()
            rc = lib.prtm_model_info(pose_handle, _C.byref(info))
            _raise_for_rc(lib, rc)

            kp_names: list[str] = []
            for idx in range(int(info.num_keypoints)):
                raw_name = lib.prtm_keypoint_name(pose_handle, idx)
                kp_names.append(raw_name.decode("utf-8", "replace") if raw_name else f"kp_{idx}")

            if det_path is not None:
                with effective_runtime.borrow_handle() as runtime_handle:
                    rc = lib.prtm_detector_open(det_path, det_prec_bytes, runtime_handle, _C.byref(det_handle))
                _raise_for_rc(lib, rc)

                dinfo = _PrtmDetectorInfo()
                rc = lib.prtm_detector_info(det_handle, _C.byref(dinfo))
                _raise_for_rc(lib, rc)
        except Exception:
            if det_handle.value:
                lib.prtm_detector_close(det_handle)
            if pose_handle.value:
                lib.prtm_close(pose_handle)
            if owns_runtime:
                effective_runtime.close()
            raise

        inst = cls(cls._TOKEN)
        inst._lib = lib
        inst._handle = pose_handle
        inst._det_handle = det_handle
        inst._runtime = effective_runtime
        inst._owns_runtime = owns_runtime
        inst._name = info.name.decode("utf-8", "replace") if info.name else ""
        inst._precision = info.precision.decode("utf-8", "replace") if info.precision else ""
        inst._target = info.target.decode("utf-8", "replace") if info.target else ""
        inst._input_size = (int(info.input_width), int(info.input_height))
        inst._num_keypoints = int(info.num_keypoints)
        inst._keypoint_names = tuple(kp_names)
        if dinfo is not None:
            inst._det_name = dinfo.name.decode("utf-8", "replace") if dinfo.name else ""
            inst._det_precision = dinfo.precision.decode("utf-8", "replace") if dinfo.precision else ""
            inst._det_input_size = (int(dinfo.input_width), int(dinfo.input_height))
            inst._default_score_threshold = float(dinfo.default_score_threshold)
            inst._default_iou_threshold = float(dinfo.default_iou_threshold)
        return inst

    @property
    def name(self) -> str:
        return self._name

    @property
    def precision(self) -> str:
        return self._precision

    @property
    def target(self) -> str:
        return self._target

    @property
    def input_size(self) -> tuple[int, int]:
        """Pose model input resolution as (width, height)."""
        return self._input_size

    @property
    def num_keypoints(self) -> int:
        return self._num_keypoints

    @property
    def keypoint_names(self) -> tuple[str, ...]:
        """Read-only tuple of keypoint names from model.json (index == keypoint id)."""
        return self._keypoint_names

    @property
    def detector_name(self) -> str | None:
        return self._det_name

    @property
    def detector_precision(self) -> str | None:
        return self._det_precision

    @property
    def detector_input_size(self) -> tuple[int, int] | None:
        return self._det_input_size

    @property
    def max_batch(self) -> int:
        return _PRTM_MAX_BATCH

    @property
    def closed(self) -> bool:
        return not bool(self._handle.value)

    def _check_alive_locked(self, *, require_detector: bool = False) -> None:
        if os.getpid() != self._pid:
            raise RuntimeError("PoseEstimationModel was created in another process; reload after fork")
        if not self._handle.value:
            raise RuntimeError("PoseEstimationModel is closed")
        if require_detector and not self._det_handle.value:
            raise ValueError(
                "PoseEstimationModel was loaded without a person detector; "
                "pass boxes=... or load with detector=..."
            )

    def _empty_poses(self, image_size: tuple[int, int], detection_ms: float, pose_ms: float) -> Poses:
        return Poses(
            np.empty((0, self._num_keypoints, 2), dtype=np.float32),
            np.empty((0, self._num_keypoints), dtype=np.float32),
            np.empty((0, 4), dtype=np.float32),
            np.empty((0,), dtype=np.float32),
            image_size,
            detection_ms,
            pose_ms,
        )

    @staticmethod
    def _to_prtm_image(prep: PreparedImage) -> _PrtmImage:
        data_ptr = prep.buf.ctypes.data_as(_C.POINTER(_C.c_uint8))
        if prep.is_nv12:
            color = _PRTM_COLOR_BT709 if prep.color_space == "bt709" else _PRTM_COLOR_BT601
            return _PrtmImage(
                format=_PRTM_FORMAT_NV12,
                width=prep.width,
                height=prep.height,
                data=data_ptr,
                stride=prep.stride,
                uv=None,
                uv_stride=prep.uv_stride,
                color=color,
            )
        return _PrtmImage(
            format=_PRTM_FORMAT_RGB,
            width=prep.width,
            height=prep.height,
            data=data_ptr,
            stride=prep.stride,
        )

    def _run_detector_batch(
        self,
        prepared: list[PreparedImage],
        score_thr: float,
        iou_thr: float,
        max_det: int,
    ) -> tuple[list[list[tuple[float, float, float, float]]], list[list[float]], float]:
        count = len(prepared)
        c_images = (_PrtmImage * count)()
        c_lists = (_PrtmDetList * count)()
        box_bufs = [(_PrtmDetBox * max_det)() for _ in range(count)]

        for i in range(count):
            c_images[i] = self._to_prtm_image(prepared[i])
            c_lists[i] = _PrtmDetList(boxes=box_bufs[i], capacity=max_det, count=0)

        if os.getpid() != self._pid:
            raise RuntimeError("PoseEstimationModel was created in another process; reload after fork")
        with self._lock:
            self._check_alive_locked(require_detector=True)
            assert self._lib is not None
            rc = self._lib.prtm_detector_detect_batch(
                self._det_handle, c_images, count, score_thr, iou_thr, max_det, c_lists
            )
            _raise_for_rc(self._lib, rc)
            det_ms = float(self._lib.prtm_last_inference_ms())

        per_img_boxes: list[list[tuple[float, float, float, float]]] = []
        per_img_scores: list[list[float]] = []
        for i in range(count):
            n = int(c_lists[i].count)
            buf = box_bufs[i]
            per_img_boxes.append(
                [(float(buf[j].x1), float(buf[j].y1), float(buf[j].x2), float(buf[j].y2)) for j in range(n)]
            )
            per_img_scores.append([float(buf[j].score) for j in range(n)])
        return per_img_boxes, per_img_scores, det_ms

    def _run_flat_crops(
        self,
        prepared: list[PreparedImage],
        boxes: list[tuple[float, float, float, float]],
    ) -> tuple[np.ndarray, np.ndarray, float]:
        total = len(boxes)
        k = self._num_keypoints
        all_kpts = np.empty((total, k, 2), dtype=np.float32)
        all_scores = np.empty((total, k), dtype=np.float32)
        pose_ms = 0.0

        if os.getpid() != self._pid:
            raise RuntimeError("PoseEstimationModel was created in another process; reload after fork")

        for start in range(0, total, _PRTM_MAX_BATCH):
            end = min(start + _PRTM_MAX_BATCH, total)
            count = end - start
            c_images = (_PrtmImage * count)()
            c_boxes = (_PrtmBbox * count)()
            c_poses = (_PrtmPose * count)()
            chunk_kpts = all_kpts[start:end]
            chunk_scores = all_scores[start:end]

            for i in range(count):
                b = boxes[start + i]
                c_images[i] = self._to_prtm_image(prepared[start + i])
                c_boxes[i] = _PrtmBbox(b[0], b[1], b[2], b[3])
                c_poses[i] = _PrtmPose(
                    keypoints=chunk_kpts[i].ctypes.data_as(_C.POINTER(_C.c_float)),
                    scores=chunk_scores[i].ctypes.data_as(_C.POINTER(_C.c_float)),
                    capacity=k,
                    num_keypoints=0,
                )

            with self._lock:
                self._check_alive_locked()
                assert self._lib is not None
                rc = self._lib.prtm_estimate_batch(
                    self._handle, c_images, c_boxes, count, c_poses
                )
                _raise_for_rc(self._lib, rc)
                pose_ms += float(self._lib.prtm_last_inference_ms())

        return all_kpts, all_scores, pose_ms

    def __call__(
        self,
        image: Any,
        *,
        boxes: Any = None,
        score_threshold: float | None = None,
        iou_threshold: float | None = None,
        max_detections: int = 32,
    ) -> Poses:
        """Estimate 133 whole-body keypoints for persons in one image.

        When ``boxes`` is provided (sequence of ``[x1, y1, x2, y2]`` or an ``(N, 4)`` array in
        source-image pixels), the built-in person detector is skipped and RTMPose runs directly
        on the supplied boxes (``detection_ms == 0.0``, ``det_score == 1.0``).
        """
        return self.estimate_batch(
            [image],
            boxes=None if boxes is None else [boxes],
            score_threshold=score_threshold,
            iou_threshold=iou_threshold,
            max_detections=max_detections,
        )[0]

    def estimate_batch(
        self,
        images: Sequence[Any],
        *,
        boxes: Sequence[Any] | None = None,
        score_threshold: float | None = None,
        iou_threshold: float | None = None,
        max_detections: int = 32,
    ) -> list[Poses]:
        """Run 133-kp pose estimation across 1..32 images (with built-in detector or caller-supplied boxes)."""
        if not isinstance(images, (list, tuple)):
            raise TypeError("images must be a list or tuple of images")
        num_images = len(images)
        if num_images == 0 or num_images > _PRTM_MAX_BATCH:
            raise ValueError(f"images length must be in 1..{_PRTM_MAX_BATCH}; got {num_images}")

        if boxes is not None:
            if not isinstance(boxes, (list, tuple)):
                raise TypeError("boxes for estimate_batch must be a list or tuple of per-image box sequences")
            if len(boxes) != num_images:
                raise ValueError(f"boxes length ({len(boxes)}) must match images length ({num_images})")
            per_image_boxes = [_normalize_boxes(b) for b in boxes]
            per_image_scores = [[1.0] * len(blist) for blist in per_image_boxes]
            prepared_imgs: list[PreparedImage] = [prepare_image(img) for img in images]
            img_sizes: list[tuple[int, int]] = [(p.width, p.height) for p in prepared_imgs]
            with self._lock:
                self._check_alive_locked(require_detector=False)
            det_ms = 0.0
        else:
            s_thr = (
                self._default_score_threshold
                if score_threshold is None
                else _validate_threshold("score_threshold", score_threshold, True, False)
            )
            i_thr = (
                self._default_iou_threshold
                if iou_threshold is None
                else _validate_threshold("iou_threshold", iou_threshold, False, False)
            )
            m_det = _validate_max_detections(max_detections)

            prepared_imgs = [prepare_image(img) for img in images]
            img_sizes = [(p.width, p.height) for p in prepared_imgs]

            per_image_boxes, per_image_scores, det_ms = self._run_detector_batch(
                prepared_imgs, s_thr, i_thr, m_det
            )

        flat_prepared: list[PreparedImage] = []
        flat_boxes: list[tuple[float, float, float, float]] = []
        for prep, blist in zip(prepared_imgs, per_image_boxes):
            for b in blist:
                flat_prepared.append(prep)
                flat_boxes.append(b)

        if not flat_boxes:
            return [self._empty_poses(sz, det_ms, 0.0) for sz in img_sizes]

        all_kpts, all_scores, pose_ms = self._run_flat_crops(flat_prepared, flat_boxes)

        results: list[Poses] = []
        offset = 0
        for sz, blist, slist in zip(img_sizes, per_image_boxes, per_image_scores):
            cnt = len(blist)
            if cnt == 0:
                results.append(self._empty_poses(sz, det_ms, pose_ms))
            else:
                results.append(
                    Poses(
                        all_kpts[offset : offset + cnt].copy(),
                        all_scores[offset : offset + cnt].copy(),
                        np.asarray(blist, dtype=np.float32).reshape(cnt, 4),
                        np.asarray(slist, dtype=np.float32).reshape(cnt),
                        sz,
                        det_ms,
                        pose_ms,
                    )
                )
                offset += cnt
        return results

    def close(self) -> None:
        """Release native resources. Safe to call multiple times."""
        if os.getpid() != self._pid:
            self._handle = _C.c_void_p()
            self._det_handle = _C.c_void_p()
            self._runtime = None
            self._owns_runtime = False
            return
        with self._lock:
            if not self._handle.value and not self._det_handle.value:
                return
            assert self._lib is not None
            dh = self._det_handle
            ph = self._handle
            rt = self._runtime
            owns = self._owns_runtime
            self._det_handle = _C.c_void_p()
            self._handle = _C.c_void_p()
            self._runtime = None
            self._owns_runtime = False
            rc1 = self._lib.prtm_detector_close(dh) if dh.value else _PRTM_OK
            rc2 = self._lib.prtm_close(ph) if ph.value else _PRTM_OK
            if owns and rt is not None:
                rt.close()
            _raise_for_rc(self._lib, rc1)
            _raise_for_rc(self._lib, rc2)

    def __enter__(self) -> "PoseEstimationModel":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __repr__(self) -> str:
        state = "closed" if self.closed else "open"
        return (
            f"PoseEstimationModel(name={self._name!r}, precision={self._precision!r}, "
            f"detector={self._det_name!r}, detector_precision={self._det_precision!r}, "
            f"target={self._target!r}, state={state})"
        )
