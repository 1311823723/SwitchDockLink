"""Local language, catalog, Windows icon and headless UI regression tests."""

import ast
import os
import re
import struct
import unittest
from collections import Counter
from pathlib import Path
from string import Formatter
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

from docklink import demo, enroll, i18n, titles, ui
from docklink.bluetooth import dialog, runtime, session
from docklink.bluetooth.notice import RiskDialog
from docklink.brand import ICON_SIZES, brand_icon
from docklink.catalog import PRESETS
from docklink.i18n import LANGUAGES, PREFERENCE, tr, translated
from docklink.library import Library
from docklink.widgets import CropDialog, apply_language, name_box
from scripts.windows_icon import build

ROOT = Path(__file__).resolve().parents[1]
MONITOR = {"zh_CN": "监测台", "en": "Monitor", "ja": "モニター", "zh_TW": "監測台"}
GAME = "马力欧卡丁车世界"


def fields(text):
    return Counter(
        (field, fmt, conversion)
        for _, field, fmt, conversion in Formatter().parse(text)
        if field is not None
    )


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.language())
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_system_language_priority(self):
        for tag, expected in (
            ("zh-Hans-CN", "zh_CN"),
            ("zh-SG", "zh_CN"),
            ("zh-HK", "zh_TW"),
            ("zh_Hant_MO", "zh_TW"),
            ("zh-TW", "zh_TW"),
            ("yue-HK", "zh_TW"),
            ("ja-JP", "ja"),
            ("en-GB", "en"),
        ):
            with self.subTest(tag=tag):
                self.assertEqual(i18n.system_language(["fr-FR", tag, "en-US"]), expected)
        self.assertEqual(i18n.system_language(["de-DE"]), "en")
        self.assertEqual(i18n.system_language([]), "en")

    def test_preference_uses_known_codes_only_and_never_writes_on_read(self):
        self.assertEqual(i18n.preference(self.root, ["ja"]), "ja")
        self.assertEqual(list(self.root.iterdir()), [])
        file = self.root / PREFERENCE
        for invalid in (b"", b"\xff", b"../en", b"zh-Hant/../ja"):
            file.write_bytes(invalid)
            self.assertEqual(i18n.preference(self.root, ["zh-HK"]), "zh_TW")
            self.assertEqual(file.read_bytes(), invalid)
        with self.assertRaises(ValueError):
            i18n.set_language("../en")
        file.write_bytes(b"ja\n")
        self.assertEqual(i18n.preference(self.root, ["zh-HK"]), "ja")

    def test_every_message_and_format_argument_translated(self):
        # Include module-level role descriptions, demo captions and helper errors.
        keys = set()
        for path in [ROOT / "run.py", *(ROOT / "docklink").rglob("*.py")]:
            if path.stem in {"titles", "catalog", "prints", "i18n"}:
                continue
            tree = ast.parse(path.read_text("utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and re.search(r"[\u3400-\u9fff]", node.value)
                ):
                    keys.add(node.value)
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "tr"
                    and isinstance(node.args[0], ast.Constant)
                ):
                    key = node.args[0].value
                    keys.add(key)
                    self.assertEqual(
                        set(int(f) for f, _, _ in fields(key)), set(range(len(node.args) - 1)), key
                    )
        for code in LANGUAGES.keys() - {"zh_CN"}:
            catalog = i18n.catalog(code)
            self.assertEqual(set(catalog), keys)
            for source, text in catalog.items():
                with self.subTest(code=code, source=source):
                    self.assertTrue(text.strip())
                    self.assertEqual(fields(source), fields(text))
                    if code == "en":
                        self.assertNotRegex(text, r"[\u3400-\u9fff]")

    def test_nested_messages_preserve_user_strings_and_braces(self):
        original = "停止 {0} ⬡ & <test>"
        message = tr("已启用 {0} 款预设。{1}", 3, tr("候选游戏　{0}", original))
        i18n.set_language("en")
        self.assertEqual(translated(message), "Presets enabled: 3. Candidate  " + original)
        self.assertEqual(translated("停止"), "停止")
        self.assertEqual(
            tr("已匹配 {0} / {1} 款游戏。当前安装位置共管理 {2} 个快捷方式。", 2, 3, 4),
            "Matched 2 of 3 games. This installation manages 4 shortcuts.",
        )

    def test_all_presets_work_in_all_languages_without_changing_ids(self):
        keys = [p.name for p in PRESETS]
        self.assertEqual(set(titles.TITLES), set(keys))
        for code in LANGUAGES:
            i18n.set_language(code)
            lib = Library(self.root / code)
            added = lib.add_presets(keys)
            saved = lib.file.read_bytes()
            self.assertEqual(len(set(lib.games.values())), len(PRESETS))
            for gid, canonical in zip(added, keys, strict=True):
                self.assertEqual(lib.presets[gid], canonical)
                self.assertEqual(lib.games[gid], "[NS2] " + titles.title(canonical))
            for other in LANGUAGES:
                i18n.set_language(other)
                reopened = Library(lib.root)
                self.assertEqual(reopened.add_presets(keys), added)
                self.assertEqual(reopened.games, lib.games)
                self.assertEqual(reopened.file.read_bytes(), saved)

    def test_existing_localized_or_renamed_game_wins(self):
        lib = Library(self.root)
        key = lib.add_game("[NS2] マリオカート ワールド")
        i18n.set_language("en")
        self.assertEqual(lib.add_presets([GAME]), [key])
        lib.add_game("自訂 {Game}", key)
        i18n.set_language("zh_TW")
        self.assertEqual(lib.display_name(GAME), "自訂 {Game}")
        self.assertEqual(lib.add_presets([GAME]), [key])
        self.assertEqual(len(lib.games), 1)


class LanguageWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])
        cls.frame = demo.make_demo()[0]["a"]

    def setUp(self):
        self.addCleanup(apply_language, i18n.language())
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.lib = Library(self.root)
        self.inputs = self.enterContext(patch.object(ui, "list_devices"))
        self.device = self.enterContext(patch.object(ui, "Capture"))
        self.probe = self.enterContext(patch.object(runtime, "adapters"))
        self.guard = self.enterContext(patch.object(dialog, "Session"))
        self.steam = self.enterContext(patch.object(ui, "steam"))
        self.win = ui.Window(self.lib, tray=False)
        self.addCleanup(self.win.close)

    def tearDown(self):
        self.inputs.assert_not_called()
        self.device.return_value.start.assert_not_called()
        self.probe.assert_not_called()
        self.guard.assert_not_called()
        self.assertFalse(self.steam.mock_calls)

    def switch(self, code):
        box = self.win.language_box
        box.setCurrentIndex(box.findData(code))
        self.app.processEvents()
        self.assertEqual(i18n.language(), code)
        self.assertEqual(box.currentText(), LANGUAGES[code])
        self.assertEqual(self.win.tabs[0].text(), MONITOR[code])

    def test_switch_is_immediate_keeps_data_and_restores_on_restart(self):
        w = self.win
        self.assertEqual(w.language_box.count(), 4)
        key = self.lib.add_game("停止")
        w.refresh_library(key)
        w.show_page(2)
        w.path.setText("示例 {0} / unsaved")
        w.accounts.addItem("123", "123")
        w.accounts.setCurrentIndex(0)
        w.devices.addItem("停止", ("id", "停止"))
        w.devices.setCurrentIndex(1)
        old = self.lib.file.read_bytes()
        for code in ["ja", "en", "zh_TW", "zh_CN"]:
            self.switch(code)
            self.assertEqual(i18n.preference(self.root, ["de"]), code)
            self.assertEqual(w.path.text(), "示例 {0} / unsaved")
            self.assertEqual(w.pages.currentIndex(), 2)
            self.assertEqual(w.devices.currentText(), "停止")
            self.assertEqual(w.accounts.currentData(), "123")
            self.assertEqual(w.games.currentItem().text(), "停止")
            self.assertEqual(w.chosen(w.games), key)
            self.assertFalse(w.bt_enabled.isChecked())
            self.assertFalse(w.publish.isChecked())
            self.assertEqual(w.publish.text(), tr("同步到 Steam 好友"))
            self.assertEqual(w.bt_info.text(), tr("风险须知"))
            self.assertEqual(w.path.placeholderText(), tr("Steam 安装目录"))
            self.assertEqual(w.badge.text(), tr("设备未启动"))
            self.assertEqual(w.msg.text(), w.msg.toolTip())
            self.assertEqual(self.lib.file.read_bytes(), old)

    def test_visible_errors_and_standard_buttons_follow_language(self):
        w = self.win
        with patch.object(ui.QMessageBox, "warning"):
            w.warn(ValueError(tr("请先添加游戏。")))
        w.reason.setText(tr("无法启动采集卡。{0}", "Device {2}"))
        self.switch("en")
        self.assertEqual(w.msg.text(), "Add a game first.")
        self.assertEqual(w.reason.text(), "Could not start capture. Device {2}")
        for code, expected in (
            ("ja", "キャンセル"),
            ("zh_TW", "取消"),
            ("en", "Cancel"),
            ("zh_CN", "取消"),
        ):
            self.switch(code)
            msg = QMessageBox()
            msg.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
            self.assertEqual(msg.button(QMessageBox.Cancel).text(), expected)
            self.assertEqual(w.msg.text(), tr("请先添加游戏。"))
            msg.deleteLater()

    def test_unwritable_preference_keeps_previous_choice(self):
        self.switch("en")
        with (
            patch.object(ui, "atomic_write", side_effect=PermissionError("read only")),
            patch.object(self.win, "warn") as warn,
        ):
            self.win.language_box.setCurrentIndex(self.win.language_box.findData("ja"))
        warn.assert_called_once()
        self.assertEqual(self.win.language_box.currentData(), "en")
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(i18n.preference(self.root, ["ja"]), "en")

    def test_switch_during_demo_preserves_progress(self):
        w = self.win
        w.start_demo()
        w.demo_timer.stop()
        for _ in range(9):
            w.demo_step()
        step = w.step
        tracker = w.track
        self.switch("en")
        self.assertEqual(w.step, step)
        self.assertIs(w.track, tracker)
        self.assertIn("Simulated", w.msg.text())
        self.assertEqual(w.now.text(), "Starport Flight")
        self.assertEqual(w.badge.text(), "Offline demo")
        self.assertIn("Match", w.confidence.text())
        self.switch("ja")
        self.assertEqual(w.now.text(), tr(demo.NAMES["a"]))
        self.assertNotIn("Simulated", w.msg.text())
        self.assertFalse(w.publish.isEnabled())

    def test_four_locales_reject_bluetooth_by_default(self):
        for code in LANGUAGES:
            self.switch(code)
            w = self.win
            w.mode = "live"
            w.last = self.frame
            w.controls()
            for key in (Qt.Key_Return, Qt.Key_Escape):
                QTimer.singleShot(0, lambda key=key: QTest.keyClick(w.editor, key))
                w.bt_enabled.click()
                self.assertFalse(w.bluetooth_allowed())
                self.assertFalse(w.bt_enabled.isChecked())
                self.assertFalse(w.scan_btn.isEnabled())
            risk = RiskDialog(w, enabling=True)
            self.assertTrue(risk.cancel_btn.isDefault())
            self.assertFalse(risk.allow_btn.isDefault())
            self.assertEqual(risk.cancel_btn.text(), tr("取消"))
            self.assertEqual(risk.allow_btn.text(), tr("我已了解风险，仅本次启用"))
            self.assertIn("620 MB", " ".join(q.text() for q in risk.findChildren(QLabel)))
            wizard = dialog.ScanDialog(w, self.lib)
            self.assertFalse(wizard.detect_btn.isEnabled())
            self.assertFalse(wizard.consent.isChecked())
            self.assertFalse(wizard.start_btn.isEnabled())
            wizard.closed(tr(session.ERRORS[20]), 20)
            self.assertEqual(wizard.counter.text(), tr("请检查蓝牙"))
            self.assertIn("usbipd", wizard.note.text())
            wizard.reject()
            risk.reject()
            w.stop()
        self.assertFalse(self.lib.file.exists())

    def test_multilingual_search_uses_stable_keys(self):
        terms = ["王泪", "王淚", "ＴＯＴＫ", "ティアキン", "ティアーズ", "Tears of the Kingdom"]
        canonical = "塞尔达传说 王国之泪"
        for code in LANGUAGES:
            self.switch(code)
            picker = enroll.PresetDialog(self.win, self.lib)
            for term in terms:
                picker.search.setText(term)
                found = [it for it in picker.items() if not it.isHidden()]
                self.assertEqual([it.data(Qt.UserRole) for it in found], [canonical], term)
                self.assertTrue(found[0].text().startswith(titles.title(canonical)))
            box = name_box(self.lib)
            box.completer().setCompletionPrefix("ティアキン")
            self.assertEqual(box.completer().completionCount(), 1)
            self.assertEqual(
                box.completer().currentCompletion(), "[NS2] " + titles.title(canonical)
            )
            picker.reject()

    def test_dialog_text_and_local_template_descriptions(self):
        for code in LANGUAGES:
            self.switch(code)
            for dlg in (
                enroll.HomeDialog(self.win, self.frame, self.lib),
                enroll.PresetDialog(self.win, self.lib),
                CropDialog(self.win, self.frame, self.lib),
                dialog.ScanDialog(self.win, self.lib),
                RiskDialog(self.win, enabling=True),
            ):
                if code == "en":
                    strings = [
                        dlg.windowTitle(),
                        *(w.text() for w in dlg.findChildren(QPushButton)),
                        *(w.text() for w in dlg.findChildren(QLabel)),
                    ]
                    self.assertNotRegex(" ".join(strings), r"[\u3400-\u9fff]")
                if isinstance(dlg, CropDialog):
                    dlg.role.setCurrentIndex(dlg.role.findData("idle"))
                    self.assertEqual(dlg.role.currentText(), tr("空闲画面"))
                    self.assertFalse(dlg.game.isEnabled())
                dlg.reject()
        self.assertFalse(self.lib.file.exists())

    def test_icon_resolutions_and_embedded_png_entries(self):
        icon = brand_icon()
        self.assertEqual(sorted(s.width() for s in icon.availableSizes()), list(ICON_SIZES))
        dest = self.root / "app.ico"
        build(dest)
        binary = dest.read_bytes()
        self.assertEqual(struct.unpack_from("<HHH", binary), (0, 1, len(ICON_SIZES)))
        for i, size in enumerate(ICON_SIZES):
            width, height, _, _, planes, depth, length, offset = struct.unpack_from(
                "<BBBBHHII", binary, 6 + 16 * i
            )
            self.assertEqual((width or 256, height or 256, planes, depth), (size, size, 1, 32))
            image = QImage.fromData(binary[offset : offset + length], "PNG")
            self.assertEqual((image.width(), image.height()), (size, size))
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            colors = [image.pixelColor(x, size // 2) for x in range(size)]
            self.assertTrue(any(c.blue() > 200 and c.red() < 100 for c in colors))
            self.assertTrue(any(c.red() > 200 and c.blue() < 130 for c in colors))


if __name__ == "__main__":
    unittest.main()
