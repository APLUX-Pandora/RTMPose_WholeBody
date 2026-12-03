# RTMPose WholeBody

<p align="center">
  <a href="https://huggingface.co/APLUX-Pandora/RTMPose_WholeBody"><img src="https://img.shields.io/badge/Hugging%20Face-RTMPose__WholeBody-E3B800?style=for-the-badge&amp;logo=huggingface&amp;logoColor=FFD21E&amp;labelColor=555555" alt="Hugging Face: RTMPose WholeBody"></a>
  <a href="https://github.com/APLUX-Pandora/rtmpose-wholebody-demo"><img src="https://img.shields.io/badge/GitHub-RTMPose__WholeBody-000000?style=for-the-badge&amp;logo=github&amp;logoColor=white&amp;labelColor=555555" alt="GitHub: RTMPose WholeBody"></a>
</p>

End-to-end 133-keypoint whole-body 2D pose estimation (body, feet, face and both hands) with built-in RTMDet person detection on Qualcomm NPUs.

Based on [OpenMMLab MMPose RTMPose](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose).

**Demo recording:** reserved for a post-release recording.

## 1. Install

Clone the Demo and enter its root directory:

```bash
git clone https://github.com/APLUX-Pandora/rtmpose-wholebody-demo.git
cd rtmpose-wholebody-demo
```

### Prepare the device

Use a compatible Linux device with Aidlux LMS and the required drivers, DSP firmware and BSP/FastRPC support. The SDK includes its QNN runtime libraries; no separate QNN installation or path configuration is required.

Check the activation:

```bash
sudo lms check
```

Continue only when it returns true.

### Install the Demo and SDK

Use Python 3.10–3.12. Create and activate the Demo environment, then install:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

This installs the SDK, the Web Demo and the Hugging Face CLI. To use only the SDK in your own application, see the [SDK installation](sdk/README.md#install).

## 2. Get the model

Each model is a folder with one `model.json`, and in it one model file per device and precision. Pose estimation uses a pose model and a person detector: download one of each. Download only what you use.

The command below downloads `rtmpose_s_wb270e` and `rtmdet_nano_person` in `w8a16` for QCS8550 (`model.json` and `.bin.aidem` for each). For other sizes or devices, see [Targets](docs/MODEL_SETUP.md#targets).

For a private model, run `hf auth login` first.

```bash
hf download APLUX-Pandora/RTMPose_WholeBody --local-dir models --include "rtmpose_s_wb270e/model.json" --include "rtmpose_s_wb270e/qcs8550/w8a16/*" --include "rtmdet_nano_person/model.json" --include "rtmdet_nano_person/qcs8550/w8a16/*"
```

Download the sample videos for the GStreamer Web Demo and GStreamer examples (`samples/videos/solo_dance.mp4` and `samples/videos/duo_workout.mp4`):

```bash
hf download APLUX-Pandora/RTMPose_WholeBody --local-dir . --include "samples/videos/*"
```

## 3. Run the Web Demo

```bash
bash demo/python/run.sh --port 51120      # single-image Python SDK Web Demo
bash demo/gstreamer/run.sh --port 51121   # multi-stream GStreamer RTSP Web Demo
```

Open `http://<device-ip>:51120/` to pick a sample or upload an image for 133-keypoint whole-body pose estimation, or open `http://<device-ip>:51121/` to run up to 16 hardware-decoded video streams over RTSP. Stop either server with `Ctrl+C`. See the [Web Demo guide](demo/README.md).

## 4. Python Usage

In the same environment, from the Demo root:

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

print(len(poses), poses.keypoints.shape, poses.inference_ms)
```

The model folders set the pose model and the detector, `precision` and `detector_precision` set their precisions:

| Where | Pose model | Detector | Precision |
| --- | --- | --- | --- |
| Python | `model_dir` argument | `detector` argument | `precision` / `detector_precision` |
| GStreamer element | `model=` property | `detector=` property | `precision=` property |
| GStreamer examples | `MODEL=` env var | `DETECTOR=` env var | `PRECISION=` env var |
| Web Demo | Model selector (`--model`) | Detector selector (`--detector`) | Precision selector (`--precision`) |

More in the [Python API](sdk/PYTHON_API.md) and [examples](examples/README.md).

## 5. GStreamer

`pandorartmpose` adds 133-keypoint whole-body pose estimation to video pipelines built from the board's hardware elements. Decode a video, estimate poses, draw skeletons with `pandoraoverlay`, and stream over RTSP:

```bash
source gstreamer/setup_env.sh
gstreamer/examples/01_quick_start.sh   # prints rtsp://<device-ip>:8554/pose
```

Open the printed `rtsp://` address in VLC or ffplay on your computer. More in the [GStreamer guide](gstreamer/README.md): the pipeline, the GStreamer basics and advanced examples.

## Documentation

- [Model setup](docs/MODEL_SETUP.md): device requirements, targets, download and folder layout
- [Python API](sdk/PYTHON_API.md): every public class, method and parameter
- [Runtime](sdk/RUNTIME_API.md): device runtime, CPU affinity and HTP performance modes
- [C ABI](docs/C_ABI.md): native integration
- [Examples](examples/README.md): runnable Python and C examples
- [GStreamer guide](gstreamer/README.md): hardware video pipelines, basics and multi-stream examples
- [GStreamer plugin API](gstreamer/PLUGIN_API.md): `pandorartmpose` and `pandoraoverlay` pads, properties and metadata
- [Web Demo guide](demo/README.md): standalone Python single-image and GStreamer multi-stream Web UIs

## License

See [LICENSING.md](LICENSING.md), [NOTICE](NOTICE) and [LICENSES](LICENSES/).
