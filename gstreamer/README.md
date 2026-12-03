# GStreamer

Run real-time person detection and 133-keypoint whole-body pose estimation on Qualcomm NPU directly inside hardware video pipelines. `pandorartmpose` is a multi-stream GStreamer element: place it after the board's hardware decoder, and it detects people with its built-in RTMDet companion detector and estimates 133-keypoint whole-body poses (body, feet, face and both hands) in every frame. `pandoraoverlay` draws the skeletons (and optional bounding boxes) in-place on NV12 buffers.

![Two people with 133-keypoint whole-body skeletons drawn by pandoraoverlay](assets/quick_start.jpg)

## Quick start

Decode a video file, estimate 133-keypoint whole-body poses, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorartmpose ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                   person + 133-kpt  draws skeletons
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model), download the sample videos and run the quick start:

```bash
hf download APLUX-Pandora/RTMPose_WholeBody --local-dir . --include "samples/videos/*"
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh samples/videos/duo_workout.mp4
```

It prints the stream's address:

```text
Serving rtsp://<board-ip>:8554/pose (on the board itself: rtsp://127.0.0.1:8554/pose); Ctrl-C stops
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose
```

You see the video with 133-keypoint whole-body skeletons overlaid. Open the stream in one player at a time. Pass your own H.264 MP4 as the first argument (`gstreamer/examples/01_quick_start.sh my_video.mp4`). Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
multifilesrc loop=true ! h264parse ! identity sync=true   # read looped H.264 in real time
  ! qtic2vdec ! video/x-raw(memory:GBM),format=NV12       # hardware decode to NV12
  ! pandorartmpose model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16
                                                           # person detection + 133-kpt pose on NPU
  ! pandoraoverlay draw-boxes=false                        # draw skeletons in-place on NV12
  ! qtic2venc ! h264parse ! rtph264pay name=pay0           # hardware encode and send over RTSP
```

To add whole-body pose estimation to a pipeline of your own, insert `pandorartmpose model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16` right after the decoder, and `pandoraoverlay draw-boxes=false` right after it (always before scaling, cropping or composition).

`pandorartmpose` natively supports `NV12` (`memory:GBM` or system memory), `RGB`, and `BGR`. Feed hardware-decoded `NV12` directly into `pandorartmpose` — it automatically detects the format and colorimetry (`BT.601` / `BT.709`) and uses the fused `pandora-vision` NV12 NEON preprocessing fast path with no extra parameters. Do **not** insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmpose`, as that adds CPU color conversion and bypasses the fused NV12 fast path.

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` | required | Pose model folder (`models/rtmpose_s_wb270e`, `rtmpose_m_wb270e`, `rtmpose_l_wb270e`) |
| `detector` | optional (`NULL`) | Built-in person detector folder (`models/rtmdet_nano_person` or `models/rtmdet_m_person`); omit to consume upstream `GstVideoRegionOfInterestMeta` person boxes (e.g. from `pandorayolov5`) |
| `precision` | `w8a16` | Quantization precision loaded from the model folder(s) |
| `score-threshold` | `0.5` | Minimum person detection confidence in `(0, 1]` (built-in detector mode) |
| `max-detections` | `32` | Maximum persons per frame sent to RTMPose (`1..300`) |
| `analysis-fps` | `10.0` | Target NPU analysis rate per stream |

#### Switching built-in detectors vs using an external detector (e.g. YOLOv5s)

```bash
# Built-in RTMDet-nano (fastest)
DETECTOR=models/rtmdet_nano_person gstreamer/examples/01_quick_start.sh

# Built-in RTMDet-m (higher person recall)
DETECTOR=models/rtmdet_m_person gstreamer/examples/01_quick_start.sh

# External detector (YOLOv5s person detection -> pose-only pandorartmpose)
YOLOV5_REPO=/path/to/YOLOv5 gstreamer/examples/06_with_yolov5.sh
```

The examples accept `MODEL`, `DETECTOR`, `PRECISION`, `SCORE_THRESHOLD`, `MAX_DETECTIONS`, `ANALYSIS_FPS`, and `DRAW_BOXES` (default `false`) as environment variables. Thresholds, `max-detections` and `analysis-fps` can also change while the pipeline runs. See [PLUGIN_API.md](PLUGIN_API.md) for every property, [Keypoints](PLUGIN_API.md#keypoints), `pandoraoverlay` properties and buffer metadata.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decode N videos, run one `pandorartmpose` across all or selected streams, draw skeletons with `pandoraoverlay` before composition, and serve one 1080p grid over RTSP |
| [03 Pose on RTSP cameras](#03-pose-on-rtsp-cameras) | Pull 1–4 RTSP cameras, estimate poses, draw skeletons and push a 2×2 view to an RTSP server |
| [04 Read the results](#04-read-the-results) | Read `ObjectDetection` and `PoseEstimation` buffer metadata in Python or C |
| [05 Input formats](#05-input-formats) | Compare the hardware-decoded NV12 direct fast path (recommended) vs the system-memory RGB input path on the same video source |
| [06 External detector (YOLOv5s)](#06-external-detector-yolov5s) | Chain `pandorayolov5 class-id=0` (or custom upstream ROI boxes) into pose-only `pandorartmpose` (no `detector=` property) |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh                         # 4 streams by default
gstreamer/examples/02_many_streams.sh 8                       # 8 streams (uses bus_stop.mp4)
gstreamer/examples/02_many_streams.sh my_video.mp4 8          # 8 streams from your own MP4
DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh 8      # analyze selected streams only
```

Open `rtsp://<board-ip>:8554/overview` in VLC or ffplay. The terminal prints CPU and memory usage every 5 seconds. Each analyzed stream passes through `pandoraoverlay draw-boxes=false` before `qtivcomposer` scales it into the grid. Hardware codec sessions cap concurrent decoders next to the encoder at 16 on QCS8550.

### 03 Pose on RTSP cameras

To try it on one board, start a source stream and an RTSP sink in two other terminals:

```bash
gstreamer/basics/05_rtsp_serve.sh bus_stop.mp4
gstreamer/basics/05_rtsp_serve.sh --record
```

Then run:

```bash
gstreamer/examples/03_pose_rtsp.sh rtsp://127.0.0.1:8555/live rtsp://127.0.0.1:8554/live
```

Watch the pushed 2×2 output at `rtsp://<board-ip>:8555/live`. Press `Ctrl-C` to stop; the script prints a summary of analyzed frames and detected persons.

### 04 Read the results

Python (uses system Python with `python3-gi`):

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py
```

C:

```bash
gstreamer/examples/04_read_results/build.sh
gstreamer/examples/04_read_results/read_results
```

Both auto-generate `bus_stop.mp4` if omitted (or accept your own H.264 MP4 as the first argument) and attach a pad probe after `pandorartmpose` to read `GstVideoRegionOfInterestMeta` (`ObjectDetection` + `PoseEstimation`) from output buffers.

### 05 Input formats

Compare the recommended hardware-decoded `NV12` direct fast path against a system-memory `RGB` input path on the same video source:

```bash
gstreamer/examples/05_input_formats.sh                 # runs both nv12 and rgb (FORMAT=all)
FORMAT=nv12 gstreamer/examples/05_input_formats.sh     # hardware-decoded NV12 direct (recommended)
FORMAT=rgb  gstreamer/examples/05_input_formats.sh     # system-memory RGB input path
```

Example output on the 10 s 1080p30 `bus_stop.mp4` sample:

```text
=== [nv12] Hardware-decoded NV12 (GBM) direct -> pandorartmpose (fused NV12 NEON fast path, recommended) ===
  result:     4 frames analyzed, 2 persons in the last one
  wall time:  0.77 s (767.1 ms)
  throughput: 391.1 FPS (300 frames)
=== [rgb] System-memory RGB -> pandorartmpose (for OpenCV / appsrc / software RGB sources; do NOT convert hardware NV12 to RGB) ===
  result:     60 frames analyzed, 2 persons in the last one
  wall time:  6.73 s (6733.6 ms)
  throughput: 44.6 FPS (300 frames)
```

Use the `NV12` direct path for all hardware-decoded video and camera pipelines — `pandorartmpose` detects `NV12` and its colorimetry (`BT.601` / `BT.709`) automatically and runs the fused `pandora-vision` NV12 NEON preprocessing fast path. Do **not** insert `videoconvert ! video/x-raw,format=RGB` after a hardware decoder. Use the `RGB` path only when your upstream already produces system-memory RGB frames (for example OpenCV, `appsrc`, or software RGB sources), where `pandorartmpose` accepts `RGB` natively without converting back to NV12.

### 06 External detector (YOLOv5s)

Omit the `detector=` property on `pandorartmpose` to run **pose-only** mode: `pandorartmpose` loads only RTMPose WholeBody and consumes person boxes attached upstream via standard `GstVideoRegionOfInterestMeta` (`ObjectDetection` with `label="person"` or `class-id=0`, or raw person ROIs).

Because Qualcomm QNN enforces one HTP runtime per process, run an external QNN detector (such as `pandora_yolov5`) in a separate process and pass its `[x1, y1, x2, y2]` person boxes to a GStreamer pad probe (or use an in-process non-QNN detector/tracker):

```bash
# Run with live YOLOv5s person detection (Process 1) -> pose-only pandorartmpose (Process 2)
YOLOV5_REPO=/path/to/YOLOv5 gstreamer/examples/06_with_yolov5.sh

# Or run standalone with built-in sample person boxes (no YOLOv5 repo required)
gstreamer/examples/06_with_yolov5.sh
```

The C pad-probe source lives in `gstreamer/examples/06_upstream_roi/inject_boxes.c` (built automatically by `06_upstream_roi/build.sh`).

## Requirements

Ubuntu 22.04 or later (aarch64) with GStreamer 1.20+ and the board's Qualcomm hardware video elements. You also need a device license: without a valid one (`sudo lms check`), `pandorartmpose` refuses to start and reports the authorization error. On another board image, change only [basics/profile.sh](basics/profile.sh), which names the decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, keypoints, outputs, `pandoraoverlay`, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorartmpose.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
