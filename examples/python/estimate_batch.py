#!/usr/bin/env python3
"""Batch person detection + cross-image batched 133-kp pose across sample images, verified against single calls."""

import argparse
from pathlib import Path
import numpy as np
from pandora_rtmpose_wholebody import PoseEstimationModel

DEFAULT_IMAGES = [
    "examples/assets/bus_stop.jpg",
    "examples/assets/street.jpg",
    "examples/assets/canal_path.jpg",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="End-to-end batched whole-body pose estimation.")
    parser.add_argument("--model", default="models/rtmpose_s_wb270e", help="Pose size folder")
    parser.add_argument("--detector", default="models/rtmdet_nano_person", help="Companion person detector folder")
    parser.add_argument("--precision", default="w8a16", help="Pose precision (default: w8a16)")
    parser.add_argument("--detector-precision", default=None, help="Companion detector precision (default: detector default_precision)")
    parser.add_argument("--score-threshold", type=float, default=0.5, help="Person detection threshold in (0, 1]")
    parser.add_argument("--iou-threshold", type=float, default=0.5, help="Person NMS IoU threshold in [0, 1]")
    parser.add_argument("--max-detections", type=int, default=32, help="Maximum persons per image (1..300)")
    args = parser.parse_args()

    with PoseEstimationModel.from_pretrained(
        args.model, args.detector, precision=args.precision, detector_precision=args.detector_precision
    ) as model:
        batched = model.estimate_batch(
            DEFAULT_IMAGES,
            score_threshold=args.score_threshold,
            iou_threshold=args.iou_threshold,
            max_detections=args.max_detections,
        )
        singles = [
            model(
                img,
                score_threshold=args.score_threshold,
                iou_threshold=args.iou_threshold,
                max_detections=args.max_detections,
            )
            for img in DEFAULT_IMAGES
        ]

        print(f"{model.name} ({model.precision}) + {model.detector_name} ({model.detector_precision})")
        identical = True
        total_persons = 0
        for img, b_res, s_res in zip(DEFAULT_IMAGES, batched, singles):
            eq = (
                len(b_res) == len(s_res)
                and np.array_equal(b_res.boxes, s_res.boxes)
                and np.array_equal(b_res.keypoints, s_res.keypoints)
                and np.array_equal(b_res.scores, s_res.scores)
            )
            identical = identical and eq
            total_persons += len(b_res)
            mean_str = f"body_mean={float(b_res.scores[:, :17].mean()):.3f}" if len(b_res) else "(no persons)"
            print(f"  {Path(img).name:<16s} {len(b_res):2d} persons  {mean_str}")

        single_sum = sum(r.inference_ms for r in singles)
        b0 = batched[0]
        print(
            f"Single sum NPU: {single_sum:.3f} ms | "
            f"Batch({len(DEFAULT_IMAGES)} imgs, {total_persons} persons) NPU: {b0.inference_ms:.3f} ms "
            f"(det={b0.detection_ms:.3f} ms + pose={b0.pose_ms:.3f} ms)"
        )
        print(f"Batch and per-image results identical: {identical}")
        assert identical, "Batch output differed from per-image calls!"


if __name__ == "__main__":
    main()
