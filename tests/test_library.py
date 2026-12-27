"""Atomic HOME imports with synthetic images and a disposable library."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from docklink import library
from docklink.catalog import PRESETS
from docklink.library import ROLES, Library

FIRST = (0.05, 0.20, 0.20, 0.40)
SECOND = (0.30, 0.20, 0.20, 0.40)
BADGE = (0.05, 0.61, 0.12, 0.08)
EDGE = (0.80, 0.60, 0.20, 0.40)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "测试资料"
        self.lib = Library(self.root)
        self.frame = np.random.default_rng(7381).integers(0, 256, (240, 480, 3), dtype=np.uint8)

    def files(self):
        return {p.name: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_presets_batch_binds_existing_names_and_keeps_old_templates(self):
        a, b, c, d, e = PRESETS[:5]
        local = [a.name, "[NS2] " + b.name, c.english.lower(), "[ns2] " + d.english.upper()]
        old = [self.lib.add_game(name) for name in local]
        self.lib.add_crop(old[1], "title", self.frame, FIRST)
        original_items = self.lib.items.copy()
        # Simulate a version 1 profile created before catalog support.
        config = json.loads(self.lib.file.read_text("utf-8"))
        config.pop("presets", None)
        self.lib.file.write_text(json.dumps(config), "utf-8")
        saved = Library(self.root)
        self.assertEqual(saved.presets, {})
        names = [p.name for p in (a, b, c, d, e)]
        expected = local + ["[NS2] " + e.name]
        before = self.files()
        self.assertEqual([saved.display_name(n) for n in names], expected)
        self.assertEqual(before, self.files())
        with patch.object(saved, "save", wraps=saved.save) as save:
            keys = saved.add_presets(names + [a.name, e.name])
            save.assert_called_once_with()
        self.assertEqual(keys[:4], old)
        self.assertEqual(len(keys), 5)
        again = Library(self.root)
        self.assertEqual(again.games, dict(zip(keys, expected, strict=True)))
        self.assertEqual(again.presets, dict(zip(keys, names, strict=True)))
        self.assertEqual(again.items, original_items)
        self.assertEqual(again.load_templates()[0].game_id, old[1])
        with patch.object(again, "save") as save:
            self.assertEqual(again.add_presets(names[::-1]), keys[::-1])
            save.assert_not_called()

    def test_preset_binding_takes_priority_over_title_after_rename(self):
        preset = PRESETS[1]
        (key,) = self.lib.add_presets([preset.name])
        self.lib.add_game("个人显示名", key)
        other = self.lib.add_game("[NS2] " + preset.name)
        saved = Library(self.root)
        self.assertEqual(saved.display_name(preset.name), "个人显示名")
        self.assertEqual(saved.add_presets([preset.name]), [key])
        self.assertEqual(saved.presets, {key: preset.name})
        saved.add_crop(key, "title", self.frame, FIRST)
        saved.remove(template=saved.items[0]["id"])
        self.assertEqual(Library(self.root).presets, {key: preset.name})
        saved.remove(game=key)
        self.assertEqual(Library(self.root).presets, {})
        self.assertEqual(saved.add_presets([preset.name]), [other])

    def test_all_catalog_titles_fit_and_no_aliases_are_implicitly_bound(self):
        names = [p.name for p in PRESETS]
        keys = self.lib.add_presets(names)
        self.assertEqual(len(set(keys)), len(names))
        self.assertEqual([self.lib.games[k] for k in keys], ["[NS2] " + n for n in names])
        self.assertEqual(Library(self.root).presets, dict(zip(keys, names, strict=True)))
        self.assertEqual(list(self.files()), ["settings.json"])

    def test_invalid_preset_or_conflicting_rename_never_partially_enables(self):
        a, b, c = PRESETS[:3]
        (key,) = self.lib.add_presets([a.name])
        self.lib.add_game(b.english, key)
        before = self.files()
        for names in ([], [c.name, ""], [c.name, "未收录"], [c.name, b.name]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.lib.add_presets(names)
            self.assertEqual(self.lib.games, {key: b.english})
            self.assertEqual(self.lib.presets, {key: a.name})
            self.assertEqual(before, self.files())

    def test_bad_preset_config_is_not_accepted(self):
        a, b = PRESETS[:2]
        x, y = self.lib.add_presets([a.name, b.name])
        raw = json.loads(self.lib.file.read_text("utf-8"))
        for invalid in ([], {x: "无此名称"}, {"invalid": a.name}, {x: a.name, y: a.name}):
            raw["presets"] = invalid
            self.lib.file.write_text(json.dumps(raw), "utf-8")
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Library(self.root)

    def test_presets_add_and_delete_roll_back_on_write_failure(self):
        a, b = PRESETS[:2]
        (key,) = self.lib.add_presets([a.name])
        self.lib.add_crop(key, "icon", self.frame, FIRST)
        disk = Library(self.root)
        files = self.files()
        with patch.object(library.os, "replace", side_effect=PermissionError("只读")):
            with self.assertRaises(PermissionError):
                self.lib.add_presets([a.name, b.name])
            with self.assertRaises(PermissionError):
                self.lib.remove(game=key)
        self.assertEqual(self.lib.presets, disk.presets)
        self.assertEqual(self.lib.games, disk.games)
        self.assertEqual(self.lib.items, disk.items)
        self.assertEqual(self.files(), files)

    def test_bulk_import_preserves_existing_keys_and_saves_once(self):
        original = self.lib.add_game("Sun Deck")
        self.lib.account = "123"
        self.lib.steam_dir = "Fake"
        self.lib.device = ["mock", "模拟输入"]
        with patch.object(self.lib, "save", wraps=self.lib.save) as save:
            first, second = self.lib.add_home(
                self.frame, [("  星港  ", FIRST), (" sun DECK ", EDGE)], BADGE
            )
            save.assert_called_once_with()
        self.assertEqual(second, original)
        self.assertNotEqual(first, second)
        self.assertEqual(json.loads(self.lib.file.read_text("utf-8"))["version"], 1)
        saved = Library(self.root)
        self.assertEqual(saved.games, {original: "Sun Deck", first: "星港"})
        self.assertEqual(
            (saved.account, saved.steam_dir, saved.device), ("123", "Fake", ["mock", "模拟输入"])
        )
        a, b, mark = saved.load_templates()
        self.assertEqual((a.game_id, a.role, a.rect), (first, "icon", FIRST))
        self.assertEqual((b.game_id, b.role, b.rect), (second, "icon", EDGE))
        self.assertEqual((mark.game_id, mark.role, mark.rect), ("", "badge", BADGE))
        np.testing.assert_array_equal(a.image, self.frame[48:144, 24:120])
        np.testing.assert_array_equal(b.image, self.frame[144:, 384:])
        np.testing.assert_array_equal(mark.image, self.frame[146:166, 24:82])
        self.assertEqual(len(self.files()), 4)

    def test_badge_only_and_removal(self):
        self.assertEqual(list(ROLES)[-2:], ["icon", "badge"])
        self.assertEqual(self.lib.add_home(self.frame, [], BADGE), [])
        self.assertFalse(self.lib.games)
        badge = self.lib.items[0]
        key = self.lib.add_game("第一款")
        self.lib.add_crop(key, "icon", self.frame, FIRST)
        self.lib.add_crop(key, "badge", self.frame, BADGE)
        self.assertEqual(len(self.lib.items), 2)
        self.lib.remove(game=key)
        self.assertEqual(self.lib.items, [badge])
        self.assertEqual(Library(self.root).load_templates()[0].game_id, "")
        self.lib.remove(template=badge["id"])
        self.assertEqual(Library(self.root).items, [])
        self.assertEqual(list(self.files()), ["settings.json"])

    def test_existing_roles_and_validation(self):
        game = self.lib.add_game("测试")
        for role in ("idle", "launch", "badge"):
            self.lib.add_crop(game, role, self.frame, FIRST)
            self.assertEqual(self.lib.items[-1]["game"], "")
        for role in ("title", "playing", "selected", "icon"):
            with self.assertRaises(ValueError):
                self.lib.add_crop("", role, self.frame, SECOND)
            self.lib.add_crop(game, role, self.frame, SECOND)
        self.assertEqual(len(Library(self.root).load_templates()), 7)
        settings = json.loads(self.lib.file.read_text("utf-8"))
        for idx, bad_game in ((2, game), (6, "")):
            item = settings["templates"][idx]
            previous, item["game"] = item["game"], bad_game
            self.lib.file.write_text(json.dumps(settings), "utf-8")
            with self.assertRaises(ValueError):
                Library(self.root)
            item["game"] = previous

    def test_identical_templates_are_reused_even_after_horizontal_scroll(self):
        (key,) = self.lib.add_home(self.frame, [("Alpha", FIRST)], BADGE)
        # A different lossless encoding must not create a second template.
        first = self.lib.items[0]
        data = cv2.imencode(".png", self.frame[48:144, 24:120], [cv2.IMWRITE_PNG_COMPRESSION, 9])[1]
        self.lib.image_path(first).write_bytes(data.tobytes())
        before = self.files()
        saved = Library(self.root)
        shifted = self.frame.copy()
        shifted[48:144, 144:240] = self.frame[48:144, 24:120]
        with patch.object(library, "atomic_write") as write:
            self.assertEqual(saved.add_home(shifted, [("aLpHA", SECOND)], BADGE), [key])
            saved.add_crop(key, "icon", self.frame, FIRST)
            write.assert_not_called()
        self.assertEqual(before, self.files())
        # The same title may have a distinct alternate crop.
        self.assertEqual(saved.add_home(self.frame, [("ALPHA", SECOND)], BADGE), [key])
        self.assertEqual(len(saved.items), 3)
        self.assertEqual(len(saved.games), 1)

    def test_batch_rejects_reused_names_and_rectangles_without_writing(self):
        for entries, badge in (
            ([], None),
            ([("A", FIRST), ("  a ", SECOND)], None),
            ([("A", FIRST), ("B", FIRST)], None),
            ([("A", FIRST), ("B", (0.0501, 0.2, 0.2, 0.4))], None),
            ([("A", FIRST)], FIRST),
            ([("A", FIRST), ("  ", SECOND)], None),
            ([("A", FIRST), ("B\x01C", SECOND)], None),
            ([("A", FIRST), ("星" * 34, SECOND)], None),
        ):
            with self.subTest(entries=entries, badge=badge), self.assertRaises(ValueError):
                self.lib.add_home(self.frame, entries, badge)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.lib.games)
        self.assertFalse(self.lib.items)

    def test_frame_and_selection_bounds(self):
        for bad in [
            None,
            self.frame[:, :, 0],
            self.frame.astype(float),
            self.frame[:4],
            self.frame[:0],
        ]:
            with self.assertRaises(ValueError):
                self.lib.add_home(bad, [("单个游戏", FIRST)])
        for bad in (
            (0, 0, 0, 0),
            (0.1, 0.1, 0.10, 0.04),
            (0.99, 0.9, 0.12, 0.06),
            (float("nan"), 0, 0.1, 0.1),
            (0, -1, 0.3, 0.3),
            ("x", 0, 0.4, 0.4),
            (1, 2),
        ):
            with self.subTest(rect=bad), self.assertRaises(ValueError):
                self.lib.add_home(self.frame, [("有效", FIRST)], bad)
        self.frame[146:166, 24:82] = 0
        with self.assertRaises(ValueError):
            self.lib.add_home(self.frame, [("有效", FIRST)], BADGE)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.lib.games)
        self.assertFalse(self.lib.items)

    def test_disk_failure_rolls_back_images_and_config(self):
        self.lib.add_home(self.frame, [("先前游戏", FIRST)])
        before = self.files()
        disk = Library(self.root)
        replace = os.replace
        # Fail after one completed new image, then at final settings replacement.
        for failure in (2, 3):
            writes = []

            def flaky_replace(src, dest):
                writes.append(dest)
                if len(writes) == failure:
                    raise PermissionError("测试写入失败")
                replace(src, dest)

            with patch.object(library.os, "replace", side_effect=flaky_replace):
                with self.assertRaises(PermissionError):
                    self.lib.add_home(self.frame, [("先前游戏", FIRST), ("新游戏", SECOND)], BADGE)
            self.assertEqual(len(writes), failure)
            self.assertEqual(self.lib.games, disk.games)
            self.assertEqual(self.lib.items, disk.items)
            self.assertEqual(before, self.files())


if __name__ == "__main__":
    unittest.main()
