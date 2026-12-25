import pytest
from twsp_pipeline.parse import SchemaError, parse_100856, parse_13940, parse_7320

CSV_7320 = """CityName,RegionName,Address,DeptNm,BranchNm,Longitude,Latitude,direct,limit
設置縣市,設置市區鄉鎮,設置地址,管轄警局,管轄分局,經度,緯度,拍攝方向,速限
臺中市,西屯區,臺灣大道三段99號前,臺中市政府警察局,第六分局,120.646,24.165,往北,50
金門縣,金湖鎮,黃海路陽明湖路段,金門縣警察局,金湖分局,118.43147,24.458809,南北雙向,60
臺北市,中正區,重慶南路一段,臺北市政府警察局,中正一分局,,25.04,雙向,40
"""

CSV_13940 = """設備編號,型式,縣市,行政區,設置區域描述,設置地點,取締項目,座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,雷達,,,,國道一號南向2公里,超速,25.106857,121.724738,北往南,100,國道公路警一隊,
2,雷達,,,,國道一號北向13.7公里,超速,25.066725,121.624945,南往北,110,國道公路警一隊,
"""


def test_7320_parses_and_skips_zh_header():
    cameras, unresolved, stats = parse_7320(CSV_7320, "2026-08-11")
    assert stats["skipped_zh_header"] == 1
    assert len(cameras) == 2
    assert len(unresolved) == 1  # missing longitude row
    taichung = cameras[0]
    assert taichung.city == "臺中市"
    assert taichung.bearing == 0.0
    assert taichung.speed_limit == 50
    assert taichung.type == "fixed"
    assert taichung.description == "臺灣大道三段99號前"


def test_7320_ids_stable():
    a, _, _ = parse_7320(CSV_7320, "2026-08-11")
    b, _, _ = parse_7320(CSV_7320, "2026-09-01")
    assert [c.id for c in a] == [c.id for c in b]


def test_13940_parses():
    cameras, unresolved, _ = parse_13940(CSV_13940, "2026-08-11")
    assert not unresolved
    assert len(cameras) == 2
    first = cameras[0]
    assert first.id == "13940-1"
    assert first.city == "國道"
    assert first.bearing == 180.0
    assert first.speed_limit == 100
    assert "國道一號" in first.description


def test_missing_columns_fail_loudly():
    with pytest.raises(SchemaError):
        parse_7320("foo,bar\n1,2\n", "2026-08-11")
    with pytest.raises(SchemaError):
        parse_13940("foo,bar\n1,2\n", "2026-08-11")


def test_7320_keeps_zone_rows_for_the_section_step():
    """sections.py drops the zones that are curated; a zone nobody curated
    (台62甲 3號隧道, limit 50) must keep at least its point alert."""
    from twsp_pipeline.parse import parse_7320

    text = (
        "CityName,RegionName,Address,DeptNm,BranchNm,Longitude,Latitude,direct,limit\n"
        "臺北市,文山區,辛亥隧道區間測速,臺北市政府警察局,文山第二分局,121.5559,25.011496,南向北,50\n"
        "臺北市,文山區,辛亥路三段,臺北市政府警察局,文山第二分局,121.5560,25.011500,南向北,50\n"
    )
    cameras, unresolved, stats = parse_7320(text, "2026-08-12")
    assert [c.description for c in cameras] == ["辛亥隧道區間測速", "辛亥路三段"]
    assert stats["zone_row_kept_as_point"] == 1
    assert not unresolved


def test_7320_reads_the_zone_flag_in_the_direction_column():
    # Verbatim rows (2026-12-24): the address alone does not say these are zones.
    text = (
        "CityName,RegionName,Address,DeptNm,BranchNm,Longitude,Latitude,direct,limit\n"
        "新竹縣,峨眉鄉,台3線82.2公里至84.3公里,新竹縣政府警察局,竹東分局,121.04712,24.70351,南北雙向(區間測速),60\n"
        "屏東縣,車城鄉,台26線尖山段8.5-13.7K,屏東縣政府警察局,枋寮分局,120.70218,22.140097,南北雙向（區間測速）,70\n"
        "花蓮縣,秀林鄉,蘇花改仁水隧道,花蓮縣警察局,新城分局,121.69864,24.227335,雙向區間測速,60\n"
        "宜蘭縣,南澳鄉,台9線138k+677m谷風隧道南下,宜蘭縣政府警察局,蘇澳分局,121.771545,24.355694,南下方向,70\n"
    )
    cameras, _, stats = parse_7320(text, "2026-12-26")
    assert [c.zone_row for c in cameras] == [True, True, True, False]
    assert stats["zone_row_kept_as_point"] == 3
    assert all(c.explicit_both for c in cameras[:3])
    assert "zone_row" not in cameras[0].to_dict()


def test_7320_slow_lane_limit_wins():
    text = (
        "CityName,RegionName,Address,DeptNm,BranchNm,Longitude,Latitude,direct,limit\n"
        "彰化縣,彰化市,彰化市台74甲線3.4公里(慢車道速限40公里/小時),彰化縣警察局,彰化分局,120.55,24.05,南向,70\n"
    )
    cameras, _, _ = parse_7320(text, "2026-12-25")
    assert [(c.speed_limit, c.bearing) for c in cameras] == [(40, 180.0)]


def test_13940_excludes_section_rows():
    from twsp_pipeline.parse import parse_13940

    text = (
        "設備編號,設置區域描述,縣市,設置地點,取締項目,座標緯度,座標經度,拍攝方向,速限\n"
        "9001,,國道,國道五號雪山隧道區間測速,區間平均速率,24.762,121.674,往南,90\n"
        "9002,,國道,國道一號南向100公里,超速,24.900,121.100,往南,110\n"
    )
    cameras, unresolved, stats = parse_13940(text, "2026-08-12")
    assert [c.description for c in cameras] == ["國道一號南向100公里"]
    assert stats["skipped_section_row"] == 1
    assert not unresolved


# Freeway-police ramp red-lights. Row 2 sits 14 km from the interchange it
# names: the parser keeps it, freeway_check's corridor test decides.
CSV_100856 = """項次,道路編號,設置地點,WGS84_東_經度,WGS84_北_緯度,備註
1,國道1號,桃園交流道南下入口匝道,121.296171,25.037337,國道1號桃園交流道南下入口匝道
2,國道1號,桃園交流道南下入口環道,121.16066,25.0055,國道1號桃園交流道南下入口環道
10,國道6號,舊正交流道西向出口匝道,120.41471,24.00475,國道6號舊正交流道西向出口匝道
"""


def test_100856_ramp_red_lights_keep_freeway_prefix():
    cameras, unresolved, stats = parse_100856(CSV_100856, "2026-09-04")
    assert not unresolved
    assert stats["100856_type:red_light"] == 3
    ramp = cameras[0]
    assert ramp.type == "red_light" and ramp.city == "國道"
    assert ramp.description == "國道1號 桃園交流道南下入口匝道"  # 國道N號 prefix feeds the corridor test
    assert ramp.bearing is None and ramp.speed_limit is None
    assert (ramp.lat, ramp.lon) == (25.037337, 121.296171)
    assert cameras[2].description.startswith("國道6號 ")


def test_100856_missing_columns_fail_loudly():
    with pytest.raises(SchemaError):
        parse_100856("項次,設置地點,經度,緯度\n1,x,121.3,25.0\n", "2026-09-04")
