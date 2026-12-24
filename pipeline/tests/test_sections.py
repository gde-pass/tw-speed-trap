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


def test_every_shipped_section_is_complete():
    shipped = Path(__file__).resolve().parents[1] / "data/sections.yaml"
    sections, cameras = load_sections(shipped, "2026-12-25")
    ids = [s.id for s in sections]
    assert len(ids) == len(set(ids)) >= 45
    assert {"guanyin-tunnel-nb", "gufeng-nb"} <= set(ids)
    assert all(cam.bearing is not None for cam in cameras)
