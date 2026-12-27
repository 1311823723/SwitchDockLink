# SwitchDockLink — Windows preview

Display the name of a docked Nintendo Switch 2 game in Steam Friends using a USB capture card and local template matching. The desktop interface is in Simplified Chinese. You supply a name and a few image regions per game. The app ships with synthetic demo images only. Real consoles and the Steam Friends display still need hardware verification.

## First run

1. Unzip the whole Windows package to a permanent directory. Keep SwitchDockLink.exe, Holder.exe and _internal together. For a source checkout, use the build commands below.
2. Click **离线演示** for a simulation without opening a video device or using Steam. **导入截图** imports a local screenshot for testing.
3. Connect the dock to HDMI IN, the monitor to passthrough and the PC to USB. Close other apps using the capture card. Choose **刷新设备** (refresh), select the correct device and confirm **开始采集** (start).
4. At a stable title screen click **从画面添加模板**. Choose one of the last 24 frames, type the desired display name, choose **游戏画面**, drag over a distinct static logo, then click **保存选区**. Repeat for each game. Verify in local preview before sharing.
5. Add a unique no-signal or closed-game indicator as **空闲画面** to clear the previous activity. Avoid shared interface elements. Unknown frames preserve the last confirmed title.
6. Stop capture. Under **Steam 设置**, click **自动查找**, verify the Steam account and click **保存并检查快捷方式**. Fully exit Steam before **更新快捷方式**. Review the proposed changes. Restart Steam, start capture, then enable **同步到 Steam 好友**. **停止** stops both. **收起到托盘** keeps the app running in the tray.

Game-specific gameplay and running-badge crops require two consecutive matches. Selection alone never launches anything. A selected-tile template can be paired with a launch cue within eight seconds. Three idle matches or about 30 seconds of black frames clear activity. Device loss or eight seconds without new frames stops capture. Playback may remain stale after a missed title screen or a frozen signal. Handheld mode is unsupported.

## Local data

Video is processed locally. Only explicitly saved regions, game names and setup details are saved under `%LOCALAPPDATA%\SwitchDockLink`. Steam may show a non-Steam game label. There is no store playtime or achievement integration.

Before moving or uninstalling, exit Steam and use **移除本程序的快捷方式**. Updates back up an existing `userdata\<account>\config\shortcuts.vdf` in the same folder with a timestamp and a .bak extension. To recover, exit Steam and SwitchDockLink and keep a copy of the current file before restoring a backup. It will also revert changes to other shortcuts made since that backup.

## Build from source

Use Python 3.12 x64 and Windows PowerShell with the .NET Framework 4.x C# compiler installed.

```powershell
python -m venv .venv
$env:Path = (Join-Path $PWD '.venv\Scripts') + ';' + $env:Path
python -m pip install -r requirements.txt pyinstaller==6.14.1
.\scripts\build.ps1 -HolderOnly
python -m unittest discover -s tests -v
python run.py --self-test
python run.py
```

Run `.\scripts\build.ps1` without parameters for a fresh Windows ZIP in dist. The build replaces its previous output folder. The source and packaged versions use different Holder.exe paths. Configure Steam shortcuts from the installation that you intend to keep.

[MIT license](../LICENSE) · [Third-party notices](../THIRD_PARTY.md)
