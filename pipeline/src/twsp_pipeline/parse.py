"""Per-source CSV parsers. Each returns (cameras, unresolved, stats).

Parsers fail loudly if expected columns disappear — a renamed column must
break the weekly build, not silently produce an empty database.
"""

import csv
import io
import re
from collections import Counter
from pathlib import Path

import yaml

from .model import Camera, Unresolved
from .normalize import make_id, parse_bearing, parse_limit, slow_lane_limit, states_both_directions
from .projection import CoordinateError, normalize_coords

SOURCE_7320 = "gov.tw:7320"
SOURCE_13940 = "gov.tw:13940"
SOURCE_130111 = "gov.tw:130111"
SOURCE_135957 = "gov.tw:135957"
SOURCE_170673 = "gov.tw:170673"
SOURCE_25935 = "gov.tw:25935"
SOURCE_176549 = "gov.tw:176549"
SOURCE_176555 = "gov.tw:176555"
SOURCE_176558 = "gov.tw:176558"
SOURCE_176560 = "gov.tw:176560"
SOURCE_176561 = "gov.tw:176561"
SOURCE_177827 = "gov.tw:177827"
SOURCE_172905 = "gov.tw:172905"
SOURCE_178358 = "gov.tw:178358"
SOURCE_178357 = "gov.tw:178357"
SOURCE_178159 = "gov.tw:178159"
SOURCE_156415 = "gov.tw:156415"
SOURCE_172940 = "gov.tw:172940"
SOURCE_100856 = "gov.tw:100856"
SOURCE_178168 = "gov.tw:178168"
SOURCE_172174 = "gov.tw:172174"
SOURCE_178144 = "gov.tw:178144"
SOURCE_159972 = "gov.tw:159972"
SOURCE_178121 = "gov.tw:178121"
SOURCE_83881 = "gov.tw:83881"
SOURCE_27969 = "gov.tw:27969"
SOURCE_109336 = "gov.tw:109336"
SOURCE_173211 = "gov.tw:173211"
SOURCE_178734 = "gov.tw:178734"
SOURCE_38357 = "gov.tw:38357"
SOURCE_100855 = "gov.tw:100855"
SOURCE_164507 = "gov.tw:164507"
SOURCE_53645 = "gov.tw:53645"
SOURCE_139129 = "gov.tw:139129"
# County-portal sources (fetch.DirectDataset): not data.gov.tw ids.
SOURCE_ELAND_FIXED = "e-land:fixed"
SOURCE_ELAND_TECH = "e-land:tech"


class SchemaError(RuntimeError):
    pass


def _require_columns(fieldnames: list[str] | None, required: set[str], source: str) -> None:
    found = set(fieldnames or [])
    missing = required - found
    if missing:
        raise SchemaError(f"{source}: missing columns {sorted(missing)}; found {sorted(found)}")


def _strip_bom(text: str) -> str:
    """decode_bytes strips one UTF-8 BOM; 170673 ships its header with two."""
    return text.lstrip("\ufeff")


def _is_section(text: str) -> bool:
    """區間測速 / 區間平均速率執法 rows are average-speed sections: they need
    curated entry/exit pairs (pipeline/data/sections.yaml), not point alerts."""
    return "區間" in text


# Enforcement that never concerns a moving rider: parking (違規停車, 違規(臨時)
# 停車) and vehicle-class bans (禁行大貨車/聯結車, 限制車種). A row whose every
# item is one of these is skipped — the same call the baseline made when it
# declined 高雄's 限制車種 and 違規停車 datasets — and counted in the stats.
# 停車 alone would also catch 「行經閃紅號誌路口未停車再開」 (failing to stop —
# a moving violation), so parking needs its 違規/臨時 qualifier.
_NON_MOVING = re.compile(r"違規.{0,8}停車|臨時停車|禁行(?:大貨車|聯結車|大型車|砂石車|貨車)|限制車種|車種(?:管制|限制)")


def _enforcement_type(items: str) -> str:
    """Speed-measuring rows stay `fixed` whatever else they enforce, so they
    dedupe against their national 7320 twins and announce the limit."""
    if "超速" in items or "測速" in items:
        return "fixed"
    return "red_light" if "闖紅燈" in items else "tech"


def _only_non_moving(items: str) -> bool:
    parts = [p for p in re.split(r"[、，,/;；]", items) if p.strip()]
    return bool(parts) and all(_NON_MOVING.search(p) for p in parts)


def parse_7320(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """National speed-enforcement points (fixed cameras), English headers.
    Quirk: the first data row repeats the header in Chinese — skip it."""
    reader = csv.DictReader(io.StringIO(text))
    _require_columns(
        reader.fieldnames, {"CityName", "Address", "Longitude", "Latitude", "direct", "limit"}, SOURCE_7320
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        if (row.get("Longitude") or "").strip() == "經度":
            stats["skipped_zh_header"] += 1
            continue
        # Average-speed rows are kept as points: sections.py removes the ones a
        # curated zone replaces, and an uncurated zone keeps at least this
        # alert. The flag is in `direct` (「南北雙向(區間測速)」); only some rows
        # repeat it in the address, and 27 zones went unnoticed until 2026-12
        # because nothing read it.
        address = (row.get("Address") or "").strip()
        zone_row = _is_section(address) or _is_section(row.get("direct") or "")
        if zone_row:
            stats["zone_row_kept_as_point"] += 1
        limits = [limit for limit in (parse_limit(row.get("limit")), slow_lane_limit(address)) if limit is not None]
        bearing = parse_bearing(row.get("direct"))
        if bearing is None and (row.get("direct") or "").strip():
            stats[f"bearing_both_or_unparsed:{row['direct'].strip()}"] += 1
        try:
            lat, lon = normalize_coords(row.get("Latitude"), row.get("Longitude"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_7320, str(e), dict(row)))
            continue
        cameras.append(
            Camera(
                id=make_id(SOURCE_7320, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type="fixed",
                speed_limit=min(limits, default=None),
                bearing=bearing,
                city=(row.get("CityName") or "").strip(),
                description=address,
                source=SOURCE_7320,
                last_seen=today,
                explicit_both=states_both_directions(row.get("direct")),
                zone_row=zone_row,
            )
        )
    return cameras, unresolved, stats


def parse_13940(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Freeway fixed speed cameras, Chinese headers, stable equipment ids."""
    reader = csv.DictReader(io.StringIO(text))
    _require_columns(
        reader.fieldnames, {"設備編號", "設置地點", "座標緯度", "座標經度", "拍攝方向", "速限"}, SOURCE_13940
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_13940, str(e), dict(row)))
            continue
        description = (row.get("設置地點") or "").strip()
        area = (row.get("設置區域描述") or "").strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        if _is_section(description) or _is_section((row.get("取締項目") or "")):
            stats["skipped_section_row"] += 1
            continue
        stats[f"enforcement:{(row.get('取締項目') or '?').strip()}"] += 1
        cameras.append(
            Camera(
                id=f"13940-{(row.get('設備編號') or '').strip()}",
                lat=lat,
                lon=lon,
                type="fixed",
                speed_limit=parse_limit(row.get("速限")),
                bearing=parse_bearing(row.get("拍攝方向")),
                city=(row.get("縣市") or "").strip() or "國道",
                description=description,
                source=SOURCE_13940,
                last_seen=today,
                explicit_both=states_both_directions(row.get("拍攝方向")),
            )
        )
    return cameras, unresolved, stats


def parse_100856(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Freeway-police red-light cameras on interchange ramps (國道公路警察局
    闖紅燈照相地點). Ten rows, no direction or limit. The 國道N號 prefix is kept
    on the description so freeway_check can corridor-test the row: upstream
    ships at least one ramp tens of km from the interchange it names."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(reader.fieldnames, {"道路編號", "設置地點", "WGS84_東_經度", "WGS84_北_緯度"}, SOURCE_100856)
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        road = (row.get("道路編號") or "").strip()
        place = (row.get("設置地點") or "").strip()
        try:
            lat, lon = normalize_coords(row.get("WGS84_北_緯度"), row.get("WGS84_東_經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_100856, str(e), dict(row)))
            continue
        stats["100856_type:red_light"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_100856, lat, lon, None),
                lat=lat,
                lon=lon,
                type="red_light",
                speed_limit=None,
                bearing=None,
                city="國道",
                description=f"{road} {place}".strip(),
                source=SOURCE_100856,
                last_seen=today,
            )
        )
    return cameras, unresolved, stats


def parse_130111(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taipei fixed enforcement cameras (臺北市固定測速照相地點表). 功能 mixes
    測速/闖紅燈/區間 combinations: anything that measures speed stays `fixed`
    so it dedupes against its national 7320 twin; red-light-only devices
    become `red_light` — the first such points in the database."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(
        reader.fieldnames, {"功能", "設置路段", "設置地點", "緯度", "經度", "拍攝方向", "速限-速度限制"}, SOURCE_130111
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        function = (row.get("功能") or "").strip()
        if _is_section(function):
            stats["130111_sections_excluded"] += 1
            continue
        if "測速" in function:
            cam_type = "fixed"
        elif "闖紅燈" in function:
            cam_type = "red_light"
        else:
            cam_type = "tech"
        try:
            lat, lon = normalize_coords(row.get("緯度"), row.get("經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_130111, str(e), dict(row)))
            continue
        bearing = parse_bearing(row.get("拍攝方向"))
        road = (row.get("設置路段") or "").strip()
        spot = (row.get("設置地點") or "").strip()
        stats[f"130111_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_130111, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=parse_limit(row.get("速限-速度限制")),
                bearing=bearing,
                city=(row.get("縣市") or "").strip() or "臺北市",
                description=f"{road} {spot}".strip(),
                source=SOURCE_130111,
                last_seen=today,
                explicit_both=states_both_directions(row.get("拍攝方向")),
            )
        )
    return cameras, unresolved, stats


# Taipei publishes the location column with full-width parentheses; keep the
# ASCII and bare spellings as fallbacks in case it drifts toward the county
# template (Keelung 178159 uses ASCII, Penghu 172940 dropped the suffix).
_PLACE_COLS_135957 = ("設置地點（路口或路段）", "設置地點(路口或路段)", "設置地點")


def parse_135957(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taipei tech-enforcement devices (臺北市智慧管理科技執法設備資料表).
    Re-published in 2026-08 on the county-standard template (Big5; 科技執法種類,
    設置地點（路口或路段）, 座標緯度/座標經度) — the old 名稱/取締路段/座標-X/座標-Y
    shape is gone. No 拍攝方向 or 速限 columns: bearing stays null (alert both
    ways) and no limit is stored; 130111 twins donate both at dedupe."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    fields = set(reader.fieldnames or ())
    place_col = next((c for c in _PLACE_COLS_135957 if c in fields), _PLACE_COLS_135957[0])
    _require_columns(
        reader.fieldnames, {"科技執法種類", "取締項目", place_col, "座標緯度", "座標經度"}, SOURCE_135957
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        kind = (row.get("科技執法種類") or "").strip()
        items = (row.get("取締項目") or "").strip()
        if _is_section(kind) or _is_section(items):
            stats["135957_sections_excluded"] += 1
            continue
        if _only_non_moving(items):
            stats["135957_non_moving_skipped"] += 1
            continue
        cam_type = "red_light" if "闖紅燈" in items else "tech"
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_135957, str(e), dict(row)))
            continue
        stats[f"135957_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_135957, lat, lon, None),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=None,
                bearing=None,
                city=(row.get("縣市") or "").strip() or "臺北市",
                description=(row.get(place_col) or "").strip(),
                source=SOURCE_135957,
                last_seen=today,
            )
        )
    return cameras, unresolved, stats


def parse_170673(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taichung tech enforcement (臺中市科技執法取締地點). Quirks: the header
    carries a double BOM, 經度/緯度 hold each other's values (normalize_coords
    un-swaps them), and section rows put the literal text 區間測速 in both
    coordinate fields."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(
        reader.fieldnames, {"編號", "科技執法種類", "設置地點", "取締項目", "經度", "緯度"}, SOURCE_170673
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        kind = (row.get("科技執法種類") or "").strip()
        items = (row.get("取締項目") or "").strip()
        if _is_section(kind):
            stats["170673_sections_excluded"] += 1
            continue
        if _only_non_moving(items):
            stats["170673_non_moving_skipped"] += 1
            continue
        cam_type = "red_light" if "闖紅燈" in items or "闖紅燈" in kind else "tech"
        try:
            lat, lon = normalize_coords(row.get("緯度"), row.get("經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_170673, str(e), dict(row)))
            continue
        stats[f"170673_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_170673, lat, lon, None),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=None,
                bearing=None,
                city="臺中市",
                description=(row.get("設置地點") or "").strip(),
                source=SOURCE_170673,
                last_seen=today,
            )
        )
    return cameras, unresolved, stats


def parse_25935(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taoyuan speed cameras (桃園市測速照相設備地點); same shape as 13940 but
    with 設置地點_路口或路段 and a 取締項目 that decides the camera type. Its
    average-speed rows say so in 型式 (區間平均速率執法) and give the entry
    gantry of each direction."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(
        reader.fieldnames,
        {"設備編號", "設置地點_路口或路段", "取締項目", "座標緯度", "座標經度", "拍攝方向", "速限"},
        SOURCE_25935,
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        items = (row.get("取締項目") or "").strip()
        if _is_section(items):
            stats["25935_sections_excluded"] += 1
            continue
        cam_type = _enforcement_type(items)
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_25935, str(e), dict(row)))
            continue
        description = (row.get("設置地點_路口或路段") or "").strip()
        area = (row.get("設置區域描述") or "").strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        equipment_id = (row.get("設備編號") or "").strip()
        bearing = parse_bearing(row.get("拍攝方向"))
        stats[f"25935_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=f"25935-{equipment_id}" if equipment_id else make_id(SOURCE_25935, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=parse_limit(row.get("速限")),
                bearing=bearing,
                city=(row.get("縣市") or "").strip() or "桃園市",
                description=description,
                source=SOURCE_25935,
                last_seen=today,
                explicit_both=states_both_directions(row.get("拍攝方向")),
                zone_row=_is_section(row.get("型式") or ""),
            )
        )
    return cameras, unresolved, stats


def parse_176549(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung fixed enforcement cameras (高雄市115年固定式違規照相科技執法
    設備設置地點一覽表). 測照型式 mixes 闖紅燈/超速 combinations: anything
    measuring speed stays `fixed` (dedupes against national twins, keeps the
    speed limit); red-light-only devices become `red_light`."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(
        reader.fieldnames, {"編號", "測照地點", "測照方向", "速限", "測照型式", "座標緯度", "座標經度"}, SOURCE_176549
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        kind = (row.get("測照型式") or "").strip()
        if _is_section(kind):
            stats["176549_sections_excluded"] += 1
            continue
        if "超速" in kind:
            cam_type = "fixed"
        elif "闖紅燈" in kind:
            cam_type = "red_light"
        else:
            cam_type = "tech"
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_176549, str(e), dict(row)))
            continue
        description = (row.get("測照地點") or "").strip()
        area = (row.get("行政區") or "").strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        bearing = parse_bearing(row.get("測照方向"))
        # 速限 like 50/40 lists car/truck limits — keep the general (first) one.
        limit = parse_limit((row.get("速限") or "").split("/")[0])
        stats[f"176549_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_176549, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=limit,
                bearing=bearing,
                city="高雄市",
                description=description,
                source=SOURCE_176549,
                last_seen=today,
                explicit_both=states_both_directions(row.get("測照方向")),
            )
        )
    return cameras, unresolved, stats


def _parse_kaohsiung_tech(
    text: str, today: str, source: str, place_col: str
) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Shared shape of Kaohsiung's 科技執法 datasets: 編號/測照行向/取締項目 +
    座標緯度/座標經度, with the location under 地點 or 設置位置."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(reader.fieldnames, {"編號", place_col, "測照行向", "取締項目", "座標緯度", "座標經度"}, source)
    dataset_id = source.rsplit(":", 1)[-1]
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        items = (row.get("取締項目") or "").strip()
        if _is_section(items):
            stats[f"{dataset_id}_sections_excluded"] += 1
            continue
        cam_type = _enforcement_type(items)
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(source, str(e), dict(row)))
            continue
        bearing = parse_bearing(row.get("測照行向"))
        stats[f"{dataset_id}_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(source, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=None,
                bearing=bearing,
                city="高雄市",
                description=(row.get(place_col) or "").strip(),
                source=source,
                last_seen=today,
                explicit_both=states_both_directions(row.get("測照行向")),
            )
        )
    return cameras, unresolved, stats


def parse_176555(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung 不停讓行人 enforcement (高雄市115年不停讓行人科技執法監測系統)."""
    return _parse_kaohsiung_tech(text, today, SOURCE_176555, "設置位置")


def parse_176558(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung traffic-bureau tech enforcement (高雄市115年交通局建置科技執法
    設備設置地點) — current successor of the retired 111年 dataset 160171."""
    return _parse_kaohsiung_tech(text, today, SOURCE_176558, "地點")


def parse_176560(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung light-rail corridor enforcement (高雄市115年捷運局輕軌沿線建置
    科技執法設備設置地點)."""
    return _parse_kaohsiung_tech(text, today, SOURCE_176560, "地點")


def parse_176561(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung intersection enforcement (高雄市115年路口科技執法監測系統設置
    地點); carries a stray remarks column (Column1) we ignore."""
    return _parse_kaohsiung_tech(text, today, SOURCE_176561, "設置位置")


def parse_177827(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kaohsiung rental-vehicle pedestrian-yield enforcement (高雄市115年租賃式
    車不停讓行人科技執法地點)."""
    return _parse_kaohsiung_tech(text, today, SOURCE_177827, "設置位置")


_KIND_COLS = ("科技執法種類", "種類")
_LAT_COLS = ("座標緯度", "緯度")
_LON_COLS = ("座標經度", "經度")
_LIMIT_COLS = ("速限", "限速（km／hr）", "限速")


def _first_present(candidates: tuple[str, ...], fields: set[str]) -> str:
    return next((c for c in candidates if c in fields), candidates[0])


def _coordinate_pairs(lat_raw: str | None, lon_raw: str | None) -> list[tuple[str, str]]:
    """Usually one (lat, lon) pair. 臺東 178734 lists two devices of one
    junction as "lon, lat" in EACH coordinate column — then each column is a
    device of its own (normalize_coords un-swaps the order)."""
    lat_raw = lat_raw or ""
    lon_raw = lon_raw or ""
    if "," in lat_raw and "," in lon_raw:
        pairs = []
        for field in (lat_raw, lon_raw):
            first, second = field.split(",", 1)
            pairs.append((first.strip(), second.strip()))
        return pairs
    return [(lat_raw, lon_raw)]


def _parse_county_standard(
    text: str,
    today: str,
    source: str,
    place_cols: tuple[str, ...],
    items_cols: tuple[str, ...],
    city: str | None = None,
    area_and_limit_optional: bool = False,
) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Shared county open-data shape (彰化/基隆/澎湖/臺中/新竹縣/臺東): 13940-family
    Chinese columns, with per-county suffix variations on the location and
    items column names. Those names drift upstream (澎湖 172940 dropped the
    (路口或路段) suffix in 2026-08), so both are candidate lists — the first
    present in the header wins; none present still raises SchemaError. The
    coordinate columns are 座標緯度/座標經度 or bare 緯度/經度 (新竹縣), and a
    dataset that omits 縣市 (臺中 83881) passes its city explicitly.
    Speed-measuring rows stay `fixed` so they dedupe against their national
    7320 twins (彰化's list is byte-identical positions).
    `area_and_limit_optional` is for a list that has neither a township nor a
    speed limit to give (國道 100855 dropped both empty columns in 2026-11)."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    fields = set(reader.fieldnames or ())
    place_col = _first_present(place_cols, fields)
    items_col = _first_present(items_cols, fields)
    kind_col = _first_present(_KIND_COLS, fields)
    lat_col = _first_present(_LAT_COLS, fields)
    lon_col = _first_present(_LON_COLS, fields)
    limit_col = _first_present(_LIMIT_COLS, fields)
    required = {place_col, items_col, lat_col, lon_col, "拍攝方向"}
    if not area_and_limit_optional:
        required |= {"行政區", limit_col}
    if city is None:
        required.add("縣市")
    _require_columns(reader.fieldnames, required, source)
    dataset_id = source.split(":", 1)[1] if source.startswith("gov.tw:") else source
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        items = (row.get(items_col) or "").strip()
        kind = (row.get(kind_col) or "").strip()
        if _is_section(items) or _is_section(kind):
            stats[f"{dataset_id}_sections_excluded"] += 1
            continue
        if _only_non_moving(items):
            stats[f"{dataset_id}_non_moving_skipped"] += 1
            continue
        cam_type = _enforcement_type(items)
        description = (row.get(place_col) or "").strip()
        area = (row.get("行政區") or "").strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        bearing = parse_bearing(row.get("拍攝方向"))
        for lat_raw, lon_raw in _coordinate_pairs(row.get(lat_col), row.get(lon_col)):
            try:
                lat, lon = normalize_coords(lat_raw, lon_raw)
            except CoordinateError as e:
                unresolved.append(Unresolved(source, str(e), dict(row)))
                continue
            stats[f"{dataset_id}_type:{cam_type}"] += 1
            cameras.append(
                Camera(
                    id=make_id(source, lat, lon, bearing),
                    lat=lat,
                    lon=lon,
                    type=cam_type,
                    speed_limit=parse_limit(row.get(limit_col)),
                    bearing=bearing,
                    city=city if city is not None else (row.get("縣市") or "").strip(),
                    description=description,
                    source=source,
                    last_seen=today,
                    explicit_both=states_both_directions(row.get("拍攝方向")),
                )
            )
    return cameras, unresolved, stats


def parse_172905(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Changhua tech enforcement (彰化縣警察局固定式科技執法設備設置地點)."""
    return _parse_county_standard(text, today, SOURCE_172905, ("設置地點",), ("取締項目",))


_SUFFIXED_PLACE_COLS = ("設置地點(路口或路段)", "設置地點（路口或路段）", "設置地點")
_SUFFIXED_ITEMS_COLS = ('取締項目(以"、"分隔)', "取締項目")


def parse_178159(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Keelung tech enforcement (基隆市科技執法取締地點)."""
    return _parse_county_standard(text, today, SOURCE_178159, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


def parse_156415(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Penghu fixed cameras (澎湖縣固定測速照相設置地點表)."""
    return _parse_county_standard(text, today, SOURCE_156415, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


def parse_172940(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Penghu tech enforcement (澎湖縣科技執法地點); overlaps 156415 at shared
    intersections — both classify speed rows `fixed`, so dedupe collapses them."""
    return _parse_county_standard(text, today, SOURCE_172940, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


def _parse_yunlin(text: str, today: str, source: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Yunlin lists (1150817 雲林縣警察局…一覽表). The English header row is a
    veneer: the first data row repeats the real header in Chinese (skipped,
    like 7320), and Remark holds the police branch. The columns were renamed
    between the July and August editions (location/direction/speed →
    Address/direct/limit) and Latitude/Longitude hold each other's values in
    the latter (normalize_coords un-swaps them)."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    fields = set(reader.fieldnames or ())
    place_col = _first_present(("Address", "location"), fields)
    direction_col = _first_present(("direct", "direction"), fields)
    speed_col = _first_present(("limit", "speed"), fields)
    _require_columns(
        reader.fieldnames, {"project", place_col, direction_col, speed_col, "ban", "Latitude", "Longitude"}, source
    )
    dataset_id = source.rsplit(":", 1)[-1]
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        if (row.get(place_col) or "").strip() == "設置地點":
            stats[f"{dataset_id}_skipped_zh_header"] += 1
            continue
        items = (row.get("ban") or "").strip()
        if _is_section(items):
            stats[f"{dataset_id}_sections_excluded"] += 1
            continue
        cam_type = _enforcement_type(items)
        try:
            lat, lon = normalize_coords(row.get("Latitude"), row.get("Longitude"))
        except CoordinateError as e:
            unresolved.append(Unresolved(source, str(e), dict(row)))
            continue
        bearing = parse_bearing(row.get(direction_col))
        stats[f"{dataset_id}_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(source, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=parse_limit(row.get(speed_col)),
                bearing=bearing,
                city="雲林縣",
                description=(row.get(place_col) or "").strip(),
                source=source,
                last_seen=today,
                explicit_both=states_both_directions(row.get(direction_col)),
            )
        )
    return cameras, unresolved, stats


def parse_178358(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Yunlin fixed speed cameras (1150817 雲林縣警察局固定式測速照相設備)."""
    return _parse_yunlin(text, today, SOURCE_178358)


def parse_178357(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Yunlin tech enforcement (1150817 雲林縣警察局科技執法設備)."""
    return _parse_yunlin(text, today, SOURCE_178357)


def parse_178168(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taoyuan tech enforcement (桃園市科技執法設備地點): county-standard columns
    with an underscore-suffixed location column. 速限 is '-' on most rows and
    拍攝方向 mostly 雙向, so few rows carry a bearing or limit; rows listing 超速
    stay `fixed` so they dedupe against their 25935/7320 twins."""
    return _parse_county_standard(text, today, SOURCE_178168, ("設置地點_路口或路段", "設置地點"), ("取締項目",))


def parse_172174(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Miaoli fixed speed and red-light cameras (苗栗縣固定式闖紅燈、測速照相設備
    取締地點): Keelung-style suffixed county-standard columns plus a trailing
    unnamed column. 速限 '80（40）' (car/scooter) parses as no limit."""
    return _parse_county_standard(text, today, SOURCE_172174, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


_PLACE_COLS_178144 = ("地 點", "地點")


def parse_178144(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Hsinchu City tech enforcement (新竹市科技執法點位資訊): three columns —
    a location header with an embedded space, 經度, 緯度. No items, direction
    or limit, so every row is `tech` with a null bearing."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    fields = set(reader.fieldnames or ())
    place_col = next((c for c in _PLACE_COLS_178144 if c in fields), _PLACE_COLS_178144[0])
    _require_columns(reader.fieldnames, {place_col, "經度", "緯度"}, SOURCE_178144)
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        place = (row.get(place_col) or "").strip()
        if _is_section(place):
            stats["178144_sections_excluded"] += 1
            continue
        try:
            lat, lon = normalize_coords(row.get("緯度"), row.get("經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_178144, str(e), dict(row)))
            continue
        stats["178144_type:tech"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_178144, lat, lon, None),
                lat=lat,
                lon=lon,
                type="tech",
                speed_limit=None,
                bearing=None,
                city="新竹市",
                description=place,
                source=SOURCE_178144,
                last_seen=today,
            )
        )
    return cameras, unresolved, stats


# 159972 glosses 7320's English headers in parentheses: CityName(設置縣市).
_HEADER_GLOSS = re.compile(r"\(.*?\)\s*$")


def parse_159972(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Pingtung tech enforcement (屏東縣科技執法路段及項目): 7320's English
    headers with a Chinese gloss in parentheses. 拍攝方向 is 單向 (no bearing)
    on point rows and 雙向(區間測速) on the three average-speed rows, which are
    excluded here and tracked as sections.yaml candidates."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    reader.fieldnames = [_HEADER_GLOSS.sub("", name or "").strip() for name in (reader.fieldnames or [])]
    _require_columns(
        reader.fieldnames, {"CityName", "Address", "Longitude", "Latitude", "direct", "limit"}, SOURCE_159972
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        direct = (row.get("direct") or "").strip()
        address = (row.get("Address") or "").strip()
        if _is_section(direct) or _is_section(address):
            stats["159972_sections_excluded"] += 1
            continue
        bearing = parse_bearing(direct)
        try:
            lat, lon = normalize_coords(row.get("Latitude"), row.get("Longitude"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_159972, str(e), dict(row)))
            continue
        region = (row.get("RegionName") or "").strip()
        description = address if not region or region in address else f"{region} {address}"
        stats["159972_type:tech"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_159972, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type="tech",
                speed_limit=parse_limit(row.get("limit")),
                bearing=bearing,
                city=(row.get("CityName") or "").strip() or "屏東縣",
                description=description,
                source=SOURCE_159972,
                last_seen=today,
                explicit_both=states_both_directions(direct),
            )
        )
    return cameras, unresolved, stats


def parse_178121(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Kinmen tech enforcement (金門縣固定式科學儀器執法設備設置地點-科技執法).
    座標緯度 holds the longitude and 座標經度 the latitude (normalize_coords
    un-swaps); no direction or limit columns. The host omits its TWCA
    intermediate certificate, which fetch.py bundles."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(reader.fieldnames, {"取締項目", "設置地點", "座標緯度", "座標經度"}, SOURCE_178121)
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        items = (row.get("取締項目") or "").strip()
        place = (row.get("設置地點") or "").strip()
        if _is_section(items) or _is_section(place):
            stats["178121_sections_excluded"] += 1
            continue
        if _only_non_moving(items):
            stats["178121_non_moving_skipped"] += 1
            continue
        cam_type = "red_light" if "闖紅燈" in items else "tech"
        try:
            lat, lon = normalize_coords(row.get("座標緯度"), row.get("座標經度"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_178121, str(e), dict(row)))
            continue
        stats[f"178121_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_178121, lat, lon, None),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=None,
                bearing=None,
                city=(row.get("縣市") or "").strip() or "金門縣",
                description=place,
                source=SOURCE_178121,
                last_seen=today,
            )
        )
    return cameras, unresolved, stats


def parse_83881(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taichung fixed enforcement (臺中市科學儀器執法設備取締地點(固定式)): the
    police's own list of every fixed device — 224 rows in 2026-10 against the
    176 Taichung rows of the national set, which lacks the city's red-light
    cameras entirely. County-standard columns without 縣市; 拍攝方向 uses the
    four cardinal 北往南-style values and 雙向. Rows listing 超速 stay `fixed`
    so they dedupe against their 7320 twins (geocodes differ by up to ~120 m,
    see dedupe.CROSS_SOURCE_DIRECTED_RADIUS_M)."""
    return _parse_county_standard(text, today, SOURCE_83881, ("設置地點",), ("取締項目",), city="臺中市")


def parse_27969(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Changhua fixed speed and red-light cameras (彰化縣警察局固定式取締違規照相
    設備設置地點一覽表): county-standard columns; 設置地點 carries non-breaking
    spaces that strip() removes."""
    return _parse_county_standard(text, today, SOURCE_27969, ("設置地點",), ("取締項目",))


def _parse_hsinchu_county(text: str, today: str, source: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """新竹縣 publishes bare 緯度/經度 columns and a 種類 column; junction
    devices carry 拍攝方向 '路口' (no direction → alert both ways) and 速限 '—'."""
    return _parse_county_standard(text, today, source, ("設置地點",), ("取締項目",))


def parse_109336(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Hsinchu County junction enforcement (新竹縣政府警察局固定式科學儀器執法設備設置地點)."""
    return _parse_hsinchu_county(text, today, SOURCE_109336)


def parse_173211(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Hsinchu County fixed speed cameras (新竹縣政府警察局固定測速設置地點)."""
    return _parse_hsinchu_county(text, today, SOURCE_173211)


def parse_178734(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Taitung (臺東縣警察局取締違規照相設備暨科技執法偵測設置地點一覽表): three
    Big5 files behind one resource URL (fixed, tech, 區間), Keelung-style
    suffixed columns, 座標緯度/座標經度 holding each other's values
    (normalize_coords un-swaps them). The 區間 rows list both gantries as
    "lat1,lat2" and are excluded as sections (curated in sections.yaml)."""
    return _parse_county_standard(text, today, SOURCE_178734, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


def parse_38357(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Nantou fixed cameras (南投縣政府警察局固定式自動測速照相桿): bare 緯度/經度,
    the limit column is 限速（km／hr）, no 縣市 column, and multi-direction poles
    are tagged 東西南北 (no bearing → both directions). Its host dropped
    connections through 2026-08; the snapshot fallback covers relapses."""
    return _parse_county_standard(text, today, SOURCE_38357, ("設置地點",), ("取締項目",), city="南投縣")


def parse_100855(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Freeway-police interchange cameras (國道公路警察局交流道區重點違規錄影地點):
    lane-line and chevron-crossing enforcement at 25 interchanges, county-standard
    columns. All rows are `tech`; the 國道N號 description keeps the row inside
    freeway_check's corridor rule. The 2026-11 edition dropped the always-empty
    縣市/行政區/速限 columns and switched the place header to full-width
    parentheses, so township and limit are optional here."""
    return _parse_county_standard(
        text,
        today,
        SOURCE_100855,
        _SUFFIXED_PLACE_COLS,
        ("取締項目",),
        city="國道",
        area_and_limit_optional=True,
    )


def parse_164507(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """New Taipei intersection enforcement (路口安全自動偵測系統設置地點): English
    headers like 7320's, one `item` list per row (闖紅燈, 不停讓行人, 跨越雙白線,
    禁行大貨車 …). Rows enforcing only parking or heavy-vehicle bans are
    skipped; `direct` is blank on most rows (both directions)."""
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    _require_columns(
        reader.fieldnames, {"cityname", "regionname", "location", "item", "latitude", "longitude", "direct"}, SOURCE_164507
    )
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        items = (row.get("item") or "").strip()
        description = (row.get("location") or "").strip()
        if _is_section(items) or _is_section(description):
            stats["164507_sections_excluded"] += 1
            continue
        if _only_non_moving(items):
            stats["164507_non_moving_skipped"] += 1
            continue
        cam_type = _enforcement_type(items)
        area = (row.get("regionname") or "").strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        bearing = parse_bearing(row.get("direct"))
        try:
            lat, lon = normalize_coords(row.get("latitude"), row.get("longitude"))
        except CoordinateError as e:
            unresolved.append(Unresolved(SOURCE_164507, str(e), dict(row)))
            continue
        stats[f"164507_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(SOURCE_164507, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=None,
                bearing=bearing,
                city=(row.get("cityname") or "").strip(),
                description=description,
                source=SOURCE_164507,
                last_seen=today,
                explicit_both=states_both_directions(row.get("direct")),
            )
        )
    return cameras, unresolved, stats


def parse_eland_fixed(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """宜蘭 fixed cameras (警察局科學儀器執法設備設置地點(固定式), county portal):
    county-standard columns; most rows list 北向南、南向北 so bearings are null."""
    return _parse_county_standard(text, today, SOURCE_ELAND_FIXED, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


def parse_eland_tech(text: str, today: str) -> tuple[list[Camera], list[Unresolved], Counter]:
    """宜蘭 intersection enforcement (…設置地點(科技執法), county portal): same
    shape plus 科技執法種類; parking-only rows are skipped."""
    return _parse_county_standard(text, today, SOURCE_ELAND_TECH, _SUFFIXED_PLACE_COLS, _SUFFIXED_ITEMS_COLS)


GEOCODES_53645 = Path(__file__).resolve().parents[2] / "data" / "geocodes" / "53645.yaml"
_ITEMS_BRACKET = re.compile(r"【(.*?)】")


def load_geocodes(path: Path) -> dict[str, tuple[str, str]]:
    """place text → (lat, lon) strings from a curated geocode table (see
    data/geocodes/53645.yaml for the schema and the provenance rules). The
    place text keeps its 【items】, which later editions no longer publish."""
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    table: dict[str, tuple[str, str]] = {}
    for entry in payload.get("geocodes") or []:
        table[_place_key(str(entry["place"]))] = (str(entry["lat"]), str(entry["lon"]))
    return table


def _known_items(geocodes: dict[str, tuple[str, str]]) -> dict[tuple[str, str], str]:
    """coordinate → enforcement items an earlier edition listed there. The
    2026-11 editions dropped the 【闖紅燈、超速…】 brackets; without this 17
    junctions were announced as the wrong kind of camera."""
    items: dict[tuple[str, str], str] = {}
    for place, coords in geocodes.items():
        named = "、".join(_ITEMS_BRACKET.findall(place))
        if named:
            items.setdefault(coords, named)
    return items


def load_not_moving(path: Path) -> frozenset[str]:
    """Loose keys of the kerb-side systems the table lists under `not_moving`."""
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return frozenset(_loose_place_key(str(place)) for place in payload.get("not_moving") or [])


def _place_key(place: str) -> str:
    return re.sub(r"\s+", "", place)


def _loose_place_key(place: str, area: str = "") -> str:
    """Edition-proof form of a 設置位置 text: the 【items】 brackets, the
    「路口多功能違規科技執法系統」 boilerplate, the leading 行政區 and the 台/臺
    spelling all come and go between editions of the two 臺南 lists while the
    junction stays the same."""
    key = _place_key(_ITEMS_BRACKET.sub("", place)).replace("台", "臺")
    key = key.replace("路口路口多功能違規科技執法系統", "路口").replace("路口多功能違規科技執法系統", "")
    key = re.sub(r"(?<=[路街道段巷])-近?", "與", key)  # 「東豐路-長榮路口」
    if area and key.startswith(area) and len(key) > len(area):
        key = key[len(area) :]
    return key


def _loose_geocodes(geocodes: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """Loose-key view of the table; a loose key that two entries with different
    coordinates share is left out (exact match only) rather than guessed."""
    loose: dict[str, tuple[str, str]] = {}
    clashing: set[str] = set()
    for key, coords in geocodes.items():
        short = _loose_place_key(key)
        if loose.setdefault(short, coords) != coords:
            clashing.add(short)
    return {key: coords for key, coords in loose.items() if key not in clashing}


def _tainan_type(items: str, default_type: str) -> str:
    return _enforcement_type(items) if items else default_type


def _parse_tainan(
    text: str,
    today: str,
    source: str,
    default_type: str,
    geocodes: dict[str, tuple[str, str]] | None,
) -> tuple[list[Camera], list[Unresolved], Counter]:
    """Shared shape of 臺南's two text-only lists (53645 fixed poles, 139129
    tech enforcement): coordinates come from the curated geocode table keyed on
    設置位置 — the exact text first, then its edition-proof form. A row without
    an entry is reported as unresolved ("geocode missing") — a new upstream
    camera is never silently dropped, it shows up in the build report for
    curation. Items, when an edition gives them, ride inside 【…】 in the
    location text; an edition without them inherits the items the table
    remembers for that spot. 拍攝行向 「北向」 is northbound traffic."""
    not_moving = load_not_moving(GEOCODES_53645)
    if geocodes is None:
        geocodes = load_geocodes(GEOCODES_53645)
    loose = _loose_geocodes(geocodes)
    known_items = _known_items(geocodes)
    dataset_id = source.split(":", 1)[1]
    reader = csv.DictReader(io.StringIO(_strip_bom(text)))
    # The 2026-11 editions wrap a header inside its cell ("拍攝\n行向").
    reader.fieldnames = [re.sub(r"\s+", "", name) for name in reader.fieldnames or []]
    _require_columns(reader.fieldnames, {"行政區", "設置位置", "拍攝行向", "速限"}, source)
    cameras: list[Camera] = []
    unresolved: list[Unresolved] = []
    stats: Counter = Counter()
    for row in reader:
        place = (row.get("設置位置") or "").strip()
        area = (row.get("行政區") or "").strip()
        if not place:
            stats[f"{dataset_id}_blank_rows"] += 1  # numbered padding rows at the end of the sheet
            continue
        items = "、".join(_ITEMS_BRACKET.findall(place))
        if _is_section(place):
            stats[f"{dataset_id}_sections_excluded"] += 1
            continue
        # 自動辨識違規停車 systems describe their kerb span in a first bracket,
        # so the item test alone would not recognise them as parking-only.
        bare = _loose_place_key(place, area)
        if _only_non_moving(items) or "自動辨識違規停車" in place or bare in not_moving or area + bare in not_moving:
            stats[f"{dataset_id}_non_moving_skipped"] += 1
            continue
        coords = (
            geocodes.get(_place_key(place))
            or loose.get(bare)
            or loose.get(area + bare)  # table entries written with their district
        )
        if coords is None:
            stats[f"{dataset_id}_geocode_missing"] += 1
            unresolved.append(Unresolved(source, "geocode missing (data/geocodes/53645.yaml)", dict(row)))
            continue
        description = re.sub(r"\s*\n\s*", "", _ITEMS_BRACKET.sub("", place)).strip()
        if area and area not in description:
            description = f"{area} {description}".strip()
        bearing = parse_bearing(row.get("拍攝行向"))
        try:
            lat, lon = normalize_coords(*coords)
        except CoordinateError as e:
            unresolved.append(Unresolved(source, str(e), dict(row)))
            continue
        items = items or known_items.get(coords, "")
        cam_type = _tainan_type(items, default_type)
        stats[f"{dataset_id}_type:{cam_type}"] += 1
        cameras.append(
            Camera(
                id=make_id(source, lat, lon, bearing),
                lat=lat,
                lon=lon,
                type=cam_type,
                speed_limit=parse_limit(row.get("速限")),
                bearing=bearing,
                city="臺南市",
                description=description,
                source=source,
                last_seen=today,
                explicit_both=states_both_directions(row.get("拍攝行向")),
                zone_row=_is_section(items),
            )
        )
    return cameras, unresolved, stats


def parse_53645(
    text: str, today: str, geocodes: dict[str, tuple[str, str]] | None = None
) -> tuple[list[Camera], list[Unresolved], Counter]:
    """臺南 fixed cameras (臺南市固定式交通違規照相設備設置地點). Until 2026-11
    this list also carried the tech-enforcement junctions with their items in
    【…】; a plain row is one of the city's speed/red-light poles that 7320
    lists as speed points, hence `fixed`."""
    return _parse_tainan(text, today, SOURCE_53645, "fixed", geocodes)


def parse_139129(
    text: str, today: str, geocodes: dict[str, tuple[str, str]] | None = None
) -> tuple[list[Camera], list[Unresolved], Counter]:
    """臺南 tech enforcement (臺南市智慧管理科技執法設備設置地點): the junction
    systems the city moved out of 53645 on 2026-11-19. Same text-only shape and
    the same geocode table; this edition names no items, so a row is `tech`
    unless the table remembers what is enforced there, and the kerb-side
    parking systems (which never had a table entry) surface as unresolved
    instead of being recognised and skipped."""
    return _parse_tainan(text, today, SOURCE_139129, "tech", geocodes)
