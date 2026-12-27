"""Recognise local, user-labelled crops. No camera, disk or network access.

Call Tracker.update with *new* BGR frames and a monotonic clock, or None
while the stream is lost. Unknown gameplay preserves the last confirmed
title. Selecting a tile is never evidence of starting that game.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Iterable

import cv2
import numpy as np

from .home import HomeMatcher, PresetHit
from .i18n import tr
from .titles import title as preset_title


@dataclass(frozen=True)
class Template:
    game_id: str
    role: str
    image: np.ndarray  # cropped uint8 BGR, not the full frame
    rect: tuple[float, float, float, float]  # x, y, width, height in [0, 1]
    threshold: float = 0.88


@dataclass(frozen=True)
class Reading:
    current: str | None
    candidate: str | None
    detail: str
    score: float


_SIZE = (768, 432)
_GAP = 2.0  # two observations must belong to the same burst
_CANDIDATE_LIFE = 8.0
_MARGIN = 0.04
_ROLES = ("selected", "playing", "title", "idle", "launch")


def _valid_image(image: np.ndarray) -> bool:
    return (
        isinstance(image, np.ndarray)
        and image.dtype == np.uint8
        and image.ndim == 3
        and image.shape[2] == 3
        and image.size > 0
    )


def _resize(image, size):
    mode = cv2.INTER_AREA if image.shape[1] > size[0] else cv2.INTER_LINEAR
    return cv2.resize(image, size, interpolation=mode)


def _validate(sample: Template):
    if sample.role not in (*_ROLES, "icon", "badge"):
        raise ValueError(tr("未知模板类型 {0}", sample.role))
    if sample.role not in ("idle", "launch", "badge") and not sample.game_id:
        raise ValueError(tr("游戏模板缺少游戏标识"))
    if not 0 < sample.threshold <= 1:
        raise ValueError(tr("匹配阈值必须大于 0 且不超过 1"))
    if not _valid_image(sample.image):
        raise ValueError(tr("模板必须为非空的 8 位 BGR 图像"))
    x, y, w, h = sample.rect
    if not (x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1.00001 and y + h <= 1.00001):
        raise ValueError(tr("模板矩形超出画面"))


class _Pattern:
    """Cache scaled crops once. HOME tiles can change slots within a row."""

    def __init__(self, sample: Template):
        x, y, w, h = sample.rect
        self.game_id = sample.game_id
        self.role = sample.role
        self.threshold = sample.threshold
        width, height = _SIZE
        rows = slice(max(0, round(y * height) - 16), round((y + h) * height) + 16)
        cols = slice(max(0, round(x * width) - 28), round((x + w) * width) + 28)
        self.roi = (rows, slice(None) if self.role in ("selected", "playing") else cols)
        self.variants = []
        for scale in (1, 0.96, 1.04):
            size = (round(width * w * scale), round(height * h * scale))
            if min(size) < 6:
                continue
            bgr = _resize(sample.image, size)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            # CCOEFF_NORMED reports a perfect match for constant templates.
            if gray.std() >= 4:
                self.variants.append((gray, bgr))

    def match(self, gray: np.ndarray, frame: np.ndarray) -> float:
        area = gray[self.roi]
        best = 0.0
        for mask, colors in self.variants:
            h, w = mask.shape
            if h > area.shape[0] or w > area.shape[1]:
                continue
            scores = cv2.matchTemplate(area, mask, cv2.TM_CCOEFF_NORMED)
            _, corr, _, (x, y) = cv2.minMaxLoc(scores)
            if corr <= best:
                continue
            # Correlation alone can confuse the same pattern in different colours.
            patch = frame[self.roi][y : y + h, x : x + w]
            error = cv2.norm(patch, colors, cv2.NORM_L1) / (255 * colors.size)
            if error == 0:
                return 1.0
            best = max(best, corr * (1 - error))
            if best > 0.98:
                break
        return best


def _winner(scores: list[tuple[_Pattern | Template | PresetHit, float]]) -> tuple[str | None, bool]:
    """Reject near ties, even if the runner-up is just below its threshold."""
    eligible = [(p.game_id, v) for p, v in scores if v >= p.threshold]
    if not eligible:
        return None, False
    game, value = max(eligible, key=lambda hit: hit[1])
    if any(p.game_id != game and v > value - _MARGIN for p, v in scores):
        return None, True
    return game, False


class Tracker:
    """Two consistent hits to start/change, three idle hits to clear.

    A title or a crop containing both a running badge and a game's icon is
    direct evidence. A selected tile needs a subsequent generic launch cue.
    Plain black frames are treated as a missing signal, never as launch cues.
    """

    def __init__(self, templates: Iterable[Template], clear_seconds: float = 30, *, presets=None):
        if not isfinite(clear_seconds) or clear_seconds < 0:
            raise ValueError(tr("断流等待时间无效"))
        samples = list(templates)
        for sample in samples:
            _validate(sample)
        regular = (_Pattern(t) for t in samples if t.role in _ROLES)
        self._patterns = [p for p in regular if p.variants]
        self._home = HomeMatcher(samples, _SIZE, presets)
        self._clear = clear_seconds
        self._current = None
        self._candidate = None
        self._expires = 0.0
        self._signal = None
        self._counts = {}

    def _repeat(self, key, value) -> int:
        if value is None:
            self._counts.pop(key, None)
            return 0
        previous, count = self._counts.get(key, (None, 0))
        count = count + 1 if previous == value else 1
        self._counts[key] = (value, count)
        return count

    def update(self, frame: np.ndarray | None, now: float) -> Reading:
        if not isfinite(now):
            raise ValueError(tr("时间必须是有限数值"))
        gap = now - self._signal if self._signal is not None else 0.0
        if gap > _GAP or gap < 0:
            self._counts.clear()
        if self._clear > 0 and gap >= self._clear:
            self._current = self._candidate = None
        if now >= self._expires or gap < 0:
            self._candidate = None

        if frame is not None:
            if not _valid_image(frame):
                raise ValueError(tr("画面必须为非空的 8 位 BGR 图像"))
            source = frame
            frame = _resize(frame, _SIZE)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            mean, std = cv2.meanStdDev(gray)
            if mean[0, 0] < 23 and std[0, 0] < 4:
                frame = None
        if frame is None:
            self._counts.clear()
            if gap >= self._clear:
                self._current = self._candidate = None
            detail = tr("暂时黑屏或断流，保留状态") if self._current else tr("等待视频信号")
            return Reading(self._current, self._candidate, detail, 0.0)

        self._signal = now
        if not (self._patterns or self._home.groups or self._home.badges or self._home.presets):
            return Reading(None, None, tr("请打开主流预设或 HOME 批量录入"), 0.0)
        hits = {role: [] for role in _ROLES}
        score = 0.0
        for p in self._patterns:
            value = p.match(gray, frame)
            score = max(score, value)
            if value >= p.threshold - _MARGIN:
                hits[p.role].append((p, value))
        for icon, value in self._home.matches(gray, frame, source):
            hits["playing"].append((icon, value))
            score = max(score, value)

        # The currently running game and the highlighted tile can be different.
        selected, tied = _winner(hits["selected"])
        game, conflict = _winner(hits["playing"] + hits["title"])
        launch = any(v >= p.threshold for p, v in hits["launch"])
        idle = any(v >= p.threshold for p, v in hits["idle"])
        title = any(v >= p.threshold for p, v in hits["title"])
        # If still on HOME, moving to an unregistered tile cancels a stale
        # selection. Keep a *visible* selection while HOME also indicates idle.
        if tied or (selected != self._candidate and (selected or idle or game)):
            self._candidate = None
        if self._repeat("selection", selected) >= 2:
            self._candidate = selected
            self._expires = now + _CANDIDATE_LIFE

        detail = tr("保持已确认的游戏") if self._current else tr("等待识别游戏")
        if (
            (self._home.groups or self._home.presets)
            and not self._home.badges
            and not self._current
        ):
            detail = tr("请在 HOME 批量录入中校准一次运行标记")
        action = None
        if conflict or (idle and (game or launch)):
            detail = tr("模板冲突，暂不切换")
            self._candidate = None
        elif game:
            action = ("game", game)
            detail = tr("检测到游戏特征")
        elif self._home.unknown is not None:
            action = ("unknown", None)
            self._candidate = None
            name = self._home.unknown
            detail = (
                tr("可在主流预设启用「{0}」", preset_title(name))
                if name
                else tr("运行中的图标未确认，请用 HOME 批量录入")
            )
        elif idle:
            action = ("idle", None)
            detail = tr("正在确认空闲状态")
        elif tied:
            detail = tr("选中图标相似，未确定候选")
        elif selected:
            detail = tr("已选中，等待启动") if self._candidate else tr("正在确认选中图标")
        elif launch and self._candidate:
            action = ("launch", self._candidate)
            detail = tr("正在确认启动")
        elif self._candidate:
            detail = tr("等待启动标志")

        count = self._repeat("action", action)
        if action and action[0] == "unknown" and count >= 3:
            self._current = None
        elif action and action[0] == "idle" and count >= 3:
            self._current = None
            detail = tr("已确认空闲")
        elif action and action[1] and count >= 2:
            self._current = action[1]
            if action[0] == "launch" or title:
                self._candidate = None
            detail = tr("已确认游戏")
        return Reading(self._current, self._candidate, detail, score)
