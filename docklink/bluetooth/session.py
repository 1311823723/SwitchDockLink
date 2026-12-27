"""A single, bounded, user-initiated controller session. No dependencies at app launch."""

from __future__ import annotations

import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ..i18n import tr
from . import runtime
from .guestvm import Guest, payload

ERRORS = {
    10: "已取消管理员授权或启动。",
    11: "所选蓝牙适配器已移除或状态异常。",
    12: "USB 驱动校验失败。请重新准备组件。",
    13: "临时 USB 驱动安装失败。请检查安装权限和系统待重启状态。",
    14: "已有其他 USB 转接任务、非兼容驱动或其他版本。不会改动已有共享。",
    15: "找不到可独占的蓝牙适配器。请检查是否已被其他软件共享。",
    16: "界面长时间没有响应或操作超时。已请求归还蓝牙。",
    17: "蓝牙转接失败。系统可能不支持该适配器。",
    18: "无法启动蓝牙助手。请确认管理员权限和 Windows 防火墙已开启。",
    20: "未能确认蓝牙已恢复。请检查设备管理器和 usbipd 的共享状态。",
}


class Lease:
    """Run the guard as a separate process with an EOF and heartbeat fallback."""

    def __init__(self):
        self.process = None
        self.ready = threading.Event()
        self.last_ping = 0

    def start(self, cache, radio, tick):
        self.process = subprocess.Popen(
            [runtime.guard_exe(), radio.identity, cache / "usbipd.msi"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=runtime.HIDDEN,
            bufsize=0,
        )

        def listen():
            if self.process.stdout.readline().strip() == b"BOUND":
                self.ready.set()

        threading.Thread(target=listen, daemon=True).start()
        until = time.monotonic() + 145
        while not self.ready.wait(0.12):
            tick()
            if time.monotonic() > until:
                raise ValueError(tr("等待管理员授权或驱动安装超时。"))

    def pulse(self):
        if self.process is None:
            return
        code = self.process.poll()
        if code is not None:
            raise ValueError(tr(ERRORS.get(code, "蓝牙助手意外退出。")))
        if time.monotonic() - self.last_ping > 1:
            self.process.stdin.write(b"pulse\n")
            self.last_ping = time.monotonic()

    def close(self):
        if self.process is None:
            return None
        self.process.stdin.close()
        # Never kill an installer or the only process able to undo a USB binding.
        code = self.process.wait()
        self.process.stdout.close()
        return code


class Session(threading.Thread):
    """Keep Qt off the blocking path. UI supplies a heartbeat and queues one press at a time."""

    def __init__(self, cache, radio, notify):
        super().__init__(daemon=True)
        self.cache = cache.resolve()
        self.radio = radio
        self.notify = notify
        self.stop = threading.Event()
        self.commands = queue.Queue(maxsize=1)
        self.pulse_at = time.monotonic()
        self.lease = Lease()
        self.attach = threading.Event()

    def tick(self):
        runtime.check(self.stop)
        if time.monotonic() - self.pulse_at > 12:
            raise ValueError(tr("界面未响应，已停止遍历。"))
        self.lease.pulse()

    def control(self, guest):
        self.notify("check", tr("请在 NS2 手柄菜单打开「更改握法／顺序」，保持 L＋R 画面。"))
        deadline = time.monotonic() + 180
        while not self.attach.wait(0.12):
            self.tick()
            if time.monotonic() > deadline:
                raise ValueError(tr("未看到 L＋R 页面。请确认采集卡和主机画面。"))
        self.tick()
        self.notify("leasing", tr("正在启动临时 USB 转接，请确认 Windows 管理员授权…"))
        self.lease.start(self.cache, self.radio, self.tick)
        self.tick()
        self.notify("pairing", tr("正在配对 Pro 手柄。请停留在 L＋R 页面。"))
        guest.pair(self.radio.hardware, self.notify)
        self.notify("paired", tr("已连接，正在检查配对画面…"))
        while True:
            self.tick()
            guest.healthy()
            try:
                key = self.commands.get(timeout=0.1)
            except queue.Empty:
                continue
            self.tick()
            guest.press(key)
            self.notify("released", key)

    def run(self):
        error = ""
        code = None
        try:
            if not runtime.guard_exe().is_file():
                raise ValueError(tr("找不到 BluetoothLease.exe，请使用完整压缩包或编译助手。"))

            def update(detail):
                self.notify("preparing", detail)

            files = runtime.prepare(self.cache, self.stop, update)
            with tempfile.TemporaryDirectory(dir=self.cache, prefix="session-") as folder:
                work = Path(folder)
                runtime.unpack(self.cache, work, self.stop, update)
                payload(self.cache, work / "payload.tar", files)
                self.tick()
                guest = Guest(work, self.tick)
                try:
                    update(tr("正在启动隔离系统，约需一至两分钟。此时蓝牙仍由 Windows 使用。"))
                    guest.start()
                    self.control(guest)
                finally:
                    if self.lease.process is not None:
                        self.notify("restoring", tr("正在归还蓝牙并清理临时转接，请稍候…"))
                    try:
                        guest.release()
                    finally:
                        try:
                            code = self.lease.close()
                        finally:
                            guest.close()
        except runtime.Cancelled:
            pass
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        finally:
            if code and (not error or code == 20):
                error = tr(ERRORS.get(code, "蓝牙助手异常退出，请检查适配器。"))
            if self.lease.process is not None and code is None:
                error = tr(ERRORS[20])
            self.notify("closed", (error, code))
