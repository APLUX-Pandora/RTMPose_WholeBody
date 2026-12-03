# Model setup

## Device requirements

- A compatible Linux device with Aidlux LMS (`sudo lms check` returns true), drivers, DSP firmware and BSP/FastRPC support.
- Python 3.10–3.12 in the Demo environment (see [Install](../README.md#1-install)).
- The SDK includes its QNN runtime libraries. Do not install QNN separately or set QNN paths.

## Targets

This series provides five RTMPose WholeBody 133-keypoint pose models (`rtmpose_t_wb270e`, `rtmpose_s_wb270e`, `rtmpose_m_wb270e`, `rtmpose_l_wb270e`, `rtmpose_l_wb270e_384x288`) and two companion RTMDet person detectors (`rtmdet_m_person`, `rtmdet_nano_person`). Download one pose model folder and one person detector folder for your device. All models are currently provided in `w8a16`; QCS6490 does not support `fp16`.

| Device | Device folder | Precisions |
| --- | --- | --- |
| QCS8550 | `qcs8550` | `w8a16` |
| QCS9075 | `qcs9075` | `w8a16` |
| QCS8625 | `qcs8625` | `w8a16` |
| QCS8275 | `qcs8275` | `w8a16` |
| QCS6490 | `qcs6490` | `w8a16` (no `fp16`) |

## Download

From the Demo root, in the activated environment, download a pose model and a person detector:

```bash
hf download APLUX-Pandora/RTMPose_WholeBody --local-dir models --include "<pose>/model.json" --include "<pose>/<device>/<precision>/*" --include "<detector>/model.json" --include "<detector>/<device>/<precision>/*"
```

For example, `rtmpose_s_wb270e` and `rtmdet_nano_person` in `w8a16` on QCS8550:

```bash
hf download APLUX-Pandora/RTMPose_WholeBody --local-dir models --include "rtmpose_s_wb270e/model.json" --include "rtmpose_s_wb270e/qcs8550/w8a16/*" --include "rtmdet_nano_person/model.json" --include "rtmdet_nano_person/qcs8550/w8a16/*"
```

Run `hf auth login` first if the repository is private.

## Folder layout

After the download, `models/` looks like this:

```text
models/
├── rtmpose_s_wb270e/
│   ├── model.json
│   └── qcs8550/
│       └── w8a16/
│           └── rtmpose_s_wb270e.bin.aidem
└── rtmdet_nano_person/
    ├── model.json
    └── qcs8550/
        └── w8a16/
            └── rtmdet_nano_person.bin.aidem
```

It reads both `model.json` files, detects the device, picks the precisions (`default_precision` unless you ask for another), checks that the files are present, and reports what is missing. `hf download` verifies each large file's checksum.

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| `Model file not downloaded: ...` | Download the matching `<device>/<precision>/*` folder for your board SoC. |
| `model.json is in an older format ...` | Re-download the latest `model.json` alongside the model files. |
| `QCS6490 does not support fp16` | Use `w8a16` on QCS6490. |
| License or authorization error | Run `sudo lms check` and activate the device license before loading the model. |
| Port already in use when starting Web Demo | Pass another port, for example `bash demo/python/run.sh --port 51122` or `bash demo/gstreamer/run.sh --port 51123`. |
