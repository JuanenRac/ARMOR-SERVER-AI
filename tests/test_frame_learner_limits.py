"""The limits of the picture checks, of the ignore rectangles and of the learner of busy areas: exact edges, numbers that are not numbers, values that are not what they should be.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401 - puts src/ on the path
from armor_server_ai import motion_core
from armor_server_ai.calibration import MAX_CAMERAS, ZoneLearner
from armor_server_ai.motion_core import GRID_COLUMNS, GRID_ROWS


class CheckFrame(unittest.TestCase):
    def test_exact_size_passes(self) -> None:
        motion_core.check_frame(bytes(6), 3, 2)
        motion_core.check_frame(bytearray(1), 1, 1)

    def test_one_byte_off_either_way_fails(self) -> None:
        for size in (5, 7):
            with self.assertRaises(ValueError):
                motion_core.check_frame(bytes(size), 3, 2)

    def test_size_below_one_fails(self) -> None:
        for width, height in ((0, 2), (3, 0), (-1, 2), (3, -2), (0, 0)):
            with self.assertRaises(ValueError):
                motion_core.check_frame(b"", width, height)

    def test_what_is_not_bytes_fails(self) -> None:
        for frame in (None, "abcdef", [0] * 6, 6, {"a": 1}, memoryview(bytes(6))):
            with self.assertRaises(ValueError):
                motion_core.check_frame(frame, 3, 2)   # type: ignore[arg-type]

    def test_analyze_refuses_a_bad_frame_or_mask(self) -> None:
        good = bytes(6)
        with self.assertRaises(ValueError):
            motion_core.analyze(good, bytes(5), 3, 2)
        with self.assertRaises(ValueError):
            motion_core.analyze(bytes(7), good, 3, 2)
        with self.assertRaises(ValueError):
            motion_core.analyze(good, good, 3, 2, mask=bytes(5))
        with self.assertRaises(ValueError):
            motion_core.analyze(good, good, 3, 2, mask=bytes(7))

    def test_analyze_equal_frames_is_still(self) -> None:
        result = motion_core.analyze(bytes(6), bytes(6), 3, 2)
        self.assertEqual(result.ratio, 0.0)
        self.assertEqual(len(result.cells), 0)

    def test_mask_that_leaves_too_little_counts_nothing(self) -> None:
        previous, current = bytes(100), bytes([255] * 100)
        mask = bytes([1] * 3 + [0] * 97)
        result = motion_core.analyze(previous, current, 10, 10, mask=mask, min_counted=4)
        self.assertEqual(result.ratio, 0.0)
        self.assertEqual(len(result.cells), 0)


class RectMask(unittest.TestCase):
    def test_nothing_to_ignore_is_none(self) -> None:
        self.assertIsNone(motion_core.rect_mask(None, 10, 10))
        self.assertIsNone(motion_core.rect_mask([], 10, 10))

    def test_full_picture_masks_every_pixel(self) -> None:
        self.assertEqual(motion_core.rect_mask([(0.0, 0.0, 1.0, 1.0)], 4, 4), bytes(16))

    def test_edges_of_the_range_are_accepted_and_just_outside_is_left_out(self) -> None:
        self.assertIsNotNone(motion_core.rect_mask([(0.0, 0.0, 0.25, 1.0)], 4, 4))
        self.assertIsNotNone(motion_core.rect_mask([(0.75, 0.75, 1.0, 1.0)], 4, 4))
        self.assertIsNone(motion_core.rect_mask([(1.0, 1.0, 1.0, 1.0)], 4, 4))   # inside the range, but it starts after the last pixel: nothing to ignore
        for rect in ((-0.01, 0.0, 0.5, 0.5), (1.01, 0.0, 0.5, 0.5), (0.0, -0.01, 0.5, 0.5), (0.0, 1.01, 0.5, 0.5),
                     (0.0, 0.0, 0.0, 0.5), (0.0, 0.0, 0.5, 0.0), (0.0, 0.0, 1.01, 0.5), (0.0, 0.0, 0.5, 1.01), (0.0, 0.0, -0.5, 0.5)):
            self.assertIsNone(motion_core.rect_mask([rect], 4, 4), rect)

    def test_numbers_that_are_not_numbers_are_left_out(self) -> None:
        nan, inf = float("nan"), float("inf")
        for rect in ((nan, 0.0, 0.5, 0.5), (0.0, nan, 0.5, 0.5), (0.0, 0.0, nan, 0.5), (0.0, 0.0, 0.5, nan), (0.0, 0.0, inf, 0.5), (inf, 0.0, 0.5, 0.5), (-inf, 0.0, 0.5, 0.5)):
            self.assertIsNone(motion_core.rect_mask([rect], 4, 4), rect)

    def test_odd_shapes_of_a_rectangle_are_left_out(self) -> None:
        for rect in ({"x": 0, "y": 0, "w": 0.5}, (0.0, 0.0, 0.5), (0.0, 0.0, 0.5, 0.5, 0.5), "abcd", None, 5, ("a", 0, 0.5, 0.5), {"x": None, "y": 0, "w": 0.5, "h": 0.5}):
            self.assertIsNone(motion_core.rect_mask([rect], 4, 4), rect)

    def test_a_dict_and_a_tuple_give_the_same_mask(self) -> None:
        by_dict = motion_core.rect_mask([{"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}], 4, 4)
        by_tuple = motion_core.rect_mask([(0.0, 0.0, 0.5, 0.5)], 4, 4)
        self.assertEqual(by_dict, by_tuple)
        self.assertEqual(by_dict.count(0), 4)

    def test_bool_is_read_as_a_number(self) -> None:
        # True is 1 for float(): a rectangle (0, 0, True, True) is the whole picture, and it must not raise.
        self.assertEqual(motion_core.rect_mask([(0, 0, True, True)], 2, 2), bytes(4))

    def test_only_sixteen_rectangles_are_read(self) -> None:
        rects = [(0.0, 0.0, 0.01, 0.01)] * 16 + [(0.5, 0.5, 0.5, 0.5)]
        mask = motion_core.rect_mask(rects, 10, 10)
        self.assertEqual(mask[99], 1)   # the seventeenth, in the lower right, is not read
        self.assertEqual(mask[0], 0)

    def test_a_rectangle_never_reaches_beyond_the_picture(self) -> None:
        mask = motion_core.rect_mask([(0.9, 0.9, 1.0, 1.0)], 10, 10)
        self.assertEqual(len(mask), 100)
        self.assertEqual(mask.count(0), 1)


class Regions(unittest.TestCase):
    def test_no_extents_no_regions(self) -> None:
        self.assertEqual(motion_core.regions(()), [])
        self.assertEqual(motion_core.region_extents(set()), ())

    def test_the_limit_cuts_the_list_and_zero_gives_none(self) -> None:
        extents = ((0, 0, 0, 0), (2, 2, 3, 3), (5, 5, 5, 5))
        self.assertEqual(len(motion_core.regions(extents, limit=2)), 2)
        self.assertEqual(motion_core.regions(extents, limit=0), [])
        self.assertEqual(motion_core.regions(extents)[0]["w"], round(2 / GRID_COLUMNS, 4))

    def test_one_cell_is_one_cell_of_the_grid(self) -> None:
        only = motion_core.regions(((0, 0, 0, 0),))[0]
        self.assertEqual((only["x"], only["y"]), (0.0, 0.0))
        self.assertEqual(only["w"], round(1 / GRID_COLUMNS, 4))
        self.assertEqual(only["h"], round(1 / GRID_ROWS, 4))


class Learner(unittest.TestCase):
    def test_settings_at_and_beyond_the_limits(self) -> None:
        ZoneLearner(min_comparisons=1, min_hours=0, busy_share=1)
        ZoneLearner(min_comparisons=1, min_hours=0, busy_share=1e-9)
        for kwargs in ({"min_comparisons": 0}, {"min_comparisons": -1}, {"min_hours": -0.001}, {"busy_share": 0}, {"busy_share": 1.0001}, {"busy_share": -0.5}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                ZoneLearner(**kwargs)

    def test_a_camera_nobody_fed_is_not_ready_and_has_no_proposal(self) -> None:
        learner = ZoneLearner()
        self.assertFalse(learner.ready("none"))
        self.assertIsNone(learner.proposal("none"))
        self.assertEqual(learner.report(), {})

    def test_ready_at_the_exact_comparisons_and_the_exact_hours(self) -> None:
        now = [0.0]
        learner = ZoneLearner(min_comparisons=3, min_hours=1.0, clock=lambda: now[0])
        learner.feed("a", {(0, 0)})
        now[0] = 3600.0
        learner.feed("a", {(0, 0)})
        self.assertFalse(learner.ready("a"))   # an hour but two comparisons
        learner.feed("a", {(0, 0)})
        self.assertTrue(learner.ready("a"))   # both limits met exactly
        learner2 = ZoneLearner(min_comparisons=3, min_hours=1.0, clock=lambda: now[0])
        now[0] = 0.0
        for _ in range(3):
            learner2.feed("b", {(0, 0)})
        now[0] = 3599.0
        learner2.feed("b", {(0, 0)})
        self.assertFalse(learner2.ready("b"))   # enough comparisons, one second short of the hour

    def test_busy_share_edge_is_busy_and_below_is_not(self) -> None:
        learner = ZoneLearner(min_comparisons=4, min_hours=0, busy_share=0.25, clock=lambda: 0.0)
        for index in range(4):
            learner.feed("a", {(1, 1)} if index == 0 else {(2, 2)} if index < 3 else set())
        proposal = learner.proposal("a")
        self.assertEqual(len(proposal), 2)   # (1, 1) moved in a quarter: exactly the share, and (2, 2) in half
        learner2 = ZoneLearner(min_comparisons=5, min_hours=0, busy_share=0.25, clock=lambda: 0.0)
        for index in range(5):
            learner2.feed("a", {(1, 1)} if index == 0 else set())
        self.assertEqual(learner2.proposal("a"), [])   # one in five is below a quarter: nothing is always busy

    def test_cells_outside_the_grid_are_not_counted(self) -> None:
        learner = ZoneLearner(min_comparisons=1, min_hours=0, busy_share=1e-9, clock=lambda: 0.0)
        learner.feed("a", {(-1, 0), (0, -1), (GRID_COLUMNS, 0), (0, GRID_ROWS), (GRID_COLUMNS - 1, GRID_ROWS - 1)})
        self.assertEqual(len(learner.proposal("a")), 1)

    def test_the_camera_count_is_capped_and_known_cameras_still_count(self) -> None:
        learner = ZoneLearner(clock=lambda: 0.0)
        for index in range(MAX_CAMERAS + 3):
            learner.feed(f"c{index}", set())
        self.assertEqual(len(learner.report()), MAX_CAMERAS)
        learner.feed("c0", set())
        self.assertEqual(learner.report()["c0"]["comparisons"], 2)
        self.assertNotIn(f"c{MAX_CAMERAS}", learner.report())

    def test_forget_a_camera_and_an_unknown_one(self) -> None:
        learner = ZoneLearner(clock=lambda: 0.0)
        learner.feed("a", set())
        learner.forget("a")
        learner.forget("never")
        self.assertEqual(learner.report(), {})

    def test_no_file_means_nothing_saved(self) -> None:
        self.assertFalse(ZoneLearner().save())


class LearnerFile(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "learn.json"

    def _entry(self, **changes):
        entry = {"comparisons": 2, "first_s": 0.0, "last_s": 1.0, "counts": [[0] * GRID_COLUMNS for _ in range(GRID_ROWS)]}
        entry.update(changes)
        return entry

    def _load(self, cameras, schema=1):
        self.path.write_text(json.dumps({"schema": schema, "cameras": cameras}), encoding="utf-8")
        return ZoneLearner(self.path).report()

    def test_what_is_saved_comes_back(self) -> None:
        learner = ZoneLearner(self.path, clock=lambda: 5.0)
        learner.feed("a", {(1, 1)})
        self.assertTrue(learner.save())
        self.assertEqual(ZoneLearner(self.path).report()["a"]["comparisons"], 1)

    def test_a_good_entry_is_taken(self) -> None:
        self.assertIn("a", self._load({"a": self._entry()}))

    def test_each_odd_entry_is_left_out_and_the_others_kept(self) -> None:
        bad_counts = [[0] * GRID_COLUMNS for _ in range(GRID_ROWS)]
        bad_counts[0][0] = True
        negative = [[0] * GRID_COLUMNS for _ in range(GRID_ROWS)]
        negative[2][2] = -1
        cases = {
            "bool_in_counts": self._entry(counts=bad_counts),
            "negative_count": self._entry(counts=negative),
            "float_in_counts": self._entry(counts=[[0.5] * GRID_COLUMNS for _ in range(GRID_ROWS)]),
            "one_row_short": self._entry(counts=[[0] * GRID_COLUMNS for _ in range(GRID_ROWS - 1)]),
            "one_column_short": self._entry(counts=[[0] * (GRID_COLUMNS - 1) for _ in range(GRID_ROWS)]),
            "bool_comparisons": self._entry(comparisons=True),
            "text_comparisons": self._entry(comparisons="2"),
            "negative_comparisons": self._entry(comparisons=-1),
            "last_before_first": self._entry(first_s=5.0, last_s=4.0),
            "missing_key": {"comparisons": 1, "first_s": 0.0, "counts": [[0] * GRID_COLUMNS for _ in range(GRID_ROWS)]},
            "not_a_dict": [1, 2],
        }
        for name, entry in cases.items():
            report = self._load({"bad": entry, "good": self._entry()})
            self.assertEqual(sorted(report), ["good"], name)

    def test_numbers_that_are_not_finite_are_left_out(self) -> None:
        for key in ("first_s", "last_s", "comparisons"):
            for token in ("NaN", "Infinity", "-Infinity"):
                good = json.dumps(self._entry())
                bad = json.dumps(self._entry()).replace(json.dumps(self._entry()[key]), token, 1)
                self.path.write_text('{"schema": 1, "cameras": {"bad": %s, "good": %s}}' % (bad, good), encoding="utf-8")
                self.assertEqual(sorted(ZoneLearner(self.path).report()), ["good"], (key, token))

    def test_a_file_that_is_not_ours_is_ignored(self) -> None:
        for text in ("", "not json", "[]", "null", "5", '{"schema": 2, "cameras": {}}', '{"schema": true, "cameras": {}}', '{"schema": 1, "cameras": []}', '{"schema": 1}'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(ZoneLearner(self.path).report(), {}, text)

    def test_a_missing_file_or_a_folder_is_ignored(self) -> None:
        self.assertEqual(ZoneLearner(self.path).report(), {})
        self.assertEqual(ZoneLearner(Path(self._dir.name)).report(), {})

    def test_only_the_first_sixty_four_cameras_are_read(self) -> None:
        cameras = {f"c{index}": self._entry() for index in range(MAX_CAMERAS + 5)}
        self.assertEqual(len(self._load(cameras)), MAX_CAMERAS)

    def test_a_file_that_cannot_be_written_is_a_false(self) -> None:
        learner = ZoneLearner(Path(self._dir.name) / "learn.json" / "inside" / "x.json")
        self.path.write_text("a file where a folder is needed", encoding="utf-8")
        self.assertFalse(learner.save())


if __name__ == "__main__":
    unittest.main()
