#!/usr/bin/python3
"""04 Read whole-body poses from the v2 three-element chain in your own Python code.

Builds the straight-line pipeline of 01 without the encoder (hardware-decoded NV12 GBM feeding
directly into pandorartmposepreproc -> pandorartmposeinfer -> pandorartmposepost, without
videoconvert to RGB), and reads the person boxes and 133-keypoint whole-body poses attached to
every frame (GstVideoRegionOfInterestMeta with ObjectDetection and PoseEstimation parameters)
in a pad probe.
  usage:  /usr/bin/python3 gstreamer/examples/04_read_results/read_results.py [INPUT.mp4=samples/videos/solo_dance.mp4]
  env:    MODEL, DETECTOR, PRECISION, BACKEND, INTERVAL, DEVICE_ID, SCORE_THRESHOLD, MAX_DETECTIONS (as in 01)
"""
import os
import pathlib
import struct
import subprocess
import sys

try:
    import gi
    gi.require_version("Gst", "1.0")
    gi.require_version("GstVideo", "1.0")
    from gi.repository import GLib, Gst, GstVideo
except (ImportError, ValueError):
    sys.exit("needs the GStreamer Python bindings: run with /usr/bin/python3 (package python3-gi)")

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLES = HERE.parent


def board_profile():
    out = subprocess.run(
        ["bash", "-c", '. "$1"; printf "%s\\n%s" "$H264_DEC" "$HW_CAPS"', "_",
         str(EXAMPLES.parent / "basics/profile.sh")],
        capture_output=True, text=True, check=True)
    return out.stdout.split("\n")


def on_frame(pad, info, counter):
    counter[0] += 1
    if counter[0] % 30:
        return Gst.PadProbeReturn.OK
    buf = info.get_buffer()
    persons = []
    while True:
        roi = GstVideo.buffer_get_video_region_of_interest_meta_id(buf, len(persons))
        if roi is None:
            break
        det = roi.get_param("ObjectDetection")
        conf = det.get_double("confidence")[1] if det else 0.0
        pose = roi.get_param("PoseEstimation")
        num_kpts = 0
        nose = (0.0, 0.0, 0.0)
        visible = 0
        if pose:
            ok_k, num_kpts = pose.get_uint("num-keypoints")
            kbytes = pose.get_value("keypoints")
            sbytes = pose.get_value("scores")
            if ok_k and kbytes and sbytes:
                kraw = kbytes.get_data()
                sraw = sbytes.get_data()
                kpts = struct.unpack(f"<{num_kpts * 2}f", kraw)
                scores = struct.unpack(f"<{num_kpts}f", sraw)
                visible = sum(1 for s in scores if s >= 0.3)
                nose = (kpts[0], kpts[1], scores[0])
        persons.append((conf, roi.x, roi.y, roi.w, roi.h, num_kpts, visible, nose))
    print(f"frame {counter[0]}: {len(persons)} persons")
    for idx, (conf, x, y, w, h, k, vis, nose) in enumerate(persons):
        print(f"  person[{idx}] {conf:.0f}% box=({x},{y} {w}x{h}) "
              f"kpts={vis}/{k} nose=({nose[0]:.1f},{nose[1]:.1f} s={nose[2]:.2f})")
    return Gst.PadProbeReturn.OK


def main():
    Gst.init(None)
    for elem in ("pandorartmposepreproc", "pandorartmposeinfer", "pandorartmposepost"):
        if Gst.ElementFactory.find(elem) is None:
            sys.exit(f"{elem} cannot be loaded; run first: source gstreamer/setup_env.sh")
    source = sys.argv[1] if len(sys.argv) > 1 else "samples/videos/solo_dance.mp4"
    if not pathlib.Path(source).is_file():
        sys.exit(f"input video not found: {source}")
    demo_root = EXAMPLES.parents[1]
    model = os.environ.get("MODEL", str(demo_root / "models" / "rtmpose_s_wb270e"))
    detector = os.environ.get("DETECTOR", str(demo_root / "models" / "rtmdet_nano_person"))
    precision = os.environ.get("PRECISION") or "w8a16"
    backend = os.environ.get("BACKEND") or "auto"
    interval = os.environ.get("INTERVAL") or "0"
    device_id = os.environ.get("DEVICE_ID") or "0"
    score_thr = os.environ.get("SCORE_THRESHOLD") or "0.5"
    max_det = os.environ.get("MAX_DETECTIONS") or "32"
    decoder, caps = board_profile()
    pipeline = Gst.parse_launch(
        f'filesrc location="{source}" ! qtdemux ! h264parse ! {decoder} ! {caps} ! queue '
        f'! pandorartmposepreproc backend={backend} interval={interval} ! queue '
        f'! pandorartmposeinfer model="{model}" detector="{detector}" precision={precision} device-id={device_id} ! queue '
        f'! pandorartmposepost score-threshold={score_thr} max-detections={max_det} ! fakesink name=sink')

    counter = [0]
    pipeline.get_by_name("sink").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, on_frame, counter)
    loop = GLib.MainLoop()
    failed = [False]

    def on_message(bus, message):
        if message.type == Gst.MessageType.ERROR:
            error, _ = message.parse_error()
            print(f"error: {error.message}", file=sys.stderr)
            failed[0] = True
            loop.quit()
        elif message.type == Gst.MessageType.EOS:
            print(f"end of stream after {counter[0]} frames")
            loop.quit()

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 2, lambda: pipeline.send_event(Gst.Event.new_eos()) or True)
    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        message = bus.pop_filtered(Gst.MessageType.ERROR)
        pipeline.set_state(Gst.State.NULL)
        sys.exit(message.parse_error()[0].message if message else "pipeline cannot start; run with GST_DEBUG=3")
    loop.run()
    pipeline.set_state(Gst.State.NULL)
    if failed[0]:
        sys.exit(1)


if __name__ == "__main__":
    main()
