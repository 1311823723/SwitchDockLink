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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from docklink import ui
from docklink.bluetooth import dialog, guestvm, runtime, session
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
        self.addCleanup(self.win.close)

    def begin(self):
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
        self.assertFalse(self.d.start_btn.isEnabled())
        self.assertFalse(self.d.consent.isChecked())
        self.probe.assert_not_called()
        self.factory.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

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
        self.win.mode = "live"
        self.win.last = home()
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
        self.assertFalse(self.win.publish.isChecked())


if __name__ == "__main__":
    unittest.main()
