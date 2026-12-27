"""Locate complete tiles in a single Switch 2 HOME row for manual enrolment."""

import cv2
import numpy as np

_WIDTH, _HEIGHT = 1280, 720


def _edges(strip: np.ndarray) -> np.ndarray:
    """Find vertical lines spanning the strip, discounting textured regions."""
    delta = cv2.absdiff(strip[:, :-3], strip[:, 3:]).max(axis=2)
    contrast = np.clip((delta.astype(np.float32) - 8) / 40, 0, 1)
    line = np.pad(contrast.mean(axis=0), (2, 1))
    local = cv2.GaussianBlur(line[None], (23, 1), 4.5)[0]
    peaks = np.maximum(line - local, 0)
    # Rounding a scaled icon pitch to integer pixels can move an edge by one.
    return np.maximum(peaks, 0.87 * np.maximum(np.roll(peaks, 1), np.roll(peaks, -1)))


def detect_tiles(frame: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Return normalised (x, y, width, height) boxes, left to right.

    Use only on a user-selected HOME screenshot. Geometry is a suggestion,
    never proof that a game is highlighted or running. A single tile without
    a second one to corroborate its size and pitch is left to manual cropping.
    """
    if (
        not isinstance(frame, np.ndarray)
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
        or frame.shape[0] < 180
        or abs(frame.shape[1] / frame.shape[0] - 16 / 9) > 0.08
    ):
        return []
    mode = cv2.INTER_AREA if frame.shape[1] > _WIDTH else cv2.INTER_LINEAR
    image = cv2.resize(frame, (_WIDTH, _HEIGHT), interpolation=mode)
    vertical = _edges(image[245:419])
    horizontal = _edges(image[:, 72:1208].transpose(1, 0, 2))

    # At 720p the side is 256, the pitch is 270 and the top is 159 px
    # above centre. Fit scale and horizontal scroll without assuming that a
    # selected outline leaves a visible background gap between two icons.
    best = 0.0
    winner = None
    for side in range(208, 265):
        pitch = side * 270 / 256
        ys = round(360 - 159 * side / 256) + np.arange(-14, 15)
        rows = horizontal[ys] + horizontal[ys + side]
        top = ys[rows.argmax()]
        if min(horizontal[top], horizontal[top + side]) < 0.05:
            continue
        # Each row of starts tests one possible grid offset. Ignore partial
        # tiles at both ends, including a previous tile scrolled off screen.
        starts = np.arange(1, round(pitch) + 1)[:, None] + np.rint(np.arange(6) * pitch).astype(int)
        full = starts + side < _WIDTH
        pairs = vertical[:-side] + vertical[side:]
        strengths = np.where(full, pairs[starts.clip(max=len(pairs) - 1)], 0).sum(axis=1)
        offset = strengths.argmax()
        score = strengths[offset] + 2 * rows.max()
        if score > best:
            best = score
            winner = (side, int(top), starts[offset, full[offset]].tolist())
    if winner is None:
        return []

    side, y, starts = winner
    boxes = []
    for x in starts:
        # Check each tile separately. Aligned but empty slots are common.
        across = _edges(image[:, x + 5 : x + side - 5].transpose(1, 0, 2))
        sides = (vertical[x], vertical[x + side], across[y], across[y + side])
        if sum(p > 0.10 for p in sides) < 3 or sum(sides) < 0.5:
            continue
        core = image[y + 8 : y + side - 8, x + 8 : x + side - 8]
        mean, std = cv2.meanStdDev(core)
        if std.max() < 5 and np.ptp(mean) < 18:
            continue
        boxes.append((x / _WIDTH, y / _HEIGHT, side / _WIDTH, side / _HEIGHT))
    return boxes if len(boxes) >= 2 else []
