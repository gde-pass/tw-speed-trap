"""Municipal parser tests. Fixture rows are copied verbatim from the live
downloads so each dataset's real quirks stay exercised: double BOM, swapped
經度/緯度, literal 區間測速 in coordinate fields, multi-line quoted fields,
non-numeric speed limits, and whitespace-packed single 座標 columns."""

import pytest
from twsp_pipeline.parse import (
    SchemaError,
    parse_130111,
    parse_135957,
    parse_170673,
    parse_176549,
    parse_176555,
    parse_176558,
    parse_176560,
    parse_176561,
    parse_177827,
    parse_156415,
    parse_172905,
    parse_172940,
    parse_178358,
    parse_178357,
    parse_178159,
    parse_25935,
    parse_178168,
    parse_172174,
    parse_178144,
    parse_159972,
    parse_178121,
    parse_83881,
    parse_27969,
    parse_109336,
    parse_173211,
    parse_178734,
    parse_38357,
    parse_100855,
)

# Header carries a DOUBLE BOM; 經度 holds latitude (~24.x) and 緯度 longitude;
# section rows have the literal text 區間測速 in both coordinate fields.
CSV_170673 = (
    "﻿﻿編號,科技執法種類,設置地點,取締項目,經度,緯度\n"
    '"1","區間平均速率執法","龍井區向上路6段與中興路口至沙鹿區向上路6段與自立路口","超速、未依規定行駛車道，偵測長度1,601.16公尺","24.202772","120.568183"\n'
    '"2","區間平均速率執法","台61線快速道路157.8K至151.6K(南向北)","超速，偵測長度6,169.1公尺，速限90公里","區間測速","區間測速"\n'
    '"6","路口多功能執法","西區臺灣大道與忠明南路口西區臺灣大道與忠明路口","西區臺灣大道與忠明南路口西區臺灣大道與忠明路口","24.157244","120.659803"\n'
    '"4","違規停車取締","烏日高鐵站站區一路(1樓乘客上客區、2樓乘客下客區)","違規(臨時)停車、違規上、下客、違規攬客","24.111647","120.616023"\n'
)

CSV_130111 = """編號,功能,設置路段,設置地點,緯度,經度,轄區,拍攝方向,速限-速度限制,縣市,縣市代碼
1,測速,承德路3段,敦煌路口,25.07450558,121.5199333,大同,南北雙向,50,臺北市,63000
3,測速(兼闖紅燈),台北橋機車道下橋,近民權西路與延平北路口,25.06287864,121.5108324,大同,西向東,40,臺北市,63000
4,闖紅燈,承德路2段,錦西街口,25.06042103,121.5182331,大同,北向南,50,臺北市,63000
6,闖紅燈及路口淨空,民生西路,承德路2段口,25.0569504,121.5181914,大同,南向北,\\,臺北市,63000
2,測速,環河北路2段,昌吉街口,25.06589275,121.5088674,大同,南北雙向,"50(往北)
60(往南)",臺北市,63000
142,區間測速及跨越雙白線,自強隧道,,25.09060141,121.5492556,中山、士林,南北雙向,50,臺北市,63000
"""

# County-standard template since 2026-08: full-width parentheses on the
# location column, 縣市 present, no 拍攝方向/速限, 區間 rows flagged in 科技執法種類.
CSV_135957 = """編號,縣市,縣市代碼,行政區,科技執法種類,取締項目,設置地點（路口或路段）,座標緯度,座標經度,啟用時間,啟用民國日期,啟用日期,備註
1,臺北市,63000,大同區,路口多功能執法,闖紅燈、不停讓行人、不依規定轉彎、不依標誌標線號誌指示行駛,鄭州路與西寧北路口,25.05049695,121.5081673,111年1月3日,111-01-03,2022-01-03,
13,臺北市,63000,大同區,違規停車科技執法,違規停車,重慶北路三段278號前　,25.072913,121.513304,110年7月1日,110-07-01,2021-07-01,
92,臺北市,63000,士林區、中山區,區間平均速率科技執法,區間測速及跨越雙白線 ,自強隧道,25.090937,121.549277,108年9月1日,108-09-01,2019-09-01,109年4月停用；111年2月21日重啟
"""

CSV_25935 = """設備編號,型式,縣市,行政區,設置區域描述,設置地點_路口或路段,取締項目,座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,測速暨闖紅燈照相執法,桃園市,桃園區,,成功路三段235號前,超速,25.00729,121.32475,往桃園市區方向,40,桃園分局,
15,測速暨闖紅燈照相執法,桃園市,中壢區,,中華路普忠路口,闖紅燈,24.965984,121.24136,往中壢方向,x,中壢分局,
116,區間平均速率執法,桃園市,大溪區,,大溪區台三線31.8K至30.5K,超速,24.893774,121.324342,北向,50,大溪分局,
"""

CSV_176549 = """Seq,編號,型式,測照地點,測照方向,速限,行政區,測照型式,座標緯度,座標經度
1,1,非線圈數位-雷射,民族一路與十全一路口,北向南,60,三民,闖紅燈,22.644858,120.314341
16,16,非線圈數位-雷射(雷達),大中一路與鼎中路口東向西右側,東向西,50,三民,闖紅燈兼超速,22.676705,120.323591
7,7,線圈數位,中山高西側便道與九如一路口,北向南,違左,三民,違左,22.63776,120.336788
76,76,非線圈數位-雷射,小港區沿海一路與康莊路口,北向南,60/40,小港,闖紅燈,22.568001,120.350672
"""

# The five same-shape Kaohsiung 科技執法 datasets differ only in whether the
# location column is 地點 or 設置位置 (176561 adds a stray remarks Column1).
CSV_176558 = """Seq,編號,地點,測照行向,取締項目,座標緯度,座標經度
5,5,大寮區市道188號/鳳林二路口(西向),東向西,路口各項違規(闖紅燈、不依標誌標線號誌行駛等),22.586728,120.40514
"""

CSV_176561 = """Seq,編號,設置位置,取締項目,測照行向,座標緯度,座標經度,Column1
18,18,小港區中山四路/平和東路,路口各項違規(闖紅燈、超速、不依標誌標線號誌行駛等),北向南,22.570253,120.33743,有取締超速功能
"""

CSV_176555 = """Seq,編號,設置位置,取締項目,測照行向,座標緯度,座標經度
1,1,三民區大昌二路/義華路,車不停讓行人,北側,22.643492,120.332100
"""


def test_170673_double_bom_swapped_coords_and_section_exclusion():
    cameras, unresolved, stats = parse_170673(CSV_170673, "2026-08-11")
    assert stats["170673_sections_excluded"] == 2  # both 區間平均速率執法 rows
    assert not unresolved  # 區間測速-in-coords rows never reach normalize_coords
    assert len(cameras) == 2
    assert all(cam.type == "tech" for cam in cameras)
    assert all(24.0 < cam.lat < 24.5 and 120.5 < cam.lon < 121.0 for cam in cameras)
    assert cameras[0].city == "臺中市"
    assert cameras[0].description == "西區臺灣大道與忠明南路口西區臺灣大道與忠明路口"


def test_130111_type_split_and_section_exclusion():
    cameras, unresolved, stats = parse_130111(CSV_130111, "2026-08-11")
    assert not unresolved
    assert stats["130111_sections_excluded"] == 1
    types = {cam.description: cam.type for cam in cameras}
    assert types["承德路3段 敦煌路口"] == "fixed"
    assert types["台北橋機車道下橋 近民權西路與延平北路口"] == "fixed"  # 測速(兼闖紅燈) stays fixed
    assert types["承德路2段 錦西街口"] == "red_light"
    assert types["民生西路 承德路2段口"] == "red_light"  # 闖紅燈及路口淨空
    by_desc = {cam.description: cam for cam in cameras}
    assert by_desc["承德路2段 錦西街口"].bearing == 180.0  # 北向南
    assert by_desc["民生西路 承德路2段口"].speed_limit is None  # literal backslash
    assert by_desc["環河北路2段 昌吉街口"].speed_limit is None  # multi-line per-direction limit


def test_135957_county_template_and_section_exclusion():
    cameras, unresolved, stats = parse_135957(CSV_135957, "2026-09-03")
    assert not unresolved
    assert stats["135957_sections_excluded"] == 1  # 區間平均速率科技執法 tunnel row
    assert stats["135957_non_moving_skipped"] == 1  # 違規停車科技執法: nothing for a moving rider
    assert len(cameras) == 1
    intersection = next(cam for cam in cameras if cam.description == "鄭州路與西寧北路口")
    assert intersection.type == "red_light"
    assert intersection.city == "臺北市"
    assert intersection.bearing is None and intersection.speed_limit is None  # no such columns
    assert 25.0 < intersection.lat < 25.1 and 121.5 < intersection.lon < 121.6


def test_135957_accepts_ascii_parentheses_on_location_column():
    ascii_header = CSV_135957.replace("設置地點（路口或路段）", "設置地點(路口或路段)", 1)
    cameras, _, _ = parse_135957(ascii_header, "2026-09-03")
    assert {cam.description for cam in cameras} == {"鄭州路與西寧北路口"}


def test_135957_legacy_xy_shape_fails_loudly():
    legacy = "編號,名稱,取締路段,座標-X,座標-Y,啟用日期,取締項目\n5,路口多功能,鄭州路與西寧北路口,121.508087,25.050537,111年1月3日,闖紅燈\n"
    with pytest.raises(SchemaError):
        parse_135957(legacy, "2026-09-03")


def test_25935_types_and_stable_equipment_ids():
    cameras, unresolved, _ = parse_25935(CSV_25935, "2026-08-11")
    assert not unresolved
    speed = next(cam for cam in cameras if cam.id == "25935-1")
    assert speed.type == "fixed"
    assert speed.speed_limit == 40
    assert speed.city == "桃園市"
    red = next(cam for cam in cameras if cam.id == "25935-15")
    assert red.type == "red_light"
    assert red.speed_limit is None  # 速限 is the literal "x"
    zone = next(cam for cam in cameras if cam.id == "25935-116")
    assert zone.zone_row and not speed.zone_row  # 型式 區間平均速率執法: sections.py replaces it


def test_176549_type_split_and_slashed_limits():
    cameras, unresolved, _ = parse_176549(CSV_176549, "2026-08-11")
    assert not unresolved
    types = {cam.id: cam for cam in cameras}
    red = next(cam for cam in cameras if "民族一路" in cam.description)
    assert red.type == "red_light"
    assert red.speed_limit == 60
    assert red.bearing == 180.0  # 北向南
    assert red.description == "三民 民族一路與十全一路口"  # 行政區 prepended
    dual = next(cam for cam in cameras if "大中一路" in cam.description)
    assert dual.type == "fixed"  # 闖紅燈兼超速 measures speed
    left_turn = next(cam for cam in cameras if "九如一路口" in cam.description)
    assert left_turn.type == "tech"  # 違左
    assert left_turn.speed_limit is None  # 速限 holds the literal 違左
    slashed = next(cam for cam in cameras if "沿海一路" in cam.description)
    assert slashed.speed_limit == 60  # 60/40 keeps the general limit
    assert len(types) == 4


def test_kaohsiung_tech_family_location_columns_and_types():
    cameras, unresolved, stats = parse_176558(CSV_176558, "2026-08-11")
    assert not unresolved
    assert cameras[0].type == "red_light"  # 闖紅燈 in 取締項目
    assert cameras[0].bearing == 270.0  # 東向西
    assert cameras[0].description == "大寮區市道188號/鳳林二路口(西向)"
    assert stats["176558_type:red_light"] == 1

    cameras, _, _ = parse_176561(CSV_176561, "2026-08-11")  # 設置位置 + stray Column1
    assert cameras[0].type == "fixed"  # 闖紅燈 and 超速: measures speed, like every other parser
    assert cameras[0].description == "小港區中山四路/平和東路"

    cameras, _, _ = parse_176555(CSV_176555, "2026-08-11")
    assert cameras[0].type == "tech"  # 車不停讓行人, no 闖紅燈
    assert cameras[0].bearing is None  # 北側 is a device side, not a direction


def test_municipal_missing_columns_fail_loudly():
    parsers = (
        parse_130111,
        parse_135957,
        parse_170673,
        parse_25935,
        parse_176549,
        parse_176555,
        parse_176558,
        parse_176560,
        parse_176561,
        parse_177827,
        parse_178168,
        parse_172174,
        parse_178144,
        parse_159972,
        parse_178121,
    )
    for parse in parsers:
        with pytest.raises(SchemaError):
            parse("foo,bar\n1,2\n", "2026-08-11")


CSV_172905 = """設備編號,縣市,行政區,科技執法種類,取締項目,設置地點,座標緯度,座標經度,拍攝方向,速限,轄區分局,備註
3,彰化縣,彰化市,路口多功能執法,超速、闖紅燈,金馬路2段與彰新路1段路口,24.092823,120.538186,北向南,70,彰化分局,
5,彰化縣,彰化市,路口多功能執法,闖紅燈、不停讓行人,光復路與和平路口,24.080356,120.540402,南北雙向,50,彰化分局,
"""

# Keelung uses the suffixed column names and lists one gantry per direction.
CSV_178159 = """設備編號,縣市,行政區,科技執法種類,"取締項目(以""、""分隔)",設置地點(路口或路段),座標緯度,座標經度,拍攝方向,速限,轄區分局,備註
1,基隆市,仁愛區,路口多功能執法,禁行車種,基隆東岸高架橋,25.1308105,121.7430319,北往南,-,交通隊,
2,基隆市,仁愛區,路口多功能執法,禁行車種,基隆東岸高架橋,25.1308105,121.7430319,南往北,-,交通隊,
"""

# Yunlin's English header is a veneer: the first data row repeats the real
# header in Chinese, and Remark holds the police branch.
CSV_178358 = """project,location,direction,speed,ban,Latitude,Longitude,Remark
A00,設置地點,拍攝方向,速限,取締項目,經緯度,經緯度,備註
A01,雲林縣北港鎮台19線公路與145縣道路口,北向南,50,超速、闖紅燈,23.583764,120.299399,北港分局
A02,雲林縣元長鄉160縣道15k+650m處,東西雙向,60,超速,23.655033,120.288958,虎尾分局
A12,雲林縣虎尾鎮林森路一段與公安路口,南北雙向,50,闖紅燈 、未禮讓行人,23.70914,120.433403,虎尾分局
"""


def test_county_standard_parser_variants():
    cameras, unresolved, _ = parse_172905(CSV_172905, "2026-08-11")
    assert not unresolved
    dual = next(cam for cam in cameras if "金馬路" in cam.description)
    assert dual.type == "fixed"  # 超速、闖紅燈 measures speed -> dedupes vs 7320
    assert dual.speed_limit == 70
    assert dual.city == "彰化縣"
    assert dual.description == "彰化市 金馬路2段與彰新路1段路口"
    red = next(cam for cam in cameras if "光復路" in cam.description)
    assert red.type == "red_light"
    assert red.bearing is None  # 南北雙向

    cameras, unresolved, _ = parse_178159(CSV_178159, "2026-08-11")
    assert not unresolved
    assert [cam.type for cam in cameras] == ["tech", "tech"]  # 禁行車種
    assert cameras[0].speed_limit is None  # 速限 is "-"
    assert {cameras[0].bearing, cameras[1].bearing} == {180.0, 0.0}
    assert cameras[0].id != cameras[1].id  # per-direction gantries stay distinct


# 澎湖 172940 renamed its columns in 2026-08: 設置地點(路口或路段) became plain
# 設置地點 (and likewise for 取締項目), matching the 彰化 shape. Header copied
# from the live download that broke the 2026-08-12 data-update run.
CSV_172940_RENAMED = """設備編號,型式,縣市,行政區,科技執法種類,取締項目,設置地點,座標緯度,座標經度,拍攝方向,速限,轄區分局
1,雷達,澎湖縣,馬公市,路口多功能執法,超速、闖紅燈,民族路與中正路口,23.565897,119.566417,東西雙向,50,馬公分局
"""


def test_county_parser_accepts_renamed_columns():
    cameras, unresolved, _ = parse_172940(CSV_172940_RENAMED, "2026-08-12")
    assert not unresolved
    assert len(cameras) == 1
    assert cameras[0].type == "fixed"  # 超速 present
    assert cameras[0].description == "馬公市 民族路與中正路口"
    assert cameras[0].speed_limit == 50
    # the old suffixed header keeps parsing too
    old, unresolved, _ = parse_178159(CSV_178159, "2026-08-11")
    assert not unresolved and len(old) == 2


def test_yunlin_skips_embedded_chinese_header():
    cameras, unresolved, stats = parse_178358(CSV_178358, "2026-08-11")
    assert not unresolved
    assert stats["178358_skipped_zh_header"] == 1
    assert len(cameras) == 3
    by_desc = {cam.description: cam for cam in cameras}
    assert by_desc["雲林縣北港鎮台19線公路與145縣道路口"].type == "fixed"
    assert by_desc["雲林縣元長鄉160縣道15k+650m處"].speed_limit == 60
    assert by_desc["雲林縣虎尾鎮林森路一段與公安路口"].type == "red_light"
    assert all(cam.city == "雲林縣" for cam in cameras)


# The August edition renamed the columns and swapped Latitude/Longitude.
CSV_178358_RENAMED = """project,Address,direct,limit,ban,Longitude,Latitude,Remark
A00,設置地點,拍攝方向,速限,取締項目,經緯度,經緯度,備註
A01,北港鎮台19線公路與145縣道路口(北辰派出所前),北向南,50,超速、闖紅燈,23.583764,120.299399,北港分局
"""


def test_yunlin_renamed_columns_and_swapped_coordinates():
    (cam,), unresolved, _ = parse_178358(CSV_178358_RENAMED, "2026-12-25")
    assert not unresolved
    assert (cam.type, cam.bearing, cam.speed_limit) == ("fixed", 180.0, 50)
    assert 23.5 < cam.lat < 23.6 and 120.2 < cam.lon < 120.3


def test_county_missing_columns_fail_loudly():
    for parse in (parse_172905, parse_178159, parse_156415, parse_172940, parse_178358, parse_178357):
        with pytest.raises(SchemaError):
            parse("foo,bar\n1,2\n", "2026-08-11")


# Taoyuan: county-standard columns, underscore-suffixed location, 速限 '-' and
# 拍攝方向 雙向 on most rows.
CSV_178168 = """設備編號,型式,縣市,行政區,科技執法種類,取締項目,設置區域描述,設置地點_路口或路段,座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,科技執法設備,桃園市,桃園區,租賃式多功能科技執法,闖紅燈、未依標誌標線號誌行駛,,三民路一段與自強路口,25.001185,121.317046,雙向,-,桃園分局,
57,科技執法設備,桃園市,蘆竹區,路口多功能測速執法,超速、闖紅燈、未依標誌標線號誌行駛,,蘆竹區濱海路一段與海湖北路,25.11712,121.26382,雙向,70,蘆竹分局,
3,科技執法設備,桃園市,桃園區,租賃式多功能科技執法,未停讓行人,,三民路三段與中正路口,24.998759,121.308498,雙向,-,桃園分局,
7,科技執法設備,桃園市,桃園區,路口多功能測速執法,超速、闖紅燈、未依標誌標線號誌行駛,,春日路與民光東路口,25.006225,121.312167,往北,50,桃園分局,
"""

# Miaoli: Keelung-style suffixed headers plus trailing unnamed columns; rows
# are shorter than the header. 80（40） is a car/scooter split limit.
CSV_172174 = """設備編號,型式,縣市,行政區,設置區域描述,設置地點(路口或路段),"取締項目(以""、""分隔)",座標緯度,座標經度,拍攝方向,速限,管轄單位,備註,,,,,
1,雷達,苗栗縣,苗栗市,,新川里柑園5號前處,測速,24.578798,120.803745,東向西,60,苗栗分局,,
9,非線圈數位-雷達,苗栗縣,銅鑼鄉,,縣道128線與苗27線口處,闖紅燈,24.4988,120.80876,北向南,60,苗栗分局,,
5,非線圈數位-雷達,苗栗縣,苗栗市,,英才路與文發路口,闖紅燈、測速,24.590336,120.815263,北向南,50,苗栗分局,,
24,非線圈數位-雷達,苗栗縣,竹南鎮,,台61線91公里快（側）車道與博愛街口處,闖紅燈,24.693142,120.859948,南向北,80（40）,竹南分局,,
"""

# Hsinchu City: three columns, the location header carries an embedded space.
CSV_178144 = """地 點,經度,緯度
新竹市北區經國路二段、中正路口,120.96447,24.811973
新竹市東區經國路一段、公道五路口,120.98523,24.815077
"""

# Pingtung: 7320's English headers glossed in parentheses; 區間測速 rows are
# flagged in direct and describe a km span rather than a point.
CSV_159972 = """CityName(設置縣市),RegionName(設置市區鄉鎮),Address(設置地址),DeptNm(管轄警局),BranchNm(管轄分局),Longitude(經度),Latitude(緯度),direct(拍攝方向),limit(速限)
屏東縣,屏東市,屏東市逢甲路與復興路口,屏東縣政府縣警察局,屏東分局,120.489191,22.671134,單向,50
屏東縣,里港鄉,里港鄉台3線與鐵店路口,屏東縣政府縣警察局,里港分局,120.497438,22.777618,單向,50
屏東縣,佳冬鄉,台1線戰備道429.5-433K,屏東縣政府縣警察局,枋寮分局,120.563046,22.442275,南北雙向(區間測速),70
"""


def test_178168_types_bearings_and_area_prefix():
    cameras, unresolved, stats = parse_178168(CSV_178168, "2026-09-04")
    assert not unresolved
    by_desc = {cam.description: cam for cam in cameras}
    red = by_desc["桃園區 三民路一段與自強路口"]  # 行政區 prefixed when absent from the place
    assert red.type == "red_light" and red.bearing is None and red.speed_limit is None  # 雙向, '-'
    assert red.city == "桃園市"
    speed = by_desc["蘆竹區濱海路一段與海湖北路"]  # place already names the district
    assert speed.type == "fixed" and speed.speed_limit == 70  # 超速 keeps fixed for 25935/7320 twins
    assert by_desc["桃園區 三民路三段與中正路口"].type == "tech"  # 未停讓行人
    north = by_desc["桃園區 春日路與民光東路口"]
    assert north.bearing == 0.0 and north.speed_limit == 50  # 往北
    assert stats["178168_type:fixed"] == 2


def test_172174_suffixed_headers_and_split_limit():
    cameras, unresolved, stats = parse_172174(CSV_172174, "2026-09-04")
    assert not unresolved
    assert len(cameras) == 4
    by_desc = {cam.description: cam for cam in cameras}
    radar = by_desc["苗栗市 新川里柑園5號前處"]
    assert radar.type == "fixed" and radar.bearing == 270.0 and radar.speed_limit == 60  # 東向西
    assert radar.city == "苗栗縣"
    assert by_desc["銅鑼鄉 縣道128線與苗27線口處"].type == "red_light"
    assert by_desc["苗栗市 英才路與文發路口"].type == "fixed"  # 闖紅燈、測速 measures speed
    split = by_desc["竹南鎮 台61線91公里快（側）車道與博愛街口處"]
    assert split.speed_limit is None and split.bearing == 0.0  # 80（40）, 南向北
    assert stats["172174_type:fixed"] == 2 and stats["172174_type:red_light"] == 2


def test_178144_three_column_shape():
    cameras, unresolved, stats = parse_178144(CSV_178144, "2026-09-04")
    assert not unresolved
    assert [cam.description for cam in cameras] == ["新竹市北區經國路二段、中正路口", "新竹市東區經國路一段、公道五路口"]
    assert all(cam.type == "tech" and cam.city == "新竹市" for cam in cameras)
    assert all(cam.bearing is None and cam.speed_limit is None for cam in cameras)
    assert 24.8 < cameras[0].lat < 24.9 and 120.9 < cameras[0].lon < 121.0
    assert stats["178144_type:tech"] == 2
    # the header may lose its embedded space upstream
    cameras, _, _ = parse_178144(CSV_178144.replace("地 點", "地點", 1), "2026-09-04")
    assert len(cameras) == 2


def test_159972_glossed_headers_and_section_exclusion():
    cameras, unresolved, stats = parse_159972(CSV_159972, "2026-09-04")
    assert not unresolved
    assert stats["159972_sections_excluded"] == 1  # 台1線戰備道 區間測速 span
    assert [cam.description for cam in cameras] == ["屏東市逢甲路與復興路口", "里港鄉台3線與鐵店路口"]
    assert all(cam.type == "tech" and cam.city == "屏東縣" for cam in cameras)
    assert all(cam.bearing is None for cam in cameras)  # 單向 names no compass direction
    assert cameras[0].speed_limit == 50
    assert 22.6 < cameras[0].lat < 22.7 and 120.4 < cameras[0].lon < 120.5


# Kinmen: 座標緯度 carries the longitude (118.x) and 座標經度 the latitude (24.x).
CSV_178121 = """設備編號,縣市,取締項目,設置地點,座標緯度,座標經度,管轄分局
1,金門縣,闖紅燈、未依標誌標線號誌行駛、車不讓人,金城鎮民生路與民權路口,118.318362,24.437089,金城分局
7,金門縣,闖紅燈,金寧鄉伯玉路2段(盤果路口),118.340612,24.441227,金城分局
9,金門縣,跨越雙黃線,金門大橋,118.298374,24.452041,金城分局
10,金門縣,違規(臨時)停車,金城鎮民權路(西南門)光前路(金門高中),118.314528,24.433499,金城分局
"""


def test_178121_swapped_coordinates_and_types():
    cameras, unresolved, stats = parse_178121(CSV_178121, "2026-09-04")
    assert not unresolved
    assert len(cameras) == 3
    by_desc = {cam.description: cam for cam in cameras}
    red = by_desc["金城鎮民生路與民權路口"]
    assert red.type == "red_light" and red.city == "金門縣"
    assert 24.4 < red.lat < 24.5 and 118.3 < red.lon < 118.4  # un-swapped
    assert red.bearing is None and red.speed_limit is None
    assert by_desc["金寧鄉伯玉路2段(盤果路口)"].type == "red_light"
    assert by_desc["金門大橋"].type == "tech"  # 跨越雙黃線
    assert stats["178121_non_moving_skipped"] == 1  # 違規(臨時)停車
    assert stats["178121_type:red_light"] == 2 and stats["178121_type:tech"] == 1


# Taichung's own fixed list: no 縣市 column, four cardinal 往 directions + 雙向.
CSV_83881 = """設備編號,行政區,設置地點,取締項目,座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,中區,中區建國路與民權路口,闖紅燈、不依標誌、標線、號誌指示行駛,24.13584,120.68225,西往東,50,第一分局,
2,中區,中區三民路三段與公園路口,闖紅燈、不依標誌、標線、號誌指示行駛、超速,24.14563,120.68389,北往南,50,第一分局,
6,西區,西區忠明南路與忠明南路326巷口,不依標誌、標線、號誌指示行駛、超速,24.13749,120.65723,雙向,50,第一分局,
"""


def test_83881_taichung_fixed_city_and_types():
    cameras, unresolved, stats = parse_83881(CSV_83881, "2026-10-07")
    assert not unresolved
    assert [cam.city for cam in cameras] == ["臺中市"] * 3
    red, speed, dual = cameras
    assert red.type == "red_light" and red.bearing == 90.0 and red.speed_limit == 50
    assert red.description == "中區建國路與民權路口"  # district already in the text, no prefix
    assert speed.type == "fixed" and speed.bearing == 180.0
    assert dual.type == "fixed" and dual.bearing is None
    assert stats["83881_type:fixed"] == 2


CSV_27969 = """設備編號,縣市,行政區,設置地點,取締項目,座標緯度,座標經度,拍攝方向,速限,管轄分局,備註
1,彰化縣,彰化市,中山路與中正路口(省道),超速、闖紅燈,24.0841,120.552648,南向北,50,彰化分局,
3,彰化縣,彰化市,彰南路(\xa0台14線)與福興路口(省道),超速、闖紅燈,24.046296,120.621996,西向東,70,彰化分局,
"""


def test_27969_changhua_fixed():
    cameras, unresolved, _ = parse_27969(CSV_27969, "2026-10-07")
    assert not unresolved
    assert [cam.type for cam in cameras] == ["fixed", "fixed"]
    assert cameras[0].bearing == 0.0 and cameras[0].speed_limit == 50
    assert cameras[1].description == "彰化市 彰南路(\xa0台14線)與福興路口(省道)"
    assert cameras[1].city == "彰化縣"


# 新竹縣: bare 緯度/經度, 種類 column, junction devices with 拍攝方向 路口 and 速限 —.
CSV_109336 = """編號,縣市,行政區,種類,取締項目,設置地點,緯度,經度,拍攝方向,速限,轄區分局
1,新竹縣,竹北市,路口多功能科技執法,闖紅燈、未依標誌標線號誌行駛,中華路與中正東路口,24.838744,121.00524,路口,—,竹北分局
"""

CSV_173211 = """編號,縣市,行政區,種類,取締項目,設置地點,緯度,經度,拍攝方向,速限,轄區分局
1,新竹縣,竹北市,固定式測速,超速,竹北市中華路212號前北上,24.831233,121.002334,雙向,50,竹北分局
3,新竹縣,竹北市,固定式測速,超速,竹北市中華路與鳳岡路口北上,24.854761,121.002936,南往北,50,竹北分局
"""


def test_hsinchu_county_bare_coordinate_columns():
    cameras, unresolved, _ = parse_109336(CSV_109336, "2026-10-07")
    assert not unresolved
    (junction,) = cameras
    assert junction.type == "red_light"
    assert junction.bearing is None  # 路口: no direction → alert both ways
    assert junction.speed_limit is None  # —
    assert junction.lat == 24.838744 and junction.lon == 121.00524

    cameras, unresolved, _ = parse_173211(CSV_173211, "2026-10-07")
    assert not unresolved
    assert [cam.type for cam in cameras] == ["fixed", "fixed"]
    assert cameras[0].bearing is None and cameras[1].bearing == 0.0
    assert cameras[0].speed_limit == 50


# 臺東: Keelung-style suffixed columns, 座標緯度/座標經度 swapped, and a 區間 file
# whose coordinate fields hold both gantries.
CSV_178734_FIXED = """縣市,設備編號,型式,行政區,設置區域描述,設置地點(路口或路段),"取締項目(以""、""分隔)",座標緯度,座標經度,拍攝方向,速限,管轄分局,備註
臺東縣,1,,長濱鄉,,臺東縣長濱鄉臺11線84.13K(長光段),測速,121.46233,23.329169,南向北,50,交通警察隊,
"""

CSV_178734_TECH = """縣市,設備編號,型式,行政區,科技執法種類,"取締項目(以""、""分隔)",設置區域描述,設置地點(路口或路段),座標緯度,座標經度,拍攝方向,速限,轄區分局,備註,
臺東縣,1,,達仁鄉,路口多功能執法,禁駛、不遵守公路命令、任意變換車道或其他未依標誌標線號誌指示,草埔森永隧道北上,臺9線433.07~433.72K,120.832788,22.258216,北向南,,交通警察隊,,行經設有停車再開標誌不依規定停讓
"""

CSV_178734_SECTION = """縣市,設備編號,型式,行政區,設置區域描述,設置地點(路口或路段),"取締項目(以""、""分隔)",座標緯度,座標經度,拍攝方向,速限,管轄分局,備註
臺東縣,1,,達仁鄉,森永至壽卡休憩亭,臺9戊線3.94~9.92K,測速(區間平均速率),"120.8645642,22.2779495","120.841083,22.254910",南向北、北向南,40,交通警察隊,
"""


def test_178734_taitung_three_files_swapped_coords_and_sections():
    cameras, unresolved, _ = parse_178734(CSV_178734_FIXED, "2026-10-07")
    assert not unresolved
    (speed,) = cameras
    assert speed.type == "fixed"
    assert (speed.lat, speed.lon) == (23.329169, 121.46233)  # un-swapped
    assert speed.bearing == 0.0 and speed.speed_limit == 50
    assert speed.description == "臺東縣長濱鄉臺11線84.13K(長光段)"  # district already in the text

    cameras, unresolved, _ = parse_178734(CSV_178734_TECH, "2026-10-07")
    assert not unresolved
    (tech,) = cameras
    assert tech.type == "tech" and tech.bearing == 180.0 and tech.speed_limit is None
    assert tech.lat == 22.258216

    cameras, unresolved, stats = parse_178734(CSV_178734_SECTION, "2026-10-07")
    assert cameras == [] and not unresolved
    assert stats["178734_sections_excluded"] == 1


CSV_178734_TWO_DEVICES = """縣市,設備編號,型式,行政區,科技執法種類,"取締項目(以""、""分隔)",設置區域描述,設置地點(路口或路段),座標緯度,座標經度,拍攝方向,速限,轄區分局,備註,
臺東縣,8,,臺東市,路口多功能執法,闖紅燈、未禮讓行人或其他未依標誌標線號誌指示,,博愛路與鐵花路口(含桂林北路),"121.145427, 22.753813","121.145143, 22.753677",東向西、西向東,,交通警察隊,,
"""


def test_178734_two_devices_in_one_row():
    cameras, unresolved, _ = parse_178734(CSV_178734_TWO_DEVICES, "2026-10-07")
    assert not unresolved
    assert [(cam.lat, cam.lon) for cam in cameras] == [(22.753813, 121.145427), (22.753677, 121.145143)]
    assert {cam.type for cam in cameras} == {"red_light"}
    assert {cam.bearing for cam in cameras} == {None}  # 東向西、西向東 → both directions
    assert len({cam.id for cam in cameras}) == 2


CSV_38357 = """行政區,設置地點,取締項目,拍攝方向,限速（km／hr）,轄區分局,經度,緯度
南投市,南崗三路及成功三路口,超速、闖紅燈、違規（臨）停車、不依標誌、標線、號誌指示行駛、多車道右（左）轉彎，不先駛入外（內）側車道,南北雙向,60,南投分局,120.667283,23.930708
南投市,臺3線215.5公里處,超速,東西南北,砂石車50其他車種60,南投分局,120.689876,23.888296
"""


def test_38357_nantou_limit_column_and_multi_direction():
    cameras, unresolved, _ = parse_38357(CSV_38357, "2026-10-07")
    assert not unresolved
    assert [cam.city for cam in cameras] == ["南投縣", "南投縣"]
    assert cameras[0].type == "fixed" and cameras[0].speed_limit == 60 and cameras[0].bearing is None
    assert cameras[0].description == "南投市 南崗三路及成功三路口"
    assert cameras[1].bearing is None  # 東西南北: every direction
    assert cameras[1].speed_limit is None  # per-vehicle-class limit text


CSV_100855 = """設備編號,型式,縣市,行政區,科技執法種類,取締項目,設置區域描述,設置地點(路口或路段),座標緯度,座標經度,拍攝方向,速限,管轄單位
1,高解析度攝影鏡頭,,,交流道區重點違規錄影,跨越槽化線、跨越雙白線、未繫安全帶,林口A交流道,國道1號南向40.5 公里,25.065853,121.372111,南往北,,國道公路警一隊
"""


def test_100855_interchange_cameras_are_tech_on_the_freeway():
    cameras, unresolved, _ = parse_100855(CSV_100855, "2026-10-07")
    assert not unresolved
    (cam,) = cameras
    assert cam.type == "tech" and cam.city == "國道" and cam.bearing == 0.0 and cam.speed_limit is None
    assert cam.description == "國道1號南向40.5 公里"


# 2026-11 edition, verbatim: 縣市/行政區/速限 gone, full-width parentheses.
CSV_100855_2026_11 = """設備編號,型式,科技執法種類,取締項目,設置區域描述,設置地點（路口或路段）,座標緯度,座標經度,拍攝方向,管轄單位
1,高解析度攝影鏡頭,交流道區重點違規錄影,跨越槽化線、跨越雙白線、未繫安全帶,林口A交流道,國道1號南向40.5 公里,25.065853,121.372111,南往北,國道公路警一隊
3,高解析度攝影鏡頭,交流道區重點違規錄影,跨越槽化線、跨越雙白線,楊梅交流道,國道1號南向70.5公里,24.9015321,121.1546553,北往南,國道公路警一隊
"""


def test_100855_without_township_and_limit_columns():
    cameras, unresolved, _ = parse_100855(CSV_100855_2026_11, "2026-12-16")
    old, _, _ = parse_100855(CSV_100855, "2026-12-16")
    assert not unresolved and len(cameras) == 2
    assert cameras[0] == old[0]
    assert cameras[1].description == "國道1號南向70.5公里" and cameras[1].bearing == 180.0


def test_100855_still_requires_place_and_coordinates():
    broken = CSV_100855_2026_11.replace("座標緯度", "lat")
    with pytest.raises(SchemaError):
        parse_100855(broken, "2026-12-16")


CSV_164507 = """seqno,cityname,regionname,location,deptnm,branchnm,item,latitude,longitude,direct
1,新北市,八里區,八里區商港一路與商港路(往八里),新北市政府警察局,蘆洲分局,禁行大貨車,25.146701,121.394841," "
4,新北市,八里區,八里區賢三街與埤頭一街、二街(賢三街雙向),新北市政府警察局,蘆洲分局,禁行大貨車,25.157011,121.415049,雙向
5,新北市,八里區,八里區龍米路1段與關渡橋口,新北市政府警察局,蘆洲分局,跨越雙白線、跨越兩車道行駛,25.121325,121.455654," "
7,新北市,八里區,八里區觀海大道28號旁,新北市政府警察局,蘆洲分局,禁行大貨車,25.1599131,121.4294863,南向北
8,新北市,三芝區,三芝區淡金路一段與番社路口,新北市政府警察局,淡水分局,闖紅燈,25.258201,121.500933," "
9,新北市,中和區,中和區中山路二段與員山路口(中山路二段583號附近),新北市政府警察局,中和分局,行駛人行道、違規停車,24.99912,121.49234," "
10,新北市,板橋區,縣民大道三段公車站周邊,新北市政府警察局,板橋分局,違規(臨時)停車,25.01234,121.46789,西向東
"""


def test_164507_new_taipei_items_types_and_non_moving_rows():
    from twsp_pipeline.parse import SOURCE_164507, parse_164507

    cameras, unresolved, stats = parse_164507(CSV_164507, "2026-10-08T00:00")
    assert not unresolved
    # heavy-vehicle bans (rows 1, 4, 7) and parking-only (row 10) are skipped;
    # a parking item alongside a moving one (row 9) keeps the row.
    assert stats["164507_non_moving_skipped"] == 4
    assert [c.type for c in cameras] == ["tech", "red_light", "tech"]
    assert [c.bearing for c in cameras] == [None, None, None]  # blank `direct` = both directions
    assert cameras[1].description == "三芝區淡金路一段與番社路口"  # regionname already leads the location
    assert cameras[2].description.startswith("中和區中山路二段")
    assert {c.city for c in cameras} == {"新北市"} and {c.source for c in cameras} == {SOURCE_164507}
    assert all(c.speed_limit is None for c in cameras)


CSV_ELAND_FIXED = """設備編號,型式,縣市,行政區,設置區域描述,設置地點(路口或路段),"取締項目(以""、""分隔)",座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,雷達,宜蘭縣,宜蘭市,,台9線78k中山路五段南下,測速,24.778509,121.759296,北向南、南向北,60,宜蘭分局,
5,,宜蘭縣,宜蘭市,,191線與宜14線路口北上,闖紅燈,24.744093,121.781764,北向南、南向北,,宜蘭分局,
"""

CSV_ELAND_TECH = """設備編號,型式,縣市,行政區,科技執法種類,"取締項目(以""、""分隔)",設置區域描述,設置地點(路口或路段),座標緯度,座標經度,拍攝方向,速限,管轄單位,備註
1,,宜蘭縣,宜蘭市,路口多功能執法,闖紅燈、不暫停讓行人、直行車占用轉彎車道、多車道左、右轉彎不先駛入內、外車道、不依標誌、標線、號誌指示行駛,,舊城南路、神農路、中山路口,24.754467,121.752087,西向東,,宜蘭分局,
5,,宜蘭縣,宜蘭市,路口多功能執法,違規停車,,中山路一段370號前,24.731096,121.764908,西向東,,宜蘭分局,
"""


def test_yilan_portal_lists_use_the_county_standard_shape():
    from twsp_pipeline.parse import SOURCE_ELAND_FIXED, SOURCE_ELAND_TECH, parse_eland_fixed, parse_eland_tech

    fixed, unresolved, stats = parse_eland_fixed(CSV_ELAND_FIXED, "2026-10-08T00:00")
    assert not unresolved
    assert [(c.type, c.speed_limit, c.bearing) for c in fixed] == [("fixed", 60, None), ("red_light", None, None)]
    assert fixed[0].description == "宜蘭市 台9線78k中山路五段南下" and fixed[0].city == "宜蘭縣"
    assert {c.source for c in fixed} == {SOURCE_ELAND_FIXED}
    assert stats["e-land:fixed_type:fixed"] == 1  # non-gov.tw sources keep their full key in the stats

    tech, unresolved, stats = parse_eland_tech(CSV_ELAND_TECH, "2026-10-08T00:00")
    assert not unresolved
    assert [(c.type, c.bearing) for c in tech] == [("red_light", 90.0)]  # 西向東 = eastbound; the parking row is skipped
    assert stats["e-land:tech_non_moving_skipped"] == 1
    assert tech[0].source == SOURCE_ELAND_TECH


CSV_53645 = """編號,轄區分局,地址-行政區域代碼,行政區,設置位置,拍攝行向,速限
4,新營分局,67000010,新營區,長榮路一段與東泰路口,西向,60
119,第五分局,67000330,東區,北門路段(火車站前圓環至青年路)自動辨識違規停車及不依標線行駛科技執法系統【違規停車、違規臨時停車、違規占用機(慢)車優先道臨時停車及行駛等】,雙向,50
129,永康分局,67000190,永康區,中華路與中央路口【闖紅燈、紅燈右轉、紅燈越線、超速、未依標誌標線行駛等】,多向,50
154,第二分局,67000310,中西區,中成路與慈音街路口【行經閃紅號誌路口未停車再開等】,多向,50
167,善化分局,67000110,新市區,樹谷大道與紫楝路(王甲路)口【闖紅燈、超速、紅燈右轉、紅燈越線、未依標誌標線行駛等】,雙向,快車道60機慢車道40
126,永康分局,67000310,永康區,中華路與中華一路口周邊路段(近兵仔市場)【中華路東側自門牌96號至204號、中華路西側自門牌145號至213號】自動辨識違規停車及不依標線行駛科技執法系統【違規停車、違規臨時停車、違規占用機(慢)車優先道臨時停車及行駛等】,雙向,50
"""


def test_53645_tainan_rows_resolve_through_the_curated_geocode_table():
    from twsp_pipeline.parse import SOURCE_53645, parse_53645

    table = {
        "長榮路一段與東泰路口": ("23.3094", "120.3060"),
        "中華路與中央路口【闖紅燈、紅燈右轉、紅燈越線、超速、未依標誌標線行駛等】": ("23.0266", "120.2492"),
        "中成路與慈音街路口【行經閃紅號誌路口未停車再開等】": ("22.9896", "120.1984"),
    }
    cameras, unresolved, stats = parse_53645(CSV_53645, "2026-10-08T00:00", geocodes=table)
    # rows 119 and 126 enforce parking only (126 hides it behind a kerb-span bracket) → skipped;
    # row 167 has no geocode → unresolved, not dropped silently
    assert stats["53645_non_moving_skipped"] == 2
    assert stats["53645_geocode_missing"] == 1 and unresolved[0].reason.startswith("geocode missing")
    assert [(c.type, c.speed_limit, c.bearing) for c in cameras] == [
        ("fixed", 60, 270.0),  # plain row, 西向 = westbound
        ("fixed", 50, None),  # 超速 among the items wins over 闖紅燈; 多向 = both
        ("tech", 50, None),  # 未停車再開 is a moving violation, not parking
    ]
    assert cameras[1].description == "永康區 中華路與中央路口"  # items bracket stripped, district prefixed
    assert {c.city for c in cameras} == {"臺南市"} and {c.source for c in cameras} == {SOURCE_53645}


def test_53645_header_wrapped_inside_its_cell():
    # 2026-11 edition, header verbatim: a Seq column and 拍攝行向 broken over two lines.
    from twsp_pipeline.parse import parse_53645

    text = 'Seq,編號,轄區分局,行政區,設置位置,"拍攝\n行向",速限\r\n7,7,新營分局,新營區,長榮路一段與東泰路口,西向,60\r\n'
    cameras, unresolved, _ = parse_53645(text, "2026-12-16", geocodes={"長榮路一段與東泰路口": ("23.3094", "120.3060")})
    assert not unresolved
    assert [(c.speed_limit, c.bearing, c.description) for c in cameras] == [(60, 270.0, "新營區 長榮路一段與東泰路口")]


# 2026-11 editions, rows verbatim: items brackets gone, district sometimes glued
# to the place, numbered padding rows at the end of the sheet.
CSV_139129 = (
    'Seq,編號,轄區分局,行政區,設置位置,"拍攝\n行向",速限\r\n'
    "40,40,第二分局,中西區,中西區中華西路與府前路口,北向,60\r\n"
    "45,45,第二分局,中西區,中西區中成路與慈音街路口,多向,50\r\n"
    "69,69,第五分局,北區,小東路(成大醫院門診大樓前公車停靠站周邊),多向,50\r\n"
    "77,,,,,,\r\n"
)


def test_139129_tainan_tech_rows_match_the_table_across_wording_changes():
    from twsp_pipeline.parse import SOURCE_139129, parse_139129

    table = {
        "中華西路與府前路口【闖紅燈、超速等】": ("22.9873", "120.1884"),
        "中成路與慈音街路口【行經閃紅號誌路口未停車再開等】": ("22.9896", "120.1984"),
    }
    cameras, unresolved, stats = parse_139129(CSV_139129, "2026-12-16", geocodes=table)
    # the edition names no items: the table remembers 超速 for the first one
    assert [(c.type, c.bearing, c.speed_limit, c.description) for c in cameras] == [
        ("fixed", 0.0, 60, "中西區中華西路與府前路口"),
        ("tech", None, 50, "中西區中成路與慈音街路口"),
    ]
    assert {c.source for c in cameras} == {SOURCE_139129}
    # the bus-stop system is listed under `not_moving` in the shipped table
    assert not unresolved and stats["139129_non_moving_skipped"] == 1
    assert stats["139129_blank_rows"] == 1


def test_139129_zone_row_is_flagged_by_the_items_the_table_remembers():
    # Verbatim row 9 (2026-11): it no longer says 區間平均速率執法系統, and was
    # announced as a tech camera, five kilometres from the zone.
    from twsp_pipeline.parse import parse_139129

    zone = "一、市道182線27.2248公里至28.358公里處(往高雄)，速限50公里，取締項目：超速，偵測長度：1133.2公尺。"
    text = f'編號,行政區,設置位置,拍攝行向,速限\n9,龍崎區,"{zone}",雙向,50\n1,北區,某路與某街口,多向,50\n'
    table = {
        f"【區間平均速率執法系統】{zone}": ("22.939944", "120.422944"),
        "某路與某街口【闖紅燈】": ("23.0", "120.2"),
    }
    cameras, unresolved, _ = parse_139129(text, "2026-12-26", geocodes=table)
    assert not unresolved
    assert [(c.zone_row, c.type) for c in cameras] == [(True, "tech"), (False, "red_light")]


def test_tainan_row_without_a_table_entry_is_reported():
    from twsp_pipeline.parse import parse_139129

    text = "編號,行政區,設置位置,拍攝行向,速限\n1,北區,某某路與新設路口,多向,50\n"
    cameras, unresolved, stats = parse_139129(text, "2026-12-25", geocodes={})
    assert not cameras and len(unresolved) == 1 and stats["139129_geocode_missing"] == 1


def test_tainan_dash_and_word_spell_the_same_junction():
    from twsp_pipeline.parse import parse_53645

    text = "編號,行政區,設置位置,拍攝行向,速限\n1,北區,東豐路-長榮路口,多向,50\n"
    table = {"東豐路與長榮路口【闖紅燈、超速】": ("23.002753", "120.222498")}
    cameras, unresolved, _ = parse_53645(text, "2026-12-25", geocodes=table)
    assert not unresolved and [c.type for c in cameras] == ["fixed"]


def test_tainan_loose_match_never_guesses_between_two_places():
    from twsp_pipeline.parse import parse_53645

    table = {"台1線與中山路口【超速】": ("23.0", "120.2"), "臺1線與中山路口【闖紅燈】": ("23.1", "120.3")}
    text = "編號,行政區,設置位置,拍攝行向,速限\n1,永康區,臺1線與中山路口,北向,50\n"
    cameras, unresolved, _ = parse_53645(text, "2026-12-16", geocodes=table)
    assert not cameras and len(unresolved) == 1
