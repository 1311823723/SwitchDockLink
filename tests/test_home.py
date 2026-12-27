"""Offline HOME registration and tracking with generated art and a synthetic badge."""

import unittest
from unittest.mock import patch

import cv2
import numpy as np

from docklink.catalog import PRESETS
from docklink.grid import covered_row, detect_tiles
from docklink.home import covered_presets, find_badge, fingerprint, region, suggest
from docklink.prints import PRINTS
from docklink.vision import Template, Tracker


def icon(seed):
    cells = np.random.default_rng(seed).integers(25, 232, (14, 12, 3), dtype=np.uint8)
    return cv2.resize(cells, (256, 256), interpolation=cv2.INTER_LINEAR)


def rect(slot):
    return ((107 + slot * 270) / 1280, 201 / 720, 256 / 1280, 256 / 720)


def home(*tiles, active=(), reverse=False, cue=False):
    frame = np.full((720, 1280, 3), 43, np.uint8)
    for slot, tile in enumerate(tiles):
        patch = region(frame, rect(slot))
        patch[:] = tile
        if slot in active:
            bg, fg = (245, 10) if reverse else (10, 245)
            cv2.rectangle(patch, (58, 205), (198, 243), (bg,) * 3, -1)
            cv2.putText(
                patch, "ACTIVE", (81, 232), cv2.FONT_HERSHEY_DUPLEX, 0.78, (fg,) * 3, 2, cv2.LINE_AA
            )
    if cue:
        frame[60:140, 80:240] = cv2.resize(icon(99), (160, 80))
    return frame


def sample(key, role, source, box):
    return Template(key, role, region(source, box).copy(), box)


def picker(frame):
    result = frame.copy()
    result[300:] = 246
    result[341:362, 82:249] = 31
    result[420:543, 428:831] = 65
    return result


def cue_template(key, role):
    return sample(key, role, home(cue=True), (80 / 1280, 60 / 720, 160 / 1280, 80 / 720))


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.unknown = icon(1), icon(2), icon(3)
        self.registration = home(self.a, self.b, active=(0,))
        self.icons = [
            sample(key, "icon", self.registration, rect(i)) for i, key in enumerate(("A", "B"))
        ]
        box = find_badge(self.registration, rect(0))
        self.assertIsNotNone(box)
        self.badge = sample("", "badge", self.registration, box)
        self.samples = [*self.icons, self.badge]
        self.clock = 0

    def see(self, tracker, frame, n=2):
        for _ in range(n):
            self.clock += 0.25
            result = tracker.update(frame, self.clock)
        return result

    def test_find_badge_in_both_themes_and_reuse_on_another_game(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                source = home(self.a, self.b, active=(0,), reverse=reverse)
                self.assertIsNone(find_badge(source, rect(1)))
                box = find_badge(source, rect(0))
                self.assertIsNotNone(box)
                x, y, w, h = box
                self.assertAlmostEqual(x + w / 2, (107 + 128) / 1280, places=3)
                self.assertLess(abs((y + h / 2) * 720 - 425), 6)
                tracker = Tracker([*self.icons, sample("", "badge", source, box)])
                live = home(self.a, self.b, active=(1,), reverse=reverse)
                self.assertIsNone(self.see(tracker, live, 1).current)
                self.assertEqual(self.see(tracker, live, 1).current, "B")

    def test_scroll_and_resolution_change(self):
        tracker = Tracker(self.samples)
        for slot in (0, 2, 3, 1):
            tiles = [self.b, self.b, self.b, self.b]
            tiles[slot] = self.a
            frame = cv2.resize(home(*tiles, active=(slot,)), (1920, 1080))
            self.assertEqual(self.see(tracker, frame).current, "A")
            other = home(self.b, self.a, active=(0,))
            self.assertEqual(self.see(tracker, other).current, "B")

    def test_right_shifted_label_matches_its_tile_in_both_libraries(self):
        source = home(self.a, self.b, self.unknown)
        tile = region(source, rect(0))
        cv2.rectangle(tile, (78, 192), (232, 238), (0,) * 3, -1)
        cv2.putText(
            tile, "ACTIVE", (111, 223), cv2.FONT_HERSHEY_DUPLEX, 0.76, (255,) * 3, 2, cv2.LINE_AA
        )
        badge = find_badge(source, rect(0))
        self.assertIsNotNone(badge)
        self.assertAlmostEqual((badge[0] + badge[2] / 2) * 1280, 262, delta=5)
        cue = sample("", "badge", source, badge)
        local = Tracker([*self.icons, cue])
        registered = Tracker([cue], presets={"A": "First", "B": "Second"})
        with patch(
            "docklink.home.PRINTS",
            {"First": (fingerprint(self.a),), "Second": (fingerprint(self.b),)},
        ):
            for tracker in (local, registered):
                self.assertEqual(self.see(tracker, source).current, "A")
                other = home(self.a, self.b, self.unknown)
                region(other, rect(1))[192:239, 78:233] = tile[192:239, 78:233]
                self.assertEqual(self.see(tracker, other).current, "B")
        single = home(tile)
        self.assertEqual(detect_tiles(single), [])
        self.assertEqual(self.see(Tracker([*self.icons, cue]), single).current, "A")
        self.assertIsNone(self.see(Tracker([cue], presets={"A": "First"}), single).current)

    def test_shifted_label_over_matching_dark_artwork(self):
        dark = self.a.copy()
        dark[153:] = 0
        source = home(dark, self.b)
        cv2.putText(
            region(source, rect(0)),
            "ACTIVE",
            (111, 223),
            cv2.FONT_HERSHEY_DUPLEX,
            0.76,
            (255,) * 3,
            2,
            cv2.LINE_AA,
        )
        badge = find_badge(source, rect(0))
        self.assertIsNotNone(badge)
        self.assertAlmostEqual((badge[0] + badge[2] / 2) * 1280, 262, delta=5)
        self.assertIsNone(find_badge(home(dark, self.b), rect(0)))
        self.assertIsNone(find_badge(source, rect(0), require_edge=True))

    def test_user_picker_has_review_only_suggestions_even_when_dimmed(self):
        frame = home(self.a, self.b, self.unknown, icon(4))
        refs = {"A": (fingerprint(self.a),), "B": (fingerprint(self.b),)}
        with patch("docklink.home.PRINTS", refs):
            self.assertIsNone(covered_presets(frame))
            for factor, scale in ((1.0, 1.0), (0.5, 0.93), (0.18, 1.0)):
                overlay = cv2.convertScaleAbs(picker(frame), alpha=factor)
                matrix = cv2.getRotationMatrix2D((640, 360), 0, scale)
                overlay = cv2.warpAffine(overlay, matrix, (1280, 720))
                boxes = covered_row(overlay)
                self.assertEqual(len(boxes), 4)
                self.assertTrue(all((r[1] + r[3]) * 720 < 360 - 60 * scale for r in boxes))
                self.assertEqual(list(covered_presets(overlay)), ["A", "B"])
                self.assertEqual(detect_tiles(overlay), [])
                tracker = Tracker(self.samples, presets={"A": "A", "B": "B"})
                self.assertIsNone(self.see(tracker, overlay, 5).current)
            refs["duplicate"] = refs["A"]
            self.assertEqual(list(covered_presets(picker(frame))), ["B"])

    def test_register_and_match_a_scaled_home_row_with_black_margins(self):
        matrix = cv2.getRotationMatrix2D((640, 360), 0, 0.93)
        start = home(self.a, self.b, self.unknown, active=(0,))
        source = cv2.warpAffine(start, matrix, (1280, 720))
        boxes = detect_tiles(source)
        self.assertEqual(len(boxes), 3)
        badge = find_badge(source, boxes[0])
        self.assertIsNotNone(badge)
        samples = [sample(k, "icon", source, box) for k, box in zip("ABC", boxes)]
        tracker = Tracker([*samples, sample("", "badge", source, badge)])
        for i, key in enumerate("CAB"):
            row = home(self.unknown, self.a, self.b, active=(i,))
            live = cv2.warpAffine(row, matrix, (1280, 720))
            self.assertEqual(self.see(tracker, live).current, key)

    def test_missing_calibration_badge_or_known_cover_does_not_confirm(self):
        uncalibrated = self.see(Tracker(self.icons), self.registration)
        self.assertIsNone(uncalibrated.current)
        self.assertIn("校准", uncalibrated.detail)
        self.assertIsNone(self.see(Tracker([self.badge]), self.registration).current)
        tracker = Tracker(self.samples)
        for frame in (
            home(self.a, self.b),
            home(self.a, self.unknown, active=(1,)),
            home(self.a, self.b, active=(0, 1)),
        ):
            self.assertIsNone(self.see(tracker, frame, 3).current)

    def test_selected_game_and_running_game_are_independent(self):
        tracker = Tracker([*self.samples, cue_template("A", "selected")])
        selected = self.see(tracker, home(self.a, self.b, cue=True))
        self.assertEqual((selected.current, selected.candidate), (None, "A"))
        live = self.see(tracker, home(self.a, self.b, active=(1,), cue=True))
        self.assertEqual((live.current, live.candidate), ("B", "A"))

    def test_badge_disappears_with_idle_cue_then_plain_cover_stays_idle(self):
        tracker = Tracker([*self.samples, cue_template("", "idle")])
        self.assertEqual(self.see(tracker, self.registration).current, "A")
        idle = home(self.a, self.b, cue=True)
        self.assertEqual(self.see(tracker, idle, 2).current, "A")
        self.assertIsNone(self.see(tracker, idle, 1).current)
        self.assertIsNone(self.see(tracker, home(self.a, self.b), 4).current)

    def test_ambiguous_cover_and_conflicting_title_or_idle(self):
        almost_a = Template("other", "icon", self.a + 2, rect(0))
        confused = Tracker([*self.samples, almost_a])
        self.assertIsNone(self.see(confused, self.registration, 3).current)
        duplicate = Tracker([*self.samples, self.icons[0]])
        self.assertEqual(self.see(duplicate, self.registration).current, "A")
        frame = home(self.a, self.b, active=(1,), cue=True)
        for clue in (cue_template("A", "title"), cue_template("", "idle")):
            tracker = Tracker([*self.samples, clue])
            result = self.see(tracker, frame, 4)
            self.assertIsNone(result.current)
            self.assertIn("冲突", result.detail)

    def test_black_frames_reset_streak_and_preserve_only_short_outages(self):
        tracker = Tracker(self.samples, clear_seconds=2)
        black = np.zeros_like(self.registration)
        self.see(tracker, self.registration, 1)
        self.see(tracker, black, 1)
        self.assertIsNone(self.see(tracker, self.registration, 1).current)
        self.assertEqual(self.see(tracker, self.registration, 1).current, "A")
        self.assertEqual(self.see(tracker, black, 7).current, "A")
        self.assertIsNone(self.see(tracker, black, 1).current)

    def test_one_calibration_for_a_large_library(self):
        icons = [Template(str(i), "icon", icon(i), rect(i % 4)) for i in range(120)]
        tracker = Tracker([self.badge, *icons])
        for i in (0, 31, 87, 119):
            frame = home(icon(121), icon(i), icon(122), active=(1,))
            self.assertEqual(self.see(tracker, frame).current, str(i))
        self.assertIsNone(
            self.see(Tracker([self.badge, *icons]), home(icon(120), active=(0,))).current
        )

    def test_preset_requires_registration_badge_and_same_slot(self):
        signatures = {"First": (fingerprint(self.a),), "Second": (fingerprint(self.b),)}
        with patch("docklink.home.PRINTS", signatures):
            tracker = Tracker([self.badge], presets={"id": "First"})
            self.assertIsNone(self.see(tracker, home(self.a, self.b), 3).current)
            self.assertIsNone(self.see(tracker, self.registration, 1).current)
            self.assertEqual(self.see(tracker, self.registration, 1).current, "id")
            self.assertEqual(self.see(tracker, home(), 4).current, "id")
            second = home(self.a, self.b, active=(1,))
            self.assertEqual(self.see(tracker, second, 2).current, "id")
            cleared = self.see(tracker, second, 1)
            self.assertIsNone(cleared.current)
            self.assertIn("Second", cleared.detail)
            uncalibrated = Tracker([], presets={"id": "First"})
            self.assertIsNone(self.see(uncalibrated, self.registration).current)

    def test_unknown_running_icon_clears_only_after_repeated_evidence(self):
        tracker = Tracker(self.samples)
        self.assertEqual(self.see(tracker, self.registration).current, "A")
        unidentified = home(self.a, self.unknown, active=(1,))
        self.assertEqual(self.see(tracker, unidentified, 2).current, "A")
        self.assertIsNone(self.see(tracker, unidentified, 1).current)


class LabelTests(unittest.TestCase):
    def test_fingerprint_ignores_overlay_and_suggests_variants(self):
        a, b = icon(7), icon(8)
        labelled = region(home(a, active=(0,)), rect(0))
        self.assertEqual(fingerprint(a), fingerprint(labelled))
        library = {"A": (fingerprint(icon(9)), fingerprint(a)), "B": (fingerprint(b),)}
        self.assertEqual(suggest(cv2.resize(labelled, (144, 144)), library), "A")
        self.assertEqual(suggest(b, library), "B")
        self.assertIsNone(suggest(icon(10), library))
        self.assertIsNone(suggest(a, {"A": (fingerprint(a),), "B": (fingerprint(a) ^ 7,)}))

    def test_avoid_blank_tiny_or_empty_candidates(self):
        self.assertIsNone(suggest(icon(1), {}))
        self.assertIsNone(suggest(icon(2), {"none": ()}))
        self.assertIsNone(suggest(icon(3)[:16, :16], PRINTS))
        for color in ((35, 35, 35), (246, 15, 15)):
            flat = np.full((256, 256, 3), color, np.uint8)
            self.assertIsNone(suggest(flat, {"flat": (fingerprint(flat),)}))

    def test_offline_catalog_maps_unique_names_to_useful_signatures(self):
        names = [p.name for p in PRESETS]
        self.assertTrue(names)
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(set(PRINTS), set(names))
        for name, signatures in PRINTS.items():
            with self.subTest(name=name):
                self.assertTrue(signatures)
                self.assertTrue(all(isinstance(value, int) and value > 0 for value in signatures))


if __name__ == "__main__":
    unittest.main()
