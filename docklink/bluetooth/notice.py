"""Bluetooth disclosures. Reading this dialog never queries a device."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ..i18n import tr
from ..widgets import button, label


class RiskDialog(QDialog):
    """Explain one enrollment attempt before the app may even enumerate radios."""

    def __init__(self, parent, *, enabling=False):
        super().__init__(parent)
        self.setWindowTitle(tr("蓝牙控制风险须知"))
        screen = self.screen().availableGeometry()
        self.resize(min(660, screen.width() - 48), min(594, screen.height() - 64))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(label(tr("蓝牙控制风险须知"), "pageTitle"))
        header.addStretch()
        header.addWidget(label(tr("实验功能"), "pill"))
        outer.addLayout(header)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea {background:transparent;}")
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(12)
        self.scroll.setWidget(body)
        body.setAutoFillBackground(False)
        outer.addWidget(self.scroll, 1)
        layout.addWidget(
            label(
                tr("日常识别只用采集卡。蓝牙仅用于本次批量录入，关闭录入窗口后自动取消授权。"),
                "muted",
                True,
            )
        )
        warning = QFrame()
        warning.setObjectName("btWarning")
        warning.setStyleSheet(
            "QFrame#btWarning {background:#fff4df;border:1px solid #ecc68a;border-radius:10px;}"
            "QFrame#btWarning QLabel {color:#7e4011;background:transparent;}"
        )
        block = QVBoxLayout(warning)
        block.setContentsMargins(14, 12, 14, 12)
        block.setSpacing(5)
        block.addWidget(label(tr("所选适配器上的蓝牙设备会断开"), "strong", True))
        block.addWidget(
            label(
                tr(
                    "扫描会临时断开键盘、鼠标和耳机等设备。请先准备有线键鼠或触控板。"
                    "没有备用输入设备时，建议使用「HOME 批量录入」。"
                ),
                "",
                True,
            )
        )
        layout.addWidget(warning)
        for heading, text in (
            (
                tr("下载和管理员权限"),
                tr(
                    "首次下载约 620 MB 的第三方组件。助手需要管理员权限，可能临时安装 USB 转接驱动和服务，并添加临时防火墙规则。"
                ),
            ),
            (
                tr("手柄配对与菜单操作"),
                tr(
                    "配对时附近设备可发现模拟手柄，NS2 可能保留配对记录。程序会发送 L＋R、B、HOME 和方向键，识别错误可能导致误操作。遍历会关闭本程序的 Steam 同步。"
                ),
            ),
            (
                tr("结束后请检查蓝牙"),
                tr(
                    "完成或取消后程序会尝试恢复蓝牙，外设可能需要手动重连。异常断电、强制退出或驱动故障可能导致恢复失败，需检查设备管理器，必要时手动重启电脑。"
                ),
            ),
        ):
            section = QVBoxLayout()
            section.setSpacing(3)
            section.addWidget(label(heading, "strong"))
            section.addWidget(label(text, "muted", True))
            layout.addLayout(section)
        layout.addStretch()
        actions = QHBoxLayout()
        self.cancel_btn = button(tr("取消") if enabling else tr("关闭"), self.reject)
        self.cancel_btn.setDefault(True)
        actions.addStretch()
        actions.addWidget(self.cancel_btn)
        self.allow_btn = None
        if enabling:
            self.allow_btn = button(tr("我已了解风险，仅本次启用"), self.accept, "primary")
            self.allow_btn.setAutoDefault(False)
            actions.addWidget(self.allow_btn)
        outer.addLayout(actions)
        self.cancel_btn.setFocus()
