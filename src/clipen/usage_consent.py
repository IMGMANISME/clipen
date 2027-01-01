"""Where usage data is collected at all, and whether it starts on or off there, before the person has said anything. The country and the
time zone are only looked at here, on this computer; they are neither kept nor sent.

PLACES is the one list to change: a line more or less is a place more or less. Somebody anywhere else is neither asked nor told, and nothing
is noted. `starts_on` decides nothing while no place in Europe is in the list; it is there for the day when one is, since a yes has to come
first there."""

from __future__ import annotations

import os
import re
import sys
from typing import NamedTuple

from clipen import places


class Place(NamedTuple):
    zh: str
    en: str
    zones: re.Pattern  # As the tz database calls them, with its older names, and as Windows does.


_AMERICAN = (
    r"America/(?:New_York|Detroit|Louisville|Kentucky/\w+|Fort_Wayne|Indianapolis|Indiana/\w+|Chicago|Menominee|North_Dakota/\w+|Denver|Boise|"
    r"Shiprock|Phoenix|Los_Angeles|Anchorage|Juneau|Sitka|Metlakatla|Yakutat|Nome|Adak|Atka)|Pacific/Honolulu|US/(?!Samoa)[\w-]+|Navajo|"
    r"EST5EDT|CST6CDT|MST7MDT|PST8PDT|(?:US )?(?:Eastern|Mountain) Standard Time|(?:Central|Pacific|Alaskan|Aleutian|Hawaiian) Standard Time"
)
_AUSTRALIAN = r"Australia/\w+|AUS (?:Eastern|Central) Standard Time|(?:E\.|Cen\.|W\.) Australia Standard Time|Aus Central W\. Standard Time|(?:Tasmania|Lord Howe) Standard Time"

# Chosen by the person who makes Clipen on 31 December 2026, once the rules there had been looked up. PRIVACY.md names them too (test_usage_told.py).
PLACES = {
    "TW": Place("台灣", "Taiwan", re.compile(r"Asia/Taipei|ROC|Taipei Standard Time")),
    "US": Place("美國", "the United States", re.compile(_AMERICAN)),
    "JP": Place("日本", "Japan", re.compile(r"Asia/Tokyo|Japan|Tokyo Standard Time")),
    "KR": Place("韓國", "South Korea", re.compile(r"Asia/Seoul|ROK|Korea Standard Time")),
    "SG": Place("新加坡", "Singapore", re.compile(r"Asia/Singapore|Singapore(?: Standard Time)?")),
    "AU": Place("澳洲", "Australia", re.compile(_AUSTRALIAN)),
}


def collected(country: str | None, zone: str | None) -> bool:
    """country: two letters, as the computer is set. zone: as its clock is. Both have to be known and in the list, though not the same place:
    somebody from Taiwan with a clock in New York is."""
    return country in PLACES and bool(zone) and any(place.zones.fullmatch(zone) for place in PLACES.values())


def here(zone: str | None = None) -> bool:
    """Of this computer as it is now. zone: what the page sees, for a computer that does not say it itself."""
    return collected(country(), clock() or zone)

# The European Economic Area, where reading anything from somebody's device for this needs their yes first, and the United Kingdom, which
# lets statistics go without one only when they do not follow one device, as the code here does; and the rest of Europe with them.
_EUROPE = frozenset(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS LI NO "
    "GB GG JE IM GI CH AD MC SM VA AL BA MK ME RS XK MD UA BY RU TR FO GL AX SJ GF GP MQ RE YT MF".split()
)
_EUROPEAN_ZONES = re.compile(
    r"Europe/.+|Atlantic/(?:Canary|Madeira|Azores|Reykjavik|Faroe|Faeroe|Jan_Mayen)|Asia/(?:Nicosia|Famagusta|Istanbul)|Africa/Ceuta|"
    r"Arctic/.+|America/(?:Cayenne|Guadeloupe|Martinique|Marigot|Nuuk|Godthab)|Indian/(?:Reunion|Mayotte)|"
    r"GB|GB-Eire|Eire|WET|CET|MET|EET|Portugal|Poland|Iceland|Turkey"
)
# These say how far from Greenwich a clock is and not where it stands.
_NOWHERE = re.compile(r"(?:Etc/)?(?:UTC|GMT|UCT|Zulu|Universal|Greenwich)(?:[+-]?\d+)?")


def starts_on(country: str | None, zone: str | None) -> bool:
    """country: two letters, as the computer is set. zone: the time zone the page sees. Off where either of the two is in Europe, and where
    neither says anything; on everywhere else.

    A computer whose country and time zone lie apart, both outside Europe, starts on: settled by the person who makes Clipen on 31 December
    2026."""
    zone = None if not zone or _NOWHERE.fullmatch(zone) else zone
    if country is None and zone is None:
        return False
    return country not in _EUROPE and not (zone and _EUROPEAN_ZONES.fullmatch(zone))


def clock() -> str | None:
    """The time zone this computer is in now: the system's own word for it, since the page may be closed or the person have travelled."""
    if places.WINDOWS:
        import ctypes
        from ctypes import wintypes

        class Zone(ctypes.Structure):
            _fields_ = [
                ("Bias", wintypes.LONG),
                ("StandardName", wintypes.WCHAR * 32),
                ("StandardDate", wintypes.WORD * 8),
                ("StandardBias", wintypes.LONG),
                ("DaylightName", wintypes.WCHAR * 32),
                ("DaylightDate", wintypes.WORD * 8),
                ("DaylightBias", wintypes.LONG),
                ("TimeZoneKeyName", wintypes.WCHAR * 128),
                ("DynamicDaylightTimeDisabled", wintypes.BOOLEAN),
            ]

        try:
            now = Zone()
            ctypes.WinDLL("kernel32").GetDynamicTimeZoneInformation(ctypes.byref(now))
            return now.TimeZoneKeyName or None
        except (AttributeError, OSError):
            return None
    if named := os.environ.get("TZ", "").lstrip(":"):
        return named
    at = os.path.realpath("/etc/localtime")
    return at.split("/zoneinfo/", 1)[1] if "/zoneinfo/" in at else None


def country() -> str | None:
    if sys.platform == "darwin":
        from clipen.usage_shapes import _asked

        named = _asked("/usr/bin/defaults", "read", "-g", "AppleLocale")
    elif places.WINDOWS:
        import ctypes

        buffer = ctypes.create_unicode_buffer(16)
        try:
            found = ctypes.WinDLL("kernel32").GetUserDefaultGeoName(buffer, len(buffer))
        except (AttributeError, OSError):
            found = 0
        named = f"_{buffer.value}" if found else ""
    else:
        named = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    found = re.search(r"_([A-Z]{2})(?![A-Za-z])", named)
    return found[1] if found else None
