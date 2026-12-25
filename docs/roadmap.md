# Roadmap

Ideas agreed for later versions, in rough priority order.

## Adaptive GPS sampling (deferred pending device evidence)

The 2026-08 audit designed a provably-safe scheme (7×7 grid wake query
covering ~2.97 km, relax to 5 s intervals only beyond a 2.5 km wake
boundary with ≤50 m accuracy, never while a section traversal is active,
priority stays HIGH_ACCURACY — switching to balanced power is ruled out
permanently because its position error exceeds the wake margin). It is
**not shipped** because two premises are unprovable device-agnostically:
whether a 5 s interval actually lets vendor GNSS HALs duty-cycle (if the
receiver stays hot, the saving is only AP wakeups, which the notification
throttle already removed), and the RELAXED→FULL re-fix latency bound.
Evidence needed before shipping: batterystats deltas for 1 s vs 5 s
HIGH_ACCURACY over ≥1 h screen-off runs on ≥2 chipset families showing
≥5 %/h saving; p99 re-fix latency <6 s over ≥100 switch trials; and
confirmation the fused provider doesn't batch 5 s updates under
Doze-adjacent states while a foreground service holds location.

## Bluetooth auto-start device allowlist

Auto-start currently triggers on *any* Bluetooth ACL connection (speaker,
car, headset). Field use is fine because the setting is opt-in, but a
device picker (list bonded devices, store selected MACs, match
EXTRA_DEVICE in the receiver) would stop a living-room speaker from
starting GPS. Needs BLUETOOTH_CONNECT UI and a settings schema addition.

## Signed data manifests

The db update channel is TLS-to-GitHub plus a SHA-256 that rides in the
same manifest — integrity against corruption, not authenticity against a
compromised release channel. The 2026-08 audit hardened the surrounding
surface (URL allowlist, size caps, db self-description checks, version
format guard); actual authenticity needs an Ed25519 signature over the
manifest, a signing step in data-update.yml (key in Actions secrets), and
a pinned public key + verification in the app. Straightforward, but key
management deserves its own change.

## Known upstream data errors (report to source agencies)

Mislocated freeway rows are now auto-suppressed by the pipeline
(`freeway_check.py`): straight-line distance between two 國道 kilometre
markers can never exceed their km difference, so rows violating that
bound against ≥2 same-freeway rows are dropped and reported in the build
log. The 2026-08 run caught 15 rows — the long-known 7320 國道一號南向
279公里 placed on 建國高架 in Taipei (~200 km off; 13940 has the device
correctly at 23.373209, 120.350715), plus shared-geocode errors present
in *both* national sets (N1 66.6/68 placed in the 五峰 mountains, N1
26.8/35.56, N3 218.9/284.07) and 13940-only ones (N3 262.01 ~40 km off).
The same module also merges cross-source rows carrying an identical
marker up to 1 km apart (previous dedupe radius was 45 m), removing
double alerts for one device geocoded twice (e.g. N3 313.7 at 335 m,
N4 4.4 at 613 m). Still worth reporting upstream — suppression loses the
device entirely when both sources share the wrong geocode.

Off-freeway rows get the same treatment since v1.5.6 (`districts.py`,
MOI township polygons): a row more than 1 km outside the county it is
filed under or 2 km outside the township its description names is
dropped and listed in the build log. The 2026-10 run caught 11 — 7320's
霧峰區中正路569-9號前, 大里區國光路一段72號前 / 二段505號前, 大里區環河路一段188號
and 烏日區環中路八段599號前 all placed ~28 km west in 彰化 (福興/鹿港),
臺灣大道八段與港埠路口 and two 屏東 rows (營區路, 187乙線17.33K) in the sea,
170673's 潭子區中山路與環中東路口 in 太平, 澎湖 156415's 白沙鄉 203線 20.77k
7 km offshore, and 宜蘭's 台2線133k+769m 1 km offshore. Six more pairs where
the same camera sits at two places >100 m apart in 7320 and 83881 are
resolved by `data/overrides.yaml` with reverse-geocoding evidence (the
dropped copy is on another road). Junction descriptions (「A路與B路口」)
are settled against the OSM junction itself (v1.5.8): seven more phantom
copies dropped, and for 五權南路×忠明南路, 西屯路三段×遠東街 and 圓環北路一段×豐洲路
both the national and the city list are 0.8–6 km off, so the camera is
re-created at the junction (`curated_points.yaml`). Rows that name a kilometre
are settled by the official posts since v1.6.1: freeway rows move to their own
kilometre in the build (`freeway_posts.py`), six others were corrected by hand
(audit #121). Not covered are county roads and expressways, which have no posts
(臺中 向上路六段 中136 10.2K, 台74線35K).
All worth reporting to 警政署 / 臺中市警察局.

## CI: bot data commits skip CI

The weekly data commit is pushed with GITHUB_TOKEN, so GitHub suppresses
workflow triggering — the committed db/geojson are never CI-validated.
Fixing it means pushing with a PAT or deploy key (then guarding against
trigger loops). The build-db --min-count gate now bounds the damage.

## In-app marking of average-speed section gantries (planned)

**Update, v1.6.1:** every zone the police lists name is in the app now, placed by
the official kilometre posts, so this is no longer needed to find zones. It would
still confirm the ends that are only good to 100 m (縣道140 卓蘭, 台62甲), and record a
camera the app missed or invented, with its exact place, during the ride.

**Problem:** section entry/exit points in `pipeline/data/sections.yaml` are
curated from geometry and government rows, and riding every road in Taiwan to
check them is not realistic.

**Feature:** while detection is running, a big "mark" button (usable with
gloves, one tap) records the current GPS fix + bearing + timestamp as a
section **start** or **end** gantry — tap once passing the entry portal/sign,
once at the exit. Marks are reviewable afterwards on the map screen.

**Data flow:**

- Marks are stored locally and exportable as a ready-to-paste
  `sections.yaml` fragment (or a pre-filled GitHub issue), so a ride
  becomes a pipeline PR with zero transcription.
- Optionally let friends' installs collect marks too. Multiple marks of the
  same gantry get averaged (weighted by GPS accuracy) so positions become
  more precise as passes accumulate; the pipeline can then attach a
  confidence per endpoint.
- **Privacy constraint:** the app promises location never leaves the device
  and the only network traffic is the db update. Crowd-collection must not
  break that: sharing stays explicit and manual (user-triggered export /
  share-sheet of the marks file only — individual gantry points, never
  tracks), opt-in per export, nothing automatic in the background.

**Why this beats more geometry work:** a mark made at the physical gantry is
ground truth; it verifies the shipped zones (瑪陵 exit bearing, 蘇花改
portal offsets, 向上路 中興路 end) where geometry leaves a doubt.

## Municipal dataset parsers (shipped in v1.1)

Shipped: Taichung 170673, Taipei 130111 + 135957, Taoyuan 25935, Kaohsiung
160171 — the database's first `red_light` and `tech` points. Evaluated and
skipped (re-check when upstream improves):

- **Tainan 139129** — no coordinate columns at all, only road descriptions.
- **Chiayi 52544** — zero points >50 m from national data.
- **New Taipei** — city-wide dataset 26835 is delisted; what remains is ~29
  per-district micro-datasets (a few rows each, mostly already in 7320) and a
  科技執法 list that exists only as police-website announcements, not open
  data. The catalog sweep later surfaced **123740** (city-wide 新北市固定式
  測速照相): evaluated, only 2 of 190 points are new — skipped.
- **Kaohsiung** — the catalog sweep found the current 115年 series (176549,
  176555, 176558, 176560, 176561, 177827); integrated (+358 points, replacing
  the 2022 snapshot 160171). The file host (data.kcg.gov.tw) is unreachable
  from GitHub CI, so these ride the snapshot fallback between local refreshes
  — refresh by running `build-db` locally and committing the assets db.

The 2026-08 county sweep closed out the remaining catalog candidates:
integrated 彰化 172905, 雲林 178085/178086, 基隆 178159, 澎湖 156415/172940
(+80 points after dedupe). Unusable and recorded in the watch baseline:
屏東 144578 / 苗栗 172178 / 高雄 mobile 152480 (no coordinates), 屏東 144579
and 雪山隧道 100857 (section lists without coordinates — copied into
`sections.yaml` candidates), 南投 38357/176021 (host drops connections),
嘉義縣 178140/178143 (TLS handshake too weak for modern OpenSSL), 臺東
177486 (no CSV resource).

The 2026-09 catalog sweep followed the data.gov.tw export growing from 115
to 176 keyword matches once municipal-platform datasets started appearing in
it. Integrated 桃園 178168, 苗栗 172174, 新竹市 178144, 屏東 159972 and the
freeway-police ramp red-lights 100856 (+202 points after dedupe; one 100856
row 37 km from its freeway is dropped by the new corridor test in
`freeway_check`). 金門 178121 followed once the TWCA intermediate its host
omits was bundled into the fetch session (+8 after dedupe). Recorded as unusable: 臺東
172687/174945/176011/178424 and 花蓮 171349/177297 (PDF or XLSX only),
嘉義市 161852 (no coordinates). The other
forty-odd ids were superseded Kaohsiung editions, New Taipei per-district
shards and older Yunlin editions with nothing new. 雲林 publishes each
edition under a fresh id (178357/178358 is the 1150817 pair), so the used
178085/178086 will need swapping when a later edition changes content.

The 2026-10 sweep started from a rider complaint (passing Taichung cameras
without an alert) and found the watch's keyword blind spot: Taichung's own
fixed-camera list is titled 科學儀器執法設備, and a dozen 違規照相 /
區間平均速率 lists never matched either. Integrated 臺中 83881 (+118 points —
the national set has none of the city's red-light cameras), 彰化 27969,
新竹縣 109336/173211 and 臺東 178734 (first Taitung source with coordinates;
three Big5 files behind one CRLF-joined resource URL). The 7320↔83881 twins
showed one device geocoded up to ~120 m apart by two agencies, so same-type
rows that both carry an agreeing bearing now merge up to 120 m. The same
sweep fixed a bearing bug: 「西往北」-style turn-movement rows were stored with
the exit direction, silencing 81 Kaohsiung cameras for the riders they
photograph. Recorded as unusable: 省道 169929 (Incapsula bot wall), 臺南
53645 and 臺中 mobile 170672 (no coordinates), plus eight 區間 lists copied
into the `sections.yaml` candidates (新北 126156 has both gantries per
direction and is the best next section batch).

The national follow-up sweep (same month) went through the portal's live
title search — `/api/front/dataset/dropdown?qs=…`, which indexes the
municipal-platform datasets the export omits — for a dozen terms, and through
each county's own portal where one answers. Integrated 南投 38357 (its host
answers again; 36 rows, +8) and the freeway interchange lane-line cameras
100855 (+18 after the marker check dropped 7 mislocated rows). Everything
else was either already covered (嘉義市 52544 now carries coordinates but
every point is within 45 m of the database), superseded Kaohsiung editions,
parking/noise/vehicle-class enforcement, or unreachable: 嘉義縣 178140/178143
only negotiate legacy TLS (1 new point — not worth a security downgrade), and
宜蘭 128438 is a ghost (indexed, but the dataset page and API return "無此資料集";
the police list has no coordinates). The watch now runs the title search on
every monthly pass, so the export blind spot is closed.

New Taipei's 區間 dataset 126156 (14 zones, both gantries per direction with
official lengths) was curated in full the same week: 24 sections (北宜公路 ×3
both ways, 台2 ×4 both ways, 台64 ×4, 台65, 台7乙, 環河路, 壽山路). Checksum
per entry: the OSRM road walk between the two given gantries is within 0.3–2 %
of the official length, and the gantry bearings are the local road direction
over the first/last 120 m of that walk (on 北宜's hairpins they sit up to 70°
off the chord). 台65 is the exception — OSRM leaves the elevated expressway,
so its bearings come from the northbound OSM carriageway tangents and its
length is checked against the chord only. The 13 national 「A至B」 point rows
along these zones are suppressed as before. Sections total 19 → 43.

Upstream monitoring is automated: the monthly `dataset-watch` workflow diffs
the data.gov.tw catalog against `pipeline/data/dataset_watch.yaml`, checks
that used datasets still resolve, re-checks coordinate-less ones (Tainan
139129), and opens a GitHub issue on findings.

## Smaller items

- ~~Recognize 「A至B」-style rows in dataset 7320 as section hints~~ —
  shipped in v1.2: rows along a curated section corridor are suppressed.
- ~~Auto-start on Bluetooth connect; auto-stop when stationary~~ — shipped
  in v1.2, both opt-in. Auto-start degrades to a tap-to-start notification
  where Android 12+ blocks background service starts; if that fallback
  fires too often in practice, the CompanionDeviceManager presence API is
  the exemption-carrying upgrade path.
- ~~Verify the remaining `sections.yaml` candidates~~ — done in v1.6.1; the
  comment block at the end of that file says what is left out and why.
