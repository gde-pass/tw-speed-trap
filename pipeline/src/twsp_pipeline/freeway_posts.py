"""Freeway rows put back at the kilometre their own text names.

The lists place some freeway cameras tens of kilometres off (國道一號北向66.6公里 in
the 五峰 mountains). The marker check can only drop such a row, and when no other
list has the pole right the camera is gone: 13 were missing from the app until
2026-12, six of them speed cameras. The freeway bureau publishes a post every
100 m (國道百公尺里程樁, data.gov.tw 95016; pipeline/data/freeway_posts.json keeps
every second one), so the text alone says where the camera is.

Only a row that is off its freeway moves. One that stands on it, at another
kilometre than it says, may just as well have its text wrong: it stays where it
is and is reported. The published tag stays too; road_bearing.py corrects it at
the new place."""

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from .freeway_check import parse_marker
from .model import Camera

DEFAULT_PATH = Path("pipeline/data/freeway_posts.json")

# Correct rows stand 80 m from their post in the median and 0.63 km at most (186
# rows, 2026-12); the wrong ones started at 2.3 km.
POST_MAX_KM = 1.0
# Further than this from every post is not on the freeway: on it, the nearest of
# the posts (200 m apart) is at most half that away, plus the carriageway.
OFF_ROAD_KM = 0.2

_KM_PER_DEG_LAT = 110.94


def _planar_km(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    return (lon - lon0) * 111.32 * math.cos(math.radians(lat0)), (lat - lat0) * _KM_PER_DEG_LAT


@dataclass(frozen=True)
class FreewayPosts:
    """Posts per freeway ("1", "3甲"), as (km, lat, lon) in ascending order."""

    roads: dict[str, list[tuple[float, float, float]]]

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> FreewayPosts:
        if not path.exists():
            return cls({})
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls({road: [(km, lat, lon) for km, lat, lon in posts] for road, posts in raw.items()})

    def locate(self, freeway: str, km: float) -> tuple[float, float] | None:
        """The point at `km`, or None when no two posts enclose it."""
        posts = self.roads.get(freeway, [])
        for (km_a, lat_a, lon_a), (km_b, lat_b, lon_b) in zip(posts, posts[1:]):
            if km_a <= km <= km_b:
                share = (km - km_a) / (km_b - km_a)
                return lat_a + share * (lat_b - lat_a), lon_a + share * (lon_b - lon_a)
        return None

    def nearest_km(self, freeway: str, lat: float, lon: float) -> float:
        """Distance from a point to the freeway's nearest post."""
        return min(math.hypot(*_planar_km(p_lat, p_lon, lat, lon)) for _, p_lat, p_lon in self.roads[freeway])


def move_to_posts(cameras: list[Camera], posts: FreewayPosts) -> tuple[list[Camera], list[str]]:
    """Returns the cameras, misplaced freeway rows moved to their post, and one
    line per row that was moved or left in doubt."""
    result: list[Camera] = []
    report: list[str] = []
    for cam in cameras:
        marker = parse_marker(cam.description)
        place = posts.locate(marker[0], marker[2]) if marker else None
        off_km = math.hypot(*_planar_km(cam.lat, cam.lon, *place)) if place else 0.0
        if not marker or not place or off_km <= POST_MAX_KM:
            result.append(cam)
        elif posts.nearest_km(marker[0], cam.lat, cam.lon) <= OFF_ROAD_KM:
            report.append(f"in doubt, kept: {cam.source} {cam.description} is on the freeway, {off_km:.1f} km from its post")
            result.append(cam)
        else:
            report.append(f"moved {off_km:.1f} km: {cam.source} {cam.description} ({cam.lat}, {cam.lon})")
            result.append(replace(cam, lat=round(place[0], 6), lon=round(place[1], 6)))
    return result, report
