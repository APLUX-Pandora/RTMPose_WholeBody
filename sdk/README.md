# RTMPose WholeBody SDK

Loads encrypted RTMPose WholeBody and companion RTMDet person detector AIDEM models on Qualcomm NPUs to detect persons and estimate 133 whole-body 2D keypoints per person.

## What's included

| Path | Content |
| --- | --- |
| `python/pandora_rtmpose_wholebody/` | Python package (`from pandora_rtmpose_wholebody import PoseEstimationModel`) |
| `include/` | C header |
| `lib/` | Prebuilt native library with its QNN runtime |
| `SHA256SUMS` | Checksums of the shipped files |

The bundled `pandora-runtime` wheel is in `wheels/`.

## Install

In your application's activated Python 3.10–3.12 environment, from the Demo root:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
python -m pip install ./sdk
```

The device must pass `sudo lms check`. The SDK does not install LMS or drivers and does not download models; see [Get the model](../README.md#2-get-the-model).

## Usage

```python
from pandora_rtmpose_wholebody import PoseEstimationModel

with PoseEstimationModel.from_pretrained(
    "models/rtmpose_s_wb270e",
    "models/rtmdet_nano_person",
    precision="w8a16",
    detector_precision="w8a16",
) as model:
    poses = model("examples/assets/bus_stop.jpg")
    print(len(poses), poses.keypoints.shape, poses.inference_ms)
```

## Documentation

- [Python API](PYTHON_API.md)
- [Runtime](RUNTIME_API.md)
- [C ABI](../docs/C_ABI.md)
- [Examples](../examples/README.md)
- [Licensing](../LICENSING.md)
