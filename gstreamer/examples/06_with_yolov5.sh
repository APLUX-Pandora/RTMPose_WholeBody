#!/bin/bash
# 06 External detector (YOLOv5s -> pose-only pandorartmpose):
#
# Built-in detector vs external detector in GStreamer:
#   1) Built-in RTMDet-nano (default in 01_quick_start.sh):
#        DETECTOR=models/rtmdet_nano_person gstreamer/examples/01_quick_start.sh
#   2) Built-in RTMDet-m (higher person recall, same element):
#        DETECTOR=models/rtmdet_m_person gstreamer/examples/01_quick_start.sh
#   3) External QNN detector (this script, using YOLOv5s as an example):
#        Because Qualcomm QNN allows one HTP runtime per process, run the external QNN detector
#        (pandora_yolov5) in Process 1 to produce person [x1, y1, x2, y2] boxes, and pass those
#        boxes into Process 2 where a pad probe attaches GstVideoRegionOfInterestMeta onto each
#        NV12 frame for pose-only `pandorartmpose` (NO `detector=` property, det-ms=0.0).
#
#   usage:
#     gstreamer/examples/06_with_yolov5.sh                         # uses default sample boxes if YOLOV5_REPO is unset
#     YOLOV5_REPO=/path/to/YOLOv5 gstreamer/examples/06_with_yolov5.sh [INPUT.mp4=samples/videos/solo_dance.mp4]
#   env:
#     YOLOV5_REPO       optional path to an APLUX-Pandora/YOLOv5 checkout (with .venv & models/yolov5s)
#     YOLOV5_MODEL      override YOLOv5 model folder (default: $YOLOV5_REPO/models/yolov5s)
#     YOLOV5_PRECISION  YOLOv5 precision (default: w8a8)
#     MODEL             RTMPose WholeBody model folder (default: models/rtmpose_s_wb270e)
#     PRECISION         RTMPose precision (default: w8a16)
set -eu

. "$(dirname "$0")/_common.sh"

IN=${1:-samples/videos/solo_dance.mp4}
[ -n "${1:-}" ] || "$HERE/_sample_video.sh" "$IN"

ROI_DIR="$HERE/06_upstream_roi"
[ -x "$ROI_DIR/inject_boxes" ] || "$ROI_DIR/build.sh"

BOX_ARGS=()
if [ -n "${YOLOV5_REPO:-}" ]; then
  YOLOV5_PY="${YOLOV5_REPO}/.venv/bin/python"
  YOLOV5_MODEL="${YOLOV5_MODEL:-$YOLOV5_REPO/models/yolov5s}"
  YOLOV5_PRECISION="${YOLOV5_PRECISION:-w8a8}"
  if [ ! -x "$YOLOV5_PY" ] || [ ! -d "$YOLOV5_MODEL" ]; then
    echo "YOLOV5_REPO set, but $YOLOV5_PY or $YOLOV5_MODEL was not found." >&2
    exit 1
  fi
  FRAME_JPG=$(mktemp /tmp/yolov5_frame_XXXXXX.jpg)
  trap 'rm -f "$FRAME_JPG"' EXIT
  ffmpeg -y -i "$IN" -frames:v 1 -q:v 2 "$FRAME_JPG" -loglevel error
  echo "[Process 1] Running YOLOv5s person detection ($YOLOV5_MODEL, $YOLOV5_PRECISION, class_id=0)..."
  while IFS= read -r line; do
    if [[ "$line" =~ ^[0-9]+(\.[0-9]+)?,[0-9]+(\.[0-9]+)?,[0-9]+(\.[0-9]+)?,[0-9]+(\.[0-9]+)?$ ]]; then
      BOX_ARGS+=("$line")
    fi
  done < <("$YOLOV5_PY" - "$YOLOV5_MODEL" "$YOLOV5_PRECISION" "$FRAME_JPG" 2>/dev/null <<'PYEOF'
import sys
from pandora_yolov5 import ObjectDetectionModel
model_dir, prec, img_path = sys.argv[1], sys.argv[2], sys.argv[3]
with ObjectDetectionModel.from_pretrained(model_dir, precision=prec) as m:
    dets = m(img_path, class_id=0, score_threshold=0.25)
    for b in dets.boxes:
        print(f"{b[0]:.1f},{b[1]:.1f},{b[2]:.1f},{b[3]:.1f}")
PYEOF
)
  echo "  YOLOv5s detected ${#BOX_ARGS[@]} person(s): ${BOX_ARGS[*]}"
  if [ "${#BOX_ARGS[@]}" -eq 0 ]; then
    echo "No persons detected by YOLOv5s in $IN" >&2
    exit 1
  fi
else
  echo "[Standalone mode] YOLOV5_REPO not set; using built-in sample person boxes (pass YOLOV5_REPO=/path/to/YOLOv5 to run live YOLOv5s)."
fi

echo "[Process 2] Running pose-only pandorartmpose ($MODEL, $PRECISION, NO detector= property)..."
export H264_DEC HW_CAPS
exec "$ROI_DIR/inject_boxes" "$IN" "$MODEL" "$PRECISION" "${BOX_ARGS[@]}"
