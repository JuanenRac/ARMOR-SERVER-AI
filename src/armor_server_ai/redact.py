"""Removes what is personal or secret from anything that leaves the summary: names, addresses, credentials.

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.

It runs on the data given to an AI provider and on every text the summary prints, so a name or an address that slipped into an identifier never leaves.
The list of names to hide comes from the settings (`ai.redact_names`); the rest is recognised by its shape.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

MARK = "[redacted]"

# a field whose name says it holds something personal or secret is never copied, whatever it contains
_SENSITIVE_WORDS = frozenset(("name names owner user username person who pass password passwd pwd secret token key apikey credential credentials auth authorization cookie session "
                              "ip host hostname addr address mac mail email phone telephone tel mobile url uri ssid bssid pin lat lon lng latitude longitude gps coords coordinates").split())
_SAFE_KEYS = {"node", "nodes", "zone", "zones", "sensor", "code", "severity", "type", "kind", "hour", "count", "t_s", "watts", "value", "schema"}
# a key written in camel case (accessToken, clientSecret) is cut into its words before it is judged, and the words that mean a secret are also looked for inside a key written in one word (accesstoken)
_CAMEL_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SECRET_INSIDE = ("password", "passwd", "secret", "token", "apikey", "credential", "authorization", "cookie")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
_BEARER = re.compile(r"\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}", re.I)
_ASSIGNMENT = re.compile(r"\b(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|credential|authorization)\b\s*[:=]\s*\S+", re.I)
_LONG_SECRET = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b")
_ADDRESS_CANDIDATE = re.compile(r"[0-9A-Fa-f:.]*[:.][0-9A-Fa-f:.]*")
_IPV4_WITH_PORT = re.compile(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3}):\d{1,5}(?!\d)")
_BRACKETED_WITH_PORT = re.compile(r"\[([0-9A-Fa-f:.]+(?:%\w+)?)\](?::\d{1,5})?")
# a name that only means something inside a house: nas.local, camara-salon.lan:554
_LOCAL_NAME = re.compile(r"\b[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)*\.(?:local|lan|home\.arpa|internal)\b(?::\d{1,5})?", re.I)
# the name of a wireless network after the word that announces it: quoted, given with ':' or '=', or something that does not read as an ordinary word (a capital, a digit, a '-' or '_')
_NETWORK_NAME = re.compile(r"""\b(?i:(ssid|wi-?fi))\b(\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)|\s+(?:"[^"]*"|'[^']*'|[A-Z][^\s,;]*|[^\s,;]*[-_0-9][^\s,;]*))""")
_PIN = re.compile(r"\b(pin|passcode|c[oó]digo)\b(?:\s+(?:is|es))?\s*[:=]?\s*\d{3,10}\b", re.I)
_COORDINATE = re.compile(r"\b(?:lat|lon|lng|latitude|longitude|latitud|longitud)\b\s*[:=]?\s*[-+]?\d{1,3}\.\d+", re.I)
_COORDINATE_PAIR = re.compile(r"(?<![\w.])[-+]?\d{1,2}\.\d{4,},\s*[-+]?\d{1,3}\.\d{4,}(?![\w])")
# telephones: any number written with a leading +, and the nine digits of a Spanish one, together or in the usual groups
_PHONE = re.compile(r"(?<![\w.,+-])(?:\+\d(?:[ .-]?\d){7,14}|[6789]\d{8}|[6789]\d{2}(?:[ .-]\d{3}){2}|[6789]\d{2}(?:[ .-]\d{2}){3})(?![\w]|[.,]\d)")


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    return True


def _hide_addresses(text: str) -> str:
    # with its port first: the port belongs to the machine, and "1.2.3.4:18883" as a whole is not an address to `ipaddress`
    for pattern in (_IPV4_WITH_PORT, _BRACKETED_WITH_PORT):
        text = pattern.sub(lambda m: MARK if _is_address(m.group(1)) else m.group(0), text)

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        stripped = token.strip(".")      # a full stop that ends a sentence is not part of the address
        for candidate in (stripped, stripped.split("%")[0]):
            try:
                ipaddress.ip_address(candidate)
            except ValueError:
                continue
            return MARK + token[len(token.rstrip(".")):]
        return token
    return _ADDRESS_CANDIDATE.sub(replace, text)


def _sensitive_key(key: object) -> bool:
    """Whether the name of a field says it holds something personal or secret."""
    text = str(key)
    words = [word.lower() for word in re.split(r"[^A-Za-z]+", _CAMEL_BREAK.sub("_", text)) if word]
    return any(word in _SENSITIVE_WORDS for word in words) or any(word in text.lower() for word in _SECRET_INSIDE)


def redact_text(text: str, names: list[str] | tuple[str, ...] = ()) -> str:
    """The text with e-mails, URLs, addresses (IPv4 and IPv6, with their port, and MAC), names of the house's own network (`.local`, `.lan`), the name of a wireless network, telephone
    numbers, coordinates, PINs, bearer tokens, `password=...` assignments, long token-like strings and the given names replaced by a mark."""
    text = _URL.sub(MARK, text)
    text = _EMAIL.sub(MARK, text)
    text = _BEARER.sub(MARK, text)
    text = _ASSIGNMENT.sub(MARK, text)
    text = _MAC.sub(MARK, text)
    text = _hide_addresses(text)
    text = _LOCAL_NAME.sub(MARK, text)
    text = _NETWORK_NAME.sub(lambda m: f"{m.group(1)} {MARK}", text)
    text = _PIN.sub(lambda m: f"{m.group(1)} {MARK}", text)
    text = _COORDINATE.sub(MARK, text)
    text = _COORDINATE_PAIR.sub(MARK, text)
    text = _PHONE.sub(MARK, text)
    text = _LONG_SECRET.sub(MARK, text)
    for name in sorted({n.strip() for n in names if n.strip()}, key=len, reverse=True):
        text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", MARK, text, flags=re.I)
    return text


def redact_value(value: Any, names: list[str] | tuple[str, ...] = ()) -> Any:
    """The same for a whole structure: every text is redacted, and a field named like something personal or secret is replaced entirely."""
    if isinstance(value, str):
        return redact_text(value, names)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            key_text = redact_text(str(key), names)
            if key not in _SAFE_KEYS and _sensitive_key(key):
                out[key_text] = MARK
            else:
                out[key_text] = redact_value(item, names)
        return out
    if isinstance(value, (list, tuple)):
        return [redact_value(item, names) for item in value]
    return value
