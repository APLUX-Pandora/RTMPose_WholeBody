#!/bin/bash
# Ensures the default sample video exists (samples/videos/solo_dance.mp4 from Hugging Face).
#   usage: gstreamer/examples/_sample_video.sh [TARGET.mp4=samples/videos/solo_dance.mp4]
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
DEFAULT_VID="$ROOT/samples/videos/solo_dance.mp4"
OUT=${1:-$DEFAULT_VID}
[ -s "$OUT" ] && exit 0
if [ -s "$DEFAULT_VID" ]; then
  mkdir -p "$(dirname "$OUT")"
  cp "$DEFAULT_VID" "$OUT"
  exit 0
fi
echo "Sample video not found: $OUT" >&2
echo "Download the sample videos from Hugging Face:" >&2
echo '  hf download APLUX-Pandora/RTMPose_WholeBody --local-dir . --include "samples/videos/*"' >&2
exit 1
