# Sourced by the example scripts: board element names, default models, loadability check,
# and a summary of pandora-poses messages in a `gst-launch-1.0 -m` log.
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/../basics/profile.sh"
DEMO_ROOT=$(cd "$HERE/../.." && pwd)
MODEL=${MODEL:-$DEMO_ROOT/models/rtmpose_s_wb270e}
DETECTOR=${DETECTOR:-$DEMO_ROOT/models/rtmdet_nano_person}
PRECISION=${PRECISION:-w8a16}
SCORE_THRESHOLD=${SCORE_THRESHOLD:-0.5}
MAX_DETECTIONS=${MAX_DETECTIONS:-32}
OVERLAY=${OVERLAY:-pandoraoverlay}
DRAW_BOXES=${DRAW_BOXES:-false}

if ! gst-inspect-1.0 pandorartmpose > /dev/null 2>&1; then
  echo "pandorartmpose cannot be loaded; run first: source gstreamer/setup_env.sh" >&2
  exit 1
fi
if ! gst-inspect-1.0 "$OVERLAY" > /dev/null 2>&1; then
  echo "$OVERLAY cannot be loaded; run first: source gstreamer/setup_env.sh" >&2
  exit 1
fi

# summarize LOG: "<analyzed> frames analyzed, <n> persons in the last one"
summarize() {
  grep -oE "pandora-poses, stream=\(uint\)[0-9]+, pts=\(guint64\)[0-9]+, count=\(uint\)[0-9]+" "$1" \
    | awk -F'count=\\(uint\\)' '{n++; last=$2} END {printf "%d frames analyzed, %d persons in the last one\n", n+0, last+0}'
}

# show_errors LOG: the first error lines, if any
show_errors() { grep -m3 -E "ERROR|error:|refused|not licensed" "$1" >&2 || true; }

# loop_source INPUT.mp4: sets SRC to a source that plays the video in a loop in real time.
loop_source() {
  local h264="${1%.*}.h264" rate
  rate=$(GST_PLUGIN_FEATURE_RANK="${H264_DEC}:MAX" gst-discoverer-1.0 "$1" 2> /dev/null | grep -m1 -oE "Frame rate: [0-9]+/[0-9]+" | cut -d" " -f3)
  [ -n "$rate" ] && [ "${rate%/*}" != 0 ] || rate=30/1
  [ -s "$h264" ] || gst-launch-1.0 -q filesrc location="$1" ! qtdemux ! h264parse \
    ! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="$h264" > /dev/null 2>&1 \
    || { echo "cannot read the H.264 video in $1" >&2; exit 1; }
  SRC="multifilesrc location=$(realpath "$h264") loop=true caps=video/x-h264,stream-format=byte-stream,framerate=$rate ! h264parse ! identity sync=true"
}

# board_ip: this board's first network address, for the RTSP links printed by the examples
board_ip() {
  local ip; ip=$(ip -4 route get 1.1.1.1 2> /dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  echo "${ip:-$(hostname -I 2> /dev/null | awk '{print $1}')}"
}
