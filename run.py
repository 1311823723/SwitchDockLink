"""Windows launcher. Startup never enumerates or opens video devices."""

import os
import sys
import tempfile
from pathlib import Path

if "--self-test" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QLibraryInfo, QLockFile, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from docklink.library import Library, data_dir, holder_path
from docklink.ui import Window
from docklink.widgets import STYLE, brand_icon


def self_test(app):
    from docklink.bluetooth import runtime
    from docklink.bluetooth.dialog import ScanDialog
    from docklink.bluetooth.notice import RiskDialog
    from docklink.enroll import HomeDialog, PresetDialog
    from docklink.prints import PRINTS

    with tempfile.TemporaryDirectory() as folder:
        win = Window(Library(Path(folder)), tray=False)
        win.start_demo()
        win.demo_timer.stop()
        seen = [win.current]
        for tick in range(30):
            win.demo_step()
            if win.current != seen[-1]:
                seen.append(win.current)
        valid = seen == [None, "a", "b", None] and not win.bridge and holder_path().is_file()
        picker = PresetDialog(win, win.lib)
        sheet = HomeDialog(win, win.demo_frames["a"], win.lib)
        scan = ScanDialog(win, win.lib)
        risk = RiskDialog(win, enabling=True)
        valid = (
            valid
            and not win.bt_enabled.isChecked()
            and not win.scan_btn.isEnabled()
            and win.bt_info.isEnabled()
            and risk.cancel_btn.isDefault()
            and not risk.allow_btn.isDefault()
            and not scan.detect_btn.isEnabled()
            and not scan.consent.isChecked()
            and not scan.start_btn.isEnabled()
            and runtime.guard_exe().is_file()
            and "usbipd.msi" in runtime.manifest()
            and all(
                (runtime.ASSETS / "guest" / f).is_file()
                for f in ("setup.sh", "pair.sh", "gamepad.py")
            )
        )
        scan.reject()
        risk.reject()
        valid = valid and picker.entries.count() == len(PRINTS) > 0 and not sheet.keys
        sheet.reject()
        picker.reject()
        win.close()
        app.processEvents()
    return 0 if valid else 1


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SwitchDockLink")
    translator = QTranslator(app)
    translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath))
    app.installTranslator(translator)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(brand_icon())
    if "--self-test" in sys.argv:
        return self_test(app)
    try:
        root = data_dir()
        root.mkdir(exist_ok=True, parents=True)
        lock = QLockFile(str(root / "instance.lock"))
        if not lock.tryLock(100):
            QMessageBox.information(
                None,
                "SwitchDockLink",
                "程序已在运行，请查看系统托盘。若没有其他实例，请检查数据目录是否可写。",
            )
            return 1
        win = Window(Library(root))
    except Exception as exc:
        QMessageBox.critical(None, "SwitchDockLink", "无法读取本地配置，未启动采集。\n" + str(exc))
        return 1
    app.aboutToQuit.connect(win.stop)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
