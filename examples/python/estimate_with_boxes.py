#!/usr/bin/env python3
"""Run pose-only 133-keypoint whole-body estimation using caller-supplied person boxes (no built-in detector)."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from _draw import draw_poses
from pandora_rtmpose_wholebody import PoseEstimationModel


def _parse_box(raw: str) -> list[float]:
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError(f"Expected x1,y1,x2,y2; got {raw!r}")
    try:
        vals = [float(p) for p in parts]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Box coordinates must be numbers: {raw!r}") from exc
    if vals[2] <= vals[0] or vals[3] <= vals[1]:
        raise argparse.ArgumentTypeError(f"Box must satisfy x2 > x1 and y2 > y1: {raw!r}")
    return vals


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pose-only 133-keypoint estimation using external [x1, y1, x2, y2] person boxes."
    )
    parser.add_argument("--model", default="models/rtmpose_s_wb270e", help="Pose size folder")
    parser.add_argument("--precision", default="w8a16", help="Pose precision (default: w8a16)")
    parser.add_argument("--image", default="examples/assets/bus_stop.jpg", help="Input image path")
    parser.add_argument(
        "--box",
        action="append",
        type=_parse_box,
        help="Person box as x1,y1,x2,y2 in source pixels (repeatable; defaults to sample boxes on bus_stop.jpg)",
    )
    parser.add_argument("--keypoint-threshold", type=float, default=0.3, help="Minimum keypoint score to draw")
    parser.add_argument("--output", default="examples/bus_stop_poses_boxes.jpg", help="Output skeleton image path")
    args = parser.parse_args()

    with Image.open(args.image) as opened:
        rgb = np.ascontiguousarray(ImageOps.exif_transpose(opened).convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]

    if args.box:
        boxes = args.box
    elif Path(args.image).name == "bus_stop.jpg" and (w, h) == (1920, 1281):
        # Two sample person boxes on examples/assets/bus_stop.jpg; replace with your own detector boxes
        # (for example, `detections.boxes` from `pandora_yolov5` with `class_id=0`).
        boxes = [
            [926.1, 87.9, 1221.4, 1205.8],
            [548.5, 135.8, 987.2, 1226.9],
        ]
    else:
        boxes = [[0.0, 0.0, float(w), float(h)]]

    # Load ONLY the pose model (detector=None); no RTMDet model is loaded or run.
    with PoseEstimationModel.from_pretrained(args.model, precision=args.precision) as model:
        model(rgb, boxes=boxes)  # warm up NPU
        t0 = time.perf_counter()
        poses = model(rgb, boxes=boxes)
        e2e_ms = (time.perf_counter() - t0) * 1000.0

        print(f"{model.name} ({model.precision}), detector={model.detector_name}")
        print(
            f"{len(poses)} boxes on {Path(args.image).name} ({w}x{h}) | "
            f"E2E={e2e_ms:.2f} ms | NPU={poses.inference_ms:.2f} ms "
            f"(det={poses.detection_ms:.2f} ms + pose={poses.pose_ms:.2f} ms)"
        )
        for i, p in enumerate(poses):
            print(
                f"  person[{i}] box={[round(v, 1) for v in p.box]}  "
                f"body_mean={float(p.scores[:17].mean()):.3f}  all133_mean={float(p.scores.mean()):.3f}"
            )

    saved = draw_poses(args.image, poses, args.output, score_threshold=args.keypoint_threshold)
    print(f"Saved {saved}")


if __name__ == "__main__":
    main()
