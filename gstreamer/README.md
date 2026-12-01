# GStreamer

Run real-time person detection and 133-keypoint whole-body pose estimation on Qualcomm NPU directly inside hardware video pipelines. `pandorartmpose` is a multi-stream GStreamer element: place it after the board's hardware decoder, and it detects people with its built-in RTMDet companion detector and estimates 133-keypoint whole-body poses (body, feet, face and both hands) in every frame. `pandoraoverlay` draws the skeletons (and optional bounding boxes) in-place on NV12 buffers.

![Two people with 133-keypoint whole-body skeletons drawn by pandoraoverlay](assets/quick_start.jpg)

## Quick start

Decode a video file, estimate 133-keypoint whole-body poses, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorartmpose ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                   person + 133-kpt  draws skeletons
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

You see the video with 133-keypoint whole-body skeletons overlaid. Open the stream in one player at a time. Pass your own H.264 MP4 as the first argument (`gstreamer/examples/01_quick_start.sh my_video.mp4`). Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
multifilesrc loop=true ! h264parse ! identity sync=true   # read looped H.264 in real time
  ! qtic2vdec ! video/x-raw(memory:GBM),format=NV12       # hardware decode to NV12
  ! pandorartmpose model=models/rtmpose_m_wb270e detector=models/rtmdet_m_person precision=w8a16
                                                           # person detection + 133-kpt pose on NPU
  ! pandoraoverlay draw-boxes=false                        # draw skeletons in-place on NV12
  ! qtic2venc ! h264parse ! rtph264pay name=pay0           # hardware encode and send over RTSP
```

To add whole-body pose estimation to a pipeline of your own, insert `pandorartmpose model=models/rtmpose_m_wb270e detector=models/rtmdet_m_person precision=w8a16` right after the decoder, and `pandoraoverlay draw-boxes=false` right after it (always before scaling, cropping or composition).

### Change the settings

| Property | Default | Meaning |
| --- | --- | --- |
| `model` / `detector` | required | Pose model folder (`models/rtmpose_m_wb270e`) and person detector folder (`models/rtmdet_m_person`); switch by passing another downloaded folder |
| `precision` | `w8a16` | Quantization precision loaded from both model folders |
| `score-threshold` | `0.5` | Minimum person detection confidence in `(0, 1]` |
| `max-detections` | `32` | Maximum persons per frame sent to RTMPose (`1..300`) |
| `analysis-fps` | `10.0` | Target NPU analysis rate per stream |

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

## Requirements

Ubuntu 22.04 or later (aarch64) with GStreamer 1.20+ and the board's Qualcomm hardware video elements. You also need a device license: without a valid one (`sudo lms check`), `pandorartmpose` refuses to start and reports the authorization error. On another board image, change only [basics/profile.sh](basics/profile.sh), which names the decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): pads, properties, keypoints, outputs, `pandoraoverlay`, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorartmpose.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment
