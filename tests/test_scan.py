"""Synthetic Switch menus. No captured frames or controller hardware used here."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from docklink.home import region
from docklink.library import Library
from docklink.scan import (
    HOME,
    Navigator,
    active_grid_row,
    controllers_page,
    features,
    focus,
    grid_tiles,
    home_tiles,
    pairing_page,
    same_art,
)

if __package__:
    from .test_grid import home
else:
    from test_grid import home


def pair():
    im = np.full((371, 660, 3), 235, np.uint8)
    im[:83] = 54
    im[111:124, 352:417] = (244, 127, 0)
    im[293:311, 376:394] = (245, 143, 14)
    return im


def controllers():
    frame = np.full((371, 660, 3), 242, np.uint8)
    cv2.rectangle(frame, (175, 89), (270, 138), (30, 30, 30), 5)
    frame[50:321, 440] = 115
    for y in range(90, 300, 44):
        frame[y : y + 12, 461:575] = 80
    return frame


def grid(start=0, cols=6, rows=3, last=None):
    frame = np.full((720, 1280, 3), 230, np.uint8)
    for i in range(rows * cols):
        if last is not None and i + start >= last:
            continue
        x = 140 + i % cols * 175
        y = 90 + i // cols * 175
        art = np.random.default_rng(i + start).integers(0, 256, (17, 17, 3), np.uint8)
        frame[y : y + 160, x : x + 160] = cv2.resize(art, (160, 160))
    return frame


def row(offset=0, selected=0):
    frame = home(selected=selected)
    for i in range(4):
        art = np.random.default_rng(i + offset).integers(0, 256, (17, 17, 3), np.uint8)
        frame[201:457, 107 + i * 270 : 363 + i * 270] = cv2.resize(art, (256, 256))
    return frame


def selected_grid(start=0, selected=0, last=34, tooltip=True, y_offset=0):
    """Recreate the six-column geometry, without using actual cover art."""
    frame = np.full((720, 1280, 3), 255, np.uint8)
    top = 131 + y_offset + round(selected * 169.2)
    cv2.rectangle(frame, (163, top - 7), (335, top + 165), (250, 182, 240), -1)
    for i in range(18):
        if i + start >= last:
            continue
        x = round(170 + i % 6 * 169.2)
        y = round(131 + y_offset + i // 6 * 169.2)
        art = np.random.default_rng(i + start).integers(0, 256, (17, 17, 3), np.uint8)
        frame[y : y + 159, x : x + 159] = cv2.resize(art, (159, 159))
        if i == 1:
            frame[y : y + 159, x : x + 14] = 255
    if tooltip:
        ty = top + 178 if selected != 2 else top - 75
        frame[ty : ty + 59, 166:661] = 255
        cv2.putText(
            frame,
            "A long scrolling label",
            (183, ty + 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.2,
            (188, 125, 75),
            2,
        )
    return frame


class Menus(unittest.TestCase):
    def test_only_active_row_even_with_floating_label(self):
        for active in [0, 1, 2]:
            frame = selected_grid(selected=active)
            boxes, size = active_grid_row(frame)
            self.assertEqual(size, 159)
            self.assertEqual(len(boxes), 6)
            clean = selected_grid(selected=active, tooltip=False)
            for i, box in enumerate(boxes):
                x, y, w, h = box
                self.assertAlmostEqual(x * 1280, 170 + i * 169.2, delta=1)
                self.assertAlmostEqual(y * 720, 131 + active * 169.2, delta=2)
                np.testing.assert_array_equal(region(frame, box), region(clean, box))
        for wrong in [grid(), home(), controllers(), pair(), None]:
            self.assertFalse(active_grid_row(wrong)[0])
            self.assertFalse(active_grid_row(wrong, 159)[0])

    def test_bottom_row_can_have_just_one_game(self):
        boxes, _ = active_grid_row(selected_grid(18, 2, last=31, y_offset=-14), 159)
        self.assertEqual(len(boxes), 1)
        self.assertAlmostEqual(boxes[0][1] * 720, 455, delta=2)

    def test_only_pairing_screen_may_start(self):
        self.assertTrue(pairing_page(pair()))
        self.assertTrue(controllers_page(controllers()))
        self.assertFalse(controllers_page(pair()))
        for frame in [
            home(),
            grid(),
            np.zeros_like(pair()),
            None,
            np.zeros((600, 600, 3), np.uint8),
        ]:
            self.assertFalse(pairing_page(frame))
            self.assertFalse(controllers_page(frame))
        wrong = pair()
        wrong[278:325] = 220
        self.assertFalse(pairing_page(wrong))

    def test_grid_only(self):
        for first in range(0, 25, 6):
            frame = grid(first)
            self.assertEqual(len(grid_tiles(frame)), 18)
            self.assertFalse(home_tiles(frame))
        self.assertEqual(len(grid_tiles(grid(12, last=26))), 14)
        self.assertEqual(len(grid_tiles(grid(0, rows=1))), 0)
        self.assertFalse(grid_tiles(home()))
        self.assertFalse(grid_tiles(pair()))
        self.assertFalse(grid_tiles(np.zeros_like(grid())))

    def test_selected(self):
        for idx in (0, 1, None, 3):
            frame = home(selected=idx)
            tiles = home_tiles(frame)
            self.assertEqual(len(tiles), 4)
            self.assertEqual(focus(frame, tiles), idx)

    def test_weak_artwork_edges_without_promoting_menu_button(self):
        frame = home()
        frame[201:457, 377:633] = 236
        frame[224:431, 392:615] = cv2.resize(region(row(5), HOME), (223, 207))
        self.assertEqual(len(home_tiles(frame)), 4)
        frame[201:457, 917:1173] = 236
        cv2.circle(frame, (1045, 329), 98, (50, 50, 50), 5)
        self.assertEqual(len(home_tiles(frame)), 3)

    def test_similar_thumbnails_require_spatial_agreement(self):
        for cells in (12, 22, 40, 67, 112):

            def icon(seed):
                a = np.random.default_rng(seed).integers(0, 255, (cells, cells, 3), np.uint8)
                return cv2.resize(a, (256, 256), interpolation=cv2.INTER_CUBIC)

            one, two = icon(12), icon(19)
            self.assertFalse(same_art(one, two, features(one), features(two)))
            for delta in (1, 2, 3):
                shifted = np.roll(one, (delta, -delta), (0, 1))
                shifted[189:225, 26:202] = 245
                self.assertTrue(
                    same_art(one, shifted, features(one), features(shifted)), (cells, delta)
                )


class Moves(unittest.TestCase):
    def start(self, mode="home"):
        self.now = 0
        self.seq = []
        self.nav = Navigator(mode, 0)
        self.assertEqual(self.step(pair()), "lr")
        self.assertEqual(self.step(pair()), "back")
        self.assertEqual(self.step(controllers()), "home")

    def step(self, frame):
        self.now += 0.65
        self.assertIsNone(self.nav.feed(frame, self.now))
        self.now += 0.26
        key = self.nav.feed(frame, self.now)
        if key:
            self.seq.append(key)
            self.assertIsNone(self.nav.feed(frame, self.now + 0.1))  # one outstanding
            self.now += 0.4
            self.nav.released(key, self.now)
            self.assertIsNone(self.nav.feed(frame, self.now + 0.05))  # stale post-release frame
        return key

    def test_scroll_dedup_and_end(self):
        self.start()
        self.assertEqual(self.step(row(0, 1)), "left")
        self.assertEqual(self.step(row(0, 0)), "right")
        for i in [1, 2, 3]:
            self.assertEqual(self.step(row(0, i)), "right")
        for i in range(1, 9):
            self.assertEqual(self.step(row(i, 3)), "right")
        self.assertEqual(self.step(row(8, 3)), "right")
        self.assertIsNone(self.step(row(8, 3)))
        self.assertTrue(self.nav.done)
        self.assertEqual(len(self.nav.icons), 12)
        self.assertTrue(set(self.seq) <= {"lr", "back", "home", "left", "right"})
        self.assertIsNone(self.step(pair()))

    def test_grid_needs_manual_confirmation_and_calibration(self):
        self.start("grid")
        self.assertIsNone(self.step(home()))
        self.assertEqual(self.nav.phase, "manual")
        self.assertIsNone(self.step(grid()))
        self.assertFalse(self.nav.icons)
        self.nav.start_grid(self.now)
        for start, active in [(0, 0), (0, 1), (0, 2), (6, 2), (12, 2), (18, 2), (18, 2)]:
            self.assertEqual(self.step(selected_grid(start, active)), "down")
        self.assertIsNone(self.step(selected_grid(18, 2)))
        self.assertTrue(self.nav.done)
        self.assertEqual(len(self.nav.icons), 34)
        self.assertTrue(all(i.rect == self.nav.calibration for i in self.nav.icons))
        self.assertAlmostEqual(self.nav.calibration[2], HOME[2], places=2)

    def test_grid_timeout_no_input(self):
        self.start("grid")
        self.step(home())
        with self.assertRaises(ValueError):
            self.nav.check(self.now + 151)
        self.assertEqual(len(self.seq), 3)

    def test_external_menu_does_not_receive_keys(self):
        self.start()
        self.assertEqual(self.step(home()), "right")
        self.assertIsNone(self.step(pair()))
        self.assertIsNone(self.step(controllers()))
        self.assertIsNone(self.step(grid()))
        self.assertIsNone(self.step(np.zeros_like(home())))
        self.assertEqual(len(self.seq), 4)
        with self.assertRaises(ValueError):
            self.nav.feed(home(), self.now + 10)

    def test_stale_and_wrong_ack(self):
        nav = Navigator("home", 0)
        self.assertIsNone(nav.feed(pair(), 0.2))
        self.assertIsNone(nav.feed(home(), 0.4))
        self.assertIsNone(nav.feed(pair(), 0.7))
        self.assertEqual(nav.feed(pair(), 1), "lr")
        with self.assertRaises(ValueError):
            nav.released("right", 1.1)
        with self.assertRaises(ValueError):
            nav.check(10)

    def test_no_blind_home(self):
        self.nav = Navigator("home", 0)
        self.now = 0
        self.seq = []
        self.step(pair())
        self.step(pair())
        self.assertIsNone(self.step(pair()))
        self.assertIsNone(self.step(np.zeros_like(home())))
        self.assertEqual(self.seq, ["lr", "back"])


class SaveIcons(unittest.TestCase):
    def setUp(self):
        self.lib = Library(Path(self.enterContext(TemporaryDirectory())))
        self.one = region(row(), HOME)
        self.two = region(row(6), HOME)

    def test_transaction_and_same_id(self):
        key = self.lib.add_game("Existing")
        batch = [("existing", HOME, self.one), ("New", HOME, self.two)]
        self.assertEqual(self.lib.add_icons(batch)[0], key)
        self.lib.add_icons(batch)
        again = Library(self.lib.root)
        self.assertEqual(len(again.games), 2)
        self.assertEqual(len(again.items), 2)
        self.assertEqual(len(again.load_templates()), 2)
        self.assertEqual(again.games[key], "Existing")

    def test_invalid_batch_no_write(self):
        for bad in [
            ("one", HOME, self.two),
            ("two", HOME, None),
            ("bad", (-1, 0, 1, 1), self.one),
            ("bad", HOME, np.zeros_like(self.two)),
        ]:
            with self.assertRaises(ValueError):
                self.lib.add_icons([("One", HOME, self.one), bad])
        self.assertFalse(self.lib.games)
        self.assertFalse(list(self.lib.root.rglob("*.png")))
        self.assertFalse(self.lib.file.exists())

    def test_failed_commit_rollback(self):
        with patch.object(self.lib, "save", side_effect=OSError("full disk")):
            with self.assertRaises(OSError):
                self.lib.add_icons([("One", HOME, self.one), ("Two", HOME, self.two)])
        self.assertEqual(self.lib.items, [])
        self.assertFalse(self.lib.games)
        self.assertFalse(list(self.lib.root.rglob("*.png")))


if __name__ == "__main__":
    unittest.main()
