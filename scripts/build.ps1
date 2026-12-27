# Windows PowerShell 5.1+ with a 64-bit Python environment and PyInstaller.
[CmdletBinding()]
param([switch]$HolderOnly)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $root 'build'
$dist = Join-Path $root 'dist'
$holder = Join-Path $build 'Holder.exe'
$guard = Join-Path $build 'BluetoothLease.exe'
$bundle = Join-Path $dist 'SwitchDockLink'
$archive = Join-Path $dist 'SwitchDockLink-windows-x64.zip'
$previousCache = $env:PYINSTALLER_CONFIG_DIR

Push-Location -LiteralPath $root
try {
    [void][System.IO.Directory]::CreateDirectory($build)
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
        $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
    }
    if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
        throw 'The .NET Framework 4.x C# compiler (csc.exe) is required.'
    }
    $icon = Join-Path $build 'icon.ico'
    $iconArgs = @()
    if (-not $HolderOnly) {
        & python -m scripts.windows_icon
        if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }
        $iconArgs = @("/win32icon:$icon")
    }
    & $compiler /nologo /target:winexe /optimize+ @iconArgs "/out:$holder" 'native\Holder.cs'
    if ($LASTEXITCODE -ne 0) { throw "Holder compilation failed ($LASTEXITCODE)." }
    & $compiler /nologo /target:exe /platform:x64 /optimize+ /r:System.Management.dll /r:System.Web.Extensions.dll /r:Microsoft.CSharp.dll "/out:$guard" 'native\BluetoothLease.cs'
    if ($LASTEXITCODE -ne 0) { throw "Bluetooth helper compilation failed ($LASTEXITCODE)." }
    if ($HolderOnly) { Write-Output $holder; Write-Output $guard; return }

    & python -c "import sysconfig, sys; sys.exit(sysconfig.get_platform() != 'win-amd64')"
    if ($LASTEXITCODE -ne 0) { throw 'Use a Windows x64 Python environment.' }

    # Keep --clean scoped to this project, even if other builds run concurrently.
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $build 'pyinstaller-cache'
    $arguments = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--windowed',
        '--name', 'SwitchDockLink', '--specpath', $build,
        '--workpath', (Join-Path $build 'pyinstaller'), '--distpath', $dist
    )
    foreach ($file in @('en.json', 'ja.json', 'zh_TW.json')) {
        $arguments += @('--add-data', "$root/docklink/locales/$file;docklink/locales")
    }
    foreach ($file in @('switchdocklink.svg', 'tray.svg', 'chevron.svg')) {
        $arguments += @('--add-data', "$root/docklink/assets/$file;docklink/assets")
    }
    foreach ($file in @('pinned.json', 'guest/setup.sh', 'guest/pair.sh', 'guest/gamepad.py')) {
        $source = Join-Path $root "docklink/bluetooth/$file"
        $dest = if ($file.StartsWith('guest/')) { 'docklink/bluetooth/guest' } else { 'docklink/bluetooth' }
        $arguments += @('--add-data', "$source;$dest")
    }
    $arguments += @('--icon', $icon)
    foreach ($module in @(
        'torch', 'torchvision', 'tensorflow', 'keras', 'scipy', 'pandas', 'sklearn',
        'matplotlib', 'IPython', 'notebook', 'pytest', 'tkinter', 'PyQt5', 'PyQt6',
        'PySide2', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets'
    )) {
        $arguments += @('--exclude-module', $module)
    }
    & python @arguments 'run.py'
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)." }

    # Package only PyInstaller's fresh output, our two helpers and public documents.
    Copy-Item -LiteralPath $holder -Destination $bundle -Force
    Copy-Item -LiteralPath $guard -Destination $bundle -Force
    foreach ($folder in @('docs','licenses')) {
        Copy-Item -LiteralPath $folder -Destination $bundle -Recurse -Force
    }
    # Keep non-ASCII virtual environment paths inside Python, off the console.
    & python -c @'
import shutil, sys, sysconfig
from pathlib import Path
dest = Path('dist/SwitchDockLink/licenses')
shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', dest / 'Python.txt')
sources = list(Path(sysconfig.get_path('purelib')).glob('opencv_python*.dist-info/**/LICENSE*.txt'))
if not sources:
    raise SystemExit('OpenCV license files not found')
for path in sources:
    shutil.copyfile(path, dest / ('OpenCV-' + path.name))
'@
    if ($LASTEXITCODE -ne 0) { throw 'License collection failed.' }
    foreach ($document in @('LICENSE', 'README.md', 'THIRD_PARTY.md')) {
        if (Test-Path -LiteralPath $document -PathType Leaf) {
            Copy-Item -LiteralPath $document -Destination $bundle -Force
        }
    }
    foreach ($document in @('README.md', 'THIRD_PARTY.md', 'docs/EN.md')) {
        $path = Join-Path $bundle $document
        $body = [IO.File]::ReadAllText($path)
        $body = $body.Replace('docklink/bluetooth/pinned.json', '_internal/docklink/bluetooth/pinned.json')
        [IO.File]::WriteAllText($path, $body, [Text.UTF8Encoding]::new($false))
    }
    $check = Start-Process -FilePath (Join-Path $bundle 'SwitchDockLink.exe') -ArgumentList '--self-test' -WindowStyle Hidden -PassThru -Wait
    if ($check.ExitCode -ne 0) { throw "Offline smoke test failed ($($check.ExitCode))." }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $temporary = Join-Path $dist ([System.IO.Path]::GetRandomFileName())
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $bundle, $temporary, [System.IO.Compression.CompressionLevel]::Optimal, $true
    )
    Move-Item -LiteralPath $temporary -Destination $archive -Force
    Write-Output $archive
}
finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    Pop-Location
}
