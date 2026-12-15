#!/bin/bash
# 03 Estimate whole-body poses on 1-4 live RTSP cameras and push one 2x2 view to an RTSP server.
# Builds on basics/06_rtsp_pull.sh, basics/07_rtsp_push.sh, and basics/08_mosaic.sh.
# Hardware-decoded NV12 (GBM) feeds straight into pandorartmposepreproc through a leaky queue
# (queue max-size-buffers=1 leaky=downstream) for low-latency live streams with 100% frame-to-skeleton sync.
# Do NOT insert videoconvert to RGB before pandorartmposepreproc.
#   usage:  gstreamer/examples/03_pose_rtsp.sh [OUTPUT_URL=rtsp://127.0.0.1:8555/live] [CAMERA_URL ...=rtsp://127.0.0.1:8554/live]
#           To try it on one board, first start in two other terminals:
#             gstreamer/basics/05_rtsp_serve.sh samples/videos/solo_dance.mp4
#             gstreamer/basics/05_rtsp_serve.sh --record
#   env:    MODEL, DETECTOR, PRECISION, BACKEND (default: auto), INTERVAL (default: 0),
#           DEVICE_ID (default: 0), SCORE_THRESHOLD, MAX_DETECTIONS, OVERLAY
set -u
. "$(dirname "$0")/_common.sh"
OUT_URL=${1:-rtsp://127.0.0.1:8555/live}; shift || true
[ $# -ge 1 ] || set -- rtsp://127.0.0.1:8554/live
[ $# -le 4 ] || { echo "give 1 to 4 camera URLs" >&2; exit 1; }
LOG=pose_rtsp.log
Q="$QUEUE"
LIVE_Q="queue max-size-buffers=1 max-size-bytes=0 max-size-time=0 leaky=downstream"
DET_PREC_OPT=""
[ -n "$DETECTOR_PRECISION" ] && DET_PREC_OPT="detector-precision=$DETECTOR_PRECISION"
P="pandorartmposepreproc name=pre backend=$BACKEND interval=$INTERVAL ! $Q ! pandorartmposeinfer name=inf model=$MODEL detector=$DETECTOR precision=$PRECISION $DET_PREC_OPT device-id=$DEVICE_ID ! $Q ! pandorartmposepost name=post score-threshold=$SCORE_THRESHOLD iou-threshold=$IOU_THRESHOLD max-detections=$MAX_DETECTIONS post-messages=true"
ENC_OPTS=$(h264_enc_opts 6000000)
P="$P $COMPOSER name=mix background=$COMPOSER_BG $COMPOSER_OPTS"
i=0
for url in "$@"; do P="$P $(composer_pad_opts "$i" $(( (i%2)*960 )) $(( (i/2)*540 )) 960 540)"; i=$((i+1)); done
P="$P ! $HW_CAPS,width=1920,height=1080 ! $Q"
P="$P ! $H264_ENC $ENC_OPTS ! h264parse ! rtspclientsink location=$OUT_URL protocols=tcp"
i=0
for url in "$@"; do
  P="$P rtspsrc location=$url protocols=tcp latency=200 ! rtph264depay ! h264parse ! $H264_DEC ! $HW_CAPS ! $LIVE_Q ! pre.sink_$i"
  P="$P post.src_$i ! $Q ! $OVERLAY draw-boxes=$DRAW_BOXES ! mix.sink_$i"
  i=$((i+1))
done
cameras="$# camera"; [ $# -gt 1 ] && cameras="${cameras}s"
echo "Estimating poses on $cameras, pushing the 2x2 view to $OUT_URL; Ctrl-C to stop"
trap : INT
# shellcheck disable=SC2086
gst-launch-1.0 -e -m $P > "$LOG" 2>&1 & pid=$!
while kill -0 "$pid" 2> /dev/null; do
  if grep -q "^ERROR:" "$LOG" 2> /dev/null; then
    sleep 2; kill -INT "$pid" 2> /dev/null || true
    sleep 3; kill -KILL "$pid" 2> /dev/null || true
    break
  fi
  sleep 1
done
wait "$pid"; rc=$?
trap - INT
grep -q "^ERROR:" "$LOG" 2> /dev/null && rc=1
if [ "$rc" != 0 ]; then
  echo "Failed; see $LOG" >&2
  show_errors "$LOG"
  exit 1
fi
echo "Stopped: $(summarize "$LOG")"
