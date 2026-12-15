/* SPDX-License-Identifier: Apache-2.0
 * Upstream ROI example: attach external person boxes as GstVideoRegionOfInterestMeta
 * on a pad probe and feed them into pose-only pandorartmposepreproc -> pandorartmposeinfer
 * (no `detector=` property) -> pandorartmposepost.
 *
 * Usage:
 *   ./inject_boxes <input.mp4> <pose_model_dir> <precision> [x1,y1,x2,y2 ...]
 */
#include <gst/gst.h>
#include <gst/video/video.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_BOXES 32

typedef struct {
    guint x, y, w, h;
} BoxRect;

typedef struct {
    BoxRect boxes[MAX_BOXES];
    int count;
} ProbeCtx;

static GstPadProbeReturn on_buffer(GstPad *pad, GstPadProbeInfo *info, gpointer user_data) {
    (void)pad;
    ProbeCtx *ctx = (ProbeCtx *)user_data;
    GstBuffer *buf = gst_pad_probe_info_get_buffer(info);
    if (!buf || ctx->count <= 0) return GST_PAD_PROBE_OK;

    buf = gst_buffer_make_writable(buf);
    GST_PAD_PROBE_INFO_DATA(info) = buf;

    for (int i = 0; i < ctx->count; ++i) {
        GstVideoRegionOfInterestMeta *roi = gst_buffer_add_video_region_of_interest_meta(
            buf, "person", ctx->boxes[i].x, ctx->boxes[i].y, ctx->boxes[i].w, ctx->boxes[i].h);
        GstStructure *det_s = gst_structure_new(
            "ObjectDetection",
            "label", G_TYPE_STRING, "person",
            "confidence", G_TYPE_DOUBLE, 99.0,
            "class-id", G_TYPE_INT, 0,
            NULL);
        gst_video_region_of_interest_meta_add_param(roi, det_s);
    }
    return GST_PAD_PROBE_OK;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <input.mp4> <pose_model_dir> <precision> [x1,y1,x2,y2 ...]\n", argv[0]);
        return 1;
    }
    const char *input_mp4 = argv[1];
    const char *model_dir = argv[2];
    const char *precision = argv[3];

    ProbeCtx ctx;
    memset(&ctx, 0, sizeof(ctx));
    if (argc > 4) {
        for (int i = 4; i < argc && ctx.count < MAX_BOXES; ++i) {
            double x1 = 0, y1 = 0, x2 = 0, y2 = 0;
            if (sscanf(argv[i], "%lf,%lf,%lf,%lf", &x1, &y1, &x2, &y2) == 4 && x2 > x1 && y2 > y1) {
                ctx.boxes[ctx.count].x = (guint)(x1 > 0 ? x1 : 0);
                ctx.boxes[ctx.count].y = (guint)(y1 > 0 ? y1 : 0);
                ctx.boxes[ctx.count].w = (guint)(x2 - x1);
                ctx.boxes[ctx.count].h = (guint)(y2 - y1);
                ctx.count++;
            }
        }
    } else {
        /* Default person box on 1280x720 samples/videos/solo_dance.mp4 */
        ctx.boxes[0] = (BoxRect){420, 60, 440, 620};
        ctx.count = 1;
    }

    gst_init(&argc, &argv);

    const char *env_dec = getenv("H264_DEC");
    const char *env_caps = getenv("HW_CAPS");
    gchar *decoder = NULL;
    if (env_dec && *env_dec && env_caps && *env_caps) {
        decoder = g_strdup_printf("%s ! %s", env_dec, env_caps);
    } else {
        gchar *here = g_path_get_dirname(argv[0]);
        gchar *profile = g_build_filename(here, "..", "..", "basics", "profile.sh", NULL);
        gchar *cmd = g_strdup_printf("bash -c '. \"%s\"; printf \"%%s ! %%s\" \"$H264_DEC\" \"$HW_CAPS\"'", profile);
        gchar *out = NULL;
        gint status = 0;
        if (g_spawn_command_line_sync(cmd, &out, NULL, &status, NULL) && status == 0 && out && *out) {
            decoder = g_strstrip(out);
        } else {
            g_free(out);
        }
        g_free(cmd);
        g_free(profile);
        g_free(here);
    }
    if (!decoder || !*decoder) {
        fprintf(stderr, "Failed to resolve decoder from basics/profile.sh; set H264_DEC and HW_CAPS or run from examples/06_upstream_roi.\n");
        g_free(decoder);
        return 1;
    }

    char desc[2048];
    snprintf(desc, sizeof(desc),
             "filesrc location=\"%s\" ! qtdemux ! h264parse ! %s ! "
             "identity name=inject ! queue ! "
             "pandorartmposepreproc ! queue ! "
             "pandorartmposeinfer model=\"%s\" precision=\"%s\" ! queue ! "
             "pandorartmposepost post-messages=true ! "
             "pandoraoverlay draw-boxes=false ! fakesink sync=false",
             input_mp4, decoder, model_dir, precision);
    g_free(decoder);

    GError *err = NULL;
    GstElement *pipeline = gst_parse_launch(desc, &err);
    if (!pipeline || err) {
        fprintf(stderr, "Failed to build pipeline: %s\n", err ? err->message : "unknown");
        if (err) g_error_free(err);
        return 1;
    }

    GstElement *inject = gst_bin_get_by_name(GST_BIN(pipeline), "inject");
    GstPad *src_pad = gst_element_get_static_pad(inject, "src");
    gst_pad_add_probe(src_pad, GST_PAD_PROBE_TYPE_BUFFER, on_buffer, &ctx, NULL);
    gst_object_unref(src_pad);
    gst_object_unref(inject);

    GstBus *bus = gst_element_get_bus(pipeline);
    gst_element_set_state(pipeline, GST_STATE_PLAYING);

    int msg_count = 0;
    guint last_persons = 0;
    gdouble last_det_ms = -1.0;
    gdouble last_pose_ms = -1.0;
    int exit_code = 0;

    for (;;) {
        GstMessage *msg = gst_bus_timed_pop_filtered(
            bus, GST_CLOCK_TIME_NONE,
            (GstMessageType)(GST_MESSAGE_ERROR | GST_MESSAGE_EOS | GST_MESSAGE_ELEMENT));
        if (!msg) break;
        if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_ELEMENT) {
            const GstStructure *st = gst_message_get_structure(msg);
            if (st && gst_structure_has_name(st, "pandora-poses")) {
                gst_structure_get_uint(st, "count", &last_persons);
                gst_structure_get_double(st, "det-ms", &last_det_ms);
                gst_structure_get_double(st, "pose-ms", &last_pose_ms);
                msg_count++;
            }
        } else if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_ERROR) {
            GError *e = NULL;
            gchar *dbg = NULL;
            gst_message_parse_error(msg, &e, &dbg);
            fprintf(stderr, "Pipeline error: %s (%s)\n", e ? e->message : "unknown", dbg ? dbg : "");
            if (e) g_error_free(e);
            g_free(dbg);
            exit_code = 1;
            gst_message_unref(msg);
            break;
        } else if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_EOS) {
            gst_message_unref(msg);
            break;
        }
        gst_message_unref(msg);
    }

    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(bus);
    gst_object_unref(pipeline);

    if (exit_code != 0) return exit_code;
    printf("Pose-only pandorartmposepreproc/infer/post (upstream %d ROI boxes): %d frames analyzed | last: count=%u, det-ms=%.3f, pose-ms=%.3f\n",
           ctx.count, msg_count, last_persons, last_det_ms, last_pose_ms);
    if (msg_count == 0 || last_det_ms != 0.0 || last_persons != (guint)ctx.count) {
        fprintf(stderr, "Unexpected result: msg_count=%d det-ms=%.3f count=%u expected=%d\n",
                msg_count, last_det_ms, last_persons, ctx.count);
        return 1;
    }
    return 0;
}
