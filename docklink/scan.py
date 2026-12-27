"""Visual gates and bounded menu traversal. This module never opens a device."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .grid import _widescreen, covered_row, detect_tiles
from .home import _features, region
from .i18n import tr

Rect = tuple[float, float, float, float]
HOME = (107 / 1280, 201 / 720, 256 / 1280, 256 / 720)
MAX_ICONS = 600


def pairing_page(frame):
    """Two blue prompts, the instruction band and the bank of controller slots."""
    if not _widescreen(frame):
        return False
    im = cv2.resize(frame, (660, 371), interpolation=cv2.INTER_AREA)
    b, g, r = cv2.split(im)
    blue = (b > 115) & (g > 43) & (r < 98) & (b.astype(np.int16) - r > 70)
    # Text length varies between languages. Look for L+R together and A below.
    if blue[94:136, 280:528].sum() < 205 or blue[278:324, 250:520].sum() < 65:
        return False
    top = im[22:73, 120:510]
    slots = im[141:268, 74:590]
    return bool(
        top.mean() < 130
        and (slots.mean() > 160 or slots.mean() < 94)
        and np.mean(blue[145:274, 220:590]) < 0.12
    )


def controllers_page(frame):
    """Only the controller settings screen following B may receive HOME."""
    if not _widescreen(frame):
        return False
    im = cv2.resize(frame, (660, 371), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    # The outline of the console, the vertical split and the options on the right.
    edges = cv2.Canny(gray, 18, 52)
    outline = edges[78:151, 158:285]
    rows = np.count_nonzero(outline, axis=1)
    cols = np.count_nonzero(outline, axis=0)
    divider = edges[50:319, 425:453].astype(bool).sum(axis=0)
    menu = edges[65:293, 452:628]
    return bool(
        np.count_nonzero(rows > 48) >= 2
        and np.count_nonzero(cols > 23) >= 2
        and (divider.max() > 104 or gray[58:310, 420:450].std(axis=0).mean() < 6)
        and np.count_nonzero(menu) > 360
        and gray[165:289, 340:414].std() < 15
    )


def grid_tiles(frame) -> list[Rect]:
    """Locate the regular square grid in View More. Reject isolated/partial squares."""
    if not _widescreen(frame):
        return []
    im = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(cv2.GaussianBlur(im, (3, 3), 0.8), 25, 64)
    # Ignore the menu's top bar and footer. Look for individual square frames.
    edges[:60] = 0
    edges[660:] = 0
    shapes, _ = cv2.findContours(
        cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)),
        cv2.RETR_LIST,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    squares = []
    for contour in shapes:
        x, y, w, h = cv2.boundingRect(contour)
        if 66 <= w <= 235 and abs(w - h) <= 5 and cv2.contourArea(contour) > 0.80 * w * h:
            squares.append((x, y, w))
    if len(squares) < 4:
        return []
    # Choose the most supported size. Canny supplies both inner and outer edges.
    side = max(
        (w for _, _, w in squares), key=lambda n: sum(abs(n - v) <= 3 for _, _, v in squares)
    )
    squares = sorted((x, y) for x, y, w in squares if abs(w - side) <= 3)
    boxes = []
    for x, y in squares:
        if any(abs(x - xx) < 7 and abs(y - yy) < 7 for xx, yy in boxes):
            continue
        boxes.append((x, y))
    if len(boxes) < 4:
        return []

    # Adjacent artwork can be joined by a focus outline. Fill only slots that
    # have strong edges at the predicted location, never gaps in the last row.
    def pitches(coords):
        return [
            u - x
            for x, y in coords
            for u, v in coords
            if abs(y - v) < 6 and side + 2 <= u - x < side * 1.55
        ]

    dx = pitches(boxes)
    dy = pitches([(y, x) for x, y in boxes])
    if len(dx) < 2 or not dy:
        return []
    pitch = int(round(np.median(dx)))
    vertical = int(round(np.median(dy)))
    anchor = max(
        boxes,
        key=lambda t: sum(
            abs((x - t[0] + pitch // 2) % pitch - pitch // 2) < 6
            and abs((y - t[1] + vertical // 2) % vertical - vertical // 2) < 6
            for x, y in boxes
        ),
    )
    cols = {x for x, y in boxes if abs((x - anchor[0] + pitch // 2) % pitch - pitch // 2) < 6}
    rows = {
        y for x, y in boxes if abs((y - anchor[1] + vertical // 2) % vertical - vertical // 2) < 6
    }
    if max(cols) - min(cols) < 1.8 * pitch or max(rows) - min(rows) < vertical - 6:
        return []
    result = []
    for y in range(min(rows), max(rows) + 6, vertical):
        for x in range(min(cols), max(cols) + 6, pitch):
            if x + side > 1278 or y + side > 660:
                continue
            if not any(abs(x - u) < 6 and abs(y - v) < 6 for u, v in boxes):
                bands = [
                    edges[y - 3 : y + 5, x + 6 : x + side - 6],
                    edges[y + side - 5 : y + side + 3, x + 6 : x + side - 6],
                    edges[y + 6 : y + side - 6, x - 3 : x + 5].T,
                    edges[y + 6 : y + side - 6, x + side - 5 : x + side + 3].T,
                ]
                if (
                    sum(bool(b.size and b.astype(bool).mean(axis=1).max() > 0.32) for b in bands)
                    < 3
                ):
                    continue
            core = im[y + 5 : y + side - 5, x + 5 : x + side - 5]
            if cv2.cvtColor(core, cv2.COLOR_BGR2GRAY).std() >= 7:
                result.append((x / 1280, y / 720, side / 1280, side / 720))
    return result if len(result) >= 4 else []


def _grid_layout(boxes):
    """Fit the six-column Switch 2 grid, including display-area scaling."""
    if not boxes:
        return None
    side = int(round(float(np.median([w * 1280 for _, _, w, _ in boxes]))))
    candidates = []
    for size in range(max(126, side - 4), min(163, side + 4) + 1):
        scale = size / 159
        x = round(640 - 470 * scale)
        dx = 169.2 * scale
        errors = [min(abs(px * 1280 - x - j * dx) for j in range(6)) for px, _, _, _ in boxes]
        good = [e for e in errors if e < 5]
        if len(good) >= max(4, 0.75 * len(boxes)):
            if size == 159 and len(good) == len(boxes):
                return 159
            candidates.append((len(good), -sum(good), size))
    return max(candidates)[2] if candidates else None


def active_grid_row(frame, size=None):
    """Only read the highlighted row. A scrolling name can cover the row below.

    Locate the first-column outline independently of artwork contrast or the
    vertical scroll offset. Require both vertical strokes and the horizontal
    edges. A missing highlight pauses the controller rather than guessing.
    """
    if not _widescreen(frame):
        return [], size
    im = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    lattice = grid_tiles(im)
    measured = _grid_layout(lattice)
    if measured is None or (size is not None and abs(measured - size) > 1):
        return [], size
    size = size or measured
    scale = size / 159
    x = round(640 - 470 * scale)
    band = im[:, x - 9 : x + size + 9]
    mask = ((band[:, :, 0] > 120) & (np.ptp(band, axis=2) > 31)).astype(np.float32)
    # The highlight pulses cyan/pink. A single bright side can also be part
    # of an adjacent highlight. Use all four strokes to confirm the location.
    # A cached width is never sufficient evidence. Check the row spacing
    # again after each move, including when only one game is in the last row.
    origin = min(round(box[1] * 720) for box in lattice) + 1
    pitch = 169.2 * scale
    expected = np.array([round(origin + i * pitch) for i in range(-3, 4)])
    ys = np.arange(72, 656 - size)
    ys = ys[np.min(np.abs(ys[:, None] - expected), axis=1) <= 4]
    if not len(ys):
        return [], size

    def line_strength(lines):
        cumulative = np.r_[0.0, lines.cumsum()]
        return (cumulative[ys + size - 12] - cumulative[ys + 12]) / (size - 24)

    left = line_strength(mask[:, 1:8].max(axis=1))
    right = line_strength(mask[:, size + 10 : size + 17].max(axis=1))
    horizontal = mask[:, 24 : size - 6].mean(axis=1)
    stroke = cv2.dilate(horizontal[:, None], np.ones((5, 1), np.uint8)).ravel()
    top, bottom = stroke[ys - 5], stroke[ys + size + 4]
    good = (left > 0.55) & (right > 0.55) & (top > 0.27) & (bottom > 0.27)
    if not good.any():
        return [], size
    strengths = left + right + top + bottom
    y = int(round(float(np.median(ys[good & (strengths > strengths[good].max() - 0.09)]))))
    if not np.any(good & (np.abs(ys - y) < 3)):
        return [], size
    # Refine by the high-contrast horizontal edges across all six columns.
    strip = im[:, x : round(x + 5 * 169.2 * scale + size)]
    changes = cv2.absdiff(strip[:-1], strip[1:]).mean(axis=(1, 2))
    center = expected[np.argmin(abs(expected - y))]
    options = np.arange(center - 3, center + 4)
    y = int(options[np.argmax(changes[options - 1] + changes[options + size - 1])])
    if not np.any(good & (np.abs(ys - y) < 5)):
        return [], size
    boxes = []
    for col in range(6):
        x0 = round(x + col * 169.2 * scale)
        core = im[y + 5 : y + size - 5, x0 + 5 : x0 + size - 5]
        if cv2.cvtColor(core, cv2.COLOR_BGR2GRAY).std() >= 7:
            boxes.append((x0 / 1280, y / 720, size / 1280, size / 720))
    return boxes, size


def home_tiles(frame):
    boxes = detect_tiles(frame)
    if not boxes or covered_row(frame):
        return []
    # The gap underneath the row is flat on HOME. A grid, video, or modal
    # with coincidental square edges has detail continuing through it.
    _, y, _, height = boxes[0]
    gap = region(frame, (0.08, y + height + 0.027, 0.84, 0.019))
    if cv2.cvtColor(gap, cv2.COLOR_BGR2GRAY).std() > 13:
        return []
    # White artwork on a white menu can lack a visible square outline. Once
    # two complete neighbours establish the pitch, inspect the intervening
    # positions too. Do not treat a plain slot or the round menu button as art.
    x, _, width, _ = boxes[0]
    pitch = width * 270 / 256
    background = np.median(gap.reshape(-1, 3), axis=0)
    result = []
    for step in range(-6, 7):
        start = x + step * pitch
        if start < 0 or start + width > 1:
            continue
        rect = next((b for b in boxes if abs(b[0] - start) < 0.009), None)
        if rect is None:
            rect = (start, y, width, height)
            small = cv2.resize(region(frame, rect), (40, 40), interpolation=cv2.INTER_AREA)
            contrast = np.abs(small - background).max(axis=2) > 22
            corners = np.r_[contrast[1:8], contrast[-8:-1]]
            if (
                np.c_[corners[:, 1:8], corners[:, -8:-1]].mean() < 0.05
                and np.mean(np.ptp(small, axis=2) > 45) < 0.14
            ):
                continue
        if cv2.cvtColor(region(frame, rect), cv2.COLOR_BGR2GRAY).std() >= 7:
            result.append(rect)
    return result


def focus(frame, boxes):
    """Return a highlighted slot only if both horizontal strips have a coloured stroke."""
    im = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    for i, (x, y, w, h) in enumerate(boxes):
        left, top, right, bottom = (
            round(x * 1280),
            round(y * 720),
            round((x + w) * 1280),
            round((y + h) * 720),
        )

        def stroke(a, b):
            band = im[a:b, left + 16 : right - 16]
            return (np.ptp(band, axis=2) > 51).mean(axis=1).max() > 0.68

        if stroke(top - 16, top - 2) and stroke(bottom + 2, bottom + 16):
            return i
    return None


def features(icon):
    return _features(icon).astype(np.int16)


def same(a, b):
    return bool(np.abs(a - b).mean() < 9)


def same_art(a, b, sig_a, sig_b):
    """Compare cover artwork after small capture shifts, excluding the badge.

    A colour thumbnail is a cheap shortlist. Require spatial agreement too,
    so high-frequency artwork that averages to grey is not silently merged.
    """
    if np.abs(sig_a - sig_b).mean() > 24:
        return False

    def thumbnail(image):
        compressed = cv2.resize(image, (80, 80), interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(compressed, (5, 5), 1.0)

    left, right = thumbnail(a), thumbnail(b)
    patch = left[7:51, 7:73]
    if cv2.meanStdDev(patch)[1].max() < 5:
        return same(sig_a, sig_b) and np.abs(left.astype(np.int16) - right).mean() < 7
    matches = cv2.matchTemplate(right[:55], patch, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(matches[3:, 3:12])
    aligned = right[y + 3 : y + 47, x + 3 : x + 69]
    return score >= 0.91 and np.abs(patch.astype(np.int16) - aligned).mean() < 15


@dataclass
class Icon:
    image: np.ndarray
    rect: Rect
    signature: np.ndarray


class Navigator:
    """One key in flight. Require two matching post-release frames for every step."""

    def __init__(self, mode, now):
        if mode not in ("home", "grid"):
            raise ValueError(tr("未知的遍历模式。"))
        self.mode = mode
        self.phase = "connect"
        self.message = tr("正在核对配对页…")
        self.icons: list[Icon] = []
        self.calibration = HOME
        self.pending = None
        self.ready_at = now
        self.deadline = now + 8
        self.limit = now + 1100
        self.last = None
        self.steps = 0
        self.unchanged = 0
        self.previous = None
        self.visited = set()
        self.adjusted = False
        self.grid_size = None

    @property
    def done(self):
        return self.phase == "done"

    def check(self, now):
        if not self.done and (now > self.deadline or now > self.limit):
            raise ValueError(tr("等待菜单或按键响应超时，已停止移动。请确认菜单、信号和手柄连接。"))

    def _set(self, phase, message, now, timeout=7):
        self.phase = phase
        self.message = message
        self.deadline = now + timeout
        self.last = None
        self.unchanged = 0
        self.previous = None
        self.visited.clear()

    def _key(self, key, now):
        if self.steps >= 700:
            raise ValueError(tr("达到本次移动上限，已停止。"))
        self.pending = key
        self.steps += 1
        self.deadline = now + 7
        self.last = None
        return key

    def released(self, key, now):
        if key != self.pending or key is None:
            raise ValueError(tr("手柄响应与预期不符。"))
        self.pending = None
        self.ready_at = now + (0.52 if key in {"back", "lr", "home"} else 0.23)
        self.deadline = now + 7
        self.last = None

    def start_grid(self, now):
        if self.phase != "manual":
            raise ValueError(tr("请先等待 HOME 菜单。"))
        self._set("grid", tr("正在检查「查看更多」网格…"), now)

    def _stable(self, scene, boxes=(), samples=()):
        prev = self.last
        self.last = (scene, boxes, samples)
        return bool(
            prev
            and prev[0] == scene
            and len(prev[1]) == len(boxes)
            and all(max(abs(x - y) for x, y in zip(a, b)) < 0.005 for a, b in zip(prev[1], boxes))
            and all(same(a, b) for a, b in zip(samples, prev[2]))
        )

    def _collect(self, frames, samples, boxes):
        indices = []
        for image, sig, rect in zip(frames, samples, boxes):
            found = next(
                (
                    i
                    for i, icon in enumerate(self.icons)
                    if same_art(icon.image, image, icon.signature, sig)
                ),
                None,
            )
            if found is None:
                if len(self.icons) >= MAX_ICONS:
                    raise ValueError(tr("已到达本次图标上限。"))
                found = len(self.icons)
                if image.shape[1] > 256:
                    image = cv2.resize(image, (256, 256), interpolation=cv2.INTER_AREA)
                self.icons.append(
                    Icon(image.copy(), self.calibration if self.mode == "grid" else rect, sig)
                )
            indices.append(found)
        return tuple(indices)

    def feed(self, frame, now):
        self.check(now)
        if self.done or self.pending or self.phase == "manual" or now < self.ready_at:
            return None
        if not _widescreen(frame):
            self.last = None
            return None
        if self.phase in {"connect", "paired"} and pairing_page(frame):
            if not self._stable("pair"):
                return None
            if self.phase == "connect":
                self._set("paired", tr("已配对，正在确认手柄…"), now)
                return self._key("lr", now)
            self._set("exit", tr("正在退出配对页…"), now)
            return self._key("back", now)
        if self.phase in {"paired", "exit"} and controllers_page(frame):
            if not self._stable("controllers"):
                return None
            self._set("return", tr("正在返回 HOME…"), now)
            return self._key("home", now)
        if self.phase == "connect":
            self.last = None
            return None
        grid = self.phase == "grid"
        if grid:
            boxes, self.grid_size = active_grid_row(frame, self.grid_size)
        else:
            boxes = home_tiles(frame)
        if not boxes or (not grid and len(boxes) < 2):
            self.last = None
            return None
        images = [region(frame, b) for b in boxes]
        samples = [features(tile) for tile in images]
        selected = None if grid else focus(frame, boxes)
        if not self._stable((grid, selected), boxes, samples):
            return None
        if self.phase in {"paired", "exit", "return"}:
            self.calibration = boxes[0]
            if self.mode == "grid":
                self._set(
                    "manual",
                    tr(
                        "请用实体手柄打开 HOME 最右侧的「查看更多」，选中左上角游戏，再点「开始扫网格」。"
                    ),
                    now,
                    150,
                )
                return None
            self._set("left", tr("正在定位 HOME 游戏栏起点…"), now)
            if selected is None and not self.adjusted:
                self.adjusted = True
                return self._key("up", now)

        ids = self._collect(images, samples, boxes)
        current = (ids, selected)
        repeated = current in self.visited and current != self.previous
        self.visited.add(current)
        self.unchanged = self.unchanged + 1 if current == self.previous else 0
        self.previous = current
        # With no detectable focus, a static viewport may still have a moving
        # cursor. Allow one pass across the visible row before declaring the end.
        full_rows = len({round(y * 720) for x, y, w, h in boxes})
        allowance = full_rows + 1 if grid else (2 if selected is not None else len(ids) + 1)
        end = repeated or self.unchanged >= allowance
        if self.phase == "left":
            if not end and not (selected == 0 and boxes[0][0] > 0.055):
                return self._key("left", now)
            self._set("right", tr("正在向右遍历 HOME 游戏栏…"), now)
            self.previous = current
            self.visited.add(current)
        elif end:
            self._set("done", tr("已到达末尾或菜单不再移动。"), now)
            return None
        if grid:
            self.message = tr("正在逐行向下遍历网格…")
            return self._key("down", now)
        return self._key("right", now)
