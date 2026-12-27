"""Private, disposable Linux guest with a single restricted serial protocol."""

from __future__ import annotations

import ctypes
import io
import os
import subprocess
import tarfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

from ..i18n import tr
from .runtime import ASSETS, HIDDEN, QEMU


def payload(cache: Path, out: Path, files):
    # No Windows folder, host USB bus or full control socket is exposed to the guest.
    with tarfile.open(out, "w") as archive:
        for item in files:
            if item.endswith((".whl", ".deb")):
                archive.add(cache / item, arcname=item, recursive=False)
        for name in ("setup.sh", "pair.sh", "gamepad.py"):
            text = (ASSETS / "guest" / name).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size = len(text)
            archive.addfile(info, io.BytesIO(text))


def kill_on_close(process):
    """Keep QEMU from surviving a crash. The USB recovery helper lives outside this job."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = wintypes.HANDLE
    kernel.CreateJobObjectW.restype = handle
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [
        handle,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [handle, handle]
    kernel.CloseHandle.argtypes = [handle]
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, Windows x64 only. LimitFlags at offset 16.
    info = (wintypes.DWORD * 36)()
    info[4] = 0x2000
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    if not (
        kernel.SetInformationJobObject(job, 9, info, ctypes.sizeof(info))
        and kernel.AssignProcessToJobObject(job, int(process._handle))
    ):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    return lambda: kernel.CloseHandle(job)


class Guest:
    def __init__(self, work, tick):
        self.work = work
        self.tick = tick
        self.process = None
        self.close_job = None
        self.output = ""
        self.lock = threading.Lock()
        self.reader = None
        self.taken = False

    def _read(self):
        while True:
            chunk = self.process.stdout.read(4096)
            if not chunk:
                return
            with self.lock:
                self.output = (self.output + chunk.decode("utf-8", "replace").replace("\r", ""))[
                    -16384:
                ]

    def text(self):
        with self.lock:
            return self.output

    def _send(self, line):
        if self.process.poll() is not None:
            raise ValueError(tr("临时蓝牙环境已退出。"))
        with self.lock:
            self.output = ""
        # QEMU's Windows stdio backend can drop bursty serial input at boot.
        for b in (line + "\n").encode("ascii"):
            self.process.stdin.write(bytes([b]))
            time.sleep(0.023)

    def healthy(self):
        text = self.text()
        if self.process.poll() is not None:
            raise ValueError(tr("临时蓝牙环境意外退出。"))
        if "SDL_TIMEOUT" in text:
            raise ValueError(tr("配对或遍历超时，请重新打开 L＋R 页面。"))
        if "SDL_PAIR_TIMEOUT" in text:
            if "SDL_DISCOVERABLE" not in text:
                raise ValueError(tr("手柄未进入可发现状态，请检查适配器与驱动兼容性。"))
            if "SDL_CONSOLE" in text:
                raise ValueError(
                    tr("检测到主机，但手柄未完成连接。请重新打开配对页或改用手动录入。")
                )
            if "SDL_PEER" in text:
                raise ValueError(
                    tr("收到蓝牙连接请求，但未确认 NS2。请确认只有目标主机处于配对状态。")
                )
            raise ValueError(tr("手柄已可发现，但未检测到主机连接。可改用另一适配器或手动录入。"))
        if "SDL_END" in text or "Traceback (most recent" in text:
            raise ValueError(tr("蓝牙已断开或无法连接。请检查适配器，重新进入 L＋R 页面再试。"))

    def wait(self, token, timeout, message):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.tick()
            self.healthy()
            if token in self.text():
                return
            time.sleep(0.08)
        raise ValueError(message)

    def start(self):
        # Relative names keep QEMU's ANSI temporary path handling out of CJK paths.
        subprocess.run(
            [
                self.work / "QEMU" / "qemu-img.exe",
                "create",
                "-f",
                "qcow2",
                "-F",
                "qcow2",
                "-b",
                "../guest.qcow2",
                "session.qcow2",
            ],
            check=True,
            capture_output=True,
            timeout=20,
            cwd=self.work,
            creationflags=HIDDEN,
        )
        args = [
            str(self.work / "QEMU" / QEMU),
            "-name",
            "SwitchDockLink-Batch",
            "-machine",
            "pc,accel=tcg",
            "-cpu",
            "max",
            "-smp",
            "2",
            "-m",
            "1536",
            "-L",
            "QEMU/share",
            "-nodefaults",
            "-no-user-config",
            "-no-reboot",
            "-display",
            "none",
            "-monitor",
            "none",
            "-serial",
            "stdio",
            "-drive",
            "file=session.qcow2,if=virtio,format=qcow2",
            "-drive",
            "file=payload.tar,format=raw,if=virtio,readonly=on",
            "-netdev",
            "user,id=lan,ipv6=off",
            "-device",
            "virtio-net-pci,netdev=lan,romfile=",
            "-object",
            "rng-builtin,id=rng0",
            "-device",
            "virtio-rng-pci,rng=rng0",
        ]
        self.process = subprocess.Popen(
            args,
            cwd=self.work,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            creationflags=HIDDEN,
            env={**os.environ, "TEMP": str(self.work), "TMP": str(self.work)},
        )
        self.close_job = kill_on_close(self.process)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.wait("login: ", 150, tr("启动隔离环境超时。"))
        self._send("root")
        self.wait("root@", 24, tr("登录本地临时系统失败。"))
        self._send("mkdir /run/nsbt && cd /run/nsbt && tar xf /dev/vdb && bash setup.sh")
        self.wait("SDL_GUEST_READY", 145, tr("加载蓝牙组件超时。请检查磁盘空间。"))

    def pair(self, hardware, notify):
        self.taken = True
        self._send("bash pair.sh " + hardware + "; printf 'SDL_%s\\n' END")
        start = time.monotonic()
        visible = None
        reminded = False
        while time.monotonic() < start + 105:
            self.tick()
            self.healthy()
            status = self.text()
            if "SDL_PAIRED" in status:
                return
            if visible is None and "SDL_DISCOVERABLE" in status:
                visible = time.monotonic()
                notify("pairing", tr("手柄已可发现，请保持 L＋R 画面…"))
            if visible and not reminded and time.monotonic() - visible > 10:
                notify(
                    "pairing",
                    tr(
                        "仍在等待配对。若还停在 L＋R 页面，可用实体手柄按 B 退出，再重新进入「更改握法／顺序」。"
                    ),
                )
                reminded = True
            time.sleep(0.1)
        raise ValueError(tr("手柄未连上。请重新打开 L＋R 页面。"))

    def press(self, button):
        if button not in {"lr", "home", "back", "left", "right", "up", "down"}:
            raise ValueError(tr("不支持此按键。"))
        self.healthy()
        self.tick()
        self._send(button)
        self.wait("SDL_RELEASED_" + button, 5, tr("未能确认松开按键，已停止。"))

    def release(self):
        if self.taken and self.process.poll() is None and "SDL_END" not in self.text():
            self._send("stop")
            end = time.monotonic() + 6
            while "SDL_END" not in self.text() and time.monotonic() < end:
                time.sleep(0.1)

    def close(self):
        if not self.process:
            return
        try:
            if self.process.poll() is None:
                # Both block devices are read-only or disposable overlays.
                self.process.terminate()
                self.process.wait(timeout=8)
        finally:
            if self.close_job:
                self.close_job()
            if self.reader:
                self.reader.join(2)
            self.process.stdin.close()
            self.process.stdout.close()
