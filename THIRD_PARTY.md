# Third-party components

## Offline game recognition

Game titles and marks belong to their respective owners. [TitleDB](https://github.com/blawar/titledb) provided references to public Nintendo eShop icon URLs for the Hong Kong and US listings. The developer-only script computes compact binary feature comparisons from those icons in memory. The app uses these offline signatures and locally supplied crops. No storefront artwork is included. The HOME menu workflow follows [Nintendo's instructions for suspending and closing software](https://en-americas-support.nintendo.com/app/answers/detail/a_id/68329/).

## Dependencies

SwitchDockLink's MIT license covers the project's own code. Third-party tools and libraries keep their own licenses. The Windows build uses dynamically loaded, unmodified libraries. You may replace these libraries with compatible versions and debug your modifications. Keep the applicable license texts, notices and corresponding sources available when redistributing a build.

| Component | Source and notices |
| --- | --- |
| Python | [CPython](https://github.com/python/cpython) · Python Software Foundation License. A build includes licenses/Python.txt. |
| Qt, PySide6, Shiboken | [Qt sources](https://download.qt.io/archive/qt/6.9/6.9.1/single/) · [Qt for Python](https://code.qt.io/cgit/pyside/pyside-setup.git/tree/?h=v6.9.1) · [LGPL v3](licenses/LGPL-3.0.txt) with [GPL v3](licenses/GPL-3.0.txt). The libraries remain separate from the application. |
| NumPy | [NumPy](https://github.com/numpy/numpy) · BSD and bundled dependency notices under _internal/numpy*.dist-info/licenses in the Windows build. |
| OpenCV | [OpenCV](https://github.com/opencv/opencv) · [Python packaging](https://github.com/opencv/opencv-python). See licenses/OpenCV-LICENSE.txt and licenses/OpenCV-LICENSE-3RD-PARTY.txt in the build. |
| FFmpeg | [Source and licensing](https://ffmpeg.org/legal.html). Multimedia components in Qt and OpenCV may dynamically load FFmpeg. No media downloads are needed. |
| PyInstaller | [PyInstaller](https://github.com/pyinstaller/pyinstaller) · [Bootloader exception](https://pyinstaller.org/en/stable/license.html). |

The preview was built with Python 3.12.6, PySide6 6.9.1, NumPy 2.4.1, opencv-python-headless 4.13.0.90 and PyInstaller 6.14.1. Steam, Nintendo software and game assets are not bundled.
