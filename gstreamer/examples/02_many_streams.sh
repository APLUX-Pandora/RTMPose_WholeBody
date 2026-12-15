#!/bin/bash
# 02 Many streams with one 3-element chain: hardware-decode N videos (1-32) to NV12 (GBM) directly
# into pandorartmposepreproc.sink_%u (Pandora::VisionEgl EGL 1.5 + GLES 3.2 zero-copy batching, no videoconvert
# to RGB) -> queue -> pandorartmposeinfer -> queue -> pandorartmposepost.src_%u -> pandoraoverlay
# -> composer grid -> hardware encoder -> RTSP.
# Builds on basics/08_mosaic.sh and basics/05_rtsp_serve.sh.
#   grid:  1920x1080; 1-4 streams 2x2, 5-9 3x3, 10-16 4x4, 17-25 5x5, 26-32 6x6
#   usage:  gstreamer/examples/02_many_streams.sh [N=4]
#           gstreamer/examples/02_many_streams.sh [INPUT.mp4] [N=4]
#           DETECT="1 3 5 7" gstreamer/examples/02_many_streams.sh 8
#           INTERVAL=1 gstreamer/examples/02_many_streams.sh 16
#   watch:  rtsp://<board-ip>:8554/overview (one player at a time). Ctrl-C stops both.
#   env:    DETECT (default: all streams), MODEL, DETECTOR, PRECISION, BACKEND (default: auto),
#           INTERVAL (default: 0), DEVICE_ID (default: 0), SCORE_THRESHOLD, MAX_DETECTIONS,
#           OVERLAY, PORT (default: 8554), UDP_PORT (default: 5600)
set -u
. "$(dirname "$0")/_common.sh"
if [ $# -eq 1 ] && [ -n "$1" ] && case "$1" in *[!0-9]*) false ;; *) true ;; esac; then
  IN=samples/videos/solo_dance.mp4; N=$1
else
  IN=${1:-samples/videos/solo_dance.mp4}; N=${2:-4}
fi
PORT=${PORT:-8554}; UDP_PORT=${UDP_PORT:-5600}; LOG=many_streams.log
case "$N" in ''|*[!0-9]*) echo "N must be 1 to 32 (one chain takes up to 32 streams)" >&2; exit 1 ;; esac
[ "$N" -ge 1 ] && [ "$N" -le 32 ] || { echo "N must be 1 to 32 (one chain takes up to 32 streams)" >&2; exit 1; }
DETECT=${DETECT:-$(seq -s ' ' 0 $((N - 1)))}
for i in $DETECT; do
  case $i in *[!0-9]*) echo "DETECT lists stream numbers, for example \"0 2\"" >&2; exit 1 ;; esac
  [ "$i" -lt "$N" ] || { echo "DETECT: there is no stream $i, streams are 0 to $((N - 1))" >&2; exit 1; }
done
loop_source "$IN"
G=2; while [ $((G * G)) -lt "$N" ]; do G=$((G + 1)); done
W=1920; H=1080; TW=$((W / G / 2 * 2)); TH=$((H / G / 2 * 2))
ulimit -n 65536
DET_PREC_OPT=""
[ -n "$DETECTOR_PRECISION" ] && DET_PREC_OPT="detector-precision=$DETECTOR_PRECISION"
P="pandorartmposepreproc name=pre backend=$BACKEND interval=$INTERVAL ! $QUEUE ! pandorartmposeinfer name=inf model=$MODEL detector=$DETECTOR precision=$PRECISION $DET_PREC_OPT device-id=$DEVICE_ID ! $QUEUE ! pandorartmposepost name=post score-threshold=$SCORE_THRESHOLD iou-threshold=$IOU_THRESHOLD max-detections=$MAX_DETECTIONS"
ENC_OPTS=$(h264_enc_opts 8000000)
[ "$BOARD_STACK" = "qti" ] && ENC_OPTS="$ENC_OPTS idr-interval=30"
P="$P $COMPOSER name=mix background=$COMPOSER_BG $COMPOSER_OPTS"
for i in $(seq 0 $((N-1))); do P="$P $(composer_pad_opts "$i" $(( (i%G)*TW )) $(( (i/G)*TH )) "$TW" "$TH")"; done
P="$P ! $HW_CAPS,width=$W,height=$H ! $QUEUE"
P="$P ! $H264_ENC $ENC_OPTS ! h264parse"
P="$P ! rtph264pay pt=96 config-interval=1 ! udpsink host=127.0.0.1 port=$UDP_PORT sync=true"
for i in $(seq 0 $((N-1))); do
  case " $DETECT " in
    *" $i "*) P="$P $SRC ! $QUEUE ! $H264_DEC ! $HW_CAPS ! $QUEUE ! pre.sink_$i post.src_$i ! $QUEUE ! $OVERLAY draw-boxes=$DRAW_BOXES ! mix.sink_$i" ;;
    *)        P="$P $SRC ! $QUEUE ! $H264_DEC ! $HW_CAPS ! $QUEUE ! mix.sink_$i" ;;
  esac
done
RTP="application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96"

# shellcheck disable=SC2086
gst-launch-1.0 -e $P > "$LOG" 2>&1 & pipeline=$!
gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /overview \
  "( udpsrc port=$UDP_PORT caps=$RTP ! rtph264depay ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1 )" \
  > rtsp_server.log 2>&1 & server=$!
stop() { kill -INT $pipeline 2> /dev/null; kill $server 2> /dev/null; sleep 2; kill -KILL $pipeline $server 2> /dev/null; }
check_server() {
  if ! kill -0 $server 2> /dev/null; then
    stop; echo "The RTSP server stopped; see rtsp_server.log" >&2
    [ -s rtsp_server.log ] && cat rtsp_server.log >&2
    exit 1
  fi
}
trap 'stop; exit 0' INT TERM
sleep 1
check_server
echo "Serving $N streams at rtsp://$(board_ip):$PORT/overview (on the board itself: rtsp://127.0.0.1:$PORT/overview); Ctrl-C stops"
cpu() { awk '/^cpu /{print $2+$3+$4+$5+$6+$7+$8, $5+$6}' /proc/stat; }
c0=$(cpu)
while sleep 5; do
  if ! kill -0 $pipeline 2> /dev/null || grep -q "^ERROR:" "$LOG"; then
    stop; echo "The pipeline stopped; see $LOG" >&2
    grep -q "Codec2 encountered" "$LOG" && echo "The board ran out of hardware video sessions: check basics/README.md for hardware decoder session limits." >&2
    show_errors "$LOG"; exit 1
  fi
  check_server
  c1=$(cpu)
  echo "$c0 $c1" | awk '{printf "CPU %.0f%% busy, ", 100*(($3-$1)-($4-$2))/($3-$1)}'
  awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END {printf "memory %.1f of %.1f GB used\n", (t-a)/1048576, t/1048576}' /proc/meminfo
  c0=$c1
done
