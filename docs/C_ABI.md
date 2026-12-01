# C ABI

`sdk/include/pandora_rtmpose.h` · `sdk/lib/libpandora_rtmpose.so` · Native C99 interface for RTMPose WholeBody 133-keypoint pose estimation and companion RTMDet person detection on Qualcomm NPUs.

## Build and link

From the Demo root, compile against the shipped header and library; the library carries its QNN runtime:

First install the bundled Pandora Runtime wheel (see [sdk/README.md](../sdk/README.md#install)) so `pandora_runtime` and `libpandora_runtime.so.5` are available in the active Python environment:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -I sdk/include your_app.c \
  -L sdk/lib -L"$runtime_dir" \
  -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed \
  -Wl,-rpath,"$runtime_dir" -lpandora_rtmpose -Wl,-rpath,'$ORIGIN/sdk/lib' \
  -o your_app
```

## Lifecycle

```text
Pose:     prtm_open → prtm_model_info / prtm_keypoint_name
                    → prtm_estimate / prtm_estimate_batch (1..32) → prtm_last_inference_ms
                    → prtm_close

Detector: prtm_detector_open → prtm_detector_info
                             → prtm_detector_detect_batch (1..32) → prtm_last_inference_ms
                             → prtm_detector_close
```

Both handles may be opened in the same process sharing one `pandora_runtime_t *`.

## Functions

| Function | Purpose | Returns |
| --- | --- | --- |
| `prtm_version()` | Return SDK version string (`"1.0.0"`) | `const char *` |
| `prtm_last_error()` | Thread-local diagnostic string for the last error | `const char *` |
| `prtm_last_inference_ms()` | Thread-local QNN `graphExecute` duration (ms) of the last successful pose or detector call | `double` |
| `prtm_open(model_dir, precision, runtime, out)` | Load encrypted RTMPose WholeBody model | `PRTM_OK` or negative code |
| `prtm_model_info(model, info)` | Query pose input size, `num_keypoints`, `simcc_split_ratio`, `name`, `precision`, `target` | `PRTM_OK` or negative code |
| `prtm_keypoint_name(model, index)` | Return keypoint name for `0 <= index < num_keypoints` | `const char *` or `NULL` |
| `prtm_estimate(model, image, bbox, out)` | Single-person pose estimation (`bbox=NULL` uses full image) | `PRTM_OK` or negative code |
| `prtm_estimate_batch(model, images, bboxes, count, out)` | Run `1..32` person crops in one native QNN `graphExecute` call | `PRTM_OK` or negative code |
| `prtm_close(model)` | Release pose model resources (safe with `NULL`) | `PRTM_OK` |
| `prtm_detector_open(model_dir, precision, runtime, out)` | Load encrypted companion RTMDet person detector | `PRTM_OK` or negative code |
| `prtm_detector_info(detector, info)` | Query detector input size, default thresholds, `name`, `precision`, `target` | `PRTM_OK` or negative code |
| `prtm_detector_detect_batch(detector, images, count, score_thr, iou_thr, max_det, out)` | Detect persons in `1..32` images in one native QNN `graphExecute` call | `PRTM_OK` or negative code |
| `prtm_detector_close(detector)` | Release detector resources (safe with `NULL`) | `PRTM_OK` |

### Image formats (`prtm_image_t`)

`prtm_image_t` accepts packed 8-bit `PRTM_FORMAT_RGB` / `PRTM_FORMAT_BGR` (`stride >= width * 3`) and semi-planar `PRTM_FORMAT_NV12` (`width` and `height` even, `data` = Y plane with `stride >= width`, `uv` = UV plane or `NULL` for contiguous `data + stride * height`, `uv_stride` = UV stride or `0` for `stride`, `color` = `PRTM_COLOR_BT601` or `PRTM_COLOR_BT709`).

## Error codes

| Code | Meaning | What the caller should do |
| --- | --- | --- |
| `PRTM_OK (0)` | Success | Read outputs |
| `PRTM_INVALID_ARGUMENT (-1)` | Invalid pointer, dimensions, bbox, thresholds, or batch count | Fix inputs and retry |
| `PRTM_MODEL_ERROR (-2)` | Missing directory/file, SoC/precision mismatch, invalid `model.json`, license or decryption failure | Check `prtm_last_error()`, model files, and `sudo lms check` |
| `PRTM_BACKEND_ERROR (-3)` | QNN runtime or NPU execution error | Check `prtm_last_error()` and device state |
| `PRTM_STATE_ERROR (-4)` | Handle is closed or used after `fork()` | Reload handle in the current process |
| `PRTM_INTERNAL_ERROR (-5)` | Unexpected internal failure | Report diagnostic from `prtm_last_error()` |

## Threads and ownership

- Input `prtm_image_t.data` and `prtm_bbox_t` are borrowed only for the duration of the call.
- Output pose buffers (`prtm_pose_t`) and detection buffers (`prtm_det_list_t.boxes`) are caller-owned.
- Metadata strings returned by `prtm_model_info`, `prtm_keypoint_name`, and `prtm_detector_info` remain valid until the handle is closed.
- Concurrent calls on one handle are serialized internally; handles cannot be used across `fork()`.

## Example

A complete program is in [examples/c/estimate_pose.c](../examples/c/estimate_pose.c).
