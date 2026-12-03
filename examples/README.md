# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/estimate.py](python/estimate.py) | Detect all persons in one image, estimate 133 whole-body keypoints each, and save a skeleton image |
| [python/estimate_batch.py](python/estimate_batch.py) | Run batched person detection + cross-image batched 133-kp pose across 3 images and confirm bit-exact parity with per-image calls |
| [python/estimate_with_boxes.py](python/estimate_with_boxes.py) | Load RTMPose only (`detector=None`) and run 133-kp estimation directly on caller-supplied `[x1, y1, x2, y2]` person boxes |
| [python/input_modes.py](python/input_modes.py) | Compare path, `PIL.Image`, zero-copy RGB `numpy.ndarray`, and zero-copy `NV12Image` inputs for output parity and end-to-end vs NPU latency |
| [c/estimate_pose.c](c/estimate_pose.c) | Native C99 example loading both `prtm_detector_t` and `prtm_model_t` |

`python/_draw.py` draws the 133-keypoint whole-body skeletons and boxes for `estimate.py`. The sample images in `assets/` are public-domain CC0-1.0 photos (see [NOTICE](../NOTICE)).

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

All Python examples default to `models/rtmpose_s_wb270e` and `models/rtmdet_nano_person` (`w8a16`) and run without arguments; pass `--model`, `--detector`, and `--precision` to switch to another downloaded model.

### estimate.py

Detect all persons in `bus_stop.jpg`, estimate 133 keypoints each, and save a skeleton copy.

```bash
python examples/python/estimate.py
```

Output:

```text
rtmpose_s_wb270e (w8a16) + rtmdet_nano_person (w8a16)
2 persons in bus_stop.jpg (1920x1281), NPU=3.644 ms (det=1.672 ms + pose=1.972 ms)
  person[0] det=0.76  bbox=[926.1, 87.9, 1221.4, 1205.8]  body_mean=0.725  all133_mean=0.737
  person[1] det=0.73  bbox=[548.5, 135.8, 987.2, 1226.9]  body_mean=0.615  all133_mean=0.612
Saved examples/bus_stop_poses.jpg
```

### estimate_batch.py

Run batched person detection and cross-image batched pose estimation across all 3 sample images, then compare with one call per image.

```bash
python examples/python/estimate_batch.py
```

Output:

```text
rtmpose_s_wb270e (w8a16) + rtmdet_nano_person (w8a16)
  bus_stop.jpg      2 persons  body_mean=0.670
  street.jpg        4 persons  body_mean=0.689
  canal_path.jpg    2 persons  body_mean=0.647
Single sum NPU: 12.007 ms | Batch(3 imgs, 8 persons) NPU: 11.271 ms (det=4.102 ms + pose=7.169 ms)
Batch and per-image results identical: True
```

### input_modes.py

Run the same image (`bus_stop.jpg`) through all four supported input types — file path (`str`/`Path`), `PIL.Image`, C-contiguous `(H, W, 3)` `uint8` RGB `numpy.ndarray` (zero-copy), and `NV12Image` (zero-copy fused NV12 NEON preprocessing) — verify exact parity across RGB modes and consistent results for `NV12Image`, and compare end-to-end latency against native NPU `inference_ms` (`detection_ms + pose_ms`).

```bash
python examples/python/input_modes.py
```

Output:

```text
rtmpose_s_wb270e (w8a16) + rtmdet_nano_person (w8a16)
Image: bus_stop.jpg (1920x1281, NV12 1920x1280), runs=5
  path (str/Path)             persons= 2  e2e= 20.67 ms  NPU=  3.42 ms (det= 1.47 ms + pose= 1.95 ms)
  PIL.Image (RGB)             persons= 2  e2e=  7.56 ms  NPU=  3.38 ms (det= 1.43 ms + pose= 1.95 ms)
  ndarray (zero-copy RGB)     persons= 2  e2e=  4.78 ms  NPU=  3.31 ms (det= 1.38 ms + pose= 1.92 ms)
  NV12Image (zero-copy NV12)  persons= 2  e2e=  4.67 ms  NPU=  3.30 ms (det= 1.38 ms + pose= 1.92 ms)
RGB modes identical (path / PIL / ndarray): True
NV12 vs RGB parity: persons=2/2, min_box_IoU=0.9796, mean_kp_diff=10.58 px
```

## C example

### estimate_pose.c

Build against the headers and prebuilt library in `sdk/`:

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -Wall -Wextra -Werror -I sdk/include examples/c/estimate_pose.c \
  -L sdk/lib -L"$runtime_dir" \
  -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed \
  -Wl,-rpath,"$runtime_dir" -lpandora_rtmpose -Wl,-rpath,'$ORIGIN/../../sdk/lib' \
  -o examples/c/estimate_pose
examples/c/estimate_pose models/rtmpose_s_wb270e models/rtmdet_nano_person
```

Output:

```text
Loaded rtmdet_nano_person (w8a16) + rtmpose_s_wb270e (w8a16, 133 keypoints)
Detector ran in 1.660 ms -> 0 persons detected on blank frame
Pose ran in 1.106 ms (133 keypoints, kp[0]=nose)
```

See [C ABI](../docs/C_ABI.md) for ownership and error handling.
