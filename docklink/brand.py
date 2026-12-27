"""Render the same handheld and link mark for Windows, Qt and the system tray."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).with_name("assets")
ICON_SIZES = (16, 20, 24, 28, 32, 36, 40, 48, 64, 96, 128, 256)


def brand_icon() -> QIcon:
    full = QSvgRenderer(str(ASSETS / "switchdocklink.svg"))
    compact = QSvgRenderer(str(ASSETS / "tray.svg"))
    if not (full.isValid() and compact.isValid()):
        raise ValueError("Invalid SwitchDockLink icon")
    icon = QIcon()
    for size in ICON_SIZES:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        with QPainter(pixmap) as painter:
            (compact if size <= 24 else full).render(painter)
        icon.addPixmap(pixmap)
    return icon
