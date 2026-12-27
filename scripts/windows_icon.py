"""Build a multiresolution Windows ICO from the application's vector artwork."""

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QSize
from PySide6.QtWidgets import QApplication

from docklink.brand import ICON_SIZES, brand_icon


def build(destination: Path):
    icon = brand_icon()
    directory = bytearray(struct.pack("<HHH", 0, 1, len(ICON_SIZES)))
    data = bytearray()
    start = 6 + 16 * len(ICON_SIZES)
    for size in ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        pixmap = icon.pixmap(QSize(size, size), 1.0)
        if pixmap.width() != size or not pixmap.save(buffer, "PNG"):
            raise RuntimeError(f"Cannot render the {size}px icon")
        png = bytes(buffer.data())
        # ICO stores 256 as zero in its single-byte width and height fields.
        side = size % 256
        directory.extend(
            struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), start + len(data))
        )
        data.extend(png)
    destination.write_bytes(directory + data)


if __name__ == "__main__":
    app = QApplication(["SwitchDockLink", "-platform", "offscreen"])
    build(Path("build/icon.ico"))
