"""What the redaction hides by its shape: addresses with a port, local names, wireless networks, telephones, coordinates and PINs.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import unittest

import _paths  # noqa: F401 - puts src/ on the path
from armor_server_ai.redact import MARK, redact_text, redact_value


class Hidden(unittest.TestCase):
    def test_what_must_not_leave(self) -> None:
        cases = {
            "node at 192.0.2.180:1883 is down": ("192.0.2.180", "1883"),
            "camera 192.0.2.50, door": ("192.0.2.50",),
            "the panel at [2001:db8::1]:8080 answers": ("2001:db8", "8080"),
            "call 612345678": ("612345678",),
            "call 612 345 678 now": ("612", "678"),
            "call +34 912 34 56 78": ("912",),
            "host camara-salon.local answers": ("camara-salon",),
            "open nas.lan:5000": ("nas.lan", "5000"),
            "joined wifi Familia-Garcia": ("Familia-Garcia",),
            "SSID: casa lopez": ("casa",),
            'ssid="Casa de Ana"': ("Casa de Ana",),
            "the pin 4821 was typed": ("4821",),
            "PIN: 004821": ("004821",),
            "at lat 38.1234 lon -1.2345": ("38.1234", "1.2345"),
            "at 38.123456, -1.234567": ("38.123456", "1.234567"),
        }
        for text, secrets in cases.items():
            with self.subTest(text=text):
                out = redact_text(text)
                self.assertIn(MARK, out)
                for secret in secrets:
                    self.assertNotIn(secret, out)

    def test_fields_named_like_a_place_or_a_network(self) -> None:
        out = redact_value({"ssid": "Casa-Lopez", "lat": 38.1, "lon": -1.2, "gps": [38.1, -1.2], "pin": 4821, "cameraHost": "x", "watts": 412, "zone": "garage"})
        self.assertEqual(out, {"ssid": MARK, "lat": MARK, "lon": MARK, "gps": MARK, "pin": MARK, "cameraHost": MARK, "watts": 412, "zone": "garage"})

    def test_what_the_summary_needs_stays(self) -> None:
        for text in ("the garage sensor reported 412 W at 22:15", "3 events on 2026-11-11", "the wifi signal is weak", "zone 4 armed, 1500000 Wh in total",
                     "version 0.8.7", "temperature 23.5, humidity 41.0", "node radar-01 restarted 2 times"):
            with self.subTest(text=text):
                self.assertEqual(redact_text(text), text)


if __name__ == "__main__":
    unittest.main()
