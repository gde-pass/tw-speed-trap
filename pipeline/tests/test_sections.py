import math
import sqlite3
from pathlib import Path

import pytest
from twsp_pipeline.model import Camera
from twsp_pipeline.emit import write_sqlite
from twsp_pipeline.sections import suppress_section_hint_points, SectionConfigError, load_sections

VALID = """
sections:
  - id: test-nb
    name: 測試區間 北向
    speed_limit_kmh: 90
    length_m: 12900
    entry: { lat: 24.10, lon: 120.65, bearing_deg: 0 }
    exit:  { lat: 24.20, lon: 120.65, bearing_deg: 0 }
"""


def test_load_valid_sections(tmp_path):
    path = tmp_path / "sections.yaml"
    path.write_text(VALID, encoding="utf-8")
    sections, cameras = load_sections(path, "2026-08-11")
    assert len(sections) == 1
    assert sections[0].length_m == 12900
    assert [c.id for c in cameras] == ["sec-test-nb-entry", "sec-test-nb-exit"]
    assert all(c.type == "section" for c in cameras)
    assert cameras[0].section_role == "start"
    assert cameras[1].section_role == "end"


def test_missing_file_is_empty(tmp_path):
    sections, cameras = load_sections(tmp_path / "absent.yaml", "2026-08-11")
    assert sections == [] and cameras == []


def test_empty_sections_key(tmp_path):
    path = tmp_path / "sections.yaml"
    path.write_text("sections: []\n", encoding="utf-8")
    assert load_sections(path, "2026-08-11") == ([], [])


def test_invalid_section_fails_loudly(tmp_path):
    path = tmp_path / "sections.yaml"
    path.write_text("sections:\n  - id: broken\n", encoding="utf-8")
    with pytest.raises(SectionConfigError):
        load_sections(path, "2026-08-11")


def test_sections_written_to_sqlite(tmp_path):
    path = tmp_path / "sections.yaml"
    path.write_text(VALID, encoding="utf-8")
    sections, cameras = load_sections(path, "2026-08-11")
    db = tmp_path / "cameras.db"
    write_sqlite(cameras, db, "2026-08-11", sections)
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT id, speed_limit, length_m FROM sections").fetchall()
    endpoint_roles = conn.execute("SELECT section_id, section_role FROM cameras ORDER BY id").fetchall()
    conn.close()
    assert rows == [("test-nb", 90, 12900.0)]
    assert endpoint_roles == [("test-nb", "start"), ("test-nb", "end")]


def test_suppress_section_hint_points_uses_corridor_not_endpoints():
    entry = Camera(id="sec-x-entry", lat=24.20000, lon=120.56000, type="section",
                   speed_limit=50, bearing=None, city="臺中市", description="向上路",
                   source="curated:sections.yaml", last_seen="2026-08-11",
                   section_id="x", section_role="start")
    exit_ = Camera(id="sec-x-exit", lat=24.20000, lon=120.59000, type="section",
                   speed_limit=50, bearing=None, city="臺中市", description="向上路",
                   source="curated:sections.yaml", last_seen="2026-08-11",
                   section_id="x", section_role="end")
    def cam(i, lat, lon, desc, source="gov.tw:7320"):
        return Camera(id=i, lat=lat, lon=lon, type="fixed", speed_limit=50,
                      bearing=None, city="臺中市", description=desc,
                      source=source, last_seen="2026-08-11")
    midway_hint = cam("a", 24.20100, 120.57500, "向上路6段與中興路口至自立路口")  # ~110 m off mid-corridor
    far_hint = cam("b", 24.25000, 120.57500, "甲路至乙路")  # ~5.5 km away
    near_plain = cam("c", 24.20050, 120.57500, "向上路六段99號前")  # no 至 -> stays
    other_source = cam("d", 24.20100, 120.57500, "某路至某路", source="gov.tw:170673")
    kept, dropped = suppress_section_hint_points(
        [midway_hint, far_hint, near_plain, other_source], [entry, exit_], "gov.tw:7320"
    )
    assert [c.id for c in kept] == ["b", "c", "d"]
    assert sum(dropped.values()) == 1
    assert any("中興路口" in k for k in dropped)


def _endpoint(section, role, lat, lon):
    return Camera(id=f"sec-{section}-{role}", lat=lat, lon=lon, type="section", speed_limit=70, bearing=None,
                  city="宜蘭縣", description="觀音隧道", source="curated:sections.yaml", last_seen="2026-12-25",
                  section_id=section, section_role=role)


def test_a_two_way_zone_curated_one_way_is_reported():
    hint = Camera(id="h", lat=24.433311, lon=121.77481, type="fixed", speed_limit=70, bearing=None, city="宜蘭縣",
                  description="台9線129k+404m至136k+883m(觀音隧道)", source="gov.tw:7320", last_seen="2026-12-25",
                  explicit_both=True)
    south = [_endpoint("sb", "start", 24.436071, 121.774289), _endpoint("sb", "end", 24.36825, 121.779618)]
    north = [_endpoint("nb", "start", 24.368147, 121.780031), _endpoint("nb", "end", 24.436143, 121.774635)]
    kept, dropped = suppress_section_hint_points([hint], south, "gov.tw:7320")
    assert not kept and any(k.startswith("section_curated_one_way_only") for k in dropped)
    kept, dropped = suppress_section_hint_points([hint], south + north, "gov.tw:7320")
    assert not kept and not any(k.startswith("section_curated_one_way_only") for k in dropped)


def _zone_row(id, lat, lon, description, source="gov.tw:7320"):
    return Camera(id=id, lat=lat, lon=lon, type="fixed", speed_limit=70, bearing=None, city="花蓮縣",
                  description=description, source=source, last_seen="2026-12-26", zone_row=True)


def test_a_flagged_row_goes_whatever_its_text_or_source():
    zone = [_endpoint("sb", "start", 24.281663, 121.746012), _endpoint("sb", "end", 24.248183, 121.714880)]
    mid_bore = _zone_row("a", 24.266958, 121.7247, "蘇花改中仁隧道")  # 600 m from the straight line, no 至
    other_list = _zone_row("b", 24.2650, 121.7310, "台三線51.7K健康路口至50.5K新龍路口", source="gov.tw:25935")
    kept, dropped = suppress_section_hint_points([mid_bore, other_list], zone, "gov.tw:7320")
    assert not kept
    assert sum(k.startswith("section_hint_suppressed:") for k in dropped) == 2


def test_a_flagged_row_without_a_section_stays_and_is_reported():
    """27 zones were announced as one camera for a year and nothing said so."""
    zone = [_endpoint("sb", "start", 24.281663, 121.746012), _endpoint("sb", "end", 24.248183, 121.714880)]
    lonely = _zone_row("c", 23.0, 120.4, "台3線82.2公里至84.3公里")
    kept, dropped = suppress_section_hint_points([lonely], zone, "gov.tw:7320")
    assert kept == [lonely]
    assert dropped == {"section_missing:台3線82.2公里至84.3公里": 1}


SHIPPED = Path(__file__).resolve().parents[1] / "data/sections.yaml"


def _shipped_zones():
    sections, cameras = load_sections(SHIPPED, "2026-12-26")
    ends = {(cam.section_id, cam.section_role): cam for cam in cameras}
    return [(s, ends[s.id, "start"], ends[s.id, "end"]) for s in sections]


def _metres(a, b):
    return math.hypot((a.lat - b.lat) * 110_540, (a.lon - b.lon) * 111_320 * math.cos(math.radians(a.lat)))


def test_every_shipped_section_is_complete():
    sections, cameras = load_sections(SHIPPED, "2026-12-26")
    ids = [s.id for s in sections]
    assert len(ids) == len(set(ids)) >= 96
    assert {"guanyin-tunnel-nb", "gufeng-nb", "tai9-beiyi-56-sb", "tai9-beiyi-56-nb"} <= set(ids)
    assert all(cam.bearing is not None for cam in cameras)


def test_a_shipped_section_is_never_shorter_than_the_straight_line():
    """length_m is the road between the two gantries: a typo in either shows here
    (金門大橋 carried a length 28 % too long until 2026-12, the other way round)."""
    for section, entry, exit_ in _shipped_zones():
        straight = _metres(entry, exit_)
        assert straight * 0.995 <= section.length_m, section.id
        assert section.length_m <= straight * 5, section.id


# 偵測長度 in the police's own tables: 苗栗 2025-11-14, 新竹縣 2025-08-25, 高雄
# 2024-11-27 (addresses in sections.yaml). 縣道140 卓蘭 and 台3 獅潭 are further off
# and wait for a list that only answers from Taiwan.
OFFICIAL_M = {
    "tai61-tongxiao-nb": 7040, "tai61-tongxiao-sb": 8025,
    "tai13a-8-sb": 1139, "tai13a-8-nb": 1137, "tai13a-9-sb": 1207, "tai13a-9-nb": 1210,
    "r140-sanyi-eb": 746, "r140-sanyi-wb": 748,
    "tai3-sanwan-sb": 4765, "tai3-sanwan-nb": 4765,
    "tai3-emei-sb": 2107.9, "tai3-emei-nb": 2103.8,
    "tai3-neimen-sb": 2831.1, "tai3-neimen-nb": 2858.8,
    "r182-neimen-eb": 2884.7, "r182-neimen-wb": 2877.2,
    "songyi-sb": 1307.7, "songyi-nb": 1298.9,
}


def test_a_shipped_section_is_as_long_as_the_police_say():
    """A simulated ride finds a zone wherever this file puts it, so only an outside
    number shows a wrong end (台61 通霄 stood up to 840 m off from v1.0.2 to 2026-12)."""
    lengths = {section.id: section.length_m for section, _, _ in _shipped_zones()}
    for id, official in OFFICIAL_M.items():
        assert abs(lengths[id] - official) <= max(60, official * 0.025), id


def test_no_two_shipped_sections_start_together_for_the_same_traffic():
    """The tracker enters the nearest gantry within 60 m whose direction fits, so
    two such entries would make it guess (中仁隧道 and 臺9丁線 started 56 m apart)."""
    zones = _shipped_zones()
    for i, (a, a_entry, _) in enumerate(zones):
        for b, b_entry, _ in zones[i + 1 :]:
            turn = abs((a_entry.bearing - b_entry.bearing + 180) % 360 - 180)
            assert turn > 120 or _metres(a_entry, b_entry) > 120, (a.id, b.id)
