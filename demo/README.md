# Web Demo

Follow [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model).

This repository provides two standalone Web Demos that run independently with no shared server or frontend coupling:

| Web Demo | Launch command (from Demo root) | Default port | Purpose |
| --- | --- | --- | --- |
| Python SDK (single image) | `bash demo/python/run.sh --port 51120` | `51120` | Single-image 133-keypoint whole-body pose estimation using only `.venv` and the public Python SDK (zero GStreamer / `python3-gi` dependency) |
| GStreamer (multi-stream video) | `bash demo/gstreamer/run.sh --port 51121` | `51121` | Up to 16 hardware-decoded video streams through `pandorartmposepreproc` / `pandorartmposeinfer` / `pandorartmposepost` + `pandoraoverlay`, served over RTSP (`/overview` and `/zoom`) |

Both Web Demos auto-discover every RTMPose WholeBody model and companion RTMDet person detector in `models/` (`--models` selects another folder) and default to `rtmpose_s_wb270e` + `rtmdet_nano_person` (`w8a16`), overridable via `--model`, `--detector`, and `--precision`. Stop either server with `Ctrl+C`.

## Python SDK Web Demo (`demo/python/`)

From the Demo root, in the activated environment:

```bash
bash demo/python/run.sh --port 51120
```

Open `http://<device-ip>:51120`, replacing `<device-ip>` with the IP address of the device running the Demo.

Pick a sample image (`bus_stop.jpg`, `canal_path.jpg`, or `street.jpg`) or upload a JPEG, PNG, or WebP photo (up to 16 megapixels), then click **Estimate**. The page draws all 133 COCO-WholeBody keypoints (body, feet, face, left hand, right hand) and person bounding boxes, and reports pure on-device NPU inference time (`inference_ms`) along with the `det + pose` breakdown.

- **Pose**, **Detector**, and **Precision** switch live on the NPU (if loading fails, the previous model stays active).
- **Score ≥** sets the person detection confidence threshold; **Max** caps how many people are sent to RTMPose (`1..32`).
- **Kpt ≥** (raw SimCC peak score threshold, not restricted to `[0, 1]`) and **Boxes** redraw the canvas immediately without re-running the NPU.
- Picking a sample only fills the input; nothing runs until you click **Estimate**.
- Requires only the Demo `.venv` and public `pandora_rtmpose_wholebody` Python SDK; no GStreamer or `python3-gi` is needed.

## GStreamer Multi-Stream Web Demo (`demo/gstreamer/`)

From the Demo root, in the activated environment:

```bash
bash demo/gstreamer/run.sh --port 51121
```

Open `http://<device-ip>:51121`, replacing `<device-ip>` with the IP address of the device running the Demo.

Up to 16 videos run through one GStreamer pipeline on the device: hardware decoders, one three-element `pandorartmposepreproc -> pandorartmposeinfer -> pandorartmposepost` chain per pose model in use, `pandoraoverlay` drawing 133-keypoint skeletons in-place on NV12 before scaling and composition, and two hardware H.264 encoders serving two RTSP streams:

| Address | Content |
| --- | --- |
| `rtsp://<device-ip>:8554/overview` | All streams in one 1920×1080 grid (~8 Mbit/s) |
| `rtsp://<device-ip>:8554/zoom` | The stream selected on the page, at its native resolution (~6 Mbit/s) |

- **Inputs**: bundled sample videos in `samples/videos/` (`solo_dance.mp4` and `duo_workout.mp4`). Defaults to 16 streams (8× `solo_dance.mp4` + 8× `duo_workout.mp4`); use **Fill 4** / **Fill 16**, upload an H.264 MP4 (up to 1920×1080, 64 MB), or enter an `rtsp://` or `rtmp://` camera URL.
- **Per-stream pose model**: each stream can select any installed RTMPose size or **No pose** (passthrough). Streams using the same pose model share one three-element `preproc -> infer -> post` chain.
- **Detector / Score ≥ / Max / Interval**: choose the companion RTMDet detector (default `rtmdet_nano_person`), person threshold, per-frame `max-detections` cap, and `Interval` (`Every frame (0)` / `Skip 1 (1)` / `Skip 2 (2)`). `Interval` updates `pandorartmposepreproc.interval` live while a session is running without restarting the pipeline.
- **Live telemetry & on-video HUD**: each stream tile displays source FPS and model analyses/s, and each stream overlays the live source FPS + model analysis rate in the top-right corner of both `/overview` tiles and `/zoom`. The page also shows `/overview` & `/zoom` bitrates and connected clients, 60-second per-core CPU and memory charts, and the exact GStreamer pipeline running on the device.

Requires the system Python GStreamer bindings (`/usr/bin/python3` with `python3-gi`, preinstalled on Aidlux images) and the plugins in `gstreamer/plugins/`. Use `--system-python` or `--rtsp-port` to override defaults. Uploaded videos live in a temporary directory on the device and are removed when the Demo stops.
