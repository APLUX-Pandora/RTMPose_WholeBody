/* End-to-end C99 example: load companion RTMDet person detector + RTMPose WholeBody sharing one Runtime. */
#include "pandora_rtmpose.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    const char *pose_dir = (argc > 1) ? argv[1] : "models/rtmpose_s_wb270e";
    const char *det_dir = (argc > 2) ? argv[2] : "models/rtmdet_nano_person";

    pandora_runtime_t *runtime = NULL;
    if (pandora_runtime_create(NULL, &runtime) != PANDORA_RUNTIME_OK) {
        fprintf(stderr, "pandora_runtime_create failed: %s\n", pandora_runtime_last_error());
        return 1;
    }

    prtm_detector_t *det = NULL;
    prtm_model_t *pose = NULL;
    if (prtm_detector_open(det_dir, NULL, runtime, &det) != PRTM_OK) {
        fprintf(stderr, "prtm_detector_open failed: %s\n", prtm_last_error());
        pandora_runtime_destroy(&runtime);
        return 1;
    }
    if (prtm_open(pose_dir, NULL, runtime, &pose) != PRTM_OK) {
        fprintf(stderr, "prtm_open failed: %s\n", prtm_last_error());
        prtm_detector_close(det);
        pandora_runtime_destroy(&runtime);
        return 1;
    }

    prtm_detector_info_t dinfo;
    prtm_model_info_t pinfo;
    prtm_detector_info(det, &dinfo);
    prtm_model_info(pose, &pinfo);
    printf("Loaded %s (%s) + %s (%s, %u keypoints)\n",
           dinfo.name, dinfo.precision, pinfo.name, pinfo.precision, pinfo.num_keypoints);

    const uint32_t w = 640, h = 480;
    uint8_t *rgb = (uint8_t *)calloc((size_t)w * h * 3u, 1u);
    prtm_det_box_t boxes[32];
    prtm_image_t img = {PRTM_FORMAT_RGB, w, h, rgb, w * 3u, NULL, 0u, PRTM_COLOR_BT601};
    prtm_det_list_t dlist = {boxes, 32u, 0u};

    if (prtm_detector_detect_batch(det, &img, 1u, dinfo.default_score_threshold,
                                   dinfo.default_iou_threshold, 32u, &dlist) != PRTM_OK) {
        fprintf(stderr, "prtm_detector_detect_batch failed: %s\n", prtm_last_error());
        free(rgb);
        prtm_close(pose);
        prtm_detector_close(det);
        pandora_runtime_destroy(&runtime);
        return 1;
    }
    printf("Detector ran in %.3f ms -> %u persons detected on blank frame\n",
           prtm_last_inference_ms(), dlist.count);

    float *kpts = (float *)malloc((size_t)pinfo.num_keypoints * 2u * sizeof(float));
    float *scores = (float *)malloc((size_t)pinfo.num_keypoints * sizeof(float));
    prtm_pose_t pout = {kpts, scores, pinfo.num_keypoints, 0u};
    if (prtm_estimate(pose, &img, NULL, &pout) != PRTM_OK) {
        fprintf(stderr, "prtm_estimate failed: %s\n", prtm_last_error());
    } else {
        printf("Pose ran in %.3f ms (%u keypoints, kp[0]=%s)\n",
               prtm_last_inference_ms(), pout.num_keypoints, prtm_keypoint_name(pose, 0));
    }

    free(rgb);
    free(kpts);
    free(scores);
    prtm_close(pose);
    prtm_detector_close(det);
    pandora_runtime_destroy(&runtime);
    return 0;
}
