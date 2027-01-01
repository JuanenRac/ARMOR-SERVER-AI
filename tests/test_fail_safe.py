# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""Failing towards what is safe: when the model, the server or a picture fails, the answer is the cautious one and nothing is ever done.

The service may only recommend: it reports what it saw and the server decides. These tests hold that when something breaks (a garbled context, a camera that does not answer,
a policy that is fed nonsense, an engine directory that cannot be trusted, a server that refuses the report) the outcome is "nothing reported" or "refused", never a
relaxed rule, a guessed success or an action, and that every option that changes behaviour is off until it is asked for. Random inputs use a fixed seed."""
import _paths  # noqa: F401
import dataclasses
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from armor_server_ai import EngineRegistryError, discover_engines, service
from armor_server_ai.motion import FRAME_BYTES
from armor_server_ai.policy import SEVERITIES, Decision, VisualObservation, decide
from armor_server_ai.service import HttpServer, ServerError, Watcher


def grey(value: int, moved: int = 0) -> bytes:
    data = bytearray([value]) * FRAME_BYTES
    for index in range(moved):
        data[index] = 255
    return bytes(data)


class Scripted:
    """A server whose every answer is scripted, and that keeps what it was asked."""

    def __init__(self, context=None, frames=None, observe_error: ServerError | None = None) -> None:
        self._context = context
        self.frames: list = list(frames or [])
        self.observe_error = observe_error
        self.told: list[dict] = []
        self.asked_for_frames = 0

    def context(self):
        if isinstance(self._context, Exception):
            raise self._context
        return self._context

    def frame(self, camera_id):
        self.asked_for_frames += 1
        item = self.frames.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def observe(self, report):
        if self.observe_error is not None:
            raise self.observe_error
        self.told.append(report)
        return {"raised": True}


def armed_context(**extra):
    return {"mode": "armed", "nodes": [{"id": "radar", "online": True, "targets": 1}], "cameras": [{"id": "cam", "nodes": ["radar"]}], **extra}


def watcher_with(server, **kw):
    clock = iter(range(0, 100000, 5))
    return Watcher(server, confirm_frames=1, cooldown_s=0.0, clock=lambda: next(clock), **kw)


class PolicyFailsSafe(unittest.TestCase):
    def test_the_decision_can_never_authorise_an_action(self):
        self.assertEqual([field.name for field in dataclasses.fields(Decision)], ["severity", "reasons", "authorizes_action"])
        self.assertIs(Decision("high").authorizes_action, False)
        rng = random.Random(4401)
        for _ in range(300):
            observation = VisualObservation(rng.choice(["person", "motion", "animal", "vehicle", "unknown"]), rng.random(), rng.random() * 500, rng.choice(["daylight", "low-light"]), "cam", rng.random() * 20)
            decision = decide(observation, rng.randint(0, 4))
            self.assertIn(decision.severity, SEVERITIES)
            self.assertIs(decision.authorizes_action, False)

    def test_an_observation_that_makes_no_sense_is_refused_never_judged(self):
        broken = [
            VisualObservation("person", float("nan"), 10.0), VisualObservation("person", float("inf"), 10.0), VisualObservation("person", 0.99, float("nan")),
            VisualObservation("person", 0.99, -1.0), VisualObservation("person", 1.5, 10.0), VisualObservation("person", -0.1, 10.0), VisualObservation("person", 0.99, 10.0, age_s=-1.0),
            VisualObservation("person", True, 10.0), VisualObservation("person", "0.99", 10.0), VisualObservation("person", 0.99, None),  # type: ignore[arg-type]
            VisualObservation("weapon", 0.99, 10.0), VisualObservation("person", 0.99, 10.0, profile="twilight"),
        ]
        for observation in broken:
            with self.subTest(observation=observation), self.assertRaises(ValueError):
                decide(observation, 3)
        for tracks in (-1, True, 1.5, "1", None):
            with self.subTest(tracks=tracks), self.assertRaises(ValueError):
                decide(VisualObservation("person", 0.99, 10.0), tracks)  # type: ignore[arg-type]

    def test_a_stale_detection_never_raises_an_alert_even_when_everything_else_is_certain(self):
        decision = decide(VisualObservation("person", 1.0, 10.0, age_s=60.0), 5)
        self.assertEqual(decision.severity, "ignore")

    def test_a_low_confidence_never_becomes_high_by_a_radar_track_alone(self):
        for confidence in (0.0, 0.1, 0.3, 0.79):
            self.assertNotEqual(decide(VisualObservation("person", confidence, 10.0), 9).severity, "high")
            self.assertNotEqual(decide(VisualObservation("motion", confidence, 10.0), 9).severity, "high")


class ServiceFailsSafe(unittest.TestCase):
    def test_a_server_that_does_not_answer_the_context_reports_nothing(self):
        server = Scripted(ServerError(0, "unreachable"))
        watcher = watcher_with(server)
        with self.assertRaises(ServerError):
            watcher.run_once()
        self.assertEqual((server.told, server.asked_for_frames, watcher.passes, watcher.sent), ([], 0, 0, 0))

    def test_a_context_that_is_not_an_object_is_refused_and_nothing_is_reported(self):
        for context in (None, [], "armed", 7, [{"mode": "armed"}]):
            with self.subTest(context=context):
                server = Scripted(context)
                with self.assertRaises(ServerError) as caught:
                    watcher_with(server).run_once()
                self.assertEqual(caught.exception.code, "bad_context")
                self.assertEqual((server.told, server.asked_for_frames), ([], 0))

    def test_anything_but_exactly_armed_is_taken_as_not_armed_and_looks_at_nothing(self):
        for mode in (None, "", "ARMED", "Armed", "arming", "disarmed", "armed ", 1, True, ["armed"], {"mode": "armed"}):
            with self.subTest(mode=mode):
                server = Scripted({"mode": mode, "cameras": [{"id": "cam", "nodes": ["radar"]}], "nodes": []})
                watcher = watcher_with(server)
                self.assertEqual(watcher.run_once(), [])
                self.assertEqual((server.asked_for_frames, server.told, watcher.armed), (0, [], False))

    def test_a_context_with_no_mode_at_all_is_not_armed(self):
        server = Scripted({"cameras": [{"id": "cam"}]})
        self.assertEqual(watcher_with(server).run_once(), [])
        self.assertEqual(server.asked_for_frames, 0)

    def test_odd_lists_in_the_context_are_no_cameras_and_no_nodes(self):
        for cameras, nodes in (("cam", "radar"), (None, None), ({"id": "cam"}, {"id": "radar"}), ([1, None, "x", {"id": 7}, {"name": "no id"}], [3, "n", None])):
            with self.subTest(cameras=cameras):
                server = Scripted({"mode": "armed", "cameras": cameras, "nodes": nodes})
                self.assertEqual(watcher_with(server).run_once(), [])
                self.assertEqual((server.asked_for_frames, server.told), (0, []))

    def test_a_camera_that_does_not_answer_is_not_a_movement(self):
        server = Scripted(armed_context(), [ServerError(502, "camera_not_answering"), ServerError(0, "unreachable")])
        watcher = watcher_with(server)
        self.assertEqual(watcher.run_once(), [])
        self.assertEqual(watcher.run_once(), [])
        self.assertEqual((server.told, watcher.sent, watcher.failed), ([], 0, 0))
        self.assertEqual(watcher.status()["cameras_with_problem"], {"cam": "no picture (unreachable)"})

    def test_a_picture_of_the_wrong_size_is_not_judged(self):
        for size in (0, 1, FRAME_BYTES - 1, FRAME_BYTES + 1, FRAME_BYTES * 2):
            with self.subTest(size=size):
                server = Scripted(armed_context(), [b"\xff" * size])
                self.assertEqual(watcher_with(server).run_once(), [])
                self.assertEqual(server.told, [])

    def test_a_camera_that_fails_in_the_middle_forgets_its_old_picture_so_the_gap_is_not_a_movement(self):
        # the picture before the gap and the one after it are very different: comparing them would be a false movement
        server = Scripted(armed_context(), [grey(100), ServerError(502, "camera_not_answering"), grey(100, moved=900), grey(100, moved=900)])
        watcher = watcher_with(server)
        outcomes = [watcher.run_once() for _ in range(3)]
        self.assertEqual(outcomes[:3], [[], [], []])
        self.assertEqual(server.told, [])

    def test_the_refusal_of_the_report_is_not_counted_as_told_and_nothing_is_assumed(self):
        for error in (ServerError(403, "forbidden"), ServerError(0, "unreachable"), ServerError(500, "http_error"), ServerError(0, "redirected")):
            with self.subTest(error=str(error)):
                server = Scripted(armed_context(), [grey(100), grey(100, moved=900)], observe_error=error)
                watcher = watcher_with(server)
                self.assertEqual(watcher.run_once(), [])
                self.assertEqual(watcher.run_once(), [])
                self.assertEqual((watcher.sent, watcher.failed, server.told), (0, 1, []))

    def test_a_report_the_server_never_took_does_not_silence_the_camera(self):
        server = Scripted(armed_context(), [grey(100), grey(100, moved=900), grey(100)], observe_error=ServerError(0, "unreachable"))
        watcher = Watcher(server, confirm_frames=1, cooldown_s=3600.0, clock=iter(range(0, 100000, 5)).__next__)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual(watcher.failed, 1)
        server.observe_error = None
        self.assertEqual(len(watcher.run_once()), 1, "the first report never arrived, so the cooldown it did not earn must not hold the next one back")

    def test_a_camera_the_judging_cannot_make_sense_of_does_not_blind_the_others(self):
        context = {"mode": "armed", "nodes": [], "cameras": [{"id": "bad", "nodes": ["x"], "ignore": "not-a-list", "pose": 7}, {"id": "good", "nodes": ["radar"]}]}
        class PerCamera(Scripted):
            def frame(self, camera_id):
                self.asked_for_frames += 1
                return grey(100, moved=900) if camera_id == "good" and self.asked_for_frames > 2 else grey(100)

        server = PerCamera(context)
        watcher = watcher_with(server)
        self.assertEqual(watcher.run_once(), [])
        self.assertEqual([item["camera_id"] for item in watcher.run_once()], ["good"])

    def test_the_options_that_change_behaviour_are_off_unless_the_server_says_exactly_true(self):
        for value in (False, None, 1, "true", "yes", 0, [], {}):
            with self.subTest(value=value):
                watcher = watcher_with(Scripted({"mode": "disarmed"}), learner_factory=mock.Mock(side_effect=AssertionError("the study must not start")))
                watcher._server = Scripted({"mode": "disarmed", "options": {"spatial": value, "learn": value}})
                watcher.run_once()
                self.assertIs(watcher._spatial, False)
                self.assertIsNone(watcher._learner)

    def test_a_server_without_options_leaves_the_defaults_off(self):
        watcher = watcher_with(Scripted({"mode": "disarmed"}))
        watcher.run_once()
        self.assertEqual((watcher._spatial, watcher._learner, watcher._options_told), (False, None, False))

    def test_a_proposal_the_server_cannot_take_is_dropped_not_raised_and_not_remembered(self):
        class Refusing:
            def propose_ignore(self, camera_id, zones):
                raise ServerError(404, "not_found")

        class Learner:
            def report(self):
                return {"cam": {"proposal": [{"x": 0, "y": 0, "w": 0.1, "h": 0.1}]}}

        watcher = watcher_with(Refusing())
        watcher._options_told = True
        watcher._propose(Learner())
        self.assertEqual(watcher._proposed, {})

    def test_the_study_of_the_pictures_survives_cameras_that_fail(self):
        class Learner:
            fed = 0
            saved = 0

            def feed(self, camera_id, cells):
                Learner.fed += 1

            def save(self):
                Learner.saved += 1

            def report(self):
                return {}

        server = Scripted({"mode": "disarmed", "cameras": [{"id": "a"}, {"id": "b"}, {"id": 9}]}, [ServerError(502, "camera_not_answering"), b"short"])
        watcher = watcher_with(server, learner=Learner())  # type: ignore[arg-type]
        self.assertEqual(watcher.run_once(), [])
        self.assertEqual((Learner.fed, server.told), (0, []))

    def test_going_back_to_armed_starts_from_no_picture(self):
        server = Scripted(armed_context(), [grey(100), grey(100, moved=900)])
        watcher = watcher_with(server)
        watcher.run_once()
        server._context = {"mode": "disarmed"}
        watcher.run_once()
        server._context = armed_context()
        self.assertEqual(watcher.run_once(), [], "the first picture after being armed has nothing to be compared with")


class TheServiceCannotActuate(unittest.TestCase):
    def test_the_service_asks_for_three_routes_and_the_optional_proposal_and_nothing_else(self):
        calls: list[tuple[str, str]] = []

        def fake(self, method, path, body=None, limit=0):
            calls.append((method, path))
            return b"{}" if path != "/api/v1/ai/cameras/cam/frame" else b""

        with mock.patch.object(HttpServer, "_call", fake):
            server = HttpServer("http://127.0.0.1:1", "t" * 32)
            server.context()
            server.frame("cam")
            server.observe({})
            server.propose_ignore("cam", [])
        self.assertEqual(calls, [("GET", "/api/v1/ai/context"), ("GET", "/api/v1/ai/cameras/cam/frame"), ("POST", "/api/v1/ai/observations"), ("POST", "/api/v1/ai/ignore-proposals")])
        public = sorted(name for name in dir(HttpServer) if not name.startswith("_"))
        self.assertEqual(public, ["context", "frame", "observe", "propose_ignore"], "a new public call would be a new thing the service can ask the server to do")

    def test_a_camera_name_cannot_steer_the_request_to_another_route(self):
        seen: list[str] = []

        def fake(self, method, path, body=None, limit=0):
            seen.append(path)
            return b""

        with mock.patch.object(HttpServer, "_call", fake):
            HttpServer("http://127.0.0.1:1", "t" * 32).frame("../../admin/arm?x=1#")
        self.assertEqual(seen, ["/api/v1/ai/cameras/..%2F..%2Fadmin%2Farm%3Fx%3D1%23/frame"])

    def test_everything_that_changes_behaviour_is_off_without_the_environment(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(service._learner_from_environment())
        for value in ("0", "no", "false", "off", "", "2", "maybe"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"ARMOR_AI_LEARN": value}, clear=True):
                self.assertIsNone(service._learner_from_environment())
        self.assertIs(Watcher(Scripted()).__dict__["_spatial"], False)
        self.assertIsNone(Watcher(Scripted()).__dict__["_learner"])

    def test_a_service_without_a_good_token_or_with_a_remote_clear_text_server_does_not_start(self):
        with mock.patch.dict(os.environ, {"ARMOR_AI_TOKEN": "short"}, clear=True), self.assertRaises(SystemExit):
            service.main(["--once"])
        for url in ("http://example.com", "http://10.0.0.5:18080", "ftp://127.0.0.1", "file:///etc/passwd", "https://", ""):
            with self.subTest(url=url), self.assertRaises(SystemExit):
                service.check_server_url(url)

    def test_the_service_that_cannot_ask_the_server_says_so_and_exits_without_reporting(self):
        with mock.patch.dict(os.environ, {"ARMOR_AI_TOKEN": "t" * 32}, clear=True), mock.patch.object(HttpServer, "_call", side_effect=ServerError(0, "unreachable")):
            with self.assertRaises(SystemExit) as caught:
                service.main(["--once"])
        self.assertIn("unreachable", str(caught.exception))


class EngineDirectoryFailsSafe(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "daylight.engine").write_bytes(b"day")
        (self.root / "low_light.engine").write_bytes(b"night")

    def test_a_directory_that_cannot_be_trusted_is_refused_not_loaded_as_unverified(self):
        manifest = self.root / "engines.json"
        rng = random.Random(4402)
        garbage = [b"", b"{", b"[]", b"null", b"\xff\xfe", b'{"daylight": 1}', b'{"daylight": "x", "low_light": "y"}', b'{"daylight": "' + b"A" * 64 + b'", "low_light": "' + b"0" * 64 + b'"}',
                   b'{"daylight": "' + b"0" * 64 + b'"}', b'{"daylight": "' + b"0" * 64 + b'", "low_light": "' + b"0" * 64 + b'", "extra": "' + b"0" * 64 + b'"}']
        garbage += [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 60))) for _ in range(40)]
        for content in garbage:
            with self.subTest(content=content[:30]):
                manifest.write_bytes(content)
                with self.assertRaises(EngineRegistryError):
                    discover_engines(self.root)
                with self.assertRaises(EngineRegistryError):
                    discover_engines(self.root, require_manifest=False)

    def test_an_engine_that_is_not_vouched_for_is_never_reported_as_verified(self):
        loaded = discover_engines(self.root, require_manifest=False)
        self.assertIs(loaded.verified, False)
        with self.assertRaises(EngineRegistryError):
            discover_engines(self.root)

    def test_an_engine_that_cannot_be_read_is_refused(self):
        (self.root / "engines.json").write_text(json.dumps({"daylight": "0" * 64, "low_light": "0" * 64}), encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")), self.assertRaises(EngineRegistryError):
            discover_engines(self.root)

    def test_a_path_that_is_a_file_or_missing_is_refused(self):
        with self.assertRaises(EngineRegistryError):
            discover_engines(self.root / "nope")
        with self.assertRaises(EngineRegistryError):
            discover_engines(self.root / "daylight.engine")


if __name__ == "__main__":
    unittest.main()
