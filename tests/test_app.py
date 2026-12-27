"""Headless integration tests. All inputs, accounts and launchers are doubles."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import cv2
import numpy as np
from PySide6.QtCore import QModelIndex, QObject, QPoint, Qt, QThreadPool, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QSlider

from docklink import capture, demo, enroll, steam, ui
from docklink.home import fingerprint
from docklink.library import Library
from docklink.widgets import CropDialog

if __package__:
    from .test_home import home, icon, picker, rect, region
else:  # unittest discover -s tests
    from test_home import home, icon, picker, rect, region


class FakeInput(QObject):
    frame = Signal(object)
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.start = Mock()
        self.stop = Mock()


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])
        cls.frames, cls.templates = demo.make_demo()

    def setUp(self):
        # Replace both the UI entry points and the multimedia constructors
        # before creating a window. Even a stray direct call cannot use a device.
        guards = patch.multiple(
            capture,
            QMediaDevices=Mock(),
            QCamera=Mock(),
            QMediaCaptureSession=Mock(),
            QVideoSink=Mock(),
        )
        guards.start()
        self.addCleanup(guards.stop)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.lib = Library(self.root / "本地资料")
        self.device = ("f00d", "Synthetic HDMI")
        self.inputs = Mock(return_value=[self.device])
        self.steam = Mock(spec=steam)
        self.ask = Mock(return_value=False)
        self.warning = Mock()
        self.enterContext(
            patch.multiple(
                ui,
                Capture=FakeInput,
                list_devices=self.inputs,
                steam=self.steam,
                confirm=self.ask,
                QMessageBox=self.warning,
                QFileDialog=Mock(),
                holder_path=Mock(return_value=self.root / "FakeHolder.exe"),
            )
        )
        self.window = ui.Window(self.lib, tray=False)
        self.addCleanup(self.window.close)

    def tearDown(self):
        self.window.close()
        self.drain()
        self.assertEqual(self.warning.mock_calls, [])
        self.assertEqual(capture.QMediaDevices.mock_calls, [])
        capture.QCamera.assert_not_called()
        capture.QMediaCaptureSession.assert_not_called()
        capture.QVideoSink.assert_not_called()

    def drain(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()
        self.assertIsNone(self.window.job)

    def offline(self):
        self.inputs.assert_not_called()
        self.window.capture.start.assert_not_called()
        self.assertEqual(self.steam.mock_calls, [])
        self.assertFalse(self.window.publish.isEnabled())
        self.assertFalse(self.window.publish.isChecked())

    def test_startup_and_full_demo_remain_offline(self):
        w = self.window
        self.assertEqual(w.mode, "off")
        self.assertFalse(w.start_btn.isEnabled())
        for tab in w.tabs:
            tab.click()
        self.offline()
        w.try_btn.click()
        w.demo_timer.stop()
        # Advance the actual demo without waiting for its wall-clock timer.
        seen = []
        for _ in range(6 * len(demo.SEQUENCE)):
            w.demo_step()
            if not seen or seen[-1] != w.current:
                seen.append(w.current)
        self.assertEqual(seen, [None, "a", "b", None])
        self.assertFalse(w.view.pix.isNull())
        w.publish.setChecked(True)  # even programmatic activation is rejected
        self.offline()
        self.assertFalse(self.lib.root.exists())
        w.stop_btn.click()
        self.assertIsNone(w.view.pix)

    def test_import_drag_crop_save_and_reopen(self):
        w = self.window
        path = self.root / "模拟画面.png"
        path.write_bytes(cv2.imencode(".png", self.frames["a"])[1].tobytes())
        ui.QFileDialog.getOpenFileName.return_value = (str(path), "")
        w.load_btn.click()
        self.assertEqual(w.mode, "file")
        self.assertIsNone(w.current)
        self.assertFalse(self.lib.root.exists())

        def drag(dialog):
            dialog.game.setEditText("星港飞行")
            dialog.picture.resize(768, 580)  # exercise letterbox coordinates
            origin = dialog.picture.box().topLeft()
            QTest.mousePress(dialog.picture, Qt.LeftButton, pos=origin + QPoint(540, 286))
            QTest.mouseRelease(dialog.picture, Qt.LeftButton, pos=origin + QPoint(228, 146))
            dialog.commit()
            return dialog.result()

        with patch.object(CropDialog, "exec", drag):
            w.crop_btn.click()
        saved = Library(self.lib.root)
        self.assertEqual(len(saved.games), 1)
        key = next(iter(saved.games))
        self.assertEqual(saved.games[key], "星港飞行")
        self.assertEqual(w.current, key)
        self.assertEqual(w.crops.count(), 1)
        self.assertFalse(w.crops.item(0).icon().isNull())
        (template,) = saved.load_templates()
        np.testing.assert_array_equal(template.image, self.frames["a"][146:286, 228:540])
        self.assertEqual(len(list(self.lib.root.rglob("*.png"))), 1)
        reopened = ui.Window(saved, tray=False)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.mode, "off")
        reopened.load_file(path)
        self.assertEqual(reopened.now.text(), "星港飞行")
        self.assertFalse(reopened.publish.isEnabled())
        reopened.capture.start.assert_not_called()
        self.offline()

    def test_cropping_history_and_invalid_area(self):
        dialog = CropDialog(self.window, self.frames["b"], self.lib)
        dialog.set_history([self.frames["a"], self.frames["b"]])
        dialog.game.setEditText("临时游戏")
        dialog.picture.start, dialog.picture.end = (0.2, 0.3), (0.21, 0.31)
        dialog.commit()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(self.lib.games, {})
        self.assertFalse(self.lib.items)
        dialog.findChild(QSlider).setValue(0)
        self.assertIs(dialog.frame, self.frames["a"])
        self.assertIsNone(dialog.picture.selection())
        dialog.role.setCurrentIndex(dialog.role.findData("idle"))
        self.assertFalse(dialog.game.isEnabled())
        self.offline()

    def home_file(self, frame):
        path = self.root / "主画面.png"
        path.write_bytes(cv2.imencode(".png", frame)[1].tobytes())
        ui.QFileDialog.getOpenFileName.return_value = (str(path), "")

    def test_preset_picker_search_then_badge_only_without_importing_neighbours(self):
        w = self.window
        title = "马力欧卡丁车世界"
        frame = home(icon(1), icon(2), icon(3), active=(0,))
        prints = {title: (fingerprint(icon(1)),), "咚奇刚 蕉力全开": (fingerprint(icon(3)),)}

        def pick(dlg):
            dlg.search.setText("mkw")
            visible = [item for item in dlg.items() if not item.isHidden()]
            self.assertEqual([item.data(Qt.UserRole) for item in visible], [title])
            visible[0].setCheckState(Qt.Checked)
            dlg.search.setText("王泪")
            self.assertTrue(dlg.save_btn.isEnabled())
            dlg.save_btn.click()
            return dlg.result()

        def calibrate(dlg):
            self.assertTrue(dlg.rows[2][0].isChecked())
            self.assertTrue(dlg.badge_only.isEnabled())
            dlg.badge_only.click()
            return dlg.result()

        with patch.object(ui.PresetDialog, "exec", pick):
            w.presets_btn.click()
        self.assertEqual(len(self.lib.games), 1)
        self.assertFalse(w.del_crop.isEnabled())
        self.assertIn("内置", w.crops.item(0).text())
        again = ui.PresetDialog(w, self.lib)
        bound = next(i for i in again.items() if i.data(Qt.UserRole) == title)
        self.assertFalse(bound.flags() & Qt.ItemIsEnabled)
        again.reject()
        self.home_file(frame)
        with (
            patch.object(enroll, "PRINTS", prints),
            patch("docklink.home.PRINTS", prints),
            patch.object(ui.HomeDialog, "exec", calibrate),
        ):
            w.home_btn.click()
        lib = Library(self.lib.root)
        self.assertEqual(list(lib.games.values()), ["[NS2] " + title])
        self.assertEqual(lib.presets, {w.current: title})
        self.assertEqual([t.role for t in lib.load_templates()], ["badge"])
        self.offline()

    def test_home_file_mixes_presets_custom_names_and_exclusions(self):
        w = self.window
        self.home_file(home(icon(1), icon(2), icon(3), active=(0,)))
        prints = {
            "马力欧卡丁车世界": (fingerprint(icon(1)),),
            "咚奇刚 蕉力全开": (fingerprint(icon(3)),),
        }
        original = []

        def review(dialog):
            original.extend((c.isChecked(), b.currentText()) for c, b, _ in dialog.rows)
            dialog.rows[1][1].setEditText("自定义星港")
            dialog.rows[2][0].click()
            dialog.save_btn.click()
            return dialog.result()

        with patch.object(enroll, "PRINTS", prints), patch.object(ui.HomeDialog, "exec", review):
            w.import_home.click()
        ui.QFileDialog.getOpenFileName.assert_called_once()
        self.assertEqual(w.mode, "file")
        self.assertEqual(
            original,
            [(True, "[NS2] 马力欧卡丁车世界"), (False, ""), (True, "[NS2] 咚奇刚 蕉力全开")],
        )
        saved = Library(self.lib.root)
        self.assertCountEqual(saved.games.values(), ["[NS2] 马力欧卡丁车世界", "自定义星港"])
        self.assertCountEqual([t.role for t in saved.load_templates()], ["icon", "icon", "badge"])
        self.assertEqual(saved.games[w.current], "[NS2] 马力欧卡丁车世界")
        self.assertEqual(len(list(self.lib.root.rglob("*.png"))), 3)
        self.assertIsNone(w.editor)
        self.offline()

    def test_covered_home_only_enables_reviewed_presets_never_saves_partial_images(self):
        self.home_file(picker(home(icon(1), icon(2), icon(3))))
        prints = {
            "马力欧卡丁车世界": (fingerprint(icon(1)),),
            "咚奇刚 蕉力全开": (fingerprint(icon(3)),),
        }

        def review(dialog):
            items = list(dialog.items())
            self.assertEqual([i.data(Qt.UserRole) for i in items], list(prints))
            self.assertEqual(dialog.chosen(), [])
            self.assertFalse(dialog.save_btn.isEnabled())
            items[1].setCheckState(Qt.Checked)
            dialog.save_btn.click()
            return dialog.result()

        with patch("docklink.home.PRINTS", prints), patch.object(ui.PresetDialog, "exec", review):
            self.window.home_btn.click()
        saved = Library(self.lib.root)
        self.assertEqual(list(saved.presets.values()), ["咚奇刚 蕉力全开"])
        self.assertEqual(list(saved.games.values()), ["[NS2] 咚奇刚 蕉力全开"])
        self.assertEqual(saved.items, [])
        self.assertFalse(list(self.lib.root.rglob("*.png")))
        self.assertIsNone(self.window.current)
        self.offline()

    def test_unidentified_picker_never_opens_full_crop_editor(self):
        self.home_file(picker(home(icon(13), icon(14))))
        with patch("docklink.home.PRINTS", {}), patch.object(ui.HomeDialog, "exec") as editor:
            self.window.home_btn.click()
        editor.assert_not_called()
        self.assertIn("遮挡", self.window.msg.text())
        self.assertFalse(self.lib.file.exists())
        self.offline()

    def test_low_contrast_marker_needs_explicit_confirmation(self):
        tile = icon(7)
        tile[153:] = 0
        frame = home(tile, icon(2), icon(3), icon(4))
        cv2.putText(
            region(frame, rect(0)),
            "ACTIVE",
            (111, 223),
            cv2.FONT_HERSHEY_DUPLEX,
            0.76,
            (255,) * 3,
            2,
            cv2.LINE_AA,
        )
        dlg = ui.HomeDialog(self.window, frame, self.lib)
        self.assertTrue(dlg.use_badge.isEnabled())
        self.assertFalse(dlg.use_badge.isChecked())
        self.assertFalse(dlg.badge_only.isEnabled())
        dlg.use_badge.click()
        dlg.badge_only.click()
        self.assertEqual([t.role for t in self.lib.load_templates()], ["badge"])
        self.assertFalse(self.lib.games)
        self.offline()

    def test_home_alias_completion_reuses_existing_english_title(self):
        title = "The Legend of Zelda: Tears of the Kingdom"
        key = self.lib.add_game(title)
        self.home_file(home(icon(1), icon(2)))

        def complete(dialog):
            check, box, _ = dialog.rows[0]
            comp = box.completer()
            comp.setCompletionPrefix("王泪")
            self.assertEqual(comp.completionCount(), 1)
            self.assertEqual(comp.currentCompletion(), title)
            comp.activated[QModelIndex].emit(comp.currentIndex())
            self.assertEqual(box.currentText(), title)
            self.assertTrue(check.isChecked())
            self.assertFalse(dialog.use_badge.isChecked())
            dialog.save_btn.click()
            return dialog.result()

        with patch.object(enroll, "PRINTS", {}), patch.object(ui.HomeDialog, "exec", complete):
            self.window.enroll_home()
        saved = Library(self.lib.root)
        self.assertEqual(saved.games, {key: title})
        (template,) = saved.load_templates()
        self.assertEqual((template.game_id, template.role), (key, "icon"))
        self.assertIsNone(self.window.current)
        self.assertIn("校准", self.window.msg.text())
        self.offline()

    def test_home_invalid_batch_and_cancel_write_nothing(self):
        self.home_file(home(icon(1), icon(2), active=(1,)))

        def cancel(dialog):
            for _, box, _ in dialog.rows:
                box.setEditText("重复名称")
            dialog.save_btn.click()
            self.assertEqual(dialog.result(), QDialog.Rejected)
            self.assertIn("重复", dialog.note.text())
            dialog.rows[1][1].setEditText("修正后取消")
            dialog.reject()
            return dialog.result()

        with patch.object(enroll, "PRINTS", {}), patch.object(ui.HomeDialog, "exec", cancel):
            self.window.enroll_home()
        self.assertEqual(self.lib.games, {})
        self.assertEqual(self.lib.items, [])
        self.assertFalse(self.lib.root.exists())
        self.assertIsNone(self.window.editor)
        self.offline()

    def prepare_live(self):
        w = self.window
        keys = {k: self.lib.add_game(name) for k, name in demo.NAMES.items()}
        for sample in self.templates:
            if sample.role in ("title", "idle"):
                self.lib.add_crop(
                    keys.get(sample.game_id, ""),
                    sample.role,
                    self.frames[sample.game_id or "idle"],
                    sample.rect,
                )
        w.library_changed()
        self.lib.device = list(self.device)
        self.lib.steam_dir, self.lib.account = str(self.root), "123"
        (self.root / "steam.exe").touch()
        self.steam.list_accounts.return_value = ["123"]
        self.steam.active_account.return_value = "123"
        bridge = self.steam.SteamBridge.return_value
        bridge.is_running.return_value = True
        bridge.installed.return_value = self.lib.games.copy()
        self.offline()
        w.refresh_btn.click()
        self.inputs.assert_called_once()
        w.start_btn.click()
        self.ask.assert_called_once()
        w.capture.start.assert_not_called()
        self.ask.return_value = True
        w.start_btn.click()
        w.capture.start.assert_called_once_with(*self.device)
        self.assertEqual(w.mode, "live")
        self.assertFalse(w.publish.isEnabled())
        return keys, bridge

    def emit(self, key, n):
        for _ in range(n):
            self.window.capture.frame.emit(self.frames[key])
            self.drain()

    def test_explicit_live_arm_switch_idle_and_stop(self):
        w = self.window
        keys, bridge = self.prepare_live()
        self.emit("a", 2)
        self.assertEqual(w.current, keys["a"])
        self.assertEqual(self.steam.mock_calls, [])
        w.publish.click()
        self.assertTrue(w.heartbeat.isActive())
        bridge.play.assert_called_once_with(keys["a"])
        self.emit("b", 2)
        self.assertEqual(bridge.play.call_args_list, [call(keys["a"]), call(keys["b"])])
        self.emit("idle", 3)
        bridge.stop.assert_called_once()
        self.emit("a", 2)
        self.assertEqual(bridge.play.call_count, 3)
        w.capture.frame.emit(self.frames["b"])  # result queued before stop
        w.stop_btn.click()
        self.drain()
        self.assertEqual(w.mode, "off")
        self.assertIsNone(w.last)
        self.assertIsNone(w.current)
        self.assertFalse(w.history)
        self.assertFalse(w.heartbeat.isActive())
        self.assertFalse(w.publish.isChecked())
        bridge.close.assert_called_once()
        bridge.sync.assert_not_called()
        w.capture.stop.assert_called_once()
        w.capture.frame.emit(self.frames["a"])
        self.assertIsNone(w.last)
        self.assertEqual(bridge.play.call_count, 3)

    def test_language_changes_do_not_restart_capture_or_send_steam_updates(self):
        from docklink.i18n import language, tr
        from docklink.widgets import apply_language

        self.addCleanup(apply_language, language())
        w = self.window
        keys, bridge = self.prepare_live()
        self.emit("a", 2)
        w.publish.click()
        original_name = w.now.text()
        tracker = w.track
        calls = list(bridge.mock_calls)
        before = self.lib.file.read_bytes()
        for code in ("ja", "zh_TW", "en", "zh_CN"):
            w.language_box.setCurrentIndex(w.language_box.findData(code))
            self.assertEqual(w.mode, "live")
            self.assertIs(w.track, tracker)
            self.assertEqual(w.current, keys["a"])
            self.assertEqual(w.now.text(), original_name)
            self.assertEqual(w.badge.text(), tr("正在采集"))
            self.assertTrue(w.publish.isChecked())
            self.assertFalse(w.bt_enabled.isChecked())
            self.assertTrue(w.heartbeat.isActive())
            self.assertEqual(w.devices.currentData(), self.device)
            self.assertEqual(self.lib.file.read_bytes(), before)
        self.inputs.assert_called_once()
        w.capture.start.assert_called_once()
        w.capture.stop.assert_not_called()
        self.assertEqual(bridge.mock_calls, calls)

    def test_home_registration_disarms_live_sync_until_manually_rearmed(self):
        w = self.window
        keys, bridge = self.prepare_live()
        self.emit("a", 2)
        w.publish.click()
        bridge.play.assert_called_once_with(keys["a"])
        source = home(icon(1), icon(2), active=(1,))
        w.capture.frame.emit(source)
        self.drain()
        self.assertTrue(w.publish.isChecked())

        def save(dialog):
            dialog.rows[1][1].setEditText("新游戏")
            dialog.save_btn.click()
            return dialog.result()

        with patch.object(enroll, "PRINTS", {}), patch.object(ui.HomeDialog, "exec", save):
            w.home_btn.click()
        ui.QFileDialog.getOpenFileName.assert_not_called()
        self.assertEqual(w.mode, "live")
        self.assertFalse(w.publish.isChecked())
        self.assertFalse(w.heartbeat.isActive())
        bridge.close.assert_called_once()
        for _ in range(2):
            w.capture.frame.emit(source)
            self.drain()
        self.assertEqual(w.now.text(), "新游戏")
        bridge.play.assert_called_once_with(keys["a"])
        bridge.sync.assert_not_called()
        w.capture.stop.assert_not_called()

    def test_device_failure_disarms_and_prevents_automatic_restart(self):
        w = self.window
        _, bridge = self.prepare_live()
        self.emit("a", 2)
        w.publish.click()
        w.capture.failed.emit("模拟断开")
        self.assertEqual(w.mode, "off")
        self.assertFalse(w.publish.isChecked())
        self.assertFalse(w.history)
        bridge.close.assert_called_once()
        restarted = ui.Window(Library(self.lib.root), tray=False)
        self.addCleanup(restarted.close)
        self.assertFalse(restarted.start_btn.isEnabled())
        self.assertFalse(restarted.publish.isChecked())
        restarted.capture.start.assert_not_called()
        self.inputs.assert_called_once()
        self.steam.SteamBridge.assert_called_once()


if __name__ == "__main__":
    unittest.main()
