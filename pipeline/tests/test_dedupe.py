from twsp_pipeline.dedupe import collapse_id_duplicates, dedupe
from twsp_pipeline.model import Camera


def cam(id_, lat, lon, type_="fixed", bearing=None, source="gov.tw:7320"):
    return Camera(
        id=id_,
        lat=lat,
        lon=lon,
        type=type_,
        speed_limit=50,
        bearing=bearing,
        city="臺中市",
        description=f"pole {id_}",
        source=source,
        last_seen="2026-08-11",
    )


BASE_LAT, BASE_LON = 24.147, 120.673
DEG_10M_LAT = 10 / 110_540  # ~10 m in latitude degrees


def test_nearby_same_type_deduped_first_wins():
    a = cam("a", BASE_LAT, BASE_LON, source="gov.tw:13940")
    b = cam("b", BASE_LAT + DEG_10M_LAT, BASE_LON)
    kept, dropped = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]
    assert dropped["gov.tw:7320->gov.tw:13940"] == 1


def test_far_apart_kept():
    a = cam("a", BASE_LAT, BASE_LON)
    b = cam("b", BASE_LAT + 10 * DEG_10M_LAT, BASE_LON)  # ~100 m
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_different_type_kept():
    a = cam("a", BASE_LAT, BASE_LON, type_="fixed")
    b = cam("b", BASE_LAT, BASE_LON, type_="red_light")
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_opposite_bearings_kept():
    # Two cameras on the same pole facing opposite directions are distinct.
    a = cam("a", BASE_LAT, BASE_LON, bearing=0.0)
    b = cam("b", BASE_LAT, BASE_LON, bearing=180.0)
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_null_bearing_merges_with_any_bearing():
    a = cam("a", BASE_LAT, BASE_LON, bearing=None)
    b = cam("b", BASE_LAT, BASE_LON, bearing=90.0)
    kept, _ = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]


def test_cell_boundary_still_deduped():
    # Points straddling a grid cell boundary must still find each other.
    lat_edge = 24.1475  # multiple of 0.0005 → cell boundary
    a = cam("a", lat_edge - DEG_10M_LAT / 10, BASE_LON)
    b = cam("b", lat_edge + DEG_10M_LAT / 10, BASE_LON)
    kept, _ = dedupe([a, b])
    assert len(kept) == 1


def test_collapse_id_duplicates_keeps_most_informative_type():
    gantry = dict(lat=25.1308105, lon=121.7430319, speed_limit=None, bearing=180.0,
                  city="基隆市", description="八堵路127巷口", source="gov.tw:178159",
                  last_seen="2026-08-11")
    tech = Camera(id="d3a02fa6391b", type="tech", **gantry)
    red = Camera(id="d3a02fa6391b", type="red_light", **gantry)
    other = Camera(id="ffffffffffff", type="tech", **gantry)
    kept, dropped = collapse_id_duplicates([tech, red, other])
    assert [c.id for c in kept] == ["d3a02fa6391b", "ffffffffffff"]
    assert kept[0].type == "red_light"  # red_light beats tech for the same pole
    assert dropped["same_device:gov.tw:178159:tech"] == 1


DEG_40M_LAT = 40 / 110_540


def test_cross_source_same_type_merges_within_wide_radius():
    # Two agencies geocoding one device disagree by ~40 m (國道一號81.8公里
    # ships 31 m apart in 13940 and 7320).
    a = cam("a", BASE_LAT, BASE_LON, source="gov.tw:13940")
    b = cam("b", BASE_LAT + DEG_40M_LAT, BASE_LON, source="gov.tw:7320")
    kept, dropped = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]
    assert dropped["gov.tw:7320->gov.tw:13940"] == 1


def test_same_source_same_type_kept_beyond_30m():
    # One agency's own listings 40 m apart are distinct devices.
    a = cam("a", BASE_LAT, BASE_LON)
    b = cam("b", BASE_LAT + DEG_40M_LAT, BASE_LON)
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_cross_type_cross_source_merges_when_colocated():
    # A 7320 speed camera that Kaohsiung lists as red-light enforcement at
    # the same pole: one device, one alert; the winner inherits the limit.
    a = cam("a", BASE_LAT, BASE_LON, type_="fixed", source="gov.tw:7320")
    a.speed_limit = None
    b = cam("b", BASE_LAT + DEG_10M_LAT, BASE_LON, type_="red_light", source="gov.tw:176561")
    kept, dropped = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]
    assert kept[0].type == "fixed"
    assert kept[0].speed_limit == 50  # donated by the dropped municipal row
    assert dropped["cross_type:gov.tw:176561:red_light->gov.tw:7320:fixed"] == 1


def test_cross_type_kept_beyond_tight_radius():
    # 20 m apart with different types: plausibly two devices at one
    # intersection — keep both.
    a = cam("a", BASE_LAT, BASE_LON, type_="fixed", source="gov.tw:7320")
    b = cam("b", BASE_LAT + 2 * DEG_10M_LAT, BASE_LON, type_="tech", source="gov.tw:178159")
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_cross_type_never_merges_within_one_source():
    a = cam("a", BASE_LAT, BASE_LON, type_="red_light", source="gov.tw:178159")
    b = cam("b", BASE_LAT, BASE_LON, type_="tech", source="gov.tw:178159")
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


def test_merge_never_narrows_a_null_bearing():
    # Null bearing = alert both directions (fail-safe); a dropped duplicate
    # must not narrow it.
    a = cam("a", BASE_LAT, BASE_LON, bearing=None, source="gov.tw:13940")
    b = cam("b", BASE_LAT, BASE_LON, bearing=90.0, source="gov.tw:7320")
    kept, _ = dedupe([a, b])
    assert kept[0].bearing is None


def test_section_endpoints_never_cross_type_merge():
    a = cam("a", BASE_LAT, BASE_LON, type_="fixed", source="gov.tw:7320")
    b = cam("b", BASE_LAT, BASE_LON, type_="section", source="curated:sections.yaml")
    kept, _ = dedupe([a, b])
    assert len(kept) == 2


DEG_100M_LAT = 100 / 110_540


def test_directed_cross_source_twins_merge_up_to_120m():
    # 臺中 83881 and 7320 describe the same pole word for word up to ~120 m
    # apart; both carry the same bearing, so they cannot be a junction's
    # opposite-direction twin.
    a = cam("a", BASE_LAT, BASE_LON, bearing=180.0, source="gov.tw:7320")
    b = cam("b", BASE_LAT + DEG_100M_LAT, BASE_LON, bearing=180.0, source="gov.tw:83881")
    kept, dropped = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]
    assert dropped["gov.tw:83881->gov.tw:7320"] == 1


def test_wide_radius_needs_a_bearing_on_both_sides():
    # A 雙向 row 100 m from a directed one is kept: merging would narrow it.
    a = cam("a", BASE_LAT, BASE_LON, bearing=180.0, source="gov.tw:7320")
    b = cam("b", BASE_LAT + DEG_100M_LAT, BASE_LON, bearing=None, source="gov.tw:83881")
    kept, _ = dedupe([a, b])
    assert len(kept) == 2
    # Disagreeing bearings 100 m apart are two devices.
    c = cam("c", BASE_LAT + DEG_100M_LAT, BASE_LON, bearing=90.0, source="gov.tw:83881")
    kept, _ = dedupe([a, c])
    assert len(kept) == 2


def test_the_lower_of_two_limits_is_kept():
    # 中門路與南星路口: 快車道 50 and 慢車道 40 stand 11 m apart; scooters ride the
    # slow lane, and two agencies disagreeing is no reason to announce the higher.
    fast = cam("a", BASE_LAT, BASE_LON, bearing=0.0)
    slow = cam("b", BASE_LAT + DEG_10M_LAT, BASE_LON, bearing=0.0)
    slow.speed_limit = 40
    kept, _ = dedupe([fast, slow])
    assert [(c.id, c.speed_limit) for c in kept] == [("a", 40)]


def two_way(id_, lat, lon, source):
    c = cam(id_, lat, lon, source=source)
    c.explicit_both = True
    return c


def test_a_twin_that_says_both_directions_widens_a_one_way_winner():
    # 台1線247k+500m: 雲林 lists 南北雙向, the national set 南向北 only.
    national = cam("a", BASE_LAT, BASE_LON, bearing=0.0, source="gov.tw:7320")
    county = two_way("b", BASE_LAT, BASE_LON, "gov.tw:178358")
    kept, dropped = dedupe([national, county])
    assert [(c.id, c.bearing, c.tag_bearing) for c in kept] == [("a", None, 0.0)]
    assert dropped["widened_to_both:gov.tw:7320"] == 1


def test_no_widening_when_the_other_direction_has_its_own_row():
    north = cam("a", BASE_LAT, BASE_LON, bearing=0.0, source="gov.tw:7320")
    south = cam("b", BASE_LAT, BASE_LON, bearing=180.0, source="gov.tw:7320")
    county = two_way("c", BASE_LAT, BASE_LON, "gov.tw:178358")
    kept, _ = dedupe([north, south, county])
    assert [(c.id, c.bearing) for c in kept] == [("a", 0.0), ("b", 180.0)]


def test_an_unknown_direction_widens_nothing():
    national = cam("a", BASE_LAT, BASE_LON, bearing=0.0, source="gov.tw:7320")
    unknown = cam("b", BASE_LAT, BASE_LON, bearing=None, source="gov.tw:135957")
    kept, _ = dedupe([national, unknown])
    assert [(c.id, c.bearing) for c in kept] == [("a", 0.0)]


def test_same_words_mean_the_same_pole_up_to_300m():
    a = cam("a", BASE_LAT, BASE_LON, source="gov.tw:7320")
    b = cam("b", BASE_LAT + 2 * DEG_100M_LAT, BASE_LON, source="gov.tw:178168")
    a.description, b.description = "台31線與中正東路二段口", "大園區 臺31線與中正東路二段路口"
    kept, dropped = dedupe([a, b])
    assert [c.id for c in kept] == ["a"]
    assert dropped["same_text:gov.tw:178168->gov.tw:7320"] == 1
    # opposite directions, other kinds and other places stay apart
    for change in ({"bearing": 180.0}, {"type_": "red_light"}):
        c = cam("c", BASE_LAT + 2 * DEG_100M_LAT, BASE_LON, source="gov.tw:178168", **change)
        c.description = b.description
        a.bearing = 0.0
        assert len(dedupe([a, c])[0]) == 2
    far = cam("d", BASE_LAT + 4 * DEG_100M_LAT, BASE_LON, source="gov.tw:178168")
    far.description = b.description
    assert len(dedupe([a, far])[0]) == 2


def test_a_duplicate_joins_its_nearest_twin():
    # 環河南路: the 40 limit of 1段77號對面 went to the expressway ramp 116 m away.
    ramp = cam("ramp", BASE_LAT + DEG_100M_LAT, BASE_LON, bearing=180.0, source="gov.tw:7320")
    ramp.speed_limit = 60
    street = cam("street", BASE_LAT, BASE_LON, bearing=180.0, source="gov.tw:7320")
    city = cam("city", BASE_LAT, BASE_LON, bearing=180.0, source="gov.tw:130111")
    street.speed_limit = city.speed_limit = 40
    kept, _ = dedupe([ramp, street, city])
    assert [(c.id, c.speed_limit) for c in kept] == [("ramp", 60), ("street", 40)]
