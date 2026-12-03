# GStreamer plugin API

`gstreamer/plugins/libgstpandorartmpose.so` · element `pandorartmpose` · Two-stage person detection (RTMDet) and 133-keypoint whole-body pose estimation (RTMPose WholeBody) across 1–32 video streams on Qualcomm NPU.

Back to the [GStreamer guide](README.md).

## Load the element

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorartmpose
gst-inspect-1.0 pandoraoverlay
```

`pandorartmpose` loads both the pose model and companion person detector during the `NULL -> READY` state transition. Without a valid device license (`sudo lms check`), the state change fails and posts an authorization error on the GStreamer bus.

## Pads and caps

| Pad | Direction | Caps |
| --- | --- | --- |
| `sink_%u` | Sink (Request) | `video/x-raw(memory:GBM), format=NV12`; `video/x-raw, format={NV12, RGB, BGR}` |
| `src_%u` | Src (Sometimes, paired with `sink_%u`) | Same caps as the paired `sink_%u` (pass-through) |

Requesting `sink_N` automatically creates `src_N` (`N` need not be contiguous). One `pandorartmpose` instance serves 1 to 32 streams using a single shared NPU model pair; requesting a 33rd pad is refused. Buffers pass through without modifying pixels.

`pandorartmpose` natively accepts `NV12` (`memory:GBM` from hardware decoders or system memory), `RGB`, and `BGR`. When `NV12` frames arrive, the plugin automatically detects the format and colorimetry (`BT.601` / `BT.709` from negotiated caps) and runs the fused `pandora-vision` NV12 NEON preprocessing fast path with zero extra properties. **Do not** insert `videoconvert ! video/x-raw,format=RGB` before `pandorartmpose`: doing so adds unnecessary CPU color conversion and bypasses the fused NV12 fast path. See [examples/05_input_formats.sh](examples/05_input_formats.sh) for a side-by-side comparison of the `NV12` fast path and the `RGB` input path.

```text
pandorartmpose name=pose model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16
  stream0 ! pose.sink_0   pose.src_0 ! pandoraoverlay draw-boxes=false ! sink0
  stream1 ! pose.sink_1   pose.src_1 ! pandoraoverlay draw-boxes=false ! sink1
```

## Choose the model and precision

- `model` points to a downloaded RTMPose WholeBody folder (for example `models/rtmpose_s_wb270e`).
- `detector` points to a downloaded companion RTMDet person detector folder (for example `models/rtmdet_nano_person`).
- `precision` selects the quantization precision (`w8a16`, or empty to use each folder's `default_precision`). Each folder's `model.json` resolves the `.bin.aidem` file for the current device SoC (`qcs8550`, `qcs9075`, `qcs8625` / `qcs8275`, `qcs6490`).
- Missing model folders, missing `.bin.aidem` files, older `model.json` formats, or unsupported SoC/precision combinations fail during `NULL -> READY` with a descriptive bus error.
- To switch models or precision, change `model`, `detector`, or `precision` while the element is in `NULL` state.

## Choose the streams

Connect only the streams you want to analyze to `pandorartmpose`; unanalyzed streams bypass the element directly into downstream elements such as `qtivcomposer`. All streams attached to one `pandorartmpose` share the same model, detector and live thresholds. To run a second model or different thresholds on another group of streams, add a second `pandorartmpose` element.

## Properties

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | `string` | `NULL` (required) | directory path | at start | Path to the RTMPose WholeBody model folder |
| `detector` | `string` | `NULL` (optional) | directory path or empty | at start | Path to the companion RTMDet person detector folder (`rtmdet_nano_person` or `rtmdet_m_person`). Omit or leave empty to load RTMPose only and consume upstream `GstVideoRegionOfInterestMeta` person boxes (e.g. from `pandorayolov5 class-id=0`). |
| `precision` | `string` | `"w8a16"` | `"w8a8"`, `"w8a16"`, `"fp16"`, or `""` | at start | Precision loaded from both folders (empty = `default_precision`) |
| `performance-mode` | `string` | `"burst"` | `"burst"`, `"sustained-high"`, `"high"`, `"balanced"`, `"power-saver"` | at start | QNN HTP power profile |
| `score-threshold` | `float` | `0.5` | `(0, 1]` (`1e-6` to `1.0` inclusive) | live | Minimum person detection confidence; `0.0` is rejected by GObject param spec, `1.0` is accepted |
| `iou-threshold` | `float` | `0.5` | `[0.0, 1.0]` | live | NMS IoU threshold for person detection |
| `max-detections` | `uint` | `32` | `1..300` | live | Maximum persons per frame sent to RTMPose (highest detection scores kept first) |
| `analysis-fps` | `double` | `10.0` | `0.1..120.0` | live | Target NPU analysis rate per stream |
| `attach-meta` | `boolean` | `true` | `true` / `false` | live | Attach `GstVideoRegionOfInterestMeta` (`ObjectDetection`, `PoseEstimation`, `PandoraDrawing`) to output buffers |
| `post-messages` | `boolean` | `false` | `true` / `false` | live | Post `pandora-poses` element messages to the bus |
| `batches` | `uint64` | `0` | read-only | live | Total completed NPU detection + pose batches |
| `skipped` | `uint64` | `0` | read-only | live | Sampled frames skipped while the NPU worker was busy |

**At start** properties are read during `NULL -> READY` and ignored while running. **Live** properties can be updated at any time and take effect on the next analysis batch.

## Set properties

Pipeline description:

```bash
gst-launch-1.0 ... ! pandorartmpose model=models/rtmpose_s_wb270e detector=models/rtmdet_nano_person precision=w8a16 score-threshold=0.5 max-detections=32 ! pandoraoverlay draw-boxes=false ! ...
```

C (`g_object_set`):

```c
g_object_set(G_OBJECT(pose_elem),
             "score-threshold", 0.6f,
             "max-detections", 16u,
             NULL);
```

Python (`set_property`):

```python
pose_elem.set_property("score-threshold", 0.6)
pose_elem.set_property("max-detections", 16)
```

## Keypoints

Keypoint indices and names come from the pose folder's `model.json` (`keypoint_names`, where list index is the keypoint id). There is no `class-id` property; the companion detector outputs single-class `person` regions.

List the keypoints of a downloaded pose model:

```bash
python3 -c "import json; print('\n'.join(f'{i}: {n}' for i, n in enumerate(json.load(open('models/rtmpose_s_wb270e/model.json'))['keypoint_names'])))"
```

Keypoint scores are raw SimCC peak values rather than probabilities and may be `<= 0` or `> 1` (observed roughly `-0.009` to `1.31`). `pandorartmpose` never truncates or masks keypoints; downstream consumers and `pandoraoverlay` filter with `keypoint-threshold`.

## Outputs

### Buffer metadata (`attach-meta=true`)

Each output buffer carries one `GstVideoRegionOfInterestMeta` per detected person (original frame pixels, `id = 0..N-1`), with three attached `GstStructure` parameters:

1. **`ObjectDetection`**: `label` (`"person"`), `confidence` (`double`, percentage `0..100`), `class-id` (`int`, `0`), `color` (`uint`, `0x00E676FF`).
2. **`PoseEstimation`** (for application code such as `04_read_results`):
   - `num-keypoints` (`uint`, `133`)
   - `det-score` (`double`, person confidence in `(0, 1]`)
   - `keypoints` (`GBytes`, `float32[2 * num_keypoints]`, `(x, y)` in frame pixels)
   - `scores` (`GBytes`, `float32[num_keypoints]`, raw SimCC peak scores)
3. **`PandoraDrawing`** (version `1`, read by `pandoraoverlay` >= 1.3.0): carries `version`, `frame-width`, `frame-height`, `points`, `scores`, `lines`, `line-colors`, `line-widths`, `point-colors`, and `point-sizes` for the 133-keypoint whole-body skeleton (with the 17 body joints repeated in white at a smaller radius to render a crisp white inner core).

### Bus messages (`post-messages=true`)

Each completed analysis for a stream posts an element message named `pandora-poses` containing:
- `stream` (`uint`): pad index `N`
- `pts` (`uint64`): buffer PTS
- `count` (`uint`): number of detected persons
- `max-detections` (`uint`): active `max-detections` limit for the batch
- `det-ms` (`double`): NPU person-detection batch time in milliseconds
- `pose-ms` (`double`): NPU pose-estimation batch time in milliseconds

Per-person boxes, keypoints, and scores are attached on the output buffers via the `PoseEstimation` metadata above.

## How it works

- Incoming frames are never held back: sampled frames (according to `analysis-fps`) are copied into an asynchronous batch arena (preserving native `NV12`/`RGB`/`BGR` format and colorimetry for the `pandora-vision` NEON fast path) and pushed downstream immediately.
- A background inference thread runs batched RTMDet person detection followed by batched RTMPose WholeBody estimation on the Qualcomm NPU.
- Each stream attaches its latest available pose results to subsequent buffers until the next batch completes.

## pandoraoverlay

`gstreamer/plugins/libgstpandoraoverlay.so` · element `pandoraoverlay` (from `pandora-gstreamer` 1.3.0) draws bounding boxes from `ObjectDetection` and skeletons (lines and points) from `PandoraDrawing` in-place on NV12 frames (`memory:GBM` or system memory).

| Property | Type | Default | Range | Meaning |
| --- | --- | --- | --- | --- |
| `draw-boxes` | `boolean` | `true` | `true` / `false` | Draw person bounding boxes (pose examples set `draw-boxes=false`) |
| `draw-lines` | `boolean` | `true` | `true` / `false` | Draw skeleton limbs from `PandoraDrawing` |
| `draw-points` | `boolean` | `true` | `true` / `false` | Draw keypoints from `PandoraDrawing` |
| `keypoint-threshold` | `float` | `0.3` | `0.0..100.0` | Minimum raw keypoint score to draw (inclusive; scores are raw SimCC peaks and need not lie in `[0, 1]`; scores `<= 0` are never drawn) |
| `line-thickness` | `uint` | `2` | `1..32` | Width of a 100% line in pixels |
| `point-radius` | `uint` | `3` | `1..32` | Radius of a 100% point in pixels |
| `thickness` | `uint` | `4` | `1..32` | Bounding box line width in pixels |
| `color` | `uint` | `0x00FF00FF` | `uint32` | Fallback `0xRRGGBBAA` color |

Place `pandoraoverlay` **before** scaling, cropping, or composition (`qtivcomposer`): if a frame's aspect ratio changes after `pandorartmpose`, `pandoraoverlay` skips drawing points and lines.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `NULL -> READY` fails and posts an authorization error on the bus |
| Missing `model` or `detector` folder, missing `.bin.aidem`, or old `model.json` | `NULL -> READY` fails and posts a descriptive error on the bus |
| Requesting more than 32 `sink_%u` pads | Pad request is refused (`NULL`) |
| Out-of-range property value (e.g., `score-threshold=0`) | Rejected by GObject property validation |

Shared hardware codec and board pipeline notes live in [basics/README.md](basics/README.md).
