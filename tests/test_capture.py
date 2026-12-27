"""Synthetic images and mock Qt devices only. No camera or event loop required."""

import unittest
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QByteArray, QObject, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtMultimedia import QVideoFrame

from docklink import capture


def device(key=b"\xa2\x00", name="测试采集卡"):
    item = Mock()
    item.id.return_value = QByteArray(key)
    item.description.return_value = name
    item.isNull.return_value = not key
    return item


def picture():
    image = QImage(3, 2, QImage.Format.Format_RGB888)
    image.fill(QColor(18, 23, 41))
    image.setPixelColor(0, 1, QColor(255, 10, 42))
    return image


class FakeCamera(QObject):
    activeChanged = Signal(bool)
    errorOccurred = Signal(object, str)
    cameraDeviceChanged = Signal()

    def __init__(self, item):
        super().__init__()
        self.cameraDevice = Mock(return_value=item)
        self.start = Mock()
        self.stop = Mock(side_effect=lambda: self.activeChanged.emit(False))
        self.error = Mock(return_value=capture.QCamera.Error.NoError)
        self.errorString = Mock(return_value="测试错误")


class FakeSink(QObject):
    videoFrameChanged = Signal(object)

    def __init__(self):
        super().__init__()
        self.videoFrame = Mock(return_value=QVideoFrame())

    def send(self, video):
        self.videoFrame.return_value = video
        self.videoFrameChanged.emit(video)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        # Replace every constructor and the only enumeration entry before Capture().
        constructors = patch.multiple(
            capture,
            QMediaDevices=Mock(),
            QCamera=Mock(),
            QMediaCaptureSession=Mock(),
            QVideoSink=Mock(),
            QTimer=Mock(),
            monotonic=Mock(return_value=1.0),
        )
        constructors.start()
        self.addCleanup(constructors.stop)
        self.card = device()
        self.inputs = capture.QMediaDevices.videoInputs
        self.inputs.return_value = [device(b"webcam", "默认摄像头"), self.card]
        self.camera = capture.QCamera.return_value = FakeCamera(self.card)
        self.sink = capture.QVideoSink.return_value = FakeSink()
        self.session = capture.QMediaCaptureSession.return_value
        self.timer = capture.QTimer.return_value
        self.capture = capture.Capture()
        self.addCleanup(self.capture.stop)
        self.frames, self.errors = [], []
        self.capture.frame.connect(self.frames.append)
        self.capture.failed.connect(self.errors.append)

    def test_only_explicit_refresh_enumerates_without_starting(self):
        self.inputs.assert_not_called()
        self.capture.start("", "")
        self.inputs.assert_not_called()
        self.assertTrue(self.errors)
        self.inputs.return_value += [device(b""), device(name=" ")]
        self.assertEqual(
            capture.list_devices(), [(b"webcam".hex(), "默认摄像头"), ("a200", "测试采集卡")]
        )
        self.inputs.assert_called_once()
        capture.QCamera.assert_not_called()

    def test_missing_renamed_or_ambiguous_never_falls_back(self):
        self.capture.start("a200", "旧名称")
        self.capture.start("dead", "测试采集卡")
        self.inputs.return_value.append(device())
        self.capture.start("a200", "测试采集卡")
        self.assertEqual(len(self.errors), 3)
        capture.QCamera.assert_not_called()
        capture.QMediaDevices.defaultVideoInput.assert_not_called()

    def test_mismatched_camera_never_started(self):
        self.camera.cameraDevice.return_value = device(b"webcam")
        self.capture.start("a200", "测试采集卡")
        self.camera.start.assert_not_called()
        self.assertTrue(self.errors)

    def test_exact_device_throttling_unmirrored_bgr_and_stop(self):
        self.capture.start("a200", "测试采集卡")
        capture.QCamera.assert_called_once_with(self.card, self.session)
        self.camera.start.assert_called_once()
        video = QVideoFrame(picture())
        video.setMirrored(True)
        self.sink.send(video)
        capture.monotonic.return_value = 1.24
        self.sink.send(video)
        self.assertEqual(len(self.frames), 1)
        pixels = self.frames[0]
        self.assertEqual(pixels.shape, (2, 3, 3))
        self.assertEqual(pixels.dtype, np.uint8)
        self.assertTrue(pixels.flags.owndata and pixels.flags.c_contiguous)
        self.assertEqual(pixels[1, 0].tolist(), [42, 10, 255])
        pixels[:] = 0
        capture.monotonic.return_value = 1.25
        self.sink.send(video)
        self.assertEqual(self.frames[1][1, 0].tolist(), [42, 10, 255])
        self.capture.stop()
        self.capture.stop()
        capture.monotonic.return_value = 2.0
        self.sink.send(video)
        self.assertEqual(len(self.frames), 2)
        self.assertFalse(self.errors)
        self.camera.stop.assert_called_once()
        self.session.setCamera.assert_called_with(None)
        self.session.setVideoSink.assert_called_with(None)
        self.inputs.assert_called_once()

    def test_resolution_and_row_padding(self):
        source = picture().convertToFormat(QImage.Format.Format_BGR888)
        self.assertGreater(source.bytesPerLine(), 9)
        pixels = capture._bgr(source)
        source.fill(0)
        self.assertEqual(pixels[1, 0].tolist(), [42, 10, 255])
        self.assertEqual(capture._bgr(source.scaled(1920, 1080)).shape, (720, 1280, 3))
        with self.assertRaises(ValueError):
            capture._bgr(QImage())

    def test_timeout_and_invalid_frames_never_reconnect(self):
        self.capture.start("a200", "测试采集卡")
        self.sink.send(QVideoFrame())
        self.timer.start.assert_called_once()
        self.timer.timeout.connect.call_args.args[0]()
        self.camera.stop.assert_called_once()
        self.camera.start.assert_called_once()
        self.inputs.assert_called_once()
        self.assertEqual(len(self.errors), 1)
        self.assertFalse(self.frames)

    def test_device_loss_and_stale_callbacks(self):
        self.capture.start("a200", "测试采集卡")
        self.camera.activeChanged.emit(False)
        self.assertEqual(len(self.errors), 1)
        other = capture.QCamera.return_value = FakeCamera(self.card)
        capture.QVideoSink.return_value = FakeSink()
        self.capture.start("a200", "测试采集卡")
        self.camera.errorOccurred.emit(None, "旧设备")
        self.sink.send(QVideoFrame(picture()))
        self.assertFalse(self.frames)
        self.assertEqual(len(self.errors), 1)
        other.errorOccurred.emit(None, "测试错误")
        other.stop.assert_called_once()
        self.assertIn("测试错误", self.errors[-1])

    def test_identity_change_blocks_frames(self):
        self.capture.start("a200", "测试采集卡")
        self.camera.cameraDevice.return_value = device(b"webcam")
        self.sink.send(QVideoFrame(picture()))
        self.assertFalse(self.frames)
        self.assertTrue(self.errors)
        self.camera.stop.assert_called_once()
        self.inputs.assert_called_once()


if __name__ == "__main__":
    unittest.main()
