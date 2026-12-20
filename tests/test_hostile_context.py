# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""A context with a figure that no node could have measured: it counts as nothing, and it does not stop the cameras from being watched."""
import _paths  # noqa: F401
import json
import unittest

from armor_server_ai.motion import FRAME_BYTES
from armor_server_ai.service import Watcher


def frame(moved: int = 0) -> bytes:
    data = bytearray([100]) * FRAME_BYTES
    data[:moved] = b"\xff" * moved
    return bytes(data)


class Server:
    def __init__(self, targets, lux):
        # through JSON, as the service receives it: 1e999 arrives as infinity and a long run of digits as a huge integer
        self.body = f'{{"mode":"armed","cameras":[{{"id":"a","nodes":["odd"]}},{{"id":"b","nodes":["radar"]}}],"nodes":[{{"id":"odd","online":true,"targets":{targets},"lux":{lux}}},{{"id":"radar","online":true,"targets":1,"lux":200}}]}}'
        self.frames = {"a": [frame(), frame(400)], "b": [frame(), frame(400)]}
        self.told = []

    def context(self):
        return json.loads(self.body)

    def frame(self, camera_id):
        return self.frames[camera_id].pop(0)

    def observe(self, report):
        self.told.append(report)
        return {"raised": True}


class HostileFigureTests(unittest.TestCase):
    def watch(self, targets, lux):
        server = Server(targets, lux)
        watcher = Watcher(server, confirm_frames=1)
        watcher.run_once()
        watcher.run_once()
        self.assertEqual(watcher.status()["cameras_with_problem"], {})
        return {report["camera_id"]: report for report in server.told}

    def test_targets_that_are_not_a_finite_number_count_as_none(self):
        for targets in ("1e999", "-1e999", "NaN"):
            with self.subTest(targets=targets):
                told = self.watch(targets, "200")
                self.assertEqual((told["a"]["radar_tracks"], told["b"]["radar_tracks"]), (0, 1))

    def test_light_that_is_not_a_finite_number_leaves_the_picture_to_say_how_light_it_is(self):
        for lux in ("1e999", "NaN", "1" + "0" * 400, "true"):
            with self.subTest(lux=lux[:12]):
                told = self.watch("1", lux)
                self.assertEqual(sorted(told), ["a", "b"])
                self.assertEqual(told["a"]["profile"], "daylight")


if __name__ == "__main__":
    unittest.main()
