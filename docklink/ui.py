"""Application UI. Only a live, explicitly armed session can publish activity."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from time import monotonic

import cv2
import numpy as np
from PySide6.QtCore import (
    QObject,
    QRunnable,
    QSignalBlocker,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import __version__, demo, steam
from .capture import Capture, list_devices
from .enroll import HomeDialog, PresetDialog
from .home import covered_presets
from .i18n import LANGUAGES, PREFERENCE, catalog, error_text, language, tr, translated
from .library import ROLES, Library, atomic_write, holder_path
from .titles import title as preset_title
from .vision import Tracker
from .widgets import Caption, CropDialog, Picture, apply_language, button, label

ERRORS = (ValueError, OSError, steam.SteamError, RuntimeError, cv2.error)


def card():
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(19, 17, 19, 17)
    layout.setSpacing(12)
    return frame, layout


def row(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(10)
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


def confirm(parent, title, message):
    return (
        QMessageBox.question(
            parent, title, message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        == QMessageBox.Yes
    )


class ResultSignal(QObject):
    done = Signal(object, object)


class CheckFrame(QRunnable):
    """Only one frame is in flight, stale results are never applied."""

    def __init__(self, tracker, frame):
        super().__init__()
        self.tracker = tracker
        self.frame = frame
        self.result = ResultSignal()

    def run(self):
        try:
            reading = self.tracker.update(self.frame, monotonic())
        except Exception as exc:
            reading = exc
        self.result.done.emit(self.tracker, reading)


class Window(QMainWindow):
    def __init__(self, library: Library, *, tray=True):
        super().__init__()
        self.lib = library
        self.mode = "off"
        self.last = None
        self.track = None
        self.current = None
        self.job = None
        self.bridge = None
        self.editor = None
        self.scanner = None
        self._bt_acknowledged = False
        self.exit_after_scan = False
        self.demo_timer = QTimer(self)
        self.demo_timer.setInterval(330)
        self.demo_timer.timeout.connect(self.demo_step)
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(4500)
        self.heartbeat.timeout.connect(self.send_status)
        self.capture = Capture(self)
        self.capture.frame.connect(self.new_frame)
        self.capture.failed.connect(self.camera_error)
        self.history = deque(maxlen=24)
        self.tray = None
        self.tray_actions = []
        self.refreshed_devices = False
        self.active_account = None
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1060, screen.width() - 32), min(745, screen.height() - 52))
        self.setMinimumSize(880, 590)
        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("bar")
        nav = QHBoxLayout(bar)
        nav.setContentsMargins(23, 10, 23, 10)
        nav.setSpacing(8)
        logo = label()
        logo.setPixmap(self.windowIcon().pixmap(36, 36))
        nav.addWidget(logo)
        nav.addWidget(label("SwitchDockLink", "brand"))
        nav.addSpacing(12)
        self.tabs = []
        for idx, title in enumerate([tr("监测台"), tr("游戏与模板"), tr("Steam 设置")]):
            b = button(title, lambda i=idx: self.show_page(i), "nav")
            b.setCheckable(True)
            self.tabs.append(b)
            nav.addWidget(b)
        nav.addStretch()
        nav.addWidget(label("v" + __version__, "version"))
        nav.addSpacing(6)
        self.language_box = QComboBox()
        self.language_box.setObjectName("language")
        self.language_box.setMinimumWidth(115)
        for code, native in LANGUAGES.items():
            self.language_box.addItem(native, code)
        self.language_box.setCurrentIndex(self.language_box.findData(language()))
        self.language_box.currentIndexChanged.connect(self.change_language)
        nav.addWidget(self.language_box)
        main.addWidget(bar)
        self.pages = QStackedWidget()
        main.addWidget(self.pages, 1)
        self.build_monitor()
        self.build_library()
        self.build_steam()
        foot = QHBoxLayout()
        foot.setContentsMargins(24, 0, 24, 14)
        self.msg = label(tr("默认关闭采集与同步。演示和导入截图不会发布到 Steam。"), "footer", True)
        foot.addWidget(self.msg, 1)
        if tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray.setToolTip("SwitchDockLink")
            menu = QMenu(self)
            for text, action in (
                (tr("打开控制台"), self.bring_back),
                (tr("停止采集和同步"), self.stop),
                (tr("退出"), self.close),
            ):
                if action == self.close:
                    menu.addSeparator()
                self.tray_actions.append((menu.addAction(text, action), text))
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.tray_click)
            self.tray.show()
            foot.addWidget(button(tr("收起到托盘"), self.hide))
        main.addLayout(foot)
        self.translate_controls()
        self.refresh_library()
        self.show_page(0)
        self.controls()

    def translate_controls(self):
        self.setWindowTitle(tr("SwitchDockLink  ·  采集卡游戏状态"))
        hint = tr("界面语言")
        self.language_box.setToolTip(hint)
        self.language_box.setAccessibleName(hint)
        self.path.setPlaceholderText(tr("Steam 安装目录"))
        self.accounts.setPlaceholderText(tr("选择用户目录"))
        self.devices.setItemText(
            0, tr("选择要使用的采集卡") if self.refreshed_devices else tr("先刷新，再选择采集卡")
        )
        for i in range(self.accounts.count()):
            uid = self.accounts.itemData(i)
            self.accounts.setItemText(
                i, uid + (tr("  ·  当前") if uid == self.active_account else "")
            )
        self.bt_enabled.setText(tr("启用蓝牙控制"))
        self.bt_enabled.setToolTip(tr("仅限本次批量录入。请先开始采集，再勾选并阅读风险须知。"))
        self.scan_btn.setToolTip(tr("收到实时画面后，请先勾选「启用蓝牙控制」并确认风险。"))
        self.publish.setText(tr("同步到 Steam 好友"))

    def change_language(self):
        code = self.language_box.currentData()
        if code == language():
            return
        try:
            if code not in LANGUAGES or self.editor is not None:
                return
            catalog(code)  # Check the packaged resource before saving the preference.
            atomic_write(self.lib.root / PREFERENCE, code.encode("ascii"))
            apply_language(code)
        except (OSError, ValueError) as exc:
            self.warn(tr("无法切换语言。请检查安装文件和本地设置目录。{0}", str(exc)))
            return
        finally:
            with QSignalBlocker(self.language_box):
                self.language_box.setCurrentIndex(self.language_box.findData(language()))
        # Reuse the existing controls. No stopping capture, reloading devices,
        # publishing activity or replacing a user-entered name with a translation.
        self.translate_controls()
        for item in self.centralWidget().findChildren(Caption):
            item.retranslate()
        for btn in self.centralWidget().findChildren(QPushButton):
            if hasattr(btn, "message"):
                btn.setText(translated(btn.message))
        for action, message in self.tray_actions:
            action.setText(translated(message))
        self.msg.setToolTip(self.msg.text())
        if self.tray and self.mode in ("live", "file", "demo"):
            self.tray.setToolTip("SwitchDockLink  ·  " + self.now.text()[:50])
        selected = self.chosen(self.crops)
        self.refresh_library(self.chosen(self.games))
        if selected:
            for i in range(self.crops.count()):
                if self.crops.item(i).data(Qt.UserRole) == selected:
                    self.crops.setCurrentRow(i)
                    break
        self.view.update()

    def bring_back(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_click(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.bring_back()

    def show_page(self, index):
        if index != 0 and self.scanner is None:
            self.reset_bluetooth()
        self.pages.setCurrentIndex(index)
        for i, b in enumerate(self.tabs):
            b.setChecked(i == index)

    def page(self, heading, *actions):
        widget = QWidget()
        self.pages.addWidget(widget)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(14)
        layout.addLayout(row(label(heading, "pageTitle"), None, *actions))
        return layout

    def build_monitor(self):
        self.badge = label(tr("设备未启动"), "pill")
        page = self.page(tr("游戏监测"), self.badge)
        self.devices = QComboBox()
        self.devices.setMinimumWidth(210)
        self.devices.addItem("", None)
        self.devices.currentIndexChanged.connect(self.controls)
        self.refresh_btn = button(tr("刷新设备"), self.refresh_devices)
        self.start_btn = button(tr("开始采集"), self.start_live, "primary")
        self.stop_btn = button(tr("停止"), self.stop)
        top = row(self.devices, self.refresh_btn, self.start_btn, self.stop_btn)
        top.setStretch(0, 1)
        page.addLayout(top)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.view = Picture()
        body.addWidget(self.view, 1)
        panel, col = card()
        panel.setFixedWidth(280)
        col.setSpacing(8)
        col.setContentsMargins(16, 12, 16, 12)
        # Let long game names scroll without pushing either opt-in control off screen.
        status = QScrollArea()
        status.setFrameShape(QFrame.NoFrame)
        status.setWidgetResizable(True)
        status.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        status.setStyleSheet("QScrollArea {background:transparent;}")
        info = QWidget()
        details = QVBoxLayout(info)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(5)
        details.addWidget(label(tr("当前游戏"), "muted"))
        self.now = label(tr("等待画面"), "strong", True)
        details.addWidget(self.now)
        self.candidate = label(tr("候选游戏　—"), "muted", True)
        details.addWidget(self.candidate)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        details.addWidget(self.bar)
        self.confidence = label(tr("模板匹配度　—"), "tiny")
        details.addWidget(self.confidence)
        self.reason = label(tr("可使用主流预设或 HOME 批量录入。"), "muted", True)
        details.addWidget(self.reason)
        details.addStretch()
        status.setWidget(info)
        info.setAutoFillBackground(False)
        col.addWidget(status, 1)
        self.bt_enabled = QCheckBox()
        self.bt_enabled.toggled.connect(self.bluetooth_toggled)
        self.bt_enabled.clicked.connect(self.request_bluetooth)
        self.bt_info = button(tr("风险须知"), self.bluetooth_notice, "riskLink")
        col.addLayout(row(self.bt_enabled, None, self.bt_info))
        self.scan_btn = button(tr("蓝牙自动遍历"), self.auto_enroll)
        col.addWidget(self.scan_btn)
        self.publish = QCheckBox()
        self.publish.toggled.connect(self.arm)
        col.addWidget(self.publish)
        self.steam_text = label(tr("未启用，仅本地预览"), "tiny", True)
        col.addWidget(self.steam_text)
        col.addWidget(button(tr("管理 Steam 快捷方式"), lambda: self.show_page(2)))
        body.addWidget(panel)
        page.addLayout(body, 1)
        self.try_btn = button(tr("离线演示"), self.start_demo)
        self.load_btn = button(tr("导入截图"), self.open_image)
        self.crop_btn = button(tr("从画面添加模板"), self.crop)
        self.home_btn = button(tr("HOME 批量录入"), self.enroll_home, "primary")
        self.presets_btn = button(tr("主流预设"), self.choose_presets)
        page.addLayout(
            row(self.try_btn, self.load_btn, None, self.crop_btn, self.presets_btn, self.home_btn)
        )

    def build_library(self):
        page = self.page(
            tr("游戏与模板"),
            button(tr("主流预设"), self.choose_presets),
            button(tr("添加游戏"), self.add_game, "primary"),
        )
        body = QHBoxLayout()
        body.setSpacing(16)
        left, v = card()
        left.setFixedWidth(300)
        v.addWidget(label(tr("游戏名称"), "strong"))
        self.games = QListWidget()
        self.games.currentRowChanged.connect(self.list_crops)
        v.addWidget(self.games, 1)
        self.rename = button(tr("重命名"), lambda: self.add_game(True))
        self.remove_game = button(tr("删除游戏"), lambda: self.remove(True), "danger")
        v.addLayout(row(self.rename, None, self.remove_game))
        body.addWidget(left)
        right, v = card()
        v.addWidget(label(tr("本地识别模板"), "strong"))
        v.addWidget(
            label(
                tr(
                    "用 HOME 批量录入多个图标，共用一个「正在游玩」标记。也可单独添加游戏标题，直接从启动画面识别。"
                ),
                "muted",
                True,
            )
        )
        self.crops = QListWidget()
        self.crops.setIconSize(QSize(120, 62))
        v.addWidget(self.crops, 1)
        self.from_file = button(tr("用截图添加"), lambda: self.open_image(True))
        self.del_crop = button(tr("移除模板"), self.remove, "danger")
        self.import_home = button(tr("HOME 批量录入"), self.enroll_home, "primary")
        v.addLayout(row(self.from_file, self.import_home, None, self.del_crop))
        body.addWidget(right, 1)
        page.addLayout(body, 1)
        page.addWidget(
            label(
                tr(
                    "通用模板对全部游戏生效。游戏名会原样显示给 Steam 好友，可加上「[NS2]」等前缀。"
                ),
                "muted",
                True,
            )
        )

    def build_steam(self):
        page = self.page(tr("Steam 设置"), button(tr("自动查找"), self.detect_steam))
        frame, v = card()
        self.path = QLineEdit(self.lib.steam_dir)
        self.accounts = QComboBox()
        if self.lib.account:
            self.accounts.addItem(self.lib.account, self.lib.account)
        self.accounts.setMinimumWidth(158)
        self.choose = button(tr("浏览"), self.pick_folder)
        self.read_users = button(tr("刷新账号"), self.populate)
        bar = row(self.path, self.choose, self.accounts, self.read_users)
        bar.setStretch(0, 1)
        v.addWidget(label(tr("1   选择 Steam 安装目录和账号"), "strong"))
        v.addLayout(bar)
        v.addWidget(
            label(
                tr(
                    "账号使用 Steam 的数字用户目录。可在 Steam 运行时查找当前账号，设置会保存在这台电脑上。"
                ),
                "muted",
                True,
            )
        )
        v.addWidget(button(tr("保存并检查快捷方式"), self.check_steam))
        page.addWidget(frame)
        frame, v = card()
        v.addWidget(label(tr("2   完全退出 Steam 后更新快捷方式"), "strong"))
        v.addWidget(
            label(
                tr(
                    "将按本地游戏列表添加、改名或移除本程序的非 Steam 游戏。已有的 shortcuts.vdf 会先备份。请在移动程序目录前移除旧条目。"
                ),
                "muted",
                True,
            )
        )
        self.report = label(tr("还未检查快捷方式。"), "muted", True)
        self.report.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.report)
        v.addStretch()
        self.install = button(tr("更新快捷方式"), self.install_games, "primary")
        self.uninstall = button(
            tr("移除本程序的快捷方式"), lambda: self.install_games(True), "danger"
        )
        v.addLayout(row(self.install, None, self.uninstall))
        page.addWidget(frame, 1)
        page.addWidget(
            label(
                tr(
                    "3   重新打开 Steam，在监测台开始采集并勾选同步。停止采集或退出程序会结束状态。"
                ),
                "muted",
                True,
            )
        )

    def notice(self, msg):
        self.msg.setText(msg)
        self.msg.setToolTip(msg)

    def warn(self, error):
        text = error_text(error)
        self.notice(text)
        QMessageBox.warning(self, "SwitchDockLink", text)

    def controls(self):
        live = self.mode == "live"
        self.devices.setEnabled(not live)
        self.refresh_btn.setEnabled(not live)
        self.start_btn.setEnabled(not live and bool(self.devices.currentData()))
        self.stop_btn.setEnabled(self.mode != "off")
        self.try_btn.setEnabled(not live)
        self.load_btn.setEnabled(not live)
        self.from_file.setEnabled(not live)
        self.crop_btn.setEnabled(self.last is not None and self.mode in ("live", "file"))
        self.bt_enabled.setEnabled(live and self.last is not None)
        self.scan_btn.setEnabled(self.bluetooth_allowed())
        self.publish.setEnabled(live and self.last is not None and bool(self.lib.items))
        self.badge.setText(
            dict(
                off=tr("设备未启动"), demo=tr("离线演示"), live=tr("正在采集"), file=tr("本地截图")
            )[self.mode]
        )
        self.install.setEnabled(not live)
        self.uninstall.setEnabled(not live)

    def refresh_devices(self):
        if self.mode == "live":
            return
        try:
            entries = list_devices()
        except ERRORS as exc:
            self.warn(exc)
            return
        self.refreshed_devices = True
        self.devices.clear()
        self.devices.addItem(tr("选择要使用的采集卡"), None)
        for i, (did, name) in enumerate(entries):
            self.devices.addItem(f"{i + 1}   {name}", (did, name))
            if [did, name] == self.lib.device:
                self.devices.setCurrentIndex(i + 1)
        self.notice(tr("找到 {0} 个视频输入。请确认采集卡名称，避免选到摄像头。", len(entries)))
        self.controls()

    def start_live(self):
        item = self.devices.currentData()
        if not item or self.mode == "live":
            return
        if not confirm(
            self,
            tr("开始本地采集"),
            tr(
                "即将打开视频设备「{0}」。\n请确认这是采集卡。程序不会采集音频或自动录像。", item[1]
            ),
        ):
            return
        self.stop()
        try:
            self.track = Tracker(self.lib.load_templates(), presets=self.lib.presets)
            self.lib.device = list(item)
            self.lib.save()
        except ERRORS as exc:
            self.warn(exc)
            return
        self.mode = "live"
        self.notice(tr("仅在内存保留最近 24 帧供框选。关闭采集会清除画面。"))
        self.reason.setText(tr("正在等待采集卡画面…"))
        self.controls()
        self.capture.start(*item)

    def camera_error(self, message):
        self.stop()
        self.reason.setText(message)
        self.notice(tr("采集已停止，Steam 状态已关闭。"))

    def new_frame(self, frame):
        if self.mode != "live":
            return
        first = self.last is None
        self.last = frame
        if self.scanner is not None and self.scanner.stage != "idle":
            self.scanner.on_frame(frame)
            return
        self.history.append(frame)
        if first or self.isVisible():
            self.view.display(frame)
        if first:
            self.controls()
        if self.job is not None:
            return
        self.job = CheckFrame(self.track, frame)
        self.job.result.done.connect(self.on_reading, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def on_reading(self, tracker, reading):
        self.job = None
        if tracker is not self.track or self.mode != "live":
            return
        if isinstance(reading, Exception):
            self.camera_error(tr("识别异常：{0}", error_text(reading)))
            return
        self.render(reading, self.lib.games)

    def render(self, reading, names):
        self.now.setText(names.get(reading.current, tr("未确认游戏")))
        self.candidate.setText(tr("候选游戏　{0}", names.get(reading.candidate, "—")))
        score = int(round(reading.score * 100))
        self.bar.setValue(score)
        self.confidence.setText(tr("模板匹配度　{0}%", score))
        self.reason.setText(reading.detail)
        if reading.current != self.current:
            self.current = reading.current
            if self.mode == "live":
                self.send_status()
        if self.tray:
            self.tray.setToolTip("SwitchDockLink  ·  " + self.now.text()[:50])

    def start_demo(self):
        if self.mode == "live":
            return
        self.stop()
        self.mode = "demo"
        self.demo_frames, samples = demo.make_demo()
        self.track = Tracker(samples)
        self.step = 0
        self.controls()
        self.demo_timer.start()
        self.demo_step()

    def demo_step(self):
        if self.mode != "demo":
            return
        index = self.step // 6
        if index >= len(demo.SEQUENCE):
            self.demo_timer.stop()
            self.notice(tr("演示完成。采集卡和 Steam 均未启动。点击「离线演示」可重播。"))
            return
        key, caption = demo.SEQUENCE[index]
        frame = self.demo_frames[key]
        self.view.display(frame)
        self.render(
            self.track.update(frame, monotonic()), {k: tr(v) for k, v in demo.NAMES.items()}
        )
        self.notice(tr("{0}    ·    合成画面，仅供演示", tr(caption)))
        self.step += 1

    def open_image(self, edit=False):
        if self.mode == "live":
            return False
        file, _ = QFileDialog.getOpenFileName(
            self, tr("选择游戏截图"), "", tr("图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
        )
        if file:
            active = self.chosen(self.games) if edit else None
            try:
                self.load_file(Path(file))
            except ERRORS as exc:
                self.warn(exc)
                return
            self.show_page(0)
            if edit:
                self.crop(active)
            return True
        return False

    def enroll_home(self):
        if self.mode not in ("file", "live") and not self.open_image():
            return
        if self.last is None:
            self.notice(tr("请等采集卡收到画面后再试。"))
            return
        suggestions = covered_presets(self.last)
        if suggestions is not None:
            if suggestions:
                self.choose_presets(suggestions)
            else:
                self.notice(tr("图标被面板遮挡。请退出用户选择面板，回到完整 HOME 后再录入。"))
            return
        dlg = HomeDialog(self, self.last, self.lib)
        self.editor = dlg
        try:
            if dlg.exec():
                self.library_changed(dlg.keys[0] if dlg.keys else "")
                roles = {t["role"] for t in self.lib.items}
                if "badge" not in roles:
                    hint = tr("请启动一款游戏，按 HOME，再批量录入一次以校准运行标记。")
                elif "idle" not in roles:
                    hint = tr("请关闭游戏并添加「空闲画面」模板，用于清除状态。")
                else:
                    hint = tr("请核对识别结果和 Steam 快捷方式，确认后再开启同步。")
                done = (
                    tr("本次已登记 {0} 款游戏。", len(dlg.keys))
                    if dlg.keys
                    else tr("已保存通用运行标记。")
                )
                self.notice(tr("{0}{1}", done, hint))
                self.show_page(0)
        finally:
            self.editor = None
            dlg.deleteLater()

    def bluetooth_allowed(self):
        return (
            self._bt_acknowledged
            and self.bt_enabled.isChecked()
            and self.mode == "live"
            and self.last is not None
        )

    def bluetooth_toggled(self, checked):
        # A restored or programmatically changed checkbox is never an acknowledgement.
        if not checked and self._bt_acknowledged:
            self.notice(tr("本次蓝牙授权已结束。日常识别仅使用采集卡。"))
        self._bt_acknowledged = False
        self.scan_btn.setEnabled(False)

    def bluetooth_notice(self, *, enabling=False):
        if self.editor is not None:
            return False
        from .bluetooth.notice import RiskDialog

        dlg = RiskDialog(self, enabling=enabling)
        self.editor = dlg
        try:
            return dlg.exec() == RiskDialog.DialogCode.Accepted
        finally:
            self.editor = None
            dlg.deleteLater()

    def request_bluetooth(self, checked):
        if not checked:
            return
        ready = self.mode == "live" and self.last is not None
        if not ready or not self.bluetooth_notice(enabling=True):
            self.reset_bluetooth()
            return
        # A camera error or the tray Stop action can occur inside the modal dialog.
        if self.mode != "live" or self.last is None or not self.bt_enabled.isChecked():
            self.reset_bluetooth()
            return
        self._bt_acknowledged = True
        self.scan_btn.setEnabled(True)
        self.notice(tr("仅本次允许蓝牙自动遍历。适配器仍由 Windows 使用，关闭录入窗口后授权失效。"))

    def reset_bluetooth(self):
        self.bt_enabled.setChecked(False)
        self._bt_acknowledged = False
        self.scan_btn.setEnabled(False)

    def auto_enroll(self):
        if not self.bluetooth_allowed() or self.editor is not None:
            return
        from .bluetooth.dialog import ScanDialog

        def pause():
            self.publish.setChecked(False)
            self.track = self.current = None
            self.history.clear()
            self.now.setText(tr("正在批量录入"))
            self.reason.setText(tr("遍历期间暂停识别和 Steam 同步。"))

        dlg = ScanDialog(self, self.lib)
        self.scanner = self.editor = dlg
        dlg.started.connect(pause)
        dlg.ended.connect(self.reset_bluetooth)
        try:
            saved = dlg.exec()
        finally:
            self.reset_bluetooth()
            self.scanner = self.editor = None
            dlg.deleteLater()
        if self.exit_after_scan:
            QTimer.singleShot(0, self.close)
        elif self.mode == "live" and dlg.stage != "idle":
            self.view.display(self.last)
            self.now.setText(tr("等待画面"))
            self.reason.setText(tr("已返回采集卡识别，Steam 同步保持关闭。"))
            if saved:
                self.library_changed(dlg.keys[0])
                hint = (
                    tr("请检查 Steam 快捷方式。")
                    if any(t["role"] == "badge" for t in self.lib.items)
                    else tr("请启动一款游戏后按 HOME，用「HOME 批量录入」校准通用运行标记。")
                )
                self.notice(tr("已录入 {0} 款游戏。{1}", len(dlg.keys), hint))
            else:
                try:
                    self.refresh_tracker()
                except ERRORS as exc:
                    self.camera_error(error_text(exc))
                else:
                    self.notice(tr("本次没有保存图标。日常识别仅使用采集卡。"))

    def choose_presets(self, suggestions=None):
        dlg = PresetDialog(self, self.lib, suggestions, self.last)
        self.editor = dlg
        try:
            if dlg.exec():
                self.library_changed(dlg.keys[0])
                hint = tr("请检查空闲模板和 Steam 快捷方式。")
                if not any(t["role"] == "badge" for t in self.lib.items):
                    hint = tr("请启动任意游戏后按 HOME，在「HOME 批量录入」中保存一次运行标记。")
                self.notice(tr("已启用 {0} 款预设。{1}", len(dlg.keys), hint))
        finally:
            self.editor = None
            dlg.deleteLater()

    def load_file(self, path):
        if self.mode == "live":
            return
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError(tr("截图大小不能超过 32 MB。"))
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if image is None or min(image.shape[:2]) < 32:
            raise ValueError(tr("无法读取图片，或图片分辨率过低。"))
        if image.shape[1] > 1280:
            image = cv2.resize(
                image,
                (1280, round(image.shape[0] * 1280 / image.shape[1])),
                interpolation=cv2.INTER_AREA,
            )
        self.stop()
        self.mode = "file"
        self.last = image
        self.view.display(image)
        self.refresh_tracker()
        self.controls()
        self.notice(tr("截图预览会重复匹配同一帧，只用于检查模板，不会同步 Steam。"))

    def crop(self, key=None):
        if self.mode not in ("file", "live") or self.last is None:
            return
        dlg = CropDialog(self, self.last, self.lib, key)
        if self.mode == "live":
            dlg.set_history(list(self.history))
        self.editor = dlg
        try:
            if dlg.exec():
                self.library_changed(self.lib.items[-1]["game"])
                self.notice(tr("模板已保存到本机。修改模板会关闭同步，请确认识别无误后重新勾选。"))
        finally:
            self.editor = None
            dlg.deleteLater()

    def refresh_tracker(self):
        if self.mode not in ("file", "live"):
            return
        self.publish.setChecked(False)
        self.current = None
        self.track = Tracker(self.lib.load_templates(), presets=self.lib.presets)
        if self.mode == "file":
            for _ in range(3):
                self.render(self.track.update(self.last, monotonic()), self.lib.games)

    def stop(self):
        self.reset_bluetooth()
        if self.editor is not None:
            self.editor.reject()
        self.demo_timer.stop()
        self.publish.setChecked(False)
        self.disarm()
        was_live = self.mode == "live"
        self.mode = "off"
        if was_live:
            self.capture.stop()
        self.last = self.track = self.current = None
        self.history.clear()
        self.view.display(None)
        self.now.setText(tr("等待画面"))
        self.reason.setText(tr("请选择采集卡或导入截图。"))
        self.confidence.setText(tr("模板匹配度　—"))
        self.candidate.setText(tr("候选游戏　—"))
        self.bar.setValue(0)
        self.notice(tr("已停止。没有正在使用的采集设备或同步会话。"))
        if self.tray:
            self.tray.setToolTip("SwitchDockLink")
        self.controls()

    def closeEvent(self, event):
        if self.scanner is not None and self.scanner.worker:
            self.exit_after_scan = True
            self.stop()
            event.ignore()
            return
        self.stop()
        if self.tray:
            self.tray.hide()
        event.accept()

    @staticmethod
    def chosen(widget):
        return widget.currentItem().data(Qt.UserRole) if widget.currentItem() else None

    def refresh_library(self, key=None):
        self.games.blockSignals(True)
        self.games.clear()
        for k, name in [*self.lib.games.items(), ("", tr("通用标记与空闲"))]:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, k)
            self.games.addItem(item)
            if key == k:
                self.games.setCurrentItem(item)
        if self.games.currentRow() < 0:
            self.games.setCurrentRow(0)
        self.games.blockSignals(False)
        self.list_crops()

    def list_crops(self):
        key = self.chosen(self.games)
        self.rename.setEnabled(bool(key))
        self.remove_game.setEnabled(bool(key))
        self.crops.clear()
        if key in self.lib.presets:
            info = QListWidgetItem(tr("内置图标指纹  ·  {0}", preset_title(self.lib.presets[key])))
            info.setFlags(Qt.NoItemFlags)
            self.crops.addItem(info)
        for t in self.lib.items:
            if t["game"] != key:
                continue
            preview = QPixmap(str(self.lib.image_path(t)))
            text = tr(ROLES[t["role"]][0])
            if preview.isNull():
                text += tr("  ·  图片缺失，请移除")
            else:
                text += f"   {preview.width()} × {preview.height()}"
            item = QListWidgetItem(QIcon(preview), text)
            item.setData(Qt.UserRole, t["id"])
            self.crops.addItem(item)
        first = int(key in self.lib.presets)
        self.del_crop.setEnabled(self.crops.count() > first)
        if self.crops.count() > first:
            self.crops.setCurrentRow(first)

    def library_changed(self, key=None):
        self.refresh_library(key)
        self.report.setText(tr("游戏列表或模板已改动，请检查快捷方式是否需要更新。"))
        try:
            self.refresh_tracker()
        except ERRORS as exc:
            self.stop()
            self.warn(exc)
        self.controls()

    def add_game(self, edit=False):
        key = self.chosen(self.games) if edit else None
        name, ok = QInputDialog.getText(
            self,
            tr("重命名") if edit else tr("添加游戏"),
            tr("Steam 好友将看到这个游戏名"),
            text=self.lib.games.get(key, ""),
        )
        if ok:
            try:
                self.library_changed(self.lib.add_game(name, key))
            except ERRORS as exc:
                self.warn(exc)

    def remove(self, game=False):
        key = self.chosen(self.games)
        item = self.chosen(self.crops)
        if not (key if game else item):
            return
        desc = tr("「{0}」和它的全部模板", self.lib.games[key]) if game else tr("这个本地识别模板")
        if confirm(
            self, tr("移除"), tr("确定移除{0}吗？\nSteam 快捷方式只在下次手动更新时改动。", desc)
        ):
            try:
                self.lib.remove(game=key) if game else self.lib.remove(template=item)
                self.library_changed(None if game else key)
            except ERRORS as exc:
                self.warn(exc)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("选择 Steam 目录"), self.path.text())
        if folder:
            self.path.setText(folder)
            self.populate()

    def detect_steam(self):
        result = steam.find_steam()
        if result:
            self.path.setText(str(result))
            self.populate()
        else:
            self.warn(tr("没有自动找到 Steam，请手动选择安装目录。"))

    def populate(self):
        try:
            root = Path(self.path.text().strip())
            if not (root / "steam.exe").is_file():
                raise ValueError(tr("请先选择含 steam.exe 的安装目录。"))
            ids = steam.list_accounts(root)
            active = self.active_account = steam.active_account()
            self.accounts.clear()
            for uid in ids:
                self.accounts.addItem(uid + (tr("  ·  当前") if uid == active else ""), uid)
            if not ids:
                raise ValueError(tr("未找到 Steam 用户目录，请先登录一次 Steam。"))
            if active not in ids and self.lib.account in ids:
                self.accounts.setCurrentIndex(ids.index(self.lib.account))
            elif len(ids) > 1 and active not in ids:
                self.accounts.setCurrentIndex(-1)
            self.report.setText(tr("请确认账号，再点击「保存并检查快捷方式」。"))
        except ERRORS as exc:
            self.warn(exc)

    def bridge_for(self, save=False):
        path = self.path.text().strip() if save else self.lib.steam_dir
        account = self.accounts.currentData() if save else self.lib.account
        if not path or not account:
            raise ValueError(tr("请在 Steam 设置页选择安装目录与账号，并保存。"))
        root = Path(path)
        if not (root / "steam.exe").is_file() or account not in steam.list_accounts(root):
            raise ValueError(tr("Steam 目录或账号无效，请重新选择。"))
        if save:
            self.publish.setChecked(False)
            self.lib.steam_dir = str(root)
            self.lib.account = account
            self.lib.save()
        return steam.SteamBridge(root, account, holder_path())

    def check_steam(self):
        try:
            bridge = self.bridge_for(save=True)
            entries = bridge.installed()
            matches = sum(entries.get(gid) == name for gid, name in self.lib.games.items())
            self.report.setText(
                tr(
                    "已匹配 {0} / {1} 款游戏。当前安装位置共管理 {2} 个快捷方式。",
                    matches,
                    len(self.lib.games),
                    len(entries),
                )
            )
            self.notice(tr("已保存本地设置，未修改 Steam 游戏库。"))
        except ERRORS as exc:
            self.warn(exc)

    def install_games(self, remove=False):
        if self.mode == "live":
            return
        try:
            bridge = self.bridge_for(save=True)
            if bridge.is_running():
                raise ValueError(tr("请先从 Steam 菜单选择「退出」。程序不会自动关闭 Steam。"))
            desired = {} if remove else self.lib.games
            if not remove and not desired:
                raise ValueError(tr("请先添加游戏。要卸载请点击「移除本程序的快捷方式」。"))
            before = bridge.installed()
            if desired == before:
                self.report.setText(tr("没有需要修改的快捷方式。"))
                return
            added = len(desired.keys() - before.keys())
            removed = len(before.keys() - desired.keys())
            renamed = sum(before[k] != desired[k] for k in before.keys() & desired.keys())
            detail = tr(
                "账号 {0}　新增 {1} 项，改名 {2} 项，移除 {3} 项。\n确认更新本程序管理的快捷方式？已有文件会先备份。",
                bridge.account,
                added,
                renamed,
                removed,
            )
            if not confirm(self, tr("确认更新 Steam 游戏库"), detail):
                return
            backup = bridge.sync(desired)
            msg = tr("快捷方式已更新。")
            if backup:
                msg = tr("{0}\n备份文件 {1}", msg, str(backup))
            self.report.setText(msg)
            self.notice(tr("现在可以重新启动 Steam。"))
        except ERRORS as exc:
            self.warn(exc)

    def arm(self, checked):
        if not checked:
            self.disarm()
            return
        if self.mode != "live" or self.last is None:
            self.publish.setChecked(False)
            return
        try:
            bridge = self.bridge_for()
            if not bridge.is_running() or steam.active_account() != self.lib.account:
                raise ValueError(tr("请登录已配置的 Steam 账号。"))
            if not self.lib.games or bridge.installed() != self.lib.games:
                raise ValueError(tr("请先在设置页同步游戏列表，然后重新打开 Steam。"))
            self.bridge = bridge
            self.steam_text.setText(tr("同步就绪，等待游戏"))
            self.heartbeat.start()
            self.send_status()
        except ERRORS as exc:
            self.publish.setChecked(False)
            self.warn(exc)

    def disarm(self):
        self.heartbeat.stop()
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        self.steam_text.setText(tr("未启用，仅本地预览"))

    def send_status(self):
        if self.mode != "live" or not self.publish.isChecked() or not self.bridge:
            return
        try:
            if self.current:
                if self.bridge.play(self.current):
                    self.steam_text.setText(tr("已请求 Steam 启动快捷方式"))
            else:
                self.bridge.stop()
                self.steam_text.setText(tr("同步就绪，等待游戏"))
        except ERRORS as exc:
            self.publish.setChecked(False)
            self.steam_text.setText(tr("同步已停用：{0}", error_text(exc)))
            self.notice(error_text(exc))
