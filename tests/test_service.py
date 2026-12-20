# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
import _paths  # noqa: F401
import unittest

from armor_server_ai.motion import FRAME_BYTES, brightness, changed_ratio, estimate_lux, motion_confidence
from armor_server_ai.policy import VisualObservation, decide
from armor_server_ai.service import CameraState, ServerError, Watcher, look, write_status


def frame(value: int, moved: int = 0, to: int = 255) -> bytes:
    """A flat grey frame in which `moved` pixels (from the start) are `to`."""
    data = bytearray([value]) * FRAME_BYTES
    for index in range(moved):
        data[index] = to
    return bytes(data)


class MotionTests(unittest.TestCase):
    def test_nothing_moved_between_equal_frames_and_noise_is_not_movement(self):
        self.assertEqual(changed_ratio(frame(100), frame(100)), 0.0)
        self.assertEqual(changed_ratio(frame(100), frame(110)), 0.0)   # the noise of the sensor, under the threshold
        self.assertEqual(changed_ratio(frame(100), frame(100, moved=230)), 230 / FRAME_BYTES)

    def test_confidence_is_the_changed_share_against_what_moving_fully_means(self):
        self.assertEqual(motion_confidence(0.0), 0.0)
        self.assertAlmostEqual(motion_confidence(0.05), 0.5)
        self.assertEqual(motion_confidence(0.5), 1.0)
        with self.assertRaises(ValueError):
            motion_confidence(-1)
        with self.assertRaises(ValueError):
            changed_ratio(b"short", frame(0))

    def test_a_dark_picture_is_low_light_and_a_bright_one_is_daylight(self):
        self.assertLess(estimate_lux(frame(30)), 30)
        self.assertGreater(estimate_lux(frame(120)), 60)
        self.assertEqual(brightness(frame(50)), 50.0)


class PolicyTests(unittest.TestCase):
    def test_strong_movement_with_a_radar_track_is_high_and_alone_it_is_only_a_review(self):
        strong = VisualObservation(label="motion", confidence=0.9, lux=100.0)
        self.assertEqual(decide(strong, 1).severity, "high")
        self.assertEqual(decide(strong, 0).severity, "review")
        self.assertEqual(decide(VisualObservation(label="motion", confidence=0.2, lux=100.0), 0).severity, "ignore")
        # a little movement is not made a review by a radar track somewhere else in the house; a clear one is
        self.assertEqual(decide(VisualObservation(label="motion", confidence=0.2, lux=100.0), 2).severity, "ignore")
        self.assertEqual(decide(VisualObservation(label="motion", confidence=0.35, lux=100.0), 2).severity, "review")


class Server:
    """A stand-in for ARMOR-SERVER: the context, the frames of the cameras, and what is told."""

    def __init__(self, mode="armed", tracks=0, lux=None, cameras=("cam-gate",), declare=True):
        self.mode, self.tracks, self.lux, self.cameras, self.declare = mode, tracks, lux, list(cameras), declare
        self.frames: dict[str, list[bytes]] = {name: [] for name in cameras}
        self.told: list[dict] = []
        self.failing: set[str] = set()

    def context(self):
        return {"mode": self.mode, "nodes": [{"id": "radar", "online": True, "targets": self.tracks, "lux": self.lux}], "cameras": [{"id": name, "name": name, **({"nodes": ["radar"]} if self.declare else {})} for name in self.cameras]}

    def frame(self, camera_id):
        if camera_id in self.failing:
            raise ServerError(502, "camera_not_answering")
        return self.frames[camera_id].pop(0)

    def observe(self, report):
        self.told.append(report)
        return {"raised": True}


class WatcherTests(unittest.TestCase):
    def test_movement_in_two_frames_in_a_row_with_a_radar_track_is_told_once(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400), frame(100, moved=400), frame(100), frame(100, moved=400)]
        clock = iter(range(0, 1000, 5))
        watcher = Watcher(server, confirm_frames=2, cooldown_s=60.0, clock=lambda: next(clock))
        outcomes = [watcher.run_once() for _ in range(5)]
        self.assertEqual([len(item) for item in outcomes], [0, 0, 0, 0, 1], "one frame is not enough, and two in a row are")
        report = server.told[0]
        self.assertEqual((report["camera_id"], report["severity"], report["radar_tracks"], report["profile"]), ("cam-gate", "high", 1, "daylight"))
        self.assertIn("radar track(s) agree", " ".join(report["reasons"]))

    def test_the_cooldown_stops_it_from_telling_the_same_thing_every_few_seconds(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100)] + [frame(100, moved=400) if index % 2 else frame(100) for index in range(1, 14)]
        now = [0.0]
        watcher = Watcher(server, confirm_frames=1, cooldown_s=60.0, clock=lambda: now[0])
        for _ in range(14):
            watcher.run_once()
            now[0] += 3
        self.assertEqual(len(server.told), 1)

    def test_nothing_is_looked_at_while_the_system_is_disarmed_and_a_light_switching_on_is_not_movement(self):
        disarmed = Server(mode="disarmed")
        self.assertEqual(Watcher(disarmed).run_once(), [])
        self.assertEqual(disarmed.frames["cam-gate"], [])   # no frame was even asked for
        lit = Server(tracks=2)
        lit.frames["cam-gate"] = [frame(20), frame(200), frame(20), frame(200)]
        watcher = Watcher(lit, confirm_frames=1, cooldown_s=0.0)
        for _ in range(4):
            watcher.run_once()
        self.assertEqual(lit.told, [])
        self.assertEqual(changed_ratio(frame(20), frame(200)), 0.0, "the whole picture changing by the same amount is a light, not movement")
        # a change of the light with a real movement in it: only the movement counts
        self.assertEqual(changed_ratio(frame(100), frame(160, moved=230, to=255)), 230 / FRAME_BYTES)

    def test_the_radar_and_the_light_that_count_are_those_of_the_nodes_that_cover_the_camera(self):
        server = Server(tracks=0, lux=200.0, cameras=("cam-a",))
        base = server.context
        server.context = lambda: {**base(), "nodes": [{"id": "north", "online": True, "targets": 0, "lux": 200.0}, {"id": "south", "online": True, "targets": 3, "lux": 5.0}],
                                  "cameras": [{"id": "cam-a", "nodes": ["north"]}]}
        server.frames["cam-a"] = [frame(100), frame(100, moved=230)]
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual([(item["radar_tracks"], item["profile"]) for item in server.told], [(0, "daylight")], "the 3 targets of the other side of the house are not this camera's")

    def test_a_camera_that_names_no_nodes_counts_no_node_at_all(self):
        # every node of the house is online with targets, and the light sensor says it is dark: none of it is evidence about a camera the site design did not connect to a node
        for entry in ({"id": "cam-a"}, {"id": "cam-a", "nodes": []}, {"id": "cam-a", "nodes": "radar"}, {"id": "cam-a", "nodes": [None, ""]}):
            server = Server(tracks=5, lux=1.0, cameras=("cam-a",), declare=False)
            base = server.context
            server.context = lambda base=base, entry=entry: {**base(), "cameras": [entry]}
            server.frames["cam-a"] = [frame(100), frame(100, moved=230)]
            watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
            watcher.run_once()
            watcher.run_once()
            self.assertEqual([(item["radar_tracks"], item["profile"]) for item in server.told], [(0, "daylight")], entry)

    def test_a_camera_with_no_nodes_says_why_in_what_it_tells_and_in_the_log_once(self):
        import contextlib
        import io
        server = Server(tracks=5, lux=200.0, cameras=("cam-a",), declare=False)
        server.frames["cam-a"] = [frame(100), frame(100, moved=230), frame(100), frame(100, moved=230)]
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        captured = io.StringIO()
        with contextlib.redirect_stderr(captured):
            for _ in range(4):
                watcher.run_once()
        self.assertTrue(server.told)
        self.assertTrue(all("lists no nodes for this camera" in " ".join(item["reasons"]) for item in server.told))
        self.assertEqual(captured.getvalue().count("lists no nodes"), 1, "said once, not on every pass")
        self.assertIn("cam-a", captured.getvalue())

    def test_strong_movement_is_high_only_when_the_radar_that_agrees_is_one_the_camera_names(self):
        for declare, severity, tracks in ((True, "high", 1), (False, "review", 0)):
            server = Server(tracks=1, lux=200.0, cameras=("cam-a",), declare=declare)
            server.frames["cam-a"] = [frame(100), frame(100, moved=400)]
            watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
            watcher.run_once()
            watcher.run_once()
            self.assertEqual([(item["severity"], item["radar_tracks"]) for item in server.told], [(severity, tracks)], declare)

    def test_a_camera_that_does_not_answer_is_skipped_and_the_others_go_on(self):
        server = Server(tracks=1, lux=200.0, cameras=("cam-a", "cam-b"))
        server.failing = {"cam-a"}
        server.frames["cam-b"] = [frame(100), frame(100, moved=400)]
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual([item["camera_id"] for item in server.told], ["cam-b"])

    def test_an_observation_the_server_never_got_does_not_silence_the_camera(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400), frame(100), frame(100, moved=400)]
        refuse = [True]
        original = server.observe

        def observe(report):
            if refuse[0]:
                refuse[0] = False
                raise ServerError(0, "unreachable")
            return original(report)
        server.observe = observe
        clock = iter(range(0, 1000, 5))
        watcher = Watcher(server, confirm_frames=1, cooldown_s=60.0, clock=lambda: next(clock))
        for _ in range(4):
            watcher.run_once()
        self.assertEqual(len(server.told), 1, "the second movement is told at once: the first never arrived, so there is no cooldown to wait for")

    def test_a_camera_that_fails_keeps_its_cooldown_and_odd_data_does_not_end_the_pass(self):
        server = Server(tracks=1, lux=200.0, cameras=("cam-a", "cam-b"))
        server.frames["cam-a"] = [frame(100), frame(100, moved=400)]
        server.frames["cam-b"] = [frame(100), frame(100, moved=400)]
        base = server.context
        server.context = lambda: {**base(), "nodes": [{"id": "radar", "online": True, "targets": [{}, {}]}, "not a node", {"id": "x", "online": True, "targets": "many"}]}
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual(sorted(item["camera_id"] for item in server.told), ["cam-a", "cam-b"])
        self.assertEqual(server.told[0]["radar_tracks"], 2, "a list of targets counts its members")
        self.assertEqual(watcher.camera_count, 2)

    def test_the_server_address_is_checked_and_the_pass_is_spaced_for_many_cameras(self):
        from armor_server_ai.service import check_server_url, min_interval_s
        self.assertEqual(check_server_url("http://127.0.0.1:18080"), "http://127.0.0.1:18080")
        self.assertEqual(check_server_url("https://armor.example:18080"), "https://armor.example:18080")
        for bad in ("http://192.168.0.180:18080", "file:///etc/passwd", "ftp://127.0.0.1"):
            with self.assertRaises(SystemExit):
                check_server_url(bad)
        self.assertGreater(min_interval_s(60), 3.0)
        self.assertLess(min_interval_s(5), 3.0)

    def test_the_first_frame_after_being_armed_has_nothing_old_to_be_compared_with(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100, moved=400)]
        self.assertIsNone(look(CameraState(), "cam-gate", server.frames["cam-gate"][0], 0.0, 1, 200.0, 1, 0.0))
        with self.assertRaises(ValueError):
            Watcher(server, confirm_frames=0)

    def test_the_status_counts_the_passes_the_observations_and_the_cameras_with_a_problem(self):
        server = Server(tracks=1, lux=200.0, cameras=("cam-gate", "cam-yard"))
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400)]
        server.failing.add("cam-yard")
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        self.assertEqual(watcher.status()["armed"], None)
        watcher.run_once()
        watcher.run_once()
        status = watcher.status()
        self.assertEqual((status["passes"], status["armed"], status["cameras"], status["observations_sent"], status["observations_failed"]), (2, True, 2, 1, 0))
        self.assertEqual(status["cameras_with_problem"], {"cam-yard": "no picture (camera_not_answering)"})
        disarmed = Server(mode="disarmed")
        quiet = Watcher(disarmed)
        quiet.run_once()
        self.assertFalse(quiet.status()["armed"])

    def test_an_observation_that_could_not_be_told_is_counted(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400)]

        def refuse(report):
            raise ServerError(503, "busy")
        server.observe = refuse
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual((watcher.status()["observations_sent"], watcher.status()["observations_failed"]), (0, 1))

    def test_a_camera_that_is_refused_for_asking_too_often_is_skipped_and_asked_again(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400)]
        refuse = [True]
        original = server.frame

        def limited(camera_id):
            if refuse[0]:
                refuse[0] = False
                raise ServerError(429, "rate_limited")
            return original(camera_id)
        server.frame = limited
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        for _ in range(3):
            watcher.run_once()
        self.assertEqual(len(server.told), 1, "the refused pass is skipped and the next two frames are compared as usual")
        self.assertEqual(watcher.status()["cameras_with_problem"], {})

    def test_what_is_told_has_the_fields_and_limits_the_server_accepts(self):
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100), frame(100, moved=400)]
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        watcher.run_once()
        watcher.run_once()
        report = server.told[0]
        self.assertEqual(set(report) - {"answer"}, {"camera_id", "severity", "reasons", "profile", "motion", "regions", "radar_tracks"})
        self.assertRegex(report["camera_id"], r"^[A-Za-z0-9._-]{3,80}$")
        self.assertIn(report["severity"], ("review", "high"))
        self.assertLessEqual(len(report["reasons"]), 5)
        self.assertTrue(all(isinstance(reason, str) and len(reason) <= 200 for reason in report["reasons"]))
        self.assertIn(report["profile"], ("daylight", "low-light"))
        self.assertTrue(0.0 <= report["motion"] <= 1.0)
        self.assertTrue(isinstance(report["radar_tracks"], int) and 0 <= report["radar_tracks"] <= 1000)

    def test_the_ignore_mask_of_a_camera_is_made_once_and_again_only_when_its_zones_change(self):
        from unittest import mock
        server = Server(tracks=1, lux=200.0)
        zones = [{"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}]
        base = server.context
        server.context = lambda: {**base(), "cameras": [{"id": "cam-gate", "nodes": ["radar"], "ignore": zones}]}
        server.frames["cam-gate"] = [frame(100)] * 4
        watcher = Watcher(server, confirm_frames=1, cooldown_s=0.0)
        with mock.patch("armor_server_ai.service.mask_from_zones", wraps=__import__("armor_server_ai.motion", fromlist=["x"]).mask_from_zones) as made:
            for _ in range(3):
                watcher.run_once()
            self.assertEqual(made.call_count, 1)
            zones[:] = [{"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}]
            watcher.run_once()
            self.assertEqual(made.call_count, 2)

    def test_the_status_file_is_written_whole_and_has_no_secret_or_picture(self):
        import json
        import tempfile
        from pathlib import Path
        server = Server(tracks=1, lux=200.0)
        server.frames["cam-gate"] = [frame(100)]
        watcher = Watcher(server)
        watcher.run_once()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "status.json"
            write_status(path, watcher, "", now=lambda: 0.0)
            body = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((body["passes"], body["server_problem"], body["updated"]), (1, None, "1970-01-01T00:00:00Z"))
            write_status(path, watcher, "502 server_down", now=lambda: 60.0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["server_problem"], "502 server_down")
            self.assertEqual([item.name for item in Path(folder).iterdir()], ["status.json"])   # no half-written neighbour left behind


if __name__ == "__main__":
    unittest.main()
