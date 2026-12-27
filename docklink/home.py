"""HOME icon fingerprints and the running indicator. No device or network access."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .grid import covered_row, detect_tiles
from .i18n import tr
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


def covered_presets(frame):
    """Local review only. A partial cover must never activate a game.

    Compare the first four horizontal and first three vertical rows of
    fingerprint bits. All input pixels are above the user selection panel.
    None = no panel detected. An empty mapping means a panel with no match.
    """
    strips = covered_row(frame)
    if not strips:
        return None
    found = {}
    for rect in strips:
        strip = region(frame, rect)
        w = strip.shape[1]
        crop = strip[
            round(0.06 * w) : round((0.06 + 0.6 * 4 / 9) * w),
            round(0.05 * w) : round(0.95 * w),
        ]
        if cv2.meanStdDev(crop)[1].max() < 6:
            continue
        # Float averages preserve the small gradients on a dimmed screen.
        cells = cv2.resize(crop.astype(np.float32), (13, 4), interpolation=cv2.INTER_AREA)
        horizontal = cells[:, :-1] > cells[:, 1:]
        vertical = cells[:-1, :-1] > cells[1:, :-1]
        # Full fingerprint layout: 288 horizontal bits, then 288 vertical.
        upper = int.from_bytes(np.packbits(horizontal).tobytes())
        lower = int.from_bytes(np.packbits(vertical).tobytes()) >> 4
        query = (upper << 108) | lower

        def distance(value):
            visible = ((value >> 432) << 108) | ((value >> 180) & ((1 << 108) - 1))
            return (visible ^ query).bit_count()

        ranked = sorted((min(map(distance, refs)), name) for name, refs in PRINTS.items())
        if (
            ranked
            and ranked[0][0] <= 55
            and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] >= 30)
        ):
            found[ranked[0][1]] = rect
    return found


@dataclass(frozen=True)
class PresetHit:
    game_id: str
    threshold: float = 0.84


def find_badge(frame, tile, *, require_edge=False):
    """Suggest the running label for review, including right-shifted pills."""
    icon = region(frame, tile)
    if min(icon.shape[:2]) < 80:
        return None
    gray = cv2.cvtColor(cv2.resize(icon, (240, 240)), cv2.COLOR_BGR2GRAY)
    for bg, fg in ((gray < 38, gray > 165), (gray > 218, gray < 85)):
        # A second system icon can displace the pill inside its own tile.
        for cx in (120, 145, 95):
            bar = bg[:, cx - 59 : cx + 59].mean(axis=1)
            text = fg[:, cx - 56 : cx + 56].sum(axis=1)
            for mid in range(196, 218):
                if (
                    np.min(bar[mid - 16 : mid - 12]) > 0.94
                    and np.min(bar[mid + 12 : mid + 16]) > 0.94
                    and np.min(bar[mid - 11 : mid + 11]) > 0.22
                    and np.mean(bar[mid - 11 : mid + 11]) > 0.45
                    and np.count_nonzero(text[mid - 11 : mid + 11] >= 6) >= 10
                    and np.max(text[mid - 11 : mid + 11]) >= 18
                ):
                    # An off-centre window can look valid on dark cover art
                    # while clipping the last characters of the label.
                    letters = fg[mid - 11 : mid + 11, cx - 59 : cx + 59]
                    ink = np.flatnonzero(letters.any(axis=0))
                    if ink[0] < 4 or ink[-1] > 113 or abs(ink[0] + ink[-1] - 117) > 16:
                        continue
                    if np.min(bar[mid - 30 : mid - 19]) >= 0.7:
                        # On near-black art the pill's edge may disappear.
                        # Offer it for manual review only, never auto-select it.
                        if require_edge:
                            continue
                        patch = bg[mid - 16 : mid + 16, cx - 60 : cx + 60]
                        if (
                            ink[-1] - ink[0] < 50
                            or patch[:, :10].mean() < 0.97
                            or patch[:, -10:].mean() < 0.97
                        ):
                            continue
                    x, y, w, h = tile
                    return x + w * (cx - 60) / 240, y + h * (mid - 16) / 240, w * 0.5, h * 32 / 240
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
                    raise ValueError(tr("游戏图标缺少游戏标识。"))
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

    @staticmethod
    def _compare(features, icons, refs):
        distance = np.abs(refs - features).mean(axis=1)
        return [
            (icons[i], max(0.0, 1.0 - float(distance[i]) / 128))
            for i in np.flatnonzero(distance < 22)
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
            hits.extend(self._compare(sample, icons, refs))
        if any(score >= t.threshold for t, score in hits):
            return hits
        # Only a single calibrated badge can reach this fallback. Require a
        # complete HOME tile. Compare against *all* names so a disabled game
        # cannot be mistaken for its nearest enabled neighbour.
        boxes = detect_tiles(source)
        if not boxes:
            # With just one visible icon the grid cannot be inferred. A
            # manually supplied square is still useful at its original slot.
            # Do not infer a new preset or clear state from that geometry.
            for (top, width, height), icons, refs in self.groups:
                if not 0.72 <= (cy - top) / height <= 0.98:
                    continue
                closest = min(
                    (icon.rect for icon in icons),
                    key=lambda r: abs((r[0] + r[2] / 2) * frame.shape[1] - cx),
                )
                if abs((closest[0] + closest[2] / 2) * frame.shape[1] - cx) <= width * 0.18:
                    aligned = _features(region(source, closest)).astype(np.int16)
                    hits.extend(self._compare(aligned, icons, refs))
            return hits
        for rect in boxes:
            x, y, w, h = rect
            if abs((x + w / 2) * frame.shape[1] - cx) > w * frame.shape[1] * 0.18:
                continue
            if not 0.72 < (cy / frame.shape[0] - y) / h < 0.98:
                continue
            # The badge's centre need not coincide with the artwork's centre.
            # Re-anchor local comparisons to the actual edges of this tile.
            image = region(source, rect)
            if self.groups:
                aligned = _features(image).astype(np.int16)
                corrected = [
                    hit
                    for _, icons, refs in self.groups
                    for hit in self._compare(aligned, icons, refs)
                ]
                if any(score >= t.threshold for t, score in corrected):
                    return corrected
            best = _nearest(image, PRINTS)
            if best:
                distance, name = best
                if name in self.presets and distance <= 90:
                    return [(PresetHit(self.presets[name]), 1 - distance / 576)]
                self.unknown = name if name not in self.presets else ""
            else:
                self.unknown = ""
            break
        return hits
