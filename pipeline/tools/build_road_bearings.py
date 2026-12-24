"""Check every directed camera's compass tag against the road it stands on, and
write the corrections to pipeline/data/road_bearings.yaml.

Why: the sources give a camera's enforced direction as a compass word (南向,
往北, 北往南…), and on a numbered road or a long avenue that word is the
direction of the ROUTE, not of the road at the pole. 國道一號 "southbound" runs
due west at km 13.7 and 大度路 "northbound" runs due west for its whole length.
The app alerts a rider whose heading is within 60° of the enforced direction,
so such a camera never spoke to the traffic it photographs (2026-12: 118 of
1,738 directed cameras silent when replayed along the real road).

Usage (offline, when the camera list has grown; nothing here runs weekly):

    curl -LO https://download.geofabrik.de/asia/taiwan-latest.osm.pbf   # ~325 MB
    uv run --project pipeline --with osmium python \\
        pipeline/tools/build_road_bearings.py taiwan-latest.osm.pbf

The rules, in order (`rule` in the output):

- km       國道 rows: kilometre markers grow towards 南/東, so the neighbouring
           marker rows say which way "southbound" really points at the pole.
           Exact, and the only safe reading where the freeway doubles back
           (國道三號 30.1K: northbound traffic heads 143°).
- road     the tag is 45–60° off its road: take the road's own bearing in the
           direction nearest the tag.
- both     anything ambiguous alerts both directions — the fail-safe:
           more than 60° off, "nearest" is a coin toss (大度路: 86° against
           94°); the tag fits a side street but the main road is a numbered
           route, which is where tags name the route (「中華路四段、東華路口」 is
           a 台1 camera although 東華路 happens to point north); or it fits
           only a smaller road the description names as well.

A tag within 45° of its road is left alone. The host road is the numbered road
or street the description names; among several, the important one decides and
a lane (巷, 弄) never speaks for its street.
"""

import argparse
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "app/src/main/assets/cameras.db"
DEFAULT_OUT = ROOT / "pipeline/data/road_bearings.yaml"

KEEP_WITHIN_DEG = 45.0  # tag this close to its road: nothing to correct
NEAREST_WITHIN_DEG = 60.0  # up to here the road direction nearest the tag is unambiguous
HOST_RADIUS_M = 90.0  # how far a named road may be from the geocode
ANY_RADIUS_M = 40.0  # same, when the description names no road OSM knows
CROSS_RADIUS_M = 50.0  # at a junction, other roads this close may be the enforced one
SPREAD_M = 15.0  # both carriageways of one road, but not its next bend
TANGENT_M = 45.0  # the local bearing is measured over ± this much road

RANK = {
    "motorway": 6, "trunk": 5, "primary": 4, "secondary": 3, "tertiary": 2,
    "unclassified": 1, "residential": 1, "living_street": 0, "service": 0,
}
COMPASS = {"北": 0.0, "東": 90.0, "南": 180.0, "西": 270.0}
_CELL = 0.0015

NUMERALS = {n: str(i) for i, n in enumerate(
    "零 一 二 三 四 五 六 七 八 九 十 十一 十二 十三 十四 十五 十六 十七 十八 十九 二十 二十一 二十二 二十三 二十四 二十五 二十六".split())}


@dataclass
class Way:
    kind: str  # highway class without the _link suffix
    link: bool
    name: str
    refs: frozenset[str]
    points: list[tuple[float, float]]  # lat, lon
    numbered: bool = False  # part of a 台N線 / county route


def angle(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360.0


def metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 110_540.0, (a[1] - b[1]) * 111_320.0 * math.cos(math.radians(a[0])))


def street_base(name: str) -> str:
    """Street name without its section number: 中華路四段 -> 中華路."""
    return re.sub(r"(?:[一二三四五六七八九十]+|[0-9]+)段$", "", name.replace("臺", "台"))


def freeway_ref(description: str) -> str | None:
    m = re.search(r"國道\s*([0-9]+|[一二三四五六七八九十]+)\s*號?\s*([甲乙])?", description)
    return NUMERALS.get(m[1], m[1]) + (m[2] or "") if m else None


def numbered_road(description: str) -> str | None:
    """Ref of the provincial/county road a description places the camera on."""
    text = description.replace("臺", "台")
    m = re.search(r"台\s*([0-9]+|[一二三四五六七八九十]+)\s*([甲乙丙丁戊己庚])?\s*(?:線|[0-9.]+\s*[kK])", text)
    if m:
        return NUMERALS.get(m[1], m[1]) + (m[2] or "")
    m = re.search(r"(?:縣道|市道)\s*([0-9]{3})\s*([甲乙丙丁])?|([0-9]{3})\s*([甲乙丙丁])?\s*(?:縣道|市道|線)", text)
    return (m[1] or m[3]) + (m[2] or m[4] or "") if m else None


def is_junction(description: str) -> bool:
    # 和 and 及 only join roads after a road suffix: 和平路 is a street name.
    return re.search(r"[與、/／]|[路街道段巷線]\s*[和及]|[路街]\s*口|交叉|交流道", description) is not None


_KM = re.compile(r"(\d+(?:\.\d+)?)\s*公里")


def freeway_km(description: str) -> float | None:
    m = _KM.search(description)
    return float(m[1]) if m else None


def load_ways(pbf: Path, cameras: list[tuple[float, float]]) -> list[Way]:
    import osmium  # tool-only dependency (uv run --with osmium)

    cells = set()
    for lat, lon in cameras:
        r, c = int(lat // _CELL), int(lon // _CELL)
        cells.update((r + i, c + j) for i in (-1, 0, 1) for j in (-1, 0, 1))
    # 台N線 numbers live on the route relations, almost never on the ways.
    route_refs: dict[int, set[str]] = defaultdict(set)
    for rel in osmium.FileProcessor(str(pbf), osmium.osm.RELATION):
        if rel.tags.get("route") == "road" and rel.tags.get("network", "").startswith("TW") and rel.tags.get("ref"):
            for member in rel.members:
                if member.type == "w":
                    route_refs[member.ref].add(rel.tags["ref"])
    ways: list[Way] = []
    reader = (
        osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY)
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
        .with_filter(osmium.filter.KeyFilter("highway"))
    )
    for way in reader:
        kind = way.tags["highway"]
        link = kind.endswith("_link")
        kind = kind.removesuffix("_link")
        if kind not in RANK:
            continue
        points = [(n.location.lat, n.location.lon) for n in way.nodes if n.location.valid()]
        if len(points) < 2 or not any(cell in cells for cell in _cells_of(points)):
            continue
        refs = route_refs.get(way.id, set()) | set(filter(None, re.split(r"[;,]", way.tags.get("ref", ""))))
        ways.append(Way(kind, link, way.tags.get("name", ""), frozenset(refs), points, way.id in route_refs))
    return ways


def _cells_of(points: list[tuple[float, float]]):
    """Grid cells a polyline crosses; long segments are stepped through."""
    for (a, b), (c, d) in zip(points, points[1:]):
        n = max(1, int(max(abs(a - c), abs(b - d)) / _CELL) + 1)
        for i in range(n + 1):
            yield int((a + (c - a) * i / n) // _CELL), int((b + (d - b) * i / n) // _CELL)


class RoadIndex:
    def __init__(self, ways: list[Way]):
        self.ways = ways
        self.cells: dict[tuple[int, int], set[int]] = defaultdict(set)
        for k, way in enumerate(ways):
            for cell in _cells_of(way.points):
                self.cells[cell].add(k)

    def near(self, lat: float, lon: float, radius: float) -> list[tuple[float, float, Way]]:
        """(distance, local bearing in drawing order, way), nearest first."""
        r, c = int(lat // _CELL), int(lon // _CELL)
        found: set[int] = set()
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                found |= self.cells.get((r + i, c + j), set())
        hits = []
        for k in found:
            distance, local = local_bearing(self.ways[k].points, lat, lon)
            if distance <= radius:
                hits.append((distance, local, self.ways[k]))
        return sorted(hits, key=lambda h: h[0])


def local_bearing(points: list[tuple[float, float]], lat: float, lon: float) -> tuple[float, float]:
    """Distance from the point to the polyline, and the polyline's bearing
    there measured over ±TANGENT_M so one kinked vertex cannot decide it."""
    kx, ky = 111_320.0 * math.cos(math.radians(lat)), 110_540.0
    flat = [((lo - lon) * kx, (la - lat) * ky) for la, lo in points]
    along, best, at = [0.0], math.inf, 0.0
    for (x1, y1), (x2, y2) in zip(flat, flat[1:]):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / (length * length)))
        distance = math.hypot(x1 + t * dx, y1 + t * dy)
        if distance < best:
            best, at = distance, along[-1] + t * length
        along.append(along[-1] + length)

    def position(s: float) -> tuple[float, float]:
        s = max(0.0, min(along[-1], s))
        for i in range(1, len(along)):
            if s <= along[i] or i == len(along) - 1:
                span = along[i] - along[i - 1]
                t = 0.0 if span == 0 else (s - along[i - 1]) / span
                (x1, y1), (x2, y2) = flat[i - 1], flat[i]
                return x1 + t * (x2 - x1), y1 + t * (y2 - y1)
        raise AssertionError("polyline with fewer than two points")

    (xa, ya), (xb, yb) = position(at - TANGENT_M), position(at + TANGENT_M)
    return best, math.degrees(math.atan2(xb - xa, yb - ya)) % 360.0


Hit = tuple[float, float, Way]  # distance, local bearing, way


@dataclass
class Hosts:
    """The road(s) a camera can be enforcing."""

    how: str  # freeway, named, any (what runs past the pole), none
    roads: list[Hit]
    minor: list[Hit]  # named too, but a lane or far less important than `roads`


def host_roads(index: RoadIndex, lat: float, lon: float, description: str) -> Hosts:
    """The ones its description names, else whatever runs past the pole."""
    near = index.near(lat, lon, HOST_RADIUS_M)
    text = description.replace("臺", "台")
    freeway = freeway_ref(description)
    if freeway is not None:
        motorways = [h for h in near if h[2].kind == "motorway" and not h[2].link]
        hosts = [h for h in motorways if freeway in h[2].refs] or motorways
        if not hosts:
            return Hosts("none", [], [])
        return Hosts("freeway", [h for h in hosts if h[0] <= hosts[0][0] + SPREAD_M], [])

    ref = numbered_road(description)
    roads: dict[str, list[Hit]] = defaultdict(list)
    for hit in near:
        name = street_base(hit[2].name)
        if ref is not None and ref in hit[2].refs:
            roads["ref " + ref].append(hit)
        elif len(name) >= 2 and name in text:
            roads[name].append(hit)
    lanes = {name: hits for name, hits in roads.items() if re.search(r"[巷弄]", name)}
    if len(lanes) < len(roads):
        roads = {name: hits for name, hits in roads.items() if name not in lanes}
    else:
        lanes = {}
    if not roads:
        hosts = [h for h in near if h[0] <= ANY_RADIUS_M and h[2].kind != "service"]
        return Hosts("any" if hosts else "none", hosts, [])

    # Each named road is judged where it passes the pole, carriageways before
    # ramps; its next bend 60 m away says nothing about the traffic here.
    hosts = []
    for hits in roads.values():
        main = [h for h in hits if not h[2].link] or hits
        hosts += [h for h in main if h[0] <= main[0][0] + SPREAD_M]
    top = max(RANK[h[2].kind] for h in hosts)
    minor = [h for h in hosts if RANK[h[2].kind] < top - 1] + [h for hits in lanes.values() for h in hits]
    if is_junction(description):
        # The other road of a junction may go unnamed or be spelled differently
        # in OSM; if it is of the same importance the tag may well mean it.
        hosts += [h for h in near if h[0] <= CROSS_RADIUS_M and not h[2].link and RANK[h[2].kind] <= top]
    return Hosts("named", [h for h in hosts if RANK[h[2].kind] >= top - 1], minor)


def nearest_direction(axis: float, towards: float) -> float:
    return axis if angle(axis, towards) <= 90.0 else (axis + 180.0) % 360.0


def increasing_km(marker_rows: list[tuple[float, float, float]], km: float, lat: float, lon: float, axis: float) -> float | None:
    """Road direction in which the kilometre markers grow at this pole, voted
    by up to three neighbouring marker rows whose straight-line distance is
    consistent with the kilometre gap; None unless they all agree."""
    votes = []
    for other_km, other_lat, other_lon in marker_rows:
        gap = other_km - km
        if not 0.25 <= abs(gap) <= 12.0:
            continue
        chord = metres((lat, lon), (other_lat, other_lon)) / 1000.0
        if not 0.5 * abs(gap) <= chord <= 1.05 * abs(gap) + 0.15:
            continue
        towards = bearing((lat, lon), (other_lat, other_lon))
        votes.append((abs(gap), towards if gap > 0 else (towards + 180.0) % 360.0))
    signs = {1 if angle(axis, v) < 60.0 else -1 if angle(axis, v) > 120.0 else 0 for _, v in sorted(votes)[:3]}
    if signs == {1}:
        return axis
    if signs == {-1}:
        return (axis + 180.0) % 360.0
    return None


def decide(
    index: RoadIndex,
    markers: dict[str, list[tuple[float, float, float]]],
    camera: tuple[float, float, float, str],
) -> tuple[str, int | None, float] | None:
    """(rule, corrected bearing or None for both directions, degrees off) for
    a (lat, lon, tag, description) camera; None when the tag stands."""
    lat, lon, tag, description = camera
    hosts = host_roads(index, lat, lon, description)
    if not hosts.roads:
        return None
    if hosts.how == "freeway":
        axis = hosts.roads[0][1]
        named = re.search(r"([東西南北])向", description)
        ref, km = freeway_ref(description), freeway_km(description)
        if named and km is not None:
            grows = increasing_km(markers.get(ref, []), km, lat, lon, axis)
            if grows is not None:
                exact = grows if named[1] in "南東" else (grows + 180.0) % 360.0
                off = angle(exact, tag)
                return ("km", round(exact) % 360, off) if off > KEEP_WITHIN_DEG else None
        if named and angle(COMPASS[named[1]], tag) > 90.0:
            return "both", None, angle(COMPASS[named[1]], tag)  # the row contradicts itself

    def off_tag(hit: Hit) -> float:
        return min(angle(hit[1], tag), 180.0 - angle(hit[1], tag))

    best = min(hosts.roads, key=off_tag)
    off = off_tag(best)
    if off <= KEEP_WITHIN_DEG:
        route = next((h for h in hosts.roads if h[2].numbered and RANK[h[2].kind] >= RANK[best[2].kind]), None)
        if route is None or best[2].numbered or off_tag(route) <= KEEP_WITHIN_DEG:
            return None
        return "both", None, off_tag(route)
    if hosts.how == "any" and off <= NEAREST_WITHIN_DEG:
        return None  # no named road to blame: only an unmistakable mismatch counts
    if off <= NEAREST_WITHIN_DEG and not any(off_tag(h) <= KEEP_WITHIN_DEG for h in hosts.minor):
        return "road", round(nearest_direction(best[1], tag)) % 360, off
    return "both", None, off


HEADER = """\
# Enforced directions corrected against the road itself. GENERATED by
# pipeline/tools/build_road_bearings.py from the OpenStreetMap Taiwan extract —
# see that file for the rules; review the diff, do not edit by hand.
#
# tag:     the compass direction the source publishes (degrees)
# bearing: the direction the enforced traffic really travels at the pole;
#          null = alert both directions (the tag cannot be resolved)
# off:     how far the tag is from the road, degrees
#
# road_bearing.py applies an entry to a camera with the same tag within
# 30 m; an entry that matches nothing is reported by the weekly build.
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pbf", type=Path, help="taiwan-latest.osm.pbf from download.geofabrik.de")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="camera database to check")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--extract-date", default="unknown", help="date of the OSM extract, recorded in the output")
    args = parser.parse_args(argv)

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(cameras)")}
    tag_column = "COALESCE(tag_bearing, bearing)" if "tag_bearing" in columns else "bearing"
    rows = conn.execute(
        f"SELECT lat, lon, {tag_column}, description FROM cameras WHERE type != 'section' ORDER BY id"  # noqa: S608
    ).fetchall()
    conn.close()
    directed = [r for r in rows if r[2] is not None]
    index = RoadIndex(load_ways(args.pbf, [(r[0], r[1]) for r in directed]))
    print(f"{len(directed)} directed cameras, {len(index.ways)} ways near them", file=sys.stderr)

    markers: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
    for lat, lon, _, description in rows:
        ref, km = freeway_ref(description), freeway_km(description)
        if ref is not None and km is not None:
            markers[ref].append((km, lat, lon))

    entries, stats = [], Counter()
    for lat, lon, tag, description in directed:
        verdict = decide(index, markers, (lat, lon, tag, description))
        stats[verdict[0] if verdict else "tag stands"] += 1
        if verdict:
            rule, corrected, off = verdict
            entries.append((lat, lon, int(tag), corrected, rule, round(off), " ".join(description.split())))
    entries.sort(key=lambda e: (e[0], e[1], e[2]))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(HEADER)
        f.write(f"osm_extract: {args.extract_date}\nexamined: {len(directed)}\ncorrections:\n")
        for lat, lon, tag, corrected, rule, off, place in entries:
            value = "null" if corrected is None else corrected
            quoted = place.replace("\\", "\\\\").replace('"', '\\"')
            f.write(f'  - {{lat: {lat}, lon: {lon}, tag: {tag}, bearing: {value}, rule: {rule}, off: {off}, place: "{quoted}"}}\n')
    print(f"{dict(stats)} -> {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
