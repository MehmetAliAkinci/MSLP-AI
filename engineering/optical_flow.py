"""Directional background evidence from successive K2 YUV420 preview frames."""
from dataclasses import dataclass
import math

WIDTH, HEIGHT = 320, 240


@dataclass(frozen=True)
class Flow:
    direction: int | None
    quality: str
    reason: str
    dx_px: float | None = None
    dy_px: float | None = None
    tracked: int = 0
    inliers: int = 0
    tiles: int = 0


def orientation_candidate(pairs):
    """Suggest a sign from separate known turns. Never activate a mapping automatically."""
    counts = {-1: 0, 1: 0}
    signs = set()
    for reference, flow in pairs:
        if type(reference) is not int or reference not in counts:
            raise ValueError("Expected a known +1 or -1 body turn")
        if flow.reason not in ("unverified_orientation", "horizontal_flow"):
            continue
        if flow.dx_px is None or not math.isfinite(flow.dx_px) or abs(flow.dx_px) < 1.5:
            continue
        counts[reference] += 1
        signs.add(reference if flow.dx_px > 0 else -reference)
    if min(counts.values()) < 3 or len(signs) != 1:
        return None
    return signs.pop()


def measure(previous, current, dt_s, *, rightward_yaw_sign=None):
    """Positive sign means a rightward background shift accompanies positive body yaw.

    Leave the sign unset until mounting is checked. dx is image displacement, not angular speed.
    """
    if rightward_yaw_sign is not None and (type(rightward_yaw_sign) is not int or rightward_yaw_sign not in (-1, 1)):
        raise ValueError("rightward_yaw_sign must be -1, +1 or None")
    if not math.isfinite(dt_s) or not .04 <= dt_s <= .5:
        return Flow(None, "unavailable", "frame_interval")
    if any(not isinstance(raw, (bytes, bytearray)) or len(raw) != WIDTH * HEIGHT * 3 // 2
           for raw in (previous, current)):
        return Flow(None, "unavailable", "incomplete_frame")
    try:
        import cv2 as cv
        import numpy as np
    except (ImportError, OSError):
        return Flow(None, "unavailable", "opencv_missing")

    a, b = [np.frombuffer(raw, np.uint8, WIDTH * HEIGHT).reshape(HEIGHT, WIDTH)
            for raw in (previous, current)]
    if any(not 15 <= image.mean() <= 240 or image.std() < 8 for image in (a, b)):
        return Flow(None, "poor", "lighting")
    points = cv.goodFeaturesToTrack(a, maxCorners=180, qualityLevel=.015, minDistance=9, blockSize=5)
    if points is None or len(points) < 16:
        return Flow(None, "poor", "few_corners")
    params = dict(winSize=(21, 21), maxLevel=3)
    moved, ok, _ = cv.calcOpticalFlowPyrLK(a, b, points, None, **params)
    returned, back, _ = cv.calcOpticalFlowPyrLK(b, a, moved, None, **params)
    src, dst = points[:, 0], moved[:, 0]
    valid = ((ok[:, 0] == 1) & (back[:, 0] == 1)
             & (np.linalg.norm(returned[:, 0] - src, axis=1) <= 1.0)
             & (dst[:, 0] >= 0) & (dst[:, 0] < WIDTH)
             & (dst[:, 1] >= 0) & (dst[:, 1] < HEIGHT))
    src, dst = src[valid], dst[valid]
    if len(src) < max(16, .4 * len(points)):
        return Flow(None, "poor", "tracking_loss", tracked=len(src))
    transform, mask = cv.estimateAffinePartial2D(src, dst, method=cv.RANSAC,
                                                  ransacReprojThreshold=2., maxIters=500)
    if transform is None or mask is None:
        return Flow(None, "poor", "no_consensus", tracked=len(src))
    good = mask.ravel().astype(bool)
    xy = src[good]
    tiles = len(set((int(x // 80), int(y // 60)) for x, y in xy))
    shift = dst[good] - xy
    dx, dy = map(float, np.median(shift, axis=0))
    metrics = (dx, dy, len(src), len(xy), tiles)
    if len(xy) < max(15, .65 * len(src)) or tiles < 8:
        return Flow(None, "poor", "limited_background", *metrics)
    if abs(transform[0, 0] - 1) > .04 or abs(transform[1, 0]) > .04:
        return Flow(None, "poor", "scale_or_roll", *metrics)
    if np.percentile(np.linalg.norm(shift, axis=1), 80) < .8:
        if rightward_yaw_sign is None:
            return Flow(None, "unavailable", "unverified_orientation", *metrics)
        return Flow(0, "good", "stationary_background", *metrics)
    if abs(dx) < 1.5 or abs(dx) < 1.5 * abs(dy) or np.mean(shift[:, 0] * dx > 0) < .8:
        return Flow(None, "poor", "ambiguous_direction", *metrics)
    if rightward_yaw_sign is None:
        return Flow(None, "unavailable", "unverified_orientation", *metrics)
    return Flow(rightward_yaw_sign * (1 if dx > 0 else -1), "good", "horizontal_flow", *metrics)
