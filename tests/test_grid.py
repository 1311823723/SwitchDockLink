"""Synthetic tile rows only, without image downloads or video devices."""

import unittest

import cv2
import numpy as np

from docklink.grid import detect_tiles


def home(background=236, first=107, count=4, selected=0):
    frame = np.full((720, 1280, 3), background, np.uint8)
    rng = np.random.default_rng(28)
    for i in range(count):
        x = first + i * 270
        if i == selected:
            # The highlight covers the gap on each side.
            cv2.rectangle(frame, (x - 14, 187), (x + 269, 470), (223, 239, 36), -1)
        art = rng.integers(0, 256, (20, 20, 3), dtype=np.uint8)
        tile = cv2.resize(art, (256, 256), interpolation=cv2.INTER_CUBIC)
        x0, x1 = max(x, 0), min(1280, x + 256)
        if x1 > x0:
            frame[201:457, x0:x1] = tile[:, x0 - x : x1 - x]
    return frame


class GridTests(unittest.TestCase):
    def check_boxes(self, frame, starts, scale=1):
        results = detect_tiles(frame)
        self.assertEqual(len(results), len(starts), results)
        for box, x in zip(results, starts):
            expected = [640 + (x - 640) * scale, 360 - 159 * scale, 256 * scale, 256 * scale]
            np.testing.assert_allclose(np.array(box) * [1280, 720, 1280, 720], expected, atol=3)

    def test_light_dark_and_highlighted_tiles(self):
        for bg, selected in [(236, 0), (32, 1), (32, 3), (236, None)]:
            with self.subTest(background=bg, selected=selected):
                self.check_boxes(home(bg, selected=selected), [107, 377, 647, 917])

    def test_borders_scaling_and_jpeg_noise(self):
        for scale, output in [(0.93, (1920, 1080)), (0.89, (854, 480)), (1, (960, 540))]:
            with self.subTest(scale=scale):
                matrix = cv2.getRotationMatrix2D((640, 360), 0, scale)
                frame = cv2.warpAffine(home(selected=2), matrix, (1280, 720))
                resized = cv2.resize(frame, output)
                ok, data = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 80])
                self.assertTrue(ok)
                self.check_boxes(cv2.imdecode(data, cv2.IMREAD_COLOR), [107, 377, 647, 917], scale)

    def test_scroll_omits_partial_tiles(self):
        self.check_boxes(home(first=-141, count=6, selected=2), [129, 399, 669, 939])
        self.check_boxes(home(first=8, count=5, selected=1), [8, 278, 548, 818])

    def test_empty_slots_and_short_rows(self):
        frame = home(count=2)
        frame[201:457, 647:903] = 185
        self.check_boxes(frame, [107, 377])
        self.assertEqual(detect_tiles(home(count=1)), [])

    def test_no_grid(self):
        frames = [
            np.empty((0, 0, 3), np.uint8),
            np.zeros((720, 1280, 3), np.uint8),
            np.random.default_rng(42).integers(0, 256, (720, 1280, 3), dtype=np.uint8),
            np.roll(home(), 150, axis=0),
        ]
        for frame in frames:
            self.assertEqual(detect_tiles(frame), [])


if __name__ == "__main__":
    unittest.main()
