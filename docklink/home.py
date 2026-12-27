"""HOME icon fingerprints and the running indicator. No device or network access."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .grid import detect_tiles
from .prints import PRINTS

if TYPE_CHECKING:
    from .vision import Template


def region(frame, rect):
    x, y, w, h = rect
    height, width = frame.shape[:2]
    return frame[
        round(y * height) : round((y + h) * height),
        round(x * width) : round((x + w) * width),
    ]


def fingerprint(icon: np.ndarray) -> int:
    """Horizontal and vertical colour comparisons. Exclude overlays at the bottom."""
    crop = region(icon, (0.05, 0.06, 0.9, 0.60))
    cells = cv2.resize(crop, (13, 9), interpolation=cv2.INTER_AREA)
    bits = np.concatenate(
        [(cells[:-1, :-1] > other).ravel() for other in (cells[:-1, 1:], cells[1:, :-1])]
    )
    return int.from_bytes(np.packbits(bits).tobytes())


def _nearest(icon, signatures):
    if not signatures or min(icon.shape[:2]) < 24:
        return None
    if cv2.meanStdDev(region(icon, (0.05, 0.06, 0.9, 0.60)))[1].max() < 8:
        return None
    query = fingerprint(icon)
    scores = sorted(
        (min((query ^ sample).bit_count() for sample in samples), name)
        for name, samples in signatures.items()
        if samples
    )
    if not scores or scores[0][0] > 115 or (len(scores) > 1 and scores[1][0] - scores[0][0] < 32):
        return None
    return scores[0]


def suggest(icon, signatures: dict[str, tuple[int, ...]]) -> str | None:
    """Suggest a label for review during registration."""
    best = _nearest(icon, signatures)
    return best[1] if best else None


@dataclass(frozen=True)
class PresetHit:
    game_id: str
    threshold: float = 0.84


def find_badge(frame, tile):
    """Suggest a centred, high-contrast text strip for the user to confirm."""
    icon = region(frame, tile)
    if min(icon.shape[:2]) < 80:
        return None
    gray = cv2.cvtColor(cv2.resize(icon, (240, 240)), cv2.COLOR_BGR2GRAY)
    for bg, fg in ((gray < 38, gray > 165), (gray > 218, gray < 85)):
        # The centre of the pill has two solid margins around bright/dark text.
        bar = bg[:, 61:179].mean(axis=1)
        text = fg[:, 64:176].sum(axis=1)
        for mid in range(203, 218):
            if (
                np.min(bar[mid - 16 : mid - 12]) > 0.94
                and np.min(bar[mid + 12 : mid + 16]) > 0.94
                and np.min(bar[mid - 11 : mid + 11]) > 0.22
                and np.mean(bar[mid - 11 : mid + 11]) > 0.45
                and np.count_nonzero(text[mid - 11 : mid + 11] >= 6) >= 10
                and np.max(text[mid - 11 : mid + 11]) >= 18
                and np.min(bar[mid - 30 : mid - 19]) < 0.7
            ):
                x, y, w, h = tile
                return x + w * 0.25, y + h * (mid - 16) / 240, w * 0.5, h * 32 / 240
    return None


def _features(icon):
    patch = region(icon, (0.075, 0.08, 0.85, 0.57))
    return cv2.resize(patch, (16, 11), interpolation=cv2.INTER_AREA).ravel()


class HomeMatcher:
    """Locate a shared badge once, then compare only its own tile against the library."""

    def __init__(self, samples: list[Template], size, presets=None):
        width, height = size
        self.presets = {name: key for key, name in (presets or {}).items()}
        self.unknown = None
        self.badges = []
        groups = defaultdict(list)
        for sample in samples:
            x, y, w, h = sample.rect
            if sample.role == "icon":
                if not sample.game_id:
                    raise ValueError("游戏图标缺少游戏标识。")
                # Ignore the original slot, since the HOME row can scroll.
                shape = round(y * height), round(w * width), round(h * height)
                if min(shape[1:]) >= 24:
                    groups[shape].append(sample)
            elif sample.role == "badge":
                dims = round(w * width), round(h * height)
                if min(dims) < 6:
                    continue
                image = cv2.resize(sample.image, dims, interpolation=cv2.INTER_AREA)
                mask = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                if mask.std() >= 12:
                    self.badges.append((round(y * height), mask))
        self.groups = [
            (shape, icons, np.stack([_features(t.image) for t in icons]).astype(np.int16))
            for shape, icons in groups.items()
        ]

    def matches(self, gray, frame, source):
        self.unknown = None
        if not self.badges:
            return []
        anchors = []
        for top, mask in self.badges:
            mh, mw = mask.shape
            start = max(0, top - 12)
            strip = gray[start : top + mh + 12]
            if strip.shape[0] < mh:
                continue
            scores = cv2.matchTemplate(strip, mask, cv2.TM_CCOEFF_NORMED)
            _, value, _, (x, y) = cv2.minMaxLoc(scores)
            if value < 0.83:
                continue
            # Multiple different running badges cannot identify one active game.
            scores[:, max(0, x - mw // 2) : x + mw // 2 + 1] = 0
            if scores.max() >= 0.83:
                return []
            anchors.append((value, x + mw // 2, start + y + mh // 2))
        if not anchors:
            return []
        _, cx, cy = max(anchors)
        if any(abs(other - cx) > 12 for _, other, _ in anchors):
            return []
        hits = []
        for (top, width, height), icons, refs in self.groups:
            if not 0.67 <= (cy - top) / height <= 1.02:
                continue
            left = cx - width // 2
            if left < 0 or left + width > frame.shape[1]:
                continue
            tile = frame[top : top + height, left : left + width]
            sample = _features(tile).astype(np.int16)
            # This small vector comparison is shared across the entire library.
            # Reject similar candidates in the same way as other direct matches.
            distance = np.abs(refs - sample).mean(axis=1)
            for i in np.flatnonzero(distance < 22):
                hits.append((icons[i], max(0.0, 1.0 - float(distance[i]) / 128)))
        if hits:
            return hits
        # Only a single calibrated badge can reach this fallback. Require a
        # complete HOME tile. Compare against *all* names so a disabled game
        # cannot be mistaken for its nearest enabled neighbour.
        for rect in detect_tiles(source):
            x, y, w, h = rect
            if abs((x + w / 2) * frame.shape[1] - cx) > w * frame.shape[1] * 0.09:
                continue
            if not 0.72 < (cy / frame.shape[0] - y) / h < 0.98:
                continue
            best = _nearest(region(source, rect), PRINTS)
            if best:
                distance, name = best
                if name in self.presets and distance <= 90:
                    return [(PresetHit(self.presets[name]), 1 - distance / 576)]
                self.unknown = name if name not in self.presets else ""
            else:
                self.unknown = ""
            break
        return []
