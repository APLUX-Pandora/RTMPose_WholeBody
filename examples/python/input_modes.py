#!/usr/bin/env python3
"""Compare path, PIL.Image, zero-copy RGB ndarray, and zero-copy NV12Image inputs."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
from pandora_rtmpose_wholebody import NV12Image, PoseEstimationModel
from PIL import Image, ImageOps


def _rgb_to_nv12_bt601(rgb: np.ndarray) -> tuple[np.ndarray, int, int]:
    """Encode a uint8 RGB image into limited-range BT.601 NV12 (even dimensions)."""
    h, w = rgb.shape[:2]
    h_even = h & ~1
    w_even = w & ~1
    src = rgb[:h_even, :w_even].astype(np.float32)
    r, g, b = src[..., 0], src[..., 1], src[..., 2]
    y = np.clip(np.rint(0.257 * r + 0.504 * g + 0.098 * b + 16.0), 16.0, 235.0).astype(np.uint8)
    r2 = r.reshape(h_even // 2, 2, w_even // 2, 2).mean(axis=(1, 3))
    g2 = g.reshape(h_even // 2, 2, w_even // 2, 2).mean(axis=(1, 3))
    b2 = b.reshape(h_even // 2, 2, w_even // 2, 2).mean(axis=(1, 3))
    u = np.clip(np.rint(-0.148 * r2 - 0.291 * g2 + 0.439 * b2 + 128.0), 16.0, 240.0).astype(np.uint8)
    v = np.clip(np.rint(0.439 * r2 - 0.368 * g2 - 0.071 * b2 + 128.0), 16.0, 240.0).astype(np.uint8)
    uv = np.empty((h_even // 2, w_even), dtype=np.uint8)
    uv[:, 0::2] = u
    uv[:, 1::2] = v
    nv12_buf = np.ascontiguousarray(np.vstack([y, uv]))
    return nv12_buf, w_even, h_even


def _box_iou(a: np.ndarray, b: np.ndarray) -> float:
    x1 = max(float(a[0]), float(b[0]))
    y1 = max(float(a[1]), float(b[1]))
    x2 = min(float(a[2]), float(b[2]))
    y2 = min(float(a[3]), float(b[3]))
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, float(a[2] - a[0])) * max(0.0, float(a[3] - a[1]))
    area_b = max(0.0, float(b[2] - b[0])) * max(0.0, float(b[3] - b[1]))
    return inter / (area_a + area_b - inter + 1e-6)


def _benchmark(
    model: PoseEstimationModel,
    image_input,
    *,
    runs: int,
    score_threshold: float,
    iou_threshold: float,
    max_detections: int,
):
    e2e_times: list[float] = []
    det_times: list[float] = []
    pose_times: list[float] = []
    infer_times: list[float] = []
    last = None
    for _ in range(runs):
        t0 = time.perf_counter()
        res = model(
            image_input,
            score_threshold=score_threshold,
            iou_threshold=iou_threshold,
            max_detections=max_detections,
        )
        e2e_times.append((time.perf_counter() - t0) * 1000.0)
        det_times.append(res.detection_ms)
        pose_times.append(res.pose_ms)
        infer_times.append(res.inference_ms)
        last = res
    assert last is not None
    return (
        last,
        float(np.mean(e2e_times)),
        float(np.mean(infer_times)),
        float(np.mean(det_times)),
        float(np.mean(pose_times)),
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare path, PIL.Image, zero-copy RGB ndarray, and zero-copy NV12Image inputs."
    )
    parser.add_argument("--model", default="models/rtmpose_s_wb270e", help="Pose size folder")
    parser.add_argument("--detector", default="models/rtmdet_nano_person", help="Companion person detector folder")
    parser.add_argument("--precision", default="w8a16", help="Pose precision (default: w8a16)")
    parser.add_argument(
        "--detector-precision",
        default=None,
        help="Companion detector precision (default: detector model.json default_precision)",
    )
    parser.add_argument("--score-threshold", type=float, default=0.5, help="Person detection threshold in (0, 1]")
    parser.add_argument("--iou-threshold", type=float, default=0.5, help="Person NMS IoU threshold in [0, 1]")
    parser.add_argument("--max-detections", type=int, default=32, help="Maximum persons per image (1..300)")
    parser.add_argument("--image", default="examples/assets/bus_stop.jpg", help="Input image path")
    parser.add_argument("--runs", type=int, default=5, help="Timed runs per input mode (default: 5)")
    args = parser.parse_args()

    if args.runs < 1:
        raise ValueError("--runs must be >= 1")

    image_path = Path(args.image)
    with Image.open(image_path) as raw:
        pil_image = ImageOps.exif_transpose(raw).convert("RGB")
    rgb_array = np.ascontiguousarray(np.asarray(pil_image, dtype=np.uint8))
    assert (
        rgb_array.flags["C_CONTIGUOUS"]
        and rgb_array.dtype == np.uint8
        and rgb_array.ndim == 3
        and rgb_array.shape[2] == 3
    )

    nv12_buf, nv12_w, nv12_h = _rgb_to_nv12_bt601(rgb_array)
    nv12_image = NV12Image(nv12_buf, nv12_w, nv12_h, color_space="bt601")

    with PoseEstimationModel.from_pretrained(
        args.model,
        args.detector,
        precision=args.precision,
        detector_precision=args.detector_precision,
    ) as model:
        # Warm up both RGB and NV12 paths once before timing.
        model(
            rgb_array,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )
        model(
            nv12_image,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )

        modes = [
            ("path (str/Path)", image_path),
            ("PIL.Image (RGB)", pil_image),
            ("ndarray (zero-copy RGB)", rgb_array),
            ("NV12Image (zero-copy NV12)", nv12_image),
        ]
        results = {}
        print(f"{model.name} ({model.precision}) + {model.detector_name} ({model.detector_precision})")
        print(
            f"Image: {image_path.name} ({pil_image.width}x{pil_image.height}, "
            f"NV12 {nv12_w}x{nv12_h}), runs={args.runs}"
        )
        for label, inp in modes:
            res, e2e_ms, infer_ms, det_ms, pose_ms = _benchmark(
                model,
                inp,
                runs=args.runs,
                score_threshold=args.score_threshold,
                iou_threshold=args.iou_threshold,
                max_detections=args.max_detections,
            )
            results[label] = res
            print(
                f"  {label:<27s} persons={len(res):2d}  "
                f"e2e={e2e_ms:6.2f} ms  "
                f"NPU={infer_ms:6.2f} ms (det={det_ms:5.2f} ms + pose={pose_ms:5.2f} ms)"
            )

        ref = results["path (str/Path)"]
        rgb_identical = all(
            len(results[k]) == len(ref)
            and np.array_equal(results[k].boxes, ref.boxes)
            and np.array_equal(results[k].keypoints, ref.keypoints)
            and np.array_equal(results[k].scores, ref.scores)
            for k in ("PIL.Image (RGB)", "ndarray (zero-copy RGB)")
        )
        print(f"RGB modes identical (path / PIL / ndarray): {rgb_identical}")
        assert rgb_identical, "RGB input modes produced different pose outputs!"

        nv12_res = results["NV12Image (zero-copy NV12)"]
        assert len(nv12_res) == len(ref), f"NV12 person count {len(nv12_res)} != RGB {len(ref)}"
        if len(ref) > 0:
            # Match each RGB detection to its best NV12 detection by IoU.
            ious: list[float] = []
            kp_diffs: list[float] = []
            for i in range(len(ref)):
                best_j = max(range(len(nv12_res)), key=lambda j: _box_iou(ref.boxes[i], nv12_res.boxes[j]))
                ious.append(_box_iou(ref.boxes[i], nv12_res.boxes[best_j]))
                dist = np.linalg.norm(ref.keypoints[i] - nv12_res.keypoints[best_j], axis=-1)
                kp_diffs.append(float(np.mean(dist)))
            min_iou = min(ious)
            mean_kp_px = float(np.mean(kp_diffs))
            print(
                f"NV12 vs RGB parity: persons={len(nv12_res)}/{len(ref)}, "
                f"min_box_IoU={min_iou:.4f}, mean_kp_diff={mean_kp_px:.2f} px"
            )
            assert min_iou >= 0.85, f"NV12 vs RGB box IoU too low: {min_iou:.4f}"
        else:
            print("NV12 vs RGB parity: both detected 0 persons")


if __name__ == "__main__":
    main()
