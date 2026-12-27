"""Synthetic video only. No devices, external assets or Steam session needed."""

import unittest

import cv2
import numpy as np

from docklink.vision import Reading, Template, Tracker


def icon(seed):
    rng = np.random.default_rng(seed)
    # Soft-edged, reproducible patterns with the same colour distribution.
    grid = rng.integers(30, 240, (7, 12, 3), dtype=np.uint8)
    return cv2.resize(grid, (144, 84), interpolation=cv2.INTER_LINEAR)


def sample(game, role, seed, x=100, y=130):
    return Template(game, role, icon(seed), (x / 768, y / 432, 144 / 768, 84 / 432))


def scene(*samples, dx=0, dy=0, scale=1.0):
    frame = np.full((432, 768, 3), 65, np.uint8)
    for template in samples:
        x = round(template.rect[0] * 768) + dx
        y = round(template.rect[1] * 432) + dy
        tile = cv2.resize(template.image, None, fx=scale, fy=scale)
        h, w = tile.shape[:2]
        frame[y : y + h, x : x + w] = tile
    return frame


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.a = sample("A", "title", 10)
        self.b = sample("B", "title", 11)
        self.c = sample("C", "selected", 12, 450)
        self.d = sample("D", "selected", 13, 450)
        self.playing = sample("A", "playing", 14)
        self.idle = sample("", "idle", 15)
        self.boot = sample("", "launch", 16)
        self.tracker = Tracker(
            [self.a, self.b, self.c, self.d, self.playing, self.idle, self.boot], clear_seconds=12
        )
        self.now = 0

    def see(self, *samples, n=1):
        for _ in range(n):
            self.now += 0.4
            result = self.tracker.update(scene(*samples), self.now)
        return result

    def test_title_change_and_hold(self):
        self.assertIsNone(self.see(self.a).current)
        self.assertEqual(self.see(self.a).current, "A")
        self.assertEqual(self.see(self.b).current, "A")
        self.assertEqual(self.see(n=35).current, "A")
        self.assertEqual(self.see(self.b, n=2).current, "B")
        self.assertEqual(self.see(self.idle, n=2).current, "B")
        self.assertIsNone(self.see(self.idle).current)

    def test_hover_is_not_launch(self):
        self.assertIsNone(self.see(self.c, n=4).current)
        self.assertIsNone(self.see(self.c, self.boot, n=3).current)
        reading = self.see(self.playing, self.c, n=2)
        self.assertEqual((reading.current, reading.candidate), ("A", "C"))
        self.assertEqual(self.see(self.d, n=3).current, "A")
        self.assertEqual(self.see(self.boot).current, "A")
        reading = self.see(self.boot)
        self.assertEqual((reading.current, reading.candidate), ("D", None))

    def test_no_candidate_reuse(self):
        self.assertIsNone(self.see(self.boot, n=3).current)
        self.assertEqual(self.see(self.c, n=2).candidate, "C")
        self.assertIsNone(self.see(self.d).candidate)
        self.assertIsNone(self.see(self.boot, n=3).current)
        self.see(self.c, n=2)
        self.now += 10
        self.assertIsNone(self.see(self.boot, n=3).current)
        self.see(self.c, n=2)
        self.see(self.a, n=2)
        self.assertEqual(self.see(self.boot, n=3).current, "A")

    def test_black_and_signal_loss(self):
        self.see(self.a, n=2)
        black = np.full_like(scene(), 16)
        self.assertEqual(self.tracker.update(black, self.now + 2).current, "A")
        self.assertEqual(self.tracker.update(None, self.now + 11).current, "A")
        self.assertIsNone(self.tracker.update(black, self.now + 12).current)
        self.now += 13
        self.see(self.a)
        self.now += 4
        self.assertIsNone(self.see(self.a).current)

    def test_black_loader_can_precede_launch(self):
        self.see(self.c, n=2)
        self.now += 1
        self.tracker.update(np.zeros_like(scene()), self.now)
        self.assertEqual(self.see(self.boot, n=2).current, "C")

    def test_home_tiles_move_between_slots_only(self):
        for sample_, dx in ((self.playing, 464), (self.c, -394)):
            frame = scene(sample_, dx=dx, dy=7)
            self.tracker.update(frame, self.now)
            self.now += 0.5
            result = self.tracker.update(frame, self.now)
            self.now += 0.5
        self.assertEqual((result.current, result.candidate), ("A", "C"))
        wrong_row = scene(self.d, dx=-300, dy=140)
        for _ in range(3):
            self.now += 0.5
            result = self.tracker.update(wrong_row, self.now)
        self.assertNotEqual(result.candidate, "D")
        self.assertEqual(self.see(self.boot, n=2).current, "C")

    def test_idle_cancels_stale_but_not_visible_selection(self):
        first = self.see(self.idle, self.c, n=4)
        self.assertEqual((first.current, first.candidate), (None, "C"))
        self.assertIsNone(self.see(self.idle).candidate)
        self.assertIsNone(self.see(self.boot, n=3).current)
        self.see(self.idle, self.d, n=3)
        self.assertEqual(self.see(self.boot, n=2).current, "D")
        self.see(self.c, self.playing, n=2)
        self.assertIsNone(self.see(self.playing).candidate)
        self.assertEqual(self.see(self.boot, n=3).current, "A")

    def test_duplicate_samples_and_ties(self):
        twin = Template("X", "title", self.a.image - 2, self.a.rect)
        self.tracker = Tracker([self.a, self.a, twin, self.b])
        self.assertEqual(self.see(self.b, n=2).current, "B")
        result = self.see(self.a, n=4)
        self.assertEqual(result.current, "B")
        self.assertIn("冲突", result.detail)
        self.tracker = Tracker([self.a, self.a])
        self.assertEqual(self.see(self.a, n=2).current, "A")
        strict = Template("X", "title", self.a.image - 2, self.a.rect, 1.0)
        self.tracker = Tracker([self.a, strict])
        self.assertIsNone(self.see(self.a, n=3).current)

    def test_resolution_position_and_scale(self):
        for scale in (0.96, 1.0, 1.04):
            with self.subTest(scale=scale):
                frame = scene(self.a, dx=17, dy=-11, scale=scale)
                hd = cv2.resize(frame, (1920, 1080))
                ok, data = cv2.imencode(".jpg", hd, [cv2.IMWRITE_JPEG_QUALITY, 80])
                self.assertTrue(ok)
                hd = cv2.imdecode(data, cv2.IMREAD_COLOR)
                tracker = Tracker([self.a])
                tracker.update(hd, 0)
                reading = tracker.update(hd, 0.5)
                self.assertIsInstance(reading, Reading)
                self.assertEqual(reading.current, "A")
                self.assertGreaterEqual(reading.score, self.a.threshold)

    def test_flat_template_and_bad_input(self):
        flat = Template("X", "title", np.zeros_like(self.a.image), self.a.rect)
        self.tracker = Tracker([flat])
        self.assertIsNone(self.see(self.a, n=4).current)
        self.assertEqual(self.see().score, 0)
        with self.assertRaises(ValueError):
            Tracker([sample("", "playing", 12)])
        with self.assertRaises(ValueError):
            self.tracker.update(np.empty((0, 0, 3), np.uint8), 0)
        with self.assertRaises(ValueError):
            Tracker([Template("X", "title", self.a.image, (-0.1, 0, 1, 1))])


if __name__ == "__main__":
    unittest.main()
