#!/bin/bash
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
cc -std=c99 -O2 -Wall -Wextra "$HERE/inject_boxes.c" \
  $(pkg-config --cflags --libs gstreamer-1.0 gstreamer-video-1.0) \
  -o "$HERE/inject_boxes"
echo "Built $HERE/inject_boxes"
