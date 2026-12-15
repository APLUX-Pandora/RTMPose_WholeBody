/* 04 Read whole-body poses from the v2 three-element chain in your own C code.
 *
 * Builds the straight-line pipeline of 01 without the encoder (hardware-decoded NV12 GBM feeding
 * directly into pandorartmposepreproc -> pandorartmposeinfer -> pandorartmposepost, without
 * videoconvert to RGB), and reads GstVideoRegionOfInterestMeta (ObjectDetection + PoseEstimation)
 * on every 30th frame in a pad probe.
 *   build:  gstreamer/examples/04_read_results/build.sh
 *   usage:  gstreamer/examples/04_read_results/read_results [INPUT.mp4=samples/videos/solo_dance.mp4]
 *   env:    MODEL, DETECTOR, PRECISION, BACKEND, INTERVAL, DEVICE_ID, SCORE_THRESHOLD, MAX_DETECTIONS (as in 01)
 */
#include <gst/gst.h>
#include <gst/video/video.h>
#include <glib-unix.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static GMainLoop *loop;
static GstElement *pipeline;
static guint64 frames;

static GstPadProbeReturn on_frame(GstPad *pad, GstPadProbeInfo *info, gpointer data) {
    GstBuffer *buffer = GST_PAD_PROBE_INFO_BUFFER(info);
    gpointer state = NULL;
    GstMeta *meta;
    guint count = 0, idx = 0;
    (void)pad; (void)data;
    if (++frames % 30) return GST_PAD_PROBE_OK;
    while ((meta = gst_buffer_iterate_meta_filtered(buffer, &state, GST_VIDEO_REGION_OF_INTEREST_META_API_TYPE))) ++count;
    printf("frame %" G_GUINT64_FORMAT ": %u persons\n", frames, count);
    state = NULL;
    while ((meta = gst_buffer_iterate_meta_filtered(buffer, &state, GST_VIDEO_REGION_OF_INTEREST_META_API_TYPE))) {
        GstVideoRegionOfInterestMeta *roi = (GstVideoRegionOfInterestMeta *)meta;
        GstStructure *det = gst_video_region_of_interest_meta_get_param(roi, "ObjectDetection");
        GstStructure *pose = gst_video_region_of_interest_meta_get_param(roi, "PoseEstimation");
        gdouble conf = 0.0;
        guint num_kpts = 0, vis = 0;
        float nx = 0.0f, ny = 0.0f, ns = 0.0f;
        if (det) gst_structure_get_double(det, "confidence", &conf);
        if (pose && gst_structure_get_uint(pose, "num-keypoints", &num_kpts)) {
            const GValue *kv = gst_structure_get_value(pose, "keypoints");
            const GValue *sv = gst_structure_get_value(pose, "scores");
            if (kv && sv) {
                gsize ksz = 0, ssz = 0;
                const float *kpts = (const float *)g_bytes_get_data((GBytes *)g_value_get_boxed(kv), &ksz);
                const float *sc = (const float *)g_bytes_get_data((GBytes *)g_value_get_boxed(sv), &ssz);
                if (kpts && sc && num_kpts > 0) {
                    nx = kpts[0]; ny = kpts[1]; ns = sc[0];
                    for (guint k = 0; k < num_kpts; ++k) if (sc[k] >= 0.3f) ++vis;
                }
            }
        }
        printf("  person[%u] %.0f%% box=(%u,%u %ux%u) kpts=%u/%u nose=(%.1f,%.1f s=%.2f)\n",
               idx++, conf, roi->x, roi->y, roi->w, roi->h, vis, num_kpts, nx, ny, ns);
    }
    return GST_PAD_PROBE_OK;
}

static gboolean on_message(GstBus *bus, GstMessage *message, gpointer data) {
    (void)bus; (void)data;
    if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_ERROR) {
        GError *error = NULL;
        gst_message_parse_error(message, &error, NULL);
        fprintf(stderr, "error: %s\n", error->message);
        g_clear_error(&error);
        g_main_loop_quit(loop);
    } else if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_EOS) {
        printf("end of stream after %" G_GUINT64_FORMAT " frames\n", frames);
        g_main_loop_quit(loop);
    }
    return TRUE;
}

static gboolean on_interrupt(gpointer data) {
    (void)data;
    gst_element_send_event(pipeline, gst_event_new_eos());
    return TRUE;
}

static gchar *shell(const gchar *command) {
    gchar *out = NULL;
    gint status = 0;
    gchar *argv[] = {"bash", "-c", (gchar *)command, NULL};
    if (!g_spawn_sync(NULL, argv, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, &out, NULL, &status, NULL) || status != 0) {
        fprintf(stderr, "failed: %s\n", command);
        exit(1);
    }
    return out;
}

int main(int argc, char **argv) {
    gst_init(&argc, &argv);
    const char *elems[3] = {"pandorartmposepreproc", "pandorartmposeinfer", "pandorartmposepost"};
    for (int i = 0; i < 3; ++i) {
        GstElementFactory *factory = gst_element_factory_find(elems[i]);
        if (!factory) {
            fprintf(stderr, "%s cannot be loaded; run first: source gstreamer/setup_env.sh\n", elems[i]);
            return 1;
        }
        gst_object_unref(factory);
    }
    gchar *here = g_path_get_dirname(argv[0]);
    gchar *examples = g_build_filename(here, "..", NULL);
    const char *source = argc > 1 ? argv[1] : "samples/videos/solo_dance.mp4";
    gchar *cmd = g_strdup_printf(". '%s/../basics/profile.sh'; printf '%%s ! %%s' \"$H264_DEC\" \"$HW_CAPS\"", examples);
    gchar *decoder = shell(cmd);
    g_free(cmd);
    gchar *default_model = g_build_filename(examples, "..", "..", "models", "rtmpose_s_wb270e", NULL);
    gchar *default_det = g_build_filename(examples, "..", "..", "models", "rtmdet_nano_person", NULL);
    const char *model = getenv("MODEL") ? getenv("MODEL") : default_model;
    const char *det = getenv("DETECTOR") ? getenv("DETECTOR") : default_det;
    const char *prec = getenv("PRECISION") ? getenv("PRECISION") : "w8a16";
    const char *backend = getenv("BACKEND") ? getenv("BACKEND") : "auto";
    const char *interval = getenv("INTERVAL") ? getenv("INTERVAL") : "0";
    const char *dev_id = getenv("DEVICE_ID") ? getenv("DEVICE_ID") : "0";
    const char *sthr = getenv("SCORE_THRESHOLD") ? getenv("SCORE_THRESHOLD") : "0.5";
    const char *mdet = getenv("MAX_DETECTIONS") ? getenv("MAX_DETECTIONS") : "32";

    gchar *desc = g_strdup_printf(
        "filesrc location=\"%s\" ! qtdemux ! h264parse ! %s ! queue "
        "! pandorartmposepreproc backend=%s interval=%s ! queue "
        "! pandorartmposeinfer model=\"%s\" detector=\"%s\" precision=%s device-id=%s ! queue "
        "! pandorartmposepost score-threshold=%s max-detections=%s "
        "! fakesink name=sink",
        source, decoder, backend, interval, model, det, prec, dev_id, sthr, mdet);
    g_free(decoder);
    g_free(default_model);
    g_free(default_det);
    g_free(examples);
    g_free(here);

    GError *err = NULL;
    pipeline = gst_parse_launch(desc, &err);
    g_free(desc);
    if (!pipeline) {
        fprintf(stderr, "pipeline error: %s\n", err ? err->message : "unknown");
        g_clear_error(&err);
        return 1;
    }

    GstElement *sink = gst_bin_get_by_name(GST_BIN(pipeline), "sink");
    GstPad *pad = gst_element_get_static_pad(sink, "sink");
    gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, on_frame, NULL, NULL);
    gst_object_unref(pad);
    gst_object_unref(sink);

    loop = g_main_loop_new(NULL, FALSE);
    GstBus *bus = gst_element_get_bus(pipeline);
    gst_bus_add_watch(bus, on_message, NULL);
    g_unix_signal_add(SIGINT, on_interrupt, NULL);

    if (gst_element_set_state(pipeline, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE) {
        GstMessage *msg = gst_bus_pop_filtered(bus, GST_MESSAGE_ERROR);
        if (msg) {
            GError *e = NULL;
            gst_message_parse_error(msg, &e, NULL);
            fprintf(stderr, "error: %s\n", e->message);
            g_clear_error(&e);
            gst_message_unref(msg);
        }
        gst_object_unref(bus);
        gst_element_set_state(pipeline, GST_STATE_NULL);
        gst_object_unref(pipeline);
        g_main_loop_unref(loop);
        return 1;
    }

    g_main_loop_run(loop);
    gst_object_unref(bus);
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(pipeline);
    g_main_loop_unref(loop);
    return 0;
}
