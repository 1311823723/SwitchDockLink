"""Small Qt components shared by the preview and template editor."""

import numpy as np
from PySide6.QtCore import QLibraryInfo, QLocale, QRect, Qt, QTranslator
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCompleter,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .brand import ASSETS
from .catalog import PRESETS
from .i18n import Message, language, set_language, tr, translated
from .library import ROLES, SHARED_ROLES
from .titles import search_key, search_terms

STYLE = """
QWidget {color:#1b2a42; font: 10pt "Microsoft YaHei UI"; }
QMainWindow, QDialog {background:#f3f6fa}
QFrame#card {background:white; border:1px solid #dce4ee; border-radius:13px;}
QLabel#pageTitle {font-size:21px; font-weight:bold}
QLabel#strong {font-size:16px; font-weight:bold;}
QLabel#muted {color:#536882; font-size:13px}
QLabel#tiny {color:#637694; font-size:12px;}
QLabel#pill {background:#e3eaff; color:#234dba; padding:6px 12px; border-radius:12px; font-weight:bold;}
QPushButton {background:white; border:1px solid #d3deeb; border-radius:7px;
    padding:7px 13px; min-height:20px; font-weight:500}
QPushButton:hover {background:#edf3ff; border-color:#bacbf1;}
QPushButton:pressed {background:#dce7fa;}
QPushButton#primary {background:#3059df;color:white;border:1px solid #3059df;font-weight:bold;}
QPushButton#primary:hover {background:#1c42ba;}
QPushButton#danger {color:#b53145;}
QPushButton#riskLink {color:#995011; background:transparent; border:0; padding:2px 0;}
QPushButton#riskLink:hover {color:#703306; text-decoration:underline;}
QPushButton:disabled, QPushButton#primary:disabled {color:#92a1b6;background:#eef2f8;border-color:#e1e8f3;}
QLineEdit,QComboBox,QListWidget,QTextEdit {background:white; border:1px solid #d5dfec;
    border-radius:7px; selection-color:#173d9d; selection-background-color:#e2ebff;}
QLineEdit,QComboBox {padding:6px 9px; min-height:23px;}
QListWidget {padding:4px;outline:none;}
QListWidget::item {padding:9px 7px;border-radius:5px;}
QListWidget::item:selected {background:#e6eeff;color:#183eaf;}
QCheckBox {spacing:8px;}
QCheckBox:disabled {color:#7a899e;}
QCheckBox::indicator {width:16px;height:16px;}
QFrame#bar {background:#13233e;border:0;}
QLabel#brand {color:#ffffff;font: bold 17px "Segoe UI";}
QPushButton#nav {color:#b6c5dd;background:transparent;border:0;padding:10px 13px; font-size:14px;}
QPushButton#nav:checked {color:white;background:#2d4163;}
QPushButton#nav:hover {color:white;}
QLabel#version {color:#a0b4d6;font:12px "Segoe UI";}
QComboBox#language {background:#233654; color:#f4f7fc; border:1px solid #506480;
    padding:4px 8px; border-radius:7px; min-height:22px; font-size:13px;}
QComboBox#language:hover, QComboBox#language:focus {border-color:#a3c1ff;}
QComboBox::drop-down {border:0; width:24px;}
QComboBox::down-arrow {image:url("@CHEVRON@"); width:10px; height:7px;}
QComboBox#language QAbstractItemView {background:white; color:#1b2a42; selection-background-color:#e2ebff; selection-color:#173d9d;}
QLabel#footer {color:#4d6485;font-size:12px;}
QProgressBar {background:#e8eef7;border:0;border-radius:3px; min-height:6px;max-height:6px;}
QProgressBar::chunk {background:#14ad9a;border-radius:3px;}
QToolTip {background:#192b47;color:white;border:none;padding:5px;}
""".replace("@CHEVRON@", (ASSETS / "chevron.svg").as_posix())


UI_FONTS = {
    "zh_CN": "Microsoft YaHei UI",
    "en": "Segoe UI",
    "ja": "Yu Gothic UI",
    "zh_TW": "Microsoft JhengHei UI",
}


def apply_language(code: str):
    """Switch Qt's own standard buttons, app fonts and local strings together."""
    app = QApplication.instance()
    set_language(code)
    QLocale.setDefault(QLocale(code))
    previous = getattr(app, "_docklink_translator", None)
    if previous is not None:
        app.removeTranslator(previous)
        previous.deleteLater()
    app._docklink_translator = None
    if code != "en":
        translator = QTranslator(app)
        if translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            app._docklink_translator = translator
    app.setStyleSheet(STYLE.replace("Microsoft YaHei UI", UI_FONTS[code]))


class Caption(QLabel):
    """Retain only localized messages. Never use displayed text as a translation key."""

    def setText(self, text):
        self.message = text if isinstance(text, Message) else None
        super().setText(translated(text))

    def retranslate(self):
        if self.message is not None:
            self.setText(self.message)


def label(text="", kind="", wrap=False):
    obj = Caption()
    obj.setText(text)
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(kind)
    obj.setWordWrap(wrap)
    return obj


def button(text, action, kind=""):
    b = QPushButton(text)
    b.message = text
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda _checked=False: action())
    return b


def to_pixmap(frame: np.ndarray):
    frame = np.ascontiguousarray(frame)
    h, w = frame.shape[:2]
    return QPixmap.fromImage(
        QImage(frame.data, w, h, frame.strides[0], QImage.Format_BGR888).copy()
    )


class Picture(QWidget):
    def __init__(self, selectable=False):
        super().__init__()
        self.pix = None
        self.selectable = selectable
        self.start = self.end = None
        self.setMinimumSize(280, 170)
        if selectable:
            self.setCursor(Qt.CrossCursor)

    def display(self, frame):
        self.pix = None if frame is None else to_pixmap(frame)
        self.update()

    def box(self):
        if not self.pix:
            return self.rect()
        size = self.pix.size().scaled(self.size(), Qt.KeepAspectRatio)
        r = QRect(0, 0, size.width(), size.height())
        r.moveCenter(self.rect().center())
        return r

    def selection(self):
        if self.start is None or self.end is None:
            return None
        x, y = self.start
        x2, y2 = self.end
        return min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y)

    def relative(self, pos):
        r = self.box()
        return tuple(
            min(1, max(0, v))
            for v in ((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
        )

    def mousePressEvent(self, e):
        if (
            self.selectable
            and self.box().contains(e.position().toPoint())
            and e.button() == Qt.LeftButton
        ):
            self.start = self.end = self.relative(e.position())
            self.update()

    def mouseMoveEvent(self, e):
        if self.start and e.buttons() & Qt.LeftButton:
            self.end = self.relative(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        if self.start and e.button() == Qt.LeftButton:
            self.end = self.relative(e.position())
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#112038"))
        p.drawRoundedRect(self.rect(), 10, 10)
        r = self.box()
        if self.pix:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(r, self.pix)
            if self.selection():
                x, y, w, h = self.selection()
                sel = QRect(
                    round(r.x() + x * r.width()),
                    round(r.y() + y * r.height()),
                    round(w * r.width()),
                    round(h * r.height()),
                )
                p.setPen(QPen(QColor("#62efcf"), 2))
                p.setBrush(QColor(24, 213, 181, 36))
                p.drawRect(sel)
        else:
            cx, cy = r.center().x(), r.center().y() - 24
            p.setPen(QPen(QColor("#23344d"), 1))
            for dx in range(-7, 8):
                for dy in range(-3, 3):
                    p.drawPoint(cx + dx * 26, cy + dy * 26)
            self.windowIcon().paint(p, QRect(cx - 40, cy - 43, 80, 80))
            p.setPen(QColor("#f2f6ff"))
            p.setFont(QFont(UI_FONTS[language()], 12, QFont.DemiBold))
            p.drawText(r.translated(0, 23), Qt.AlignCenter, tr("采集已关闭"))
            p.setPen(QColor("#9faec7"))
            p.setFont(QFont(UI_FONTS[language()], 9))
            p.drawText(r.translated(0, 52), Qt.AlignCenter, tr("可先试用演示，或导入一张截图"))
        p.end()


class _NameCompleter(QCompleter):
    def splitPath(self, text):
        return [search_key(text)]

    def pathFromIndex(self, index):
        return index.data(Qt.DisplayRole)


def name_box(library):
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(10)
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.NoInsert)
    search_role = Qt.UserRole + 1
    for key, name in library.games.items():
        box.addItem(name, key)
        box.setItemData(box.count() - 1, search_key(name), search_role)
    for p in PRESETS:
        name = library.display_name(p.name)
        i = box.findText(name)
        if i < 0:
            i = box.count()
            box.addItem(name)
        box.setItemData(i, search_key(name) + " " + search_terms(p), search_role)
        box.setItemData(i, p.english, Qt.ToolTipRole)
    comp = _NameCompleter(box.model(), box)
    comp.setCompletionRole(search_role)
    comp.setCaseSensitivity(Qt.CaseInsensitive)
    comp.setFilterMode(Qt.MatchContains)
    comp.setCompletionMode(QCompleter.PopupCompletion)
    box.setCompleter(comp)
    box.setCurrentIndex(-1)
    box.lineEdit().setPlaceholderText(tr("搜索预设或输入自定义名称"))
    return box


class CropDialog(QDialog):
    def __init__(self, parent, frame, library, key=None):
        super().__init__(parent)
        self.setWindowTitle(tr("从画面添加识别模板"))
        self.resize(850, 610)
        self.library = library
        self.frame = frame
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        bar = QHBoxLayout()
        self.game = name_box(library)
        if key in library.games:
            self.game.setCurrentIndex(self.game.findData(key))
        else:
            self.game.setCurrentIndex(-1)
        self.role = QComboBox()
        for k, (name, _) in ROLES.items():
            self.role.addItem(tr(name), k)
        bar.addWidget(label(tr("游戏")))
        bar.addWidget(self.game, 2)
        bar.addWidget(label(tr("模板用途")))
        bar.addWidget(self.role, 1)
        layout.addLayout(bar)
        self.tip = label("", "muted", True)
        layout.addWidget(self.tip)
        self.picture = Picture(True)
        self.picture.display(frame)
        layout.addWidget(self.picture, 1)
        row = QHBoxLayout()
        self.note = label(tr("在画面上按住鼠标左键拖出一个矩形。"), "muted", True)
        row.addWidget(self.note, 1)
        row.addWidget(button(tr("取消"), self.reject))
        row.addWidget(button(tr("保存选区"), self.commit, "primary"))
        layout.addLayout(row)
        self.role.currentIndexChanged.connect(self.update_tip)
        self.update_tip()

    def update_tip(self):
        role = self.role.currentData()
        self.tip.setText(tr(ROLES[role][1]))
        self.game.setEnabled(role not in SHARED_ROLES)

    def commit(self):
        role = self.role.currentData()
        rect = self.picture.selection()
        if not rect:
            self.note.setText(tr("请先框选要识别的区域。"))
            return
        new_key = None
        try:
            key = ""
            if self.game.isEnabled():
                name = self.game.currentText().strip()
                key = next(
                    (k for k, n in self.library.games.items() if n.casefold() == name.casefold()),
                    None,
                )
                if key is None:
                    new_key = key = self.library.add_game(name)
            self.library.add_crop(key, role, self.frame, rect)
        except (OSError, ValueError) as exc:
            if new_key:
                self.library.remove(game=new_key)
            self.note.setText(str(exc))
            return
        self.accept()

    def set_history(self, frames):
        if len(frames) < 2:
            return
        from PySide6.QtWidgets import QSlider

        controls = QHBoxLayout()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, len(frames) - 1)
        slider.setValue(len(frames) - 1)
        count = label(tr("最新一帧"), "tiny")

        def seek(n):
            self.frame = frames[n]
            self.picture.start = self.picture.end = None
            self.picture.display(self.frame)
            count.setText(tr("第 {0} / {1} 帧", n + 1, len(frames)))

        slider.valueChanged.connect(seek)
        controls.addWidget(label(tr("最近画面"), "muted"))
        controls.addWidget(slider, 1)
        controls.addWidget(count)
        self.layout().insertLayout(3, controls)
