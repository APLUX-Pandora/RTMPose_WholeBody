# SPDX-License-Identifier: Apache-2.0
"""Pillow helper for drawing 133-keypoint COCO-WholeBody skeletons and person boxes."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageOps
from pandora_rtmpose_wholebody import Poses

# Standard COCO-17 body limbs
BODY_LINKS = (
    (0, 1), (0, 2), (1, 3), (2, 4),
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12),
    (11, 13), (13, 15), (12, 14), (14, 16),
)

# Foot links (ankle -> big_toe / small_toe / heel)
FOOT_LINKS = (
    (15, 17), (15, 18), (15, 19),
    (16, 20), (16, 21), (16, 22),
)

def _hand_links(offset: int) -> tuple[tuple[int, int], ...]:
    links = []
    for finger in range(5):
        base = offset + 1 + finger * 4
        links.append((offset, base))
        links.append((base, base + 1))
        links.append((base + 1, base + 2))
        links.append((base + 2, base + 3))
    return tuple(links)

LEFT_HAND_LINKS = _hand_links(91)
RIGHT_HAND_LINKS = _hand_links(112)


def draw_poses(
    image_path: str | Path,
    poses: Poses,
    output_path: str | Path,
    *,
    score_threshold: float = 0.3,
) -> Path:
    """Draw person boxes and 133-keypoint wholebody skeletons onto a copy of image_path."""
    with Image.open(image_path) as im:
        canvas = ImageOps.exif_transpose(im).convert("RGB").copy()
    draw = ImageDraw.Draw(canvas)
    w, h = canvas.size
    line_w = max(2, min(w, h) // 450)
    r_body = max(3, min(w, h) // 350)
    r_fine = max(2, r_body - 1)

    for pose in poses:
        x1, y1, x2, y2 = pose.box
        draw.rectangle([x1, y1, x2, y2], outline=(0, 220, 120), width=line_w)
        kpts = pose.keypoints
        sc = pose.scores

        def draw_links(links, color, width):
            for a, b in links:
                if sc[a] >= score_threshold and sc[b] >= score_threshold:
                    draw.line(
                        [(float(kpts[a, 0]), float(kpts[a, 1])), (float(kpts[b, 0]), float(kpts[b, 1]))],
                        fill=color,
                        width=width,
                    )

        draw_links(BODY_LINKS, (255, 200, 0), line_w)
        draw_links(FOOT_LINKS, (0, 200, 255), line_w)
        draw_links(LEFT_HAND_LINKS, (255, 80, 160), max(1, line_w - 1))
        draw_links(RIGHT_HAND_LINKS, (80, 180, 255), max(1, line_w - 1))

        for i in range(len(pose)):
            if sc[i] < score_threshold:
                continue
            x, y = float(kpts[i, 0]), float(kpts[i, 1])
            if i < 23:
                r, col = r_body, (255, 60, 60)
            elif i < 91:
                r, col = max(1, r_fine - 1), (255, 255, 255)
            else:
                r, col = r_fine, (120, 255, 120)
            draw.ellipse([x - r, y - r, x + r, y + r], fill=col)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=92)
    return out
