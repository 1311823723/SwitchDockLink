"""Review and register several HOME tiles from one frozen local frame."""

import cv2
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .catalog import PRESETS
from .grid import detect_tiles
from .home import find_badge, region, suggest
from .i18n import tr
from .prints import PRINTS
from .titles import search_key, search_terms, title
from .widgets import Picture, button, label, name_box, to_pixmap


class PresetDialog(QDialog):
    """Activate a few preset IDs, separately from the complete offline search index."""

    def __init__(self, parent, library, suggestions=None, frame=None):
        super().__init__(parent)
        self.library = library
        self.keys = []
        self.resize(690, 590)
        self.setWindowTitle(tr("主流预设"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = tr("主流预设  ·  {0} 款", len(PRESETS))
        help_text = tr(
            "勾选常玩的游戏。首次使用需在 HOME 批量录入中保存一次「正在游玩」标记。"
            "预设使用图标指纹，地区封面不同时可补录本机图标。"
        )
        if suggestions:
            heading = tr("图标被遮挡  ·  {0} 款候选", len(suggestions))
            help_text = tr(
                "仅根据露出的部分推荐，请核对后勾选。这里只启用预设，不保存画面。"
                "退出用户选择面板，回到完整 HOME 后可录入其他图标和运行标记。"
            )
        layout.addWidget(label(heading, "pageTitle"))
        layout.addWidget(label(help_text, "muted", True))
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            tr("在候选中搜索")
            if suggestions
            else tr("搜索简繁中文、英文、日文或简称，例如 王泪、MKW、动森")
        )
        layout.addWidget(self.search)
        self.entries = QListWidget()
        self.entries.setIconSize(QSize(96, 34))
        layout.addWidget(self.entries, 1)
        enabled = set(library.presets.values())
        catalog = {p.name: p for p in PRESETS}
        for name in suggestions or catalog:
            p = catalog[name]
            text = title(p.name)
            if text != p.english:
                text += f"    ·    {p.english}"
            saved = p.name in enabled
            item = QListWidgetItem((tr("已启用    ") if saved else "") + text)
            item.setData(Qt.UserRole, p.name)
            item.setData(Qt.UserRole + 1, search_terms(p))
            item.setToolTip(library.display_name(p.name))
            if suggestions:
                strip = region(frame, suggestions[name])
                # The picker dims the background. Only brighten the local thumbnail.
                preview = cv2.normalize(strip, None, 0, 255, cv2.NORM_MINMAX)
                item.setIcon(QIcon(to_pixmap(preview)))
            if saved:
                item.setFlags(Qt.NoItemFlags)
            else:
                item.setCheckState(Qt.Unchecked)
            self.entries.addItem(item)
        self.note = label(tr("只添加到本地库。请在 Steam 设置中单独更新快捷方式。"), "muted", True)
        bar = QHBoxLayout()
        bar.addWidget(self.note, 1)
        bar.addWidget(button(tr("取消"), self.reject))
        self.save_btn = button(tr("启用所选"), self.commit, "primary")
        bar.addWidget(self.save_btn)
        layout.addLayout(bar)
        self.search.textChanged.connect(self.filter)
        self.entries.itemChanged.connect(self.refresh)
        self.refresh()
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)

    def items(self):
        return (self.entries.item(i) for i in range(self.entries.count()))

    def filter(self, text):
        needle = search_key(text)
        for item in self.items():
            item.setHidden(needle not in item.data(Qt.UserRole + 1))

    def chosen(self):
        return [item.data(Qt.UserRole) for item in self.items() if item.checkState() == Qt.Checked]

    def refresh(self):
        n = len(self.chosen())
        self.save_btn.setEnabled(n > 0)
        self.save_btn.setText(tr("启用所选 ({0})", n))

    def commit(self):
        try:
            self.keys = self.library.add_presets(self.chosen())
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))
            return
        self.accept()


class _Sheet(Picture):
    def __init__(self, frame):
        super().__init__(True)
        self.display(frame)
        self.boxes = []
        self.badge = None

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        area = self.box()
        for i, rect in enumerate([*self.boxes, self.badge]):
            if rect is None:
                continue
            x, y, w, h = rect
            box = QRect(
                area.x() + round(x * area.width()),
                area.y() + round(y * area.height()),
                round(w * area.width()),
                round(h * area.height()),
            )
            badge = i == len(self.boxes)
            color = QColor("#ffbf45" if badge else "#3059df")
            p.setPen(QPen(color, 2))
            p.drawRect(box)
            if not badge:
                tag = QRect(box.x(), box.y(), 22, 22)
                p.fillRect(tag, color)
                p.setPen(Qt.white)
                p.drawText(tag, Qt.AlignCenter, str(i + 1))
        p.end()


class HomeDialog(QDialog):
    def __init__(self, parent, frame, library):
        super().__init__(parent)
        self.frame = frame
        self.library = library
        self.has_badge = any(t["role"] == "badge" for t in library.items)
        self.rows = []
        self.keys = []
        self.setWindowTitle(tr("HOME 批量录入"))
        screen = self.screen().availableGeometry()
        self.resize(min(1100, screen.width() - 48), min(660, screen.height() - 80))
        main = QVBoxLayout(self)
        main.setContentsMargins(20, 18, 20, 18)
        main.setSpacing(12)
        main.addWidget(label(tr("从 HOME 录入游戏"), "pageTitle"))
        main.addWidget(
            label(
                tr(
                    "先启动任意游戏，按 HOME 保留「正在游玩」标记。核对蓝框中的图标和右侧名称，只勾选要保存的游戏。"
                ),
                "muted",
                True,
            )
        )
        body = QHBoxLayout()
        body.setSpacing(16)
        main.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 1)
        self.sheet = _Sheet(frame)
        left.addWidget(self.sheet, 1)
        left.addWidget(
            label(
                tr("漏掉图标时，拖框选中整个正方形。运行标记只框图标下方的完整文字和底色。"),
                "tiny",
                True,
            )
        )
        actions = QHBoxLayout()
        actions.addWidget(button(tr("选区加为图标"), self.manual_icon))
        actions.addWidget(button(tr("选区设为运行标记"), self.manual_badge))
        actions.addStretch()
        left.addLayout(actions)

        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(376)
        right = QVBoxLayout(card)
        right.setContentsMargins(14, 14, 14, 14)
        right.setSpacing(8)
        body.addWidget(card)
        right.addWidget(label(tr("游戏名称  ·  {0} 款离线预设", len(PRESETS)), "strong"))
        right.addWidget(label(tr("可用四种语言搜索，也可直接填写好友看到的名称。"), "tiny", True))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea, QWidget#entries {background:white;}")
        entries = QWidget()
        entries.setObjectName("entries")
        self.fields = QVBoxLayout(entries)
        self.fields.setContentsMargins(0, 0, 6, 0)
        self.fields.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(entries)
        right.addWidget(self.scroll, 1)
        right.addWidget(label(tr("通用运行标记"), "strong"))
        badge_row = QHBoxLayout()
        self.use_badge = QCheckBox(tr("保存这个标记"))
        self.use_badge.setEnabled(False)
        self.badge_view = label()
        badge_row.addWidget(self.use_badge)
        badge_row.addWidget(self.badge_view)
        badge_row.addStretch()
        right.addLayout(badge_row)
        self.tip = label(
            tr("已校准，可沿用本机标记。")
            if self.has_badge
            else tr("可先保存图标。首次识别前需用带「正在游玩」的 HOME 画面校准一次标记。"),
            "muted",
            True,
        )
        right.addWidget(self.tip)
        footer = QHBoxLayout()
        self.note = label(
            tr("只保存在本机。保存后请检查空闲模板和 Steam 快捷方式。"), "muted", True
        )
        footer.addWidget(self.note, 1)
        self.badge_only = button(tr("仅保存标记"), self.save_badge)
        self.badge_only.setEnabled(False)
        self.use_badge.toggled.connect(self.badge_only.setEnabled)
        footer.addWidget(self.badge_only)
        footer.addWidget(button(tr("取消"), self.reject))
        self.save_btn = button(tr("保存所选"), self.commit, "primary")
        footer.addWidget(self.save_btn)
        main.addLayout(footer)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        boxes = detect_tiles(frame)
        for rect in boxes:
            self.add_row(rect)
        if not boxes:
            self.note.setText(
                tr("未定位到完整的一排图标。请框选单个图标，再点「选区加为图标」，可重复操作。")
            )
        found = [(rect, r) for rect in boxes if (r := find_badge(frame, rect))]
        if len(found) == 1:
            self.suggest_badge(*found[0])

    def add_row(self, rect):
        self.sheet.boxes.append(rect)
        crop = region(self.frame, rect)
        row = QHBoxLayout()
        check = QCheckBox(str(len(self.rows) + 1))
        row.addWidget(check)
        preview = label()
        preview.setPixmap(
            to_pixmap(crop).scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        row.addWidget(preview)
        name = name_box(self.library)
        name.currentTextChanged.connect(lambda text: check.setChecked(bool(text.strip())))
        guessed = suggest(crop, PRINTS)
        if guessed:
            name.setCurrentText(self.library.display_name(guessed))
        row.addWidget(name, 1)
        self.fields.addLayout(row)
        self.rows.append((check, name, rect))
        self.sheet.start = self.sheet.end = None
        self.sheet.update()

    def manual_icon(self):
        rect = self.sheet.selection()
        if not rect:
            self.note.setText(tr("请先拖框选中一个完整的游戏图标。"))
            return
        h, w = self.frame.shape[:2]
        width, height = rect[2] * w, rect[3] * h
        if min(width, height) < 32 or not 0.82 <= width / height <= 1.2:
            self.note.setText(tr("请沿图标四边框选一个完整正方形，避开外侧的高亮边框。"))
            return
        self.add_row(rect)
        self.rows[-1][1].setFocus()
        self.note.setText(tr("已加到列表末尾。请填写名称，可继续框选下一个图标。"))
        if self.sheet.badge is None and (badge := find_badge(self.frame, rect)):
            self.suggest_badge(rect, badge)

    def suggest_badge(self, tile, rect):
        confident = find_badge(self.frame, tile, require_edge=True) == rect
        self.show_badge(rect, confident and not self.has_badge)
        if not confident:
            self.tip.setText(tr("标记边缘与封面相近。请确认小图是系统的运行标记后，手动勾选保存。"))

    def show_badge(self, rect, checked):
        self.sheet.badge = rect
        self.sheet.start = self.sheet.end = None
        self.sheet.update()
        self.use_badge.setEnabled(True)
        self.use_badge.setChecked(checked)
        self.badge_view.setPixmap(
            to_pixmap(region(self.frame, rect)).scaled(
                148, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )
        self.tip.setText(tr("请确认黄框内是「正在游玩」等运行标记。每种语言和布局只需校准一次。"))

    def manual_badge(self):
        rect = self.sheet.selection()
        if not rect or rect[2] < 0.03 or rect[3] < 0.03:
            self.note.setText(tr("请框选图标下方完整的运行标记文字，并保留少量底色。"))
            return
        self.show_badge(rect, True)
        self.note.setText(tr("请核对右下方标记预览。只需保存一次，所有图标共用。"))

    def save_badge(self):
        if self.use_badge.isChecked():
            self._save([], self.sheet.badge)

    def commit(self):
        games = [(box.currentText(), rect) for check, box, rect in self.rows if check.isChecked()]
        badge = self.sheet.badge if self.use_badge.isChecked() else None
        self._save(games, badge)

    def _save(self, games, badge):
        try:
            self.keys = self.library.add_home(self.frame, games, badge)
        except (ValueError, OSError, cv2.error) as exc:
            self.note.setText(str(exc))
            return
        self.accept()
