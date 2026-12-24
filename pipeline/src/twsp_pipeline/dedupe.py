"""Proximity deduplication across sources.

The same physical camera can appear in the national set and a
source-specific set — sometimes even under a different type (a 7320 speed
camera that a municipal dataset lists as red-light or tech enforcement).
The earliest source in the input list wins, so callers order sources by
priority (richest data first). Rules, all requiring compatible bearings:

- same type, same source: duplicates within RADIUS_M (one agency listing
  one pole twice with GPS jitter);
- same type, different sources: duplicates within CROSS_SOURCE_RADIUS_M —
  two agencies geocoding the same device disagree by more than one agency's
  own jitter; when both rows carry a bearing (and they agree) the radius
  widens to CROSS_SOURCE_DIRECTED_RADIUS_M: 臺中 83881 and 7320 describe the
  same pole word for word up to ~120 m apart (21 of 224 rows in 2026-10),
  and a directed twin cannot be the opposite-direction device of a junction;
- same type, different sources, same place text: duplicates within
  SAME_TEXT_RADIUS_M — two agencies that describe the pole in the same words
  mean the same pole, however far apart they geocoded it (29 of them in
  2026-12, up to 287 m, each announced twice);
- different types (fixed/red_light/tech only), different sources: duplicates
  within CROSS_TYPE_RADIUS_M — tight, because nearby distinct devices of
  different types genuinely exist at intersections.

What the winner takes over from the duplicate it absorbs, always towards the
rider's safety:

- the speed limit when it has none, or when the duplicate's is lower: two
  agencies disagreeing on a limit, or a slow lane (慢車道 40, where scooters
  ride) absorbed by its fast lane (快車道 50), must announce the lower one;
- "both directions" when the duplicate says so in words (雙向) and no other
  row covers the opposite direction: 6 poles in 2026-12 were listed 雙向 by the
  county and one-way by the national set, and stayed silent the other way.

A null bearing itself is never narrowed by another source's claim.
"""

import math
import re
import unicodedata
from collections import Counter, defaultdict

from .model import Camera

RADIUS_M = 30.0
CROSS_SOURCE_RADIUS_M = 45.0
CROSS_SOURCE_DIRECTED_RADIUS_M = 120.0
CROSS_TYPE_RADIUS_M = 15.0
SAME_TEXT_RADIUS_M = 300.0
_MIN_TEXT = 4  # characters left after normalising; less names no place
_CELL_DEG = 0.0012  # ~120 m at 24°N; guarantees a 120 m neighbour is within the 3x3 block

_M_PER_DEG_LAT = 110_540.0
_M_PER_DEG_LON_EQ = 111_320.0

_CROSS_TYPE_MERGEABLE = {"fixed", "red_light", "tech"}


def _distance_m(a: Camera, b: Camera) -> float:
    # Equirectangular approximation — plenty at 30 m scales.
    dy = (a.lat - b.lat) * _M_PER_DEG_LAT
    dx = (a.lon - b.lon) * _M_PER_DEG_LON_EQ * math.cos(math.radians(a.lat))
    return math.hypot(dx, dy)


def _bearings_compatible(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return True
    diff = abs(a - b) % 360.0
    return min(diff, 360.0 - diff) <= 45.0


def _duplicate_kind(cam: Camera, kept: Camera) -> str | None:
    """Why `cam` duplicates already-kept `kept`, or None if it does not."""
    if not _bearings_compatible(cam.bearing, kept.bearing):
        return None
    distance = _distance_m(cam, kept)
    if cam.type == kept.type:
        # A winner widened by an earlier twin still recognises the third
        # agency's row by the tag it carried.
        kept_tag = kept.bearing if kept.bearing is not None else kept.tag_bearing
        if cam.source == kept.source:
            limit = RADIUS_M
        elif cam.bearing is not None and kept_tag is not None and _bearings_compatible(cam.bearing, kept_tag):
            limit = CROSS_SOURCE_DIRECTED_RADIUS_M
        else:
            limit = CROSS_SOURCE_RADIUS_M
        return "same_type" if distance <= limit else None
    if (
        cam.source != kept.source
        and cam.type in _CROSS_TYPE_MERGEABLE
        and kept.type in _CROSS_TYPE_MERGEABLE
        and distance <= CROSS_TYPE_RADIUS_M
    ):
        return "cross_type"
    return None


def inherit_limit(winner: Camera, loser: Camera) -> None:
    """The lower of the two limits: announcing 40 where 50 applies costs a
    rider nothing, the reverse costs a fine."""
    limits = [limit for limit in (winner.speed_limit, loser.speed_limit) if limit is not None]
    winner.speed_limit = min(limits, default=None)


def _opposite(a: float, b: float) -> bool:
    diff = abs(a - b) % 360.0
    return min(diff, 360.0 - diff) >= 135.0


# When one source lists the same pole several times (基隆 emits one row per
# violation category at identical position+bearing), the rows share a make_id.
# One physical device gets one alert: keep the most informative type.
_TYPE_PRIORITY = {"fixed": 0, "red_light": 1, "mobile": 2, "tech": 3, "other": 4}


def collapse_id_duplicates(cameras: list[Camera]) -> tuple[list[Camera], Counter]:
    kept: dict[str, Camera] = {}
    dropped: Counter = Counter()
    for cam in cameras:
        other = kept.get(cam.id)
        if other is None:
            kept[cam.id] = cam
        else:
            loser = max(other, cam, key=lambda c: _TYPE_PRIORITY.get(c.type, 9))
            winner = other if loser is cam else cam
            inherit_limit(winner, loser)
            kept[cam.id] = winner
            dropped[f"same_device:{loser.source}:{loser.type}"] += 1
    return list(kept.values()), dropped


def place_text(description: str) -> str:
    """The words of a description that name the place, without the spelling
    habits that differ between agencies: 台/臺, the leading county and
    township, punctuation, 口/處/前 endings, order of the parenthesised part."""
    text = unicodedata.normalize("NFKC", description).replace("台", "臺").strip()
    text = re.sub(r"^[一-鿿]{2}[市縣]", "", text).strip()
    text = re.sub(r"^[一-鿿]{1,3}[區鄉鎮市]\s*", "", text)
    parts = []
    for part in re.split(r"[()〈〉<>]", text):
        part = re.sub(r"[\s,，、。~\-—\[\]]", "", part).upper()
        parts.append(re.sub(r"(?:路口|街口|口|處|旁|前)$", "", part))
    return "|".join(sorted(p for p in parts if p))


def _widen(winner: Camera, near: list[Camera]) -> bool:
    """Makes a one-way winner alert both directions, unless the opposite
    direction already has its own row on this pole."""
    tag = winner.bearing
    if tag is None:
        return False
    for other in near:
        if (
            other.bearing is not None
            and _opposite(other.bearing, tag)
            and _distance_m(other, winner) <= CROSS_SOURCE_RADIUS_M
        ):
            return False
    winner.tag_bearing = tag
    winner.bearing = None
    return True


def dedupe(cameras: list[Camera]) -> tuple[list[Camera], Counter]:
    kept: list[Camera] = []
    dropped: Counter = Counter()
    grid: dict[tuple[int, int], list[Camera]] = defaultdict(list)
    by_text: dict[tuple[str, str, str], list[Camera]] = defaultdict(list)

    for cam in cameras:
        cell = (int(cam.lat // _CELL_DEG), int(cam.lon // _CELL_DEG))
        near = [
            other for dr in (-1, 0, 1) for dc in (-1, 0, 1) for other in grid.get((cell[0] + dr, cell[1] + dc), ())
        ]
        # The nearest one: a pole 100 m up the road is also "a duplicate" under
        # the wide directed radius, and must not take what belongs to the twin.
        duplicate_of, kind = min(
            ((other, k) for other in near if (k := _duplicate_kind(cam, other))),
            key=lambda found: _distance_m(cam, found[0]),
            default=(None, None),
        )
        text = (cam.type, cam.city.replace("台", "臺"), place_text(cam.description))
        if duplicate_of is None and len(text[2]) >= _MIN_TEXT:
            duplicate_of = next(
                (
                    other
                    for other in by_text[text]
                    if other.source != cam.source
                    and _bearings_compatible(cam.bearing, other.bearing)
                    and _distance_m(cam, other) <= SAME_TEXT_RADIUS_M
                ),
                None,
            )
            kind = "same_text"
        if duplicate_of:
            if kind == "cross_type":
                dropped[f"cross_type:{cam.source}:{cam.type}->{duplicate_of.source}:{duplicate_of.type}"] += 1
            elif kind == "same_text":
                dropped[f"same_text:{cam.source}->{duplicate_of.source}"] += 1
            else:
                dropped[f"{cam.source}->{duplicate_of.source}"] += 1
            inherit_limit(duplicate_of, cam)
            if cam.explicit_both and _widen(duplicate_of, near):
                dropped[f"widened_to_both:{duplicate_of.source}"] += 1
        else:
            grid[cell].append(cam)
            by_text[text].append(cam)
            kept.append(cam)
    return kept, dropped
