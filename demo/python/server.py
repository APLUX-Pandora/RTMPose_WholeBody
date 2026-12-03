#!/usr/bin/env python3
"""Standalone single-image Web Demo for RTMPose WholeBody using the public Python SDK."""
from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from pandora_rtmpose_wholebody import PoseEstimationModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parent.parent
ASSETS = DEMO / "examples" / "assets"
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")

SOCS = {
    603: ("qcs8550",),
    702: ("qcs8625",),
    675: ("qcs8275", "qcs8625"),
    676: ("qcs9075",),
    497: ("qcs6490",),
    498: ("qcs6490",),
}
POSE_ORDER = [
    "rtmpose_t_wb270e",
    "rtmpose_s_wb270e",
    "rtmpose_m_wb270e",
    "rtmpose_l_wb270e",
    "rtmpose_l_wb270e_384x288",
]
DETECTOR_ORDER = [
    "rtmdet_nano_person",
    "rtmdet_m_person",
]
PRECISIONS = ("w8a16", "w8a8", "fp16")


def _samples():
    names = sorted(p.name for p in ASSETS.glob("*.jpg"))
    # Put bus_stop.jpg (2-person non-crowd scene) first.
    if "bus_stop.jpg" in names:
        names.remove("bus_stop.jpg")
        names.insert(0, "bus_stop.jpg")
    return names


def discover_models(root: Path):
    """Discover installed pose models and companion person detectors for this SoC."""
    root = Path(root)
    try:
        socs = SOCS.get(int(Path("/sys/devices/soc0/soc_id").read_text()))
    except (OSError, ValueError):
        socs = None
    if not socs:
        return {}, {}
    folders = [root] if (root / "model.json").is_file() else sorted(p.parent for p in root.glob("*/model.json"))
    poses, detectors = {}, {}
    for folder in folders:
        try:
            manifest = json.loads((folder / "model.json").read_text())
            targets = manifest["targets"]
            mname = manifest["name"]
            precisions = [
                p for p in PRECISIONS
                if any(p in targets.get(soc, ()) and (folder / soc / p / f"{mname}.bin.aidem").is_file() for soc in socs)
            ]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not precisions:
            continue
        default = manifest.get("default_precision")
        entry = {
            "path": folder,
            "precisions": precisions,
            "default": default if default in precisions else precisions[0],
        }
        task = str(manifest.get("task", ""))
        inp = manifest.get("input")
        if not isinstance(inp, dict) or "pad_value" in inp:
            continue
        if not all(k in inp for k in ("width", "height", "color", "mean", "std")):
            continue
        key = folder.resolve().name
        if task == "person_detection":
            detectors[key] = entry
        elif task == "pose_estimation":
            poses[key] = entry
        else:
            continue

    pose_sorted = {
        k: poses[k]
        for k in sorted(poses, key=lambda n: (POSE_ORDER.index(n) if n in POSE_ORDER else len(POSE_ORDER), n))
    }
    det_sorted = {
        k: detectors[k]
        for k in sorted(detectors, key=lambda n: (DETECTOR_ORDER.index(n) if n in DETECTOR_ORDER else len(DETECTOR_ORDER), n))
    }
    return pose_sorted, det_sorted


class Estimator:
    """Loaded single-image pose model + companion person detector."""

    def __init__(self, models, detectors, name, detector_name, precision):
        self.models = models
        self.detectors = detectors
        self.busy = threading.Lock()
        self.model = None
        self.name = None
        self.detector_name = None
        self.load(name, detector_name, precision)

    def load(self, name, detector_name, precision):
        mentry = self.models.get(name)
        dentry = self.detectors.get(detector_name)
        if mentry is None or precision not in mentry["precisions"]:
            raise ValueError("Choose an installed pose model and precision")
        if dentry is None:
            raise ValueError("Choose an installed companion person detector")
        det_prec = precision if precision in dentry["precisions"] else dentry["default"]
        new = PoseEstimationModel.from_pretrained(
            mentry["path"],
            dentry["path"],
            precision=precision,
            detector_precision=det_prec,
        )
        old, self.model, self.name, self.detector_name = self.model, new, name, detector_name
        if old is not None:
            old.close()

    def describe(self):
        return {
            "name": self.name,
            "detector": self.detector_name,
            "precision": self.model.precision,
            "input_size": list(self.model.input_size),
            "detector_input_size": list(self.model.detector_input_size),
            "num_keypoints": self.model.num_keypoints,
        }


def _open(storage=None, sample=None):
    if sample is not None:
        if sample not in _samples():
            raise ValueError("Unknown sample image")
        source = ASSETS / sample
    else:
        source = BytesIO(storage.read())
    with Image.open(source, formats=FORMATS) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("Choose an image under 16 megapixels")
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("Choose a single still image")
        return ImageOps.exif_transpose(image).convert("RGB")


def _payload(poses):
    persons = []
    for p in poses:
        persons.append({
            "score": round(float(p.det_score), 4),
            "box": [round(float(v), 1) for v in p.box],
            "keypoints": [[round(float(x), 1), round(float(y), 1)] for x, y in p.keypoints],
            "scores": [round(float(s), 3) for s in p.scores],
        })
    return {
        "width": poses.image_size[0],
        "height": poses.image_size[1],
        "persons": persons,
    }


def _options(form):
    try:
        score = float(form.get("score_threshold", 0.5))
        iou = float(form.get("iou_threshold", 0.5))
        max_det = int(form.get("max_detections", 32))
    except ValueError as exc:
        raise ValueError("Thresholds and max persons must be numbers") from exc
    return {"score_threshold": score, "iou_threshold": iou, "max_detections": max_det}


def make_app(estimator: Estimator) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    busy = estimator.busy

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/samples/<path:name>")
    def sample(name):
        if name not in _samples():
            return jsonify(error="Unknown sample image"), 404
        return send_from_directory(ASSETS, name)

    @app.get("/api/info")
    def info():
        models = [{"name": name, "precisions": m["precisions"], "default": m["default"]}
                  for name, m in estimator.models.items()]
        detectors = [{"name": name, "precisions": d["precisions"], "default": d["default"]}
                     for name, d in estimator.detectors.items()]
        return jsonify(samples=_samples(), models=models, detectors=detectors, current=estimator.describe())

    @app.post("/api/model")
    def switch():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        if not busy.acquire(blocking=False):
            return jsonify(error="The estimator is busy; try again in a moment."), 409
        try:
            start = time.perf_counter()
            name = str(data.get("name", estimator.name))
            det = str(data.get("detector", estimator.detector_name))
            prec = str(data.get("precision", estimator.model.precision))
            estimator.load(name, det, prec)
            elapsed = (time.perf_counter() - start) * 1000
            return jsonify(current=estimator.describe(), elapsed_ms=round(elapsed, 1))
        except ValueError as exc:
            return jsonify(error=str(exc), current=estimator.describe()), 400
        except (OSError, RuntimeError) as exc:
            app.logger.exception("Loading the model failed")
            return jsonify(error=f"Could not load this model: {exc}", current=estimator.describe()), 503
        finally:
            busy.release()

    @app.post("/api/estimate")
    def estimate():
        try:
            form = request.form
            files = request.files.getlist("image")
            sample = form.get("sample")
            if sample:
                image = _open(sample=sample)
            elif len(files) == 1 and files[0].filename:
                image = _open(files[0])
            else:
                return jsonify(error="Pick a sample or upload one JPEG, PNG or WebP photo"), 400
            opts = _options(form)
        except (ValueError, OSError) as exc:
            return jsonify(error=str(exc)), 400

        if not busy.acquire(blocking=False):
            return jsonify(error="Another estimation is running; try again in a moment."), 409
        try:
            t0 = time.perf_counter()
            poses = estimator.model(image, **opts)
            elapsed = (time.perf_counter() - t0) * 1000
            return jsonify(
                results=[_payload(poses)],
                elapsed_ms=round(elapsed, 1),
                npu_ms=round(float(poses.inference_ms), 2),
                detection_ms=round(float(poses.detection_ms), 2),
                pose_ms=round(float(poses.pose_ms), 2),
                current=estimator.describe(),
            )
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, RuntimeError) as exc:
            app.logger.exception("Pose estimation failed")
            return jsonify(error=f"Pose estimation failed: {exc}"), 503
        finally:
            busy.release()

    return app


def main():
    parser = argparse.ArgumentParser(description="RTMPose WholeBody Single-Image Web Demo (Python SDK)")
    parser.add_argument("--models", type=Path, default=Path("models"),
                        help="folder with the RTMPose WholeBody and RTMDet person model folders")
    parser.add_argument("--model", help="pose model to start with (default: rtmpose_s_wb270e)")
    parser.add_argument("--detector", help="companion person detector to start with (default: rtmdet_nano_person)")
    parser.add_argument("--precision", choices=PRECISIONS,
                        help="precision to start with (default: model's default_precision)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51120)
    args = parser.parse_args()

    models, detectors = discover_models(args.models)
    if not models:
        parser.error(f"no RTMPose WholeBody model for this device in {args.models}; download one first")
    if not detectors:
        parser.error(f"no RTMDet person detector for this device in {args.models}; download one first")

    name = args.model or ("rtmpose_s_wb270e" if "rtmpose_s_wb270e" in models else next(iter(models)))
    if name not in models:
        parser.error(f"{name} is not installed; installed models: {', '.join(models)}")
    det_name = args.detector or ("rtmdet_nano_person" if "rtmdet_nano_person" in detectors else next(iter(detectors)))
    if det_name not in detectors:
        parser.error(f"{det_name} is not installed; installed detectors: {', '.join(detectors)}")
    precision = args.precision or models[name]["default"]
    if precision not in models[name]["precisions"]:
        parser.error(f"{name} has no {precision} files here; available: {', '.join(models[name]['precisions'])}")

    estimator = Estimator(models, detectors, name, det_name, precision)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        make_app(estimator).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        estimator.model.close()


if __name__ == "__main__":
    main()
