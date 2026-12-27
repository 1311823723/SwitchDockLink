"""Local, opt-in capture. All public calls belong on the Qt event loop thread."""

from time import monotonic

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import (
    QCamera,
    QCameraDevice,
    QMediaCaptureSession,
    QMediaDevices,
    QVideoSink,
)

from .i18n import tr


def _identity(device: QCameraDevice) -> tuple[str, str]:
    if device.isNull():
        return "", ""
    return bytes(device.id()).hex(), device.description()


def list_devices() -> list[tuple[str, str]]:
    """Call only on a user-requested refresh. Never resolve by position."""
    devices = [_identity(device) for device in QMediaDevices.videoInputs()]
    return [(key, name) for key, name in devices if key and name.strip()]


def _bgr(image: QImage) -> np.ndarray:
    if image.isNull():
        raise ValueError(tr("采集卡返回了空画面"))
    if image.width() > 1280:
        image = image.scaledToWidth(1280, Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_BGR888)
    if image.isNull():
        raise ValueError(tr("画面格式转换失败"))
    # Qt pads scanlines to a word boundary. Never publish a view into Qt memory.
    return np.ndarray(
        (image.height(), image.width(), 3),
        np.uint8,
        buffer=image.constBits(),
        strides=(image.bytesPerLine(), 3, 1),
    ).copy()


class Capture(QObject):
    """One explicitly selected video input, with no audio or automatic retries."""

    frame = Signal(object)
    failed = Signal(object)  # Retain a translated message when switching UI language.

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._camera: QCamera | None = None
        self._sink: QVideoSink | None = None
        self._session: QMediaCaptureSession | None = None
        self._selection: tuple[str, str] | None = None
        self._next_frame = 0.0
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.setInterval(8000)
        self._timeout.timeout.connect(self._stalled)

    def start(self, device_id: str, description: str) -> None:
        """Only call in response to the user's explicit start action."""
        self.stop()
        if not device_id or not description or not description.strip():
            self.failed.emit(tr("请先选择要使用的采集卡。"))
            return
        try:
            selection = (device_id, description)
            matches = [d for d in QMediaDevices.videoInputs() if _identity(d) == selection]
            if len(matches) != 1:
                self.failed.emit(tr("无法唯一确认所选采集卡，请刷新设备并重新选择。"))
                return

            self._selection = selection
            session = self._session = QMediaCaptureSession(self)
            camera = self._camera = QCamera(matches[0], session)
            if _identity(camera.cameraDevice()) != selection:
                self._fail(tr("视频设备与所选采集卡不一致，已取消启动。"))
                return
            sink = self._sink = QVideoSink(session)
            session.setCamera(camera)
            session.setVideoSink(sink)
            camera.errorOccurred.connect(self._error)
            camera.activeChanged.connect(self._active_changed)
            camera.cameraDeviceChanged.connect(self._device_changed)
            sink.videoFrameChanged.connect(self._receive)
            self._next_frame = 0.0
            self._timeout.start()
            camera.start()
            if self._camera is camera and camera.error() != QCamera.Error.NoError:
                self._fail(tr("无法启动采集卡。{0}", camera.errorString()))
        except (RuntimeError, TypeError, ValueError, OSError) as exc:
            self._fail(tr("无法启动采集卡。{0}", exc))

    @Slot()
    def stop(self) -> None:
        self._timeout.stop()
        camera, session = self._camera, self._session
        # Disarm before stop() emits activeChanged or the sink sends a last frame.
        self._camera = self._session = self._sink = self._selection = None
        if camera is not None:
            camera.stop()
        if session is not None:
            session.setVideoSink(None)
            session.setCamera(None)
            # Destroy the Qt wrappers only once their signal handlers have returned.
            session.deleteLater()

    def _fail(self, message: str) -> None:
        self.stop()
        self.failed.emit(message)

    @Slot()
    def _stalled(self) -> None:
        if self._camera is not None:
            self._fail(tr("8 秒内未收到有效画面。请检查采集卡连接、权限和设备占用。"))

    @Slot()
    def _error(self) -> None:
        if self._camera is not None and self.sender() is self._camera:
            self._fail(tr("采集卡出错，已停止采集。{0}", self._camera.errorString()))

    @Slot(bool)
    def _active_changed(self, active: bool) -> None:
        if not active and self._camera is not None and self.sender() is self._camera:
            self._fail(tr("采集卡已断开或停止工作，请检查后重新启动。"))

    @Slot()
    def _device_changed(self) -> None:
        if self._camera is not None and self.sender() is self._camera:
            self._fail(tr("视频设备发生变化，已停止采集。请重新选择设备。"))

    @Slot()
    def _receive(self) -> None:
        # Ignore events queued by a previous session. Read the latest frame only.
        if self._sink is None or self.sender() is not self._sink or self._camera is None:
            return
        now = monotonic()
        if now < self._next_frame:
            return
        self._next_frame = now + 0.25
        try:
            if _identity(self._camera.cameraDevice()) != self._selection:
                self._fail(tr("视频设备与所选采集卡不一致，已停止采集。"))
                return
            video = self._sink.videoFrame()
            if not video.isValid():
                return  # Transient invalid frames must not refresh the watchdog.
            # Qt handles the native pixel format. Skip the preview's selfie mirror.
            pixels = _bgr(video.toImage())
        except (RuntimeError, TypeError, ValueError, BufferError, MemoryError) as exc:
            self._fail(tr("无法读取采集画面。{0}", exc))
            return
        self._timeout.start()
        self.frame.emit(pixels)
