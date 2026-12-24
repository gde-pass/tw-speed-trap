"""Replaces a camera's compass tag by the direction its road really runs.

A source's 「南向」 on a numbered road is the direction of the route, not of the
road at the pole: 國道一號 southbound runs due west at km 13.7. The app compares
the rider's GPS heading with this bearing, so a camera whose tag is more than
60° off its road is silent for exactly the traffic it photographs.

The corrections are worked out offline from OpenStreetMap by
tools/build_road_bearings.py and committed as data/road_bearings.yaml; this
module only applies them, which keeps the weekly build deterministic and free
of a 325 MB map download.

They are applied after dedupe on purpose: the dedupe and freeway rules compare
the tags of two agencies, and both must still be tags then. The tag itself is
kept in `Camera.tag_bearing`, so a source served from the previous snapshot
goes through the same comparisons next week as a freshly parsed one."""

import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .model import Camera

# An upstream re-geocode by a few metres must not lose the correction; the
# opposite carriageway or the next pole must not inherit it either, but those
# carry another tag or stand further away.
MATCH_RADIUS_M = 30.0
# Two rows of one pole ("northbound" and "southbound") that both became
# "either direction" are one alert, not two.
SAME_POLE_M = 30.0

_M_PER_DEG_LAT = 110_540.0
_M_PER_DEG_LON_EQ = 111_320.0
_CELL_DEG = 0.001


class RoadBearingError(ValueError):
    pass


@dataclass(frozen=True)
class Correction:
    lat: float
    lon: float
    tag: float
    bearing: float | None  # None = alert both directions
    place: str


def load_corrections(path: Path) -> tuple[list[Correction], int]:
    """(corrections, number of directed cameras the table was built from)."""
    if not path.exists():
        return [], 0
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    corrections = []
    for entry in payload.get("corrections") or []:
        try:
            bearing = entry["bearing"]
            corrections.append(
                Correction(
                    lat=float(entry["lat"]),
                    lon=float(entry["lon"]),
                    tag=float(entry["tag"]),
                    bearing=None if bearing is None else float(bearing) % 360.0,
                    place=str(entry.get("place", "")),
                )
            )
        except (KeyError, TypeError, ValueError) as e:
            raise RoadBearingError(f"invalid road bearing entry {entry!r}: {e}") from e
    return corrections, int(payload.get("examined") or 0)


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat1 - lat2) * _M_PER_DEG_LAT
    dx = (lon1 - lon2) * _M_PER_DEG_LON_EQ * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return math.floor(lat / _CELL_DEG), math.floor(lon / _CELL_DEG)


def apply_road_bearings(
    cameras: list[Camera], corrections: list[Correction]
) -> tuple[list[Camera], Counter, list[Correction]]:
    """Returns (cameras, counts per outcome, corrections that matched nothing)."""
    index: dict[tuple[int, int], list[Correction]] = {}
    for correction in corrections:
        index.setdefault(_cell(correction.lat, correction.lon), []).append(correction)

    stats: Counter = Counter()
    used: set[Correction] = set()
    for cam in cameras:
        # A row a twin already widened keeps its tag: its entry, if any, is
        # not lost upstream, there is just nothing left to correct.
        tag = cam.bearing if cam.bearing is not None else cam.tag_bearing
        if tag is None or cam.type == "section":
            continue
        row, col = _cell(cam.lat, cam.lon)
        candidates = [
            (distance, correction)
            for dr in (-1, 0, 1)
            for dc in (-1, 0, 1)
            for correction in index.get((row + dr, col + dc), ())
            if correction.tag == tag
            and (distance := _distance_m(cam.lat, cam.lon, correction.lat, correction.lon)) <= MATCH_RADIUS_M
        ]
        if not candidates:
            continue
        _, correction = min(candidates, key=lambda c: c[0])
        used.add(correction)
        if cam.bearing is None:
            continue
        cam.tag_bearing = cam.bearing
        cam.bearing = correction.bearing
        stats["both directions" if correction.bearing is None else "road direction"] += 1

    kept, merged = _merge_same_pole(cameras)
    if merged:
        stats["same pole merged"] += merged
    return kept, stats, [c for c in corrections if c not in used]


def _merge_same_pole(cameras: list[Camera]) -> tuple[list[Camera], int]:
    """Drops a row that became "both directions" beside another such row of
    the same type; the survivor already alerts everyone the dropped one did."""
    survivors: dict[tuple[int, int], list[Camera]] = {}
    kept: list[Camera] = []
    merged = 0
    for cam in cameras:
        if cam.tag_bearing is None or cam.bearing is not None:
            kept.append(cam)
            continue
        row, col = _cell(cam.lat, cam.lon)
        twin = next(
            (
                other
                for dr in (-1, 0, 1)
                for dc in (-1, 0, 1)
                for other in survivors.get((row + dr, col + dc), ())
                if other.type == cam.type and _distance_m(cam.lat, cam.lon, other.lat, other.lon) <= SAME_POLE_M
            ),
            None,
        )
        if twin is None:
            survivors.setdefault((row, col), []).append(cam)
            kept.append(cam)
            continue
        merged += 1
        limits = [limit for limit in (twin.speed_limit, cam.speed_limit) if limit is not None]
        twin.speed_limit = min(limits, default=None)
    return kept, merged
