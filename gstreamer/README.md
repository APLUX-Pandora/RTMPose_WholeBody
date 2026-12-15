# GStreamer

Run real-time person detection and 133-keypoint whole-body pose estimation on Qualcomm NPU directly inside hardware video pipelines. `pandorartmposepreproc`, `pandorartmposeinfer`, and `pandorartmposepost` form a three-stage pipelined GStreamer chain: put them straight after the board's hardware decoder, and they detect people and estimate 133-keypoint whole-body poses with frame-accurate synchronization. `pandoraoverlay` draws the skeletons (and optional bounding boxes) in-place on NV12 buffers.

![Two people with 133-keypoint whole-body skeletons drawn by pandoraoverlay](assets/quick_start.jpg)

## Quick start

Decode a video file, estimate 133-keypoint whole-body poses, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorartmposepreproc ─► pandorartmposeinfer ─► pandorartmposepost ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                   EGL/CPU batch            RTMDet + RTMPose NPU   decode & ROI meta     draws skeletons
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
Serving rtsp://<board-ip>:8554/pose (on the board itself: rtsp://127.0.0.1:8554/pose); Ctrl-C stops
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose
```

You see the bundled `samples/videos/solo_dance.mp4` video with 133-keypoint whole-body skeletons overlaid. Open the stream in one player at a time. Pass your own H.264 MP4 as the first argument (`gstreamer/examples/01_quick_start.sh samples/videos/duo_workout.mp4`). Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
multifilesrc loop=true ! h264parse ! identity sync=true   # read looped H.264 in real time
  ! qtic2vdec ! video/x-raw(memory:GBM),format=NV12       # hardware decode to NV12
  ! queue ! pandorartmposepreproc backend=auto interval=0 # Pandora::VisionEgl zero-copy NV12 batching (CPU NEON fallback)
  ! queue ! pandorartmposeinfer model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16
                                                           # batched RTMDet + 133-kpt RTMPose on NPU
  ! queue ! pandorartmposepost score-threshold=0.5 max-detections=32
                                                           # stateless SimCC decode & ROI metadata
  ! pandoraoverlay draw-boxes=false                        # draw skeletons in-place on NV12
  ! qtic2venc ! h264parse ! rtph264pay name=pay0           # hardware encode and send over RTSP
```

To add whole-body pose estimation to a pipeline of your own, insert `queue ! pandorartmposepreproc ! queue ! pandorartmposeinfer model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16 ! queue ! pandorartmposepost` right after the hardware decoder, and `pandoraoverlay draw-boxes=false` right after `pandorartmposepost` (always before scaling, cropping, or composition).

Feed hardware-decoded `NV12` directly into `pandorartmposepreproc` — do **not** insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmposepreproc`, as that adds CPU color conversion and bypasses the zero-copy `Pandora::VisionEgl` NV12 path.

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` (`infer`) | required | Pose model folder (`models/rtmpose_s_wb270e`, `rtmpose_m_wb270e`, `rtmpose_l_wb270e`) |
| `detector` (`infer`) | optional (`NULL`) | Built-in person detector folder (`models/rtmdet_nano_person` or `models/rtmdet_m_person`); omit for upstream ROI mode |
| `precision` (`infer`) | `w8a16` | Quantization precision loaded from the model folder(s) |
| `interval` (`preproc`) | `0` | Frames skipped between inferences per stream (`0` = every frame, live) |
| `score-threshold` (`post`) | `0.5` | Minimum person detection confidence in `(0, 1]` (live) |
| `max-detections` (`post`) | `32` | Maximum persons per frame (`1..300`, live) |

The examples accept `MODEL`, `DETECTOR`, `PRECISION`, `BACKEND`, `INTERVAL`, `DEVICE_ID`, `SCORE_THRESHOLD`, `MAX_DETECTIONS`, and `DRAW_BOXES` as environment variables. Live properties (`interval` on `preproc`; thresholds and switches on `post`) can also be changed while the pipeline runs. See [PLUGIN_API.md](PLUGIN_API.md) for all properties, keypoints, metadata, and bus messages.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | N videos decoded, one three-element chain for all, one grid encoded and served as RTSP; `demo/gstreamer/` Web Demo runs the same pipeline |
| [03 Pose on RTSP cameras](#03-pose-on-rtsp-cameras) | Pulls 1–4 live RTSP streams with `queue leaky=downstream` and pushes a 2×2 view |
| [04 Read the results](#04-read-the-results) | Reads person boxes and 133-keypoint poses in your own Python or C code |
| [05 Input formats](#05-input-formats) | Compares `GBM NV12 EGL`, `GBM NV12 CPU`, and `RGB` paths on the same video |
| [06 External detector](#06-external-detector) | Runs pose-only `preproc/infer/post` on upstream `GstVideoRegionOfInterestMeta` boxes |

### 02 Many streams

```bash
gstreamer/examples/02_many_streams.sh 4                          # 4 streams, all analyzed
DETECT="0 2" gstreamer/examples/02_many_streams.sh 4             # analyze streams 0 and 2 only
INTERVAL=1 gstreamer/examples/02_many_streams.sh 16              # 16 streams, infer every 2nd frame
```

Open `rtsp://<board-ip>:8554/overview` in VLC or ffplay. The terminal prints CPU and memory usage every 5 seconds. Each analyzed stream passes through `pandoraoverlay draw-boxes=false` before `qtivcomposer` scales it into the grid.

### 03 Pose on RTSP cameras

To try it on one board, start a source stream and an RTSP sink in two other terminals:

```bash
gstreamer/basics/05_rtsp_serve.sh samples/videos/solo_dance.mp4
gstreamer/basics/05_rtsp_serve.sh --record
```

Then run:

```bash
gstreamer/examples/03_pose_rtsp.sh rtsp://127.0.0.1:8555/live rtsp://127.0.0.1:8554/live
```

Each camera branch uses `queue max-size-buffers=1 leaky=downstream` before `pandorartmposepreproc` so live streams never accumulate latency while keeping frames and skeletons 100% synchronized. Watch the pushed 2×2 output at `rtsp://<board-ip>:8555/live`. Press `Ctrl-C` to stop.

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

Both default to `samples/videos/solo_dance.mp4` (or accept your own H.264 MP4 as the first argument) and attach a pad probe after `pandorartmposepost` to read `GstVideoRegionOfInterestMeta` (`ObjectDetection` + `PoseEstimation`) from output buffers.

### 05 Input formats

Compare the three preprocessing/input paths on the same video source (`samples/videos/duo_workout.mp4`):

```bash
gstreamer/examples/05_input_formats.sh                 # runs egl, cpu, and rgb (FORMAT=all)
FORMAT=egl gstreamer/examples/05_input_formats.sh      # hardware-decoded NV12 -> Pandora::VisionEgl Compute Shader (default)
FORMAT=cpu gstreamer/examples/05_input_formats.sh      # hardware-decoded NV12 -> CPU NEON fallback
FORMAT=rgb gstreamer/examples/05_input_formats.sh      # system-memory RGB (for OpenCV / appsrc sources only)
```

Use direct `NV12` (`backend=auto`, defaulting to `Pandora::VisionEgl` with automatic CPU NEON fallback) for all hardware-decoded video and camera pipelines. Do **not** insert `videoconvert ! video/x-raw,format=RGB` after a hardware decoder.

### 06 External detector

Omit `detector=` on `pandorartmposeinfer` to run **pose-only** mode: `pandorartmposepreproc` crops upstream `GstVideoRegionOfInterestMeta` person boxes and feeds them straight to `pandorartmposeinfer` and `pandorartmposepost`:

```bash
gstreamer/examples/06_with_yolov5.sh                             # standalone with sample box
YOLOV5_REPO=/path/to/YOLOv5 gstreamer/examples/06_with_yolov5.sh # live YOLOv5s -> pose-only chain
```

## Requirements

Ubuntu 22.04 or later (aarch64) with GStreamer 1.20+ on QTI IM SDK (e.g. QCS8550 AidLux 22.04) or mainline Linux V4L2 (e.g. IQ9 / QCS9075 Ubuntu 24.04). You also need a device license: without a valid one (`sudo lms check`), `pandorartmposeinfer` refuses to start and reports the authorization error. [basics/profile.sh](basics/profile.sh) auto-detects the board's decoder, encoder and composer (`qtic2vdec`/`qtic2venc`/`qtivcomposer` vs `v4l2h264dec`/`v4l2h264enc`/`compositor`).

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, keypoints, outputs, `pandoraoverlay`, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorartmpose.so` (`pandorartmposepreproc`, `pandorartmposeinfer`, `pandorartmposepost`) and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
