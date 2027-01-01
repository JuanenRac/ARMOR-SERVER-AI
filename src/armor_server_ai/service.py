"""The observation service: it looks at the cameras the server has, notices movement, weighs it with the radar tracks and the light, and tells the server.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.

Every few seconds, while the system is armed (disarmed, it only waits and looks at nothing), it asks the server for the context - the mode, the radar nodes with their tracks
and light, the cameras - takes one tiny grey frame of each camera, and compares it with the previous one (motion.py). A movement counts only when it is seen in a few frames
in a row, it is not the whole picture changing (a light switched on) and the policy (policy.py) finds it worth a *review* - or *high* when it is strong and a radar track agrees.
Then it reports it (`POST /api/v1/ai/observations`) and the server raises the alarm - at most once until it is closed - so that the notifications, Telegram and Home Assistant
all work from what is already there. The service holds no camera address or password: the server takes the frames. It recommends; it cannot arm, disarm or change anything.

    python -m armor_server_ai.service            # runs for ever (what the unit does)
    python -m armor_server_ai.service --once     # one pass, printing what it saw, for a check by hand

Settings, from the environment: ARMOR_AI_TOKEN (required), ARMOR_AI_SERVER_URL (default http://127.0.0.1:18080), ARMOR_AI_INTERVAL_S (3),
ARMOR_AI_CONFIRM_FRAMES (2), ARMOR_AI_COOLDOWN_S (60), ARMOR_AI_BLIND_FRAMES (3; 0 off),
ARMOR_AI_RADAR_CONFIRMS (off: with 1, one strong change that a radar track agrees with is enough).
"""

from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from .calibration import ZoneLearner
from .motion import FLAT_DETAIL, FRAME_BYTES, SAME_VIEW_CORRELATION, detail, estimate_lux, mask_from_zones, motion_confidence, observe, similarity
from .motion_core import regions as motion_regions
from .spatial import matching_tracks
from .policy import VisualObservation, decide
from .profile import MAX_LUX, ProfileSelector

#: A change of more than this share of the picture is the light changing (a lamp, the sun, the camera's exposure), not something moving in it.
GLOBAL_CHANGE_RATIO = 0.60
#: Less than this share of the picture moving is not movement (the radar alone is not what this service reports: the radar nodes have their own alarms).
MIN_MOTION_RATIO = 0.01
#: A view that is no longer the one it was must have changed more than this share of its pixels (a noisy dim picture correlates badly with itself without changing).
BLIND_CHANGE_RATIO = 0.30
#: Passes in a row a camera must stay covered or turned before it is told (ARMOR_AI_BLIND_FRAMES; 0 turns the check off).
BLIND_FRAMES = 3
#: The most passes a camera that keeps not answering is left alone before it is asked again.
MAX_SKIP_PASSES = 9
#: Why a camera is told about when it no longer shows what it showed.
BLIND_REASON = "the view was lost: the camera may be covered, turned away or in the dark"


class ServerError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


#: What the server may send back, at most: the context (a house's nodes and cameras) and a reply to an observation; a frame is exactly FRAME_BYTES.
MAX_CONTEXT_BYTES = 1_000_000
MAX_REPLY_BYTES = 65_536
#: The most areas to ignore the server takes for one camera.
MAX_PROPOSED_AREAS = 16
#: The server lets this service ask for this many pictures a minute altogether.
FRAMES_PER_MINUTE = 200


def check_server_url(url: str) -> str:
    """The token travels in clear over plain http, so that is accepted only to this same machine; anything else must be https (and no file:// or ftp://)."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    local = host == "localhost"
    if not local:
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = False
    if parsed.scheme == "https" and host or (parsed.scheme == "http" and local):
        return url
    raise SystemExit("ARMOR_AI_SERVER_URL must be https://..., or http:// to this same machine (127.0.0.1 or localhost): the token must not cross a network in clear")


def min_interval_s(cameras: int) -> float:
    """A pass asks for one picture per camera: with more cameras than the server's limit allows every few seconds, the pass is spaced out so none is refused."""
    return cameras * 60.0 / FRAMES_PER_MINUTE


class Server(Protocol):
    def context(self) -> dict: ...
    def frame(self, camera_id: str) -> bytes: ...
    def observe(self, report: dict) -> dict: ...


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """The token travels in the request: an answer that sends it somewhere else is refused instead of followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001 - the signature of the standard library
        raise ServerError(0, "redirected")


_OPENER = urllib.request.build_opener(_NoRedirects())


class HttpServer:
    """The three things the service may ask of ARMOR-SERVER, with its own token."""

    def __init__(self, base_url: str, token: str, timeout_s: float = 15.0) -> None:
        self._base, self._token, self._timeout = base_url.rstrip("/"), token, timeout_s

    def _call(self, method: str, path: str, body: dict | None = None, limit: int = MAX_REPLY_BYTES) -> bytes:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self._base + path, data=data, method=method, headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json", **({"Content-Type": "application/json"} if data else {})})
        try:
            with _OPENER.open(request, timeout=self._timeout) as reply:   # noqa: S310 - the scheme is checked by check_server_url
                return reply.read(limit + 1)[:limit + 1]
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = str(json.loads(error.read()).get("error", ""))
            except (ValueError, AttributeError, OSError, http.client.HTTPException):   # a cut body: the status still says what happened
                pass
            raise ServerError(error.code, detail or "http_error") from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:   # HTTPException: cut or not HTTP
            raise ServerError(0, "unreachable") from error

    def _json(self, method: str, path: str, body: dict | None = None, limit: int = MAX_REPLY_BYTES) -> dict:
        """The answer as JSON; a page of a proxy or a cut body is a failure of the server like any other, not a crash."""
        try:
            return json.loads(self._call(method, path, body, limit))
        except (ValueError, RecursionError) as error:
            raise ServerError(0, "bad_reply") from error

    def context(self) -> dict:
        return self._json("GET", "/api/v1/ai/context", limit=MAX_CONTEXT_BYTES)

    def frame(self, camera_id: str) -> bytes:
        return self._call("GET", f"/api/v1/ai/cameras/{urllib.parse.quote(camera_id, safe='')}/frame", limit=FRAME_BYTES)

    def observe(self, report: dict) -> dict:
        return self._json("POST", "/api/v1/ai/observations", report)

    def propose_ignore(self, camera_id: str, zones: list[dict]) -> dict:
        """Tells the server the parts of a camera's picture that are always busy, as areas to ignore that an administrator may accept (only kept while the server's setting ai.learn is on)."""
        return self._json("POST", "/api/v1/ai/ignore-proposals", {"camera_id": camera_id, "zones": zones})


#: Why a camera with no `nodes` in the site design has no radar track counted for it (it is also in the reasons of what is told to the server).
NO_NODES_REASON = "radar and light sensors not counted: the site design lists no nodes for this camera"


@dataclass
class CameraState:
    """What is remembered about one camera between passes."""

    selector: ProfileSelector = field(default_factory=ProfileSelector)
    previous: bytes | None = None
    streak: int = 0
    last_report_s: float | None = None
    last_severity: str = ""                # of the last report: a graver one does not wait for the cooldown
    profile: str = ""
    reference: bytes | None = None         # the last picture that still showed the usual view; kept while the camera does not answer
    lost: bytes | None = None              # what the camera showed before it was told as covered or turned, while it has not come back
    blind_streak: int = 0


@dataclass(frozen=True)
class Sighting:
    camera_id: str
    severity: str
    reasons: tuple[str, ...]
    profile: str
    motion: float
    radar_tracks: int
    #: Where the picture moved, as rectangles {x, y, w, h} in fractions of the picture, the largest first (the schema allows 16); empty when the grid did not place it.
    regions: tuple = ()
    #: When the camera was last told about, before this sighting: given back if the server never got it, so a hiccup does not silence the camera for a whole cooldown.
    previous_report_s: float | None = None
    previous_severity: str = ""


def _count(value: object) -> int:
    """Radar targets of a node: a number, or the list of them; anything else (infinity and not-a-number included) is none."""
    if isinstance(value, bool) or isinstance(value, float) and not math.isfinite(value):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    return len(value) if isinstance(value, list) else 0


def _lux(value: object) -> float | None:
    """The light a node measured, or None when it is not a light level: a figure that cannot be is left out, so the picture says how light it is."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_LUX:
        return None
    return float(value)


def look(state: CameraState, camera_id: str, frame: bytes, now_s: float, radar_tracks: int, node_lux: float | None, confirm_frames: int, cooldown_s: float, ignore: bytes | None = None,
         radar_match: Callable[[list], int] | None = None, radar_confirms: bool = False) -> Sighting | None:
    """Weigh one frame of a camera against the one before; a Sighting when a movement is worth telling the server, else None."""
    previous, state.previous = state.previous, frame
    lux = node_lux if node_lux is not None else estimate_lux(frame)
    profile = state.profile = state.selector.update(lux, now_s)
    if previous is None:
        return None
    movement = observe(previous, frame, mask=ignore)
    ratio = movement.ratio
    if ratio > GLOBAL_CHANGE_RATIO:   # the light changed, not what is in front of the camera
        state.streak = 0
        return None
    if ratio < MIN_MOTION_RATIO:
        state.streak = 0
        return None
    confidence = motion_confidence(ratio)
    regions = motion_regions(movement.extents)
    if radar_match is not None:   # the spatial correlation (off by default): only the tracks that fall where the camera saw the movement count
        radar_tracks = radar_match(regions)
    decision = decide(VisualObservation(label="motion", confidence=confidence, lux=lux, profile=profile, camera_id=camera_id), radar_tracks)
    if decision.severity == "ignore":
        state.streak = 0
        return None
    state.streak += 1
    if state.streak < (1 if radar_confirms and decision.severity == "high" else confirm_frames):
        return None
    graver = decision.severity == "high" and state.last_severity == "review"
    if state.last_report_s is not None and now_s - state.last_report_s < cooldown_s and not graver:
        return None
    before, state.last_report_s = state.last_report_s, now_s
    before_severity, state.last_severity = state.last_severity, decision.severity
    return Sighting(camera_id, decision.severity, decision.reasons, profile, round(confidence, 3), radar_tracks, tuple(regions), before, before_severity)


def view_lost(state: CameraState, frame: bytes, frames: int, ignore: bytes | None = None) -> bool:
    """True once when a camera has stopped showing what it showed for `frames` passes in a row: no detail left (covered, dark) or a different view (turned, moved). A lamp switched
    on or off keeps the shapes, so it is not this. `state.lost` keeps the old view until it comes back."""
    if frames <= 0:
        return False
    if state.reference is None:
        state.reference = frame
        return False
    flat = detail(frame, ignore) < FLAT_DETAIL
    if state.lost is not None and not flat and similarity(state.lost, frame, ignore) >= SAME_VIEW_CORRELATION:
        state.lost = None
    usual = state.reference
    suspicious = detail(usual, ignore) >= FLAT_DETAIL and (flat or (observe(usual, frame, mask=ignore).ratio > BLIND_CHANGE_RATIO and similarity(usual, frame, ignore) < SAME_VIEW_CORRELATION))
    if not suspicious:
        state.reference, state.blind_streak = frame, 0
        return False
    state.blind_streak += 1
    if state.blind_streak < frames:
        return False
    state.lost, state.reference, state.blind_streak = usual, frame, 0
    return True


class Watcher:
    """One pass at a time, so a test (or `--once`) can drive it."""

    def __init__(self, server: Server, confirm_frames: int = 2, cooldown_s: float = 60.0, clock: Callable[[], float] = time.monotonic, spatial: bool = False,
                 learner: ZoneLearner | None = None, learner_factory: Callable[[], ZoneLearner] | None = None, blind_frames: int = BLIND_FRAMES, radar_confirms: bool = False) -> None:
        self._blind_frames, self._radar_confirms = blind_frames, radar_confirms
        self._failures: dict[str, tuple[int, int]] = {}   # per camera that does not answer: (failures in a row, passes still to leave it alone)
        if confirm_frames < 1:
            raise ValueError("confirm_frames must be at least 1")
        self._server, self._confirm, self._cooldown, self._clock = server, confirm_frames, cooldown_s, clock
        self._learner = learner                  # learns the busy parts of the pictures while the system is disarmed (calibration.py); None unless asked for
        self._learn_previous: dict[str, bytes] = {}
        self._learner_factory = learner_factory   # makes the learner when the server's setting ai.learn is on (None: only the learner given, if any)
        self._options_told = False                # whether the server said its options in the context (an older server does not: the environment then decides)
        self._proposed: dict[str, str] = {}       # per camera: the proposal last told to the server, so it is told again only when it changes
        self._spatial = spatial   # judge where each radar track falls in the picture (see spatial.py); off unless asked for
        self._cameras: dict[str, CameraState] = {}
        self._masks: dict[str, tuple[str, bytes | None]] = {}   # per camera: the zones as they were last seen and the mask made from them
        self._problems: dict[str, str] = {}   # what was last said about each camera, so it is said again only when it changes
        self.camera_count = 0
        self._undeclared: dict[str, bool] = {}   # per camera: whether it was last said that it names no nodes
        self.passes = 0                          # passes that reached the server and read what it answered
        self.sent = 0                            # observations the server took
        self.failed = 0                          # observations that could not be told
        self.armed: bool | None = None           # what the server said in the last pass (None before the first)

    def status(self) -> dict:
        """What the service can say about itself, for an operator or a monitor: no picture, no address, no secret."""
        body = {"passes": self.passes, "armed": self.armed, "cameras": self.camera_count, "observations_sent": self.sent, "observations_failed": self.failed,
                "cameras_with_problem": {camera_id: problem for camera_id, problem in sorted(self._problems.items()) if problem}}
        if self._learner is not None:
            body["learning"] = self._learner.report()   # counters and the proposed areas to ignore; nothing is applied until the person accepts them in the site design
        return body

    def _follow_options(self, context: dict) -> None:
        """The two options of the server (both off by default) decide, when it tells them: where each radar track falls in the picture, and the study of the pictures. A server that does not tell them leaves the environment in charge."""
        options = context.get("options")
        if not isinstance(options, dict):
            return
        self._options_told = True
        self._spatial = options.get("spatial") is True
        if options.get("learn") is True:
            if self._learner is None and self._learner_factory is not None:
                self._learner = self._learner_factory()
        elif self._learner is not None:
            self._learner.save()
            self._learner = None
            self._learn_previous.clear()
            self._proposed.clear()

    def _propose(self, learner: ZoneLearner) -> None:
        """Tells the server the areas to ignore that the study of the pictures found, once per change; the server keeps them for an administrator to accept or reject and applies nothing."""
        send = getattr(self._server, "propose_ignore", None)
        if send is None or not self._options_told:
            return
        for camera_id, entry in learner.report().items():
            zones = entry.get("proposal")
            if not zones:
                continue
            zones = zones[:MAX_PROPOSED_AREAS]
            key = json.dumps(zones, sort_keys=True)
            if self._proposed.get(camera_id) == key:
                continue
            try:
                answer = send(camera_id, zones)
            except ServerError:
                continue   # an older server has no such route, or the camera is gone: it is tried again when the proposal changes
            if isinstance(answer, dict) and (answer.get("stored") is True or answer.get("reason") in {"unchanged", "rejected_before"}):
                self._proposed[camera_id] = key

    def _learn(self, context: dict) -> None:
        """While the system is disarmed and the learning is on: compare each picture with the one before and count the cells that moved. Nothing is reported to the server and no picture is kept."""
        learner = self._learner
        if learner is None:
            return
        raw = context.get("cameras")
        ids = sorted({camera["id"] for camera in (raw if isinstance(raw, list) else []) if isinstance(camera, dict) and isinstance(camera.get("id"), str)})
        if isinstance(raw, list):
            getattr(learner, "keep_only", lambda _ids: None)(ids)   # a camera taken out of the server keeps no counters and no place among the ones that can be learnt
        for camera_id in ids:
            try:
                frame = self._server.frame(camera_id)
                check = observe(self._learn_previous.get(camera_id, frame), frame)
            except (ServerError, ValueError):
                self._learn_previous.pop(camera_id, None)
                continue
            if camera_id in self._learn_previous:
                learner.feed(camera_id, check.cells)
            self._learn_previous[camera_id] = frame
        learner.save()
        self._propose(learner)

    def _mask(self, camera_id: str, zones) -> bytes | None:
        """The ignore mask of a camera, worked out again only when its zones change."""
        key = repr(zones)
        cached = self._masks.get(camera_id)
        if cached is None or cached[0] != key:
            cached = (key, mask_from_zones(zones))
            self._masks[camera_id] = cached
        return cached[1]

    def _say_camera(self, camera_id: str, problem: str) -> None:
        if self._problems.get(camera_id, "") == problem:
            return
        self._problems[camera_id] = problem
        print(f"armor-ai: camera {camera_id}: {problem}" if problem else f"armor-ai: camera {camera_id} answers again", file=sys.stderr, flush=True)

    def _say_nodes(self, camera_id: str, declared: bool) -> None:
        """Says once (and again if it changes) why a camera has no radar or light sensor counted for it."""
        if self._undeclared.get(camera_id) == (not declared):
            return
        self._undeclared[camera_id] = not declared
        if not declared:
            print(f"armor-ai: camera {camera_id}: {NO_NODES_REASON}; list the radar nodes that cover it in `nodes` of the camera in the site design", file=sys.stderr, flush=True)

    def run_once(self) -> list[dict]:
        """One pass over the cameras; what was told to the server, as dicts."""
        context = self._server.context()
        if not isinstance(context, dict):
            raise ServerError(0, "bad_context")
        self.passes += 1
        self.armed = context.get("mode") == "armed"
        self._follow_options(context)
        if context.get("mode") != "armed":
            self._cameras.clear()   # when it is armed again the first frame has nothing old to be compared with
            self.camera_count = 0
            if self._learner is not None:
                self._learn(context)
            return []
        self._learn_previous.clear()
        raw_nodes = context.get("nodes")
        online = [node for node in (raw_nodes if isinstance(raw_nodes, list) else []) if isinstance(node, dict) and node.get("online")]
        told: list[dict] = []
        raw_cameras = context.get("cameras")
        cameras = {camera["id"]: camera for camera in (raw_cameras if isinstance(raw_cameras, list) else []) if isinstance(camera, dict) and isinstance(camera.get("id"), str)}
        self.camera_count = len(cameras)
        wanted = set(cameras)
        for gone in set(self._cameras) - wanted:
            del self._cameras[gone]
            self._masks.pop(gone, None)
        for gone in set(self._failures) - wanted:
            del self._failures[gone]
        # The pictures are asked for at the same time and each is judged as it arrives, and a camera that keeps not answering is asked less often: it must not slow the others down.
        def fetch(camera_id: str):
            try:
                return self._server.frame(camera_id)
            except ServerError as error:
                return error
        order = []
        for camera_id in sorted(wanted):
            failures, waiting = self._failures.get(camera_id, (0, 0))
            if waiting:
                self._failures[camera_id] = (failures, waiting - 1)
            else:
                order.append(camera_id)
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(order)))) as pool:
            asked = {pool.submit(fetch, camera_id): camera_id for camera_id in order}
            for future in as_completed(asked):
                camera_id, frame = asked[future], future.result()
                if isinstance(frame, ServerError):
                    # a camera that did not answer: the next frame starts again, but what is remembered of it (the cooldown, the day/night choice) is kept
                    failures = self._failures.get(camera_id, (0, 0))[0] + 1
                    self._failures[camera_id] = (failures, min(2 ** min(failures - 1, 8) - 1, MAX_SKIP_PASSES))
                    self._forget_picture(camera_id)
                    self._say_camera(camera_id, f"no picture ({frame.code})")
                    continue
                self._failures.pop(camera_id, None)
                if len(frame) != FRAME_BYTES:
                    self._forget_picture(camera_id)
                    self._say_camera(camera_id, "the picture is not the size expected")
                    continue
                try:
                    told += self._watch_camera(camera_id, cameras[camera_id], frame, online)
                except (ValueError, TypeError, KeyError, AttributeError, ServerError) as error:   # one odd camera must not blind the others
                    self._say_camera(camera_id, f"could not be judged ({error})")
                else:
                    state = self._cameras.get(camera_id)
                    self._say_camera(camera_id, BLIND_REASON if state is not None and state.lost is not None else "")
        return sorted(told, key=lambda item: item["camera_id"])

    def _forget_picture(self, camera_id: str) -> None:
        state = self._cameras.get(camera_id)
        if state is not None:
            state.previous, state.streak = None, 0

    def _watch_camera(self, camera_id: str, camera: dict, frame: bytes, online: list[dict]) -> list[dict]:
        # The radar nodes and the light that count for this camera are the ones the server says cover it (`nodes` in its entry). A camera whose entry names none counts NO node: a radar
        # track on the other side of the house is not evidence about this camera, so the site design has to say which nodes cover each camera.
        covering = camera.get("nodes")
        declared = isinstance(covering, list) and any(isinstance(item, str) and item for item in covering)
        nodes = [node for node in online if (node.get("id") or node.get("node_id")) in (covering or ())] if declared else []
        self._say_nodes(camera_id, declared)
        tracks = sum(_count(node.get("targets")) for node in nodes)
        lux_values = [lux for lux in (_lux(node.get("lux")) for node in nodes) if lux is not None]
        node_lux = min(lux_values) if lux_values else None
        # the zones of the picture that the person said to ignore (a tree, a road, a screen): the server sends them with the camera
        ignore = self._mask(camera_id, camera.get("ignore"))
        state = self._cameras.setdefault(camera_id, CameraState())
        match = (lambda regions: matching_tracks(camera, nodes, regions, tracks)) if self._spatial else None
        now_s = self._clock()
        sighting = look(state, camera_id, frame, now_s, tracks, node_lux, self._confirm, self._cooldown, ignore, match, self._radar_confirms)
        lost = view_lost(state, frame, self._blind_frames, ignore)
        if lost:
            severity = "high" if tracks else "review"
            before, state.last_report_s = (sighting.previous_report_s if sighting else state.last_report_s), now_s
            before_severity, state.last_severity = (sighting.previous_severity if sighting else state.last_severity), severity
            ratio = observe(state.lost or frame, frame, mask=ignore).ratio
            sighting = Sighting(camera_id, severity, (BLIND_REASON,), state.profile, round(motion_confidence(ratio), 3), tracks, (), before, before_severity)
        if sighting is None:
            return []
        reasons = list(sighting.reasons) + ([] if declared else [NO_NODES_REASON])
        report = {"camera_id": sighting.camera_id, "severity": sighting.severity, "reasons": reasons, "profile": sighting.profile, "motion": sighting.motion, "radar_tracks": sighting.radar_tracks}
        if sighting.regions:
            report["regions"] = list(sighting.regions)
        try:
            answer = self._server.observe(report)
        except ServerError as error:
            state.last_report_s, state.last_severity = sighting.previous_report_s, sighting.previous_severity   # it never arrived: the next movement is told, not held back by a cooldown it did not earn
            if lost:
                state.reference, state.lost, state.blind_streak = state.lost, None, self._blind_frames - 1   # told again on the next pass
            self.failed += 1
            print(f"armor-ai: the observation of {camera_id} could not be told ({error.code})", file=sys.stderr, flush=True)
            return []
        self.sent += 1
        return [{**report, "answer": answer}]


def write_status(path: Path, watcher: Watcher, server_problem: str, now: Callable[[], float] = time.time) -> None:
    """The status file: written whole to a neighbour and renamed, so a reader never sees half of it. A file that cannot be written is said once on stderr by the caller; it never stops the watching."""
    body = {**watcher.status(), "server_problem": server_problem or None, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now()))}
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(body, separators=(",", ":")) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def rest_s(interval_s: float, cameras: int, elapsed_s: float) -> float:
    """How long to sleep after a pass that took `elapsed_s`, so the passes keep their period however long the slowest camera took."""
    return max(0.0, max(interval_s, min_interval_s(cameras)) - elapsed_s)


def _number(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a number") from None
    if not minimum <= value <= maximum:
        raise SystemExit(f"{name} must be between {minimum:g} and {maximum:g}")
    return value


def _learner_from_environment() -> ZoneLearner | None:
    """The learning of the busy parts of the pictures: off unless `ARMOR_AI_LEARN=1` (it looks at the cameras while the system is disarmed, so it is the person's choice); the counters are kept
    in `ARMOR_AI_LEARN_FILE` when it is set."""
    if os.environ.get("ARMOR_AI_LEARN", "").strip().lower() not in {"1", "true", "yes"}:
        return None
    path = os.environ.get("ARMOR_AI_LEARN_FILE", "").strip()
    return ZoneLearner(Path(path) if path else None, min_hours=_number("ARMOR_AI_LEARN_HOURS", 12.0, 0.0, 168.0), busy_share=_number("ARMOR_AI_LEARN_BUSY_SHARE", 0.25, 0.01, 1.0))


def _learner_factory_from_environment() -> Callable[[], ZoneLearner]:
    """How the learner is made when the server's setting ai.learn is on: the counters in `ARMOR_AI_LEARN_FILE` when it is set, and the hours and the share from the environment."""
    path = os.environ.get("ARMOR_AI_LEARN_FILE", "").strip()
    hours, share = _number("ARMOR_AI_LEARN_HOURS", 12.0, 0.0, 168.0), _number("ARMOR_AI_LEARN_BUSY_SHARE", 0.25, 0.01, 1.0)
    return lambda: ZoneLearner(Path(path) if path else None, min_hours=hours, busy_share=share)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="A.R.M.O.R. observation service: movement on the cameras, weighed with the radars")
    parser.add_argument("--once", action="store_true", help="one pass, printing what it saw")
    parser.add_argument("--status-file", type=Path, default=Path(os.environ["ARMOR_AI_STATUS_FILE"]) if os.environ.get("ARMOR_AI_STATUS_FILE") else None,
                        help="after each pass write here, as JSON, how the service is doing (passes, observations told and failed, cameras with a problem, the last problem with the server); off when not given (also ARMOR_AI_STATUS_FILE)")
    args = parser.parse_args(argv)
    token = os.environ.get("ARMOR_AI_TOKEN", "").strip()
    if len(token) < 24:
        raise SystemExit("ARMOR_AI_TOKEN (at least 24 characters) is needed")
    interval = _number("ARMOR_AI_INTERVAL_S", 3.0, 1.0, 60.0)
    watcher = Watcher(HttpServer(check_server_url(os.environ.get("ARMOR_AI_SERVER_URL", "http://127.0.0.1:18080")), token),
                      confirm_frames=int(_number("ARMOR_AI_CONFIRM_FRAMES", 2, 1, 20)), cooldown_s=_number("ARMOR_AI_COOLDOWN_S", 60.0, 0.0, 3600.0),
                      spatial=os.environ.get("ARMOR_AI_SPATIAL", "").strip().lower() in {"1", "true", "yes"},
                      blind_frames=int(_number("ARMOR_AI_BLIND_FRAMES", BLIND_FRAMES, 0, 100)), radar_confirms=os.environ.get("ARMOR_AI_RADAR_CONFIRMS", "").strip().lower() in {"1", "true", "yes"},
                      learner=_learner_from_environment(), learner_factory=_learner_factory_from_environment())
    if args.once:
        try:
            print(json.dumps(watcher.run_once(), separators=(",", ":")))
        except ServerError as error:
            raise SystemExit(f"armor-ai: the server could not be asked ({error.code})") from None
        return
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"armor-ai: watching, every {interval:g} s", file=sys.stderr, flush=True)
    status_unwritable = False
    last_problem = ""   # what was said last, so it is said again only when it changes, and when it is over
    while not stopping:
        started = time.monotonic()
        try:
            watcher.run_once()
            if last_problem:
                print("armor-ai: the server answers again", file=sys.stderr, flush=True)
                last_problem = ""
        except Exception as error:   # noqa: BLE001 - whatever the server sends, the service says it once and goes on; a restart would lose what it remembers
            problem = str(getattr(error, "code", None) or f"{type(error).__name__}: {error}")[:120]
            if problem != last_problem:
                print(f"armor-ai: the server could not be asked ({problem})", file=sys.stderr, flush=True)
                last_problem = problem
        if args.status_file is not None:
            try:
                write_status(args.status_file, watcher, last_problem)
            except OSError as error:
                if not status_unwritable:
                    print(f"armor-ai: the status file could not be written ({error.strerror or type(error).__name__})", file=sys.stderr, flush=True)
                status_unwritable = True
            else:
                status_unwritable = False
        time.sleep(rest_s(interval, watcher.camera_count, time.monotonic() - started))


if __name__ == "__main__":
    main()
