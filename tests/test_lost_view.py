# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""A camera that stops showing its view is told, a slow one does not slow the others, and a graver report does not wait."""
import _paths  # noqa: F401
import contextlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from armor_server_ai import daily_config, daily_events, service
from armor_server_ai.calibration import ZoneLearner
from armor_server_ai.daily_summary import detect_patterns
from armor_server_ai.motion import FRAME_BYTES, similarity
from armor_server_ai.service import CameraState, HttpServer, ServerError, Watcher, look, rest_s, view_lost

#: A view with shapes in it (bands), the same view with the lamp off (darker, same shapes) and another view.
VIEW = bytes(40 + 120 * ((i % 64) // 8 % 2) for i in range(FRAME_BYTES))
DIM = bytes(v // 2 for v in VIEW)
TURNED = bytes(40 + 120 * ((i // 64) // 4 % 2) for i in range(FRAME_BYTES))
BLACK = bytes([3]) * FRAME_BYTES


class Cameras:
    def __init__(self, cameras=("cam",), tracks=0, observe_error=None):
        self.now: dict = {name: VIEW for name in cameras}
        self.tracks, self.told, self.asked, self.observe_error = tracks, [], [], observe_error

    def context(self):
        return {"mode": "armed", "nodes": [{"id": "radar", "online": True, "targets": self.tracks}], "cameras": [{"id": name, "nodes": ["radar"]} for name in self.now]}

    def frame(self, camera_id):
        self.asked.append(camera_id)
        value = self.now[camera_id]
        if isinstance(value, Exception):
            raise value
        return value

    def observe(self, report):
        if self.observe_error:
            raise self.observe_error
        self.told.append(report)
        return {"raised": True}


def watcher(server, **kw):
    clock = iter(range(0, 100000, 5))
    return Watcher(server, cooldown_s=60.0, clock=lambda: next(clock), **kw)


def passes(w, count):
    with contextlib.redirect_stderr(io.StringIO()):
        return [item for _ in range(count) for item in w.run_once()]


class LostView(unittest.TestCase):
    def lose(self, picture, tracks=0):
        server = Cameras(tracks=tracks)
        w = watcher(server)
        passes(w, 2)
        server.now["cam"] = picture
        told = passes(w, 6)
        return server, w, told

    def test_a_covered_or_turned_camera_is_told_once_and_stays_a_problem(self):
        for picture in (BLACK, TURNED):
            server, w, told = self.lose(picture)
            self.assertEqual([item["reasons"][0] for item in told], [service.BLIND_REASON])
            self.assertEqual(told[0]["severity"], "review")
            self.assertEqual(w.status()["cameras_with_problem"], {"cam": service.BLIND_REASON})
        server.now["cam"] = VIEW
        passes(w, 1)
        self.assertEqual(w.status()["cameras_with_problem"], {})

    def test_with_a_radar_track_it_is_high(self):
        self.assertEqual(self.lose(BLACK, tracks=1)[2][-1]["severity"], "high")

    def test_a_lamp_switched_off_is_not_a_lost_view(self):
        self.assertGreater(similarity(VIEW, DIM), 0.9)
        self.assertEqual(self.lose(DIM)[2], [])

    def test_it_can_be_turned_off(self):
        state = CameraState()
        self.assertFalse(any(view_lost(state, frame, 0) for frame in (VIEW, BLACK, BLACK, BLACK)))

    def test_a_lost_view_the_server_did_not_take_is_told_on_the_next_pass(self):
        server = Cameras(observe_error=ServerError(0, "unreachable"))
        w = watcher(server)
        passes(w, 1)
        server.now["cam"] = BLACK
        passes(w, 3)
        server.observe_error = None
        self.assertEqual([item["reasons"][0] for item in passes(w, 1)], [service.BLIND_REASON])


class SlowCameras(unittest.TestCase):
    def test_each_picture_is_judged_without_waiting_for_the_slowest(self):
        judged = threading.Event()

        class Slow(Cameras):
            def frame(self, camera_id):
                if camera_id == "a-slow":
                    self.waited = judged.wait(5)
                return VIEW

        server = Slow(cameras=("a-slow", "b-fast"))
        w = watcher(server)
        original = w._watch_camera

        def watch(camera_id, *args):
            if camera_id == "b-fast":
                judged.set()
            return original(camera_id, *args)

        w._watch_camera = watch
        passes(w, 1)
        self.assertTrue(server.waited, "the fast camera was judged while the slow one had not answered")

    def test_a_camera_that_keeps_failing_is_asked_less_often_and_comes_back(self):
        server = Cameras()
        server.now["cam"] = ServerError(502, "camera_not_answering")
        w = watcher(server)
        passes(w, 20)
        self.assertLess(len(server.asked), 8)
        server.now["cam"] = VIEW
        passes(w, service.MAX_SKIP_PASSES + 1)
        before = len(server.asked)
        passes(w, 3)
        self.assertEqual(len(server.asked), before + 3)

    def test_the_time_a_pass_took_comes_off_the_rest(self):
        self.assertEqual(rest_s(3.0, 1, 2.0), 1.0)
        self.assertEqual(rest_s(3.0, 1, 15.0), 0.0)

    def test_a_picture_of_the_wrong_size_forgets_the_one_before(self):
        server = Cameras()
        w = watcher(server)
        passes(w, 1)
        server.now["cam"] = b"short"
        passes(w, 1)
        self.assertIsNone(w._cameras["cam"].previous)


class Severity(unittest.TestCase):
    def moved(self, count):
        data = bytearray([100]) * FRAME_BYTES
        data[:count] = bytes([255]) * count
        return bytes(data)

    def test_a_graver_sighting_does_not_wait_for_the_cooldown(self):
        state, frames = CameraState(), [self.moved(0), self.moved(400), self.moved(0), self.moved(400)]
        seen = [look(state, "cam", frame, i * 3.0, 0 if i < 2 else 1, 200.0, 1, 600.0) for i, frame in enumerate(frames)]
        self.assertEqual([item.severity for item in seen if item], ["review", "high"])

    def test_one_strong_change_with_a_radar_track_is_enough_only_when_asked_for(self):
        for asked, expected in ((False, None), (True, "high")):
            state = CameraState()
            look(state, "cam", self.moved(0), 0.0, 1, 200.0, 2, 60.0, radar_confirms=asked)
            sighting = look(state, "cam", self.moved(400), 3.0, 1, 200.0, 2, 60.0, radar_confirms=asked)
            self.assertEqual(sighting.severity if sighting else None, expected)


class OddInputs(unittest.TestCase):
    def test_an_answer_that_is_not_json_ends_a_single_pass_with_a_short_message(self):
        environment = {"ARMOR_AI_TOKEN": "t" * 32, "ARMOR_AI_SERVER_URL": "http://127.0.0.1:1"}
        with mock.patch.dict("os.environ", environment), mock.patch.object(HttpServer, "_call", return_value=b"<html>"):
            with self.assertRaises(SystemExit) as caught:
                service.main(["--once"])
        self.assertIn("bad_reply", str(caught.exception))

    def test_a_name_with_a_newline_and_a_very_deep_file_are_refused(self):
        with self.assertRaises(daily_events.EventError):
            daily_events.parse_event({"t_s": 1, "code": "abc\n"}, "event 1")
        with self.assertRaises(daily_events.EventError):
            daily_events.parse_text("[" * 100000 + "]" * 100000)

    def test_a_flat_consumption_does_not_flag_a_tiny_rise(self):
        events = [daily_events.Event(t_s=i * 60.0, type="power", watts=0.0) for i in range(10)] + [daily_events.Event(t_s=900.0, type="power", watts=0.5)]
        config = daily_config.load_config(None)
        self.assertEqual(detect_patterns(events, config), [])
        config["patterns"]["consumption_min_w"] = 0.0
        self.assertEqual([item["kind"] for item in detect_patterns(events, config)], ["anomalous_consumption"])

    def test_the_learner_forgets_removed_cameras_and_refuses_impossible_counters(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "learn.json"
            learner = ZoneLearner(path)
            for name in ("here", "gone"):
                learner.feed(name, {(0, 0)})
            learner.keep_only(["here"])
            self.assertEqual(sorted(learner.report()), ["here"])
            self.assertTrue(learner.save())
            document = json.loads(path.read_text(encoding="utf-8"))
            document["cameras"]["here"]["counts"][0][0] = 99
            path.write_text(json.dumps(document), encoding="utf-8")
            self.assertEqual(ZoneLearner(path).report(), {})
            with mock.patch("os.replace", side_effect=OSError("full")):
                self.assertFalse(learner.save())
            self.assertEqual(sorted(item.name for item in Path(folder).iterdir()), ["learn.json"])


if __name__ == "__main__":
    unittest.main()
