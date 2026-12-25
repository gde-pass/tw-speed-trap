# Data pipeline

Builds the camera database from Taiwanese government open data
([data.gov.tw](https://data.gov.tw), 政府資料開放授權條款第1版).

Sources (resource URLs are resolved live via the dataset API each run —
they change over time):

- [7320](https://data.gov.tw/dataset/7320) 測速執法設置點 — national fixed
  speed cameras (內政部警政署)
- [13940](https://data.gov.tw/dataset/13940) 國道公路固定式測速照相地點 —
  freeway radar cameras
- [100856](https://data.gov.tw/dataset/100856) 國道公路警察局闖紅燈照相地點 —
  freeway-police red-light cameras on interchange ramps (corridor-checked
  against the freeway's kilometre-marker rows)
- [100855](https://data.gov.tw/dataset/100855) 國道公路警察局交流道區重點違規錄影地點 —
  freeway-police lane-line cameras at interchanges (`tech`)
- [130111](https://data.gov.tw/dataset/130111) 臺北市固定測速照相地點表 —
  Taipei fixed cameras; red-light-only devices become `red_light`
- [135957](https://data.gov.tw/dataset/135957) 臺北市智慧管理科技執法設備資料表 —
  Taipei tech enforcement (red-light intersections, parking, lane control)
- [164507](https://data.gov.tw/dataset/164507) 路口安全自動偵測系統設置地點 —
  New Taipei intersection enforcement (闖紅燈, 不停讓行人, lane discipline);
  rows that only enforce parking or heavy-vehicle bans are skipped
- [25935](https://data.gov.tw/dataset/25935) 桃園市測速照相設備地點 —
  Taoyuan speed and red-light cameras
- [178168](https://data.gov.tw/dataset/178168) 桃園市科技執法設備地點 —
  Taoyuan tech enforcement
- [53645](https://data.gov.tw/dataset/53645) 臺南市固定式交通違規照相設備設置地點 —
  Tainan fixed cameras; the city publishes text locations only,
  so rows are joined to the curated coordinates in `data/geocodes/53645.yaml`
  (OSM junction geocoding + national-list twins; a new upstream row is
  reported as "geocode missing" until it is curated)
- [139129](https://data.gov.tw/dataset/139129) 臺南市智慧管理科技執法設備設置地點 —
  Tainan tech-enforcement junctions (split out of 53645 in 2026-11); text
  only, joined to the same geocode table
- [83881](https://data.gov.tw/dataset/83881) 臺中市科學儀器執法設備取締地點(固定式) —
  Taichung police fixed cameras (speed + red-light, with bearing and limit)
- [170673](https://data.gov.tw/dataset/170673) 臺中市科技執法取締地點 —
  Taichung tech enforcement
- Kaohsiung 115年 series (files on data.kcg.gov.tw, unreachable from GitHub
  CI — the weekly build keeps the last local snapshot for these):
  [176549](https://data.gov.tw/dataset/176549) 固定式違規照相科技執法設備
  (speed + red-light),
  [176555](https://data.gov.tw/dataset/176555) 不停讓行人,
  [176558](https://data.gov.tw/dataset/176558) 交通局建置科技執法設備,
  [176560](https://data.gov.tw/dataset/176560) 捷運局輕軌沿線,
  [176561](https://data.gov.tw/dataset/176561) 路口科技執法監測系統,
  [177827](https://data.gov.tw/dataset/177827) 租賃式車不停讓行人
- County sets: [27969](https://data.gov.tw/dataset/27969) /
  [172905](https://data.gov.tw/dataset/172905) 彰化,
  [178358](https://data.gov.tw/dataset/178358) /
  [178357](https://data.gov.tw/dataset/178357) 雲林,
  [178159](https://data.gov.tw/dataset/178159) 基隆,
  [156415](https://data.gov.tw/dataset/156415) /
  [172940](https://data.gov.tw/dataset/172940) 澎湖,
  [172174](https://data.gov.tw/dataset/172174) 苗栗,
  [159972](https://data.gov.tw/dataset/159972) 屏東,
  [178144](https://data.gov.tw/dataset/178144) 新竹市,
  [173211](https://data.gov.tw/dataset/173211) /
  [109336](https://data.gov.tw/dataset/109336) 新竹縣,
  [178121](https://data.gov.tw/dataset/178121) 金門,
  [178734](https://data.gov.tw/dataset/178734) 臺東 (three Big5 files behind
  one resource URL),
  [38357](https://data.gov.tw/dataset/38357) 南投
- County portals that data.gov.tw does not index, fetched by URL
  (`cli.ELAND_*`, `fetch.DirectDataset`; same 政府資料開放授權條款):
  宜蘭縣政府警察局科學儀器執法設備設置地點 (固定式) and (科技執法) on
  [opendata.e-land.gov.tw](https://opendata.e-land.gov.tw) — the county's
  only machine-readable lists (the data.gov.tw entry 128438 is a ghost)

Average-speed (區間測速) sections are hand-curated in `data/sections.yaml` with
entry/exit pairs. The lists' own zone rows — flagged 「(區間測速)」 in 7320's
`direct` column, by 型式 in 25935, or described 「A至B」 — are replaced by the
curated section before dedupe. The build warns about a flagged zone without a
section (it stays one point alert, and its riders hear nothing about their
average) and about a 雙向 zone curated one way only. Where a police table gives a
zone's official length (偵測長度), `tests/test_sections.py` holds the zone to it.
Rows whose every enforcement item is parking or a vehicle-class ban
(違規停車, 禁行大貨車, 限制車種) are skipped as well: they never concern a
moving rider.

### Sanity checks on parsed rows

- `freeway_posts.py` — a 國道 row that stands off its freeway, more than 1 km
  from the kilometre its own text names, moves to that kilometre: 18 rows in
  2026-12, among them 13 cameras the app had been missing. Posts are
  `data/freeway_posts.json`, from 國道百公尺里程樁 (data.gov.tw 95016) by
  `tools/build_freeway_posts.py`. A row on the freeway at the wrong kilometre
  stays and is reported.
- `freeway_check.py` — 國道 rows whose kilometre marker and position still
  disagree with the rest of their freeway are dropped (and cross-source marker
  twins merged).
- `districts.py` — a row placed more than 1 km outside the county it is filed
  under, or 2 km outside the township its description leads with, is dropped:
  7320 put five 霧峰/大里/烏日 cameras 28 km west in 彰化 and a 梧棲 junction in
  the sea. Boundaries are `data/districts.json`, the MOI township polygons
  (data.gov.tw 7441) simplified by `tools/build_districts.py`; regenerate it
  from a fresh download when townships change.
- `data/overrides.yaml` — curated drops for rows whose coordinate is wrong by
  road-level evidence while another source holds the camera correctly, or
  `data/curated_points.yaml` re-creates it. An override that matches no row any
  more is reported by the build, and so is a hand-placed copy whose list gives
  another speed limit by now.

Everything dropped is counted in the build report and written to
`unresolved.csv` — never silently.

### Directions that follow the road

「南向」 on a numbered road names the route's direction, not the road's: 國道一號
"southbound" runs due west at km 13.7, 大度路 "northbound" runs due west for its
whole length. The app compares the rider's heading with the camera's bearing,
so a camera tagged more than 60° off its road never alerted anybody.
`data/road_bearings.yaml` holds the corrected directions; `road_bearing.py`
applies them after dedupe (which compares the sources' own tags) and keeps the
tag in the `tag_bearing` column.

The table is generated offline — rerun it when the build reports many directed
cameras more than were examined, or an entry that matches nothing:

```sh
curl -LO https://download.geofabrik.de/asia/taiwan-latest.osm.pbf   # ~325 MB
uv run --project pipeline --with osmium python \
  pipeline/tools/build_road_bearings.py taiwan-latest.osm.pbf --extract-date YYYY-MM-DD
```

Freeway rows are oriented by their kilometre markers; a tag 45–60° off takes
its road's own bearing; anything ambiguous alerts both directions. The rules
and their reasons are at the top of the tool.

### Curated points

`data/curated_points.yaml` holds cameras transcribed from lists that are
not machine-readable (花蓮's PDF, data.gov.tw 177297: nine junctions placed
at their OSM node) and the few junctions where every source has the
position wrong (three Taichung junctions re-created at the OSM junction,
their wrong copies dropped by `overrides.yaml`). Every entry names its
source, edition and method; `curated.py` turns them into cameras with the
source `curated:points.yaml`, and they pass through the same district check
and dedupe as parsed rows.

### Geocoding a text-only list

`data/geocodes/<id>.yaml` holds hand-verified coordinates for a dataset
that names its locations but gives no coordinates (臺南 53645: 「中華路與中
央路口」). The table was produced offline from the Geofabrik Taiwan OSM
extract with pyosmium: index every named `highway` way (provincial 台N refs
come from the `TW:provincial` route relations, not the ways), take the
shared node of the two named roads, and keep the node cluster inside the
row's 行政區. Rows that already exist in the national list reuse its
coordinate so they dedupe onto it. The table states the method per entry;
the build reports every row it cannot join.

## Run

```sh
cd pipeline
uv sync
uv run build-db --out out \
  --geojson ../data/cameras.geojson \
  --assets-db ../app/src/main/assets/cameras.db \
  --cache out/cache          # optional: reuse downloads while iterating
```

Outputs:

- `out/cameras.db` — SQLite database the app ships/downloads
- `out/manifest.json` — schema/data version, count, SHA-256, download URL
- `out/unresolved.csv` — source rows without usable coordinates (never
  silently dropped)
- `../data/cameras.geojson` — committed, human-readable snapshot
- `data/raw/` — the last good file of every source, committed. Many county
  hosts only answer from Taiwan; a run that cannot reach one re-reads this
  copy. Run the build from a Taiwanese network now and then to refresh them.

### When a source misbehaves

A source that cannot be fetched, changed shape, answers with HTML or lost more
than 30 % of its rows keeps its last good rows and everything else is
published. All but the unreachable ones are also written to `--problems`; the
weekly workflow turns that into a GitHub issue and a red run. A shrink that is
real is accepted with `--accept-shrink gov.tw:53645` (or `all`, which also
waives the check that the total did not fall by a tenth).

A host is written off for the rest of the run after `HOST_BUDGET_S` of failed
attempts, whatever the error, and different hosts are fetched side by side.

## Tests

```sh
uv run pytest
```

## Upstream watch

```sh
uv run dataset-watch            # or --catalog path/to/export.csv to reuse a download
```

Diffs the data.gov.tw catalog export and the portal's live title search
against `data/dataset_watch.yaml` (new enforcement datasets, delisted
sources — including the county-portal URLs under `direct:` — coordinate-less
datasets gaining coordinates, and sources whose publisher changed the list
after our last copy of it). The monthly `dataset-watch`
workflow runs it and opens a GitHub issue on findings. After evaluating a
reported dataset, record it in the baseline so it stops being reported.
County portals the export never lists are worth a direct `package_search`
(CKAN) now and then: 宜蘭's lists were found that way.
