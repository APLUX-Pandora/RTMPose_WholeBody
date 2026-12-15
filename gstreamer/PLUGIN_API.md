# GStreamer plugin API

`gstreamer/plugins/libgstpandorartmpose.so` · elements `pandorartmposepreproc`, `pandorartmposeinfer`, `pandorartmposepost` · Three-stage pipelined two-stage person detection (RTMDet) and 133-keypoint whole-body pose estimation (RTMPose WholeBody) across 1–32 video streams on Qualcomm NPU.

Back to the [GStreamer guide](README.md).

## Load the element

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorartmposepreproc
gst-inspect-1.0 pandorartmposeinfer
gst-inspect-1.0 pandorartmposepost
gst-inspect-1.0 pandoraoverlay
```

`pandorartmposeinfer` loads the pose model (and optional companion person detector) during the `NULL -> READY` state transition. Without a valid device license (`sudo lms check`), the state change fails and posts an authorization error on the GStreamer bus.

## Pads and caps

| Element | Pad | Direction | Caps |
| --- | --- | --- | --- |
| `pandorartmposepreproc` | `sink_%u` (Request, 1–32) | sink | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={NV12, RGB, BGR}` |
| `pandorartmposepreproc` | `src` (Always) | src | `application/x-pandora-rtmpose-tensor` (auto-negotiated with `pandorartmposeinfer`) |
| `pandorartmposeinfer` | `sink` (Always) | sink | `application/x-pandora-rtmpose-tensor` |
| `pandorartmposeinfer` | `src` (Always) | src | `application/x-pandora-rtmpose-output` |
| `pandorartmposepost` | `sink` (Always) | sink | `application/x-pandora-rtmpose-output` |
| `pandorartmposepost` | `src_%u` (Request, 1–32) | src | Same video caps as the paired `pandorartmposepreproc.sink_%u` |

Requesting `sink_N` on `pandorartmposepreproc` pairs with `src_N` on `pandorartmposepost` (`N` need not be contiguous; up to `max-batch`, default `32`; requesting beyond `max-batch` is refused). `pandorartmposepreproc` automatically queries downstream caps from `pandorartmposeinfer` to obtain the exact model input dimensions, channel order, normalization, and quantization parameters—no algorithm hyperparameters are configured on `preproc`.

`pandorartmposepreproc` natively accepts `NV12` (`memory:GBM` from hardware decoders or system memory), `RGB`, and `BGR`:
- On hardware-decoded DMA-BUF `NV12` (QTI IM SDK `video/x-raw(memory:GBM), format=NV12` on QCS8550 or mainline V4L2 `GstDmabufMemory` `NV12` on IQ-series platforms), it defaults to unified `pandora-vision` (`Pandora::VisionEgl`) **EGL 1.5 + GLES 3.2 Compute Shader** zero-copy preprocessing (`egl-active=true`) with persistent mapped output buffers and zero `LD_PRELOAD` requirement (supporting both QTI Adreno EGL and mainline Mesa Freedreno EGL).
- On system-memory `NV12`, `RGB`, `BGR`, or when hardware EGL is unavailable (`backend=cpu` or non-DMA-BUF memory), it automatically falls back to fused `pandora-vision` CPU NEON preprocessing (`egl-active=false`).
- **Do not** insert `videoconvert ! video/x-raw,format=RGB` after a hardware decoder before `pandorartmposepreproc`: doing so adds unnecessary CPU color conversion and bypasses the zero-copy NV12 path. See [examples/05_input_formats.sh](examples/05_input_formats.sh).

Straight-line serial pipeline fragment (two streams):

```text
pandorartmposepreproc name=pre backend=auto ! queue
  ! pandorartmposeinfer name=inf model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16 ! queue
  ! pandorartmposepost name=post score-threshold=0.5 max-detections=32

stream0 ! queue ! pre.sink_0   post.src_0 ! queue ! pandoraoverlay draw-boxes=false ! sink0
stream1 ! queue ! pre.sink_1   post.src_1 ! queue ! pandoraoverlay draw-boxes=false ! sink1
```

## Choose the model and precision

- `model` (on `pandorartmposeinfer`) points to a downloaded RTMPose WholeBody folder (for example `models/rtmpose_s_wb270e`).
- `detector` (on `pandorartmposeinfer`) points to a downloaded companion RTMDet person detector folder (for example `models/rtmdet_nano_person` or `models/rtmdet_m_person`). Omit or leave empty to run in **pose-only** mode consuming upstream `GstVideoRegionOfInterestMeta` person boxes (such as from `pandorayolov5 class-id=0`).
- `precision` selects the quantization precision for the pose model (`w8a16`, or empty to use `default_precision`). `detector-precision` selects the detector precision independently (empty uses `precision` or the detector's `default_precision`). Each folder's `model.json` resolves the `.bin.aidem` file for the current device SoC.
- Missing model folders, missing `.bin.aidem` files, invalid `device-id`, or unsupported SoC/precision combinations fail during `NULL -> READY` with a descriptive bus error.
- To switch models, precision, or `device-id`, set the properties while the element is in `NULL` state.

## Choose the streams

Connect only the streams you want to analyze to `pandorartmposepreproc.sink_%u` and collect them from `pandorartmposepost.src_%u`; unanalyzed streams bypass the three-element chain directly into downstream elements such as `qtivcomposer` or `compositor`. All streams attached to one chain share the same model pair and thresholds. To run a second model or different thresholds on another group of streams, add a second `preproc -> infer -> post` chain.

## Properties

### `pandorartmposepreproc`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `backend` | `string` | `"auto"` | `"auto"`, `"egl"`, `"cpu"` | at start | Preprocessing backend (`auto`: unified `Pandora::VisionEgl` EGL 1.5 + GLES 3.2 zero-copy on DMA-BUF NV12 with automatic CPU NEON fallback) |
| `batch-timeout-ms` | `uint` | `40` | `1..1000` | at start | Maximum wait in milliseconds to assemble a multi-stream batch |
| `max-batch` | `uint` | `32` | `1..32` | at start | Maximum concurrent streams and batch size |
| `interval` | `uint` | `0` | `0..1000` | live | Frames skipped between inferences per stream (`0` = every frame, `1` = every 2nd frame; skipped frames pass straight through with the stream's latest pose result) |
| `batches` | `uint64` | `0` | `0..MAX` | read-only | Number of batches pushed downstream |
| `egl-active` | `boolean` | `false` | `true` / `false` | read-only | `true` when the active batch uses the `Pandora::VisionEgl` EGL 1.5 + GLES 3.2 Compute Shader path |

### `pandorartmposeinfer`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | `string` | `NULL` (required) | directory path | at start | Path to the RTMPose WholeBody model folder |
| `detector` | `string` | `NULL` (optional) | directory path or empty | at start | Path to the companion RTMDet person detector folder; omit to consume upstream `GstVideoRegionOfInterestMeta` person boxes |
| `precision` | `string` | `"w8a16"` | `"w8a8"`, `"w8a16"`, `"fp16"`, or `""` | at start | Pose model quantization precision (empty = `default_precision`) |
| `detector-precision` | `string` | `""` | `"w8a8"`, `"w8a16"`, `"fp16"`, or `""` | at start | Companion detector precision (empty = same as `precision` or detector `default_precision`) |
| `performance-mode` | `string` | `"burst"` | `"burst"`, `"sustained-high"`, `"high"`, `"balanced"`, `"power-saver"` | at start | QNN HTP power profile |
| `device-id` | `uint` | `0` | `0..15` | at start | Target NPU core index forwarded to `pandora-runtime` (invalid core IDs fail at startup; never silently falls back to `0`) |
| `batches` | `uint64` | `0` | `0..MAX` | read-only | Number of NPU batches executed |
| `last-inference-ms` | `double` | `0.0` | `>= 0.0` | read-only | Native QNN NPU execution time of the last batch in milliseconds (`det + pose`) |

### `pandorartmposepost`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `score-threshold` | `float` | `0.5` | `(0, 1]` (`1e-6` to `1.0`) | live | Minimum person detection confidence |
| `iou-threshold` | `float` | `0.5` | `[0.0, 1.0]` | live | NMS IoU threshold for person detection |
| `max-detections` | `uint` | `32` | `1..300` | live | Maximum persons per frame (highest detection scores kept first) |
| `attach-meta` | `boolean` | `true` | `true` / `false` | live | Attach `GstVideoRegionOfInterestMeta` (`ObjectDetection` + `PoseEstimation` + `PandoraDrawing`) |
| `post-messages` | `boolean` | `false` | `true` / `false` | live | Post `pandora-poses` element messages on the GStreamer bus |
| `frames` | `uint64` | `0` | `0..MAX` | read-only | Total frames pushed downstream across all streams |

- **at start**: set before the element transitions to `READY`/`PLAYING` (`NULL` state).
- **live**: safe to update while `PLAYING` (`interval` on `preproc`; thresholds and output switches on `post`).
- **read-only**: queried via `g_object_get` / `get_property`.

## Set properties

Pipeline description (`gst-launch-1.0`):

```text
... ! qtic2vdec ! "video/x-raw(memory:GBM),format=NV12" ! queue
  ! pandorartmposepreproc backend=auto interval=0 ! queue
  ! pandorartmposeinfer model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16 device-id=0 ! queue
  ! pandorartmposepost score-threshold=0.5 max-detections=32 post-messages=true
  ! pandoraoverlay draw-boxes=false ! ...
```

C (`g_object_set`):

```c
g_object_set(preproc, "interval", 1u, NULL);
g_object_set(post, "score-threshold", 0.6f, "max-detections", 8u, NULL);
```

Python (`set_property`):

```python
preproc.set_property("interval", 1)
post.set_property("score-threshold", 0.6)
post.set_property("max-detections", 8)
```

## Keypoints

Keypoints are defined by the pose model folder's `model.json` (`keypoint_names`, where list index is the keypoint id). There is no `class-id` property; the companion detector outputs single-class `person` regions.

List the keypoints of a downloaded pose model:

```bash
python3 -c "import json; print('\n'.join(f'{i}: {n}' for i, n in enumerate(json.load(open('models/rtmpose_s_wb270e/model.json'))['keypoint_names'])))"
```

Keypoint scores are raw SimCC peak values rather than probabilities and may be `<= 0` or `> 1`. `pandorartmposepost` never truncates or masks keypoints; downstream consumers and `pandoraoverlay` filter with `keypoint-threshold`.

## Outputs

### Buffer metadata (`attach-meta=true`)

Each output buffer carries one `GstVideoRegionOfInterestMeta` per detected person (original frame pixels, `id = 0..N-1`), with three attached `GstStructure` parameters:

1. **`ObjectDetection`**: `label` (`"person"`), `confidence` (`double`, percentage `0..100`), `class-id` (`int`, `0`), `color` (`uint`, `0x00E676FF`).
2. **`PoseEstimation`** (read by application code such as [examples/04_read_results](examples/04_read_results)):
   - `num-keypoints` (`uint`, `133`)
   - `det-score` (`double`, person confidence in `(0, 1]`)
   - `keypoints` (`GBytes`, `float32[2 * num_keypoints]`, `(x, y)` in frame pixels)
   - `scores` (`GBytes`, `float32[num_keypoints]`, raw SimCC peak scores)
3. **`PandoraDrawing`** (version `1`, read by `pandoraoverlay` >= 1.3.0): carries `version`, `frame-width`, `frame-height`, `points`, `scores`, `lines`, `line-colors`, `line-widths`, `point-colors`, and `point-sizes` for the 133-keypoint whole-body skeleton.

### Bus messages (`post-messages=true`)

Each inferred frame posts an element message named `pandora-poses` from `pandorartmposepost` containing:
- `stream` (`uint`): pad index `N`
- `pts` (`uint64`): buffer PTS
- `count` (`uint`): number of detected persons
- `max-detections` (`uint`): active `max-detections` limit
- `det-ms` (`double`): NPU person-detection batch time in milliseconds
- `pose-ms` (`double`): NPU pose-estimation batch time in milliseconds

## How it works

- **Three-stage pipelined serial execution**: `queue` buffers decouple `pandorartmposepreproc` (unified `pandora-vision` `Pandora::VisionEgl` GPU or CPU NEON batching), `pandorartmposeinfer` (batched RTMDet + affine crop + RTMPose NPU execution), and `pandorartmposepost` (stateless SimCC decoding, live threshold/NMS filtering, metadata attachment, and stream demux).
- **100% frame-to-skeleton synchronization**: original video buffers travel inside the serial batch metadata (no `tee`, no `metamux`), guaranteeing every frame receives its exact corresponding skeletons with zero deadlock.
- **Buffer pooling & library isolation**: both `preproc` and `infer` reuse large batch tensor buffers through `GstBufferPool`; EGL/GBM/GLES libraries (both QTI Adreno and mainline Mesa Freedreno) are isolated via `dlopen(..., RTLD_NOW | RTLD_LOCAL)` inside `Pandora::VisionEgl` without modifying system preload configuration or adding `DT_NEEDED` dependencies.
- **Live stream throttling**: place `queue max-size-buffers=1 leaky=downstream` before `preproc` for real-time RTSP/camera streams, and adjust `interval` live on `preproc` when scaling to many concurrent streams.

## pandoraoverlay

`gstreamer/plugins/libgstpandoraoverlay.so` · element `pandoraoverlay` draws bounding boxes from `ObjectDetection` and skeletons (lines and points) from `PandoraDrawing` in-place on NV12 frames (`memory:GBM` or system memory).

| Property | Type | Default | Range | Meaning |
| --- | --- | --- | --- | --- |
| `draw-boxes` | `boolean` | `true` | `true` / `false` | Draw person bounding boxes (pose examples set `draw-boxes=false`) |
| `draw-lines` | `boolean` | `true` | `true` / `false` | Draw skeleton limbs from `PandoraDrawing` |
| `draw-points` | `boolean` | `true` | `true` / `false` | Draw keypoints from `PandoraDrawing` |
| `keypoint-threshold` | `float` | `0.3` | `0.0..100.0` | Minimum raw keypoint score to draw (raw SimCC peaks need not lie in `[0, 1]`; scores `<= 0` are never drawn) |
| `line-thickness` | `uint` | `2` | `1..32` | Width of a 100% line in pixels |
| `point-radius` | `uint` | `3` | `1..32` | Radius of a 100% point in pixels |
| `thickness` | `uint` | `4` | `1..32` | Bounding box line width in pixels |
| `color` | `uint` | `0x00FF00FF` | `uint32` | Fallback `0xRRGGBBAA` color |

Place `pandoraoverlay` **before** scaling, cropping, or composition (`qtivcomposer`): if a frame's aspect ratio changes after `pandorartmposepost`, `pandoraoverlay` skips drawing points and lines.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `NULL -> READY` fails on `pandorartmposeinfer` and posts an authorization error on the bus |
| Invalid `device-id` (e.g. core not present on device) | `NULL -> READY` fails with a descriptive runtime error; never silently falls back to `0` |
| Missing `model` or `detector` folder, missing `.bin.aidem`, or SoC mismatch | `NULL -> READY` fails and posts a descriptive error on the bus |
| Requesting more than `max-batch` (up to 32) `sink_%u` pads | Pad request is refused (`NULL`) |
| Out-of-range property value (e.g., `score-threshold=0`) | Rejected by GObject property validation |

Shared hardware codec and board pipeline notes live in [basics/README.md](basics/README.md).
