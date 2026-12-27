# SwitchDockLink — Windows preview

Display a docked Nintendo Switch 2 game's name in Steam Friends using a USB capture card and local recognition. Version 0.4.0 includes 81 offline icon fingerprints for 53 games and optional Bluetooth enrollment. No commercial game images are included.

[简体中文](../README.md) · [日本語](JA.md) · [繁體中文](zh-TW.md)

## Choose your language

Use the menu in the top right of the window to choose **English**, **简体中文**, **日本語** or **繁體中文**. The change is immediate. The first launch follows your Windows language preferences, falling back to English. A manual choice is saved locally in `%LOCALAPPDATA%\SwitchDockLink\language.txt`.

Switching languages leaves capture, Steam sharing, existing game names and shortcuts unchanged. New presets suggest a name in the current language. To change what your friends see, use **Games and templates → Rename**, then update the shortcuts in **Steam settings**. Only a change to the console language or HOME layout might require a new Playing badge.

## Presets and your own HOME row

- Open **Presets**, search by title in any supported language or by an alias such as TOTK or ティアキン, check the games you play and click **Enable selected**. Only selected games join the local library. Steam shortcuts are updated separately.
- When the user selection panel covers the lower parts of the icons, **HOME import** can offer suggestions based on their visible tops. Review and check each match. Only the preset bindings are stored. A partial cover cannot confirm activity. Press B to dismiss the picker before saving full tiles.
- Start any game, press HOME and open **HOME import** with a live frame or a full 16:9 screenshot. Verify that the yellow rectangle encloses the Playing text against its own background, even if it sits off-centre. When the label blends into the artwork, check **Save this badge** after confirming the preview. If needed, draw it yourself and choose **Set as Playing badge**. **Save badge only** saves just this shared marker. Do this once per console language and layout.
- For personal games, review the blue squares and suggested names. Enter missing names, uncheck unwanted rows and click **Save selected**. To add missed tiles, drag around a complete square and click **Add as icon**. Repeat on another screenshot. A row with fewer than two complete tiles needs manual registration.
- The marker must be on the same tile as the recognised game. After launch, show HOME briefly to trigger recognition. For automatic detection during launch, add title templates as described below. Also set up a closed-game cue to clear the previous activity on exit. A selected tile alone cannot start activity.

## Optional Bluetooth enrollment (experimental)

Routine monitoring only needs a capture card. An optional temporary Pro Controller can move across the menus while the capture card reads icons. This requires a compatible USB Bluetooth radio, Windows x64, an enabled Windows firewall and administrator approval. Devices using that radio will disconnect. Keep a wired input available. The first run downloads about 620 MB of [pinned components](../docklink/bluetooth/pinned.json), then reuses the verified cache in `%LOCALAPPDATA%\SwitchDockLink\bluetooth-v1`. You can remove this folder after closing the program.

**Bluetooth control is off by default.** Open **Risks** to review risks without using any devices. During pairing, nearby devices may see the simulated controller and the console may retain its registration. Menu detection errors can cause unintended inputs. Keep a wired mouse or touchpad available. Use screenshot enrollment if you depend on Bluetooth for input.

1. Start capture and wait for a live frame. Manually check **Enable Bluetooth** and read the notice. Click **I understand · Enable once** to allow one attempt. Only then can you open **Bluetooth auto-scan**. Choose the recent HOME row or the All Software grid. Click **Find adapters** to list radios. Confirm the selected radio with the second checkbox, then click **Start auto-scan**. Changing radios clears this checkbox. Starting a scan turns off Steam sharing.
2. Wait for the prompt before entering **Controllers → Change Grip/Order**. Keep the L+R screen open and approve the Windows prompt for the helper. If needed, re-enter this menu after the controller becomes discoverable.
3. The HOME mode automatically traverses the row. Grid mode waits for you to open All Software, select the top left game and click **Scan grid**. The controller sends only L+R, B, HOME and direction presses. It checks stable frames before every press. Scan limits include 600 icons and about 18 minutes after pairing.
4. Wait for Windows to reclaim the radio, or use **Stop and review** to finish early. **Cancel and restore** cancels the batch. Double-click names to edit them and save only the checked rows. Verify similar covers and fill any gaps manually. The running marker still needs one-time calibration. Check shortcuts and turn Steam sharing back on when ready.

Permission is never saved. Unchecking the box, leaving the monitor, closing enrollment, stopping capture, or ending a scan for any reason clears it. A retry requires fresh confirmation.

The helper checks the radio and existing USB shares. It temporarily installs usbipd-win if required, blocks inbound access to the USB forwarding port, and attempts to reverse its changes on exit, including cancellations and timeouts. Compatible existing installations are retained. No automatic reboot is requested. Peripherals may need manual reconnection. After a forced shutdown or failed recovery, check the Bluetooth toggle, Device Manager and `usbipd list` before retrying. Leave unrelated shares intact. Use screenshot enrollment whenever pairing fails.

On an Intel AX201 with 720p capture, the HOME scan and adapter restoration worked after two pairing timeouts. A short sleep and wake of the console before pairing may help. No existing controller registrations need to be erased. The six-column grid has been calibrated on a console. Automatic vertical traversal has only been tested on synthetic frames. Keep the first column selected so the software can read the highlighted row without a floating title covering its artwork.

## First run

1. Unzip the whole Windows package to a permanent directory. Keep SwitchDockLink.exe, Holder.exe, BluetoothLease.exe and _internal together. For a source checkout, use the build commands below.
2. Click **Offline demo** for a simulation without opening a video device or using Steam. **Import screenshot** imports a local screenshot for testing.
3. Connect the dock to HDMI IN, the monitor to passthrough and the PC to USB. Close other apps using the capture card. Choose **Refresh devices**, select the correct device and confirm **Start capture**.
4. At a stable title screen click **Add template**. Choose one of the last 24 frames, type the desired display name, choose **Game screen**, drag over a distinct static logo, then click **Save selection**. Repeat for each game. Verify in local preview before sharing.
5. Add a unique no-signal or closed-game indicator as **Idle screen** to clear the previous activity. Avoid shared interface elements. Unknown frames preserve the last confirmed title.
6. Stop capture. Under **Steam settings**, click **Find Steam**, verify the Steam account and click **Save and check shortcuts**. Fully exit Steam before **Update shortcuts**. Review the proposed changes. Restart Steam, start capture, then enable **Share with Steam friends**. **Stop** stops both. **Hide to tray** keeps the app running in the tray.

Game-specific gameplay and running-badge crops require two consecutive matches. Selection alone never launches anything. A selected-tile template can be paired with a launch cue within eight seconds. Three idle matches or about 30 seconds of black frames clear activity. Device loss or eight seconds without new frames stops capture. Playback may remain stale after a missed title screen or a frozen signal. Handheld mode is unsupported.

## Local data

Video is processed locally. Only explicitly saved regions, game names, language preferences and setup details are saved under `%LOCALAPPDATA%\SwitchDockLink`. Steam may show a non-Steam game label. There is no store playtime or achievement integration.

Before moving or uninstalling, exit Steam and use **Remove app shortcuts**. Updates back up an existing `userdata\<account>\config\shortcuts.vdf` in the same folder with a timestamp and a .bak extension. To recover, exit Steam and SwitchDockLink and keep a copy of the current file before restoring a backup. It will also revert changes to other shortcuts made since that backup.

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
