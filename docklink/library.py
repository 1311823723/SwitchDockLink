"""Local, user-owned templates. Never save a full frame without an explicit selection."""

from __future__ import annotations

import json
import os
import re
import sys
from numbers import Real
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from .catalog import PRESETS
from .i18n import tr
from .titles import title as preset_title
from .titles import variants
from .vision import Template

ROLES = {
    "title": ("游戏画面", "框住游戏独有的标题、标志或固定界面，连续命中后直接确认。"),
    "playing": ("运行中", "同时框住 HOME 上的游戏图标和运行中标记，别只框图标。"),
    "selected": ("选中候选", "框住选中时才出现的标题和高亮。还需要通用启动标记。"),
    "launch": ("通用启动", "框住启动时短暂出现的固定标志。只有近期选中了游戏才会生效。"),
    "idle": ("空闲画面", "框住无信号提示或仅在关闭游戏后出现的区域，勿使用普通 HOME 背景。"),
    "icon": ("游戏图标", "框住 HOME 上的游戏图标。只看到图标不会确认游戏已启动。"),
    "badge": ("通用运行标记", "框住 HOME 上的运行中标记，需配合同一款游戏的图标使用。"),
}
SHARED_ROLES = frozenset(("launch", "idle", "badge"))
_PRESET_TITLES = {p.name: p.english for p in PRESETS}
Rect = tuple[float, float, float, float]


def data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SwitchDockLink"


def holder_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "Holder.exe"
    return Path(__file__).resolve().parents[1] / "build" / "Holder.exe"


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _uid(s: str) -> bool:
    return isinstance(s, str) and re.fullmatch("[0-9a-f]{32}", s) is not None


def _validate_rect(rect) -> Rect:
    if (
        not isinstance(rect, (tuple, list))
        or len(rect) != 4
        or any(not isinstance(n, Real) or isinstance(n, bool) for n in rect)
    ):
        raise ValueError(tr("框选坐标无效。"))
    x, y, w, h = map(float, rect)
    if not (
        x >= 0 and y >= 0 and w >= 0.03 and h >= 0.03 and x + w <= 1.00001 and y + h <= 1.00001
    ):
        raise ValueError(tr("框选区域太小或超出画面，请重新选择。"))
    return x, y, w, h


def _clean_name(name: str) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name.encode("utf-8")) > 100 or any(ord(c) < 32 for c in name):
        raise ValueError(tr("请输入有效游戏名，长度不超过 100 个 UTF-8 字节。"))
    return name


def _read_image(path: Path) -> np.ndarray:
    data = np.frombuffer(path.read_bytes(), np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        raise ValueError(tr("模板图片损坏：{0}", path.name))
    return image


def _match_preset(
    name: str, games: dict[str, str], bindings: dict[str, str]
) -> tuple[str | None, str]:
    # A saved binding survives a local rename, even when a second user-created
    # game later takes the original name.
    for key, bound in bindings.items():
        if bound == name:
            return key, games[key]
    known = {title.strip().casefold(): key for key, title in games.items()}
    for title in variants(name):
        if title:
            for candidate in ("[NS2] " + title, title):
                key = known.get(candidate.casefold())
                if key is not None:
                    return key, games[key]
    return None, "[NS2] " + preset_title(name)


class Library:
    def __init__(self, root: Path):
        self.root = root
        self.file = root / "settings.json"
        raw = json.loads(self.file.read_text("utf-8")) if self.file.is_file() else {}
        if not isinstance(raw, dict) or raw.get("version", 1) != 1:
            raise ValueError(tr("配置文件版本不受支持。"))
        self.games: dict[str, str] = raw.get("games", {})
        self.presets: dict[str, str] = raw.get("presets", {})
        self.items: list[dict] = raw.get("templates", [])
        self.steam_dir: str = raw.get("steam_dir", "")
        self.account: str = raw.get("account", "")
        self.device: list[str] = raw.get("device", ["", ""])
        if (
            not isinstance(self.games, dict)
            or not isinstance(self.presets, dict)
            or not isinstance(self.items, list)
            or not isinstance(self.device, list)
            or len(self.device) != 2
            or not all(isinstance(s, str) for s in [*self.device, self.steam_dir, self.account])
        ):
            raise ValueError(tr("配置文件内容损坏。"))
        for key, title in self.games.items():
            if not _uid(key) or not isinstance(title, str) or not title.strip():
                raise ValueError(tr("游戏资料无效。"))
        for key, name in self.presets.items():
            if key not in self.games or not isinstance(name, str) or name not in _PRESET_TITLES:
                raise ValueError(tr("预设与本地游戏的关联无效。"))
        if len(set(self.presets.values())) != len(self.presets):
            raise ValueError(tr("同一预设不能关联多个本地游戏。"))
        for item in self.items:
            if (
                not isinstance(item, dict)
                or not _uid(item.get("id"))
                or not isinstance(item.get("role"), str)
                or item["role"] not in ROLES
                or not isinstance(item.get("game"), str)
                or (
                    item["game"] != ""
                    if item["role"] in SHARED_ROLES
                    else item["game"] not in self.games
                )
            ):
                raise ValueError(tr("模板数据无效。"))
            _validate_rect(item.get("rect"))

    def save(self) -> None:
        body = dict(
            version=1,
            games=self.games,
            presets=self.presets,
            templates=self.items,
            device=self.device,
            steam_dir=self.steam_dir,
            account=self.account,
        )
        atomic_write(self.file, json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"))

    def display_name(self, name: str) -> str:
        """Resolve a catalog name without creating a local game or changing settings."""
        return _match_preset(name, self.games, self.presets)[1]

    def add_presets(self, names: list[str]) -> list[str]:
        """Enable catalog entries in selection order, committing the whole batch once."""
        if not names:
            raise ValueError(tr("请至少选择一款预设游戏。"))
        games, bindings = self.games.copy(), self.presets.copy()
        keys = []
        for name in names:
            if not isinstance(name, str) or name not in _PRESET_TITLES:
                raise ValueError(tr("请选择有效的内置游戏预设。"))
            key, title = _match_preset(name, games, bindings)
            if key is None:
                key = uuid4().hex
                games[key] = _clean_name(title)
            if key in bindings and bindings[key] != name:
                raise ValueError(
                    tr(
                        "「{0}」已关联「{1}」，请先修改本地显示名。",
                        title,
                        preset_title(bindings[key]),
                    )
                )
            bindings[key] = name
            if key not in keys:
                keys.append(key)
        if bindings != self.presets:
            previous = self.games, self.presets
            self.games, self.presets = games, bindings
            try:
                self.save()
            except Exception:
                self.games, self.presets = previous
                raise
        return keys

    def add_game(self, name: str, key: str | None = None) -> str:
        name = _clean_name(name)
        if any(k != key and v.casefold() == name.casefold() for k, v in self.games.items()):
            raise ValueError(tr("已经有同名游戏。"))
        if key is not None and key not in self.games:
            raise ValueError(tr("找不到这款游戏。"))
        key = key or uuid4().hex
        previous = self.games.copy()
        self.games[key] = name
        try:
            self.save()
        except Exception:
            self.games = previous
            raise
        return key

    def image_path(self, item: dict) -> Path:
        if not _uid(item["id"]):
            raise ValueError(tr("无效的模板编号。"))
        return self.root / "templates" / (item["id"] + ".png")

    def add_crop(self, key: str, role: str, frame: np.ndarray, rect) -> None:
        if role in SHARED_ROLES:
            key = ""
        elif role not in ROLES or key not in self.games:
            raise ValueError(tr("请先添加游戏。"))
        self._save_crops(frame, self.games, [(key, role, rect)])

    def add_home(
        self, frame: np.ndarray, games: list[tuple[str, Rect]], badge: Rect | None = None
    ) -> list[str]:
        """Import one HOME image in a single transaction, preserving existing game IDs."""
        if not games and badge is None:
            raise ValueError(tr("请至少选择一个游戏图标或运行中标记。"))
        titles, keys = self._resolve_names([name for name, _ in games])
        crops = [(key, "icon", rect) for key, (_, rect) in zip(keys, games)]
        if badge is not None:
            crops.append(("", "badge", badge))
        self._save_crops(frame, titles, crops)
        return keys

    def _resolve_names(self, names):
        titles = self.games.copy()
        existing = {title.strip().casefold(): key for key, title in titles.items()}
        seen = set()
        keys = []
        for name in names:
            name = _clean_name(name)
            folded = name.casefold()
            if folded in seen:
                raise ValueError(tr("本次录入中游戏名称重复：{0}", name))
            seen.add(folded)
            key = existing.get(folded)
            if key is None:
                key = uuid4().hex
                titles[key] = name
            keys.append(key)
        return titles, keys

    def add_icons(self, games: list[tuple[str, Rect, np.ndarray]]) -> list[str]:
        """Commit reviewed, cropped icons from multiple frames in one transaction."""
        if not games:
            raise ValueError(tr("请勾选要保存的游戏并填写名称。"))
        titles, keys = self._resolve_names([name for name, _, _ in games])
        crops = [(key, "icon", rect, crop) for key, (_, rect, crop) in zip(keys, games)]
        self._commit_crops(titles, crops)
        return keys

    def _save_crops(
        self, frame: np.ndarray, titles: dict[str, str], crops: list[tuple[str, str, Rect]]
    ) -> None:
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.ndim != 3
            or frame.shape[2] != 3
            or not frame.size
        ):
            raise ValueError(tr("请选择有效的彩色截图。"))
        height, width = frame.shape[:2]
        areas = set()
        images = []
        for key, role, rect in crops:
            x, y, w, h = _validate_rect(rect)
            left, right = round(x * width), round((x + w) * width)
            top, bottom = round(y * height), round((y + h) * height)
            area = (left, top, right, bottom)
            if area in areas:
                raise ValueError(tr("同一区域不能重复录入，请检查图标和运行中标记的位置。"))
            areas.add(area)
            images.append((key, role, rect, frame[top:bottom, left:right]))
        self._commit_crops(titles, images)

    def _commit_crops(self, titles, images):
        pending = []
        for key, role, rect, crop in images:
            x, y, w, h = _validate_rect(rect)
            if (
                not isinstance(crop, np.ndarray)
                or crop.dtype != np.uint8
                or crop.ndim != 3
                or crop.shape[2] != 3
            ):
                raise ValueError(tr("请提供有效的彩色图标。"))
            if min(crop.shape[:2]) < 12 or cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std() < 7:
                label = titles.get(key, tr(ROLES[role][0]))
                raise ValueError(
                    tr("「{0}」区域太小或接近纯色。请框住清晰、有辨识度的图案。", label)
                )
            # The HOME row can scroll. A pixel-identical tile at a new
            # horizontal position is still the same template.
            if role in ("icon", "badge") and any(
                np.array_equal(crop, _read_image(self.image_path(t)))
                for t in self.items
                if t["game"] == key and t["role"] == role
            ):
                continue
            ok, data = cv2.imencode(".png", crop)
            if not ok:
                raise ValueError(tr("无法编码模板。"))
            item = dict(id=uuid4().hex, game=key, role=role, rect=[x, y, w, h])
            pending.append((item, data.tobytes()))

        if not pending:
            return
        # Finish all validation and encoding before touching any files.
        # The atomic settings replacement is the sole commit point.
        previous = self.games, self.items
        created = []
        try:
            for item, data in pending:
                path = self.image_path(item)
                if path.exists():
                    raise FileExistsError(tr("模板编号冲突，请重试。"))
                created.append(path)
                atomic_write(path, data)
            self.games = titles
            self.items = self.items + [item for item, _ in pending]
            self.save()
        except Exception:
            self.games, self.items = previous
            for path in created:
                path.unlink(missing_ok=True)
            raise

    def remove(self, *, game: str | None = None, template: str | None = None):
        if (game is None) == (template is None):
            raise ValueError(tr("请选择一项。"))
        old = self.games, self.items, self.presets
        if game is not None:
            self.games, self.presets = self.games.copy(), self.presets.copy()
            self.games.pop(game)
            self.presets.pop(game, None)
        drop = [t for t in self.items if t["game"] == game or t["id"] == template]
        self.items = [t for t in self.items if t not in drop]
        try:
            self.save()
        except Exception:
            self.games, self.items, self.presets = old
            raise
        for item in drop:
            self.image_path(item).unlink(missing_ok=True)

    def load_templates(self) -> list[Template]:
        result = []
        for t in self.items:
            image = _read_image(self.image_path(t))
            result.append(Template(t["game"], t["role"], image, tuple(t["rect"])))
        return result
