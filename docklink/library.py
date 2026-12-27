"""Local, user-owned templates. Never save a full frame without an explicit selection."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from .vision import Template

ROLES = {
    "title": ("游戏画面", "框住游戏独有的标题、标志或固定界面，连续命中后直接确认。"),
    "playing": ("运行中", "同时框住 HOME 上的游戏图标和运行中标记，别只框图标。"),
    "selected": ("选中候选", "框住选中时才出现的标题和高亮。还需要通用启动标记。"),
    "launch": ("通用启动", "框住启动时短暂出现的固定标志。只有近期选中了游戏才会生效。"),
    "idle": ("空闲画面", "框住无信号提示或仅在关闭游戏后出现的区域，勿使用普通 HOME 背景。"),
}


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


def _validate_rect(rect) -> None:
    x, y, w, h = rect
    if not (
        x >= 0 and y >= 0 and w >= 0.03 and h >= 0.03 and x + w <= 1.00001 and y + h <= 1.00001
    ):
        raise ValueError("框选区域太小或超出画面，请重新选择。")


class Library:
    def __init__(self, root: Path):
        self.root = root
        self.file = root / "settings.json"
        raw = json.loads(self.file.read_text("utf-8")) if self.file.is_file() else {}
        if not isinstance(raw, dict) or raw.get("version", 1) != 1:
            raise ValueError("配置文件版本不受支持。")
        self.games: dict[str, str] = raw.get("games", {})
        self.items: list[dict] = raw.get("templates", [])
        self.steam_dir: str = raw.get("steam_dir", "")
        self.account: str = raw.get("account", "")
        self.device: list[str] = raw.get("device", ["", ""])
        if (
            not isinstance(self.games, dict)
            or not isinstance(self.items, list)
            or not isinstance(self.device, list)
            or len(self.device) != 2
            or not all(isinstance(s, str) for s in [*self.device, self.steam_dir, self.account])
        ):
            raise ValueError("配置文件内容损坏。")
        for key, title in self.games.items():
            if not _uid(key) or not isinstance(title, str) or not title.strip():
                raise ValueError("游戏资料无效。")
        for item in self.items:
            if (
                not _uid(item["id"])
                or item["role"] not in ROLES
                or (item["role"] not in ("launch", "idle") and item["game"] not in self.games)
            ):
                raise ValueError("模板数据无效。")
            _validate_rect(item["rect"])

    def save(self) -> None:
        body = dict(
            version=1,
            games=self.games,
            templates=self.items,
            device=self.device,
            steam_dir=self.steam_dir,
            account=self.account,
        )
        atomic_write(self.file, json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"))

    def add_game(self, name: str, key: str | None = None) -> str:
        name = name.strip()
        if not name or len(name.encode("utf-8")) > 100 or any(ord(c) < 32 for c in name):
            raise ValueError("请输入有效游戏名，长度不超过 100 个 UTF-8 字节。")
        if any(k != key and v.casefold() == name.casefold() for k, v in self.games.items()):
            raise ValueError("已经有同名游戏。")
        if key is not None and key not in self.games:
            raise ValueError("找不到这款游戏。")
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
            raise ValueError("无效的模板编号。")
        return self.root / "templates" / (item["id"] + ".png")

    def add_crop(self, key: str, role: str, frame: np.ndarray, rect) -> None:
        if role in ("idle", "launch"):
            key = ""
        if role not in ROLES or (role not in ("idle", "launch") and key not in self.games):
            raise ValueError("请先添加游戏。")
        _validate_rect(rect)
        x, y, w, h = rect
        height, width = frame.shape[:2]
        crop = frame[
            round(y * height) : round((y + h) * height), round(x * width) : round((x + w) * width)
        ]
        if min(crop.shape[:2]) < 12 or cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).std() < 7:
            raise ValueError("该区域太小或接近纯色。请框住清晰、有辨识度的图案。")
        ok, data = cv2.imencode(".png", crop)
        if not ok:
            raise ValueError("无法编码模板。")
        item = dict(id=uuid4().hex, game=key, role=role, rect=list(rect))
        image = self.image_path(item)
        atomic_write(image, data.tobytes())
        self.items.append(item)
        try:
            self.save()
        except Exception:
            self.items.pop()
            image.unlink(missing_ok=True)
            raise

    def remove(self, *, game: str | None = None, template: str | None = None):
        if (game is None) == (template is None):
            raise ValueError("请选择一项。")
        old = self.games.copy(), self.items
        if game is not None:
            self.games.pop(game)
        drop = [t for t in self.items if t["game"] == game or t["id"] == template]
        self.items = [t for t in self.items if t not in drop]
        try:
            self.save()
        except Exception:
            self.games, self.items = old
            raise
        for item in drop:
            self.image_path(item).unlink(missing_ok=True)

    def load_templates(self) -> list[Template]:
        result = []
        for t in self.items:
            path = self.image_path(t)
            image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"模板图片损坏：{path.name}")
            result.append(Template(t["game"], t["role"], image, tuple(t["rect"])))
        return result
