"""Locate complete HOME tiles and detect rows partially hidden by the user picker."""

import cv2
import numpy as np

_WIDTH, _HEIGHT = 1280, 720


def _edges(strip: np.ndarray) -> np.ndarray:
    """Find vertical lines spanning the strip, discounting textured regions."""
    delta = cv2.absdiff(strip[:, :-3], strip[:, 3:])
    if delta.ndim == 3:
        delta = delta.max(axis=2)
    contrast = np.clip((delta.astype(np.float32) - 8) / 40, 0, 1)
    line = np.pad(contrast.mean(axis=0), (2, 1))
    local = cv2.GaussianBlur(line[None], (23, 1), 4.5)[0]
    peaks = np.maximum(line - local, 0)
    # Rounding a scaled icon pitch to integer pixels can move an edge by one.
    return np.maximum(peaks, 0.87 * np.maximum(np.roll(peaks, 1), np.roll(peaks, -1)))


def _fit_row(vertical, side):
    pitch = side * 270 / 256
    # Test all horizontal offsets, omitting clipped icons on either side.
    starts = np.arange(1, round(pitch) + 1)[:, None] + np.rint(np.arange(6) * pitch).astype(int)
    full = starts + side < _WIDTH
    pairs = vertical[:-side] + vertical[side:]
    scores = np.where(full, pairs[starts.clip(max=len(pairs) - 1)], 0)
    best = scores.sum(axis=1).argmax()
    return starts[best, full[best]], scores[best, full[best]]


def _widescreen(frame):
    return (
        isinstance(frame, np.ndarray)
        and frame.ndim == 3
        and frame.shape[2] == 3
        and frame.dtype == np.uint8
        and frame.shape[0] >= 180
        and abs(frame.shape[1] / frame.shape[0] - 16 / 9) <= 0.08
    )


def covered_row(frame: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Visible strips above a user picker. Never use them as complete tiles.

    At 720p the panel starts near row 300, just below the top third of a
    HOME icon. Require both a flat panel and a regularly spaced row of edges.
    This is only used for manual enrolment, never as evidence of a launch.
    """
    if not _widescreen(frame):
        return []
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (_WIDTH, _HEIGHT), interpolation=cv2.INTER_LINEAR)
    central = gray[:, 155:1125]
    # Select the upper and lower edges by contrast even when the display dims.
    jumps = cv2.absdiff(central[2:], central[:-2]).mean(axis=1)
    top = int(np.argmax(jumps[193:229])) + 194
    panel = int(np.argmax(jumps[294:315])) + 295
    side = round((360 - top) * 256 / 159)
    if (
        not 208 <= side <= 265
        or abs(panel - (360 - side * 60 / 256)) > 4
        or min(jumps[top - 1], jumps[panel - 1]) < 5
        or central[panel + 17 : panel + 30].std() > 4
        or central[panel + 68 : panel + 87].std() > 5
    ):
        return []
    band = gray[top + 6 : panel - 4]
    if band.std() < 6:
        return []
    contrast = cv2.normalize(band, None, 0, 255, cv2.NORM_MINMAX)
    edges = _edges(contrast)
    # One scanline of rounding at the top can change the inferred pitch.
    side, (starts, scores) = max(
        ((s, _fit_row(edges, s)) for s in range(side - 3, side + 4)),
        key=lambda result: result[1][1].sum(),
    )
    # Stop short of the opaque panel and any profile information below.
    boxes = [
        (int(x) / _WIDTH, top / _HEIGHT, side / _WIDTH, side * 0.35 / _HEIGHT)
        for x, strength in zip(starts, scores)
        if strength > 0.38
    ]
    return boxes if len(boxes) >= 2 else []


def detect_tiles(frame: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Return normalised (x, y, width, height) boxes, left to right.

    Geometry is a suggestion, never proof of a launch. A single tile without
    a second one to corroborate its size and pitch is left to manual cropping.
    """
    if not _widescreen(frame):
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
        ys = round(360 - 159 * side / 256) + np.arange(-14, 15)
        rows = horizontal[ys] + horizontal[ys + side]
        top = ys[rows.argmax()]
        if min(horizontal[top], horizontal[top + side]) < 0.05:
            continue
        starts, strengths = _fit_row(vertical, side)
        score = strengths.sum() + 2 * rows.max()
        if score > best:
            best = score
            winner = (side, int(top), starts.tolist())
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
