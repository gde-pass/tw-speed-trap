"""Corrected directions: how the table is applied, and the rules that build it."""

import importlib.util
import sys
from pathlib import Path

import pytest
from twsp_pipeline.model import Camera
from twsp_pipeline.road_bearing import Correction, RoadBearingError, apply_road_bearings, load_corrections

ROOT = Path(__file__).resolve().parents[2]
DEG_10M_LAT = 10 / 110_540

_spec = importlib.util.spec_from_file_location("build_road_bearings", ROOT / "pipeline/tools/build_road_bearings.py")
tool = importlib.util.module_from_spec(_spec)
sys.modules["build_road_bearings"] = tool
_spec.loader.exec_module(tool)


def cam(id_, lat, lon, bearing, type_="fixed", limit=100):
    return Camera(id_, lat, lon, type_, limit, bearing, "國道", f"pole {id_}", "gov.tw:13940", "2026-12-25")


# 國道一號南向13.7公里: tagged south, the freeway runs due west there.
N1 = Correction(25.066725, 121.624945, 180.0, 265.0, "國道一號南向13.7公里")


def test_the_tag_is_replaced_and_remembered():
    (kept,), stats, unmatched = apply_road_bearings([cam("a", N1.lat, N1.lon, 180.0)], [N1])
    assert (kept.bearing, kept.tag_bearing) == (265.0, 180.0)
    assert stats["road direction"] == 1 and not unmatched


def test_only_the_same_tag_nearby_is_corrected():
    others = [
        cam("opposite", N1.lat, N1.lon, 0.0),
        cam("two-way", N1.lat, N1.lon, None),
        cam("next pole", N1.lat + 6 * DEG_10M_LAT, N1.lon, 180.0),
    ]
    kept, _, unmatched = apply_road_bearings(others, [N1])
    assert [(c.bearing, c.tag_bearing) for c in kept] == [(0.0, None), (None, None), (180.0, None)]
    assert unmatched == [N1]  # reported by the build, not lost silently


def test_a_row_already_widened_by_a_twin_uses_its_entry_up():
    widened = cam("a", N1.lat, N1.lon, None)
    widened.tag_bearing = 180.0
    (kept,), stats, unmatched = apply_road_bearings([widened], [N1])
    assert kept.bearing is None and not stats and not unmatched


def test_a_small_upstream_shift_keeps_the_correction():
    (kept,), _, _ = apply_road_bearings([cam("a", N1.lat + 2 * DEG_10M_LAT, N1.lon, 180.0)], [N1])
    assert kept.bearing == 265.0


def test_both_rows_of_a_pole_that_became_two_way_are_one_alert():
    # 大度路: "northbound" and "southbound" rows, the avenue runs east-west.
    table = [Correction(25.1, 121.48, 0.0, None, "往淡水"), Correction(25.1, 121.48, 180.0, None, "往臺北")]
    north, south = cam("n", 25.1, 121.48, 0.0, limit=60), cam("s", 25.1, 121.48, 180.0, limit=50)
    kept, stats, _ = apply_road_bearings([north, south], table)
    assert [(c.id, c.bearing, c.speed_limit) for c in kept] == [("n", None, 50)]
    assert stats["same pole merged"] == 1


def test_different_kinds_on_one_pole_stay_two_alerts():
    table = [Correction(25.1, 121.48, 0.0, None, "x")]
    rows = [cam("a", 25.1, 121.48, 0.0), cam("b", 25.1, 121.48, 0.0, type_="red_light")]
    assert len(apply_road_bearings(rows, table)[0]) == 2


def test_a_broken_table_fails_loudly(tmp_path):
    path = tmp_path / "road_bearings.yaml"
    path.write_text("corrections:\n  - {lat: 25.0, lon: 121.0, tag: 180}\n", encoding="utf-8")
    with pytest.raises(RoadBearingError):
        load_corrections(path)
    assert load_corrections(tmp_path / "absent.yaml") == ([], 0)


def test_the_shipped_table_is_sound():
    corrections, examined = load_corrections(ROOT / "pipeline/data/road_bearings.yaml")
    assert len(corrections) >= 200 and examined >= 1500
    for c in corrections:
        assert c.tag in range(0, 360, 45)
        # a correction that agrees with the tag would be no correction
        assert c.bearing is None or tool.angle(c.bearing, c.tag) > 40, c


# ---- the rules -------------------------------------------------------------


def road(name, bearing_deg, *, kind="primary", refs=(), lat=25.0, lon=121.5, half_m=300, offset_m=0.0, numbered=False):
    """A straight way through (lat, lon), shifted sideways by offset_m."""
    import math

    rad = math.radians(bearing_deg)
    points = []
    for s in (-half_m, 0, half_m):
        north = s * math.cos(rad) - offset_m * math.sin(rad)
        east = s * math.sin(rad) + offset_m * math.cos(rad)
        points.append((lat + north / 110_540, lon + east / (111_320 * math.cos(math.radians(lat)))))
    return tool.Way(kind, False, name, frozenset(refs), points, numbered)


def decide(ways, tag, description, markers=None):
    return tool.decide(tool.RoadIndex(ways), markers or {}, (25.0, 121.5, tag, description))


def test_a_tag_along_its_road_stands():
    assert decide([road("中山路", 20)], 0.0, "中山路12號前") is None
    assert decide([road("中山路", 200)], 0.0, "中山路12號前") is None  # drawn the other way round


def test_a_skewed_road_gives_its_own_bearing():
    rule, bearing, off = decide([road("臺灣大道七段", 325)], 270.0, "沙鹿區臺灣大道七段466號前")
    assert (rule, bearing) == ("road", 325) and 54 <= off <= 56


def test_an_almost_perpendicular_road_alerts_both_ways():
    assert decide([road("大度路二段", 94)], 0.0, "大度路往淡水方向")[:2] == ("both", None)


def test_a_side_alley_does_not_vouch_for_the_avenue():
    # 中華路四段、東華路口 (新竹): 中華路 is 67° off the tag, 東華路 happens to fit it.
    ways = [road("中華路四段", 67), road("東華路", 335, kind="residential")]
    assert decide(ways, 0.0, "中華路四段、東華路口")[:2] == ("both", None)


def test_a_numbered_route_makes_its_junction_ambiguous():
    # 新台五路 (台5甲) runs 72° off 「南向北」, 福三街 fits it: route or street?
    ways = [road("新台五路一段", 72, kind="secondary", numbered=True), road("福三街", 5, kind="tertiary")]
    assert decide(ways, 0.0, "新台五路、福三街口(南向北)")[:2] == ("both", None)
    # two plain streets of a rotated grid: the tag means the one it fits
    ways = [road("忠明南路", 58, kind="secondary"), road("五權路", 328, kind="secondary")]
    assert decide(ways, 0.0, "忠明南路與五權路口") is None


def test_a_smaller_named_road_that_fits_is_not_rotated_away():
    ways = [road("忠四路", 301, kind="primary"), road("孝二路", 32, kind="residential")]
    assert decide(ways, 0.0, "仁愛區 忠四路與孝二路口")[:2] == ("both", None)


def test_a_lane_never_speaks_for_its_street():
    ways = [road("復興路", 132, kind="tertiary"), road("復興路327巷", 10, kind="residential")]
    assert decide(ways, 0.0, "路竹區復興路327巷口")[:2] == ("both", None)  # but it raises a doubt
    assert decide(ways[:1], 0.0, "路竹區復興路327巷口")[:2] == ("road", 312)


def test_the_cross_street_of_equal_rank_does_vouch():
    ways = [road("三民路", 0), road("公園路", 90)]
    assert decide(ways, 90.0, "中區三民路三段與公園路口") is None


def test_he_in_a_street_name_is_not_a_junction_word():
    assert not tool.is_junction("和平路一段710-1號前")
    assert tool.is_junction("建國路和民權路口")
    # an unrelated parallel-to-tag street 30 m away must not decide for 和平路
    ways = [road("和平路一段", 178), road("無名路", 90, offset_m=30)]
    assert decide(ways, 270.0, "和平路一段710-1號前")[:2] == ("both", None)


def freeway(lat, lon):
    return tool.Way("motorway", False, "中山高速公路", frozenset({"1"}), [(lat, lon - 0.003), (lat, lon + 0.003)])


def test_kilometre_order_says_which_way_southbound_points():
    # 國道一號 near 13.7K runs east-west; kilometres grow westwards.
    markers = {"1": [(12.7, 25.0, 121.5099), (13.7, 25.0, 121.5), (14.7, 25.0, 121.4901)]}
    index = tool.RoadIndex([freeway(25.0, 121.5)])
    south = tool.decide(index, markers, (25.0, 121.5, 180.0, "國道一號南向13.7公里"))
    north = tool.decide(index, markers, (25.0, 121.5, 0.0, "國道一號北向13.7公里"))
    assert south[:2] == ("km", 270) and north[:2] == ("km", 90)


def test_neighbours_that_disagree_decide_nothing():
    markers = {"1": [(12.7, 25.0, 121.5099), (14.7, 25.0, 121.5099)]}
    index = tool.RoadIndex([freeway(25.0, 121.5)])
    assert tool.decide(index, markers, (25.0, 121.5, 180.0, "國道一號南向13.7公里"))[:2] == ("both", None)


def test_a_row_that_contradicts_itself_alerts_both_ways():
    # 100855 lists 國道1號南向 rows as 南往北; without neighbours nobody can tell.
    index = tool.RoadIndex([freeway(25.0, 121.5)])
    assert tool.decide(index, {}, (25.0, 121.5, 0.0, "國道1號南向51.8 公里"))[:2] == ("both", None)


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("台12線6.4K", "12"), ("臺三線30.5K", "3"), ("台61線29.5K(高架)", "61"), ("大寮區市道188號與華中路口", "188"),
        ("縣道140線15.3公里處", "140"), ("台74甲線3.4公里", "74甲"), ("中山路12號前", None),
    ],
)
def test_numbered_road(text, ref):
    assert tool.numbered_road(text) == ref
