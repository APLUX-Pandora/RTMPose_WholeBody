# Python API

`pandora_rtmpose_wholebody` · End-to-end 133-keypoint whole-body pose estimation on Qualcomm NPUs (built-in RTMDet person detector + RTMPose WholeBody).

## Quick start

```python
from pandora_rtmpose_wholebody import PoseEstimationModel

with PoseEstimationModel.from_pretrained(
    "models/rtmpose_s_wb270e",
    "models/rtmdet_nano_person",
    precision="w8a16",
    detector_precision="w8a16",
) as model:
    poses = model("examples/assets/bus_stop.jpg", score_threshold=0.5)
    batch = model.estimate_batch(["examples/assets/bus_stop.jpg", "examples/assets/street.jpg"])

for pose in poses:
    print(pose.det_score, pose.box, pose.keypoints.shape)
```

## API overview

| Name | Signature | Returns | Purpose |
| --- | --- | --- | --- |
| `PoseEstimationModel.from_pretrained` | `(model_dir, detector=None, *, precision=None, detector_precision=None, runtime=None)` | `PoseEstimationModel` | Load a pose size folder and an optional built-in person detector (`None` for pose-only / external boxes) |
| `PoseEstimationModel.__call__` | `(image, *, boxes=None, score_threshold=None, iou_threshold=None, max_detections=32)` | `Poses` | Estimate 133 keypoints per person using the built-in detector or caller-supplied `boxes` |
| `PoseEstimationModel.estimate_batch` | `(images, *, boxes=None, score_threshold=None, iou_threshold=None, max_detections=32)` | `list[Poses]` | Batch pose estimation across 1..32 images (with built-in detector or per-image `boxes`) |
| `PoseEstimationModel.close` | `()` | `None` | Release pose and detector handles; safe to call twice |
| `PoseEstimationModel.name` / `precision` / `target` | properties | `str` | Loaded pose model name, precision and target |
| `PoseEstimationModel.input_size` | property | `tuple[int, int]` | Pose input resolution `(width, height)` |
| `PoseEstimationModel.num_keypoints` / `keypoint_names` | properties | `int` / `tuple[str, ...]` | Keypoint count (`133`) and names from `model.json` |
| `PoseEstimationModel.detector_name` / `detector_precision` / `detector_input_size` | properties | `str \| None` / `tuple[int, int] \| None` | Loaded person detector name, precision and input size (`None` when loaded without a detector) |
| `PoseEstimationModel.max_batch` / `closed` | properties | `int` / `bool` | Maximum native NPU batch (`32`) and lifecycle state |
| `NV12Image` | `(data, width, height, *, y_stride=None, uv_stride=None, color_space="bt601")` | `NV12Image` | Zero-copy descriptor for a contiguous NV12 (YUV 4:2:0 semi-planar) buffer |

## Parameters

### Choose the model, detector and precision

- Pass a pose size folder (`model_dir`) and a built-in person detector folder (`detector`: `models/rtmdet_m_person` or `models/rtmdet_nano_person`). Both share one `Runtime` and QNN bundle in the same process.
- `precision=None` / `detector_precision=None` use `default_precision` from each folder's `model.json` (`"w8a16"`). Unavailable precisions raise `OSError` listing available options.
- Keypoint names come from `model.json` (`model.keypoint_names`, index == keypoint ID). List them with:
  ```bash
  python -c "import json; print('\n'.join(f'{i}: {n}' for i, n in enumerate(json.load(open('models/rtmpose_s_wb270e/model.json'))['keypoint_names'])))"
  ```


### `from_pretrained`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `model_dir` | `str \| os.PathLike` | required | existing directory | Pose size folder containing `model.json` and `.bin.aidem` |
| `detector` | `str \| os.PathLike \| None` | `None` | existing directory or `None` | Companion `rtmdet_person` folder (`rtmdet_nano_person` or `rtmdet_m_person`); omit or pass `None` to load RTMPose only and supply external `boxes` |
| `precision` | `str \| None` | `None` | `"w8a8"`, `"w8a16"`, `"fp16"` | Pose precision; `None` uses `default_precision` |
| `detector_precision` | `str \| None` | `None` | `"w8a8"`, `"w8a16"`, `"fp16"` | Detector precision; `None` uses detector's `default_precision` (ignored when `detector=None`) |
| `runtime` | `Runtime \| None` | `None` | `Runtime` instance | Optional shared hardware settings for pose and detector |

### `__call__` and `estimate_batch`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `image` / `images` | path, `PIL.Image`, `uint8` RGB `(H, W, 3)` ndarray, or `NV12Image` (or list/tuple of 1..32, including mixed formats, for `estimate_batch`) | required | 1..16384 px per side (even for NV12) | Source image(s) |
| `boxes` | sequence of `[x1, y1, x2, y2]` or `(N, 4)` `ndarray` (for `estimate_batch`: list/tuple of per-image box sequences matching `len(images)`), or `None` | `None` | finite pixels, `x2 > x1` and `y2 > y1` | Optional caller-supplied person boxes. When provided, skips the built-in detector (`detection_ms == 0.0`, `det_score == 1.0`). Required when loaded with `detector=None`. |
| `score_threshold` | `float \| None` | `None` (`0.5`) | `(0, 1]` | Person detection confidence threshold (built-in detector mode only) |
| `iou_threshold` | `float \| None` | `None` (`0.5`) | `[0, 1]` | Person NMS IoU threshold (built-in detector mode only) |
| `max_detections` | `int` | `32` | `1..300` | Maximum persons kept per image (built-in detector mode only) |

#### Pose-only mode (external boxes, e.g. from `pandora_yolov5` or COCO-WholeBody GT)

```python
from pandora_rtmpose_wholebody import PoseEstimationModel

with PoseEstimationModel.from_pretrained("models/rtmpose_s_wb270e", precision="w8a16") as pose_model:
    # Supply [x1, y1, x2, y2] boxes from your own detector (e.g. pandora_yolov5 class_id=0)
    boxes = [[926.1, 87.9, 1221.4, 1205.8], [548.5, 135.8, 987.2, 1226.9]]
    poses = pose_model("examples/assets/bus_stop.jpg", boxes=boxes)
    print(f"pose NPU={poses.pose_ms:.2f} ms (det={poses.detection_ms:.2f} ms)")
```

### `NV12Image`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `data` | `numpy.ndarray \| bytes \| memoryview` | required | C-contiguous `uint8`, `>= y_stride * height + uv_stride * (height // 2)` bytes | Complete NV12 buffer (Y plane immediately followed by interleaved UV plane) |
| `width` | `int` | required | even `2..16384` px | Frame width (`bool` rejected) |
| `height` | `int` | required | even `2..16384` px | Frame height (`bool` rejected) |
| `y_stride` | `int \| None` | `None` (`width`) | `>= width` | Y plane row stride in bytes |
| `uv_stride` | `int \| None` | `None` (`width`) | `>= width` | Interleaved UV plane row stride in bytes |
| `color_space` | `str` | `"bt601"` | `"bt601"`, `"bt709"` | Limited-range YUV color matrix |

`NV12Image` is immutable and exposes read-only properties `data`, `width`, `height`, `y_stride`, `uv_stride`, and `color_space`. Both `model(nv12)` and `model.estimate_batch(...)` (pure NV12 or mixed RGB/NV12 batches) pass the NV12 buffer pointer directly to the native C ABI (`PRTM_FORMAT_NV12`) and `pandora-vision` fused NV12 NEON preprocessing without any Python-side RGB conversion.

### Input types and performance

| Input type | Internal handling | Recommended use |
| --- | --- | --- |
| `str \| os.PathLike` (file path) | Opens and decodes via Pillow (`Image.open`), applies EXIF orientation (`ImageOps.exif_transpose`), converts to RGB, and copies into a contiguous `uint8` array | Convenient for single-image scripts; incurs file I/O and JPEG/PNG decode overhead per call |
| `PIL.Image.Image` | Skips file decoding, converts to RGB, and copies pixels into a contiguous `uint8` `numpy.ndarray` | Useful when images are already loaded as Pillow objects |
| `numpy.ndarray` (`(H, W, 3)`, `uint8`, RGB, C-contiguous) | Zero-copy: passes the buffer pointer directly to the native `pandora-vision` NEON preprocessing path (non-contiguous arrays are copied via `np.ascontiguousarray`) | **Recommended for high-FPS RGB frame loops** (in-memory RGB frames) to avoid repeated decoding and copies |
| `NV12Image` | Zero-copy: passes the NV12 buffer pointer directly to the native `pandora-vision` fused NV12 NEON preprocessing path (no Python RGB conversion) | **Recommended when upstream directly outputs NV12 frames** (hardware video decoders, cameras, GStreamer buffers) |

See [examples/python/input_modes.py](../examples/python/input_modes.py) for a side-by-side parity and latency comparison of all four input modes.

## Results and cleanup

### `Poses`

| Field / Operation | Type | Meaning |
| --- | --- | --- |
| `keypoints` | `numpy.ndarray` `(N, K, 2)` `float32` | Read-only `(x, y)` coordinates in source pixels (`(0, K, 2)` when `N=0`) |
| `scores` | `numpy.ndarray` `(N, K)` `float32` | Read-only SimCC peak score per keypoint |
| `boxes` | `numpy.ndarray` `(N, 4)` `float32` | Read-only `[x1, y1, x2, y2]` detected person boxes |
| `det_scores` | `numpy.ndarray` `(N,)` `float32` | Read-only person detection confidences |
| `image_size` | `tuple[int, int]` | Source image `(width, height)` |
| `detection_ms` | `float` | Native QNN `graphExecute` duration of person detection in ms |
| `pose_ms` | `float` | Native QNN `graphExecute` duration of pose estimation in ms |
| `inference_ms` | `float` | Total native QNN `graphExecute` duration (`detection_ms + pose_ms`) in ms |
| `len(poses)` / `poses[i]` / `iter(poses)` | `int` / `Pose` | Person count and immutable per-person `Pose` view |

### Errors

| Exception | When |
| --- | --- |
| `TypeError` | Direct `PoseEstimationModel()`, missing `detector`, wrong argument types, or `bool` passed as int/float |
| `ValueError` | Invalid image size/format, invalid `NV12Image` dimensions/strides/color space/buffer, out-of-range thresholds, empty `images` or `len(images) > 32` |
| `OSError` | Missing model/detector directory or file, unsupported SoC or precision, invalid `model.json`, license or decryption error |
| `RuntimeError` | Backend execution failure, calling a closed model, or calling across `fork()` |

### Lifecycle

Use `with PoseEstimationModel.from_pretrained(...) as model:` or call `model.close()`. `close()` is idempotent and releases both pose and detector handles (plus any internally created `Runtime`). Returned `Poses` and `Pose` arrays are independent read-only copies and remain valid after `model.close()`.

Note: Keypoint `scores` are raw SimCC peak values rather than probabilities and may be `<= 0` or `> 1`. The inference layer never truncates or masks keypoints; downstream visualization filters with `keypoint_threshold` without restricting it to `[0, 1]`.

## Advanced

For CPU affinity, QNN performance modes, priority, and NPU selection, see [Runtime](RUNTIME_API.md). See also the [examples](../examples/README.md).

### Keypoint layout (133 COCO-WholeBody keypoints)

| Index range | Count | Body region |
| --- | --- | --- |
| `0..16` | 17 | Body (COCO 17 joints) |
| `17..22` | 6 | Feet (left/right big toe, small toe, heel) |
| `23..90` | 68 | Face landmarks |
| `91..111` | 21 | Left hand |
| `112..132` | 21 | Right hand |
