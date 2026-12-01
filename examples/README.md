# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/estimate.py](python/estimate.py) | Detect all persons in one image, estimate 133 whole-body keypoints each, and save a skeleton image |
| [python/estimate_batch.py](python/estimate_batch.py) | Run batched person detection + cross-image batched 133-kp pose across 3 images and confirm bit-exact parity with per-image calls |
| [c/estimate_pose.c](c/estimate_pose.c) | Native C99 example loading both `prtm_detector_t` and `prtm_model_t` |

`python/_draw.py` draws the 133-keypoint whole-body skeletons and boxes for `estimate.py`. The sample images in `assets/` are public-domain CC0-1.0 photos (see [NOTICE](../NOTICE)).

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

Both examples default to `models/rtmpose_m_wb270e` and `models/rtmdet_m_person` (`w8a16`) and run without arguments; pass `--model`, `--detector`, and `--precision` to switch to another downloaded model.

### estimate.py

Detect all persons in `bus_stop.jpg`, estimate 133 keypoints each, and save a skeleton copy.

```bash
python examples/python/estimate.py
```

Output:

```text
rtmpose_m_wb270e (w8a16) + rtmdet_m_person (w8a16)
2 persons in bus_stop.jpg (1920x1281), NPU=16.563 ms (det=13.465 ms + pose=3.098 ms)
  person[0] det=0.87  bbox=[548.4, 137.3, 1022.0, 1241.5]  body_mean=0.760  all133_mean=0.724
  person[1] det=0.86  bbox=[940.6, 84.3, 1220.9, 1205.9]  body_mean=0.729  all133_mean=0.750
Saved examples/bus_stop_poses.jpg
```

### estimate_batch.py

Run batched person detection and cross-image batched pose estimation across all 3 sample images, then compare with one call per image.

```bash
python examples/python/estimate_batch.py
```

Output:

```text
rtmpose_m_wb270e (w8a16) + rtmdet_m_person (w8a16)
  bus_stop.jpg      2 persons  body_mean=0.744
  street.jpg        8 persons  body_mean=0.668
  canal_path.jpg    3 persons  body_mean=0.625
Single sum NPU: 58.701 ms | Batch(3 imgs, 13 persons) NPU: 58.091 ms (det=39.614 ms + pose=18.477 ms)
Batch and per-image results identical: True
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
examples/c/estimate_pose models/rtmpose_m_wb270e models/rtmdet_m_person
```

Output:

```text
Loaded rtmdet_m_person (w8a16) + rtmpose_m_wb270e (w8a16, 133 keypoints)
Detector ran in 13.461 ms -> 0 persons detected on blank frame
Pose ran in 1.727 ms (133 keypoints, kp[0]=nose)
```

See [C ABI](../docs/C_ABI.md) for ownership and error handling.
