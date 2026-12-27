"""Use only synthetic Steam directories. Compile the pipe client in a temp dir."""

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from docklink import steam

G1, G2 = "1" * 32, "b" * 32
ACCOUNT = "23567"
TITLE = "马力欧卡丁车 世界 (Switch 2)"
# An existing unrelated entry with mixed-case fields, custom tags, unknown
# fields and opaque non-UTF-8 data. Deliberately independent of our encoder.
OTHER = (
    b"\x00"
    b"0\0\x02appid\0\x89\xab\xcd\xef\x01appname\0Other\0"
    b"\x01exe\0"
    b'"C:\\Other.exe"\0'
    b"\x01custom\0\xff\xfe\0"
    b"\x03ratio\0\x01\x02\x03\x04\x07big\0abcdefgh"
    b"\x00tags\0\x01"
    b"0\0Action\0\x08\x08"
)
ORIGINAL = b"\x00shortcuts\0" + OTHER + b"\x08\x08"


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        base = Path(ctx.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "中文路径" / "Steam"
        self.config = self.root / "userdata" / ACCOUNT / "config"
        self.config.mkdir(parents=True)
        self.path = self.config / "shortcuts.vdf"
        self.holder = base / "状态程序" / "Holder.exe"
        self.holder.parent.mkdir()
        self.holder.touch()
        (self.root / "steam.exe").touch()
        self.running = ctx.enter_context(patch.object(steam, "_running", return_value=False))
        self.user = ctx.enter_context(patch.object(steam, "active_account", return_value=ACCOUNT))
        self.install = ctx.enter_context(patch.object(steam, "find_steam", return_value=self.root))
        self.popen = ctx.enter_context(patch.object(steam.subprocess, "Popen"))
        self.lease = ctx.enter_context(patch.object(steam, "_Lease"))
        self.bridge = steam.SteamBridge(self.root, ACCOUNT, self.holder)
        ctx.callback(self.bridge.close)

    def test_account_selection(self):
        for name in ("0", "3", "shared", "-1"):
            (self.root / "userdata" / name).mkdir()
        self.assertEqual(steam.list_accounts(self.root), [ACCOUNT, "3"])
        with self.assertRaises(steam.SteamError):
            steam.SteamBridge(self.root, "../config", self.holder)

    def test_first_install_and_rename(self):
        self.config.rmdir()
        self.assertEqual(self.bridge.installed(), {})
        self.assertIsNone(self.bridge.sync({G1: TITLE}))
        self.assertEqual(self.bridge.installed(), {G1: TITLE})
        data = self.path.read_bytes()
        self.assertIn(f'"{self.holder}"'.encode("utf-8"), data)
        self.assertIn(TITLE.encode("utf-8"), data)
        old_app = data.split(b"\x02appid\0")[1][:4]
        self.assertTrue(old_app[3] & 128)
        self.assertIsNone(self.bridge.sync({G1: TITLE}))
        self.assertEqual(list(self.config.glob("*.bak")), [])
        backup = self.bridge.sync({G1: "中文新名称"})
        self.assertEqual(backup.read_bytes(), data)
        self.assertIn(b"\x02appid\0" + old_app, self.path.read_bytes())
        self.assertEqual(self.bridge.installed(), {G1: "中文新名称"})

    def test_roundtrip_preserves_other_games_and_custom_fields(self):
        self.path.write_bytes(ORIGINAL)
        backup = self.bridge.sync({G1: TITLE, G2: "其他"})
        self.assertEqual(backup.read_bytes(), ORIGINAL)
        self.assertIn(OTHER, self.path.read_bytes())
        saved = self.path.read_bytes().replace(
            b"\x01AppName\0", b"\x01future\0value\0\x01AppName\0"
        )
        self.path.write_bytes(saved)
        self.bridge.sync({G2: "其他2"})
        self.assertIn(b"\x01future\0value\0", self.path.read_bytes())
        self.assertEqual(self.bridge.installed(), {G2: "其他2"})
        self.holder.unlink()
        self.bridge.sync({})
        self.assertEqual(self.path.read_bytes(), ORIGINAL)

    def test_bad_files_never_overwritten(self):
        for bad in (
            b"",
            ORIGINAL[:-1],
            ORIGINAL + b"\0",
            ORIGINAL.replace(b"\x07big", b"\xffbig"),
            ORIGINAL.replace(b"\x00shortcuts", b"\x00another"),
        ):
            with self.subTest(bad=bad):
                self.path.write_bytes(bad)
                with self.assertRaises(steam.SteamError):
                    self.bridge.sync({G1: TITLE})
                self.assertEqual(self.path.read_bytes(), bad)
        self.assertEqual(list(self.config.glob("*.bak")), [])

    def test_invalid_input_no_mutation(self):
        for mapping in ({"steam://run/1": TITLE}, {G1: "Bad\0game"}, {G1: "   "}, {G1: "a" * 300}):
            with self.assertRaises(steam.SteamError):
                self.bridge.sync(mapping)
        self.assertFalse(self.path.exists())

    def test_running_and_concurrent_edits(self):
        self.path.write_bytes(ORIGINAL)
        self.running.return_value = True
        with self.assertRaises(steam.SteamError):
            self.bridge.sync({G1: TITLE})
        self.running.side_effect = [False, True]
        with self.assertRaises(steam.SteamError):
            self.bridge.sync({G1: TITLE})
        self.assertEqual(self.path.read_bytes(), ORIGINAL)
        self.running.side_effect = None
        self.running.return_value = False
        with patch.object(self.bridge, "_read", side_effect=[ORIGINAL, steam._EMPTY]):
            with self.assertRaises(steam.SteamError):
                self.bridge.sync({G1: TITLE})
        self.assertEqual(self.path.read_bytes(), ORIGINAL)
        self.assertFalse(list(self.config.glob("*.tmp")))

    def test_replace_failure_leaves_file_intact(self):
        self.path.write_bytes(ORIGINAL)
        with patch.object(steam.os, "replace", side_effect=PermissionError("locked")):
            with self.assertRaises(steam.SteamError):
                self.bridge.sync({G1: TITLE})
        self.assertEqual(self.path.read_bytes(), ORIGINAL)
        self.assertFalse(list(self.config.glob("*.tmp")))

    def test_play_switch_and_stop(self):
        self.bridge.sync({G1: TITLE, G2: "第二款"})
        (app_id,) = struct.unpack("<I", self.path.read_bytes().split(b"\x02appid\0")[1][:4])
        self.running.return_value = True
        self.assertTrue(self.bridge.play(G1))
        self.popen.assert_called_once_with(
            [str(self.root / "steam.exe"), f"steam://rungameid/{app_id * 4294967296 + 33554432}"],
            cwd=self.root,
        )
        self.assertFalse(self.bridge.play(G1))
        self.assertEqual(self.popen.call_count, 1)
        self.assertTrue(self.bridge.play(G2))
        self.lease.return_value.close.assert_called_once()
        self.assertEqual(self.popen.call_count, 2)
        self.lease.return_value.healthy.return_value = False
        self.assertTrue(self.bridge.play(G2))
        self.assertEqual(self.popen.call_count, 3)
        with self.assertRaises(steam.SteamError):
            self.bridge.play(G2)
        self.assertEqual(self.popen.call_count, 3)
        self.bridge.stop()
        self.bridge.stop()
        self.assertEqual(self.lease.return_value.close.call_count, 3)

    def test_no_untrusted_shortcut_runs(self):
        self.bridge.sync({G1: TITLE})
        data = self.path.read_bytes()
        with self.assertRaises(steam.SteamError):
            self.bridge.play(G1)
        self.running.return_value = True
        self.user.return_value = "1"
        with self.assertRaises(steam.SteamError):
            self.bridge.play(G1)
        self.user.return_value = ACCOUNT
        for gid in (G2, "steam://run/1", G1 + " --other"):
            with self.assertRaises(steam.SteamError):
                self.bridge.play(gid)
        appid = data.split(b"\x02appid\0")[1][:4]
        for edited in (
            data.replace(b"Holder.exe", b"Other.exe"),
            data.replace(b'StartDir\0"', b'StartDir\0"bad-'),
            data.replace(b"ShortcutPath\0\0", b"ShortcutPath\0steam://run/1\0"),
            data.replace(G1.encode(), G1.encode() + b" --bad"),
            data[:-2]
            + OTHER.replace(b"0\0", b"1\0", 1).replace(b"\x89\xab\xcd\xef", appid)
            + b"\x08\x08",
        ):
            self.path.write_bytes(edited)
            with self.assertRaises(steam.SteamError):
                self.bridge.play(G1)
        self.lease.assert_not_called()
        self.popen.assert_not_called()

    def test_launch_failure_cleans_up(self):
        self.bridge.sync({G1: TITLE})
        self.running.return_value = True
        self.popen.side_effect = OSError("mock")
        with self.assertRaises(steam.SteamError):
            self.bridge.play(G1)
        self.lease.return_value.close.assert_called_once()


@unittest.skipUnless(os.name == "nt", "Windows named pipes")
class HolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        csc = (
            Path(os.environ["SystemRoot"])
            / "Microsoft.NET"
            / "Framework64"
            / "v4.0.30319"
            / "csc.exe"
        )
        if not csc.is_file():
            csc = shutil.which("csc.exe")
        if not csc:
            raise unittest.SkipTest(".NET Framework csc not installed")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.holder = Path(tmp.name) / "临时Holder.exe"
        src = Path(__file__).resolve().parents[1] / "native" / "Holder.cs"
        subprocess.run(
            [csc, "/nologo", "/target:winexe", "/optimize+", f"/out:{cls.holder}", src],
            check=True,
            timeout=30,
        )

    def child(self, game_id):
        p = subprocess.Popen([self.holder, "--docklink-holder", game_id])

        def cleanup():
            if p.poll() is None:
                p.kill()
            p.wait(timeout=5)

        self.addCleanup(cleanup)
        return p

    def test_manual_start_exits(self):
        self.assertNotEqual(self.child(uuid4().hex).wait(timeout=5), 0)
        self.assertEqual(self.child("bad id").wait(timeout=5), 2)

    def test_live_pipe_and_stop(self):
        gid = uuid4().hex
        bridge = steam.SteamBridge(self.holder.parent, ACCOUNT, self.holder)
        self.addCleanup(bridge.close)
        bridge._lease = lease = steam._Lease(gid)
        bridge._game = gid
        p = self.child(gid)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.assertTrue(lease.healthy())
            if lease.connected:
                break
            time.sleep(0.03)
        self.assertTrue(lease.connected)
        for _ in range(5):
            self.assertIsNone(p.poll())
            self.assertTrue(lease.healthy())
            time.sleep(0.05)
        bridge.stop()
        self.assertEqual(p.wait(timeout=5), 0)

    def test_holder_crash_allows_relaunch(self):
        gid = uuid4().hex
        lease = steam._Lease(gid)
        self.addCleanup(lease.close)
        p = self.child(gid)
        deadline = time.monotonic() + 5
        while not lease.connected and time.monotonic() < deadline:
            lease.healthy()
            time.sleep(0.02)
        self.assertTrue(lease.connected)
        p.kill()
        p.wait(timeout=5)
        self.assertFalse(lease.healthy())
        lease.close()
        retry = steam._Lease(gid)
        self.addCleanup(retry.close)
        self.assertTrue(retry.healthy())

    def test_bridge_crash_disconnects_holder(self):
        gid = uuid4().hex
        script = """
import os, sys, time
from docklink.steam import _Lease
lease = _Lease(sys.argv[1])
print("ready", flush=True)
while not lease.connected:
    lease.healthy()
    time.sleep(.02)
os._exit(23)
"""
        with subprocess.Popen(
            [sys.executable, "-B", "-c", script, gid],
            stdout=subprocess.PIPE,
            text=True,
            cwd=Path(__file__).resolve().parents[1],
        ) as server:
            try:
                self.assertEqual(server.stdout.readline().strip(), "ready")
                holder = self.child(gid)
                self.assertEqual(server.wait(timeout=5), 23)
                self.assertEqual(holder.wait(timeout=5), 0)
            finally:
                if server.poll() is None:
                    server.kill()


if __name__ == "__main__":
    unittest.main()
