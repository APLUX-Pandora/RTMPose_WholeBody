#!/bin/bash
# 03 Estimate whole-body poses on 1-4 RTSP cameras and push one 2x2 view to an RTSP server.
# Hardware-decoded NV12 (GBM) feeds directly into pandorartmpose (fused NV12 NEON fast path; do not insert videoconvert to RGB).
#   usage:  gstreamer/examples/03_pose_rtsp.sh [OUTPUT_URL=rtsp://127.0.0.1:8555/live] [CAMERA_URL ...=rtsp://127.0.0.1:8554/live]
#           To try it on one board, first start in two other terminals:
#             gstreamer/basics/05_rtsp_serve.sh samples/videos/solo_dance.mp4
#             gstreamer/basics/05_rtsp_serve.sh --record
#   env:    MODEL, DETECTOR, PRECISION, SCORE_THRESHOLD, MAX_DETECTIONS, OVERLAY, ANALYSIS_FPS (default 10)
set -u
. "$(dirname "$0")/_common.sh"
OUT_URL=${1:-rtsp://127.0.0.1:8555/live}; shift || true
[ $# -ge 1 ] || set -- rtsp://127.0.0.1:8554/live
[ $# -le 4 ] || { echo "give 1 to 4 camera URLs" >&2; exit 1; }
LOG=pose_rtsp.log
Q="queue max-size-buffers=2 max-size-bytes=0 max-size-time=0"
P="pandorartmpose name=pose model=$MODEL detector=$DETECTOR precision=$PRECISION score-threshold=$SCORE_THRESHOLD max-detections=$MAX_DETECTIONS analysis-fps=${ANALYSIS_FPS:-10} post-messages=true"
P="$P $COMPOSER name=mix background=0 $COMPOSER_OPTS"
i=0
for url in "$@"; do P="$P sink_$i::position=<$(( (i%2)*960 )),$(( (i/2)*540 ))> sink_$i::dimensions=<960,540>"; i=$((i+1)); done
P="$P ! $HW_CAPS,width=1920,height=1080 ! $Q"
P="$P ! $H264_ENC control-rate=constant target-bitrate=6000000 ! h264parse ! rtspclientsink location=$OUT_URL protocols=tcp"
i=0
for url in "$@"; do
  P="$P rtspsrc location=$url protocols=tcp latency=200 ! rtph264depay ! h264parse ! $H264_DEC ! $HW_CAPS ! $Q ! pose.sink_$i"
  P="$P pose.src_$i ! $Q ! $OVERLAY draw-boxes=$DRAW_BOXES ! mix.sink_$i"
  i=$((i+1))
done
cameras="$# camera"; [ $# -gt 1 ] && cameras="${cameras}s"
echo "Estimating poses on $cameras, pushing the 2x2 view to $OUT_URL; Ctrl-C to stop"
trap : INT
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
