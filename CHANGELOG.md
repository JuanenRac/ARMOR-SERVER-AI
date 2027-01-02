# Changelog

All notable changes to this project are documented here.

## [Unreleased]

## [0.4.0] - Safer picture comparison and area learning and a documented daily summary

- The README names the four routes of the token and the settings of the lost view, the radar confirmation, the radar position and the learning.
- ### Added
- A camera that loses its view (covered, turned away or in the dark) while the system is armed is told, and stays in the status until the view comes back (`ARMOR_AI_BLIND_FRAMES`).
- `ARMOR_AI_RADAR_CONFIRMS` (off by default): one strong change that a radar track agrees with is enough.
- The daily summary setting `consumption_min_w`: a rise in consumption below it is not anomalous.
- ### Fixed
- A camera that does not answer no longer delays the others: each picture is judged as it arrives, a failing camera is asked less often and the time of a pass comes off the pause.
- A `high` sighting is no longer held back by the cooldown of an earlier `review` one.
- After a picture of the wrong size the next one is no longer compared with an old one.
- An answer of the server that is not JSON ends `--once` with a short message instead of a traceback.
- The reader of a day's events refuses a name with a line break and a very deeply nested file.
- The learner of busy areas drops removed cameras, writes to disk before replacing its file, leaves no temporary file and refuses impossible counters.
- The documents name the four routes of the token, the five-minute alarm windows and the `track_points` of the radars.
- **Sample data:** the tests and examples use invented names and addresses.
- **Screenshots in the README:** pictures of this repository running on made-up sample data, with a caption in each of the eight languages.
- **What has been proven on real hardware:** the manifest says bench evidence: it runs on the CM5 test bench.
- The test count in the READMEs matches the tests that run now.

## [0.3.9] - Impossible node figures no longer blind a camera
### Fixed

- A node that sends a count of radar tracks that is not a finite number (`NaN` or an infinity, which JSON parsers of Python accept) no longer breaks the match of tracks with the movement of a camera: it counts as no tracks.

### Changed

- **The workflow that fetches the other repositories tries a failed clone again:** up to three attempts with a short wait, so a network hiccup no longer turns the run red.

- Tests for the limits of the picture check, of the ignore rectangles and of the learner of busy areas: a picture one byte too short or too long, sizes below one, values that are not bytes, rectangles at both edges of the range and just outside it, numbers that are not finite, odd shapes and booleans, the limit of sixteen rectangles, the exact comparisons, hours and share that make a camera ready or busy, the limit of cameras, and every kind of odd entry in the file of counters.

- Tests for the limits of the camera view and range, a track exactly at the range and one beyond it, and counts of tracks that are odd.

- Tests for the limits of the daily-summary settings and of the AI note: both edges and just outside of every number, text and list limit, the exact size limit of the settings file, files that are not text or not JSON, and a provider that answers with something that is not text, fails, or is external without the switch. No behaviour changes.

- The name and e-mail of the author are now in the file headers and at the start of the README.

- The generated README files (eight languages) are regenerated from the current sources, so the figures they state (tests, routes) match the code.

- **A figure of a node that cannot be no longer blinds a camera:** a number of radar targets that is infinite or not a number ended the whole pass (every camera), and a light level that is infinite, not a number, out of range or `true` left the cameras of that node unjudged or wrongly in night mode. Such a figure is now left out: no targets counted, and the picture says how light it is. Regression tests added.

## [0.3.8] - Repository figures, no scheduled workflows and shared port check

- Figures of the repository structure refreshed.
- **No workflow runs on a timer any more:** the scheduled triggers (and the notice sent to the central dashboard, where there was one) are removed, so GitHub Actions only works on the software of this repository when it changes or when a person starts it.
- A comment names the broker port the family uses now, which the shared port check requires.

## [0.3.7] - More is hidden before anything leaves for an AI provider

- The README is made again from its shared source, with the current number of tests.
- The CI fetches the sibling repositories from the server and the owner it runs on, so it also works on a copy of the ecosystem hosted somewhere else.
- **More is hidden before anything leaves for an AI provider:** an address with its port, names of the house's own network (`.local`, `.lan`), the name of a wireless network, telephone numbers, coordinates and PINs, in texts and in fields called `ssid`, `lat`, `lon`, `gps` or `pin`.

## [0.3.6] - Safe failure paths under test and camel-case secret names hidden

- **Tests that hold the service to failing towards what is safe:** when the server, a camera, the policy input or an engine directory fails, the outcome is nothing reported or a refusal, never a relaxed rule, a guessed success or an action. They cover a context that is garbled or not armed to the letter, pictures that do not come or have the wrong size, a refused report (it does not silence the camera), a policy fed numbers that make no sense, options that change behaviour staying off unless the server says exactly `true`, the service being able to ask for only its four routes, and engine manifests that cannot be trusted (with a fixed seed). No behaviour changes.
- **A field named in camel case, such as `accessToken` or `clientSecret`, is hidden like `access_token`:** the names that tell of a secret were only looked for between separators, so a key written in camel case or in one word went to the summary with its value.

## [0.3.5] - Cut answers told as unreachable and current shared tools

- **The shared tools read the output of processes as UTF-8:** `tools/status_lights.py`, `tools/sync_manifests.py` and `tools/universal_readme_check.py` are the current copies; on Windows a character outside the code page no longer breaks a check.
- **A cut or garbled server answer is reported as unreachable**, and a refusal whose body is cut keeps its status, instead of an unhandled error.
- **The shared project tool is the current one:** the copy follows the shared repository, which now knows the new solar panel node.
- **The shared CI workflow pins the current setup-java action:** the line follows the template of the shared repository.
- **The copy of the shared validator is current:** `tools/armor_ci_validate.py` now also checks with `node --check` that the scripts served to a browser parse, in a repository that has them under `panel/` or `public/`.

## [0.3.4] - Redirect-proof calls to the server, simulator evidence and generated file trees

- **The structure generator can write a figure read from the code:** `tools/make_structure.py` resolves `{{fact:NAME|LAST}}` in the descriptions of `docs/structure.json` where the documentation tools are next to the repository, and writes LAST (the figure it had when last written) everywhere else, so a repository still builds on its own.
- **The test counts of the repository structure are read from the code:** the tests, test modules, JSON Schemas and conformance payloads that `docs/structure.json` states are `{{fact:...}}` markers now, so the tree and the picture follow the tests instead of a number typed by hand.
- **The Security and Updates lights of the Project status table follow the evidence ceiling:** they cannot be above what the Hardware row may show for the evidence of the manifest, and Security is never green; the rows that were higher are now orange in the eight READMEs, and `tools/status_lights.py` is the new shared copy.
- **The file tree of the README is drawn from the structure source:** the text tree in the eight READMEs is generated from `docs/structure.json`, the file that also draws the picture, so the two cannot disagree; the tests folder now states its count of 192 tests.
- **The README trees list the movement model, the learning of areas to ignore and the radar geometry:** `motion_core.py`, `calibration.py` and `spatial.py` appear in the text tree of the eight READMEs, and the shared picture tool rounds its coordinates to two decimals.
- **The repository structure picture lists the movement model, the learning of areas to ignore and the radar geometry:** `motion_core.py`, `calibration.py` and `spatial.py` now appear in the picture, in the eight languages, and the picture no longer states a number of tests that goes stale.
- **The shared tools of the manifest and the status lights gain an opt-in strict check of the evidence:** `sync_manifests.py` and `status_lights.py` take `--strict-evidence` (off by default; `ARMOR_STRICT_EVIDENCE=1` switches it on for `armor_ci_validate.py`).
- **The manifest says simulator evidence until the record of a test on real hardware is kept:** it said bench with no record, so the Hardware and Integration lights go down to orange in the eight READMEs (a person raises them again with the record).
- **The calls to the server no longer follow a redirect:** the token travels in every request, so an answer that sends the service to another address ends the call with the error `redirected` instead of passing the token on. The server does not redirect these routes, so nothing changes for a normal installation. A test with a local server that answers 302 and a second one that must not be called.

## [0.3.3] - Options and areas decided by the server, spatial track check, held test coverage and detector tests

- **The server decides the two options and the service tells it what it found:** when the context carries `options` (the settings `ai.spatial` and `ai.learn` of the server, both off by default), they decide where the radar tracks are placed in the picture and whether the pictures are studied, instead of `ARMOR_AI_SPATIAL` and `ARMOR_AI_LEARN` (a server that does not say its options leaves the environment in charge). The areas found are told to the server with `POST /api/v1/ai/ignore-proposals`, once per change, so that an administrator can accept or reject them in Studio; nothing is applied by the service.
- **The placed tracks of a radar are read from `track_points` of the context:** the server now sends the count of tracks in `targets` and their positions in `track_points`; the spatial correlation judges those positions, and a node that sends only the count keeps counting as before.
- **The service can learn which parts of a picture are always busy and propose them as areas to ignore:** with `ARMOR_AI_LEARN=1` (off by default) it counts, while the system is disarmed, the cells of the grid that move between two pictures (only counters are kept, in `ARMOR_AI_LEARN_FILE`; never a picture), and after enough hours and comparisons it proposes the cells that move in a large share of them, joined into rectangles, in its status; nothing is applied until the person accepts the zone. A damaged counters file is ignored, and a camera that does not answer is skipped. The lux threshold learned per camera is not part of this.
- **A radar track can be required to fall where the camera saw the movement:** with `ARMOR_AI_SPATIAL=1` (off by default) the tracks of the nodes that cover a camera are placed on the floor plan from their pose, projected on the picture of the camera (pinhole, field of view and range from the design) and counted only when they fall in a region of movement; a track behind the camera, out of range or out of view no longer makes a review or a high alert out of a leaf on the other side. Missing geometry (no pose, only a count of targets) leaves the old rule untouched. Tested with synthetic scenes; the real radar and camera are the pending physical check.
- **The coverage of the tests is measured and held:** a new workflow runs the tests under coverage (lines and branches) and fails when either figure falls below the floor in `docs/coverage_threshold.json` (97.0 % lines, 94.5 % branches). The reader of the daily events is tried on its refusals (too large, too many events, a line that is not JSON, a message outside the day, a power channel without watts, a file that cannot be read); the total goes from 96 % to 97.5 % of lines.
- **More tests of the movement detector against light and noise:** a light that comes on alone makes no cell and no region, a person inside a light change is the only region, scattered noise over the threshold makes no cell, and neighbouring cells join into one region while a diagonal does not.

## [0.3.2] - The documentation says the unit of the service can be limited to the addresses it needs: docs/SERVICE.md describes the installer option that gives it IPAddressDeny=any and IPAddressAllow=localhost (off by default). (and 2 more changes)

- **The documentation says the unit of the service can be limited to the addresses it needs:** `docs/SERVICE.md` describes the installer option that gives it `IPAddressDeny=any` and `IPAddressAllow=localhost` (off by default).
- **The movement model is the one of the shared repository, and the observation says where it moved:** `motion_core.py` is a byte-for-byte copy of the one in ARMOR-COMMON (ARMOR-VISION uses the same file); what is told to the server now carries `regions`, the rectangles `{x, y, w, h}` where the picture moved (at most 16, the largest first), and a test fails when the copy differs from the original or the report does not pass the shared schema.
- **The launchers find the shared repository through `ARMOR_COMMON_DIR`:** `build`, `build-test`, `test` and `run` (`.sh` and `.bat`) use the folder named by that variable when it is set and the sibling `ARMOR-COMMON` folder otherwise, so a checkout with another layout builds without changing a file.

## [0.3.1] - The policy worker accepts both versions of the vision event, the ignore mask of a camera is made once and the service can report how it is doing in a small status file

- **The policy worker accepts both versions of the vision event:** a line with `schema` `armor.vision.event/v1` takes the radar count the worker was started with, one with `armor.vision.event/v2` must bring its own `radar_tracks`, and any other `schema` is refused on that line only. Four tests pin it. Tests: 141 (before 137).
- **The ignore mask of a camera is made once:** the mask of its ignore zones and the pixels that count under it are kept between frames and worked out again only when the zones change; what is detected is the same. Three more tests pin a camera refused for asking too often, the fields and limits of what is told to the server, and the mask being reused. Tests: 137 (before 134).
- **The service can say how it is doing:** with `--status-file FILE` (or `ARMOR_AI_STATUS_FILE`; off by default) it rewrites a small JSON file after each pass with the passes made, whether the system is armed, the observations told and the ones that failed, the cameras with a problem and the last problem with the server. The file holds no picture, address or secret, is written whole and renamed into place, and a file that cannot be written is said once and never stops the watching. Tests: 134 (before 131).

## [0.3.0] - The daily summary is documented as the command a server runs to offer it

- The daily summary is documented as the command a server runs to offer it (`--json`, three keys in the report, exit code 2 and an empty standard output on any refusal), and a test pins that shape. The summary itself is unchanged.

## [0.2.9] - A daily summary of the events with five explainable patterns and an optional note of a simulated AI provider, off by default, and a clean type check

- **A daily summary of the events, off by default:** `armor-vision-policy --daily-summary FILE --summary-config CONFIG` builds a deterministic structured summary of a day (counts by type, zone and hour, serious alarms, nodes that lost their link, outlying readings, consumption peaks), a readable text from templates in the eight languages, and five explainable patterns (the same alarm at the same time of the hour, a sensor that fails on and off, a node that keeps losing its link, recurring false alarms in a zone, consumption far above its moving average), each with its evidence. It reads the alarm events or the messages of the simulator, refuses a malformed file whole, and does nothing until the settings file says `"enabled": true`; every threshold is in that file. The policy worker and the observation service are unchanged.
- **An optional AI note with a simulated provider:** off by default; only a deterministic provider that calls nothing ships, a provider that would send data away is refused unless `ai.allow_external` is set (off by default), and everything that leaves is redacted first (names, addresses, credentials).
- The documents explain it (`docs/DAILY_SUMMARY.md`, `docs/daily_summary.example.json`). Tests: 130 (before 80), with characterization of the worker and the service, properties with a fixed seed and the redaction.
- **The type check of the service comes out clean:** the camera URL is quoted with `urllib.parse.quote` and the nodes that cover a camera are read from an empty tuple when the entry names none; the behaviour is the same.
- **The documentation covers the type check:** the README (eight languages) says the sources pass `python -m mypy src`.

## [0.2.8] - The lights of Project status follow the evidence of the manifest, the universal README in the eight languages and the pictures from shared tools

- **The lights of Project status follow the evidence of the manifest:** the manifest says how far the repository has been shown to work (`evidence`: `host-test`, `simulator`, `bench` or `field`) and the validator fails when a light is above what that evidence and the maturity allow (`tools/status_lights.py`), so a green that never ran on real hardware cannot come back.
- **The README follows the universal layout in the eight languages:** a threat and defence table with the real limits, the three routes it asks of the server, its settings with their ranges, the tests by file, troubleshooting taken from the service messages, the Architecture picture drawn from `docs/architecture.json` and the Repository Structure drawn from `docs/structure.json`.
- **The layout of the README is checked in the CI:** the validator runs the shared `tools/universal_readme_check.py` and fails when the README differs from the universal layout.
- **The pictures of the README come from shared tools:** `tools/make_architecture.py` draws `images/architecture.svg` from `docs/architecture.json` and `tools/make_structure.py` draws the Repository Structure (the text tree and the animated picture) from `docs/structure.json`; both measure every text, and `--check` fails when a picture, its description or the code it points to disagree. They are vendored from ARMOR-COMMON like the shared CI checks.

## [0.2.7] - A camera that names no nodes counts none

- **A camera that names no nodes counts none:** when the entry of a camera in the server's design has no `nodes`, no radar track and no light sensor of the house is counted for it (before, every online node was). The service says so once in its log, the report to the server carries the reason, and the documents ask for the design to list the nodes that cover each camera. Tests: 80 (before 77).
- The repository has a security policy, a code of conduct, a contributing guide and a support file.
- The banner follows the animated style of the ecosystem banners, with the name, the kind and the technologies of the project.
- The tests find the source folder by themselves wherever they are started from (two of them failed unless the path was set by hand), and a ruff configuration (errors, unused names and whitespace) is in `pyproject.toml` with the code clean under it.

## [0.2.6] - A hiccup of the server no longer silences a camera, and odd answers do not end the service

- **An observation the server never received** (it was restarting, a limit, a timeout) gives the cooldown back: the next movement is told at once instead of after a minute of silence.
- **A camera that fails to answer keeps what is remembered of it** (its cooldown and its day/night choice); only the previous picture is forgotten. A failure of a camera or of the picture is said once on stderr, and said again when it comes back.
- **The service survives whatever the server sends:** a context that is not an object, nodes that are not objects, targets as a list, and one camera that cannot be judged no longer end the pass for all the others or the process; `--once` says the problem in a line instead of a traceback.
- **A radar track no longer turns a trace of movement into a review:** a plain movement counts a radar track only when it is at least 30 % sure; the reason now says what is true.
- **The server limit on pictures is respected:** the pass is spaced out so that many cameras never exceed 200 pictures a minute.
- `ARMOR_AI_SERVER_URL` must be `https://` or `http://` to this same machine; answers are read up to a limit.
- Engines need an `engines.json` by default (`require_manifest=False` to accept them unverified) and a link is not an engine; the JSONL worker refuses a `radar_tracks` that is not a whole number; the `armor-ai` command runs the service.
- The manifest says what this is (functional movement service for the CM5, not a Jetson inference service), the documents say three routes and how the failures are reported. Tests: 46 (before 42).

## [0.2.5] - Zones of the picture to ignore

- The movement detector can leave out parts of a camera's picture: the server hands it the ignore zones of each camera (rectangles as fractions of the picture) and the pixels inside them count for nothing, neither the changes, nor the median that is taken away, nor the share that is measured.
- A picture that is almost all ignored (under about three per cent left) is not judged, and a zone that is not a rectangle inside the picture is left out; at most sixteen zones count.
- Tests hold the mask, a tree that waves inside a zone, a person outside it (a bigger share of the smaller picture) and the limits.

## [0.2.4] - Motion and service fixes

- Fixes in the motion handling and in the service, with tests.

## [0.2.3] - The service says when its problem changes and when it is over

- The log said a problem once and then nothing, so a server that was down for a moment and one that refused the token looked the same. It now says every new problem when it changes (`unreachable`, `unauthorized`...) and *the server answers again* when it is over.

## [0.2.2] - It runs: movement on the cameras, weighed with the radars

- **`python -m armor_server_ai.service`**, the observation service the server asks nothing of and which asks the server (with its own token, `ARMOR_AI_TOKEN`): while the system is **armed** it takes one tiny grey frame (64 x 36, from the camera's stream, never stored) of each camera every few seconds, measures how much of the picture moved (`motion.py`: no neural network, no GPU), and - when the movement is seen in several frames in a row, is not the whole picture changing (a light switched on), and the policy finds it worth a review - tells the server, which raises a `camera_motion` alarm (once until it is closed) that goes to the notifications, Telegram and Home Assistant. Disarmed, it looks at nothing. It holds no camera address or password and cannot arm, disarm or change anything.
- **The policy** knows a new label, `motion` (something moved, not what it is): strong movement (80 % of what moving fully means) **and** a radar track agree is `high`; weaker movement is a `review`; the radar alone is not reported by this service. It cannot tell a person from a cat or a branch: that needs the Jetson and a detector. The day/night profile comes from the radar nodes' light sensor, or from how bright the picture is when none says.
- Settings from the environment: `ARMOR_AI_TOKEN`, `ARMOR_AI_SERVER_URL`, `ARMOR_AI_INTERVAL_S` (3), `ARMOR_AI_CONFIRM_FRAMES` (2), `ARMOR_AI_COOLDOWN_S` (60); `--once` makes one pass and prints what it saw. 35 tests (9 new).

## [0.2.1]

- A GitHub Actions CI baseline (`.github/workflows/ci.yml`): validates the manifest, the version, CHANGELOG.md's heading, the seven README translations' structure and its own local Markdown links, then runs this project's real build/test through `tools/armor_project_tool.py build-test .` (vendored from ARMOR-COMMON, alongside `tools/armor_ci_validate.py` and `tools/_armor_readme_parity.py`, which do the manifest/docs checking).

## [0.2.0]

- Day/night profile with hysteresis, explainable fusion of detections and radar tracks, and checksum-verified engine registry.
- Decisions never authorise an action.
- 26 tests.
