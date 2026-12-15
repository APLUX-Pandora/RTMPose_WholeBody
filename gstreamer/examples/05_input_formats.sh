#!/bin/bash
# 05 Input formats & preprocessing backends: compare GBM NV12 EGL (default), GBM NV12 CPU NEON,
# and system-memory RGB on the same video source, building on basics/03_decode_file.sh with the
# three-stage serial chain (pandorartmposepreproc -> pandorartmposeinfer -> pandorartmposepost).
#
# Three paths demonstrated on the same source:
#   1. egl (default / recommended for hardware decode):
#      hardware decoder -> NV12 (GBM) -> pandorartmposepreproc backend=egl -> infer -> post
#      Imports the NV12 DMA-BUF zero-copy into Adreno EGL 1.5 + GLES 3.2 Compute Shader.
#      Do NOT insert `videoconvert ! video/x-raw,format=RGB` after a hardware decoder.
#   2. cpu (CPU NEON fallback on hardware-decoded NV12):
#      hardware decoder -> NV12 (GBM) -> pandorartmposepreproc backend=cpu -> infer -> post
#      Uses the fused pandora-vision NV12 NEON preprocessing path (auto-used when EGL is unavailable).
#   3. rgb (software / OpenCV / appsrc sources):
#      Use this only when your upstream already produces system-memory RGB (e.g. OpenCV, appsrc);
#      converting hardware-decoded NV12 to RGB with videoconvert adds significant CPU overhead.
#
#   usage:  gstreamer/examples/05_input_formats.sh [INPUT.mp4=samples/videos/duo_workout.mp4]
#           FORMAT=egl gstreamer/examples/05_input_formats.sh
#           FORMAT=cpu gstreamer/examples/05_input_formats.sh
#           FORMAT=rgb gstreamer/examples/05_input_formats.sh
#           FORMAT=all gstreamer/examples/05_input_formats.sh   # default: run all three
#   env:    FORMAT (egl|cpu|rgb|all, default: all), MODEL (default: models/rtmpose_s_wb270e),
#           DETECTOR (default: models/rtmdet_nano_person), PRECISION (default: w8a16),
#           SCORE_THRESHOLD (default: 0.5), MAX_DETECTIONS (default: 32), INTERVAL (default: 0),
#           DEVICE_ID (default: 0)
set -eu
. "$(dirname "$0")/_common.sh"

IN=${1:-samples/videos/duo_workout.mp4}
FORMAT=${FORMAT:-all}

case "$FORMAT" in
  egl|cpu|rgb|all) ;;
  *)
    echo "Unsupported FORMAT=$FORMAT (expected: egl, cpu, rgb, or all)" >&2
    exit 1
    ;;
esac

[ -s "$IN" ] || { echo "Input video not found: $IN" >&2; exit 1; }

VIDEO_FRAMES=$(GST_PLUGIN_FEATURE_RANK="${H264_DEC}:MAX" gst-discoverer-1.0 "$IN" 2>/dev/null | awk '
  /Duration:/ {
    split($2, t, ":")
    dur = t[1]*3600 + t[2]*60 + t[3]
  }
  /Frame rate:/ && fps == 0 {
    split($3, f, "/")
    if (f[2] + 0 > 0) fps = f[1] / f[2]
  }
  END {
    if (dur > 0 && fps > 0) printf "%d", int(dur * fps + 0.5)
    else printf "0"
  }
')

TMP_LOGS=()
cleanup() {
  for f in "${TMP_LOGS[@]}"; do
    rm -f "$f"
  done
}
trap cleanup EXIT

DET_PREC_OPT=""
[ -n "$DETECTOR_PRECISION" ] && DET_PREC_OPT="detector-precision=$DETECTOR_PRECISION"

run_mode() {
  local mode="$1" desc="$2" decode_chain="$3" pre_backend="$4"
  local log start_ns end_ns elapsed_ms elapsed_s summary fps_str
  log=$(mktemp)
  TMP_LOGS+=("$log")

  echo "=== [$mode] $desc ==="
  start_ns=$(date +%s%N)
  # shellcheck disable=SC2086
  if ! gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse ! $decode_chain ! $QUEUE \
      ! pandorartmposepreproc backend="$pre_backend" interval="$INTERVAL" ! $QUEUE \
      ! pandorartmposeinfer model="$MODEL" detector="$DETECTOR" precision="$PRECISION" $DET_PREC_OPT device-id="$DEVICE_ID" ! $QUEUE \
      ! pandorartmposepost score-threshold="$SCORE_THRESHOLD" iou-threshold="$IOU_THRESHOLD" max-detections="$MAX_DETECTIONS" post-messages=true \
      ! fakesink sync=false > "$log" 2>&1; then
    echo "[$mode] pipeline failed:" >&2
    show_errors "$log"
    grep -qE "ERROR|error:|refused|not licensed" "$log" || tail -n 20 "$log" >&2
    exit 1
  fi
  end_ns=$(date +%s%N)

  elapsed_ms=$(awk -v s="$start_ns" -v e="$end_ns" 'BEGIN { printf "%.1f", (e - s) / 1e6 }')
  elapsed_s=$(awk -v s="$start_ns" -v e="$end_ns" 'BEGIN { printf "%.2f", (e - s) / 1e9 }')
  summary=$(summarize "$log")
  if [ "$VIDEO_FRAMES" -gt 0 ]; then
    fps_str=$(awk -v n="$VIDEO_FRAMES" -v ms="$elapsed_ms" 'BEGIN { if (ms > 0) printf "%.1f FPS (%d frames)", n * 1000.0 / ms, n; else printf "N/A" }')
  else
    fps_str="N/A"
  fi
  echo "  result:     $summary"
  echo "  wall time:  ${elapsed_s} s (${elapsed_ms} ms)"
  echo "  throughput: $fps_str"
}

if [ "$FORMAT" = "egl" ] || [ "$FORMAT" = "all" ]; then
  run_mode "egl" \
    "Hardware-decoded NV12 (DMA-BUF) -> Pandora::VisionEgl EGL 1.5 + GLES 3.2 Compute Shader (default, recommended)" \
    "$H264_DEC ! $HW_CAPS" "egl"
fi

if [ "$FORMAT" = "cpu" ] || [ "$FORMAT" = "all" ]; then
  run_mode "cpu" \
    "Hardware-decoded NV12 (DMA-BUF) -> fused pandora-vision CPU NEON fallback" \
    "$H264_DEC ! $HW_CAPS" "cpu"
fi

if [ "$FORMAT" = "rgb" ] || [ "$FORMAT" = "all" ]; then
  run_mode "rgb" \
    "System-memory RGB -> CPU NEON (for OpenCV / appsrc sources; do NOT convert hardware NV12 to RGB)" \
    "$H264_DEC ! video/x-raw,format=NV12 ! videoconvert ! video/x-raw,format=RGB" "auto"
fi
