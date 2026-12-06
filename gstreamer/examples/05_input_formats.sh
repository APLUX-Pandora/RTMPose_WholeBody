#!/bin/bash
# 05 Input formats: compare NV12 hardware-decode direct fast path (recommended) vs RGB input
# path on the same video source, building on basics/03_decode_file.sh by inserting pandorartmpose.
#
# Two input paths demonstrated on the same source:
#   1. nv12 (recommended): hardware decoder -> NV12 (GBM) -> pandorartmpose -> fakesink
#      pandorartmpose automatically detects NV12 and its colorimetry (BT.601 / BT.709) and runs
#      the fused pandora-vision NV12 NEON preprocessing fast path with zero extra properties.
#      Do NOT insert `videoconvert ! video/x-raw,format=RGB` after a hardware decoder.
#   2. rgb (software / OpenCV / appsrc sources):
#      Use this when your upstream already produces system-memory RGB (e.g. OpenCV, appsrc,
#      JPEG decode) — pandorartmpose accepts RGB natively without converting back to NV12.
#      Here we explicitly convert the decoded video to RGB with videoconvert to demonstrate
#      the RGB path and show the extra CPU color-conversion cost vs direct NV12.
#
#   usage:  gstreamer/examples/05_input_formats.sh [INPUT.mp4=samples/videos/solo_dance.mp4]
#           FORMAT=nv12 gstreamer/examples/05_input_formats.sh
#           FORMAT=rgb  gstreamer/examples/05_input_formats.sh
#           FORMAT=all  gstreamer/examples/05_input_formats.sh   # default: run both
#   env:    FORMAT (nv12|rgb|all, default: all), MODEL (default: models/rtmpose_s_wb270e),
#           DETECTOR (default: models/rtmdet_nano_person), PRECISION (default: w8a16),
#           SCORE_THRESHOLD (default: 0.5), MAX_DETECTIONS (default: 32),
#           ANALYSIS_FPS (default: 10)
set -eu
. "$(dirname "$0")/_common.sh"

IN=${1:-samples/videos/solo_dance.mp4}
FORMAT=${FORMAT:-all}
ANALYSIS_FPS=${ANALYSIS_FPS:-10}

case "$FORMAT" in
  nv12|rgb|all) ;;
  *)
    echo "Unsupported FORMAT=$FORMAT (expected: nv12, rgb, or all)" >&2
    exit 1
    ;;
esac

[ -n "${1:-}" ] || "$HERE/_sample_video.sh" "$IN"
[ -s "$IN" ] || { echo "Input video not found: $IN" >&2; exit 1; }

# Estimate total frames from container metadata (for pipeline throughput FPS display).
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

run_mode() {
  local mode="$1" desc="$2" decode_chain="$3"
  local log start_ns end_ns elapsed_ms elapsed_s summary fps_str
  log=$(mktemp)
  TMP_LOGS+=("$log")

  echo "=== [$mode] $desc ==="
  start_ns=$(date +%s%N)
  # shellcheck disable=SC2086
  if ! gst-launch-1.0 -m filesrc location="$IN" ! qtdemux ! h264parse ! $decode_chain \
      ! pandorartmpose model="$MODEL" detector="$DETECTOR" precision="$PRECISION" \
        score-threshold="$SCORE_THRESHOLD" max-detections="$MAX_DETECTIONS" \
        analysis-fps="$ANALYSIS_FPS" post-messages=true \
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

if [ "$FORMAT" = "nv12" ] || [ "$FORMAT" = "all" ]; then
  run_mode "nv12" \
    "Hardware-decoded NV12 (GBM) direct -> pandorartmpose (fused NV12 NEON fast path, recommended)" \
    "$H264_DEC ! $HW_CAPS"
fi

if [ "$FORMAT" = "rgb" ] || [ "$FORMAT" = "all" ]; then
  run_mode "rgb" \
    "System-memory RGB -> pandorartmpose (for OpenCV / appsrc / software RGB sources; do NOT convert hardware NV12 to RGB)" \
    "$H264_DEC ! video/x-raw,format=NV12 ! videoconvert ! video/x-raw,format=RGB"
fi
