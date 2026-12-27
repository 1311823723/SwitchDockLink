"""Explicitly requested, pinned, per-user controller runtime. No import-time probes."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from ..i18n import tr

ASSETS = Path(__file__).parent
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
QEMU = "qemu-system-x86_64.exe"


class Cancelled(Exception):
    pass


def check(stop):
    if stop.is_set():
        raise Cancelled


def manifest():
    return json.loads((ASSETS / "pinned.json").read_text("utf-8"))


def guard_exe():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "BluetoothLease.exe"
    return ASSETS.parents[1] / "build" / "BluetoothLease.exe"


def valid(file, digest, stop):
    if not file.is_file():
        return False
    alg = hashlib.sha512() if len(digest) == 128 else hashlib.sha256()
    with file.open("rb") as f:
        while block := f.read(1024 * 1024):
            check(stop)
            alg.update(block)
    return alg.hexdigest() == digest


def fetch(folder, name, spec, stop):
    dest = folder / name
    if valid(dest, spec["digest"], stop):
        return
    check(stop)
    tmp = folder / (uuid4().hex + ".part")
    try:
        req = Request(spec["url"], headers={"User-Agent": "SwitchDockLink-Bluetooth/1"})
        with urlopen(req, timeout=32) as src, tmp.open("xb") as out:
            if not src.geturl().startswith("https://"):
                raise ValueError(tr("下载来源必须使用 HTTPS。"))
            while chunk := src.read(256 * 1024):
                check(stop)
                out.write(chunk)
                if out.tell() > 550 * 1024 * 1024:
                    raise ValueError(tr("下载文件超过大小限制。"))
        if not valid(tmp, spec["digest"], stop):
            raise ValueError(tr("{0} 校验失败，未运行。请重试或检查下载地址。", name))
        os.replace(tmp, dest)
    except OSError as exc:
        raise ValueError(tr("无法下载 {0}。请检查网络或磁盘空间后重试。{1}", name, exc)) from exc
    finally:
        tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Adapter:
    name: str
    identity: str
    hardware: str


def adapters():
    # Only USB Bluetooth radios. No enumeration, scan or device selection at app startup.
    command = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "Get-PnpDevice -Class Bluetooth -PresentOnly -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Status -eq 'OK' -and $_.InstanceId -like 'USB\\VID_*' } | "
        "Select-Object FriendlyName,InstanceId | ConvertTo-Json -Compress"
    )
    out = subprocess.run(
        [
            Path(os.environ["SystemRoot"]) / r"System32\WindowsPowerShell\v1.0\powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
        ],
        capture_output=True,
        creationflags=HIDDEN,
        timeout=30,
        check=False,
    )
    return parse_radios(out.stdout.decode("utf-8-sig"))


def parse_radios(data):
    import re

    records = json.loads(data) if data.strip() else []
    result = []
    for r in records if isinstance(records, list) else [records]:
        uid = r["InstanceId"].upper()
        hw = re.match(r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})[\\&]", uid)
        if not hw:
            continue
        identity = hashlib.sha256(uid.encode("utf-8")).hexdigest()
        result.append(Adapter(r["FriendlyName"], identity, ":".join(hw.groups()).lower()))
    return result


def prepare(folder, stop, progress):
    """Download only missing files, verify all artifacts, extract only under this cache."""
    files = manifest()
    check(stop)
    folder.mkdir(parents=True, exist_ok=True)
    progress(tr("正在校验本机组件，缺少的文件将从官方源下载…"))
    with ThreadPoolExecutor(6) as pool:
        tasks = [pool.submit(fetch, folder, name, spec, stop) for name, spec in files.items()]
        try:
            for i, task in enumerate(as_completed(tasks), 1):
                task.result()
                progress(tr("已校验 {0} / {1} 个组件，首次下载约 620 MB", i, len(files)))
        finally:
            for task in tasks:
                task.cancel()
    check(stop)
    return files


def unpack(cache, work, stop, progress):
    # Recreate from the verified archives, never trust a left-over extracted executable.
    progress(tr("正在解包隔离环境，蓝牙仍由 Windows 使用…"))
    system = Path(os.environ["SystemRoot"]) / "System32"
    extract = work / "extract"
    commands = [
        [
            system / "msiexec.exe",
            "/a",
            cache / "7z.msi",
            "/qn",
            "/norestart",
            "TARGETDIR=" + str(extract),
        ],
    ]
    for step in range(2):
        check(stop)
        if step:
            tool = next(extract.rglob("7z.exe"), None)
            if not tool:
                raise ValueError(tr("无法解包 7-Zip，请检查安装权限。"))
            commands.append(
                [
                    tool,
                    "x",
                    "-y",
                    "-oQEMU",
                    cache / "qemu-setup.exe",
                    QEMU,
                    "qemu-img.exe",
                    "*.dll",
                    r"share\*.bin",
                    r"share\*.rom",
                    r"share\*.img",
                    r"share\keymaps\*",
                ]
            )
        result = subprocess.run(
            commands[step], cwd=work, capture_output=True, creationflags=HIDDEN, timeout=120
        )
        if result.returncode:
            raise ValueError(tr("解包蓝牙组件失败（{0}）。", result.returncode))
    check(stop)
    if not (work / "QEMU" / QEMU).is_file():
        raise ValueError(tr("缺少 QEMU 可执行文件。"))
