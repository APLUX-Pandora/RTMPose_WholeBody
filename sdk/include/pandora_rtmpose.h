#ifndef PANDORA_RTMPOSE_H
#define PANDORA_RTMPOSE_H

#include <stddef.h>
#include <stdint.h>

#include "pandora_runtime.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PRTM_API __attribute__((visibility("default")))
#define PRTM_VERSION "1.1.0"

/* Largest number of items in one native NPU batch call. */
#define PRTM_MAX_BATCH 32u

typedef struct prtm_model prtm_model_t;
typedef struct prtm_detector prtm_detector_t;

enum {
    PRTM_OK = 0,
    PRTM_INVALID_ARGUMENT = -1,
    PRTM_MODEL_ERROR = -2,
    PRTM_BACKEND_ERROR = -3,
    PRTM_STATE_ERROR = -4,
    PRTM_INTERNAL_ERROR = -5
};

typedef enum {
    PRTM_FORMAT_RGB = 0,  /* packed uint8 R,G,B */
    PRTM_FORMAT_BGR = 1,  /* packed uint8 B,G,R */
    PRTM_FORMAT_NV12 = 2  /* semi-planar Y (data, stride) + interleaved UV (uv, uv_stride) */
} prtm_format_t;

typedef enum {
    PRTM_COLOR_BT601 = 0, /* limited-range BT.601 (SD) */
    PRTM_COLOR_BT709 = 1  /* limited-range BT.709 (HD/FHD) */
} prtm_color_t;

/* Borrowed image buffer.
 * - RGB/BGR: stride is in bytes and >= width * 3; uv, uv_stride, color are ignored.
 * - NV12: width and height must be even; data is the Y plane with stride >= width;
 *   uv is the interleaved UV plane (NULL means data + stride * height) with uv_stride
 *   (0 means stride; otherwise >= width). */
typedef struct {
    prtm_format_t format;
    uint32_t width;
    uint32_t height;
    const uint8_t *data;
    uint32_t stride;
    const uint8_t *uv;
    uint32_t uv_stride;
    prtm_color_t color;
} prtm_image_t;

/* Bounding box [x1, y1, x2, y2] in source-image pixels. */
typedef struct {
    float x1;
    float y1;
    float x2;
    float y2;
} prtm_bbox_t;

/* Caller-owned output buffer for one person's keypoints. */
typedef struct {
    float *keypoints;     /* capacity >= num_keypoints * 2 floats: (x, y) in source pixels */
    float *scores;        /* capacity >= num_keypoints floats */
    uint32_t capacity;    /* number of keypoints caller allocated */
    uint32_t num_keypoints;
} prtm_pose_t;

typedef struct {
    uint32_t input_width;
    uint32_t input_height;
    uint32_t num_keypoints;
    float simcc_split_ratio;
    const char *name;
    const char *precision;
    const char *target;
} prtm_model_info_t;

/* One detected person bounding box in source-image pixels. */
typedef struct {
    float x1;
    float y1;
    float x2;
    float y2;
    float score;
} prtm_det_box_t;

/* Caller-owned detection output list for one image. */
typedef struct {
    prtm_det_box_t *boxes;
    uint32_t capacity;
    uint32_t count;
} prtm_det_list_t;

typedef struct {
    uint32_t input_width;
    uint32_t input_height;
    float default_score_threshold;
    float default_iou_threshold;
    const char *name;
    const char *precision;
    const char *target;
} prtm_detector_info_t;

PRTM_API const char *prtm_version(void);
PRTM_API const char *prtm_last_error(void);
/* Thread-local: milliseconds of NPU execution (QNN graphExecute) in the caller's last successful
 * pose or detector inference call (excluding pre- and post-processing). */
PRTM_API double prtm_last_inference_ms(void);

/* Pose estimator lifecycle & inference. */
PRTM_API int prtm_open(const char *model_dir, const char *precision,
                       const pandora_runtime_t *runtime, prtm_model_t **out);
PRTM_API int prtm_model_info(const prtm_model_t *model, prtm_model_info_t *info);
PRTM_API const char *prtm_keypoint_name(const prtm_model_t *model, uint32_t index);
PRTM_API int prtm_estimate(prtm_model_t *model, const prtm_image_t *image, const prtm_bbox_t *bbox,
                           prtm_pose_t *out);
PRTM_API int prtm_estimate_batch(prtm_model_t *model, const prtm_image_t *images, const prtm_bbox_t *bboxes,
                                 size_t count, prtm_pose_t *out);
PRTM_API int prtm_close(prtm_model_t *model);

/* Companion single-class person detector (RTMDet) lifecycle & batch inference. */
PRTM_API int prtm_detector_open(const char *model_dir, const char *precision,
                                const pandora_runtime_t *runtime, prtm_detector_t **out);
PRTM_API int prtm_detector_info(const prtm_detector_t *detector, prtm_detector_info_t *info);
PRTM_API int prtm_detector_detect_batch(prtm_detector_t *detector, const prtm_image_t *images, size_t count,
                                        float score_threshold, float iou_threshold, uint32_t max_detections,
                                        prtm_det_list_t *out);
PRTM_API int prtm_detector_close(prtm_detector_t *detector);

/* Low-level tensor/spec interfaces used by split GStreamer preproc/infer/post elements. */
typedef enum {
    PRTM_DTYPE_U8 = 0,
    PRTM_DTYPE_U16 = 1,
    PRTM_DTYPE_F32 = 2
} prtm_dtype_t;

typedef struct {
    uint32_t width;
    uint32_t height;
    uint32_t channels;
    prtm_dtype_t dtype;
    float scale;
    int32_t offset;
    float mean[3];
    float std_dev[3];
    uint8_t to_rgb;
    uint8_t pad_value;
    size_t tensor_bytes;
} prtm_input_spec_t;

typedef struct {
    uint32_t num_keypoints;
    uint32_t simcc_x_dim;
    uint32_t simcc_y_dim;
    float simcc_split_ratio;
    float bbox_padding;
    uint32_t input_width;
    uint32_t input_height;
    prtm_dtype_t x_dtype;
    float x_scale;
    int32_t x_offset;
    size_t x_bytes;
    prtm_dtype_t y_dtype;
    float y_scale;
    int32_t y_offset;
    size_t y_bytes;
} prtm_pose_output_spec_t;

typedef struct {
    float cx;
    float cy;
    float sw;
    float sh;
} prtm_affine_meta_t;

PRTM_API int prtm_detector_input_spec(const prtm_detector_t *detector, prtm_input_spec_t *out);
PRTM_API int prtm_detector_detect_tensors_batch(
    prtm_detector_t *detector, const void *input_tensors, size_t count,
    const uint32_t *src_widths, const uint32_t *src_heights,
    float score_threshold, float iou_threshold, uint32_t max_detections,
    prtm_det_list_t *out);
PRTM_API int prtm_model_input_spec(const prtm_model_t *model, prtm_input_spec_t *out);
PRTM_API int prtm_model_output_spec(const prtm_model_t *model, prtm_pose_output_spec_t *out);
PRTM_API int prtm_estimate_raw_batch(
    prtm_model_t *model, const prtm_image_t *images, const prtm_bbox_t *bboxes,
    size_t count, void *out_simcc_x, void *out_simcc_y, prtm_affine_meta_t *out_metas);
PRTM_API int prtm_estimate_tensors_raw_batch(
    prtm_model_t *model, const void *input_tensors, size_t count,
    void *out_simcc_x, void *out_simcc_y);
PRTM_API int prtm_decode_simcc(
    const void *simcc_x, const void *simcc_y, const prtm_pose_output_spec_t *spec,
    const prtm_affine_meta_t *meta, prtm_pose_t *out);

#ifdef __cplusplus
}
#endif

#endif /* PANDORA_RTMPOSE_H */
