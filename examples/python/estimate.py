#!/usr/bin/env python3
"""Run end-to-end 133-keypoint whole-body pose estimation on one image."""

from __future__ import annotations

import argparse
from pathlib import Path

from _draw import draw_poses
from pandora_rtmpose_wholebody import PoseEstimationModel


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end whole-body pose estimation on one image.")
    parser.add_argument("--model", default="models/rtmpose_s_wb270e", help="Pose size folder")
    parser.add_argument("--detector", default="models/rtmdet_nano_person", help="Companion person detector folder")
    parser.add_argument("--precision", default="w8a16", help="Pose precision (default: w8a16)")
    parser.add_argument("--detector-precision", default=None, help="Companion detector precision (default: detector default_precision)")
    parser.add_argument("--score-threshold", type=float, default=0.5, help="Person detection threshold in (0, 1]")
    parser.add_argument("--iou-threshold", type=float, default=0.5, help="Person NMS IoU threshold in [0, 1]")
    parser.add_argument("--max-detections", type=int, default=32, help="Maximum persons per image (1..300)")
    parser.add_argument("--keypoint-threshold", type=float, default=0.3, help="Minimum keypoint score to draw")
    parser.add_argument("--image", default="examples/assets/bus_stop.jpg", help="Input image path")
    parser.add_argument("--output", default="examples/bus_stop_poses.jpg", help="Output skeleton image path")
    args = parser.parse_args()

    with PoseEstimationModel.from_pretrained(
        args.model, args.detector, precision=args.precision, detector_precision=args.detector_precision
    ) as model:
        poses = model(
            args.image,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )
        print(f"{model.name} ({model.precision}) + {model.detector_name} ({model.detector_precision})")
        print(
            f"{len(poses)} persons in {Path(args.image).name} ({poses.image_size[0]}x{poses.image_size[1]}), "
            f"NPU={poses.inference_ms:.3f} ms (det={poses.detection_ms:.3f} ms + pose={poses.pose_ms:.3f} ms)"
        )
        for i, p in enumerate(poses):
            print(
                f"  person[{i}] det={p.det_score:.2f}  bbox={[round(v, 1) for v in p.box]}  "
                f"body_mean={float(p.scores[:17].mean()):.3f}  all133_mean={float(p.scores.mean()):.3f}"
            )

    saved = draw_poses(args.image, poses, args.output, score_threshold=args.keypoint_threshold)
    print(f"Saved {saved}")


if __name__ == "__main__":
    main()
