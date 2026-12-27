"""Opt-in Bluetooth batch wizard. All inputs are frames from the existing capture."""

from __future__ import annotations

import threading
from time import monotonic

import cv2
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..home import suggest
from ..i18n import tr
from ..prints import PRINTS
from ..scan import Navigator, features, pairing_page, same_art
from ..widgets import Picture, button, label, name_box, to_pixmap
from . import runtime
from .session import Session


class Names(QStyledItemDelegate):
    """Create a searchable catalog combo only while editing a title."""

    def __init__(self, table, library):
        super().__init__(table)
        self.library = library

    def createEditor(self, parent, option, index):
        editor = name_box(self.library)
        editor.setParent(parent)
        return editor

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data() or "")
        editor.lineEdit().selectAll()

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip())


class ScanDialog(QDialog):
    started = Signal()
    ended = Signal()
    event_received = Signal(str, object)
    found = Signal(object, str)

    def __init__(self, parent, library):
        super().__init__(parent)
        self.library = library
        self.worker = self.nav = None
        self._detecting = False
        self._dismissed = False
        self.stage = "idle"
        self.error = ""
        self.exit_requested = False
        self.keys = []
        self.frames = 0
        self.received = 0
        self.mode = "home"
        self.setWindowTitle(tr("蓝牙自动遍历  ·  实验功能"))
        self.resize(770, 615)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        title = QHBoxLayout()
        self.title = label(tr("蓝牙批量录入"), "pageTitle")
        title.addWidget(self.title, 1)
        self.counter = label(tr("尚未接管蓝牙"), "pill")
        title.addWidget(self.counter)
        layout.addLayout(title)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.setup = QWidget()
        setup = QVBoxLayout(self.setup)
        setup.setContentsMargins(0, 0, 0, 0)
        setup.setSpacing(12)
        setup.addWidget(label(tr("1   选择遍历范围"), "strong"))
        self.scope = QComboBox()
        self.scope.addItem(tr("HOME 游戏栏  ·  自动返回并左右遍历最近游戏"), "home")
        self.scope.addItem(tr("查看更多  ·  手动打开一次游戏列表，再自动逐行向下遍历"), "grid")
        setup.addWidget(self.scope)
        setup.addWidget(label(tr("2   选择临时借用的 USB 蓝牙适配器"), "strong"))
        devices = QHBoxLayout()
        self.radios = QComboBox()
        self.radios.addItem(tr("点击右侧检测可用设备"))
        devices.addWidget(self.radios, 1)
        self.detect_btn = button(tr("检测蓝牙"), self.detect)
        devices.addWidget(self.detect_btn)
        setup.addLayout(devices)
        setup.addWidget(label(tr("3   等程序提示后进入 HOME → 手柄 → 更改握法／顺序"), "strong"))
        setup.addWidget(
            label(
                tr(
                    "停留在 L＋R 配对页。程序只发送配对、返回、HOME 和方向键。扫描完成后先恢复蓝牙，再由你核对和保存图标。"
                ),
                "muted",
                True,
            )
        )
        setup.addWidget(
            label(
                tr(
                    "首次下载约 620 MB，之后复用已校验的缓存。Windows 会请求管理员授权以临时转接 USB。"
                    "所选适配器上的耳机、鼠标等会断开，请准备有线输入设备。结束后外设可能需要手动重连。"
                    "扫描期间暂停 Steam 同步，结束后需自行重新勾选。"
                ),
                "muted",
                True,
            )
        )
        self.consent = QCheckBox(tr("确认所选适配器，允许本次临时独占并下载缺少的组件"))
        setup.addWidget(self.consent)
        setup.addStretch()
        self.stack.addWidget(self.setup)
        self.preview = Picture()
        self.stack.addWidget(self.preview)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            [tr("保存 / 图标"), tr("游戏名称   ·   双击可搜索或输入"), tr("来源")]
        )
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 125)
        self.table.setColumnWidth(2, 125)
        self.table.setIconSize(QSize(54, 54))
        self.table.verticalHeader().setDefaultSectionSize(64)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegateForColumn(1, Names(self.table, library))
        self.table.itemChanged.connect(self.edited)
        self.stack.addWidget(self.table)
        self.note = label(
            tr("仅本次授权有效。关闭窗口或结束遍历后，蓝牙控制会自动关闭。"), "muted", True
        )
        layout.addWidget(self.note)
        buttons = QHBoxLayout()
        self.cancel_btn = button(tr("关闭"), self.reject)
        self.partial_btn = button(tr("停止并核对"), self.finish)
        self.partial_btn.hide()
        self.grid_btn = button(tr("开始扫网格"), self.grid, "primary")
        self.grid_btn.hide()
        self.start_btn = button(tr("开始自动遍历"), self.begin, "primary")
        self.start_btn.setEnabled(False)
        self.save_btn = button(tr("保存勾选项"), self.commit, "primary")
        self.save_btn.hide()
        buttons.addWidget(self.cancel_btn)
        buttons.addStretch()
        for b in (self.partial_btn, self.grid_btn, self.start_btn, self.save_btn):
            buttons.addWidget(b)
        layout.addLayout(buttons)
        for b in self.findChildren(type(self.start_btn)):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.consent.toggled.connect(self.can_start)
        self.radios.currentIndexChanged.connect(self.device_changed)
        self.found.connect(self.show_devices, Qt.QueuedConnection)
        self.event_received.connect(self.receive, Qt.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.setInterval(220)
        self.timer.timeout.connect(self.heartbeat)
        self.can_start()

    def permitted(self):
        parent = self.parent()
        return (
            not self._dismissed
            and self.stage == "idle"
            and parent is not None
            and parent.bluetooth_allowed()
        )

    def device_changed(self):
        self.consent.setChecked(False)
        self.can_start()

    def detect(self):
        if not self.permitted() or self._detecting:
            return
        self._detecting = True
        self.radios.clear()
        self.can_start()
        self.note.setText(tr("正在读取本机可用 USB 蓝牙适配器。此步骤不会断开设备。"))

        def run():
            if self._dismissed:
                return
            try:
                result, error = runtime.adapters(), ""
            except Exception as exc:
                result, error = [], str(exc)
            try:
                self.found.emit(result, error)
            except RuntimeError:
                pass  # User closed the dialog.

        threading.Thread(target=run, daemon=True).start()

    def show_devices(self, devices, error):
        self._detecting = False
        self.radios.clear()
        self.can_start()
        if not self.permitted():
            return
        if not devices:
            self.radios.addItem(tr("没有可用适配器"))
            self.note.setText(error or tr("未找到状态正常的 USB 蓝牙。可继续用 HOME 批量录入。"))
            return
        if len(devices) > 1:
            self.radios.addItem(tr("请选择本次使用的蓝牙"))
        for i, d in enumerate(devices, 1):
            self.radios.addItem(f"{i}  {d.name}  ·  {d.hardware}", d)
        self.note.setText(tr("请确认选中的设备。检测本身不会断开蓝牙。"))
        self.can_start()

    def can_start(self):
        ready = self.permitted() and not self._detecting
        chosen = ready and self.radios.currentData() is not None
        self.detect_btn.setEnabled(ready)
        self.radios.setEnabled(ready and self.radios.count() > 0)
        self.consent.setEnabled(chosen)
        self.start_btn.setEnabled(chosen and self.consent.isChecked())

    def begin(self):
        if (
            not self.permitted()
            or self._detecting
            or self.worker
            or not self.consent.isChecked()
            or self.radios.currentData() is None
        ):
            return
        self.stage = "preparing"
        self.can_start()
        self.started.emit()
        self.mode = self.scope.currentData()
        self.exit_requested = False
        self.error = ""
        self.frames = 0
        self.received = monotonic()
        self.nav = None
        self.stack.setCurrentWidget(self.preview)
        self.start_btn.hide()
        self.title.setText(tr("准备手柄连接"))
        self.note.setText(tr("正在准备临时组件…"))
        self.cancel_btn.setText(tr("取消并恢复"))
        self.worker = Session(
            self.library.root / "bluetooth-v1", self.radios.currentData(), self.event_received.emit
        )
        self.timer.start()
        self.worker.start()

    def heartbeat(self):
        if not self.worker:
            return
        now = monotonic()
        self.worker.pulse_at = now
        if self.worker.stop.is_set():
            return
        if now - self.received > 3:
            self.finish(tr("未收到新的采集卡画面，已停止遍历。"))
        elif self.nav:
            try:
                self.nav.check(now)
            except ValueError as exc:
                self.finish(str(exc))

    def receive(self, stage, data):
        if stage == "closed":
            self.closed(*data)
            return
        if not self.worker or (self.worker.stop.is_set() and stage != "restoring"):
            return
        if stage == "released":
            if self.nav:
                try:
                    self.nav.released(data, monotonic())
                except ValueError as exc:
                    self.finish(str(exc))
            return
        self.stage = stage
        self.note.setText(data)
        if stage == "check":
            self.frames = 0
        elif stage == "leasing":
            self.counter.setText(tr("正在转接蓝牙"))
        elif stage == "pairing":
            self.counter.setText(tr("配对中"))
        elif stage == "paired":
            self.nav = Navigator(self.mode, monotonic())
            self.title.setText(tr("正在遍历游戏"))
        elif stage == "restoring":
            self.title.setText(tr("正在恢复蓝牙"))
            self.counter.setText(tr("等待 Windows 确认"))
            self.partial_btn.hide()
            self.grid_btn.hide()

    def on_frame(self, frame):
        if not self.worker or self.worker.stop.is_set():
            return
        self.received = monotonic()
        self.preview.display(frame)
        try:
            if self.stage == "check" and not self.worker.attach.is_set():
                self.frames = self.frames + 1 if pairing_page(frame) else 0
                if self.frames >= 2:
                    self.worker.attach.set()
            if self.stage != "paired" or not self.nav:
                return
            key = self.nav.feed(frame, self.received)
            if key:
                self.worker.commands.put_nowait(key)
            self.counter.setText(tr("已收集 {0} 个图标", len(self.nav.icons)))
            self.note.setText(self.nav.message)
            self.partial_btn.setVisible(bool(self.nav.icons))
            self.grid_btn.setVisible(self.nav.phase == "manual")
            if self.nav.done:
                self.finish()
        except Exception as exc:
            self.finish(str(exc) or tr("无法确认菜单，已停止遍历。"))

    def grid(self):
        if (
            self.nav
            and self.nav.phase == "manual"
            and self.worker
            and not self.worker.stop.is_set()
        ):
            self.grid_btn.hide()
            self.nav.start_grid(monotonic())

    def finish(self, error=""):
        if not self.worker:
            return
        if error:
            self.error = error
        self.worker.stop.set()
        self.partial_btn.hide()
        self.grid_btn.hide()
        self.note.setText(tr("正在停止移动并清理临时环境，请稍候…"))

    def closed(self, error, code):
        self.timer.stop()
        self.worker = None
        self.stage = "closed"
        self.ended.emit()
        self.consent.setChecked(False)
        self.radios.clear()
        self.can_start()
        self.preview.display(None)
        self.cancel_btn.setText(tr("关闭"))
        self.partial_btn.hide()
        self.grid_btn.hide()
        if code == 20:
            self.counter.setText(tr("请检查蓝牙"))
        elif code == 0:
            self.counter.setText(tr("已归还蓝牙"))
        else:
            self.counter.setText(tr("遍历已停止"))
        if self.exit_requested and code != 20:
            super().reject()
            return
        error = error or self.error
        if self.nav and self.nav.icons and code == 0:
            self.review(error)
        else:
            self.title.setText(tr("未保存任何图标"))
            self.stack.setCurrentWidget(self.setup)
            self.scope.setEnabled(False)
            self.radios.addItem(tr("本次授权已结束。请关闭窗口，重新勾选「启用蓝牙控制」。"))
            self.note.setText(
                error or tr("没有采集到可用图标，请确认 HOME 有至少两款完整可见的游戏。")
            )
            self.start_btn.hide()

    def review(self, error):
        self.stack.setCurrentWidget(self.table)
        self.start_btn.hide()
        self.title.setText(tr("核对 {0} 个游戏图标", len(self.nav.icons)))
        self.cancel_btn.setText(tr("放弃本次录入"))
        self.save_btn.show()
        self.note.setText(
            (error + tr(" 以下是已采集的部分图标。") if error else "")
            + tr("只保存勾选的图标。未识别的游戏可手动命名，已有图标默认跳过。")
        )
        local = []
        try:
            local = [
                (t.image, features(t.image), self.library.games[t.game_id])
                for t in self.library.load_templates()
                if t.role == "icon"
            ]
        except (OSError, ValueError, cv2.error) as exc:
            self.note.setText(tr("读取已有模板失败，请检查游戏库。{0}", exc))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.nav.icons))
        names = set()
        try:
            for i, icon in enumerate(self.nav.icons):
                old = {
                    name
                    for image, sig, name in local
                    if same_art(icon.image, image, icon.signature, sig)
                }
                guess = suggest(icon.image, PRINTS)
                name = (
                    next(iter(old))
                    if len(old) == 1
                    else (self.library.display_name(guess) if guess else "")
                )
                box = QTableWidgetItem(QIcon(to_pixmap(icon.image)), "")
                box.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                repeated = bool(name and name.casefold() in names)
                if name:
                    names.add(name.casefold())
                box.setCheckState(Qt.Checked if name and not old and not repeated else Qt.Unchecked)
                self.table.setItem(i, 0, box)
                entry = QTableWidgetItem(name)
                entry.setData(Qt.UserRole, name)
                self.table.setItem(i, 1, entry)
                tag = QTableWidgetItem(
                    tr("本地已有") if old else (tr("预设建议") if guess else tr("待命名"))
                )
                if repeated:
                    tag.setText(tr("同名待核对"))
                tag.setData(Qt.UserRole, tag.text())
                tag.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(i, 2, tag)
        finally:
            self.table.blockSignals(False)
        self.edited()

    def edited(self, item=None):
        if item and item.column() == 1:
            tag = self.table.item(item.row(), 2)
            text = item.text().strip()
            tag.setText(
                tag.data(Qt.UserRole)
                if text == item.data(Qt.UserRole)
                else (tr("自定义") if text else tr("待命名"))
            )
            self.table.item(item.row(), 0).setCheckState(
                Qt.Checked if item.text().strip() else Qt.Unchecked
            )
        count = sum(
            self.table.item(i, 0).checkState() == Qt.Checked for i in range(self.table.rowCount())
        )
        self.save_btn.setText(tr("保存勾选项（{0}）", count))
        self.save_btn.setEnabled(bool(count))

    def commit(self):
        if self.worker or not self.nav or self.stack.currentWidget() != self.table:
            return
        games = [
            (self.table.item(i, 1).text(), icon.rect, icon.image)
            for i, icon in enumerate(self.nav.icons)
            if self.table.item(i, 0).checkState() == Qt.Checked
        ]
        try:
            self.keys = self.library.add_icons(games)
        except (ValueError, OSError, cv2.error) as exc:
            self.note.setText(str(exc))
            return
        self.accept()

    def reject(self):
        if self.worker:
            self.exit_requested = True
            self.finish()
            return
        self._dismissed = True
        super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.reject()
            event.ignore()
            return
        super().closeEvent(event)
