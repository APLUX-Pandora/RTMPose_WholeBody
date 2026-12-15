#!/bin/bash
# 01 Quick start: estimate 133-keypoint whole-body poses in a video file on the board and watch via RTSP.
# Builds on basics/05_rtsp_serve.sh by inserting the straight-line three-stage serial chain:
#   video file (looped) -> hardware decoder (NV12 GBM) -> queue
#     -> pandorartmposepreproc (Pandora::VisionEgl EGL 1.5 + GLES 3.2 zero-copy NV12, CPU NEON fallback) -> queue
#     -> pandorartmposeinfer (RTMDet + RTMPose WholeBody NPU) -> queue
#     -> pandorartmposepost (SimCC decode + ROI/skeleton meta)
#     -> pandoraoverlay -> hardware encoder -> RTSP
#   Note: feed hardware-decoded NV12 directly into pandorartmposepreproc; do not insert videoconvert to RGB.
#   usage:  gstreamer/examples/01_quick_start.sh [INPUT.mp4=samples/videos/solo_dance.mp4]
#   watch:  open rtsp://<board-ip>:8554/pose in VLC (Media > Open Network Stream) or with
#           ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose; open in one player at a time. Ctrl-C stops.
#   env:    MODEL (default: models/rtmpose_s_wb270e), DETECTOR (default: models/rtmdet_nano_person),
#           PRECISION (default: w8a16), BACKEND (auto|egl|cpu, default: auto), INTERVAL (default: 0),
#           DEVICE_ID (default: 0), SCORE_THRESHOLD (default: 0.5), MAX_DETECTIONS (default: 32),
#           OVERLAY (default: pandoraoverlay), DRAW_BOXES (default: false), PORT (default: 8554)
set -eu
. "$(dirname "$0")/_common.sh"
IN=${1:-samples/videos/solo_dance.mp4}; PORT=${PORT:-8554}
loop_source "$IN"
DET_PREC_OPT=""
[ -n "$DETECTOR_PRECISION" ] && DET_PREC_OPT="detector-precision=$DETECTOR_PRECISION"
ENC_OPTS=$(h264_enc_opts 4000000)
[ "$BOARD_STACK" = "qti" ] && ENC_OPTS="$ENC_OPTS idr-interval=30"
PIPELINE="$SRC ! $H264_DEC ! $HW_CAPS ! $QUEUE \
  ! pandorartmposepreproc backend=$BACKEND interval=$INTERVAL ! $QUEUE \
  ! pandorartmposeinfer model=$MODEL detector=$DETECTOR precision=$PRECISION $DET_PREC_OPT device-id=$DEVICE_ID ! $QUEUE \
  ! pandorartmposepost score-threshold=$SCORE_THRESHOLD iou-threshold=$IOU_THRESHOLD max-detections=$MAX_DETECTIONS \
  ! $OVERLAY draw-boxes=$DRAW_BOXES \
  ! $H264_ENC $ENC_OPTS ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1"

PREFLIGHT_LOG=$(mktemp)
# shellcheck disable=SC2086
if ! gst-launch-1.0 -q videotestsrc num-buffers=1 ! video/x-raw,format=NV12,width=640,height=480 \
    ! pandorartmposepreproc backend=cpu ! queue \
    ! pandorartmposeinfer model="$MODEL" detector="$DETECTOR" precision="$PRECISION" $DET_PREC_OPT device-id="$DEVICE_ID" ! queue \
    ! pandorartmposepost max-detections="$MAX_DETECTIONS" \
    ! fakesink > "$PREFLIGHT_LOG" 2>&1; then
  echo "Model preflight failed (MODEL=$MODEL DETECTOR=$DETECTOR PRECISION=$PRECISION DEVICE_ID=$DEVICE_ID):" >&2
  show_errors "$PREFLIGHT_LOG"
  grep -qE "ERROR|error:|refused|not licensed" "$PREFLIGHT_LOG" || cat "$PREFLIGHT_LOG" >&2
  rm -f "$PREFLIGHT_LOG"
  exit 1
fi
rm -f "$PREFLIGHT_LOG"
echo "Serving rtsp://$(board_ip):$PORT/pose (on the board itself: rtsp://127.0.0.1:$PORT/pose); Ctrl-C stops"
exec gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /pose "( $PIPELINE )"
