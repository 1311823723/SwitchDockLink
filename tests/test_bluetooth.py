"""Offline coverage of the optional controller, including cancellation and recovery."""

import ast
import hashlib
import json
import os
import queue
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from docklink import ui
from docklink.bluetooth import dialog, guestvm, runtime, session
from docklink.bluetooth.notice import RiskDialog
from docklink.library import Library
from docklink.scan import HOME, Icon, Navigator, features

if __package__:
    from .test_scan import home, pair, region
else:
    from test_scan import home, pair, region

FAKE = runtime.Adapter("Synthetic", "#" * 64, "adda:1122")


class Resources(unittest.TestCase):
    def test_pairing_failure_stages(self):
        guest = guestvm.Guest(None, None)
        guest.process = Mock()
        guest.process.poll.return_value = None
        for previous, expected in [
            ("", "未进入可发现"),
            ("SDL_DISCOVERABLE", "未检测到主机"),
            ("SDL_DISCOVERABLE SDL_PEER", "未确认 NS2"),
            ("SDL_DISCOVERABLE SDL_PEER SDL_CONSOLE", "未完成连接"),
        ]:
            guest.output = previous + " SDL_PAIR_TIMEOUT"
            with self.assertRaisesRegex(ValueError, expected):
                guest.healthy()

    def test_manifest_and_guard_agree(self):
        manifest = runtime.manifest()
        for name, spec in manifest.items():
            self.assertEqual(name, Path(name).name)
            self.assertTrue(spec["url"].startswith("https://"))
            self.assertRegex(spec["digest"], r"^(?:[0-9a-f]{64}|[0-9a-f]{128})$")
        guard = Path(__file__).resolve().parents[1] / "native" / "BluetoothLease.cs"
        self.assertIn(manifest["usbipd.msi"]["digest"], guard.read_text("utf8"))

    def test_whitelist_both_sides(self):
        guest = ast.parse((runtime.ASSETS / "guest" / "gamepad.py").read_text("utf8"))
        keys = next(
            ast.literal_eval(n.value)
            for n in guest.body
            if isinstance(n, ast.Assign) and n.targets[0].id == "KEYS"
        )
        self.assertEqual(
            {k for values in keys.values() for k in values},
            {"B", "L", "R", "HOME", "DPAD_LEFT", "DPAD_RIGHT", "DPAD_UP", "DPAD_DOWN"},
        )
        for forbidden in ["a", "x", "y", "plus", "capture", "right\nother", "run"]:
            with self.assertRaises(ValueError):
                guestvm.Guest(None, None).press(forbidden)

    def test_parse_radios(self):
        uid = r"USB\VID_AAAA&PID_0012\test"
        raw = {"FriendlyName": "USB Radio", "InstanceId": uid}
        expected = runtime.Adapter(
            "USB Radio", hashlib.sha256(uid.upper().encode()).hexdigest(), "aaaa:0012"
        )
        self.assertEqual(runtime.parse_radios(json.dumps(raw)), [expected])
        self.assertEqual(
            runtime.parse_radios(json.dumps([raw, dict(raw, InstanceId="BTH\\FOO")])), [expected]
        )
        self.assertEqual(runtime.parse_radios(""), [])

    def test_cache_and_mismatch(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        stop = threading.Event()
        sample = {
            "digest": hashlib.sha256(b"good").hexdigest(),
            "url": "https://example.invalid/tool",
        }
        dest = root / "one"
        dest.write_bytes(b"good")
        with patch.object(runtime, "urlopen") as fetch:
            runtime.fetch(root, "one", sample, stop)
            fetch.assert_not_called()
            dest.write_bytes(b"corrupt")
            response = fetch.return_value.__enter__.return_value
            response.geturl.return_value = sample["url"]
            response.read.side_effect = [b"tampered", b""]
            with self.assertRaises(ValueError):
                runtime.fetch(root, "one", sample, stop)
            self.assertFalse(list(root.glob("*.part")))
            self.assertFalse(runtime.valid(dest, sample["digest"], stop))
            stop.set()
            with self.assertRaises(runtime.Cancelled):
                runtime.fetch(root, "one", sample, stop)


class Sessions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        guard = self.root / "Fake"
        guard.write_bytes(b"dummy")
        self.enterContext(
            patch.multiple(
                runtime, guard_exe=lambda: guard, prepare=Mock(return_value={}), unpack=Mock()
            )
        )
        self.enterContext(patch.object(session, "payload"))
        self.guest = self.enterContext(patch.object(session, "Guest")).return_value
        self.events = []
        self.actions = []
        self.worker = session.Session(self.root, FAKE, self.callback)
        self.worker.lease = Mock(process=None)

        def acquire(*args):
            self.worker.lease.process = object()
            self.actions.append("acquire")

        self.worker.lease.start.side_effect = acquire
        self.guest.release.side_effect = lambda: self.actions.append("release")
        self.worker.lease.close.side_effect = lambda: self.actions.append("undo") or 0
        self.guest.close.side_effect = lambda: self.actions.append("quit")
        self.worker.attach.set()

    def callback(self, stage, data):
        self.events.append((stage, data))
        if stage == "paired":
            self.worker.commands.put_nowait("right")
        if stage == "released":
            self.worker.stop.set()

    def test_complete(self):
        self.worker.run()
        self.assertEqual(self.actions, ["acquire", "release", "undo", "quit"])
        self.assertEqual(self.events[-1], ("closed", ("", 0)))
        self.guest.press.assert_called_once_with("right")
        self.assertFalse(list(self.root.glob("session-*")))

    def test_cancel_before_binding(self):
        self.worker.attach.clear()
        self.guest.start.side_effect = self.worker.stop.set
        self.worker.run()
        self.worker.lease.start.assert_not_called()
        self.guest.press.assert_not_called()
        self.guest.close.assert_called_once()

    def test_timeout_or_lost_connection_still_recovers(self):
        self.guest.pair.side_effect = ValueError("timeout")
        self.worker.run()
        self.assertEqual(self.events[-1], ("closed", ("timeout", 0)))
        self.assertEqual(self.actions, ["acquire", "release", "undo", "quit"])
        self.guest.press.assert_not_called()

    def test_recovery_error_has_priority(self):
        self.guest.press.side_effect = ValueError("disconnected")
        self.worker.lease.close.side_effect = None
        self.worker.lease.close.return_value = 20
        self.worker.run()
        self.assertEqual(self.events[-1], ("closed", (session.ERRORS[20], 20)))
        self.guest.close.assert_called_once()

    def test_guest_cleanup_crash_does_not_skip_host(self):
        self.guest.release.side_effect = ValueError("guest died")
        self.worker.run()
        self.worker.lease.close.assert_called_once()
        self.guest.close.assert_called_once()
        self.assertEqual(self.events[-1], ("closed", ("guest died", 0)))

    def test_ui_watchdog(self):
        self.worker.pulse_at -= 15
        self.worker.run()
        self.worker.lease.start.assert_not_called()
        self.assertIn("未响应", self.events[-1][1][0])


class Wizard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.library = Library(self.root)
        self.enterContext(patch.object(ui, "Capture"))
        self.probe = self.enterContext(patch.object(runtime, "adapters"))
        self.factory = self.enterContext(patch.object(dialog, "Session"))
        self.worker = self.factory.return_value
        self.worker.stop = threading.Event()
        self.worker.attach = threading.Event()
        self.worker.commands = queue.Queue(1)
        self.win = ui.Window(self.library, tray=False)
        self.d = dialog.ScanDialog(self.win, self.library)
        self.d.ended.connect(self.win.reset_bluetooth)
        self.addCleanup(self.win.close)

    def live(self):
        self.win.mode = "live"
        self.win.last = home()
        self.win.controls()

    def authorize(self):
        self.live()
        self.assertFalse(self.win.bt_enabled.isChecked())
        with patch.object(RiskDialog, "exec", return_value=QDialog.Accepted):
            self.win.bt_enabled.click()
        self.assertTrue(self.win.bluetooth_allowed())
        self.assertTrue(self.win.scan_btn.isEnabled())
        self.probe.assert_not_called()
        self.factory.assert_not_called()

    def begin(self):
        self.authorize()
        self.d.show_devices([FAKE], "")
        self.assertFalse(self.d.start_btn.isEnabled())
        self.d.begin()
        self.factory.assert_not_called()
        self.d.consent.setChecked(True)
        self.d.begin()
        self.worker.start.assert_called_once()

    def review(self, code=0):
        icon = region(home(), HOME).copy()
        self.d.nav = Navigator("home", 0)
        self.d.nav.icons = [Icon(icon, HOME, features(icon))]
        self.d.finish()
        self.d.closed(session.ERRORS.get(code, ""), code)

    def test_closed_by_default_no_device_access(self):
        self.win.auto_enroll()
        self.win.start_demo()
        self.win.demo_timer.stop()
        self.assertFalse(self.win.scan_btn.isEnabled())
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.win.bt_enabled.isEnabled())
        self.assertTrue(self.win.bt_info.isEnabled())
        self.assertFalse(self.d.detect_btn.isEnabled())
        self.assertFalse(self.d.start_btn.isEnabled())
        self.assertFalse(self.d.consent.isChecked())
        self.probe.assert_not_called()
        self.factory.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

    def test_read_only_notice_available_without_capture(self):
        with patch.object(RiskDialog, "exec", return_value=QDialog.Rejected) as shown:
            self.win.bt_info.click()
        shown.assert_called_once()
        notice = RiskDialog(self.win)
        self.assertIsNone(notice.allow_btn)
        body = " ".join(w.text() for w in notice.findChildren(QLabel))
        for term in (
            "断开",
            "有线键鼠",
            "管理员",
            "驱动",
            "防火墙",
            "误操作",
            "恢复失败",
            "手动重启",
        ):
            self.assertIn(term, body)
        self.assertFalse(self.win.bluetooth_allowed())
        self.win.capture.start.assert_not_called()
        self.probe.assert_not_called()
        self.factory.assert_not_called()

    def test_live_requires_manual_check_and_explicit_risk_confirmation(self):
        self.live()
        self.assertTrue(self.win.bt_enabled.isEnabled())
        self.assertFalse(self.win.scan_btn.isEnabled())
        self.win.bt_enabled.setChecked(True)
        self.assertFalse(self.win.bluetooth_allowed())
        self.win.bt_enabled.setChecked(False)
        with patch.object(RiskDialog, "exec", return_value=QDialog.Rejected):
            self.win.bt_enabled.click()
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.win.scan_btn.isEnabled())
        with patch.object(dialog.ScanDialog, "exec") as open_scan:
            self.win.auto_enroll()
            open_scan.assert_not_called()
        # Direct method calls and late callbacks still cannot start a session.
        self.d.detect()
        self.d.show_devices([FAKE], "")
        self.d.radios.addItem("test", FAKE)
        self.d.consent.setChecked(True)
        self.d.begin()
        self.probe.assert_not_called()
        self.factory.assert_not_called()

    def test_notice_enter_and_escape_do_not_grant(self):
        self.live()
        for key in [Qt.Key_Return, Qt.Key_Escape]:

            def dismiss():
                QTest.keyClick(self.win.editor, key)

            QTimer.singleShot(0, dismiss)
            self.win.bt_enabled.click()
            self.assertFalse(self.win.bt_enabled.isChecked())
            self.assertFalse(self.win.bluetooth_allowed())
        self.probe.assert_not_called()
        self.factory.assert_not_called()

    def test_real_notice_confirmation_only_unlocks_wizard(self):
        self.live()
        QTimer.singleShot(0, lambda: self.win.editor.allow_btn.click())
        self.win.bt_enabled.click()
        self.assertTrue(self.win.bluetooth_allowed())
        self.assertTrue(self.win.scan_btn.isEnabled())
        self.assertFalse(self.library.file.exists())
        with patch.object(dialog.ScanDialog, "exec", return_value=0):
            self.win.scan_btn.click()
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.win.scan_btn.isEnabled())
        self.probe.assert_not_called()
        self.factory.assert_not_called()

    def test_stop_during_notice_cannot_grant(self):
        self.live()
        QTimer.singleShot(0, self.win.stop)
        self.win.bt_enabled.click()
        self.assertFalse(self.win.bluetooth_allowed())
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.win.scan_btn.isEnabled())
        self.assertEqual(self.win.mode, "off")

    def test_uncheck_leave_page_and_stop_revoke_permission(self):
        for revoke in (self.win.bt_enabled.click, lambda: self.win.show_page(1), self.win.stop):
            self.win.show_page(0)
            self.authorize()
            revoke()
            self.assertFalse(self.win.bt_enabled.isChecked())
            self.assertFalse(self.win.scan_btn.isEnabled())
            self.d.detect()
            self.probe.assert_not_called()
            self.factory.assert_not_called()
        self.assertFalse(self.library.file.exists())

    def test_reselecting_a_radio_clears_adapter_consent(self):
        self.authorize()
        self.d.show_devices([FAKE, runtime.Adapter("Other", "c" * 64, "7777:2222")], "")
        self.assertFalse(self.d.consent.isEnabled())
        self.d.radios.setCurrentIndex(1)
        self.d.consent.click()
        self.assertTrue(self.d.start_btn.isEnabled())
        self.d.radios.setCurrentIndex(2)
        self.assertFalse(self.d.consent.isChecked())
        self.assertFalse(self.d.start_btn.isEnabled())
        self.d.begin()
        self.factory.assert_not_called()

    def test_manual_detection_then_separate_device_approval(self):
        self.authorize()
        wizard = dialog.ScanDialog(self.win, self.library)
        wizard.ended.connect(self.win.reset_bluetooth)
        self.probe.return_value = [FAKE]
        self.assertTrue(wizard.detect_btn.isEnabled())
        self.assertFalse(wizard.consent.isEnabled())
        with patch.object(dialog.threading, "Thread") as thread:
            wizard.detect_btn.click()
            wizard.detect()
            thread.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.app.processEvents()
        self.probe.assert_called_once()
        self.assertTrue(wizard.consent.isEnabled())
        self.assertFalse(wizard.start_btn.isEnabled())
        wizard.consent.click()
        self.factory.assert_not_called()
        wizard.start_btn.click()
        self.worker.start.assert_called_once()
        self.assertFalse(wizard.detect_btn.isEnabled())
        wizard.finish()
        wizard.closed("", 0)
        self.assertFalse(self.win.bluetooth_allowed())

    def test_dismissed_wizard_ignores_pending_detection(self):
        self.authorize()
        wizard = dialog.ScanDialog(self.win, self.library)
        with patch.object(dialog.threading, "Thread") as thread:
            wizard.detect_btn.click()
            wizard.reject()
            thread.call_args.kwargs["target"]()
        wizard.found.emit([FAKE], "")
        self.app.processEvents()
        self.probe.assert_not_called()
        self.assertEqual(wizard.radios.count(), 0)
        self.assertFalse(wizard.consent.isEnabled())
        self.assertFalse(wizard.start_btn.isEnabled())
        self.factory.assert_not_called()

    def test_failed_attempt_consumes_both_permissions(self):
        self.begin()
        self.d.closed("timeout", 0)
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.d.consent.isChecked())
        self.assertFalse(self.d.detect_btn.isEnabled())
        self.d.detect()
        self.d.show_devices([FAKE], "")
        self.d.begin()
        self.probe.assert_not_called()
        self.worker.start.assert_called_once()

    def test_check_two_fresh_frames_then_cancel(self):
        self.begin()
        self.d.on_frame(pair())
        self.d.receive("check", "check")
        for frame in (pair(), home(), pair()):
            self.d.on_frame(frame)
            self.assertFalse(self.worker.attach.is_set())
        self.d.on_frame(pair())
        self.assertTrue(self.worker.attach.is_set())
        self.d.reject()
        self.assertTrue(self.worker.stop.is_set())
        self.assertIsNotNone(self.d.worker)
        self.d.closed("", 0)
        self.assertIsNone(self.d.worker)
        self.assertFalse(self.win.bluetooth_allowed())
        self.assertFalse(list(self.root.iterdir()))

    def test_lost_signal_and_failed_recovery_cannot_commit(self):
        self.begin()
        self.d.received -= 5
        self.d.heartbeat()
        self.assertTrue(self.worker.stop.is_set())
        self.review(20)
        self.assertNotEqual(self.d.stack.currentWidget(), self.d.table)
        self.d.commit()
        self.assertFalse(self.library.file.exists())

    def test_explicit_review_required(self):
        self.begin()
        self.review()
        self.assertFalse(self.win.bluetooth_allowed())
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.library.file.exists())
        self.d.table.item(0, 1).setText("Test game")
        self.assertEqual(self.d.table.item(0, 0).checkState(), Qt.Checked)
        self.assertFalse(self.library.file.exists())
        self.d.commit()
        self.assertEqual(list(Library(self.root).games.values()), ["Test game"])

    def test_existing_icons_left_unchecked(self):
        self.library.add_icons([("Mine", HOME, region(home(), HOME))])
        self.begin()
        self.review()
        self.assertEqual(self.d.table.item(0, 1).text(), "Mine")
        self.assertEqual(self.d.table.item(0, 0).checkState(), Qt.Unchecked)

    def test_pause_only_on_start_then_resume_passive(self):
        self.authorize()
        self.win.refresh_tracker()
        old = self.win.track

        def fake_exec(d):
            self.assertIs(old, self.win.track)
            d.show_devices([FAKE], "")
            d.consent.setChecked(True)
            d.begin()
            self.assertIsNone(self.win.track)
            self.win.new_frame(home())
            self.assertIsNone(self.win.job)
            d.reject()
            d.closed("", 0)
            return 0

        with patch.object(dialog.ScanDialog, "exec", fake_exec):
            self.win.auto_enroll()
        self.assertIsNotNone(self.win.track)
        self.assertIsNone(self.win.editor)
        self.assertIsNone(self.win.scanner)
        self.assertFalse(self.win.bt_enabled.isChecked())
        self.assertFalse(self.win.publish.isChecked())


if __name__ == "__main__":
    unittest.main()
