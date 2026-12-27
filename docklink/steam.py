"""Offline shortcut maintenance and launch of DockLink's own Steam shortcuts."""

from __future__ import annotations

import ctypes as ct
import os
import re
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr

if os.name == "nt":
    import winreg


class SteamError(RuntimeError):
    """A configuration or launch problem suitable for display to the user."""


def find_steam() -> Path | None:
    if os.name != "nt":
        return None
    for root, key, field in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(root, key) as k:
                folder = Path(winreg.QueryValueEx(k, field)[0])
            if (folder / "steam.exe").is_file():
                return folder
        except (OSError, TypeError):
            pass
    return None


def active_account() -> str | None:
    if os.name != "nt":
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
            user = winreg.QueryValueEx(key, "ActiveUser")[0]
            return str(user) if isinstance(user, int) and user > 0 else None
    except OSError:
        return None


def list_accounts(steam_dir: Path) -> list[str]:
    folder = Path(steam_dir) / "userdata"
    if not folder.is_dir():
        return []
    active = active_account()
    try:
        users = [
            p.name
            for p in folder.iterdir()
            if re.fullmatch("[1-9][0-9]{0,9}", p.name)
            and p.is_dir()
            and not p.is_symlink()
            and not p.is_junction()
        ]
    except OSError as e:
        raise SteamError(tr("无法列出 Steam 用户目录：{0}", e)) from e
    return sorted(users, key=lambda x: (x != active, int(x)))


if os.name == "nt":
    # Give every function an explicit pointer-sized ABI on both x86 and x64.
    _kernel = ct.WinDLL("kernel32", use_last_error=True)

    class _ProcessEntry(ct.Structure):
        _fields_ = [
            ("size", wt.DWORD),
            ("usage", wt.DWORD),
            ("pid", wt.DWORD),
            ("heap", ct.c_size_t),
            ("module", wt.DWORD),
            ("threads", wt.DWORD),
            ("parent", wt.DWORD),
            ("priority", wt.LONG),
            ("flags", wt.DWORD),
            ("name", wt.WCHAR * 260),
        ]

    def _api(name, result, *args):
        fn = getattr(_kernel, name)
        fn.restype = result
        fn.argtypes = args
        return fn

    _snapshot = _api("CreateToolhelp32Snapshot", wt.HANDLE, wt.DWORD, wt.DWORD)
    _first = _api("Process32FirstW", wt.BOOL, wt.HANDLE, ct.POINTER(_ProcessEntry))
    _next = _api("Process32NextW", wt.BOOL, wt.HANDLE, ct.POINTER(_ProcessEntry))
    _close = _api("CloseHandle", wt.BOOL, wt.HANDLE)
    _pipe = _api(
        "CreateNamedPipeW",
        wt.HANDLE,
        wt.LPCWSTR,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        wt.LPVOID,
    )
    _connect = _api("ConnectNamedPipe", wt.BOOL, wt.HANDLE, wt.LPVOID)
    _invalid = ct.c_void_p(-1).value


def _running() -> bool:
    if os.name != "nt":
        raise SteamError(tr("Steam 同步仅支持 Windows。"))
    snap = _snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snap == _invalid:
        raise SteamError(tr("无法检查 Steam 进程，已停止操作。"))
    try:
        proc = _ProcessEntry()
        proc.size = ct.sizeof(proc)
        ok = _first(snap, ct.byref(proc))
        if not ok:
            raise SteamError(tr("无法读取进程列表，已停止操作。"))
        while ok:
            if proc.name.casefold() == "steam.exe":
                return True
            ok = _next(snap, ct.byref(proc))
        if ct.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise SteamError(tr("无法确认 Steam 已退出，已停止操作。"))
        return False
    finally:
        _close(snap)


class _Lease:
    """Server end of a local pipe. The holder exits on EOF even after a crash."""

    def __init__(self, game_id: str):
        # OUTBOUND | FIRST_PIPE_INSTANCE, BYTE | NOWAIT | REJECT_REMOTE_CLIENTS
        self.handle = _pipe(r"\\.\pipe\DockLink." + game_id, 0x80002, 0x09, 1, 128, 128, 0, None)
        if self.handle == _invalid:
            raise SteamError(
                tr(
                    "无法创建本地状态通道（{0}），请检查是否已运行另一个 DockLink。",
                    ct.get_last_error(),
                )
            )
        self.started = time.monotonic()
        self.connected = False

    def healthy(self) -> bool:
        # A client may connect before the server has called ConnectNamedPipe.
        if _connect(self.handle, None) or ct.get_last_error() == 535:  # ERROR_PIPE_CONNECTED
            self.connected = True
            return True
        return not self.connected and time.monotonic() - self.started < 30

    def close(self):
        if self.handle is not None:
            _close(self.handle)
            self.handle = None


# Binary KeyValues. Keep the key bytes, types, field order and raw scalar bytes,
# including unknown fields, so unrelated shortcuts survive a round trip.
@dataclass
class _KV:
    key: bytes
    kind: int
    value: bytes | list[_KV]

    def encode(self) -> bytes:
        raw = _pack(self.value) if self.kind == 0 else self.value
        return bytes([self.kind]) + self.key + b"\0" + raw


def _pack(nodes: list[_KV]) -> bytes:
    return b"".join(n.encode() for n in nodes) + b"\x08"


_EMPTY = b"\x00shortcuts\x00\x08\x08"
_MAX_SIZE = 32 * 1024 * 1024


def _parse(data: bytes) -> tuple[list[_KV], list[_KV]]:
    at = 0
    count = 0

    def c_string() -> bytes:
        nonlocal at
        end = data.index(b"\0", at)
        start, at = at, end + 1
        return data[start:end]

    def read_group(depth: int) -> list[_KV]:
        nonlocal at, count
        if depth > 24:
            raise ValueError()
        out = []
        while True:
            kind = data[at]
            at += 1
            if kind == 8:
                return out
            count += 1
            if count > 750_000:
                raise ValueError()
            key = c_string()
            if kind == 0:
                value = read_group(depth + 1)
            else:
                start = at
                if kind == 1:
                    c_string()
                elif kind == 5:  # NUL-terminated UTF-16LE
                    while data[at] or data[at + 1]:
                        at += 2
                    at += 2
                elif kind in (2, 3, 4, 6):
                    at += 4
                elif kind in (7, 9):
                    at += 8
                else:
                    raise ValueError()
                value = data[start:at]
            out.append(_KV(key, kind, value))

    try:
        roots = read_group(0)
        groups = [n for n in roots if n.key.lower() == b"shortcuts"]
        if at != len(data) or len(groups) != 1 or groups[0].kind != 0:
            raise ValueError()
        entries = groups[0].value
        if any(row.kind != 0 or not row.key.isdigit() for row in entries):
            raise ValueError()
        if len({row.key for row in entries}) != len(entries):
            raise ValueError()
        return roots, entries
    except (ValueError, IndexError) as e:
        raise SteamError(tr("无法安全解析 shortcuts.vdf，文件损坏或包含不支持的格式。")) from e


def _string(key: bytes, value: str = "") -> _KV:
    return _KV(key, 1, value.encode("utf-8") + b"\0")


def _integer(key: bytes, value: int = 0) -> _KV:
    return _KV(key, 2, struct.pack("<I", value))


def _row(game_id: str, title: str, holder: Path, app_id: int) -> _KV:
    return _KV(
        b"",
        0,
        [
            _integer(b"appid", app_id),
            _string(b"AppName", title),
            _string(b"Exe", f'"{holder}"'),
            _string(b"StartDir", f'"{holder.parent}"'),
            _string(b"icon"),
            _string(b"ShortcutPath"),
            _string(b"LaunchOptions", f"--docklink-holder {game_id}"),
            _integer(b"IsHidden"),
            _integer(b"AllowDesktopConfig"),
            _integer(b"AllowOverlay"),
            _integer(b"OpenVR"),
            _integer(b"Devkit"),
            _string(b"DevkitGameID"),
            _integer(b"DevkitOverrideAppID"),
            _integer(b"LastPlayTime"),
            _string(b"FlatpakAppID"),
            _KV(b"tags", 0, []),
        ],
    )


@dataclass
class _Shortcut:
    row: _KV
    name: _KV
    title: str
    app_id: int


def _index(entries: list[_KV], holder: Path) -> tuple[dict[str, _Shortcut], set[int]]:
    managed = {}
    used = set()
    conflicts = set()
    expected_exe = f'"{holder}"\0'.encode("utf-8")
    expected_dirs = {f'"{holder.parent}"\0'.encode("utf-8"), f"{holder.parent}\0".encode("utf-8")}
    for row in entries:
        fields = {n.key.lower(): n for n in row.value}
        for field in row.value:
            if field.key.lower() == b"appid" and field.kind == 2:
                number = int.from_bytes(field.value, "little")
                if number in used:
                    conflicts.add(number)
                used.add(number)
        options = fields.get(b"launchoptions")
        if not options or options.kind != 1:
            continue
        marker = re.fullmatch(rb"--docklink-holder ([0-9a-f]{32})\x00", options.value)
        if not marker:
            continue
        # Match a precise executable and arguments. In particular, do not run
        # shortcuts chosen by name, by URL, or by an id alone.
        if fields.get(b"exe") is None or fields[b"exe"].value != expected_exe:
            continue
        game_id = marker[1].decode("ascii")
        appid = fields.get(b"appid")
        name = fields.get(b"appname")
        if (
            game_id in managed
            or len(fields) != len(row.value)
            or fields[b"exe"].kind != 1
            or not appid
            or appid.kind != 2
            or not name
            or name.kind != 1
            or int.from_bytes(appid.value, "little") < 0x80000000
        ):
            raise SteamError(tr("DockLink 快捷方式有冲突或格式不正确，请检查 Steam 游戏库。"))
        directory = fields.get(b"startdir")
        if not directory or directory.kind != 1 or directory.value not in expected_dirs:
            raise SteamError(tr("DockLink 快捷方式的工作目录已被修改。"))
        for key in (b"shortcutpath", b"flatpakappid", b"devkitgameid"):
            if key in fields and (fields[key].kind != 1 or fields[key].value != b"\0"):
                raise SteamError(tr("DockLink 快捷方式包含额外启动目标，已停止操作。"))
        for key in (b"devkit", b"devkitoverrideappid"):
            if key in fields and (fields[key].kind != 2 or fields[key].value != bytes(4)):
                raise SteamError(tr("DockLink 快捷方式的启动设置已被修改。"))
        try:
            title = name.value[:-1].decode("utf-8")
        except UnicodeError as e:
            raise SteamError(tr("DockLink 快捷方式名称编码无效。")) from e
        managed[game_id] = _Shortcut(row, name, title, int.from_bytes(appid.value, "little"))
    if any(s.app_id in conflicts for s in managed.values()):
        raise SteamError(tr("Steam 快捷方式 ID 冲突，已停止操作。"))
    return managed, used


def _validate_game_id(game_id: str):
    if not isinstance(game_id, str) or not re.fullmatch("[0-9a-f]{32}", game_id):
        raise SteamError(tr("无效的 DockLink 游戏编号。"))


class SteamBridge:
    def __init__(self, steam_dir: Path, account: str, holder: Path):
        if not isinstance(account, str) or not re.fullmatch("[1-9][0-9]{0,9}", account):
            raise SteamError(tr("请选择有效的 Steam 用户。"))
        self.steam_dir = Path(steam_dir).resolve()
        self.account = account
        self.holder = Path(holder).resolve()
        self._folder = self.steam_dir / "userdata" / account / "config"
        self._file = self._folder / "shortcuts.vdf"
        self._lock = threading.RLock()
        self._game = None
        self._lease = None
        self._retried = False

    def is_running(self) -> bool:
        return _running()

    def _read(self) -> bytes | None:
        if not self._folder.parent.is_dir():
            raise SteamError(tr("找不到该 Steam 用户目录，请先登录一次 Steam。"))
        if self._file.resolve() != self._file:
            raise SteamError(tr("Steam 快捷方式目录含重定向，已停止操作。"))
        try:
            with self._file.open("rb") as f:
                data = f.read(_MAX_SIZE + 1)
            if len(data) > _MAX_SIZE:
                raise SteamError(tr("shortcuts.vdf 过大，已停止操作。"))
            return data
        except FileNotFoundError:
            return None

    def installed(self) -> dict[str, str]:
        with self._lock:
            try:
                data = self._read()
                if data is None:
                    return {}
                managed, _ = _index(_parse(data)[1], self.holder)
                return {gid: s.title for gid, s in managed.items()}
            except OSError as e:
                raise SteamError(tr("读取 Steam 快捷方式失败：{0}", e)) from e

    def _require_closed(self):
        if self.is_running():
            raise SteamError(tr("请先从 Steam 菜单完全退出 Steam，再同步快捷方式。"))

    def _write(self, before: bytes | None, after: bytes) -> Path | None:
        self._folder.mkdir(exist_ok=True)
        backup = None
        temp = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self._folder, prefix=".docklink-", suffix=".tmp", delete=False
            ) as f:
                temp = Path(f.name)
                f.write(after)
                f.flush()
                os.fsync(f.fileno())
            if temp.read_bytes() != after:
                raise SteamError(tr("快捷方式写入校验失败，原文件未修改。"))
            if before is not None:
                backup = self._file.with_name(f"shortcuts.vdf.docklink-{time.time_ns()}.bak")
                with backup.open("xb") as f:
                    f.write(before)
                    f.flush()
                    os.fsync(f.fileno())
                if backup.read_bytes() != before:
                    raise SteamError(tr("Steam 快捷方式备份校验失败，原文件未修改。"))
            self._require_closed()
            if self._read() != before:
                raise SteamError(tr("Steam 快捷方式刚刚被修改，请重新同步。"))
            os.replace(temp, self._file)
            return backup
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def sync(self, games: dict[str, str]) -> Path | None:
        """Mirror only this holder's entries. An empty mapping uninstalls them."""
        with self._lock:
            try:
                self._require_closed()
                if games and (not self.holder.is_file() or self.holder.suffix.lower() != ".exe"):
                    raise SteamError(tr("未找到 DockLink 状态程序，请检查程序安装目录。"))
                for gid, title in games.items():
                    _validate_game_id(gid)
                    if (
                        not isinstance(title, str)
                        or not title.strip()
                        or any(ord(c) < 32 for c in title)
                        or len(title.encode("utf-8")) > 255
                    ):
                        raise SteamError(tr("Steam 显示名称为空、过长或含控制字符。"))

                before = self._read()
                roots, entries = _parse(_EMPTY if before is None else before)
                managed, used = _index(entries, self.holder)
                if {gid: s.title for gid, s in managed.items()} == games:
                    return None
                remove = {id(s.row) for gid, s in managed.items() if gid not in games}
                entries[:] = [row for row in entries if id(row) not in remove]
                for gid, title in games.items():
                    if gid in managed:
                        managed[gid].name.value = title.encode("utf-8") + b"\0"
                        continue
                    app_id = zlib.crc32(f'"{self.holder}"{title}'.encode("utf-8")) | 0x80000000
                    while app_id in used:
                        app_id = ((app_id + 1) & 0xFFFFFFFF) | 0x80000000
                    used.add(app_id)
                    entries.append(_row(gid, title, self.holder, app_id))
                for i, row in enumerate(entries):
                    row.key = str(i).encode("ascii")
                after = _pack(roots)
                if len(after) > _MAX_SIZE:
                    raise SteamError(tr("同步后 shortcuts.vdf 过大，已停止操作。"))
                check, _ = _index(_parse(after)[1], self.holder)
                if {gid: s.title for gid, s in check.items()} != games:
                    raise SteamError(tr("Steam 快捷方式校验失败，已停止操作。"))
                return self._write(before, after)
            except (OSError, UnicodeError) as e:
                raise SteamError(tr("同步 Steam 快捷方式失败：{0}", e)) from e

    def play(self, game_id: str) -> bool:
        """Launch a known shortcut. Repeated calls keep a live session intact."""
        with self._lock:
            _validate_game_id(game_id)
            try:
                if not self.is_running() or active_account() != self.account:
                    raise SteamError(tr("请启动 Steam 并登录已配置的用户。"))
                retry = self._game == game_id
                if retry:
                    if self._lease.healthy():
                        return False
                    if self._retried:
                        raise SteamError(
                            tr("Steam 未能保持快捷方式运行。请检查游戏库并重新启用同步。")
                        )
                self.stop()
                steam = self.steam_dir / "steam.exe"
                if not steam.is_file() or not self.holder.is_file():
                    raise SteamError(tr("找不到 Steam 或 DockLink 状态程序。"))
                registered = find_steam()
                if not registered or registered.resolve() != self.steam_dir:
                    raise SteamError(tr("当前 Steam 安装目录与配置不一致。"))
                data = self._read()
                if data is None:
                    raise SteamError(tr("请先同步 Steam 快捷方式。"))
                managed, _ = _index(_parse(data)[1], self.holder)
                if game_id not in managed:
                    raise SteamError(tr("尚未为这款游戏同步 Steam 快捷方式。"))
                launch_id = (managed[game_id].app_id << 32) | 0x02000000
                self._lease = _Lease(game_id)
                self._game = game_id
                self._retried = retry
                subprocess.Popen([str(steam), f"steam://rungameid/{launch_id}"], cwd=self.steam_dir)
                return True
            except (OSError, SteamError) as e:
                self.stop()
                if isinstance(e, SteamError):
                    raise
                raise SteamError(tr("启动 Steam 快捷方式失败：{0}", e)) from e

    def stop(self):
        with self._lock:
            if self._lease is not None:
                self._lease.close()
            self._game = self._lease = None
            self._retried = False

    def close(self):
        self.stop()
