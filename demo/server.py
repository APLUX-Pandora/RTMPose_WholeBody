#!/usr/bin/env python3
"""Web Demo for RTMPose WholeBody (133-keypoint whole-body pose estimation on Qualcomm NPU).

Serves two tabs matching the Pandora Vision Demo layout:
  /        Single image whole-body pose estimation via pandora_rtmpose_wholebody
  /video   Multi-stream GStreamer pipeline (pandorartmpose + pandoraoverlay) served over RTSP
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from pandora_rtmpose_wholebody import PoseEstimationModel
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parent
ASSETS = DEMO / "examples" / "assets"
VIDEOS = DEMO / "samples" / "videos"
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")
MAX_STREAMS = 16
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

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
SAMPLE_VIDEO_ORDER = ("solo_dance.mp4", "duo_workout.mp4")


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


class Video:
    """Runs demo/video_worker.py (system Python, GStreamer) for one multi-stream session at a time."""

    def __init__(self, models, detectors, default, default_detector, python, rtsp_port):
        self.models = models
        self.detectors = detectors
        self.default = default
        self.default_detector = default_detector
        self.python = python
        self.rtsp_port = rtsp_port
        self.work = Path(tempfile.mkdtemp(prefix="rtmpose-demo-"))
        self.uploads = {}
        self.cache = {}
        self.process, self.port = None, None
        self.lock = threading.Lock()
        self.reason = self._check()
        atexit.register(self.close)

    def _env(self):
        import pandora_runtime
        env = dict(os.environ)
        plugins = str(DEMO / "gstreamer" / "plugins")
        runtime = str(Path(pandora_runtime.__file__).resolve().parent)
        env["GST_PLUGIN_PATH"] = plugins + (":" + env["GST_PLUGIN_PATH"] if env.get("GST_PLUGIN_PATH") else "")
        env["LD_LIBRARY_PATH"] = runtime + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        return env

    def _check(self):
        probe_cmd = [
            self.python, "-c",
            "import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); "
            "print(all(Gst.ElementFactory.find(e) for e in ('pandorartmpose', 'pandoraoverlay')))",
        ]
        probe = subprocess.run(probe_cmd, capture_output=True, text=True, env=self._env())
        if probe.returncode != 0:
            return f"The video page needs the GStreamer Python bindings in {self.python} (package python3-gi)."
        if probe.stdout.strip() != "True":
            return "The GStreamer elements in gstreamer/plugins cannot be loaded; run source gstreamer/setup_env.sh."
        return None

    def samples(self):
        if not VIDEOS.is_dir():
            return []
        found = sorted(p.name for p in VIDEOS.glob("*.mp4") if p.is_file())
        return sorted(
            found,
            key=lambda n: (SAMPLE_VIDEO_ORDER.index(n) if n in SAMPLE_VIDEO_ORDER else len(SAMPLE_VIDEO_ORDER), n),
        )

    def convert(self, source, name):
        target = self.work / f"{uuid.uuid4().hex}.h264"
        out = subprocess.run([self.python, str(ROOT / "video_worker.py"), "--probe", str(source), str(target)],
                             capture_output=True, text=True, env=self._env(), timeout=180)
        try:
            info = json.loads(out.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise ValueError("Could not read this video") from None
        if "error" in info:
            raise ValueError(info["error"])
        return dict(info, name=name, path=str(target))

    def sample(self, name):
        if name not in self.samples():
            raise ValueError(
                f"Sample video {name} not found in samples/videos/. Download with: "
                'hf download APLUX-Pandora/RTMPose_WholeBody --local-dir . --include "samples/videos/*"'
            )
        if name not in self.cache:
            self.cache[name] = self.convert(VIDEOS / name, name)
        return self.cache[name]

    def upload(self, storage):
        source = self.work / f"upload-{uuid.uuid4().hex}.mp4"
        storage.save(source)
        try:
            entry = self.convert(source, Path(storage.filename or "upload.mp4").name)
        finally:
            source.unlink(missing_ok=True)
        key = uuid.uuid4().hex[:12]
        self.uploads[key] = entry
        return key, entry

    @staticmethod
    def url_input(url):
        url = url.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\"'\\!" for ch in url):
            raise ValueError("Stream address contains unsupported characters")
        if re.fullmatch(r"rtsp://[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtsp", "url": url}
        if re.fullmatch(r"rtmp://[^/\s\"'\\!]+/[^/\s\"'\\!]+/[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtmp", "url": url}
        if url.startswith("rtmp://"):
            raise ValueError("RTMP addresses need an application and a stream name: rtmp://host/app/stream")
        raise ValueError(f"Use an rtsp:// or rtmp:// address: {url}")

    def pick_estimator(self, item):
        choice = (item["model"], item.get("precision")) if "model" in item else self.default
        if choice[0] == "":
            return None
        if choice[0] not in self.models or choice[1] not in self.models[choice[0]]["precisions"]:
            raise ValueError("Choose an installed pose model and precision for every stream")
        return choice

    def start(self, spec):
        inputs, chosen = [], []
        for item in spec.get("inputs", []):
            chosen.append(self.pick_estimator(item))
            kind, value = item.get("type"), str(item.get("value", ""))
            if kind == "sample":
                inputs.append(dict(self.sample(value), kind="file"))
            elif kind == "upload":
                if value not in self.uploads:
                    raise ValueError("An uploaded video is no longer available; upload it again")
                inputs.append(dict(self.uploads[value], kind="file"))
            elif kind == "url":
                inputs.append(self.url_input(value))
        if not 1 <= len(inputs) <= MAX_STREAMS:
            raise ValueError(f"Choose 1 to {MAX_STREAMS} inputs")

        det_name = str(spec.get("detector") or self.default_detector)
        if det_name not in self.detectors:
            raise ValueError("Choose an installed person detector")
        det_folder = Path(self.detectors[det_name]["path"]).resolve()

        try:
            score = float(spec.get("score_threshold", 0.5))
            max_det = int(spec.get("max_detections", 32))
            kpt_thr = float(spec.get("keypoint_threshold", 0.3))
            analysis_fps = float(spec.get("analysis_fps", 120.0))
        except (TypeError, ValueError):
            raise ValueError("Thresholds, max persons and analysis FPS must be numbers") from None
        if not 0 < score <= 1:
            raise ValueError("The score threshold must be in (0, 1]")
        if not 1 <= max_det <= 300:
            raise ValueError("Max persons must be in 1..300")
        if not 0 <= kpt_thr <= 100:
            raise ValueError("The keypoint threshold must be in [0, 100]")
        if not 0.1 <= analysis_fps <= 120.0:
            raise ValueError("Analysis FPS must be in [0.1, 120]")

        pairs = sorted({c for c in chosen if c}, key=chosen.index)
        estimators = []
        for name, precision in pairs:
            folder = Path(self.models[name]["path"]).resolve()
            estimators.append({
                "model": str(folder),
                "detector": str(det_folder),
                "name": name,
                "detector_name": det_name,
                "precision": precision,
            })
        for entry, choice in zip(inputs, chosen):
            entry["estimator"] = pairs.index(choice) if choice else None

        config = {
            "inputs": inputs,
            "estimators": estimators,
            "score_threshold": score,
            "max_detections": max_det,
            "keypoint_threshold": kpt_thr,
            "draw_boxes": bool(spec.get("draw_boxes", False)),
            "analysis_fps": analysis_fps,
        }
        with self.lock:
            self._stop()
            path = self.work / "session.json"
            path.write_text(json.dumps(config))
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            self.process = subprocess.Popen(
                [self.python, str(ROOT / "video_worker.py"), "--port", str(self.port),
                 "--rtsp-port", str(self.rtsp_port), "--config", str(path)],
                env=self._env(), cwd=str(DEMO),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        for _ in range(50):
            if self.stats() is not None:
                return
            time.sleep(0.2)
        raise RuntimeError("The video worker did not start")

    def _call(self, method, path, timeout=3, *, port=None):
        if port is None:
            with self.lock:
                if self.process is None:
                    return None
                port = self.port
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with NO_PROXY.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            try:
                return json.load(exc)
            except ValueError:
                return None
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def stats(self):
        with self.lock:
            proc, port = self.process, self.port
        if proc is None:
            return None
        data = self._call("GET", "/stats", port=port)
        if data is None and proc.poll() is not None:
            with self.lock:
                if self.process is proc:
                    self.process = None
        return data

    def select(self, index):
        return self._call("POST", f"/select?i={int(index)}")

    def set_analysis_fps(self, fps):
        return self._call("POST", f"/analysis-fps?fps={float(fps):g}")

    def _stop(self):
        proc, port = self.process, self.port
        self.process, self.port = None, None
        if proc is not None:
            self._call("POST", "/stop", port=port)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdin.close()

    def stop(self):
        with self.lock:
            self._stop()

    def close(self):
        self.stop()
        shutil.rmtree(self.work, ignore_errors=True)


def make_app(estimator: Estimator, video: Video) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    busy = estimator.busy

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/video")
    def video_page():
        return send_from_directory(ROOT / "static", "video.html")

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

    @app.get("/api/video/info")
    def video_info():
        models = [{"name": name, "precisions": m["precisions"], "default": m["default"]}
                  for name, m in video.models.items()]
        detectors = [{"name": name, "precisions": d["precisions"], "default": d["default"]}
                     for name, d in video.detectors.items()]
        return jsonify(
            available=video.reason is None,
            reason=video.reason,
            samples=video.samples(),
            models=models,
            detectors=detectors,
            default={"model": video.default[0], "precision": video.default[1]},
            default_detector=video.default_detector,
            max_streams=MAX_STREAMS,
            rtsp_port=video.rtsp_port,
            session=video.stats(),
        )

    @app.post("/api/video/upload")
    def video_upload():
        if video.reason is not None:
            return jsonify(error=video.reason), 503
        file = request.files.get("video")
        if file is None or not file.filename:
            return jsonify(error="Choose an H.264 mp4 file"), 400
        try:
            key, entry = video.upload(file)
            return jsonify(id=key, name=entry["name"], width=entry["width"], height=entry["height"],
                           framerate=entry["framerate"], seconds=entry["seconds"])
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/video/start")
    def video_start():
        if video.reason is not None:
            return jsonify(error=video.reason), 503
        data = request.get_json(force=True, silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Expected a JSON object"), 400
        try:
            video.start(data)
            return jsonify(ok=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, RuntimeError) as exc:
            app.logger.exception("Starting the video pipeline failed")
            return jsonify(error=str(exc)), 503

    @app.post("/api/video/stop")
    def video_stop():
        video.stop()
        return jsonify(ok=True)

    @app.post("/api/video/select")
    def video_select():
        data = request.get_json(force=True, silent=True) or {}
        result = video.select(data.get("index", 0))
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/analysis-fps")
    def video_analysis_fps():
        data = request.get_json(force=True, silent=True) or {}
        try:
            fps = float(data.get("analysis_fps"))
        except (TypeError, ValueError):
            return jsonify(error="Analysis FPS must be a number"), 400
        if not 0.1 <= fps <= 120.0:
            return jsonify(error="Analysis FPS must be in [0.1, 120]"), 400
        result = video.set_analysis_fps(fps)
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.get("/api/video/stats")
    def video_stats():
        data = video.stats()
        return jsonify(data) if data is not None else (jsonify(state="idle"), 200)

    return app


def main():
    parser = argparse.ArgumentParser(description="RTMPose WholeBody Web Demo")
    parser.add_argument("--models", type=Path, default=Path("models"),
                        help="folder with the RTMPose WholeBody and RTMDet person model folders")
    parser.add_argument("--model", help="pose model to start with (default: rtmpose_s_wb270e)")
    parser.add_argument("--detector", help="companion person detector to start with (default: rtmdet_nano_person)")
    parser.add_argument("--precision", choices=PRECISIONS,
                        help="precision to start with (default: model's default_precision)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51120)
    parser.add_argument("--system-python", default="/usr/bin/python3",
                        help="Python with the GStreamer bindings, for the video page")
    parser.add_argument("--rtsp-port", type=int, default=8554, help="RTSP port of the video page's output streams")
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
        vid_model = ("rtmpose_s_wb270e", "w8a16") if "w8a16" in models.get("rtmpose_s_wb270e", {}).get("precisions", ()) else (name, precision)
        vid_det = "rtmdet_nano_person" if "rtmdet_nano_person" in detectors else det_name
        video = Video(models, detectors, vid_model, vid_det, args.system_python, args.rtsp_port)
        make_app(estimator, video).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        estimator.model.close()


if __name__ == "__main__":
    main()
