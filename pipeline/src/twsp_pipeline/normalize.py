"""Field normalization: free-text 拍攝方向 → bearing, 速限 → int, stable ids."""

import hashlib
import re

# Bearing of the direction of travel being enforced. 「北向南」/「往南」/「南向」
# all mean southbound traffic is photographed → alert users heading ~180°.
# 「X向Y」 is read from the APPROACH side: the rider comes from X, so the
# enforced heading is the opposite of X. For a straight movement (北向南)
# that equals Y; for a turn movement (西往北, 違規左轉 cameras in Kaohsiung's
# tech lists) the rider approaches heading east, not north — storing Y there
# silenced the camera for the rider it photographs and alerted cross traffic.
_DIR_BEARING = {
    "北": 0.0,
    "東北": 45.0,
    "東": 90.0,
    "東南": 135.0,
    "南": 180.0,
    "西南": 225.0,
    "西": 270.0,
    "西北": 315.0,
}

_BOTH_MARKERS = ("雙", "双")

# 「南向北(超速闖紅燈)」: a note that names no direction must not hide the one
# before it. 「往北方向」 is 「往北」.
_NOTE = re.compile(r"[（(][^（()）東西南北雙双]*[)）]")

_FROM_TO = re.compile(r"([東西南北]{1,2})[向往]([東西南北]{1,2})")
_TOWARDS = re.compile(r"[往向]([東西南北]{1,2})")
_BARE = re.compile(r"([東西南北]{1,2})[向行]?")


def parse_bearing(text: str | None) -> float | None:
    """None means 'alert in both directions' — the fail-safe default."""
    if not text:
        return None
    t = re.sub(r"[\s()（）,，、/]", "", _NOTE.sub("", text)).removesuffix("方向")
    if not t:
        return None
    if any(marker in t for marker in _BOTH_MARKERS):
        return None
    m = _FROM_TO.fullmatch(t)
    if m:
        origin = _DIR_BEARING.get(m.group(1))
        return None if origin is None else (origin + 180.0) % 360.0
    m = _TOWARDS.fullmatch(t)
    if m:
        return _DIR_BEARING.get(m.group(1))
    m = _BARE.fullmatch(t)
    if m:
        return _DIR_BEARING.get(m.group(1))
    return None


_FROM_TO_ANY = re.compile(r"([東西南北])[向往]([東西南北])")
_AXIS_ONLY = re.compile(r"(?:南北|北南|東西|西東)向?")


def states_both_directions(text: str | None) -> bool:
    """True when the source says both directions are enforced (雙向, 全向,
    東西南北, 南北向, 北向南、南向北). A blank or unreadable direction is not
    such a statement: its null bearing means "unknown"."""
    if not text:
        return False
    t = re.sub(r"[\s()（）,，、/]", "", text)
    if any(marker in t for marker in (*_BOTH_MARKERS, "全向", "多向", "四向", "東西南北")):
        return True
    if _AXIS_ONLY.fullmatch(t):
        return True
    return len({m.group(1) for m in _FROM_TO_ANY.finditer(t)}) > 1


# 「快車道60\n機慢車道40」, 「台74甲線3.4公里(慢車道速限40公里/小時)」: scooters are
# held to the slow lane, so its limit is the one worth announcing.
_SLOW_LANE = re.compile(r"慢車道(?:速限)?\s*(\d{2,3})")


def slow_lane_limit(text: str | None) -> int | None:
    m = _SLOW_LANE.search(text or "")
    return parse_limit(m.group(1)) if m else None


def parse_limit(text: str | None) -> int | None:
    if not text:
        return None
    t = str(text).strip()
    if "慢車道" in t:
        return slow_lane_limit(t)
    if not t.isdigit():
        return None
    value = int(t)
    return value if 20 <= value <= 130 else None


def make_id(source: str, lat: float, lon: float, bearing: float | None) -> str:
    """Stable id from source + position (~1 m resolution) + bearing. Survives
    reruns; changes only if the camera actually moves."""
    key = f"{source}|{lat:.5f}|{lon:.5f}|{'any' if bearing is None else int(bearing)}"
    return hashlib.sha1(key.encode()).hexdigest()[:12]
