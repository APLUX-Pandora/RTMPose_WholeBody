#!/usr/bin/python3
"""Video worker of the RTMPose WholeBody Web Demo: one GStreamer pipeline with v2 split pandorartmposepreproc/infer/post for up to 16 streams,
served as two RTSP streams (/overview grid and /zoom selected stream).

Control and statistics are served on 127.0.0.1 only, for demo/gstreamer/server.py to relay:
  GET  /stats                  JSON: state, per-stream frames/analyses/persons, output frames/bytes, CPU, memory, pipeline
  POST /select?i=N             show stream N on /zoom
  POST /interval?interval=N    update pandorartmposepreproc interval live on all active estimators
  POST /stop                   end the pipeline and exit

`video_worker.py --probe FILE OUT.h264` checks an upload and writes its H.264 byte stream for looping.
"""
import argparse
import fcntl
import json
import mmap
import os
import resource
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstAllocators", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("GstPbutils", "1.0")
gi.require_version("GstRtspServer", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import GLib, Gst, GstAllocators, GstApp, GstPbutils, GstRtspServer, GstVideo  # noqa: E402,F401

ROOT = Path(__file__).resolve().parent.parent.parent
MAX_STREAMS = 16
OVERVIEW = (1920, 1080)
QUEUE = "queue max-size-buffers=2 max-size-bytes=0 max-size-time=0"
OUTPUTS = {"overview": 8_000_000, "zoom": 6_000_000}

_DMA_BUF_IOCTL_SYNC = 0x40086200
_DMA_BUF_SYNC_START_RW = struct.pack("Q", 0 | 3)
_DMA_BUF_SYNC_END_RW = struct.pack("Q", 4 | 3)

# Compact 5x7 bitmap font for the top-right FPS HUD (0-9, ., /, f, p, s, ·, space).
_FONT_5X7 = {
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F),
    "3": (0x1E, 0x01, 0x01, 0x0E, 0x01, 0x01, 0x1E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    "/": (0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10),
    "f": (0x06, 0x09, 0x08, 0x1E, 0x08, 0x08, 0x08),
    "p": (0x00, 0x00, 0x1E, 0x11, 0x1E, 0x10, 0x10),
    "s": (0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E),
    "·": (0x00, 0x00, 0x00, 0x0C, 0x0C, 0x00, 0x00),
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
}


def _render_hud_badge(text, scale):
    """Pre-render a shaded top-right HUD badge into NV12 Y rows and a neutral UV row."""
    pad_x = 3 * scale
    pad_y = 2 * scale
    char_w = 6 * scale
    bw = (len(text) * char_w - scale + 2 * pad_x + 1) & ~1
    bh = (7 * scale + 2 * pad_y + 1) & ~1
    bg, fg = 28, 245
    grid = [bytearray([bg] * bw) for _ in range(bh)]
    for ci, ch in enumerate(text):
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        gx = pad_x + ci * char_w
        for gy, bits in enumerate(glyph):
            if not bits:
                continue
            y0 = pad_y + gy * scale
            for bx in range(5):
                if bits & (1 << (4 - bx)):
                    x0 = gx + bx * scale
                    for dy in range(scale):
                        grid[y0 + dy][x0:x0 + scale] = bytes([fg]) * scale
    return bw, bh, tuple(bytes(r) for r in grid), bytes([128]) * bw


def _blit_hud_nv12(buf, badge):
    """Draw a pre-rendered HUD badge into the top-right corner of an NV12 buffer in-place."""
    if badge is None or buf.n_memory() < 1:
        return
    vmeta = GstVideo.buffer_get_video_meta(buf)
    if vmeta is None or vmeta.n_planes < 2:
        return
    w, h = vmeta.width, vmeta.height
    bw, bh, y_rows, uv_row = badge
    margin = max(8, (h // 64) & ~1)
    x0 = (w - bw - margin) & ~1
    y0 = margin & ~1
    if x0 < 0 or y0 + bh > h:
        return
    s0, o0 = vmeta.stride[0], vmeta.offset[0]
    s1, o1 = vmeta.stride[1], vmeta.offset[1]
    total = max(o0 + s0 * h, o1 + s1 * (h // 2))
    mem = buf.get_memory(0)
    if GstAllocators.is_fd_memory(mem):
        fd = GstAllocators.fd_memory_get_fd(mem)
        try:
            fcntl.ioctl(fd, _DMA_BUF_IOCTL_SYNC, _DMA_BUF_SYNC_START_RW)
        except OSError:
            pass
        try:
            with mmap.mmap(fd, total, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE) as mm:
                for dy, row in enumerate(y_rows):
                    pos = o0 + (y0 + dy) * s0 + x0
                    mm[pos:pos + bw] = row
                for dy in range(bh // 2):
                    pos = o1 + ((y0 // 2) + dy) * s1 + x0
                    mm[pos:pos + bw] = uv_row
        except (OSError, ValueError):
            pass
        finally:
            try:
                fcntl.ioctl(fd, _DMA_BUF_IOCTL_SYNC, _DMA_BUF_SYNC_END_RW)
            except OSError:
                pass
    elif buf.is_writable():
        try:
            for dy, row in enumerate(y_rows):
                pos = o0 + (y0 + dy) * s0 + x0
                buf.fill(pos, row)
            for dy in range(bh // 2):
                pos = o1 + ((y0 // 2) + dy) * s1 + x0
                buf.fill(pos, uv_row)
        except (TypeError, ValueError):
            pass


def board_profile():
    keys = ["BOARD_STACK", "H264_DEC", "H264_ENC", "HW_CAPS", "COMPOSER", "COMPOSER_OPTS", "COMPOSER_BG"]
    script = '. "$1"; ' + "; ".join(f'printf "%s\\n" "${k}"' for k in keys)
    out = subprocess.run(["bash", "-c", script, "_", str(ROOT / "gstreamer/basics/profile.sh")],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    return dict(zip(keys, out))


def enc_opts(h264_enc, bitrate):
    if h264_enc == "qtic2venc":
        return f"control-rate=constant idr-interval=30 target-bitrate={bitrate}"
    if h264_enc == "v4l2h264enc":
        return f"extra-controls=controls,video_bitrate={bitrate}"
    return ""


def composer_pad(composer, idx, x, y, w, h):
    if composer == "qtivcomposer":
        return f"sink_{idx}::position=<{x},{y}> sink_{idx}::dimensions=<{w},{h}>"
    return f"sink_{idx}::xpos={x} sink_{idx}::ypos={y} sink_{idx}::width={w} sink_{idx}::height={h}"


def probe(source, target):
    Gst.init(None)
    reg = Gst.Registry.get()
    if reg.find_feature("qtic2vdec", Gst.ElementFactory.__gtype__) is not None:
        v4l2 = reg.find_feature("v4l2h264dec", Gst.ElementFactory.__gtype__)
        if v4l2 is not None:
            v4l2.set_rank(Gst.Rank.NONE)
    try:
        info = GstPbutils.Discoverer.new(10 * Gst.SECOND).discover_uri(Gst.filename_to_uri(str(source)))
    except GLib.Error:
        return {"error": "Not a readable video file"}
    videos = info.get_video_streams()
    if not videos:
        return {"error": "The file has no video"}
    v = videos[0]
    if not v.get_caps().to_string().startswith("video/x-h264"):
        return {"error": "Only H.264 video is supported"}
    if v.get_width() > 1920 or v.get_height() > 1088:
        return {"error": "Use video up to 1920x1080"}
    num, den = v.get_framerate_num(), v.get_framerate_denom()
    if not num or not den:
        num, den = 30, 1
    pipe = Gst.parse_launch(
        f'filesrc location="{source}" ! qtdemux ! h264parse config-interval=-1 '
        f'! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="{target}"')
    pipe.set_state(Gst.State.PLAYING)
    msg = pipe.get_bus().timed_pop_filtered(120 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipe.set_state(Gst.State.NULL)
    if msg is None or msg.type != Gst.MessageType.EOS:
        return {"error": "Could not read the H.264 stream (use an mp4 file)"}
    return {"width": v.get_width(), "height": v.get_height(), "framerate": f"{num}/{den}",
            "seconds": round(info.get_duration() / Gst.SECOND, 1)}


class Output:
    """One RTSP mount fed with H.264 access units from an appsink; all clients share the same media."""

    def __init__(self, server, mount):
        self.sources = []
        self.frames = self.bytes = 0
        self.lock = threading.Lock()
        factory = GstRtspServer.RTSPMediaFactory()
        factory.set_launch("( appsrc name=src is-live=true format=time do-timestamp=true "
                           "caps=video/x-h264,stream-format=byte-stream,alignment=au "
                           "! h264parse ! rtph264pay name=pay0 pt=96 config-interval=-1 )")
        factory.set_shared(True)
        factory.connect("media-configure", self.on_media)
        server.get_mount_points().add_factory(f"/{mount}", factory)

    def on_media(self, factory, media):
        src = media.get_element().get_by_name("src")
        with self.lock:
            self.sources.append(src)
        media.connect("unprepared", self.on_unprepared, src)

    def on_unprepared(self, media, src):
        with self.lock:
            if src in self.sources:
                self.sources.remove(src)

    def on_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        self.frames += 1
        self.bytes += buf.get_size()
        with self.lock:
            targets = list(self.sources)
        for src in targets:
            copy = buf.copy()
            copy.pts = copy.dts = Gst.CLOCK_TIME_NONE  # the RTSP media stamps buffers on arrival
            src.emit("push-buffer", copy)
        return Gst.FlowReturn.OK


class Worker:
    def __init__(self, config):
        self.inputs = config["inputs"][:MAX_STREAMS]
        self.estimators = config["estimators"]   # [{model, detector, name, detector_name, precision}]
        self.score = float(config.get("score_threshold", 0.5))
        self.max_det = int(config.get("max_detections", 32))
        self.kpt_thr = float(config.get("keypoint_threshold", 0.3))
        self.draw_boxes = bool(config.get("draw_boxes", False))
        self.interval = int(config.get("interval", 0))
        self.n = len(self.inputs)
        self.grid = 1
        while self.grid * self.grid < self.n:
            self.grid += 1
        self.zoom = 0
        self.frames = [0] * self.n
        self.analyses = [0] * self.n
        self.persons = [0] * self.n
        self.state = "starting"
        self.error = None
        self.pipeline = None
        self.sel = None
        self.hud_badges = [None] * self.n
        self._hud_last_t = None
        self._hud_last_frames = [0] * self.n
        self._hud_last_analyses = [0] * self.n
        self.outputs = {}
        self.loop = GLib.MainLoop()
        self.exit = threading.Event()
        self.stream_map = {}   # (est_idx, pad_idx) -> input_idx
        self.pipeline_text = self.build_pipeline()

    def build_pipeline(self):
        p = board_profile()
        hw = p["HW_CAPS"]
        w, h = OVERVIEW
        g = self.grid
        tw = (w // g) // 2 * 2
        th = (h // g) // 2 * 2
        parts = []
        for k, est in enumerate(self.estimators):
            parts.append(
                f'pandorartmposepreproc name=pre{k} backend=auto interval={self.interval} ! {QUEUE} '
                f'! pandorartmposeinfer name=inf{k} model="{est["model"]}" detector="{est["detector"]}" '
                f'precision={est["precision"]} ! {QUEUE} '
                f'! pandorartmposepost name=post{k} score-threshold={self.score} '
                f'max-detections={self.max_det} post-messages=true'
            )
        mix_pads = " ".join(
            composer_pad(p["COMPOSER"], i, (i % g) * tw, (i // g) * th, tw, th)
            for i in range(self.n)
        )
        ov_enc = enc_opts(p["H264_ENC"], OUTPUTS["overview"])
        zm_enc = enc_opts(p["H264_ENC"], OUTPUTS["zoom"])
        parts.append(
            f'{p["COMPOSER"]} name=mix background={p["COMPOSER_BG"]} {p["COMPOSER_OPTS"]} {mix_pads} '
            f'! {hw},width={w},height={h} ! {QUEUE} '
            f'! {p["H264_ENC"]} {ov_enc} ! h264parse config-interval=-1 '
            f'! video/x-h264,stream-format=byte-stream,alignment=au '
            f'! appsink name=overview sync=true max-buffers=4 drop=false emit-signals=true'
        )
        # The hardware encoder stalls when its input caps change mid-stream (e.g., switching
        # between different framerates). capssetter states one framerate; timestamps are untouched.
        # No queue before the zoom encoder: hardware decoders reuse their few output buffers, and
        # a frame held too long on this branch is overwritten by a later one.
        parts.append(
            f'input-selector name=sel sync-streams=false ! capssetter caps=video/x-raw,framerate=30/1 '
            f'! {p["H264_ENC"]} {zm_enc} ! h264parse config-interval=-1 '
            f'! video/x-h264,stream-format=byte-stream,alignment=au '
            f'! appsink name=zoom sync=true max-buffers=4 drop=false emit-signals=true'
        )
        pad_counts = [0] * len(self.estimators)
        draw_boxes_s = "true" if self.draw_boxes else "false"
        for i, item in enumerate(self.inputs):
            if item["kind"] == "file":
                rate = item.get("framerate", "30/1")
                src = (f'multifilesrc name=src{i} loop=true '
                       f'caps="video/x-h264,stream-format=byte-stream,framerate={rate}" ! h264parse ! identity sync=true')
            elif item["kind"] == "rtsp":
                src = f'rtspsrc name=src{i} protocols=tcp latency=200 ! rtph264depay ! h264parse'
            else:
                src = f'rtmp2src name=src{i} ! flvdemux ! h264parse'
            est_idx = item.get("estimator")
            if est_idx is not None:
                pad_idx = pad_counts[est_idx]
                pad_counts[est_idx] += 1
                self.stream_map[(est_idx, pad_idx)] = i
                pose_stage = (
                    f'pre{est_idx}.sink_{pad_idx} post{est_idx}.src_{pad_idx} ! {QUEUE} '
                    f'! pandoraoverlay keypoint-threshold={self.kpt_thr} draw-boxes={draw_boxes_s} ! '
                )
            else:
                pose_stage = ""
            parts.append(
                f'{src} ! {QUEUE} ! {p["H264_DEC"]} ! {hw} ! {QUEUE} ! {pose_stage}tee name=t{i} '
                f't{i}. ! {QUEUE} ! mix.sink_{i} t{i}. ! {QUEUE} ! sel.sink_{i}'
            )
        return " ".join(parts)

    def on_stream(self, index):
        def probe_cb(pad, info):
            self.frames[index] += 1
            badge = self.hud_badges[index]
            if badge is not None:
                buf = info.get_buffer()
                if buf is not None:
                    _blit_hud_nv12(buf, badge)
            return Gst.PadProbeReturn.OK
        return probe_cb

    def size(self, index):
        tee = self.pipeline.get_by_name(f"t{index}") if self.pipeline is not None else None
        caps = tee.get_static_pad("sink").get_current_caps() if tee is not None else None
        if caps is None:
            return None
        s = caps.get_structure(0)
        return s.get_int("width")[1], s.get_int("height")[1]

    def select(self, index):
        if not 0 <= index < self.n:
            return "No such stream"
        current, wanted = self.size(self.zoom), self.size(index)
        if current and wanted and current != wanted:
            return (f"Stream {index + 1} is {wanted[0]}x{wanted[1]}; the zoom shows streams of "
                    f"{current[0]}x{current[1]} only. Make it input 1 to zoom on streams of its size.")
        self.zoom = index
        GLib.idle_add(self._select, index)
        return None

    def _select(self, index):
        if self.sel is not None:
            self.sel.set_property("active-pad", self.sel.get_static_pad(f"sink_{index}"))
            event = GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, True, 0)
            self.pipeline.get_by_name("zoom").send_event(event)
        return False

    def set_interval(self, interval):
        try:
            iv = int(interval)
        except (TypeError, ValueError):
            return "Interval must be an integer"
        if not 0 <= iv <= 1000:
            return "Interval must be in [0, 1000]"
        self.interval = iv
        GLib.idle_add(self._set_interval, iv)
        return None

    def _set_interval(self, interval):
        if self.pipeline is not None:
            for k in range(len(self.estimators)):
                elem = self.pipeline.get_by_name(f"pre{k}")
                if elem is not None:
                    elem.set_property("interval", int(interval))
        return False

    def _update_hud(self):
        if self.state not in ("starting", "playing") or self.pipeline is None:
            return False
        now = time.monotonic()
        dt = now - self._hud_last_t
        if dt <= 0:
            return True
        cur_frames = list(self.frames)
        cur_analyses = list(self.analyses)
        for i in range(self.n):
            fps = (cur_frames[i] - self._hud_last_frames[i]) / dt
            if self.inputs[i].get("estimator") is not None:
                afps = (cur_analyses[i] - self._hud_last_analyses[i]) / dt
                label = f"{fps:.1f} fps · {afps:.1f}/s"
            else:
                label = f"{fps:.1f} fps"
            sz = self.size(i)
            h = sz[1] if sz else 1080
            scale = 4 if h >= 900 else (3 if h >= 600 else 2)
            self.hud_badges[i] = _render_hud_badge(label, scale)
        self._hud_last_t = now
        self._hud_last_frames = cur_frames
        self._hud_last_analyses = cur_analyses
        return True

    def stop(self):
        self.exit.set()
        GLib.idle_add(self._stop)

    def _stop(self):
        if self.state != "error":
            self.state = "stopped"
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)
        self.loop.quit()
        return False

    def on_message(self, bus, message):
        t = message.type
        if t == Gst.MessageType.ELEMENT:
            s = message.get_structure()
            if s and s.get_name() == "pandora-poses":
                src_name = message.src.get_name()
                if src_name.startswith("post"):
                    try:
                        est_idx = int(src_name[4:])
                    except ValueError:
                        return
                    ok_s, pad_idx = s.get_uint("stream")
                    ok_c, count = s.get_uint("count")
                    if ok_s and ok_c:
                        idx = self.stream_map.get((est_idx, pad_idx))
                        if idx is not None:
                            self.analyses[idx] += 1
                            self.persons[idx] = count
        elif t == Gst.MessageType.ERROR:
            self.error = self.describe_error(message)
            self.state = "error"
            GLib.idle_add(self._stop)
        elif t == Gst.MessageType.EOS:
            GLib.idle_add(self._stop)
        elif t == Gst.MessageType.STATE_CHANGED and message.src is self.pipeline:
            if message.parse_state_changed()[1] == Gst.State.PLAYING and self.state == "starting":
                self.state = "playing"

    def describe_error(self, message):
        err, _ = message.parse_error()
        name = message.src.get_name() if message.src else "pipeline"
        for k, est in enumerate(self.estimators):
            if name in (f"pre{k}", f"inf{k}", f"post{k}"):
                name = f"{est['name']} ({est['precision']})"
        note = " (the board decodes at most 16 streams at a time)" if "Codec2" in err.message else ""
        return f"{name}: {err.message}{note}"

    def run(self, rtsp_port):
        Gst.init(None)
        server = GstRtspServer.RTSPServer()
        server.set_service(str(rtsp_port))
        self.outputs = {name: Output(server, name) for name in OUTPUTS}
        if server.attach(None) == 0:
            self.state, self.error = "error", f"RTSP port {rtsp_port} is in use"
            return
        self.pipeline = Gst.parse_launch(self.pipeline_text)
        for i, item in enumerate(self.inputs):
            loc = item["path"] if item["kind"] == "file" else item["url"]
            self.pipeline.get_by_name(f"src{i}").set_property("location", loc)
        self.sel = self.pipeline.get_by_name("sel")
        for name, output in self.outputs.items():
            self.pipeline.get_by_name(name).connect("new-sample", output.on_sample)
        for i in range(self.n):
            self.pipeline.get_by_name(f"t{i}").get_static_pad("sink").add_probe(
                Gst.PadProbeType.BUFFER, self.on_stream(i))
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_message)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            message = bus.pop_filtered(Gst.MessageType.ERROR)
            self.state, self.error = "error", self.describe_error(message) if message else "The pipeline cannot start"
            self.pipeline.set_state(Gst.State.NULL)
            return
        self._hud_last_t = time.monotonic()
        self._hud_last_frames = list(self.frames)
        self._hud_last_analyses = list(self.analyses)
        GLib.timeout_add(1000, self._update_hud)
        self.loop.run()

    def stats(self, system):
        outputs = {name: {"frames": o.frames, "bytes": o.bytes, "clients": len(o.sources)}
                   for name, o in self.outputs.items()}
        return dict(
            system, state=self.state, error=self.error, grid=self.grid, zoom=self.zoom, interval=self.interval,
            streams=[{"name": item["name"], "persons": self.persons[i], "frames": self.frames[i],
                      "analyses": self.analyses[i], "estimator": item.get("estimator")}
                     for i, item in enumerate(self.inputs)],
            estimators=[{"name": e["name"], "detector": e["detector_name"], "precision": e["precision"]}
                        for e in self.estimators],
            outputs=outputs, overview_size=list(OVERVIEW),
            pipeline=self.pipeline_text,
        )


class System:
    def __init__(self):
        self.last = self.read()

    @staticmethod
    def read():
        cores = []
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    v = [int(x) for x in line.split()[1:8]]
                    cores.append((sum(v), v[3] + v[4]))
        return cores

    def sample(self):
        now = self.read()
        loads = [round(100 * ((t1 - t0) - (i1 - i0)) / (t1 - t0)) if t1 > t0 else 0
                 for (t0, i0), (t1, i1) in zip(self.last, now)]
        self.last = now
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, value = line.split(":", 1)
                mem[key] = int(value.split()[0]) * 1024
        rss = 0
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
        return {"cpu": loads[0], "cores": loads[1:], "memory": {
            "total": mem["MemTotal"], "used": mem["MemTotal"] - mem["MemAvailable"], "worker": rss}}


def serve(worker, port):
    system = System()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, data, code=200):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urlparse(self.path).path == "/stats":
                return self._json(worker.stats(system.sample()))
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            url = urlparse(self.path)
            if url.path == "/select":
                error = worker.select(int(parse_qs(url.query).get("i", ["0"])[0]))
                return self._json({"zoom": worker.zoom, "error": error}, 409 if error else 200)
            if url.path == "/interval":
                raw = parse_qs(url.query).get("interval", [""])[0]
                error = worker.set_interval(raw)
                return self._json({"interval": worker.interval, "error": error}, 409 if error else 200)
            if url.path == "/stop":
                worker.stop()
                return self._json({"state": "stopping"})
            return self._json({"error": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def exit_with_server(worker):
    while os.read(0, 4096):
        pass
    worker.stop()
    time.sleep(5)
    os._exit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, help="control port on 127.0.0.1")
    parser.add_argument("--rtsp-port", type=int, default=8554)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--probe", nargs=2, metavar=("FILE", "OUT"))
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe(*args.probe)))
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 65536 if hard == resource.RLIM_INFINITY else min(65536, hard)
    if soft < target:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    worker = Worker(json.loads(args.config.read_text()))
    serve(worker, args.port)
    threading.Thread(target=exit_with_server, args=(worker,), daemon=True).start()
    worker.run(args.rtsp_port)
    worker.exit.wait(600 if worker.state == "error" else 1)
    sys.exit(1 if worker.state == "error" else 0)


if __name__ == "__main__":
    main()
