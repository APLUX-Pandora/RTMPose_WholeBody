# Web Demo

Follow [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model).

From the Demo root, in the activated environment:

```bash
bash demo/run.sh --port 51120
```

The Demo auto-discovers every RTMPose WholeBody model and companion RTMDet person detector in `models/` (`--models` selects another folder). It starts with `rtmpose_m_wb270e` + `rtmdet_m_person` (`w8a16`) on both tabs (`--model`, `--detector`, and `--precision` override startup choices).

Open `http://<device-ip>:51120`, replacing `<device-ip>` with the IP address of the device running the Demo.

## Single image

Pick a sample image (`bus_stop.jpg`, `canal_path.jpg`, or `street.jpg`) or upload a JPEG, PNG, or WebP photo (up to 16 megapixels), then click **Estimate**. The page draws all 133 COCO-WholeBody keypoints (body, feet, face, left hand, right hand) and person bounding boxes, and shows the NPU latency breakdown (`det + pose`).

- **Pose**, **Detector**, and **Precision** switch live on the NPU (if loading fails, the previous model stays active).
- **Score ≥** sets the person detection confidence threshold; **Max** caps how many people are sent to RTMPose (`1..32`).
- **Kpt ≥** (raw SimCC peak score threshold, not restricted to `[0, 1]`) and **Boxes** redraw the canvas immediately without re-running the NPU.
- Picking a sample only fills the input; nothing runs until you click **Estimate**.

## Video streams

Up to 16 videos run through one GStreamer pipeline on the device: hardware decoders, one `pandorartmpose` per pose model in use, `pandoraoverlay` drawing 133-keypoint skeletons in-place on NV12 before scaling and composition, and two hardware H.264 encoders serving two RTSP streams:

| Address | Content |
| --- | --- |
| `rtsp://<device-ip>:8554/overview` | All streams in one 1920×1080 grid (~8 Mbit/s) |
| `rtsp://<device-ip>:8554/zoom` | The stream selected on the page, at its native resolution (~6 Mbit/s) |

- **Inputs**: defaults to 16 streams playing the built-in 2-person non-crowd `bus_stop.mp4` sample (generated automatically on demand from `examples/assets/bus_stop.jpg`). Use **Fill 4** / **Fill 16**, upload an H.264 MP4 (up to 1920×1080, 64 MB), or enter an `rtsp://` or `rtmp://` camera URL.
- **Per-stream pose model**: each stream can select any installed RTMPose size or **No pose** (passthrough). Streams using the same pose model share one `pandorartmpose` element.
- **Detector / Score ≥ / Max**: choose the companion RTMDet detector (default `rtmdet_m_person`), person threshold, and per-frame `max-detections` cap.
- **Live telemetry**: shows per-stream FPS, analyses/s, detected persons, `/overview` & `/zoom` bitrates and connected clients, 60-second per-core CPU and memory charts, and the exact GStreamer pipeline running on the device.

The Video streams tab requires the system Python GStreamer bindings (`/usr/bin/python3` with `python3-gi`, preinstalled on Aidlux images). Use `--system-python` or `--rtsp-port` to override defaults.

## Notes

Both tabs use the public `pandora_rtmpose_wholebody` Python SDK and `pandorartmpose` / `pandoraoverlay` GStreamer elements. Uploaded videos live in a temporary directory on the device and are removed when the Demo stops.
