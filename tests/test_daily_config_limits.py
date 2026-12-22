# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""The limits of the daily-summary settings and of the AI note, one by one: each edge of each range, the size of the file, text and list lengths, and a provider that misbehaves."""
import _paths  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path

from armor_server_ai.daily_ai import MAX_NOTE_CHARS, BUILT_IN, ProviderRefused, make_note
from armor_server_ai.daily_config import DEFAULTS, MAX_CONFIG_BYTES, _RANGES, ConfigError, check_config, load_config

SUMMARY = {"totals": {"events": 2, "serious_alarms": 1}}
FINDINGS = [{"kind": "link_loss"}]


class Stub:
    name = "stub"
    external = False

    def __init__(self, answer):
        self.answer = answer

    def enrich(self, payload):
        return self.answer


def ai_config(**ai):
    return check_config({"enabled": True, "ai": {"enabled": True, **ai}})


class RangeEdges(unittest.TestCase):
    def test_every_number_has_a_range_that_holds_its_default(self):
        numeric = [(section, name) for section, inner in DEFAULTS.items() if isinstance(inner, dict) for name, value in inner.items()
                   if isinstance(value, (int, float)) and not isinstance(value, bool)]
        self.assertEqual(sorted(numeric), sorted(_RANGES))
        for (section, name), (low, high) in _RANGES.items():
            self.assertLessEqual(low, DEFAULTS[section][name], (section, name))
            self.assertLessEqual(DEFAULTS[section][name], high, (section, name))

    def test_both_edges_are_accepted_and_just_outside_is_refused(self):
        for (section, name), (low, high) in _RANGES.items():
            whole = isinstance(DEFAULTS[section][name], int)
            below, above = (low - 1, high + 1) if whole else (low * 0.5 if low > 0 else low - 1, high * 1.01)
            for value in (low, high):
                got = check_config({section: {name: value}})[section][name]
                self.assertEqual(got, value, (section, name))
            for value in (below, above):
                with self.assertRaises(ConfigError, msg=(section, name, value)):
                    check_config({section: {name: value}})

    def test_a_number_that_is_not_one_is_refused_for_every_key(self):
        for (section, name) in _RANGES:
            for value in (float("nan"), float("inf"), float("-inf"), True, False, None, "3", [3]):
                with self.assertRaises(ConfigError, msg=(section, name, value)):
                    check_config({section: {name: value}})

    def test_whole_numbers_stay_whole_and_decimals_stay_decimals(self):
        config = check_config({"summary": {"peak_count": 4.0, "link_gap_s": 45}})
        self.assertIsInstance(config["summary"]["peak_count"], int)
        self.assertIsInstance(config["summary"]["link_gap_s"], float)
        with self.assertRaisesRegex(ConfigError, "whole number"):
            check_config({"summary": {"peak_count": 4.5}})

    def test_a_refusal_does_not_change_the_defaults(self):
        before = json.dumps(DEFAULTS, sort_keys=True)
        with self.assertRaises(ConfigError):
            check_config({"summary": {"peak_count": 3, "link_gap_s": 0}})
        check_config({"ai": {"redact_names": ["x"]}})["ai"]["redact_names"].append("y")
        self.assertEqual(json.dumps(DEFAULTS, sort_keys=True), before)


class TextAndListEdges(unittest.TestCase):
    def test_a_text_of_64_characters_is_the_longest_and_an_empty_one_is_refused(self):
        self.assertEqual(check_config({"ai": {"provider": "p" * 64}})["ai"]["provider"], "p" * 64)
        for bad in ("p" * 65, "", 5, None):
            with self.assertRaises(ConfigError, msg=bad):
                check_config({"ai": {"provider": bad}})

    def test_every_language_is_taken_and_a_near_miss_is_not(self):
        for language in ("en", "es", "de", "fr", "it", "ja", "zh", "pt"):
            self.assertEqual(check_config({"language": language})["language"], language)
        for bad in ("EN", "en ", "pt-PT", "english"):
            with self.assertRaises(ConfigError, msg=bad):
                check_config({"language": bad})

    def test_a_list_of_64_short_texts_is_the_longest(self):
        self.assertEqual(len(check_config({"summary": {"serious_codes": ["c"] * 64}})["summary"]["serious_codes"]), 64)
        for bad in (["c"] * 65, ["x" * 65], [""], ["a", 1], "a", None, {"a": 1}):
            with self.assertRaises(ConfigError, msg=bad):
                check_config({"summary": {"serious_codes": bad}})

    def test_an_empty_list_is_allowed_and_the_list_is_copied(self):
        names = ["Zorro"]
        config = check_config({"ai": {"redact_names": names}})
        names.append("late")
        self.assertEqual(config["ai"]["redact_names"], ["Zorro"])
        self.assertEqual(check_config({"ai": {"redact_names": []}})["ai"]["redact_names"], [])

    def test_a_section_must_be_an_object_and_a_flag_must_be_a_flag(self):
        for bad in ({"summary": None}, {"patterns": 3}, {"ai": "on"}, {"enabled": 1}, {"enabled": None}, {"ai": {"enabled": "true"}}, {"ai": {"allow_external": 0}}):
            with self.assertRaises(ConfigError, msg=bad):
                check_config(bad)


class FileEdges(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, data):
        path = self.dir / "config.json"
        path.write_bytes(data)
        return path

    def test_a_file_of_exactly_the_limit_is_read_and_one_byte_more_is_not(self):
        body = b'{"enabled": true}'
        exact = body + b" " * (MAX_CONFIG_BYTES - len(body))
        self.assertEqual(len(exact), MAX_CONFIG_BYTES)
        self.assertTrue(load_config(self.write(exact))["enabled"])
        with self.assertRaisesRegex(ConfigError, "larger than"):
            load_config(self.write(exact + b" "))

    def test_bytes_that_are_not_text_or_not_json_are_refused_with_the_file_name(self):
        for data in (b"\xff\xfe\x00\x01", b"", b"   ", b"[1, 2", b'{"enabled": tru}', b'{"a": 1}{"b": 2}'):
            with self.assertRaises(ConfigError, msg=data) as caught:
                load_config(self.write(data))
            self.assertIn("config.json", str(caught.exception))

    def test_json_that_is_not_an_object_is_refused(self):
        for data in (b"null", b"3", b'"text"', b"[]", b"true"):
            with self.assertRaisesRegex(ConfigError, "JSON object"):
                load_config(self.write(data))

    def test_infinity_constants_in_the_file_are_refused(self):
        for text in ('{"summary": {"link_gap_s": Infinity}}', '{"summary": {"link_gap_s": -Infinity}}'):
            with self.assertRaisesRegex(ConfigError, "not a valid number"):
                load_config(self.write(text.encode()))

    def test_a_repeated_key_is_refused_even_inside_a_section(self):
        with self.assertRaisesRegex(ConfigError, "repeated"):
            load_config(self.write(b'{"summary": {"peak_count": 2, "peak_count": 3}}'))

    def test_a_folder_is_not_a_settings_file(self):
        with self.assertRaises(ConfigError):
            load_config(self.dir)

    def test_the_path_may_be_text_and_the_defaults_come_back_copied(self):
        self.assertEqual(load_config(str(self.write(b"{}"))), DEFAULTS)
        first = load_config(None)
        first["summary"]["serious_codes"].append("x")
        self.assertNotIn("x", load_config(None)["summary"]["serious_codes"])


class NoteEdges(unittest.TestCase):
    def test_the_note_is_cut_at_exactly_the_limit_and_not_before(self):
        for size, expected in ((MAX_NOTE_CHARS - 1, MAX_NOTE_CHARS - 1), (MAX_NOTE_CHARS, MAX_NOTE_CHARS), (MAX_NOTE_CHARS + 1, MAX_NOTE_CHARS)):
            note = make_note(SUMMARY, FINDINGS, ai_config(provider="stub"), {"stub": Stub("n" * size)})
            self.assertEqual(len(note), expected)

    def test_a_provider_that_answers_with_anything_but_text_is_refused(self):
        for answer in (None, b"bytes", 5, ["a"], {"a": 1}):
            with self.assertRaises(ProviderRefused, msg=answer):
                make_note(SUMMARY, FINDINGS, ai_config(provider="stub"), {"stub": Stub(answer)})

    def test_an_empty_answer_is_an_empty_note_not_a_missing_one(self):
        self.assertEqual(make_note(SUMMARY, FINDINGS, ai_config(provider="stub"), {"stub": Stub("")}), "")

    def test_a_provider_that_fails_is_not_hidden(self):
        class Broken(Stub):
            def enrich(self, payload):
                raise RuntimeError("provider down")

        with self.assertRaisesRegex(RuntimeError, "provider down"):
            make_note(SUMMARY, FINDINGS, ai_config(provider="stub"), {"stub": Broken("")})

    def test_an_extra_provider_may_replace_the_built_in_one_and_the_built_in_table_stays_intact(self):
        before = dict(BUILT_IN)
        note = make_note(SUMMARY, FINDINGS, ai_config(), {"simulated": Stub("mine")})
        self.assertEqual(note, "mine")
        self.assertEqual(BUILT_IN, before)
        self.assertTrue(make_note(SUMMARY, FINDINGS, ai_config()).startswith("[simulated] 2 events, 1 serious; patterns: link_loss."))

    def test_an_external_provider_needs_the_switch_even_when_it_is_the_only_one_named(self):
        class Away(Stub):
            external = True

        extra = {"stub": Away("sent")}
        with self.assertRaises(ProviderRefused):
            make_note(SUMMARY, FINDINGS, ai_config(provider="stub"), extra)
        with self.assertRaises(ProviderRefused):
            make_note(SUMMARY, FINDINGS, ai_config(provider="stub", allow_external=False), extra)
        self.assertEqual(make_note(SUMMARY, FINDINGS, ai_config(provider="stub", allow_external=True), extra), "sent")

    def test_the_switch_off_never_asks_the_provider(self):
        class Spy(Stub):
            def enrich(self, payload):
                raise AssertionError("asked while off")

        off = check_config({"enabled": True, "ai": {"enabled": False, "provider": "stub"}})
        self.assertIsNone(make_note(SUMMARY, FINDINGS, off, {"stub": Spy("")}))


if __name__ == "__main__":
    unittest.main()
